# Tutorial: Identify your first disc in ARM with OVID

In this tutorial, we will install the `ovid-arm` integration package, sign in to OVID, stage the Docker integration files, verify the environment, run a direct disc lookup, and preview a post-rip rename.

## Prerequisites

- Python `3.10+` and `pip`
- An optical drive or mounted disc image at `/mnt/dev/sr0`
- A local directory with ripped `.mkv` tracks for the rename preview

## 1. Install `ovid-client` and `ovid-arm`

First, install the OVID client library and the `v0.5.2` `ovid-arm` release wheel:

```bash
pip install ovid-client
pip install https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/download/v0.5.2/ovid_arm-0.5.2-py3-none-any.whl
```

Verify that the `ovid-arm` command is available:

```bash
ovid-arm --help
```

The output should look like this:

```text
Usage: ovid-arm [OPTIONS] COMMAND [ARGS]...

  OVID integration CLI for Automatic Ripping Machine (ARM).

Options:
  --help  Show this message and exit.

Commands:
  doctor     Run diagnostic checks for OVID ARM integration.
  install    Install OVID integration for Docker staging or bare-metal ARM.
  lookup     Fingerprint a disc and look it up in OVID.
  pending    Inspect and submit locally queued unknown discs.
  rename     Rename ripped tracks in RIP_DIR using an OVID manifest.
  uninstall  Restore ARM's original identify.py and remove OVID shim files.
```

## 2. Sign in to OVID

Sign in to your OVID account so you can register or submit unknown discs later:

```bash
ovid login
```

Confirm your active session:

```bash
ovid whoami
```

You will see your authenticated handle and user ID printed to the terminal.

## 3. Stage the ARM integration

Now stage the OVID integration files for Docker ARM into `/home/arm/ovid`:

```bash
ovid-arm install --mode docker
```

You will see:

```text
Staged Docker OVID files into /home/arm/ovid (state: /home/arm/ovid/state)
```

Check the staged directory to confirm the shim files and `state/` directory are in place:

```bash
ls -la /home/arm/ovid
```

Notice that `identify.py`, `identify_ovid.py`, `pending_queue.py`, `post_rip.py`, `entrypoint_wrapper.sh`, and the `state/` directory are now present. We use this staged directory so ARM's container can mount the OVID hook without modifying the upstream image; see [the `ovid-arm` reference](ovid-arm-reference.md#staged-files-container-bind-mounts) for the full file map.

## 4. Verify connectivity and environment

Run the diagnostic check against `https://api.oviddb.org`:

```bash
ovid-arm doctor --api-url https://api.oviddb.org
```

You will see the `OVID ARM Doctor` table:

```text
                       OVID ARM Doctor
┏━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Check       ┃ Status ┃ Detail                                      ┃
┡━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ ovid_client │ PASS   │ ovid-client 0.5.2 installed                 │
│ libdvdread  │ PASS   │ libdvdread found at /usr/lib/...            │
│ api_health  │ PASS   │ https://api.oviddb.org/health returned 200  │
│ api_token   │ WARN   │ No OVID_API_TOKEN or .ovid_token configured │
│ arm_hook    │ WARN   │ /opt/arm/arm/ripper not found               │
│ state_dir   │ PASS   │ /home/arm/ovid/state writable (0 pending)   │
└─────────────┴────────┴─────────────────────────────────────────────┘
```

Notice that `api_token` and `arm_hook` show `WARN` when running outside the ARM container without `OVID_API_TOKEN` set, and `ovid-arm doctor` exits `0` because no check failed.

## 5. Run a direct disc lookup

Insert or mount a disc at `/mnt/dev/sr0` and query OVID directly:

```bash
ovid-arm lookup /mnt/dev/sr0 --api-url https://api.oviddb.org
```

For a matched disc, you will see the `OVID Disc Lookup` table showing the title, year, identifiers, and mapped episode/extra counts:

```text
              OVID Disc Lookup
┏━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Field       ┃ Value                         ┃
┡━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ fingerprint │ dvdread1-example-disc-r1-us   │
│ title       │ Example Series                │
│ year        │ 2005                          │
│ video_type  │ dvd                           │
│ confidence  │ high                          │
│ imdb_id     │ tt0123456                     │
│ tmdb_id     │ 12345                         │
│ episodes    │ 4                             │
│ extras      │ 2                             │
└─────────────┴───────────────────────────────┘
```

The `episodes` and `extras` rows are missing for an `unverified` disc, because OVID withholds its title layout until a second contributor [confirms it](moderation.md).

## 6. Preview a post-rip Plex/Jellyfin rename

When OVID matches a disc during an ARM rip, it writes a manifest file to `/home/arm/ovid/state/ovid_manifest_<id>.json`. Preview how `ovid-arm rename` organizes ripped MakeMKV tracks without modifying any files:

```bash
ovid-arm rename /path/to/rip --manifest /home/arm/ovid/state/ovid_manifest_<id>.json --dry-run
```

The output should look something like this:

```text
                 OVID Post-Rip Rename Plan (Dry Run)
┏━━━━━━━┳━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Title ┃ Kind    ┃ Source                 ┃ Destination                                   ┃
┡━━━━━━━╇━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│     0 │ episode │ /path/to/rip/t00.mkv   │ /path/to/rip/Season 01/Example - S01E01.mkv   │
│     1 │ extra   │ /path/to/rip/t01.mkv   │ /path/to/rip/Behind The Scenes/Making Of.mkv  │
└───────┴─────────┴────────────────────────┴───────────────────────────────────────────────┘
```

Because `--dry-run` is set, no files are moved or renamed on disk.

You have now installed `ovid-arm`, verified your OVID connection, looked up a disc, and previewed a media-server rename.

## Next

- [How to integrate OVID with ARM](arm-integration.md) — deploy the full Docker or bare-metal ARM integration, configure auto-submission, and manage pending discs
- [`ovid-arm` CLI & Configuration Reference](ovid-arm-reference.md) — full subcommand flags, environment variables, JSON schemas, and fallback behavior
