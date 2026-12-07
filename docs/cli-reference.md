# CLI Reference (`ovid-client`)

`ovid-client` (`0.3.0`, Python 3.11+) provides the `ovid` CLI for fingerprinting, scanning, looking up, and submitting optical video discs.

See [Installing ovid-client](installation.md) for `pip install ovid-client` and OS system library setup.

## Commands

### `ovid login` / `ovid logout` / `ovid whoami`

```bash
ovid login [--provider github|google|apple|mastodon] [--domain mastodon.social] [--no-browser]
ovid whoami
ovid logout
```

Opens a browser OAuth flow via a local `127.0.0.1` callback, exchanges the one-time authorization code via `POST /v1/auth/exchange`, and stores the token in `~/.config/ovid/config.toml` (`0600`).

### `ovid scan [PATH]`

```bash
ovid scan /dev/sr0
ovid scan --wizard /path/to/disc
ovid scan --batch /path/to/isos [--no-recursive]
```

Options: `--dry-run`, `--json`, `--wait`, `--drive`, `--eject`, `--region A|B|C`, `--api-url`, `--token`.

- **Auto mode**: Fingerprints the disc/ISO/folder, checks OVID, and auto-submits structural + `bdmt` + MPLS chapter metadata if unknown (leaving movie identity empty).
- **Wizard mode (`--wizard`)**: Interactive TMDB search, edition name, and multi-disc set prompt.
- **Batch mode (`--batch`)**: Sequential folder scan with in-run deduplication and non-aborting error reporting (exits `20` if any source fails; `16` for pure-UDF Blu-ray ISOs).

### `ovid fingerprint <PATH> [--json]`

Computes the deterministic fingerprint (`dvdread1-*` primary when `libdvdread` is available with `dvd1-*` alias; `bd2-*`/`uhd2-*` primary with `bd1-aacs-*`/`uhd1-aacs-*` alias). With `--json`, emits normalized `titles` alongside `structure` for Web `/submit`.

### `ovid lookup <FINGERPRINT>`

Queries `GET /v1/disc/{fingerprint}` and renders a Rich summary.

### `ovid submit <PATH> [--region A|B|C]`

Interactive submission wizard for a disc folder, ISO, or drive.
