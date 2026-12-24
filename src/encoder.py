import os, hmac, json, queue, socket, hashlib, tarfile, argparse, threading, subprocess
import zstandard as zstd
from reedsolo import RSCodec
from rich.progress import Progress, SpinnerColumn, BarColumn, TransferSpeedColumn, TimeElapsedColumn
from src.fractal_gen import generate_julia_frame
from src.stego_codec import embed_2bit, frame_capacity_bytes, is_prime_sync_frame, compute_sync_anchor
from src.crypto_engine import derive_keys, derive_session_id, encrypt_chunk

RS_PARITY_BYTES = 16
MAX_STREAM_DIM = 7680
from src.media_compact import stream_folder_to_tar_compact
from src.io_opt import (
    should_skip_compression,
    build_fast_ffv1_cmd,
    open_buffered_ffmpeg,
    check_preflight_storage,
)


def _rs_encode(data: bytes) -> bytes:
    return bytes(RSCodec(RS_PARITY_BYTES).encode(data))

def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Listener closed connection during handshake.")
        buf.extend(chunk)
    return bytes(buf)

def _perform_client_handshake(sock: socket.socket, width: int, height: int, stream_token: str | None) -> None:
    sock.settimeout(30)
    client_nonce = os.urandom(16)
    has_auth = 1 if stream_token else 0
    sock.sendall(b"FV2H" + has_auth.to_bytes(1, "big") + client_nonce)
    resp = _recv_exact(sock, 48)
    server_nonce = resp[:16]
    server_mac = resp[16:48]
    if stream_token:
        key = stream_token.encode("utf-8")
        expected_server_mac = hmac.new(key, b"SERVER|" + client_nonce + server_nonce, hashlib.sha256).digest()
        if not hmac.compare_digest(server_mac, expected_server_mac):
            raise PermissionError("LAN Stream Authentication Failed: Invalid listener stream token!")
        client_mac = hmac.new(key, b"CLIENT|" + server_nonce + client_nonce, hashlib.sha256).digest()
    else:
        client_mac = b"\x00" * 32
    sock.sendall(client_mac + width.to_bytes(4, "big") + height.to_bytes(4, "big"))

def start_stream_producer(input_path: str, payload_cap: int, opus_compact: bool = False, opus_bitrate: str = '48k'):
    q = queue.Queue(maxsize=1)
    stats = {"raw_bytes": 0, "sha256": "", "error": None}
    def worker():
        hasher = hashlib.sha256()
        zstd_level = 1 if should_skip_compression(input_path) else 3
        cctx = zstd.ZstdCompressor(level=zstd_level, threads=-1)

        buf = bytearray()
        class Sink:
            def write(self, data: bytes):
                buf.extend(data)
                while len(buf) >= payload_cap:
                    q.put(bytes(buf[:payload_cap]))
                    del buf[:payload_cap]
                return len(data)
            def flush(self): pass
        class TarHash:
            def write(self, data: bytes):
                hasher.update(data)
                stats["raw_bytes"] += len(data)
                compressor.write(data)
                return len(data)
            def flush(self): pass
        try:
            with cctx.stream_writer(Sink()) as compressor:
                with tarfile.open(fileobj=TarHash(), mode="w|") as tar:
                    if opus_compact:
                        stream_folder_to_tar_compact(input_path, tar, opus_compact=True, opus_bitrate=opus_bitrate)
                    else:
                        tar.add(input_path, arcname=os.path.basename(os.path.abspath(input_path)))
            if buf:
                q.put(bytes(buf))
            stats["sha256"] = hasher.hexdigest()
        except Exception as e:
            stats["error"] = e
        finally:
            q.put(None)
    t = threading.Thread(target=worker, daemon=True)
    t.start()
    return q, stats, t

def _get_size(p):
    if not p or not os.path.exists(p): return 0
    if os.path.isfile(p): return os.path.getsize(p)
    return sum(os.path.getsize(os.path.join(r, fn)) for r, _, fns in os.walk(p) for fn in fns)

def encode_path(input_path: str, output_target: str, width: int = 1920, height: int = 1080, password: str = None, decoy_path: str = None, decoy_password: str = None, stream_mode: bool = False, progress_cb=None, stream_token: str = None, opus_compact: bool = False, opus_bitrate: str = '48k'):
    if not os.path.exists(input_path):
        raise FileNotFoundError(f"Input not found: {input_path}")
    if not stream_mode:
        ok, msg = check_preflight_storage(input_path, output_target)
        if not ok:
            raise RuntimeError(msg)

    dual_mode = decoy_path is not None
    if dual_mode and (not password or not decoy_password):
        raise ValueError("Dual-volume mode requires both --password and --decoy-password!")

    vault_seed = int.from_bytes(os.urandom(8), "big")
    pool_seed = None
    salt_real = os.urandom(16) if password else None
    key_real, seed_real = derive_keys(password, salt_real) if password else (None, None)
    sid_real = derive_session_id(key_real, salt_real) if password else b""
    salt_decoy = os.urandom(16) if password else None
    key_decoy, seed_decoy = derive_keys(decoy_password, salt_decoy) if dual_mode else (None, None)
    sid_decoy = derive_session_id(key_decoy, salt_decoy) if dual_mode else b""

    overhead = 4 + 16 + RS_PARITY_BYTES + (28 if password else 0)
    payload_cap = frame_capacity_bytes(width, height, 2, dual_mode=True) - overhead
    q_real, stats_real, t_real = start_stream_producer(input_path, payload_cap, opus_compact=opus_compact, opus_bitrate=opus_bitrate)
    q_decoy, stats_decoy, t_decoy = start_stream_producer(decoy_path, payload_cap) if dual_mode else (None, None, None)

    sock = None
    if stream_mode:
        host, port_str = output_target.split(":")
        sock = socket.create_connection((host, int(port_str)), timeout=30)
        sock.settimeout(30)
        _perform_client_handshake(sock, width, height, stream_token)
        ffmpeg_out = ["-f", "matroska", "pipe:1"]
        ffmpeg_stdout = subprocess.PIPE
    else:
        ffmpeg_out = [output_target]
        ffmpeg_stdout = None

    if stream_mode:
        ffmpeg_cmd = [
            "ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-vcodec", "rawvideo",
            "-s", f"{width}x{height}", "-pix_fmt", "rgb24", "-r", "30", "-i", "-",
            "-map_metadata", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact",
            "-c:v", "ffv1", "-level", "3", "-slices", "4", "-slicecrc", "0", "-threads", "4",
            "-f", "matroska", "pipe:1"
        ]
        proc = subprocess.Popen(ffmpeg_cmd, stdin=subprocess.PIPE, stdout=ffmpeg_stdout, bufsize=16 * 1024 * 1024)
    else:
        ffmpeg_cmd = build_fast_ffv1_cmd(output_target, width, height, fps=30)
        proc = open_buffered_ffmpeg(ffmpeg_cmd)


    net_bytes = {"sent": 0}
    def socket_pump():
        while True:
            data = proc.stdout.read(65536)
            if not data: break
            sock.sendall(data)
            net_bytes["sent"] += len(data)
        sock.shutdown(socket.SHUT_WR)

    pump_thread = threading.Thread(target=socket_pump, daemon=True) if stream_mode else None
    if pump_thread:
        pump_thread.start()

    f0 = generate_julia_frame(width, height, 0, vault_seed=vault_seed)
    header_raw = json.dumps({
        "magic": "FRACTALVAULT", "version": "2.1", "prime_math": True, "width": width, "height": height,
        "vault_seed": vault_seed, "adaptive": True, "fec_parity": RS_PARITY_BYTES,
        "encrypted": bool(password),
        "salts": [salt_decoy.hex(), salt_real.hex()] if password else []
    }).encode("utf-8")
    header_fec = _rs_encode(header_raw)
    header_len_fec = _rs_encode(len(header_raw).to_bytes(4, "big"))
    embed_2bit(f0, header_len_fec + header_fec, adaptive=False, use_slots=False)
    proc.stdin.write(f0.tobytes())

    total_est = max(1, _get_size(input_path) + _get_size(decoy_path))
    done_est = 0
    frame_idx = 1
    real_done, decoy_done = False, not dual_mode
    real_eof_sent, decoy_eof_sent = False, not dual_mode

    with Progress(SpinnerColumn(), BarColumn(), TransferSpeedColumn(), TimeElapsedColumn()) as progress:
        task = progress.add_task(f"Beaming LAN Stream -> {output_target}" if stream_mode else "Encoding v2.0...", total=None)
        while not (real_eof_sent and decoy_eof_sent):
            frame = generate_julia_frame(width, height, frame_idx, vault_seed=vault_seed)
            if not dual_mode:
                embed_2bit(frame, b"", None, frame_idx, None, slot=0, adaptive=True, prime_affine=True, use_slots=True)
            if dual_mode and not decoy_eof_sent:
                c_dec = q_decoy.get() if not decoy_done else None
                if c_dec is not None:
                    blob = encrypt_chunk(key_decoy, frame_idx, c_dec, session_id=sid_decoy, volume_tag=0)
                    sync_prefix = compute_sync_anchor(vault_seed, frame_idx, 0) if is_prime_sync_frame(frame_idx) else b""
                    hdr_fec = _rs_encode(len(blob).to_bytes(4, "big"))
                    embed_2bit(frame, sync_prefix + hdr_fec + blob, seed_decoy, frame_idx, pool_seed, slot=0, adaptive=True, prime_affine=True)
                    progress.update(task, advance=len(c_dec))
                    done_est += len(c_dec)
                    if progress_cb: progress_cb(min(done_est, total_est), total_est)
                else:
                    decoy_done = True
                    f_plain = json.dumps({"sha256": stats_decoy["sha256"]}).encode("utf-8")
                    f_blob = encrypt_chunk(key_decoy, frame_idx, f_plain, session_id=sid_decoy, volume_tag=0)
                    sync_prefix = compute_sync_anchor(vault_seed, frame_idx, 0) if is_prime_sync_frame(frame_idx) else b""
                    eof_hdr_fec = _rs_encode((0).to_bytes(4, "big")) + _rs_encode(len(f_blob).to_bytes(4, "big"))
                    embed_2bit(frame, sync_prefix + eof_hdr_fec + f_blob, seed_decoy, frame_idx, pool_seed, slot=0, adaptive=True, prime_affine=True)
                    decoy_eof_sent = True

            if not real_eof_sent:
                c_real = q_real.get() if not real_done else None
                if c_real is not None:
                    blob = encrypt_chunk(key_real, frame_idx, c_real, session_id=sid_real, volume_tag=1) if password else c_real
                    sync_prefix = compute_sync_anchor(vault_seed, frame_idx, 1) if is_prime_sync_frame(frame_idx) else b""
                    hdr_fec = _rs_encode(len(blob).to_bytes(4, "big"))
                    embed_2bit(frame, sync_prefix + hdr_fec + blob, seed_real, frame_idx, pool_seed, slot=1, adaptive=True, prime_affine=True)
                    progress.update(task, advance=len(c_real))
                    done_est += len(c_real)
                    if progress_cb: progress_cb(min(done_est, total_est), total_est)
                else:
                    real_done = True
                    f_plain = json.dumps({"sha256": stats_real["sha256"]}).encode("utf-8")
                    f_blob = encrypt_chunk(key_real, frame_idx, f_plain, session_id=sid_real, volume_tag=1) if password else f_plain
                    sync_prefix = compute_sync_anchor(vault_seed, frame_idx, 1) if is_prime_sync_frame(frame_idx) else b""
                    eof_hdr_fec = _rs_encode((0).to_bytes(4, "big")) + _rs_encode(len(f_blob).to_bytes(4, "big"))
                    embed_2bit(frame, sync_prefix + eof_hdr_fec + f_blob, seed_real, frame_idx, pool_seed, slot=1, adaptive=True, prime_affine=True)
                    real_eof_sent = True

            proc.stdin.write(frame.tobytes())
            frame_idx += 1

    t_real.join()
    if t_decoy: t_decoy.join()
    proc.stdin.close()
    if pump_thread: pump_thread.join()
    proc.wait()
    if sock: sock.close()
    if stats_real["error"]: raise stats_real["error"]
    if stream_mode:
        print(f"\n[OK] Authenticated LAN Stream Complete -> {output_target} ({net_bytes['sent']/(1024*1024):.2f} MB over TCP | 0 MB Disk Used)")
    else:
        print(f"\n[OK] Hardened v2.0 Vault Saved -> {output_target} ({os.path.getsize(output_target)/(1024*1024):.2f} MB | {frame_idx} frames)")

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("input")
    p.add_argument("output", nargs="?", default=None)
    p.add_argument("--stream-to", default=None, help="Target IP:PORT for zero-disk LAN transfer")
    p.add_argument("--stream-token", default=None, help="Shared secret token for mutual HMAC-SHA256 stream authentication")
    p.add_argument("--4k", dest="use_4k", action="store_true")
    p.add_argument("--password", "-p", default=None)
    p.add_argument("--decoy", default=None)
    p.add_argument("--decoy-password", default=None)
    p.add_argument("--opus-compact", action="store_true", help="Shrink audio files in RAM to Opus before packing")
    p.add_argument("--opus-bitrate", default="48k", help="Target Opus bitrate (default: 48k)")
    args = p.parse_args()
    w, h = (3840, 2160) if args.use_4k else (1920, 1080)
    if args.stream_to:
        encode_path(args.input, args.stream_to, w, h, args.password, args.decoy, args.decoy_password, stream_mode=True, stream_token=args.stream_token, opus_compact=args.opus_compact, opus_bitrate=args.opus_bitrate)
    elif args.output:
        encode_path(args.input, args.output, w, h, args.password, args.decoy, args.decoy_password, stream_mode=False, opus_compact=args.opus_compact, opus_bitrate=args.opus_bitrate)
    else:
        p.error("Provide an output .mkv filename or --stream-to IP:PORT")
