# ARM Integration Guide

Integrate [OVID](https://oviddb.org) into [ARM (Automatic Ripping Machine)](https://github.com/automatic-ripping-machine/automatic-ripping-machine) for accurate, disc-level metadata identification. OVID provides a fingerprint-based lookup that identifies the exact disc pressing — not just the movie title — giving ARM the correct title, edition, track layout, and region information in a single API call.

---

## What OVID Provides vs. TMDB / OMDb

| Capability | OVID | TMDB / OMDb |
|-----------|------|-------------|
| Identifies **exact disc pressing** | ✅ | ❌ |
| Distinguishes editions (Theatrical, Director's Cut, etc.) | ✅ | ❌ |
| Provides track layout (titles, chapters, audio streams) | ✅ | ❌ |
| Region and disc format metadata | ✅ | ❌ |
| Works offline with a local mirror | ✅ | ❌ |
| Movie title and year | ✅ | ✅ |
| Cast, crew, posters, plot summary | ❌ | ✅ |

**OVID and TMDB are complementary.** OVID identifies *which disc* is in the drive and provides ripping-relevant metadata (track layout, edition, region). TMDB provides *movie-level* metadata (cast, plot, artwork). ARM can query OVID first for disc identification, then enrich with TMDB data for media server libraries.

---

## Configuration

Add the following environment variables to your ARM configuration (typically `arm.yaml` or your environment file):

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `OVID_ENABLED` | Yes | `false` | Set to `true` to enable OVID lookups |
| `OVID_API_URL` | No | `https://api.oviddb.org` | OVID API endpoint for disc lookups |
| `OVID_MIRROR_URL` | No | *(none)* | If set, used instead of `OVID_API_URL` — for local mirror setups |

### Minimal configuration (public API)

```yaml
# arm.yaml
OVID_ENABLED: true
```

This uses the public OVID API at `https://api.oviddb.org`. No API key is required — disc lookups are free and unauthenticated.

### Local mirror configuration

```yaml
# arm.yaml
OVID_ENABLED: true
OVID_API_URL: http://192.168.1.50:8000
```

Replace `192.168.1.50` with the IP address of your OVID mirror server. See the [Self-Hosting Guide](self-hosting.md) to set up a local mirror.

---

## Integration Code Sample

ARM's `identify.py` module can be extended with an OVID provider. The following code shows how OVID fits into ARM's metadata lookup chain:

```python
# In ARM's metadata lookup chain (identify.py):
def identify_disc(drive_path, settings):
    # 1. Try OVID first (disc-level fingerprint)
    if settings.get("OVID_ENABLED"):
        from ovid import Disc, OVIDClient

        # Use mirror URL if configured, otherwise the public API
        base_url = settings.get(
            "OVID_MIRROR_URL",
            settings.get("OVID_API_URL", "https://api.oviddb.org"),
        )

        disc = Disc.from_path(drive_path)
        client = OVIDClient(base_url=base_url)
        result = client.lookup(disc.fingerprint)

        if result and result.confidence in ("high", "medium"):
            return build_arm_job_from_ovid(result)

    # 2. Fall back to existing TMDB/OMDb lookup
    return identify_via_tmdb(drive_path, settings)
```

### How it works

1. **Fingerprint the disc** — `Disc.from_path()` reads the disc structure (IFO files for DVD, AACS certificate hash for Blu-ray) and computes a unique fingerprint.
2. **Look up the fingerprint** — `OVIDClient.lookup()` sends a `GET /v1/disc/{fingerprint}` request to the OVID API (public or local mirror).
3. **Check confidence** — OVID returns a confidence level based on how many independent contributors have verified the disc. High/medium confidence means at least one verification.
4. **Build the ARM job** — If OVID returns a match, use the disc metadata (title, edition, tracks) to build the ARM ripping job.
5. **Fall back** — If OVID doesn't have the disc or confidence is low, ARM falls back to its existing TMDB/OMDb lookup chain.

### Installing ovid-client

The `ovid` Python library provides `Disc` and `OVIDClient`:

```bash
pip install ovid-client
```

Or install from source:

```bash
git clone https://github.com/The-Artificer-of-Ciphers-LLC/OVID.git
cd OVID/ovid-client
pip install -e .
```

**System dependencies:** `ovid-client` prefers `libdvdread` when it is available, and falls back to the OVID-DVD-1 structural hash when it is not. In the current migration phase, `Disc.from_path(...).fingerprint` still returns the `dvd1-*` OVID-DVD-1 fingerprint so lookups and submissions remain compatible. `libaacs` is optional for Blu-ray.

---

## Deploying the OVID shim into ARM

ARM has no plugin system, so OVID hooks in by bind-mounting a shim over ARM's own
`identify.py`. The container is managed by `docker-compose.arm.yml` as a standalone Compose
project named `ovid-arm`.

### How the shim is wired

| Host file (staged in `$ARM_OVID_DIR`) | Mounted at | Role |
|---|---|---|
| `identify.py` | `/opt/arm/arm/ripper/identify.py` | The shim. Exports `identify(job)` — what ARM's `main.py` calls. Tries OVID first, delegates on miss. |
| `identify_original.py` | `/opt/arm/arm/ripper/identify_original.py` | Verbatim copy of ARM's own `identify.py`, extracted from the image. The shim delegates to this. |
| `identify_ovid.py` | `/opt/arm/arm/ripper/identify_ovid.py` | OVID lookup/fingerprint/submit helpers. |
| `entrypoint_wrapper.sh` | `/entrypoint_wrapper.sh` | Runs before ARM's init: installs the `ovid-client` wheel, then `exec`s `/sbin/my_init`. |
| `ovid_client-<version>-py3-none-any.whl` | same path under `/home/arm/ovid/` | Installed by the wrapper. |

### Operator setup

1. Stage the integration files on the ARM host (default `ARM_OVID_DIR=/home/arm/ovid`):

    ```bash
    scp arm/identify_ovid.py arm/identify.py arm/entrypoint_wrapper.sh \
        armhost:/home/arm/ovid/
    ```

2. Extract ARM's own `identify.py` from the image and stage it as `identify_original.py`:

    ```bash
    cid=$(docker create automaticrippingmachine/automatic-ripping-machine:latest)
    docker cp "$cid:/opt/arm/arm/ripper/identify.py" /home/arm/ovid/identify_original.py
    docker rm -f "$cid"
    ```

    Keep `arm/identify_original.py` in this repo in sync with whatever the deployed image
    contains — see [Refreshing the ARM image](#refreshing-the-arm-image).

3. Build and stage the client wheel:

    ```bash
    (cd ovid-client && python -m build --wheel)
    scp ovid-client/dist/ovid_client-*-py3-none-any.whl armhost:/home/arm/ovid/
    ```

4. Ensure the wrapper is executable — **Compose cannot `chmod` a bind mount**, so the host
   file's mode is what the container gets:

    ```bash
    chmod 755 /home/arm/ovid/entrypoint_wrapper.sh
    ```

5. Bring the OVID API stack up first. ARM joins its network as an *external* network, so
   Compose will not create it.

### Running ARM

```bash
docker compose -f docker-compose.arm.yml up -d      # start
docker compose -f docker-compose.arm.yml logs -f    # follow
docker compose -f docker-compose.arm.yml down       # stop and remove
```

ARM is deliberately a separate Compose project from `ovid-prod`, so `docker compose down` on
the API stack cannot kill a rip in progress, and hosts with no optical drive never have to
parse a service that demands `/dev/sr0` and `--privileged`.

Every OVID overlay mount sets `create_host_path: false`. A missing or misnamed staged file
therefore aborts `up` with a clear error, instead of Docker silently creating a *directory*
where a `.py` file belongs and ARM failing much later, mid-rip.

### Configuration

All host-specific values are environment variables with defaults — set them in a `.env`
beside the Compose file, or export them:

| Variable | Default | Purpose |
|---|---|---|
| `OVID_NETWORK` | `ovid-prod_default` | External network of the OVID API stack to join |
| `OVID_API_URL` | `http://ovid-prod-api:8000` | API base URL, resolved on that network |
| `OVID_API_TOKEN` | *(empty)* | JWT for authenticated auto-submission |
| `OVID_ENABLED` | `true` | Set `false` to bypass OVID entirely |
| `ARM_OVID_DIR` | `/home/arm/ovid` | Where the staged integration files live |
| `ARM_HOME`, `ARM_MUSIC_DIR`, `ARM_LOGS_DIR`, `ARM_MEDIA_DIR`, `ARM_CONFIG_DIR` | under `/home/arm` | ARM's standard data paths |
| `OVID_CLIENT_WHEEL` | `ovid_client-0.1.0-py3-none-any.whl` | Wheel filename to install |
| `ARM_OPTICAL_DEVICE` | `/dev/sr0` | Optical drive to pass through |
| `ARM_CPUSET` | `2-7` | CPU pinning for transcode load |
| `ARM_UI_PORT` | `8080` | Host port for ARM's web UI |
| `ARM_UID`, `ARM_GID` | `1001`, `1002` | Ownership of ripped media |

### Refreshing the ARM image

The image is intentionally **unpinned** (`:latest`). Pulling alone changes nothing — the
container must be recreated, and the vendored snapshot must be refreshed in the same pass:

```bash
# 1. Confirm no rip is in progress before recreating.
docker exec arm-rippers ps aux | grep -iE 'makemkv|handbrake|abcde'

# 2. Pull.
docker compose -f docker-compose.arm.yml pull

# 3. Re-extract identify_original.py from the NEW image (see step 2 above).
#    Skipping this runs the OLD identify.py against the NEW ARM internals.

# 4. Recreate.
docker compose -f docker-compose.arm.yml up -d
```

Step 3 is the one that bites. Because `identify_original.py` is mounted *over* the image's
copy, a stale snapshot both negates the upgrade for disc identification and risks running old
code against changed `arm.ripper.utils` / `arm.models` internals. After re-extracting, diff it
against `arm/identify_original.py` in this repo and commit any drift — and confirm upstream
still exports `identify(job)`, which is the only contract the shim depends on.

---

## Fallback Behavior

OVID is designed to be non-blocking — if it's unavailable, ARM continues normally:

| Scenario | Behavior |
|----------|----------|
| `libdvdread` unavailable | DVD fingerprinting falls back to OVID-DVD-1. ARM does not need to branch on this condition. |
| OVID API unreachable | `OVIDClient.lookup()` times out (default: 5 seconds) and returns `None`. ARM falls back to TMDB/OMDb. |
| Disc not in OVID database | API returns `404`. ARM falls back to TMDB/OMDb. |
| Low confidence match | ARM ignores the result and falls back to TMDB/OMDb. |
| OVID returns a match | ARM uses OVID metadata. No TMDB/OMDb call needed for disc identification. |
| Network is completely offline | With a [local mirror](self-hosting.md), lookups still work. Without a mirror, falls back to TMDB/OMDb (which also requires internet). |

**Key design principle:** OVID failure should never block a rip. The lookup is always a best-effort enhancement to ARM's existing identification pipeline.

---

## Using a Local Mirror for Offline Ripping

For fully offline disc identification — no internet required during ripping:

1. **Set up an OVID mirror** on your local network. See the [Self-Hosting Guide](self-hosting.md) for step-by-step instructions.
2. **Point ARM at the mirror** by setting `OVID_API_URL` to your mirror's address.
3. **Rip without internet** — ARM queries your local mirror for disc metadata. The mirror syncs from the canonical server when internet is available, but lookups are entirely local.

This is the recommended setup for dedicated ripping stations or air-gapped environments.

```
┌───────────────┐     ┌──────────────┐     ┌───────────────────┐
│   ARM Server  │────▶│  OVID Mirror │────▶│  PostgreSQL (local)│
│  (ripping PC) │     │  (port 8000) │     │                   │
└───────────────┘     └──────┬───────┘     └───────────────────┘
                             │ (periodic sync when online)
                             ▼
                      ┌──────────────┐
                      │ api.oviddb.org│
                      │  (canonical) │
                      └──────────────┘
```

---

## Contributing Disc Data Back

When ARM rips a disc that isn't in the OVID database, you can submit it to help the community:

```bash
# Interactive submission wizard
ovid submit /path/to/VIDEO_TS --api-url https://api.oviddb.org --token YOUR_JWT
```

The wizard walks you through: fingerprint → search TMDB for the title → pick the release → confirm edition and disc number → submit.

New submissions require verification by a second contributor before they're considered confirmed. See the [Contributing Guide](contributing.md) for details.

---

## API Endpoints Used by ARM

| Method | Endpoint | Auth | Description |
|--------|----------|------|-------------|
| `GET` | `/v1/disc/{fingerprint}` | No | Look up disc metadata by fingerprint |
| `GET` | `/v1/search?q=` | No | Search releases by title (used by submit wizard) |
| `GET` | `/health` | No | Check if the OVID API is reachable |

Full API documentation: [API Reference](api-reference.md)

---

## Next Steps

- [Self-Hosting Guide](self-hosting.md) — set up a local OVID mirror
- [CLI Reference](cli-reference.md) — `ovid` command-line tool usage
- [Fingerprint Spec](fingerprint-spec.md) — how OVID-DVD-1 fingerprints work
- [Contributing](contributing.md) — submit disc data to the community database
