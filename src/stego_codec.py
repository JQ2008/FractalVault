import numpy as np
from src.crypto_engine import get_scatter_indices, generate_chaff
from src.fractal_gen import compute_edge_complexity


def frame_capacity_bytes(
    width: int, height: int, bits_per_channel: int = 2, dual_mode: bool = False
) -> int:
    total = (width * height * 3 * bits_per_channel) // 8
    return total // 2 if dual_mode else total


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
) -> np.ndarray:
    """Order target pixel channels using chaotic PCG64 permutation + optional edge-complexity priority."""
    flat_len = frame_rgb.size
    if candidate_indices is None:
        if scatter_seed is not None:
            indices = get_scatter_indices(flat_len, scatter_seed, frame_idx)
        else:
            indices = np.arange(flat_len, dtype=np.int64)
    else:
        indices = candidate_indices
        if scatter_seed is not None:
            indices = indices[get_scatter_indices(len(indices), scatter_seed, frame_idx)]

    if adaptive:
        # Stable-sort chaotic indices by high-gradient fractal edge complexity (upper 6 bits only)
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
) -> np.ndarray:
    dual = pool_seed is not None
    cap = frame_capacity_bytes(frame_rgb.shape[1], frame_rgb.shape[0], 2, dual_mode=dual)
    if len(payload) > cap:
        raise ValueError(f"Payload ({len(payload)}B) exceeds slot capacity ({cap}B).")

    # Pad unused slot capacity with cryptographically uniform chaff (eliminates null-byte leaks)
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
    target = _order_channels(frame_rgb, pool, scatter_seed, frame_idx, adaptive=adaptive)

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
) -> bytes:
    flat = frame_rgb.ravel()
    dual = pool_seed is not None
    cap = frame_capacity_bytes(frame_rgb.shape[1], frame_rgb.shape[0], 2, dual_mode=dual)
    if num_bytes < 0 or num_bytes > cap:
        raise ValueError(f"Requested {num_bytes}B exceeds slot capacity ({cap}B).")
    needed = num_bytes * 4

    pool = get_pool_indices(len(flat), pool_seed, frame_idx, slot) if dual else None
    target = _order_channels(frame_rgb, pool, scatter_seed, frame_idx, adaptive=adaptive)
    chunks = flat[target[:needed]] & 0x03

    raw = ((chunks[0::4] << 6) | (chunks[1::4] << 4) | (chunks[2::4] << 2) | chunks[3::4]).astype(np.uint8)
    return raw.tobytes()
