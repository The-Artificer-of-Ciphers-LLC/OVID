# ovid-client

**OVID disc fingerprinting client** — generates stable, deterministic identifiers for DVD, Blu-ray, and 4K UHD discs.

Part of [OVID (Open Video Disc Identification Database)](https://oviddb.org) ([GitHub](https://github.com/The-Artificer-of-Ciphers-LLC/OVID)).

## Installation

```bash
pip install ovid-client
# or isolated CLI install via pipx:
pipx install ovid-client
```

Requires Python 3.10+.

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
ovid scan /dev/sr0                 # look up a disc, and register or submit it on a miss
ovid scan --batch /path/to/isos    # batch-scan ISOs or folders
ovid eject                         # eject the optical drive
```

### Look up, Submit & Vote

```bash
ovid lookup dvdread1-a55f0dad707e0293e7d2493f2093838f
ovid submit /path/to/VIDEO_TS
ovid vote <fingerprint> approve     # approve, reject, or abstain on a disputed disc
```

The `scan --wizard` and `submit` commands run an interactive wizard: fingerprint → TMDB search → pick release → edition/multi-disc set → TV episode mapping (when applicable) → submit.

## Python API

```python
from ovid.disc import Disc

disc = Disc.from_path("/path/to/VIDEO_TS")
print(disc.fingerprint)   # e.g. "dvdread1-a55f0dad707e0293e7d2493f2093838f"
print(disc.title_count)   # number of titles on the disc
```

```python
from ovid.bd_disc import BDDisc

disc = BDDisc.from_path("/path/to/disc")  # folder that contains BDMV/
print(disc.fingerprint)   # "bd2-..." or "uhd2-..."
print(disc.format_type)   # "bluray" or "uhd"
```

```python
from ovid.client import OVIDClient

client = OVIDClient(base_url="https://api.oviddb.org")
result = client.lookup("dvdread1-a55f0dad707e0293e7d2493f2093838f")
```

## Supported Formats

| Format | Algorithm | Status |
|--------|-----------|--------|
| DVD | `dvdread1-*` (`libdvdread` Disc ID primary + `dvd1-*` IFO structural alias) | ✅ Stable |
| Blu-ray | `bd2-*` (`OVID-BD-2` MPLS structural hash primary + `bd1-aacs-*` AACS Disc ID alias) | ✅ Stable |
| 4K UHD | `uhd2-*` (same algorithm as Blu-ray + `uhd1-aacs-*` alias) | ✅ Stable |

## License

AGPL-3.0-or-later. See [LICENSE](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/blob/main/LICENSE) for details.

Disc metadata contributed to the OVID database is released under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).
