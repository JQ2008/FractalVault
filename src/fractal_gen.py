import math
import numpy as np
from numba import njit, prange, uint64

@njit(cache=True)
def is_prime_u64(n_in: int) -> bool:
    """Fast overflow-safe deterministic Miller-Rabin primality test."""
    if n_in < 2:
        return False
    n = uint64(n_in)
    for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
        up = uint64(p)
        if n == up:
            return True
        if n % up == 0:
            return False

    d = n - uint64(1)
    s = 0
    while (d & uint64(1)) == 0:
        d >>= uint64(1)
        s += 1

    for a in (2, 7, 61):
        ua = uint64(a) % n
        if ua == 0:
            continue
        x = uint64(1)
        base = ua
        exp = d
        while exp > 0:
            if exp & uint64(1):
                x = (x * base) % n
            base = (base * base) % n
            exp >>= uint64(1)

        if x == uint64(1) or x == n - uint64(1):
            continue

        composite = True
        for _ in range(s - 1):
            x = (x * x) % n
            if x == n - uint64(1):
                composite = False
                break
        if composite:
            return False
    return True

@njit(cache=True)
def find_gaussian_prime(seed_a: int, seed_b: int) -> tuple[int, int]:
    """Finds a Gaussian prime z = a + bi where a != 0, b != 0, and a^2 + b^2 is prime."""
    a = (abs(seed_a) % 30000) | 1
    b = (abs(seed_b) % 30000) | 1
    for _ in range(100_000):
        if is_prime_u64(a * a + b * b):
            return a, b
        a += 2
        if a > 32000:
            a = 101
            b += 2
    return 101, 104  # Fallback known Gaussian prime (101^2 + 104^2 = 21017 is prime)

def derive_fractal_params(vault_seed: int) -> tuple[float, float, float, int, int, int]:
    """Deterministically derive unique Julia set geometry from a Gaussian Prime seed."""
    if vault_seed == 0:
        return -0.7, 0.27015, 1.0, 3, 7, 11

    import hashlib, struct
    cs_bytes = hashlib.blake2b(
        vault_seed.to_bytes(16, "big", signed=False),
        digest_size=24,
        person=b"FV_JuliaCSPRNG",
    ).digest()
    r1, r2, r3, r4, r5 = struct.unpack("<IIIIQ", cs_bytes)
    seed_a = 101 + (r1 % 29899)
    seed_b = 101 + (r2 % 29899)
    signs = r3 & 3

    ga, gb = find_gaussian_prime(seed_a, seed_b)
    if signs & 1:
        ga = -ga
    if signs & 2:
        gb = -gb

    angle = math.atan2(float(gb), float(ga))
    norm_jitter = ((ga * ga + gb * gb) % 10_000) / 10_000.0
    radius = 0.72 + (0.06 * norm_jitter)
    c_real = float(radius * math.cos(angle))
    c_imag = float(radius * math.sin(angle))

    zoom = 0.85 + 0.35 * ((r4 % 100_000) / 100_000.0)
    r_mul = 3 + ((r5 >> 0) % 10)
    g_mul = 5 + ((r5 >> 16) % 12)
    b_mul = 7 + ((r5 >> 32) % 16)
    return c_real, c_imag, zoom, r_mul, g_mul, b_mul

@njit(parallel=True, fastmath=True, cache=True)
def _render_julia_kernel(
    width: int,
    height: int,
    frame_idx: int,
    max_iter: int,
    base_c_real: float,
    base_c_imag: float,
    zoom: float,
    r_mul: int,
    g_mul: int,
    b_mul: int,
) -> np.ndarray:
    frame = np.empty((height, width, 3), dtype=np.uint8)

    angle = frame_idx * 0.015
    c_real = base_c_real + 0.08 * np.cos(angle)
    c_imag = base_c_imag + 0.08 * np.sin(angle)

    scale_x = (3.2 * zoom) / width
    scale_y = (1.8 * zoom) / height

    for y in prange(height):
        zy0 = (y - height * 0.5) * scale_y
        for x in range(width):
            zx = (x - width * 0.5) * scale_x
            zy = zy0

            i = 0
            while zx * zx + zy * zy < 4.0 and i < max_iter:
                tmp = zx * zx - zy * zy + c_real
                zy = 2.0 * zx * zy + c_imag
                zx = tmp
                i += 1

            t = (i * 255) // max_iter
            frame[y, x, 0] = (t * r_mul + frame_idx) & 0xFF
            frame[y, x, 1] = (t * g_mul + frame_idx * 2) & 0xFF
            frame[y, x, 2] = (t * b_mul + frame_idx * 3) & 0xFF

    return frame

def generate_julia_frame(
    width: int,
    height: int,
    frame_idx: int,
    max_iter: int = 64,
    vault_seed: int = 0,
) -> np.ndarray:
    c_real, c_imag, zoom, r_mul, g_mul, b_mul = derive_fractal_params(vault_seed)
    return _render_julia_kernel(
        width, height, frame_idx, max_iter, c_real, c_imag, zoom, r_mul, g_mul, b_mul
    )

@njit(parallel=True, fastmath=True, cache=True)
def compute_edge_complexity(frame_rgb: np.ndarray) -> np.ndarray:
    height, width, channels = frame_rgb.shape
    scores = np.zeros((height, width, channels), dtype=np.uint16)

    for y in prange(1, height - 1):
        for x in range(1, width - 1):
            for c in range(channels):
                center = int(frame_rgb[y, x, c] & 0xFC)
                dx = abs(int(frame_rgb[y, x + 1, c] & 0xFC) - center) + abs(
                    int(frame_rgb[y, x - 1, c] & 0xFC) - center
                )
                dy = abs(int(frame_rgb[y + 1, x, c] & 0xFC) - center) + abs(
                    int(frame_rgb[y - 1, x, c] & 0xFC) - center
                )
                scores[y, x, c] = dx + dy

    return scores.ravel()
