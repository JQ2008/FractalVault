# FractalVault v2.0

[![FractalVault v2.0 Security CI](https://github.com/JQ2008/FractalVault/actions/workflows/security-ci.yml/badge.svg)](https://github.com/JQ2008/FractalVault/actions/workflows/security-ci.yml)
![Crypto](https://shields.io)
![Python](https://shields.io)

**Hardened, Zero-Disk, End-to-End Encrypted 4K Fractal Steganography, Plausible Deniability & Authenticated LAN Streaming Suite**

FractalVault is a systems-engineering and cybersecurity application that hides files or multi-gigabyte directories inside lossless, mathematically evolving Julia set fractal video streams (`FFV1` / `.mkv`) or beams them directly across a local network via mutually authenticated TCP sockets with zero intermediate disk overhead.

> See [SECURITY.md](SECURITY.md) for the formal Threat Model, cryptographic design rationale, and v1.0 -> v2.0 security hardening changelog.

## v2.0 Security Architecture & Key Features
* **Memory-Hard Key Derivation & Domain Separation (`Argon2id` + `HKDF-SHA256`):** Derives master secrets via **Argon2id** (`64 MiB` memory cost, `3` iterations, `2` lanes) to resist GPU brute-force attacks, then splits keys via **HKDF-SHA256** into cryptographically isolated subkeys for encryption, `PCG64` pixel scattering, and session binding—backed by zero-filled `bytearray` RAM wiping (`secure_wipe`).
* **Session & Volume-Bound Authenticated Encryption (`AES-256-GCM`):** Encrypts every chunk with a fresh 96-bit nonce (`os.urandom(12)`) and binds `(session_id + volume_tag + frame_idx)` into **Associated Data (AAD)** to prevent frame reordering, cross-volume swaps, and replay attacks.
* **Edge-Adaptive Steganography & Cryptographic Chaff:** Uses a Numba-compiled spatial gradient mask (`& 0xFC` upper 6 bits) to prioritize high-chaos fractal boundaries over smooth color bands, while filling 100% of unused carrier capacity with uniform cryptographic chaff (`os.urandom`) to eliminate null-byte capacity leaks.
* **Plausible Deniability (Dual-Volume Mode):** Partitions each frame into two disjoint, chaotically shuffled pixel pools—carrying both a decoy archive and a hidden archive under independent passwords with identical entropy profiles.
* **Forward Error Correction & Container Hygiene:** Protects metadata and length headers with **Reed-Solomon FEC (`RSCodec(16)`)**, strips Matroska encoder fingerprints via `FFmpeg` bit-exact flags (`-map_metadata -1 -fflags +bitexact`), and enforces `tarfile` `filter="data"` extraction against path-traversal attacks.
* **Mutually Authenticated Zero-Disk LAN Streaming:** Streams live `FFV1` frames over TCP (`--stream-to` / `--listen`) protected by an optional **HMAC-SHA256 challenge-response handshake** (`--stream-token`) and strict frame dimension bounds (`<= 7680x4320`).
* **Cross-Platform Desktop GUI & CLI:** Powered by **Numba JIT (`@njit(parallel=True)`)** and vectorized NumPy operations, complete with a `tkinter` desktop app and live throughput (`MB/s`) + ETA progress reporting.

## Hardware & Engineering Benchmarks
Designed, stress-tested, and benchmarked on an **HP 250 G3 Notebook PC (Intel Core i3)** running Ubuntu Linux:
* **Constrained-Memory Streaming Pipeline:** Processes multi-gigabyte 4K and dual-volume payloads with flat RAM usage by piping `tar` + `zstandard` through bounded single-chunk queues (`maxsize=1`), limiting FFmpeg worker threads, and enforcing explicit garbage collection.
* **JIT & Vectorized Throughput:** Achieves `~50+ MB/s` bitwise extraction via vectorized NumPy channel slicing and parallelized Numba Julia set + edge-gradient computation.

## Automated Security Test Suite (`pytest`)
FractalVault v2.0 includes an automated security test suite (`tests/test_security.py`) verifying:
1. **Argon2id + HKDF Domain Separation** (independent AES keys and `PCG64` seeds)
2. **AES-256-GCM Replay & Tamper Protection** (rejecting frame reordering, decoy/hidden volume swaps, and cross-session replay)
3. **Edge-Adaptive Embedding & Chaff Entropy** (verifying zero null-byte padding leaks)
4. **End-to-End Dual-Volume Plausible Deniability & Wrong-Password Rejection**

Run the test suite locally:
```bash
pytest -v
```

## Installation & Quick Start

### Linux (Ubuntu / Debian)
```bash
sudo apt update && sudo apt install -y ffmpeg python3-venv python3-tk
git clone https://https://github.comJQ2008/FractalVault.git
cd FractalVault
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python -m src.gui
```

### Windows (PowerShell)
```powershell
winget install Gyan.FFmpeg
git clone https://https://github.comJQ2008/FractalVault.git
cd FractalVault
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python -m src.gui
```

### macOS (Homebrew)
```bash
brew install ffmpeg
git clone https://https://github.comJQ2008/FractalVault.git
cd FractalVault
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python -m src.gui
```

## Command-Line Usage (CLI)
* **Hide an Encrypted Folder Inside a Fractal Video:**
  ```bash
  python -m src.encoder /path/to/secret_folder vault.mkv --password "YourStrongPassword"
  ```
* **Dual-Volume Plausible Deniability (Decoy + Real):**
  ```bash
  python -m src.encoder /path/to/secret_folder dual_vault.mkv \
    --password "RealPassword" \
    --decoy /path/to/decoy_item --decoy-password "DecoyPassword"
  ```
* **Unlock & Verify SHA-256 Checksum:**
  ```bash
  python -m src.decoder vault.mkv /path/to/output_folder --password "YourStrongPassword"
  ```
* **Authenticated Direct LAN Socket Transfer (Zero-Disk):**
  ```bash
  # Receiver:
  python -m src.decoder /path/to/output_folder --listen 9000 --password "TransferPassword" --stream-token "SharedSecretToken"
  # Sender:
  python -m src.encoder /path/to/folder --stream-to <RECEIVER_IP>:9000 --password "TransferPassword" --stream-token "SharedSecretToken"
  ```

## Development & Author
Designed, tested, and verified on Ubuntu Linux (HP 250 G3 / Intel Core i3) by **JQ2008**, built with AI pair-programming assistance from Google Gemini.
