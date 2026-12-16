import numpy as np
from numba import njit, prange


def derive_fractal_params(vault_seed: int) -> tuple[float, float, float, int, int, int]:
    """Deterministically derive unique Julia set geometry and color multipliers from a vault seed."""
    if vault_seed == 0:
        return -0.7, 0.27015, 1.0, 3, 7, 11

    rng = np.random.Generator(np.random.PCG64(vault_seed))
    c_real = float(rng.uniform(-0.76, -0.64))
    c_imag = float(rng.uniform(0.22, 0.34))
    zoom = float(rng.uniform(0.85, 1.20))
    r_mul = int(rng.integers(3, 13))
    g_mul = int(rng.integers(5, 17))
    b_mul = int(rng.integers(7, 23))
    return c_real, c_imag, zoom, r_mul, g_mul, b_mul


@njit(parallel=True, fastmath=True)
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
    """Generates a unique RGB Julia set frame based on frame_idx and an optional vault_seed."""
    c_real, c_imag, zoom, r_mul, g_mul, b_mul = derive_fractal_params(vault_seed)
    return _render_julia_kernel(
        width, height, frame_idx, max_iter, c_real, c_imag, zoom, r_mul, g_mul, b_mul
    )


@njit(parallel=True, fastmath=True)
def compute_edge_complexity(frame_rgb: np.ndarray) -> np.ndarray:
    """
    Computes a local spatial gradient score per channel (masked above the 2 LSBs)
    so embedding can prioritize chaotic fractal boundaries over flat color regions.
    """
    height, width, channels = frame_rgb.shape
    scores = np.zeros((height, width, channels), dtype=np.uint16)

    for y in prange(1, height - 1):
        for x in range(1, width - 1):
            for c in range(channels):
                # Mask off the 2 LSBs (& 0xFC) so the complexity map is invariant before/after embedding!
                center = int(frame_rgb[y, x, c] & 0xFC)
                dx = abs(int(frame_rgb[y, x + 1, c] & 0xFC) - center) + abs(
                    int(frame_rgb[y, x - 1, c] & 0xFC) - center
                )
                dy = abs(int(frame_rgb[y + 1, x, c] & 0xFC) - center) + abs(
                    int(frame_rgb[y - 1, x, c] & 0xFC) - center
                )
                scores[y, x, c] = dx + dy

    return scores.ravel()
