# Installing `ovid-client`

`ovid-client` requires **Python 3.11+** (or use the standalone tarballs on [GitHub Releases](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases)).

## Install via pip

```bash
pip install ovid-client
```

## System Libraries (Recommended for DVD `dvdread1-*` & Optical Drive Mounting)

### macOS (Homebrew)

```bash
brew install libdvdread
```

> **Note:** macOS cannot natively mount UDF 2.50 Blu-ray/UHD discs. Pass an extracted `BDMV/` folder on macOS, or scan physical Blu-ray/UHD discs on Linux/ARM.

### Debian / Ubuntu

```bash
sudo apt update && sudo apt install -y libdvdread8 udisks2 eject
```

### Fedora / RHEL

```bash
sudo dnf install -y libdvdread udisks2 eject
```

## Quick Start

```bash
# Authenticate with https://api.oviddb.org (stores 0600 token in ~/.config/ovid/config.toml)
ovid login

# Scan an inserted disc, ISO, or folder
ovid scan /dev/sr0
ovid scan --wizard /path/to/disc
ovid scan --batch /path/to/isos
```
