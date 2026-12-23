# Upstream ARM Metadata Provider Proposal (`METADATA_PROVIDER=ovid`)

This document outlines an engineering proposal for adding [OVID](https://oviddb.org) as a native metadata provider in upstream [Automatic Ripping Machine (ARM)](https://github.com/automatic-ripping-machine/automatic-ripping-machine), replacing the external `identify.py` bind-mount shim with first-class configuration and hooks.

---

## Motivation

ARM currently identifies video discs primarily via volume label + title/year queries against OMDb/TMDB. Optical discs frequently have generic, truncated, or ambiguous volume labels (e.g., `DISC_1`, `DVD_VIDEO`, `SEASON_1`), and TV/multi-disc pressings require knowing which MakeMKV title indices correspond to which episodes or bonus features.

OVID computes a deterministic structural fingerprint (`dvdread1-*` / `dvd1-*` for DVD, `bd2-*` / `bd1-aacs-*` for Blu-ray, `uhd2-*` / `uhd1-aacs-*` for 4K UHD) from the disc's filesystem and navigation tables, returning exact release metadata, episode-to-title mappings, and bonus feature classifications.

---

## Proposed Configuration (`arm.yaml`)

Add `ovid` as a supported `METADATA_PROVIDER` option (or an ordered provider list such as `ovid,tmdb,omdb`) alongside new optional keys in `arm.yaml`:

```yaml
# Metadata provider selection ("omdb", "tmdb", "ovid", or comma-separated fallback chain)
METADATA_PROVIDER: "ovid"

# OVID integration settings
OVID_ENABLED: true
OVID_API_URL: "https://api.oviddb.org"   # Override for local OVID mirror
OVID_API_TOKEN: ""                        # Optional JWT for opt-in disc registration
OVID_SUBMIT_MODE: "register"              # "register" | "auto" | "off"
OVID_TIMEOUT_SECONDS: 5                   # Hard cap so ripping never blocks
```

---

## Proposed Hooks

### 1. `arm/ripper/identify.py`

When `METADATA_PROVIDER` includes `ovid` (or `OVID_ENABLED: true`):

1. Fingerprint the mounted disc using `ovid-client` (`Disc.from_path` / `BDDisc.from_path`).
2. Query `GET {OVID_API_URL}/v1/disc/{fingerprint}` with a hard `OVID_TIMEOUT_SECONDS` (default 5s) timeout.
3. On a high/medium confidence hit:
   - Populate `job.title`, `job.year`, `job.video_type`, `job.imdb_id`, and `job.disctype`.
   - Attach episode-to-title mappings (filtering redundant `play_all` / `combined_episode` tracks already covered by standalone episode titles) and extras metadata to a per-job manifest.
4. On miss, low confidence, timeout, or network error:
   - Log a non-fatal warning and fall through immediately to ARM's existing TMDB/OMDb pipeline.
   - Optionally register the unknown fingerprint (or queue it locally) according to `OVID_SUBMIT_MODE`.

### 2. `arm/ripper/arm_ripper.py` (Post-Rip Renaming)

After MakeMKV finishes ripping tracks to the staging directory, if an OVID manifest is attached to the job:

- Rename mapped episode tracks using Plex/Jellyfin/Emby conventions (`S01E01 - Episode Name.mkv`, `S01E01-E02` for multi-part episodes).
- Place mapped bonus features into standard extras subfolders (`Behind The Scenes/`, `Deleted Scenes/`, `Featurettes/`, `Interviews/`, `Trailers/`).
- Leave unmapped tracks untouched for ARM's default handling.

---

## Non-Blocking Fallback Guarantee

- **Optional dependency:** If `ovid-client` is not installed, ARM skips OVID and uses TMDB/OMDb without error.
- **Hard timeout:** All HTTP calls enforce a 5-second timeout and catch all `requests.RequestException` / `OSError` / `ValueError` exceptions.
- **Offline / air-gapped support:** Pointing `OVID_API_URL` at a self-hosted OVID mirror provides deterministic identification without internet access.

---

## Privacy & Opt-In Registration

- **Read-only by default:** Lookups (`GET /v1/disc/{fingerprint}`) require no authentication and send only the structural disc fingerprint hash—no IP-identifying user metadata or file paths.
- **Opt-in contributions:** Unknown disc registration (`POST /v1/disc/register`) and full metadata submission (`POST /v1/disc`) only run when the operator configures `OVID_API_TOKEN`; `OVID_SUBMIT_MODE` then selects `register` (the default) or `auto`. Setting `OVID_SUBMIT_MODE=off` keeps all unknown discs strictly local.
