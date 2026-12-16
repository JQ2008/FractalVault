# FractalVault

**Cross-Platform, Zero-Disk, End-to-End Encrypted 4K Fractal Steganography, Plausible Deniability & LAN Streaming Suite**

FractalVault is a systems-engineering and cybersecurity application that hides files or multi-gigabyte directories inside lossless, mathematically evolving Julia set fractal video streams (`FFV1` / `.mkv`) or beams them directly across a local network via TCP sockets with zero intermediate disk overhead.

## Architecture & Key Features
* **Zero-Disk Producer-Consumer Streaming:** Pipes `tar` + `zstandard` compression through bounded RAM queues (`maxsize=1`) directly into `FFmpeg` (`FFV1` lossless codec), keeping memory usage flat even on multi-gigabyte payloads.
* **Defense-in-Depth Cryptography:** Derives keys via **PBKDF2-HMAC-SHA256** (600,000 iterations) to encrypt chunks with **AES-256-GCM** and scatter bits pseudo-randomly across RGB channels using a `PCG64` coordinate permutation.
* **Plausible Deniability (Dual-Volume Mode):** Splits each fractal frame into two disjoint, chaotically shuffled pixel pools—allowing a single video to carry both a harmless decoy file/folder and a real hidden archive under two independent passwords.
* **Direct LAN Socket Streaming:** Streams live lossless `FFV1` video frames over TCP sockets (`--stream-to` / `--listen`) from Sender RAM to Receiver RAM without writing large `.mkv` containers to disk.
* **Cross-Platform Desktop GUI & CLI:** Uses **Numba JIT (`@njit(parallel=True)`)** for multi-core Julia set generation and includes a `tkinter` desktop app with real-time throughput (`MB/s`) and ETA countdowns for Linux, Windows, and macOS.

## Hardware & Engineering Optimization
Designed, stress-tested, and optimized on an **HP 250 G3 Notebook PC (Intel Core i3)** running Ubuntu Linux:
* **Constrained-Memory Architecture:** Solved Out-Of-Memory (OOM) limits during multi-gigabyte 4K and dual-volume encoding by replacing disk temp files with bounded single-chunk ring buffers (`maxsize=1`), limiting FFmpeg worker buffers, and enforcing explicit garbage collection.
* **CPU Acceleration:** Achieved real-time bitwise packing (`~50+ MB/s` extraction) via vectorized NumPy operations and parallelized fractal rendering with Numba JIT compilation.

## Installation & Quick Start

### Linux (Ubuntu / Debian)
```bash
sudo apt update && sudo apt install -y ffmpeg python3-venv python3-tk
git clone https://github.com
cd FractalVault
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python -m src.gui
```

### Windows (PowerShell)
```powershell
winget install Gyan.FFmpeg
git clone https://github.com
cd FractalVault
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python -m src.gui
```

### macOS (Homebrew)
```bash
brew install ffmpeg
git clone https://github.com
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
* **Direct LAN Socket Transfer (Zero-Disk):**
  ```bash
  # Receiver:
  python -m src.decoder /path/to/output_folder --listen 9000 --password "TransferPassword"
  # Sender:
  python -m src.encoder /path/to/folder --stream-to <RECEIVER_IP>:9000 --password "TransferPassword"
  ```

## Development & Author
Designed, tested, and verified on Ubuntu Linux (HP 250 G3 / Intel Core i3) by **JQ2008**, built with AI pair-programming assistance from Google Gemini.
