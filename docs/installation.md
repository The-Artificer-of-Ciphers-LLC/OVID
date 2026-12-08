# How to install `ovid-client`

`ovid-client` requires **Python 3.11+** (standalone release tarballs are also available on [GitHub Releases](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases)).

## Install with pip

```bash
pip install ovid-client
```

## Install system libraries (recommended)

Installing `libdvdread` enables `dvdread1-*` primary DVD fingerprinting, and `udisks2` + `eject` enable optical drive mounting/ejecting on Linux.

### macOS (Homebrew)

```bash
brew install libdvdread
```

> **Notes for macOS:**
> - `ovid` automatically discovers Homebrew's `libdvdread.dylib` in `/opt/homebrew/lib` and `/usr/local/lib`, and auto-detects `/dev/diskN` when running `ovid scan` without a path.
> - macOS cannot natively mount UDF 2.50 Blu-ray/UHD discs — pass an extracted `BDMV/` folder on macOS, or scan physical Blu-ray/UHD discs on Linux.
> - If macOS blocks optical drive access (`EPERM`), grant **System Settings → Privacy & Security → Files & Folders → Removable Volumes** to your terminal, or mount the disc in Finder first (for partitioned hybrid/data discs, Finder mounting lets `ovid scan` reuse `/Volumes/...` directly).

### Debian / Ubuntu

```bash
sudo apt update && sudo apt install -y libdvdread8 udisks2 eject
```

### Fedora / RHEL

```bash
sudo dnf install -y libdvdread udisks2 eject
```

## Next Steps

- [How to submit discs to OVID](submitting-discs.md) — authenticate and scan discs
- [CLI Reference (`ovid-client`)](cli-reference.md) — all commands, flags, exit codes, and config precedence
