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
    assert aes_key != scatter_seed.to_bytes(16, "big").ljust(32, b"\x00")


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


def test_stego_capacity_and_extract_bounds():
    import numpy as np
    from src.stego_codec import frame_capacity_bytes, extract_2bit

    cap_single = frame_capacity_bytes(64, 64, bits_per_channel=2, dual_mode=False)
    cap_dual = frame_capacity_bytes(64, 64, bits_per_channel=2, dual_mode=True)
    assert cap_single == (64 * 64 * 3 * 2) // 8
    assert cap_dual == cap_single // 2

    frame = np.zeros((64, 64, 3), dtype=np.uint8)
    with pytest.raises(ValueError):
        extract_2bit(frame, -1)
    with pytest.raises(ValueError):
        extract_2bit(frame, cap_single + 1)


def test_rs_fec_recovers_corrupted_bytes():
    from src.encoder import _rs_encode
    from src.decoder import _rs_decode

    payload = b"FractalVault FEC check payload 123456"
    encoded = bytearray(_rs_encode(payload))
    # Flip 8 bytes (within RSCodec(16) error correction limit)
    for i in range(0, 16, 2):
        encoded[i] ^= 0xFF
    assert _rs_decode(bytes(encoded)) == payload


def test_lan_handshake_valid_token():
    import socket, threading
    from src.encoder import _perform_client_handshake
    from src.decoder import _perform_server_handshake

    c_sock, s_sock = socket.socketpair()
    result = {}
    def server():
        result["dims"] = _perform_server_handshake(s_sock, "test-token-123")
    t = threading.Thread(target=server)
    t.start()
    try:
        _perform_client_handshake(c_sock, 128, 128, "test-token-123")
        t.join(timeout=5)
    finally:
        c_sock.close()
        s_sock.close()
    assert result["dims"] == (128, 128)


def test_lan_handshake_wrong_token_rejected():
    import socket, threading
    from src.encoder import _perform_client_handshake
    from src.decoder import _perform_server_handshake

    c_sock, s_sock = socket.socketpair()
    server_err = {}
    def server():
        try:
            _perform_server_handshake(s_sock, "right-token")
        except Exception as e:
            server_err["exc"] = e
    t = threading.Thread(target=server)
    t.start()
    try:
        with pytest.raises(PermissionError):
            _perform_client_handshake(c_sock, 128, 128, "wrong-token")
        t.join(timeout=5)
    finally:
        c_sock.close()
        s_sock.close()


def test_lan_handshake_missing_token_and_unsafe_dims():
    import socket, threading
    from src.encoder import _perform_client_handshake
    from src.decoder import _perform_server_handshake

    # Missing token when listener requires one
    c_sock, s_sock = socket.socketpair()
    err = {}
    def server_no_tok():
        try:
            _perform_server_handshake(s_sock, "required-token")
        except Exception as e:
            err["exc"] = e
    t = threading.Thread(target=server_no_tok)
    t.start()
    try:
        try:
            _perform_client_handshake(c_sock, 128, 128, None)
        except Exception:
            pass
        t.join(timeout=5)
    finally:
        c_sock.close()
        s_sock.close()
    assert isinstance(err.get("exc"), PermissionError)

    # Unsafe dimensions rejected
    c_sock, s_sock = socket.socketpair()
    err2 = {}
    def server_bad_dims():
        try:
            _perform_server_handshake(s_sock, None)
        except Exception as e:
            err2["exc"] = e
    t2 = threading.Thread(target=server_bad_dims)
    t2.start()
    try:
        _perform_client_handshake(c_sock, 16, 16, None)
        t2.join(timeout=5)
    finally:
        c_sock.close()
        s_sock.close()
    assert isinstance(err2.get("exc"), ValueError)
