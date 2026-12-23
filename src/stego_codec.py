import hashlib
import struct
import numpy as np
from numba import njit, prange
from src.crypto_engine import get_scatter_indices, generate_chaff
from src.fractal_gen import compute_edge_complexity, is_prime_u64


@njit(cache=True)
def largest_prime_leq(n: int) -> int:
    """Finds the largest prime <= n."""
    if n <= 2:
        return 2
    candidate = n if (n & 1) == 1 else n - 1
    while candidate > 2:
        if is_prime_u64(candidate):
            return candidate
        candidate -= 2
    return 2


@njit(cache=True)
def _prime_affine_perm(n: int, p: int, a: int, b: int) -> np.ndarray:
    """Bijective O(1)-auxiliary-memory affine permutation f(x) = (a*x + b) mod p."""
    out = np.empty(n, dtype=np.int64)
    for x in prange(p):
        out[x] = (a * x + b) % p
    for x in range(p, n):
        out[x] = x
    return out


def get_prime_affine_indices(n: int, scatter_seed: int, frame_idx: int) -> np.ndarray:
    """Derives key-seeded prime affine parameters (p, a, b) and computes bijective permutation."""
    if n <= 2:
        return np.arange(n, dtype=np.int64)
    p = largest_prime_leq(n)
    seed_bytes = str(scatter_seed).encode("utf-8") + struct.pack("<Q", frame_idx)
    digest = hashlib.blake2b(seed_bytes, digest_size=16, person=b"FV_PrimeAff").digest()
    raw_a, raw_b = struct.unpack("<QQ", digest)
    a = int((raw_a % (p - 1)) + 1)
    b = int(raw_b % p)
    return _prime_affine_perm(n, p, a, b)


def is_prime_sync_frame(frame_idx: int) -> bool:
    """Returns True for prime-numbered frames (2, 3, 5, 7, 11, 13...) used as sync checkpoints."""
    return frame_idx >= 2 and is_prime_u64(frame_idx)


def compute_sync_anchor(vault_seed: int, frame_idx: int, slot: int) -> bytes:
    """16-byte deterministic sync checkpoint marker placed on prime-numbered frames."""
    msg = struct.pack("<QQB", vault_seed & 0xFFFFFFFFFFFFFFFF, frame_idx, slot)
    return hashlib.blake2b(msg, digest_size=16, person=b"FV_PrimeSync").digest()


def frame_capacity_bytes(
    width: int,
    height: int,
    bits_per_channel: int = 2,
    dual_mode: bool = False,
    prime_sync_overhead: int = 0,
) -> int:
    total = (width * height * 3 * bits_per_channel) // 8
    cap = total // 2 if dual_mode else total
    return max(0, cap - prime_sync_overhead)


def get_pool_indices(total_channels: int, pool_seed: int, frame_idx: int, slot: int) -> np.ndarray:
    """Splits frame channels into two disjoint chaotically shuffled pools (slot 0 = decoy, slot 1 = real)."""
    rng = np.random.Generator(np.random.PCG64([pool_seed, frame_idx]))
    perm = rng.permutation(total_channels)
    half = total_channels // 2
    return perm[:half] if slot == 0 else perm[half : half * 2]


def _order_channels(
    frame_rgb: np.ndarray,
    candidate_indices: np.ndarray | None,
    scatter_seed: int | None,
    frame_idx: int,
    adaptive: bool,
    prime_affine: bool = True,
) -> np.ndarray:
    """Order target pixel channels using Prime-Modulus Affine permutation (or legacy PCG64) + edge complexity."""
    flat_len = frame_rgb.size
    if candidate_indices is None:
        if scatter_seed is not None:
            indices = (
                get_prime_affine_indices(flat_len, scatter_seed, frame_idx)
                if prime_affine
                else get_scatter_indices(flat_len, scatter_seed, frame_idx)
            )
        else:
            indices = np.arange(flat_len, dtype=np.int64)
    else:
        indices = candidate_indices
        if scatter_seed is not None:
            perm = (
                get_prime_affine_indices(len(indices), scatter_seed, frame_idx)
                if prime_affine
                else get_scatter_indices(len(indices), scatter_seed, frame_idx)
            )
            indices = indices[perm]

    if adaptive:
        complexity = compute_edge_complexity(frame_rgb)[indices]
        order = np.argsort(-complexity, kind="stable")
        indices = indices[order]

    return indices


def embed_2bit(
    frame_rgb: np.ndarray,
    payload: bytes,
    scatter_seed: int | None = None,
    frame_idx: int = 0,
    pool_seed: int | None = None,
    slot: int = 0,
    adaptive: bool = True,
    prime_affine: bool = True,
) -> np.ndarray:
    dual = pool_seed is not None
    cap = frame_capacity_bytes(frame_rgb.shape[1], frame_rgb.shape[0], 2, dual_mode=dual)
    if len(payload) > cap:
        raise ValueError(f"Payload ({len(payload)}B) exceeds slot capacity ({cap}B).")

    if len(payload) < cap:
        payload = payload + generate_chaff(cap - len(payload))

    raw = np.frombuffer(payload, dtype=np.uint8)
    chunks = np.empty(len(raw) * 4, dtype=np.uint8)
    chunks[0::4] = (raw >> 6) & 0x03
    chunks[1::4] = (raw >> 4) & 0x03
    chunks[2::4] = (raw >> 2) & 0x03
    chunks[3::4] = raw & 0x03

    flat = frame_rgb.ravel()
    pool = get_pool_indices(len(flat), pool_seed, frame_idx, slot) if dual else None
    target = _order_channels(
        frame_rgb, pool, scatter_seed, frame_idx, adaptive=adaptive, prime_affine=prime_affine
    )

    flat[target] = (flat[target] & 0xFC) | chunks
    return frame_rgb


def extract_2bit(
    frame_rgb: np.ndarray,
    num_bytes: int,
    scatter_seed: int | None = None,
    frame_idx: int = 0,
    pool_seed: int | None = None,
    slot: int = 0,
    adaptive: bool = True,
    prime_affine: bool = True,
) -> bytes:
    flat = frame_rgb.ravel()
    dual = pool_seed is not None
    cap = frame_capacity_bytes(frame_rgb.shape[1], frame_rgb.shape[0], 2, dual_mode=dual)
    if num_bytes < 0 or num_bytes > cap:
        raise ValueError(f"Requested {num_bytes}B exceeds slot capacity ({cap}B).")
    needed = num_bytes * 4

    pool = get_pool_indices(len(flat), pool_seed, frame_idx, slot) if dual else None
    target = _order_channels(
        frame_rgb, pool, scatter_seed, frame_idx, adaptive=adaptive, prime_affine=prime_affine
    )
    chunks = flat[target[:needed]] & 0x03

    raw = ((chunks[0::4] << 6) | (chunks[1::4] << 4) | (chunks[2::4] << 2) | chunks[3::4]).astype(np.uint8)
    return raw.tobytes()
