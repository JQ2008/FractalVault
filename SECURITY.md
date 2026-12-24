# Security Architecture & Threat Model (FractalVault v2.0)

## 1. Threat Model

### In-Scope Adversaries (Protected Against)
* **Offline Brute-Force & GPU Cracking:** Mitigated using **Argon2id** (`memory_cost=65536` / 64 MiB, `time_cost=3`, `parallelism=2`) with per-volume 128-bit cryptographic salts (`os.urandom(16)`).
* **Cross-Layer Key Compromise:** Mitigated via **HKDF-SHA256 domain separation**, deriving cryptographically isolated subkeys for AES-256-GCM encryption, `PCG64` pixel permutation, and session authentication.
* **Frame Reordering, Splicing & Replay Attacks:** Mitigated by binding a per-vault `session_id`, `volume_tag` (`0` = decoy, `1` = hidden), and monotonic `frame_idx` into AES-256-GCM **Associated Data (AAD)** alongside fresh 96-bit nonces.
* **Coerced Disclosure (Plausible Deniability):** Mitigated via dual-volume disjoint channel partitioning (`PCG64` pool splitting) and **cryptographic chaff padding** (`os.urandom`) across 100% of unused carrier capacity, eliminating null-byte capacity leaks.
* **Statistical & Container Fingerprinting:** Mitigated using **salted dynamic Julia set parameters**, **edge-adaptive LSB embedding** (Numba-compiled spatial gradient prioritization on upper 6 bits), and `FFmpeg` bit-exact metadata scrubbing (`-map_metadata -1 -fflags +bitexact`).
* **LAN Eavesdropping, Port Flooding & Path Traversal:** Mitigated via a **mutual HMAC-SHA256 challenge-response handshake** (`--stream-token`), strict frame dimension bounds (`<= 7680x4320`), socket timeouts, Reed-Solomon forward error correction (`RSCodec(16)`), and `tarfile` `filter="data"` extraction.

### Out-of-Scope Threats
* **Compromised Host OS / Keyloggers & Python Memory Copies:** FractalVault overwrites mutable `bytearray` key buffers in memory (`secure_wipe`), but cannot guarantee zero residual copies of immutable Python `str`/`bytes` objects (such as password strings) or protect plaintext on a malware-infected host.
* **Active Deep Steganalysis ML Classifiers:** While edge-adaptive embedding and chaff padding defeat first-order statistical tests (Chi-Square / histogram analysis), specialized neural steganalysis trained specifically on Julia-set `FFV1` streams is outside the scope of a 2-bit spatial LSB codec.

## 2. v1.0 → v2.0 Security Hardening Changelog
* Replaced PBKDF2-HMAC-SHA256 with **Argon2id + HKDF-SHA256** domain separation.
* Replaced `b"\x00"` zero-padding with **uniform cryptographic chaff** (`os.urandom`).
* Added **Numba-accelerated edge-complexity masking** to prioritize chaotic fractal boundaries over flat color gradients.
* Added **Reed-Solomon FEC (`16` parity bytes)** to Frame 0 metadata and chunk length headers.
* Added **mutual HMAC-SHA256 LAN stream authentication** and fixed a multi-threaded socket read race condition in `decoder.py`.

## v2.1.0 Security Hardening Changelog
* **Plausible Deniability Metadata Isolation (`src/encoder.py`, `src/decoder.py`, `src/stego_codec.py`):** Removed `dual_mode` and `pool_seed` from Frame 0's unencrypted JSON header and standardized every encrypted vault to emit two 16-byte salts (using an indistinguishable `os.urandom(16)` dummy salt in single-volume mode) alongside deterministic half-frame slot partitioning + full-slot cryptographic chaff. Single-volume and dual-volume `.mkv` containers are now externally indistinguishable.
* **CSPRNG Replacement (`src/crypto_engine.py`, `src/fractal_gen.py`):** Replaced non-cryptographic `PCG64` generators with HKDF-derived 128-bit seeds driving **ChaCha20** keystream permutations and **BLAKE2b** Julia constant derivation.
