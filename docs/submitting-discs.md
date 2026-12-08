# How to submit discs to OVID

You can submit disc metadata using the **`ovid` CLI** or the **Web UI** (`/submit`).

## Option 1: Submit with the `ovid` CLI (Recommended)

First install `ovid-client` (see [How to install ovid-client](installation.md)), then authenticate:

```bash
ovid login
```

Scan a disc, ISO, or folder:

```bash
ovid scan /dev/sr0          # auto mode: registers fingerprint/structure on miss
ovid scan --wizard /dev/sr0 # guided mode: TMDB search, edition, and multi-disc set
ovid scan --batch ~/isos    # batch mode: recursively scan an ISO directory
```

- Use **auto mode** (`ovid scan`) for quick structural capture: if a disc volume label is present, `ovid` submits it to `POST /v1/disc`; otherwise it registers the fingerprint via `POST /v1/disc/register` (`pending_identification`).
- Use **`--wizard`** (or `ovid submit`) to attach full TMDB movie identity, edition names, and box-set membership.
- **Hybrid DVD-Audio discs:** Discs with both a non-empty `AUDIO_TS/` and a `VIDEO_TS/` compatibility zone are auto-detected by `ovid` and default to `content_type = "special"` with `edition_name = "DVD-Audio"`. Pure `AUDIO_TS`-only discs without `VIDEO_TS/` are outside OVID's scope (use MusicBrainz/Discogs).

See [CLI Reference (`ovid-client`)](cli-reference.md) for all flags (`--drive`, `--wait`, `--eject`, `--region`, `--dry-run`, `--json`).

## Option 2: Submit via the Web UI (`/submit`)

1. Generate a fingerprint JSON file locally:

   ```bash
   ovid fingerprint --json /path/to/VIDEO_TS > disc.json
   ```

2. Sign in on [oviddb.org](https://oviddb.org), open `/submit`, and upload `disc.json`.
3. Enter the release title, year, edition, and optional region/UPC/TMDB/IMDb/set/chapter details, then submit.

All first-time submissions start as `unverified` and promote automatically to `verified` once a second independent contributor submits matching structure (see [About Verification and Moderation](moderation.md)).
