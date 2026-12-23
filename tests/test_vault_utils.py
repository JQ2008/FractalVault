from pathlib import Path
from src.encoder import encode_path
from src.vault_utils import (
    mux_cover_audio,
    split_file_into_shards,
    reassemble_shards,
    verify_vault_integrity,
)

def test_cover_audio_sharding_and_verify(tmp_path: Path):
    secret = tmp_path / "secret.txt"
    secret.write_text("FractalVault v1.2.0 Sharding & Cover Audio Integrity Test")

    mkv = tmp_path / "vault.mkv"
    pwd = "test-vault-password-123"
    encode_path(str(secret), str(mkv), width=640, height=360, password=pwd)

    # 1. Mux procedural playable ambient cover audio while preserving FFV1 pixels
    mux_cover_audio(mkv)
    assert mkv.exists()

    # 2. Split into tiny shards and reassemble with SHA-256 verification
    manifest = split_file_into_shards(mkv, chunk_size_mb=1, remove_original=True)
    assert not mkv.exists()
    rebuilt = reassemble_shards(manifest)
    assert rebuilt.exists()

    # 3. Dry-run verify entire vault
    assert verify_vault_integrity(rebuilt, password=pwd) is True
