import pytest
from pathlib import Path
from src.raw_vault import pack_raw_vault, unpack_raw_vault

def test_raw_vault_roundtrip_and_wrong_password(tmp_path: Path):
    src_dir = tmp_path / "docs"
    src_dir.mkdir()
    (src_dir / "notes.txt").write_text("Zero-bloat .fvault encrypted container test!" * 100)

    vault_file = tmp_path / "compact.fvault"
    out_dir = tmp_path / "restored"
    pwd = "ultra-compact-password-99"

    pack_raw_vault(src_dir, vault_file, password=pwd)
    assert vault_file.exists()

    with pytest.raises(Exception):
        unpack_raw_vault(vault_file, out_dir, password="wrong-password")

    sha = unpack_raw_vault(vault_file, out_dir, password=pwd)
    assert len(sha) == 64
    assert (out_dir / "docs" / "notes.txt").read_text().startswith("Zero-bloat .fvault")
