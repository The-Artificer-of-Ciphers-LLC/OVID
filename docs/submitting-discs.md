# Submitting Discs

You can contribute discs using the **CLI scanner** (`ovid-client`) or the **Web UI** (`/submit`).

## Option 1: CLI Scanner (Recommended)

```bash
pip install ovid-client
ovid login
ovid scan /dev/sr0          # auto-submit structure on miss
ovid scan --wizard /dev/sr0 # guided TMDB + edition + set wizard
ovid scan --batch ~/isos    # scan a directory of ISOs
```

## Option 2: Web UI (`/submit`)

1. Generate a fingerprint JSON file locally:
   ```bash
   ovid fingerprint --json /path/to/VIDEO_TS > disc.json
   ```
2. Sign in on `oviddb.org`, open `/submit`, and upload `disc.json`.
3. Fill in release title, year, edition, optional region/UPC/TMDB/IMDb/set details, and chapter names, then submit.

## Two-Contributor Verification

First-time submissions start as `unverified` (titles withheld publicly). When a second independent contributor submits matching structure, the disc automatically promotes to `verified`.
