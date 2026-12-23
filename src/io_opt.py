import os
import shutil
import subprocess
from pathlib import Path

INCOMPRESSIBLE_EXTS = {
    ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".flac",
    ".mp4", ".mkv", ".avi", ".mov", ".webm",
    ".jpg", ".jpeg", ".png", ".webp", ".gif",
    ".zip", ".7z", ".rar", ".gz", ".zst", ".xz",
}

BUFFER_16MB = 16 * 1024 * 1024

def should_skip_compression(input_path: Path | str) -> bool:
    p = Path(input_path)
    if p.is_file():
        return p.suffix.lower() in INCOMPRESSIBLE_EXTS

    total_bytes = 0
    media_bytes = 0
    for root, _, files in os.walk(p):
        for fname in files:
            fp = Path(root) / fname
            try:
                sz = fp.stat().st_size
            except OSError:
                continue
            total_bytes += sz
            if fp.suffix.lower() in INCOMPRESSIBLE_EXTS:
                media_bytes += sz

    if total_bytes == 0:
        return False
    return (media_bytes / total_bytes) >= 0.70

def build_fast_ffv1_cmd(
    output_mkv: Path | str,
    width: int,
    height: int,
    fps: int = 30,
    ffmpeg_bin: str = "ffmpeg",
) -> list[str]:
    threads = min(4, os.cpu_count() or 2)
    return [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel", "error",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}",
        "-r", str(fps),
        "-i", "pipe:0",
        "-c:v", "ffv1",
        "-level", "3",
        "-coder", "1",
        "-context", "1",
        "-g", "1",
        "-slices", "4",
        "-slicecrc", "0",
        "-threads", str(threads),
        "-flush_packets", "0",
        "-map_metadata", "-1",
        "-fflags", "+bitexact",
        "-flags:v", "+bitexact",
        str(output_mkv),
    ]

def open_buffered_ffmpeg(cmd: list[str]) -> subprocess.Popen:
    return subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=BUFFER_16MB,
    )

def check_preflight_storage(input_path: Path | str, output_mkv: Path | str) -> tuple[bool, str]:
    p = Path(input_path)
    if p.is_file():
        in_bytes = p.stat().st_size
    else:
        in_bytes = sum(
            (Path(r) / f).stat().st_size
            for r, _, files in os.walk(p)
            for f in files
        )

    est_mkv_bytes = int(in_bytes * 1.8)
    out_dir = Path(output_mkv).resolve().parent
    out_dir.mkdir(parents=True, exist_ok=True)
    free_bytes = shutil.disk_usage(out_dir).free

    if free_bytes < int(in_bytes * 2.1):
        need_gb = (in_bytes * 2.1) / (1024**3)
        have_gb = free_bytes / (1024**3)
        return False, f"Insufficient disk space: need ~{need_gb:.1f} GB free, only {have_gb:.1f} GB available."

    if os.name == "nt" and est_mkv_bytes >= (4 * 1024**3 - 1024):
        import ctypes
        drive = os.path.splitdrive(str(out_dir))[0] + "\\"
        fs_buf = ctypes.create_unicode_buffer(32)
        ctypes.windll.kernel32.GetVolumeInformationW(
            drive, None, 0, None, None, None, fs_buf, len(fs_buf)
        )
        if fs_buf.value.upper() == "FAT32":
            return False, f"Drive {drive} is formatted as FAT32 (4 GB max file size). Format as exFAT/NTFS or enable Opus Compact mode."

    return True, "OK"
