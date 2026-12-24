import os
import hmac
import struct
import hashlib
import numpy as np
from argon2.low_level import hash_secret_raw, Type
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms

# Tuned for Intel Core i3: 64 MiB memory cost, 3 iterations, 2 parallel lanes
ARGON2_TIME_COST = 3
ARGON2_MEMORY_COST = 65536  # 64 MiB
ARGON2_PARALLELISM = 2
MASTER_KEY_LEN = 32


def secure_wipe(buffer: bytearray) -> None:
    """Overwrite a mutable bytearray in-place with zeros to limit RAM exposure."""
    if isinstance(buffer, bytearray):
        for i in range(len(buffer)):
            buffer[i] = 0


def _hkdf_expand(master_key: bytes, info: bytes, length: int) -> bytes:
    """Derive a domain-separated subkey using HKDF-SHA256."""
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=length,
        salt=None,
        info=info,
    )
    return hkdf.derive(master_key)


def derive_keys(password: str, salt: bytes) -> tuple[bytes, int]:
    """
    Derive a 256-bit AES key and an independent 128-bit CSPRNG scatter seed
    using Argon2id + HKDF-SHA256 domain separation.
    """
    pwd_buf = bytearray(password.encode("utf-8"))
    master_buf = bytearray()
    try:
        raw_master = hash_secret_raw(
            secret=bytes(pwd_buf),
            salt=salt,
            time_cost=ARGON2_TIME_COST,
            memory_cost=ARGON2_MEMORY_COST,
            parallelism=ARGON2_PARALLELISM,
            hash_len=MASTER_KEY_LEN,
            type=Type.ID,
        )
        master_buf = bytearray(raw_master)

        aes_key = _hkdf_expand(bytes(master_buf), b"fractalvault-v2-aes-gcm", 32)
        scatter_bytes = _hkdf_expand(bytes(master_buf), b"fractalvault-v2-csprng-seed", 16)
        scatter_seed = int.from_bytes(scatter_bytes, "big")

        return aes_key, scatter_seed
    finally:
        secure_wipe(pwd_buf)
        secure_wipe(master_buf)


def derive_session_id(aes_key: bytes, salt: bytes) -> bytes:
    """Derive a 16-byte vault session ID bound to the key and container salt."""
    return hmac.new(aes_key, b"fractalvault-v2-session|" + salt, hashlib.sha256).digest()[:16]


def _build_aad(frame_idx: int, session_id: bytes = b"", volume_tag: int = 0) -> bytes:
    """Construct authenticated associated data binding session, volume, and frame order."""
    return (
        b"FV2"
        + volume_tag.to_bytes(1, "big")
        + session_id
        + frame_idx.to_bytes(8, "big")
    )


def encrypt_chunk(
    aes_key: bytes,
    frame_idx: int,
    plaintext: bytes,
    session_id: bytes = b"",
    volume_tag: int = 0,
) -> bytes:
    """Encrypt a chunk with AES-256-GCM using a fresh 96-bit nonce and frame-bound AAD."""
    nonce = os.urandom(12)
    aad = _build_aad(frame_idx, session_id=session_id, volume_tag=volume_tag)
    ciphertext = AESGCM(aes_key).encrypt(nonce, plaintext, aad)
    return nonce + ciphertext


def decrypt_chunk(
    aes_key: bytes,
    frame_idx: int,
    blob: bytes,
    session_id: bytes = b"",
    volume_tag: int = 0,
) -> bytes:
    """Authenticate and decrypt a chunk; raises InvalidTag on tampering or frame reordering."""
    if len(blob) < 28:  # 12-byte nonce + 16-byte GCM tag minimum
        raise ValueError("Corrupted or truncated ciphertext chunk.")
    nonce = blob[:12]
    ciphertext = blob[12:]
    aad = _build_aad(frame_idx, session_id=session_id, volume_tag=volume_tag)
    return AESGCM(aes_key).decrypt(nonce, ciphertext, aad)


def get_scatter_indices(total_channels: int, scatter_seed: int, frame_idx: int) -> np.ndarray:
    """
    Generate a cryptographically secure chaotic pixel-channel permutation
    using ChaCha20 keystream key-sorting (replaces statistical PCG64).
    """
    key = hashlib.blake2b(
        scatter_seed.to_bytes(16, "big") + struct.pack("<Q", frame_idx),
        digest_size=32,
        person=b"FV_ChaChaPerm",
    ).digest()
    nonce = b"\x00" * 16
    cipher = Cipher(algorithms.ChaCha20(key, nonce), mode=None)
    encryptor = cipher.encryptor()
    stream = encryptor.update(b"\x00" * (total_channels * 8))
    keys = np.frombuffer(stream, dtype=np.uint64)
    return np.argsort(keys, kind="stable")


def generate_chaff(length: int) -> bytes:
    """Generate cryptographically uniform random chaff bytes for unused carrier capacity."""
    return os.urandom(length)
