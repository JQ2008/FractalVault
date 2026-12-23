import hashlib
import json
import os
import struct
import tarfile
from pathlib import Path
from typing import Callable, Optional

import zstandard as zstd

from src.crypto_engine import decrypt_chunk, derive_keys, derive_session_id, encrypt_chunk
from src.io_opt import BUFFER_16MB, should_skip_compression
from src.media_compact import stream_folder_to_tar_compact

MAGIC_FVAULT = b"FVAULT01"
CHUNK_SIZE = 65536


def pack_raw_vault(
    input_path: str | Path,
    output_fvault: str | Path,
    password: str,
    opus_compact: bool = False,
    opus_bitrate: str = "48k",
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> Path:
    """
    Packs a file or folder directly into an encrypted `.fvault` archive
    (Argon2id + HKDF-SHA256 + AES-256-GCM) with zero video steganography bloat.
    """
    if not password:
        raise ValueError("Raw Compact Vault (.fvault) requires a password.")
    src = Path(input_path)
    if not src.exists():
        raise FileNotFoundError(f"Input not found: {src}")

    out = Path(output_fvault)
    salt = os.urandom(16)
    aes_key, _ = derive_keys(password, salt)
    session_id = derive_session_id(aes_key, salt)

    header = json.dumps({
        "magic": "FVAULT_RAW",
        "version": "2.0",
        "salt": salt.hex(),
        "opus_compact": opus_compact,
    }).encode("utf-8")

    zstd_level = 1 if should_skip_compression(src) else 3
    cctx = zstd.ZstdCompressor(level=zstd_level, threads=-1)

    hasher = hashlib.sha256()
    buf = bytearray()
    chunk_idx = 0

    with open(out, "wb", buffering=BUFFER_16MB) as f_out:
        f_out.write(MAGIC_FVAULT)
        f_out.write(struct.pack(">I", len(header)))
        f_out.write(header)

        def flush_chunks(force: bool = False):
            nonlocal chunk_idx
            while len(buf) >= CHUNK_SIZE or (force and len(buf) > 0):
                take = min(len(buf), CHUNK_SIZE)
                plain = bytes(buf[:take])
                del buf[:take]
                blob = encrypt_chunk(aes_key, chunk_idx, plain, session_id=session_id, volume_tag=1)
                f_out.write(struct.pack(">I", len(blob)))
                f_out.write(blob)
                chunk_idx += 1

        class ChunkSink:
            def write(self, data: bytes) -> int:
                buf.extend(data)
                flush_chunks(force=False)
                return len(data)

            def flush(self):
                flush_chunks(force=False)

        class TarHash:
            def write(self, data: bytes) -> int:
                hasher.update(data)
                compressor.write(data)
                return len(data)

            def flush(self):
                pass

        with cctx.stream_writer(ChunkSink()) as compressor:
            with tarfile.open(fileobj=TarHash(), mode="w|") as tar:
                if opus_compact:
                    stream_folder_to_tar_compact(src, tar, opus_compact=True, opus_bitrate=opus_bitrate)
                else:
                    tar.add(src, arcname=src.name)

        flush_chunks(force=True)

        # Write authenticated EOF trailer with SHA-256 digest
        eof_plain = json.dumps({"sha256": hasher.hexdigest()}).encode("utf-8")
        eof_blob = encrypt_chunk(aes_key, chunk_idx, eof_plain, session_id=session_id, volume_tag=1)
        f_out.write(struct.pack(">II", 0, len(eof_blob)))
        f_out.write(eof_blob)

    if progress_cb:
        sz = out.stat().st_size
        progress_cb(sz, sz)
    return out


def unpack_raw_vault(
    fvault_path: str | Path,
    output_dir: str | Path,
    password: str,
) -> str:
    """Decrypts, authenticates, decompresses, and extracts a `.fvault` archive."""
    if not password:
        raise ValueError("Password is required to unlock a .fvault archive.")
    src = Path(fvault_path)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    with open(src, "rb", buffering=BUFFER_16MB) as f_in:
        magic = f_in.read(8)
        if magic != MAGIC_FVAULT:
            raise ValueError("Invalid .fvault file header!")
        hlen = struct.unpack(">I", f_in.read(4))[0]
        meta = json.loads(f_in.read(hlen).decode("utf-8"))

        salt = bytes.fromhex(meta["salt"])
        aes_key, _ = derive_keys(password, salt)
        session_id = derive_session_id(aes_key, salt)

        dctx = zstd.ZstdDecompressor()
        hasher = hashlib.sha256()
        chunk_idx = 0
        expected_sha256 = ""

        def plaintext_iter():
            nonlocal chunk_idx, expected_sha256
            while True:
                hdr = f_in.read(4)
                if not hdr:
                    raise EOFError("Unexpected EOF in .fvault stream.")
                clen = struct.unpack(">I", hdr)[0]
                if clen == 0:
                    flen = struct.unpack(">I", f_in.read(4))[0]
                    fblob = f_in.read(flen)
                    fplain = decrypt_chunk(aes_key, chunk_idx, fblob, session_id=session_id, volume_tag=1)
                    expected_sha256 = json.loads(fplain.decode("utf-8"))["sha256"]
                    break
                blob = f_in.read(clen)
                plain = decrypt_chunk(aes_key, chunk_idx, blob, session_id=session_id, volume_tag=1)
                chunk_idx += 1
                yield plain

        class IterStream:
            def __init__(self, it):
                self._it = iter(it)
                self._buf = bytearray()

            def read(self, size: int = -1) -> bytes:
                while size < 0 or len(self._buf) < size:
                    try:
                        self._buf.extend(next(self._it))
                    except StopIteration:
                        break
                if size < 0 or size >= len(self._buf):
                    res = bytes(self._buf)
                    self._buf.clear()
                    return res
                res = bytes(self._buf[:size])
                del self._buf[:size]
                return res

        with dctx.stream_reader(IterStream(plaintext_iter())) as reader:
            class HashReader:
                def read(self, size: int = -1) -> bytes:
                    data = reader.read(size)
                    if data:
                        hasher.update(data)
                    return data

            with tarfile.open(fileobj=HashReader(), mode="r|") as tar:
                tar.extractall(path=out_dir, filter="data")

    if hasher.hexdigest() != expected_sha256:
        raise ValueError("SHA-256 verification failed on extracted .fvault archive!")
    return expected_sha256
