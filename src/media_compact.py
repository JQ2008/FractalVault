import io
import os
import subprocess
import tarfile
from pathlib import Path
from typing import Callable, Optional

AUDIO_EXTENSIONS = {
    ".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".wma", ".aiff", ".alac"
}

def transcode_audio_to_opus_bytes(
    filepath: Path | str,
    bitrate: str = "48k",
    ffmpeg_bin: str = "ffmpeg",
) -> bytes:
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel", "error",
        "-i", str(filepath),
        "-vn",
        "-c:a", "libopus",
        "-b:a", bitrate,
        "-vbr", "on",
        "-compression_level", "5",
        "-application", "audio",
        "-f", "opus",
        "pipe:1",
    ]
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Opus transcode failed for {Path(filepath).name}: {err}")
    return proc.stdout

def stream_folder_to_tar_compact(
    root_dir: Path | str,
    tar_obj: tarfile.TarFile,
    opus_compact: bool = True,
    opus_bitrate: str = "48k",
    progress_cb: Optional[Callable[[str, int, int], None]] = None,
) -> tuple[int, int]:
    root_dir = Path(root_dir).resolve()
    orig_total = 0
    packed_total = 0

    if root_dir.is_file():
        files_to_pack = [(root_dir.parent, root_dir.name)]
        base_dir = root_dir.parent
    else:
        base_dir = root_dir.parent
        files_to_pack = []
        for current_root, dirs, files in os.walk(root_dir):
            dirs.sort()
            files.sort()
            for fname in files:
                files_to_pack.append((Path(current_root), fname))

    for current_root, fname in files_to_pack:
        full_path = Path(current_root) / fname
        rel_path = full_path.relative_to(base_dir)
        orig_size = full_path.stat().st_size
        orig_total += orig_size

        if opus_compact and full_path.suffix.lower() in AUDIO_EXTENSIONS:
            try:
                opus_bytes = transcode_audio_to_opus_bytes(
                    full_path, bitrate=opus_bitrate
                )
                arcname = str(rel_path.with_suffix(".opus")).replace("\\", "/")
                info = tarfile.TarInfo(name=arcname)
                info.size = len(opus_bytes)
                info.mtime = int(full_path.stat().st_mtime)
                tar_obj.addfile(info, io.BytesIO(opus_bytes))
                packed_total += len(opus_bytes)
            except RuntimeError:
                arcname = str(rel_path).replace("\\", "/")
                tar_obj.add(full_path, arcname=arcname, recursive=False)
                packed_total += orig_size
        else:
            arcname = str(rel_path).replace("\\", "/")
            tar_obj.add(full_path, arcname=arcname, recursive=False)
            packed_total += orig_size

        if progress_cb:
            progress_cb(fname, orig_total, packed_total)

    return orig_total, packed_total
