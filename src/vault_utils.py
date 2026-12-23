import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from src.decoder import decode_stream


class KeepAwake:
    """Context manager preventing Windows or Linux from entering sleep mode during long encodes."""

    def __init__(self):
        self._proc: Optional[subprocess.Popen] = None

    def __enter__(self):
        if os.name == "nt":
            # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
        elif shutil.which("systemd-inhibit"):
            try:
                self._proc = subprocess.Popen(
                    [
                        "systemd-inhibit",
                        "--what=idle:sleep",
                        "--who=FractalVault",
                        "--why=Encoding encrypted fractal vault",
                        "sleep",
                        "86400",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                self._proc = None
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if os.name == "nt":
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        if self._proc is not None:
            self._proc.terminate()
            self._proc.wait(timeout=2)
            self._proc = None


def mux_cover_audio(
    mkv_path: str | Path,
    audio_path: Optional[str | Path] = None,
    ffmpeg_bin: str = "ffmpeg",
) -> Path:
    """
    Muxes a playable cover audio track (user .mp3/.wav or procedural ambient synth)
    into the .mkv container using `-c:v copy` so FFV1 video pixels remain bit-exact.
    """
    mkv = Path(mkv_path)
    tmp_out = mkv.with_name(f"{mkv.stem}_muxed.mkv")

    if audio_path and Path(audio_path).exists():
        cmd = [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel", "error",
            "-i", str(mkv),
            "-stream_loop", "-1",
            "-i", str(audio_path),
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "libopus",
            "-b:a", "64k",
            "-shortest",
            str(tmp_out),
        ]
    else:
        # Procedural gentle dual-sine ambient drone matching video duration
        cmd = [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel", "error",
            "-i", str(mkv),
            "-f", "lavfi",
            "-i", "aevalsrc=0.12*sin(2*PI*174*t)+0.08*sin(2*PI*261.63*t):s=44100:c=stereo",
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "libopus",
            "-b:a", "48k",
            "-shortest",
            str(tmp_out),
        ]

    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if proc.returncode != 0:
        if tmp_out.exists():
            tmp_out.unlink()
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Cover audio muxing failed: {err}")

    tmp_out.replace(mkv)
    return mkv


SHARD_PRESETS_MB = {
    "cd": 690,
    "fat32": 2048,
    "dvd": 4300,
}


def split_file_into_shards(
    file_path: str | Path,
    chunk_size_mb: int = 2048,
    remove_original: bool = False,
) -> Path:
    """
    Splits a large .mkv vault into fixed-size shards (`Part_001.fvpart`, ...)
    plus a JSON manifest with per-shard SHA-256 checksums.
    """
    src = Path(file_path)
    chunk_bytes = int(chunk_size_mb * 1024 * 1024)
    manifest_path = src.with_name(f"{src.stem}.fvmanifest.json")

    shards = []
    full_hasher = hashlib.sha256()
    idx = 1

    with open(src, "rb") as f:
        while True:
            data = f.read(chunk_bytes)
            if not data:
                break
            full_hasher.update(data)
            part_name = f"{src.stem}.part{idx:03d}.fvpart"
            part_path = src.with_name(part_name)
            part_path.write_bytes(data)
            shards.append({
                "index": idx,
                "filename": part_name,
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            })
            idx += 1

    manifest = {
        "original_filename": src.name,
        "total_size": src.stat().st_size,
        "full_sha256": full_hasher.hexdigest(),
        "shard_count": len(shards),
        "shards": shards,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2))

    if remove_original:
        src.unlink()

    return manifest_path


def reassemble_shards(manifest_path: str | Path, output_path: Optional[str | Path] = None) -> Path:
    """Verifies every shard's SHA-256 and reconstructs the exact original .mkv vault."""
    mpath = Path(manifest_path)
    manifest = json.loads(mpath.read_text())
    out = Path(output_path) if output_path else mpath.with_name(manifest["original_filename"])

    full_hasher = hashlib.sha256()
    with open(out, "wb") as out_f:
        for shard in manifest["shards"]:
            part_path = mpath.parent / shard["filename"]
            if not part_path.exists():
                raise FileNotFoundError(f"Missing vault shard: {shard['filename']}")
            data = part_path.read_bytes()
            if hashlib.sha256(data).hexdigest() != shard["sha256"]:
                raise ValueError(f"Corrupted vault shard (SHA-256 mismatch): {shard['filename']}")
            full_hasher.update(data)
            out_f.write(data)

    if full_hasher.hexdigest() != manifest["full_sha256"]:
        raise ValueError("Reassembled vault failed full SHA-256 verification!")

    return out


def verify_vault_integrity(mkv_path: str | Path, password: Optional[str] = None, progress_cb=None) -> bool:
    """
    Dry-run vault verification: checks Reed-Solomon FEC, prime sync checkpoints,
    AES-256-GCM authentication tags, and final SHA-256 without keeping extracted files.
    """
    with tempfile.TemporaryDirectory(prefix="fv_verify_") as tmp_dir:
        decode_stream(str(mkv_path), tmp_dir, password=password, progress_cb=progress_cb)
    return True
