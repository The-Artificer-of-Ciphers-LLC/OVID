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
- Use **`--wizard`** (or `ovid submit`) to attach full TMDB movie or TV series identity (set `TMDB_ACCESS_TOKEN` or `TMDB_API_KEY`; supports `movie:<id>`, `tv:<id>`, TMDB URLs, and partial-title fallback), edition names, and box-set membership. For multi-disc sets (`Total discs > 1`), `ovid scan --wizard` automatically ejects after each disc and prompts for the next disc in sequence.
- **Double-sided DVDs & aspect ratio:** `ovid` reads `disc_side` (`1` = Side A, `2` = Side B) and `aspect_ratio` (`4:3`/`16:9`) directly from DVD IFO headers. Scan each side of a double-sided disc separately; both can be linked into the same set.
- **Hybrid DVD-Audio discs:** Discs with both a non-empty `AUDIO_TS/` and a `VIDEO_TS/` compatibility zone are auto-detected by `ovid` and default to `content_type = "special"` with `edition_name = "DVD-Audio"`. Pure `AUDIO_TS`-only discs without `VIDEO_TS/` are outside OVID's scope (use MusicBrainz/Discogs).
- **macOS drive tips:** Pass `--drive /dev/diskN --wait` to wait for insertion on a specific drive. If macOS blocks drive access with `EPERM`, see [How to install ovid-client](installation.md).

See [CLI Reference (`ovid-client`)](cli-reference.md) for all flags (`--drive`, `--wait`, `--eject`, `--no-eject`, `--tv-layout`, `--region`, `--dry-run`, `--json`) and `ovid eject`, or [How to map TV series episodes](tv-series.md) for TV box sets.

## Option 2: Submit via the Web UI (`/submit`)

1. Generate a fingerprint JSON file locally:

   ```bash
   ovid fingerprint --json /path/to/VIDEO_TS > disc.json
   ```

2. Sign in on [oviddb.org](https://oviddb.org), open `/submit`, and upload `disc.json`.
3. Enter the release title, year, edition, and optional region/UPC/TMDB/IMDb/set/chapter details, then submit.

All first-time submissions start as `unverified` and promote automatically to `verified` once a second independent contributor submits matching structure (see [About Verification and Moderation](moderation.md)).
