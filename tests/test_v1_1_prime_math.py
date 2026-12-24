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

def test_plausible_deniability_header_indistinguishable(tmp_path):
    import json, subprocess, numpy as np
    from src.encoder import encode_path, RS_PARITY_BYTES
    from src.decoder import _rs_decode
    from src.stego_codec import extract_2bit

    f_real = tmp_path / "real.txt"
    f_decoy = tmp_path / "decoy.txt"
    f_real.write_text("Top secret payload")
    f_decoy.write_text("Harmless decoy file")

    single_mkv = tmp_path / "single.mkv"
    dual_mkv = tmp_path / "dual.mkv"

    encode_path(str(f_real), str(single_mkv), width=640, height=360, password="RealPassword1!")
    encode_path(str(f_real), str(dual_mkv), width=640, height=360, password="RealPassword1!", decoy_path=str(f_decoy), decoy_password="DecoyPassword2!")

    def read_f0_meta(mkv_path):
        proc = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(mkv_path), "-vframes", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
        f0 = np.frombuffer(proc.stdout.read(640 * 360 * 3), dtype=np.uint8).reshape((360, 640, 3))
        proc.wait()
        raw_hlen = extract_2bit(f0, 4 + RS_PARITY_BYTES, adaptive=False, use_slots=False)
        mlen = int.from_bytes(_rs_decode(raw_hlen, RS_PARITY_BYTES), "big")
        fec_len = mlen + ((mlen + 238) // 239) * RS_PARITY_BYTES
        raw_meta = extract_2bit(f0, 4 + RS_PARITY_BYTES + fec_len, adaptive=False, use_slots=False)[4 + RS_PARITY_BYTES:]
        return json.loads(_rs_decode(raw_meta, RS_PARITY_BYTES).decode("utf-8"))

    m_single = read_f0_meta(single_mkv)
    m_dual = read_f0_meta(dual_mkv)

    assert "dual_mode" not in m_single and "dual_mode" not in m_dual
    assert "pool_seed" not in m_single and "pool_seed" not in m_dual
    assert len(m_single["salts"]) == len(m_dual["salts"]) == 2
