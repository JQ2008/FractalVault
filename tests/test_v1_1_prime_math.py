import math
import numpy as np
from src.fractal_gen import is_prime_u64, find_gaussian_prime, derive_fractal_params
from src.stego_codec import get_prime_affine_indices, is_prime_sync_frame


def test_gaussian_prime_julia_seed():
    for seed in (1, 42, 999999, 123456789012345):
        ga, gb = find_gaussian_prime(seed % 50000 + 101, (seed // 7) % 50000 + 101)
        assert is_prime_u64(ga * ga + gb * gb), f"{ga}^2 + {gb}^2 must be prime"
        c_real, c_imag, zoom, *_ = derive_fractal_params(seed)
        radius = math.hypot(c_real, c_imag)
        assert 0.71 <= radius <= 0.79
        assert 0.85 <= zoom <= 1.20


def test_prime_affine_bijective_permutation():
    for n in (17, 100, 1024, 50_000):
        perm = get_prime_affine_indices(n, scatter_seed=987654321, frame_idx=7)
        assert len(perm) == n
        assert len(np.unique(perm)) == n, "Prime affine permutation must have zero collisions"


def test_prime_sync_checkpoints():
    primes = [f for f in range(20) if is_prime_sync_frame(f)]
    assert primes == [2, 3, 5, 7, 11, 13, 17, 19]
