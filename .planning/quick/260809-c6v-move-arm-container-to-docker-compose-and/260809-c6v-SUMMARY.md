---
quick_id: 260809-c6v
slug: move-arm-container-to-docker-compose-and
status: complete
date: 2026-08-09
---

# Summary: ARM on Docker Compose + image refresh

## What changed

| Commit | Change |
|---|---|
| `1bc6436` | `docker-compose.arm.yml` — new standalone `ovid-arm` Compose project |
| `a80ea2b` | `arm/identify_original.py` refreshed from the current ARM image |
| `23a287c` | `arm/start_arm_container.sh` deleted; `docs/arm-integration.md` deployment guide added |

## Findings

**Nothing was version-pinned.** `ARM_IMAGE` in the deleted script already read `:latest`. The
staleness was purely that the container had never been recreated against a fresh pull — it had
been running since 2026-08-07 on an image built 2026-01-15.

**The vendored snapshot was the real risk.** `arm/identify_original.py` is bind-mounted *over*
the image's own `identify.py`, so pulling a new image without re-extracting it would have run
January code against August internals — and made the upgrade a no-op for identification.
Upstream had moved 73 lines: `check_if_mounted` → `find_mount`/`check_mount` (mountpoint now
discovered via `findmnt --json` and assigned onto the job rather than assumed), a new
`from arm.models import Job` import, `utils.RipperException` in place of a bare `Exception`, and
a guard refusing the `"not identified"` placeholder title, which had been fuzzy-matching an
unrelated film and overwriting `job.title`. `identify(job)` survived, so the shim contract held.

## Verification

- `arm/tests`: 12 passed (`ovid-client/.venv`, `PYTHONPATH=.`)
- `docker compose -f docker-compose.arm.yml config`: valid locally and on holodeck
- Live-container parity check before the swap: all 10 mounts, env vars, entrypoint, cmd, cpuset,
  privileged flag, device and port binding matched the Compose translation
- Post-deploy on holodeck: container `healthy`, running image `2a5a7875`, project `ovid-arm`,
  mounted `identify_original.py` hashes to the image copy (`f2746c53…`), `ovid-client` installed
  by the wrapper, shim imports and resolves `identify(job)` with the new `check_mount`/`find_mount`
  helpers present on the delegated module

## Deliberate deviations

- `restart: unless-stopped` (script used `always`) — matches the rest of the stack and keeps a
  deliberately-stopped ripper stopped across daemon restarts.
- Container joins only `ovid-prod_default`, not the default bridge as well. The old dual-network
  setup existed because `docker run` can only attach one network at start; published ports work
  regardless of network, and the network is not `internal`, so egress for TMDB/OMDb is unaffected.
- Deployed compose file lives at `/home/trekkie/ovid-arm/` on holodeck rather than in
  `/home/trekkie/OVID/`, to avoid colliding with that checkout when this branch is eventually
  merged and pulled there.

## ARM database migration (done)

The 7-month image jump left ARM's schema behind — head `edf2272c0a9d`, db `50d63e3650d2`. ARM
does not self-migrate; the upgrade is user-initiated via `arm_db_migrate()` (POST `/dbupdate`
with `dbfix=migrate` in the UI). Run on user authorization after two backups: an explicit
`/home/arm/db/arm.db.pre-upgrade-2026-08-09`, plus ARM's own automatic
`arm.db_migration_2026-08-09_1305`.

Result: `ARM head: edf2272c0a9d database: edf2272c0a9d` → "Database is now up to date", optical
drive re-detected. Container restarted; zero DB warnings since, health `healthy`, UI HTTP 200,
`/health` on `ovid-prod-api` returns `{"status":"ok"}` from inside the container, and the shim
resolves `identify(job)` with both `lookup_ovid` and `submit_to_ovid` wired.

## Open items

1. **Staged shim files on holodeck are older than repo HEAD.** `/home/arm/ovid/identify.py`
   (11542 b) and `identify_ovid.py` (9796 b) date from Apr 4 and predate the repo copies
   (13147 b / 11326 b), which include the Phase 05 alias-submission work. Deliberately left
   alone — deploying them changes ripping behavior and is a separate decision from refreshing ARM.
