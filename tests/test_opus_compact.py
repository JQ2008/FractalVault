import subprocess
from pathlib import Path
from src.encoder import encode_path
from src.decoder import decode_stream

def test_opus_ultra_compact_roundtrip(tmp_path: Path):
    src_dir = tmp_path / "music_in"
    src_dir.mkdir()
    wav_file = src_dir / "sample_track.wav"

    # Generate 2 seconds of stereo 44.1kHz PCM audio (~352 KB)
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-ac", "2", "-ar", "44100", str(wav_file),
        ],
        check=True,
    )

    mkv_out = tmp_path / "opus_vault.mkv"
    extract_dir = tmp_path / "unlocked"
    pwd = "correct horse battery staple"

    encode_path(
        str(src_dir),
        str(mkv_out),
        width=640,
        height=360,
        password=pwd,
        opus_compact=True,
        opus_bitrate="48k",
    )

    decode_stream(str(mkv_out), str(extract_dir), password=pwd)

    extracted_opus = extract_dir / "music_in" / "sample_track.opus"
    assert extracted_opus.exists(), "Expected transcoded .opus file in unlocked output"
    assert extracted_opus.stat().st_size < wav_file.stat().st_size // 5
