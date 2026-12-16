import numpy as np
from src.crypto_engine import get_scatter_indices

def frame_capacity_bytes(width: int, height: int, bits_per_channel: int = 2, dual_mode: bool = False) -> int:
    total = (width * height * 3 * bits_per_channel) // 8
    return total // 2 if dual_mode else total

def get_pool_indices(total_channels: int, pool_seed: int, frame_idx: int, slot: int) -> np.ndarray:
    """Splits frame channels into two disjoint chaotically shuffled pools (slot 0 = decoy, slot 1 = real)."""
    rng = np.random.Generator(np.random.PCG64([pool_seed, frame_idx]))
    perm = rng.permutation(total_channels)
    half = total_channels // 2
    return perm[:half] if slot == 0 else perm[half:half * 2]

def embed_2bit(frame_rgb: np.ndarray, payload: bytes, scatter_seed: int = None, frame_idx: int = 0, pool_seed: int = None, slot: int = 0) -> np.ndarray:
    dual = pool_seed is not None
    cap = frame_capacity_bytes(frame_rgb.shape[1], frame_rgb.shape[0], 2, dual_mode=dual)
    if len(payload) > cap:
        raise ValueError(f"Payload ({len(payload)}B) exceeds slot capacity ({cap}B).")
    if len(payload) < cap:
        payload = payload.ljust(cap, b"\x00")

    raw = np.frombuffer(payload, dtype=np.uint8)
    chunks = np.empty(len(raw) * 4, dtype=np.uint8)
    chunks[0::4] = (raw >> 6) & 0x03
    chunks[1::4] = (raw >> 4) & 0x03
    chunks[2::4] = (raw >> 2) & 0x03
    chunks[3::4] = raw & 0x03

    flat = frame_rgb.ravel()
    if dual:
        target = get_pool_indices(len(flat), pool_seed, frame_idx, slot)
        if scatter_seed is not None:
            target = target[get_scatter_indices(len(target), scatter_seed, frame_idx)]
        flat[target] = (flat[target] & 0xFC) | chunks
    elif scatter_seed is not None:
        perm = get_scatter_indices(len(flat), scatter_seed, frame_idx)
        flat[perm] = (flat[perm] & 0xFC) | chunks
    else:
        flat[:] = (flat & 0xFC) | chunks
    return frame_rgb

def extract_2bit(frame_rgb: np.ndarray, num_bytes: int, scatter_seed: int = None, frame_idx: int = 0, pool_seed: int = None, slot: int = 0) -> bytes:
    flat = frame_rgb.ravel()
    needed = num_bytes * 4
    if pool_seed is not None:
        target = get_pool_indices(len(flat), pool_seed, frame_idx, slot)
        if scatter_seed is not None:
            target = target[get_scatter_indices(len(target), scatter_seed, frame_idx)]
        chunks = flat[target[:needed]] & 0x03
    elif scatter_seed is not None:
        perm = get_scatter_indices(len(flat), scatter_seed, frame_idx)
        chunks = flat[perm[:needed]] & 0x03
    else:
        chunks = flat[:needed] & 0x03

    raw = ((chunks[0::4] << 6) | (chunks[1::4] << 4) | (chunks[2::4] << 2) | chunks[3::4]).astype(np.uint8)
    return raw.tobytes()
