import os, hmac, json, queue, socket, hashlib, tarfile, argparse, threading, subprocess
import numpy as np
import zstandard as zstd
from reedsolo import RSCodec, ReedSolomonError
from rich.progress import Progress, SpinnerColumn, BarColumn, TransferSpeedColumn, TimeElapsedColumn
from src.stego_codec import extract_2bit, is_prime_sync_frame, compute_sync_anchor
from src.crypto_engine import derive_keys, derive_session_id, decrypt_chunk

RS_PARITY_BYTES = 16
MAX_STREAM_DIM = 7680

def _rs_decode(data: bytes, parity: int = RS_PARITY_BYTES) -> bytes:
    if parity <= 0:
        return data
    try:
        decoded, _, _ = RSCodec(parity).decode(data)
    except ReedSolomonError as e:
        raise ValueError("FEC decode failed (corrupted data or wrong key)") from e
    return bytes(decoded)

def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Unexpected EOF while reading from stream socket.")
        buf.extend(chunk)
    return bytes(buf)

def _perform_server_handshake(conn: socket.socket, stream_token: str | None) -> tuple[int, int]:
    conn.settimeout(30)
    hello = _recv_exact(conn, 21)
    if hello[:4] != b"FV2H":
        raise ValueError("Invalid stream protocol header (expected FV2H handshake).")

    client_has_auth = hello[4] == 1
    client_nonce = hello[5:21]
    if stream_token and not client_has_auth:
        raise PermissionError("Rejected unauthenticated sender: --stream-token is required on this listener.")

    server_nonce = os.urandom(16)
    if stream_token:
        key = stream_token.encode("utf-8")
        server_mac = hmac.new(key, b"SERVER|" + client_nonce + server_nonce, hashlib.sha256).digest()
    else:
        server_mac = b"\x00" * 32

    conn.sendall(server_nonce + server_mac)

    reply = _recv_exact(conn, 40)
    client_mac = reply[:32]
    if stream_token:
        expected_client_mac = hmac.new(key, b"CLIENT|" + server_nonce + client_nonce, hashlib.sha256).digest()
        if not hmac.compare_digest(client_mac, expected_client_mac):
            raise PermissionError("LAN Stream Authentication Failed: Invalid sender stream token!")

    width = int.from_bytes(reply[32:36], "big")
    height = int.from_bytes(reply[36:40], "big")
    if not (64 <= width <= MAX_STREAM_DIM and 64 <= height <= MAX_STREAM_DIM):
        raise ValueError(f"Rejected unsafe stream dimensions: {width}x{height}")

    return width, height

def get_video_dimensions(mkv_path: str):
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", mkv_path]
    info = json.loads(subprocess.check_output(cmd).decode("utf-8"))["streams"][0]
    return int(info["width"]), int(info["height"])

def decode_stream(source_input: str, output_dir: str, password: str = None, listen_port: int = None, progress_cb=None, stream_token: str = None):
    os.makedirs(output_dir, exist_ok=True)
    conn, srv = None, None

    if listen_port is not None:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", listen_port))
        srv.listen(1)
        print(f"[LISTENING] Waiting for authenticated FractalVault v2.0 stream on port {listen_port}...")
        conn, addr = srv.accept()
        print(f"[CONNECTED] Handshaking with {addr[0]}:{addr[1]}...")
        width, height = _perform_server_handshake(conn, stream_token)

        proc = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-f", "matroska", "-i", "pipe:0", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        )
        def feed_ffmpeg():
            try:
                while True:
                    data = conn.recv(65536)
                    if not data: break
                    proc.stdin.write(data)
            finally:
                proc.stdin.close()

        feeder = threading.Thread(target=feed_ffmpeg, daemon=True)
        feeder.start()

        raw_first = bytearray()
        frame_bytes_init = width * height * 3
        while len(raw_first) < frame_bytes_init:
            chunk = proc.stdout.read(frame_bytes_init - len(raw_first))
            if not chunk:
                raise ConnectionError("Stream terminated before Frame 0 completed.")
            raw_first.extend(chunk)
        f0 = np.frombuffer(bytes(raw_first), dtype=np.uint8).reshape((height, width, 3))
        leftover = b""
    else:
        if not os.path.exists(source_input):
            raise FileNotFoundError(f"Video not found: {source_input}")
        width, height = get_video_dimensions(source_input)
        proc = subprocess.Popen(["ffmpeg", "-v", "error", "-i", source_input, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
        f0 = np.frombuffer(proc.stdout.read(width * height * 3), dtype=np.uint8).reshape((height, width, 3))
        leftover = b""

    frame_bytes = width * height * 3
    def read_exact_frame():
        nonlocal leftover
        buf = bytearray(leftover)
        leftover = b""
        while len(buf) < frame_bytes:
            chunk = proc.stdout.read(frame_bytes - len(buf))
            if not chunk: return None
            buf.extend(chunk)
        return np.frombuffer(bytes(buf), dtype=np.uint8).reshape((height, width, 3))

    raw_hlen = extract_2bit(f0, 4 + RS_PARITY_BYTES, adaptive=False, use_slots=False)
    raw_meta_len = int.from_bytes(_rs_decode(raw_hlen, RS_PARITY_BYTES), "big")
    fec_total_len = raw_meta_len + ((raw_meta_len + 238) // 239) * RS_PARITY_BYTES
    raw_meta = extract_2bit(f0, 4 + RS_PARITY_BYTES + fec_total_len, adaptive=False, use_slots=False)[4 + RS_PARITY_BYTES:]
    meta = json.loads(_rs_decode(raw_meta, RS_PARITY_BYTES).decode("utf-8"))

    if meta.get("magic") != "FRACTALVAULT":
        raise ValueError("Invalid FractalVault stream!")

    fec_parity = int(meta.get("fec_parity", 0))
    adaptive = bool(meta.get("adaptive", False))
    is_encrypted = meta.get("encrypted", False)
    pool_seed = meta.get("pool_seed", None)
    dual_mode = bool(meta.get("dual_mode", False))
    prime_math = bool(meta.get("prime_math", False))
    vault_seed = int(meta.get("vault_seed", 0))

    if is_encrypted and not password:
        raise ValueError("Encrypted FractalVault stream! Supply --password to unlock.")

    aes_key, scatter_seed, session_id, active_slot, volume_tag = None, None, b"", 0, 1
    f1 = read_exact_frame()

    if is_encrypted:
        salts = [bytes.fromhex(s) for s in meta["salts"]]
        matched = False
        for slot_idx, salt in enumerate(salts):
            k, s = derive_keys(password, salt)
            sid = derive_session_id(k, salt)
            vtag = slot_idx if len(salts) == 2 else 1
            try:
                hdr_len = 4 + fec_parity
                clen = int.from_bytes(_rs_decode(extract_2bit(f1, hdr_len, s, 1, pool_seed, slot_idx, adaptive=adaptive, prime_affine=prime_math), fec_parity), "big")
                if clen == 0:
                    eof_hdr = _rs_decode(extract_2bit(f1, hdr_len * 2, s, 1, pool_seed, slot_idx, adaptive=adaptive, prime_affine=prime_math)[hdr_len:], fec_parity)
                    flen = int.from_bytes(eof_hdr, "big")
                    fblob = extract_2bit(f1, hdr_len * 2 + flen, s, 1, pool_seed, slot_idx, adaptive=adaptive, prime_affine=prime_math)[hdr_len * 2:]
                    decrypt_chunk(k, 1, fblob, session_id=sid, volume_tag=vtag)
                else:
                    blob = extract_2bit(f1, hdr_len + clen, s, 1, pool_seed, slot_idx, adaptive=adaptive, prime_affine=prime_math)[hdr_len:]
                    decrypt_chunk(k, 1, blob, session_id=sid, volume_tag=vtag)
                aes_key, scatter_seed, session_id, active_slot, volume_tag, matched = k, s, sid, slot_idx, vtag, True
                break
            except Exception:
                continue
        if not matched:
            proc.stdout.close(); proc.wait()
            if conn: conn.close(); srv.close()
            raise ValueError("ACCESS DENIED: Invalid password or tampered FractalVault stream.")

    comp_queue = queue.Queue(maxsize=1)
    result = {"sha256": "", "error": None}

    class QueueReader:
        def __init__(self): self.buf, self.eof = bytearray(), False
        def read(self, size=-1):
            while not self.eof and (size < 0 or len(self.buf) < size):
                item = comp_queue.get()
                if item is None:
                    self.eof = True
                    break
                self.buf.extend(item)
            if size < 0 or size >= len(self.buf):
                out = bytes(self.buf); self.buf.clear(); return out
            out = bytes(self.buf[:size]); del self.buf[:size]; return out

    def consumer():
        hasher = hashlib.sha256()
        dctx = zstd.ZstdDecompressor()
        try:
            with dctx.stream_reader(QueueReader()) as reader:
                class HashStream:
                    def read(self, size=-1):
                        data = reader.read(size)
                        if data: hasher.update(data)
                        return data
                with tarfile.open(fileobj=HashStream(), mode="r|") as tar:
                    tar.extractall(path=output_dir, filter="data")
            result["sha256"] = hasher.hexdigest()
        except Exception as e:
            result["error"] = e

    worker = threading.Thread(target=consumer, daemon=True)
    worker.start()

    total_mkv = os.path.getsize(source_input) if (source_input and os.path.exists(source_input)) else 0
    frame_idx = 1
    expected_hash = ""
    current_frame = f1
    hdr_len = 4 + fec_parity

    with Progress(SpinnerColumn(), BarColumn(), TransferSpeedColumn(), TimeElapsedColumn()) as progress:
        task = progress.add_task("Receiving & Decrypting v2.0...", total=None)
        while current_frame is not None:
            sync_off = 16 if (prime_math and is_prime_sync_frame(frame_idx)) else 0
            if sync_off:
                got_sync = extract_2bit(current_frame, 16, scatter_seed, frame_idx, pool_seed, active_slot, adaptive=adaptive, prime_affine=prime_math)
                exp_sync = compute_sync_anchor(vault_seed, frame_idx, active_slot if is_encrypted else 1)
                if got_sync != exp_sync:
                    raise ValueError(f"Prime sync checkpoint mismatch at frame {frame_idx}!")
            clen = int.from_bytes(_rs_decode(extract_2bit(current_frame, sync_off + hdr_len, scatter_seed, frame_idx, pool_seed, active_slot, adaptive=adaptive, prime_affine=prime_math)[sync_off:], fec_parity), "big")
            if clen == 0:
                eof_hdr = _rs_decode(extract_2bit(current_frame, sync_off + hdr_len * 2, scatter_seed, frame_idx, pool_seed, active_slot, adaptive=adaptive, prime_affine=prime_math)[sync_off + hdr_len:], fec_parity)
                flen = int.from_bytes(eof_hdr, "big")
                fblob = extract_2bit(current_frame, sync_off + hdr_len * 2 + flen, scatter_seed, frame_idx, pool_seed, active_slot, adaptive=adaptive, prime_affine=prime_math)[sync_off + hdr_len * 2:]
                fplain = decrypt_chunk(aes_key, frame_idx, fblob, session_id=session_id, volume_tag=volume_tag) if is_encrypted else fblob
                expected_hash = json.loads(fplain.decode("utf-8"))["sha256"]
                break
            blob = extract_2bit(current_frame, sync_off + hdr_len + clen, scatter_seed, frame_idx, pool_seed, active_slot, adaptive=adaptive, prime_affine=prime_math)[sync_off + hdr_len:]
            plain = decrypt_chunk(aes_key, frame_idx, blob, session_id=session_id, volume_tag=volume_tag) if is_encrypted else blob
            comp_queue.put(plain)
            frame_idx += 1
            progress.update(task, advance=len(plain))
            if progress_cb and total_mkv > 0:
                progress_cb(min(frame_idx * frame_bytes, total_mkv), total_mkv)
            current_frame = read_exact_frame()

    comp_queue.put(None)
    worker.join()
    proc.stdout.close(); proc.wait()
    if conn: conn.close()
    if srv: srv.close()

    if result["error"]: raise result["error"]
    if result["sha256"] != expected_hash: raise ValueError("SHA-256 HASH MISMATCH!")
    print(f"\n[VERIFIED] FractalVault v2.0 Unlocked & SHA-256 Match: {result['sha256']}")

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("input", nargs="?", default=None)
    p.add_argument("output")
    p.add_argument("--listen", type=int, default=None, help="Listen on TCP port for direct LAN stream")
    p.add_argument("--stream-token", default=None, help="Shared secret token for mutual HMAC-SHA256 stream authentication")
    p.add_argument("--password", "-p", default=None)
    args = p.parse_args()
    decode_stream(args.input, args.output, args.password, args.listen, stream_token=args.stream_token)
