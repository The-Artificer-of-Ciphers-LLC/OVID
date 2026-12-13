# ovid-client

**OVID disc fingerprinting client** — generates stable, deterministic identifiers for DVD, Blu-ray, and 4K UHD discs.

Part of [OVID (Open Video Disc Identification Database)](https://oviddb.org) ([GitHub](https://github.com/The-Artificer-of-Ciphers-LLC/OVID)).

## Installation

```bash
pip install ovid-client
# or isolated CLI install via pipx:
pipx install ovid-client
```

Requires Python 3.11+.

## CLI Quickstart

### Fingerprint a disc

```bash
# DVD (VIDEO_TS folder, ISO, or optical drive)
ovid fingerprint /path/to/VIDEO_TS

# Blu-ray / 4K UHD (BDMV folder or optical drive)
ovid fingerprint /path/to/BDMV

# JSON output
ovid fingerprint /path/to/VIDEO_TS --json
```

### Authenticate, Scan & Submit

```bash
ovid login
ovid scan --wizard --wait          # interactive scan & TMDB/TV episode mapping
ovid scan /dev/sr0                 # look up a disc in the OVID database
ovid scan --batch /path/to/isos    # batch-scan ISOs or folders
ovid eject                         # eject the optical drive
```

### Look up, Submit & Vote

```bash
ovid lookup dvdread1-a55f0dad707e0293e7d2493f2093838f
ovid submit /path/to/VIDEO_TS
ovid vote <edit-id> approve
```

The `scan --wizard` and `submit` commands run an interactive wizard: fingerprint → TMDB search → pick release → edition/multi-disc set → TV episode mapping (when applicable) → submit.

## Python API

```python
from ovid.disc import Disc

disc = Disc.from_path("/path/to/VIDEO_TS")
print(disc.fingerprint)   # e.g. "dvdread1-a55f0dad707e0293e7d2493f2093838f" or "bd2-..."
print(disc.disc_type)     # "dvd" or "bluray"
print(len(disc.titles))   # number of titles on the disc
```

```python
from ovid.client import OVIDClient

client = OVIDClient(base_url="https://api.oviddb.org")
result = client.lookup("dvdread1-a55f0dad707e0293e7d2493f2093838f")
```

## Supported Formats

| Format | Algorithm | Status |
|--------|-----------|--------|
| DVD | `dvdread1-*` (`libdvdread` CRC64 primary + `dvd1-*` IFO structural alias) | ✅ Stable |
| Blu-ray | `bd2-*` (`BD2` MPLS/AACS structural hash) | ✅ Stable |
| 4K UHD | `bd2-*` (same as Blu-ray) | ✅ Stable |

## License

AGPL-3.0-or-later. See [LICENSE](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/blob/main/LICENSE) for details.

Disc metadata contributed to the OVID database is released under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).
