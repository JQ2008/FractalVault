import os
import numpy as np
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

def derive_keys(password: str, salt: bytes) -> tuple[bytes, int]:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=40, salt=salt, iterations=600_000)
    material = kdf.derive(password.encode("utf-8"))
    return material[:32], int.from_bytes(material[32:40], "big")

def encrypt_chunk(aes_key: bytes, frame_idx: int, plaintext: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(aes_key).encrypt(nonce, plaintext, frame_idx.to_bytes(8, "big"))

def decrypt_chunk(aes_key: bytes, frame_idx: int, blob: bytes) -> bytes:
    return AESGCM(aes_key).decrypt(blob[:12], blob[12:], frame_idx.to_bytes(8, "big"))

def get_scatter_indices(total_channels: int, scatter_seed: int, frame_idx: int) -> np.ndarray:
    rng = np.random.Generator(np.random.PCG64([scatter_seed, frame_idx]))
    return rng.permutation(total_channels)
