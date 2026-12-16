import os
import sys
import pytest
import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src import crypto_engine as ce
from src.fractal_gen import generate_julia_frame
from src.stego_codec import embed_2bit, extract_2bit
from src.encoder import encode_path
from src.decoder import decode_stream


def test_argon2id_hkdf_domain_separation():
    """Verify Argon2id + HKDF produces independent AES keys and PCG64 seeds."""
    salt = os.urandom(16)
    aes_key, scatter_seed = ce.derive_keys("StrongCollegePass2026!", salt)
    assert len(aes_key) == 32
    assert isinstance(scatter_seed, int)
    assert aes_key != scatter_seed.to_bytes(8, "big").ljust(32, b"\x00")


def test_frame_and_session_aad_replay_protection():
    """Verify AES-256-GCM rejects frame reordering, cross-volume swaps, and cross-vault replay."""
    salt = os.urandom(16)
    key, _ = ce.derive_keys("ReplayTestPass!", salt)
    sid = ce.derive_session_id(key, salt)

    ct = ce.encrypt_chunk(key, frame_idx=1, plaintext=b"authentic frame 1", session_id=sid, volume_tag=1)
    assert ce.decrypt_chunk(key, frame_idx=1, blob=ct, session_id=sid, volume_tag=1) == b"authentic frame 1"

    # Frame index swap (replay attack) must fail
    with pytest.raises(Exception):
        ce.decrypt_chunk(key, frame_idx=2, blob=ct, session_id=sid, volume_tag=1)

    # Volume slot swap (decoy vs hidden) must fail
    with pytest.raises(Exception):
        ce.decrypt_chunk(key, frame_idx=1, blob=ct, session_id=sid, volume_tag=0)

    # Cross-session replay must fail
    fake_sid = os.urandom(16)
    with pytest.raises(Exception):
        ce.decrypt_chunk(key, frame_idx=1, blob=ct, session_id=fake_sid, volume_tag=1)


def test_edge_adaptive_stego_and_chaff_entropy():
    """Verify edge-adaptive LSB embedding recovers exact payloads and leaves no null-byte padding."""
    frame = generate_julia_frame(320, 180, frame_idx=0, vault_seed=123456789)
    secret = b"High-chaos fractal boundary payload"
    stego = embed_2bit(frame.copy(), secret, scatter_seed=777, frame_idx=0, pool_seed=888, slot=1, adaptive=True)

    recovered = extract_2bit(stego, len(secret), scatter_seed=777, frame_idx=0, pool_seed=888, slot=1, adaptive=True)
    assert recovered == secret

    # Extract full slot capacity and confirm unused tail has high entropy (random chaff, not all zeros)
    tail = extract_2bit(stego, 512, scatter_seed=777, frame_idx=0, pool_seed=888, slot=1, adaptive=True)[len(secret):]
    assert tail != b"\x00" * len(tail)


def test_end_to_end_dual_volume_and_wrong_password(tmp_path):
    """Verify dual-volume plausible deniability and clean rejection of invalid passwords."""
    real_file = tmp_path / "hidden_research.txt"
    decoy_file = tmp_path / "public_notes.txt"
    real_file.write_text("Confidential cryptography research notes.")
    decoy_file.write_text("Intro to biology study guide.")

    vault_mkv = tmp_path / "vault_v2.mkv"
    encode_path(
        str(real_file),
        str(vault_mkv),
        width=320,
        height=180,
        password="HiddenVolumePass!",
        decoy_path=str(decoy_file),
        decoy_password="DecoyVolumePass!",
    )

    # Wrong password must fail cleanly
    with pytest.raises(ValueError, match="ACCESS DENIED"):
        decode_stream(str(vault_mkv), str(tmp_path / "bad_out"), password="WrongPassword123!")

    # Decoy password unlocks only the decoy file
    decoy_out = tmp_path / "decoy_out"
    decode_stream(str(vault_mkv), str(decoy_out), password="DecoyVolumePass!")
    assert (decoy_out / "public_notes.txt").read_text() == "Intro to biology study guide."
    assert not (decoy_out / "hidden_research.txt").exists()

    # Real password unlocks only the hidden file
    real_out = tmp_path / "real_out"
    decode_stream(str(vault_mkv), str(real_out), password="HiddenVolumePass!")
    assert (real_out / "hidden_research.txt").read_text() == "Confidential cryptography research notes."
    assert not (real_out / "public_notes.txt").exists()
