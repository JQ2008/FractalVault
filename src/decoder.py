import os, json, queue, socket, hashlib, tarfile, argparse, threading, subprocess
import numpy as np
import zstandard as zstd
from rich.progress import Progress, SpinnerColumn, BarColumn, TransferSpeedColumn, TimeElapsedColumn
from src.stego_codec import extract_2bit
from src.crypto_engine import derive_keys, decrypt_chunk

def get_video_dimensions(mkv_path: str):
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", mkv_path]
    info = json.loads(subprocess.check_output(cmd).decode("utf-8"))["streams"][0]
    return int(info["width"]), int(info["height"])

def decode_stream(source_input: str, output_dir: str, password: str = None, listen_port: int = None, progress_cb=None):
    os.makedirs(output_dir, exist_ok=True)
    conn, srv = None, None

    if listen_port is not None:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", listen_port))
        srv.listen(1)
        print(f"[LISTENING] Waiting for incoming FractalVault stream on port {listen_port}...")
        conn, addr = srv.accept()
        print(f"[CONNECTED] Receiving live fractal stream from {addr[0]}:{addr[1]}")
        proc = subprocess.Popen(["ffmpeg", "-v", "error", "-f", "matroska", "-i", "pipe:0", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        def feed_ffmpeg():
            while True:
                data = conn.recv(65536)
                if not data: break
                proc.stdin.write(data)
            proc.stdin.close()
        feeder = threading.Thread(target=feed_ffmpeg, daemon=True)
        feeder.start()
        dims = b""
        while len(dims) < 8:
            dims += conn.recv(8 - len(dims))
        width = int.from_bytes(dims[:4], "big")
        height = int.from_bytes(dims[4:8], "big")
        raw_first = b""
        while len(raw_first) < width * height * 3:
            raw_first += proc.stdout.read(width * height * 3 - len(raw_first))
        f0 = np.frombuffer(raw_first, dtype=np.uint8).reshape((height, width, 3))
        leftover = b""
    else:
        if not os.path.exists(source_input): raise FileNotFoundError(f"Video not found: {source_input}")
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

    header_len = int.from_bytes(extract_2bit(f0, 4), "big")
    meta = json.loads(extract_2bit(f0, 4 + header_len)[4:].decode("utf-8"))
    if meta.get("magic") != "FRACTALVAULT": raise ValueError("Invalid FractalVault stream!")

    is_encrypted = meta.get("encrypted", False)
    pool_seed = meta.get("pool_seed", None)
    if is_encrypted and not password:
        raise ValueError("Encrypted FractalVault stream! Supply --password to unlock.")

    aes_key, scatter_seed, active_slot = None, None, 0
    f1 = read_exact_frame()

    if is_encrypted:
        salts = [bytes.fromhex(s) for s in meta["salts"]]
        matched = False
        for slot_idx, salt in enumerate(salts):
            k, s = derive_keys(password, salt)
            try:
                clen = int.from_bytes(extract_2bit(f1, 4, s, 1, pool_seed, slot_idx), "big")
                if clen == 0:
                    flen = int.from_bytes(extract_2bit(f1, 8, s, 1, pool_seed, slot_idx)[4:], "big")
                    fblob = extract_2bit(f1, 8 + flen, s, 1, pool_seed, slot_idx)[8:]
                    decrypt_chunk(k, 1, fblob)
                else:
                    blob = extract_2bit(f1, 4 + clen, s, 1, pool_seed, slot_idx)[4:]
                    decrypt_chunk(k, 1, blob)
                aes_key, scatter_seed, active_slot, matched = k, s, slot_idx, True
                break
            except Exception:
                continue
        if not matched:
            proc.stdout.close(); proc.wait()
            if conn: conn.close(); srv.close()
            raise ValueError("ACCESS DENIED: Invalid password or corrupted FractalVault stream.")

    comp_queue = queue.Queue(maxsize=1)
    result = {"sha256": "", "error": None}

    class QueueReader:
        def __init__(self): self.buf, self.eof = bytearray(), False
        def read(self, size=-1):
            while not self.eof and (size < 0 or len(self.buf) < size):
                item = comp_queue.get()
                if item is None: self.eof = True; break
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
                    tar.extractall(path=output_dir)
            result["sha256"] = hasher.hexdigest()
        except Exception as e:
            result["error"] = e

    worker = threading.Thread(target=consumer, daemon=True)
    worker.start()

    total_mkv = os.path.getsize(source_input) if (source_input and os.path.exists(source_input)) else 0
    total_mkv = os.path.getsize(source_input) if (source_input and os.path.exists(source_input)) else 0
    total_mkv = os.path.getsize(source_input) if (source_input and os.path.exists(source_input)) else 0
    frame_idx = 1
    expected_hash = ""
    current_frame = f1

    with Progress(SpinnerColumn(), BarColumn(), TransferSpeedColumn(), TimeElapsedColumn()) as progress:
        task = progress.add_task("Receiving & Decrypting...", total=None)
        while current_frame is not None:
            clen = int.from_bytes(extract_2bit(current_frame, 4, scatter_seed, frame_idx, pool_seed, active_slot), "big")
            if clen == 0:
                flen = int.from_bytes(extract_2bit(current_frame, 8, scatter_seed, frame_idx, pool_seed, active_slot)[4:], "big")
                fblob = extract_2bit(current_frame, 8 + flen, scatter_seed, frame_idx, pool_seed, active_slot)[8:]
                fplain = decrypt_chunk(aes_key, frame_idx, fblob) if is_encrypted else fblob
                expected_hash = json.loads(fplain.decode("utf-8"))["sha256"]
                break
            blob = extract_2bit(current_frame, 4 + clen, scatter_seed, frame_idx, pool_seed, active_slot)[4:]
            plain = decrypt_chunk(aes_key, frame_idx, blob) if is_encrypted else blob
            comp_queue.put(plain)
            frame_idx += 1
            progress.update(task, advance=len(plain))
            if progress_cb and total_mkv > 0: progress_cb(min(frame_idx * frame_bytes, total_mkv), total_mkv)
            if progress_cb and total_mkv > 0: progress_cb(min(frame_idx * frame_bytes, total_mkv), total_mkv)
            if progress_cb and total_mkv > 0: progress_cb(min(frame_idx * frame_bytes, total_mkv), total_mkv)
            current_frame = read_exact_frame()

    comp_queue.put(None)
    worker.join()
    proc.stdout.close()
    proc.wait()
    if conn: conn.close(); srv.close()

    if result["error"]: raise result["error"]
    if result["sha256"] != expected_hash: raise ValueError("SHA-256 HASH MISMATCH!")
    print(f"\n[VERIFIED] Live Stream Unlocked & SHA-256 Match: {result['sha256']}")

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("input", nargs="?", default=None)
    p.add_argument("output")
    p.add_argument("--listen", type=int, default=None, help="Listen on TCP port for direct LAN stream")
    p.add_argument("--password", "-p", default=None)
    args = p.parse_args()
    decode_stream(args.input, args.output, args.password, args.listen)
