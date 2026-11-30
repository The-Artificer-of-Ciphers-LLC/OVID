---
phase: 04-sync-protocol-mirror-hardening
plan: 02
status: complete
subsystem: api-sync
tags: [sync, snapshot, cc0-dump, ndjson, pg_dump, retention, latest-symlink, dead-man-ping, keyset-batching]

# Dependency graph
requires:
  - phase: 04-sync-protocol-mirror-hardening
    plan: 01
    provides: dump_cc0.py tracer (gz-bytes hash, sidecar, header line, six-key atomic write) + file-based-SQLite test pattern from test_bootstrap.py
provides:
  - "api/scripts/dump_cc0.py — production dump: keyset batching (default 5000, injectable), --snapshots-root dated YYYY/ layout + atomic latest symlink, --retain prune (8 weekly + 12 monthly), --monthly pg_dump-via-db-container release, dead-man ping (keys first, then ping)"
  - "deploy/run_dump.sh — host cron wrapper for both cadences (documented cron lines; crontab install owned by 04-07)"
  - "api/tests/test_dump_cc0.py — Wave 0 dump test file (10 tests, SYNC-01/SYNC-08)"
affects: [04-05, 04-06, 04-07, 04-08]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "keyset batching (seq_num > last ORDER BY seq_num LIMIT n) inside one REPEATABLE READ transaction"
    - "temp-symlink + os.replace atomic /latest swap (relative link target)"
    - "retention by filename-date groups with exact regex allow-list + --dry-run"
    - "pg_dump via `docker compose exec -T db pg_dump -Fc` (injectable run_pg_dump seam, subprocess never exercised in tests)"
    - "_ping(env_name, suffix) — unset=no-op, httpx.HTTPError logged by env NAME only, never fails the job"

key-files:
  created:
    - api/tests/test_dump_cc0.py
    - deploy/run_dump.sh
  modified:
    - api/scripts/dump_cc0.py

key-decisions:
  - "null-seq discs: logged loudly (dump_null_seq_discs + dump_null_seq_excluded, research A4) and EXCLUDED — the locked v1 record shape (SyncDiffRecord.seq_num: int) cannot represent them and the diff feed's `seq_num > since` never emits them; record_count counts exactly the lines written (gate-2 invariant)"
  - "monthly abort order: artifacts -> pg_dump -> six keys -> symlink -> ping; pg_dump failure returns 1 before any key write and pings /fail"
  - "retention implemented as --retain mode in dump_cc0.py (plan discretion chosen over cron find), counts as module constants RETAIN_WEEKLY=8 / RETAIN_MONTHLY=12"
  - "run_pg_dump command built from OVID_COMPOSE_PROJECT_DIR (default repo root) + OVID_DB_USER/OVID_DB_NAME with compose defaults"

requirements-completed: [SYNC-01, SYNC-08]

commits: 2
plan_head_before: 5d663ec26d047ed3cc189f186d73102905bdef9c
plan_head_after: a3eddd2780bb532e5ba3e9ea5967c336b6d9df79
actuals:
  tokens: 11932
  tasks: 2
  commits: 2

# Metrics
duration: 12min
completed: 2026-11-30
---

# Phase 4 Plan 2: Dump Completeness — Batching, Latest Symlink, Retention, Monthly pg_dump Summary

**Production-shaped CC0 dump: keyset-batched weekly NDJSON under a dated YYYY/ layout with atomic `/latest` symlink, 8+12 retention pruning, monthly NDJSON+`pg_dump -Fc` release run inside the postgres:16-alpine db container, and a never-fails dead-man ping — all 10 Wave 0 dump tests green, full suite 358**

## Performance

- **Duration:** ~12 min
- **Started:** 2026-11-30T13:39:47Z
- **Completed:** 2026-11-30T13:52Z
- **Tasks:** 2
- **Files:** 3 (2 created, 1 modified)

## What Was Built

### Task 1 — batching, publishing layout, retention, ping (`bdae24e`)

1. **Keyset-batched dump loop** (`_write_ndjson`): leading handling removed — see deviation 1; loop is `Disc.seq_num > last ORDER BY seq_num LIMIT batch` (default `DEFAULT_BATCH_SIZE = 5000`, injectable via `dump_discs(batch_size=)` / `--batch-size`) inside the single REPEATABLE READ session (`_open_session` extracted, SQLite fallback kept). Pre-check logs `dump_null_seq_discs count=%d` at WARNING (research A4). `record_count` is counted to equal exactly the lines written (gate-2 invariant preserved for 04-04's bootstrap).
2. **Publishing layout (D-07)**: `--snapshots-root` (default `./snapshots`); weekly writes `{root}/YYYY/ovid-snapshot-YYYYMMDD.ndjson.gz` + sidecar, then `_swap_latest` does temp-symlink + `os.replace` with a **relative** target (`YYYY/<basename>`) so the root is relocatable. `snapshot_url = SNAPSHOT_BASE_URL + /YYYY/<basename>` (unchanged wave-1 rule). `--output` stays as explicit-path override and skips the symlink.
3. **Retention (D-07/T-04-08)**: `prune_snapshots(root, dry_run=)` — walks the root, matches ONLY `^ovid-snapshot-(\d{8})\.ndjson\.gz$` / `^ovid-pgdump-(\d{6})\.dump$`, groups by filename date, keeps last `RETAIN_WEEKLY=8` / `RETAIN_MONTHLY=12`, deletes the rest plus their `.sha256` sidecars; `--retain --dry-run` lists without deleting. The `latest` symlink and any non-matching file are never touched (test asserts strangers survive).
4. **Dead-man ping (D-22/T-04-07)**: `_ping(url_env=DUMP_PING_URL_ENV, suffix="")` — unset env is a silent no-op; `httpx.get(url + suffix, timeout=5.0)` wrapped in `except httpx.HTTPError` logging only the env var NAME. Called once after keys are committed (weekly `main()`); monthly pings `/fail` on pg_dump failure, success ping last.
5. `dump_discs(database_url, output_path)` wave-1 contract kept positionally compatible (test_bootstrap.py untouched and green); %-style logging convention kept; module stays fully importable.

### Task 2 — monthly release + host cron wrapper (`a3eddd2`, plus monthly code/tests in `bdae24e`)

1. **`--monthly` / `run_monthly(url, root)`**: writes the weekly-shape NDJSON + sidecar first (keys NOT yet written), then `run_pg_dump(dest)` — `docker compose --project-directory $OVID_COMPOSE_PROJECT_DIR (default repo root) -f docker-compose.yml -f docker-compose.prod.yml exec -T db pg_dump -U $OVID_DB_USER -Fc $OVID_DB_NAME` redirected to `{root}/YYYY/ovid-pgdump-YYYYMM.dump` (version-exact client from the running postgres:16-alpine container — no postgresql-client installed in the api image, Pattern 1.8/T-04-SC). Non-zero exit removes the partial file and raises `PgDumpError`. Then: dump sidecar (D-08/T-04-06) -> six NDJSON keys in one commit (SYNC-02 route contract stays NDJSON-only, monthly paths logged at INFO) -> symlink swap -> success ping. Failure order verified by test: keys empty, no symlink, rc != 0, `/fail` ping attempted.
2. **`deploy/run_dump.sh`** (D-05): `set -euo pipefail`, cd to repo root (override `OVID_REPO_ROOT`), sources `.env` with `set -a` and never echoes it (T-04-07), `docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm api python scripts/dump_cc0.py --snapshots-root ${OVID_SNAPSHOTS_ROOT:-/srv/snapshots}`, appends `--monthly --retain` for the monthly arg, tees to `${OVID_DUMP_LOG_DIR:-/var/log/ovid-dump}/<mode>.log`; exact weekly-Sunday + monthly-1st cron lines are comments at the top (crontab installed by the owner in 04-07). `bash -n` clean.

## Verify Outputs

- `cd api && ../.venv/bin/python -m pytest tests/test_dump_cc0.py -q` → **10 passed** (7 Task-1 + 2 monthly + retention/ping split as classes; file contains all seven Task-1 names incl. `test_hash_of_file_matches_sidecar_and_sync_state`, and both monthly tests)
- `cd api && ../.venv/bin/python -m pytest -q` (full suite) → **358 passed, 0 failed** (348 wave-1 baseline + 10 new; run twice — after Task 1 and after Task 2; no existing assertion touched)
- `bash -n ../deploy/run_dump.sh` (from cwd api/) → clean; `chmod +x` applied
- Acceptance greps: `--retain`, `--snapshots-root`, `HEALTHCHECK_DUMP_PING_URL`, `seq_num >` loop, `--monthly`, `run_pg_dump` with `exec -T db pg_dump` + `-Fc` — all present in `api/scripts/dump_cc0.py`

## Task Commits

1. **Task 1** — `bdae24e` `feat(04-02): keyset-batched weekly dump with latest symlink, retention, and dead-man ping` (dump_cc0.py + test_dump_cc0.py)
2. **Task 2** — `a3eddd2` `feat(04-02): host cron wrapper for weekly/monthly CC0 dumps with env-sourced secrets` (deploy/run_dump.sh)

**Commit-granularity note:** `dump_cc0.py` + `test_dump_cc0.py` were developed as one TDD pass over a shared file, so Task 2's monthly code and both monthly tests ride in the Task 1 commit; the Task 2 commit carries the wrapper. Ledger-measured plan commit count: 2.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Contract conflict] Null-seq discs are logged-and-excluded, not written**
- **Found during:** Task 1 (test_batching RED run)
- **Issue:** The plan's action says null-seq discs go "in one leading batch ordered nulls-first so they are never silently excluded", but the wave-locked v1 record shape (`app/schemas.py: SyncDiffRecord.seq_num: int`, one-way contract per D-01/D-21) rejects `None` — `build_sync_disc` raises pydantic ValidationError on any null-seq disc. The `/v1/sync/diff` route (`app/routes/sync.py:131` `Disc.seq_num > since`) likewise never emits them, so a snapshot line for a null-seq disc would break feed/snapshot shape parity and, if `record_count` counted it, every mirror's gate-2 equality.
- **Fix:** Keep the plan's A4 pre-check verbatim (`dump_null_seq_discs count=%d` WARNING) and add a second loud WARNING `dump_null_seq_excluded count=%d reason=v1_record_requires_int_seq_num`; `record_count` counts exactly the lines written (non-rejected AND non-null-seq). One bad row now logs loudly instead of killing the weekly dump; nothing is silently excluded. The alternative — relaxing `SyncDiffRecord.seq_num` to Optional — is a wire-contract change explicitly outside this plan (Rule 4 territory, contract confirmed one-way in 04-CONTEXT).
- **Files modified:** `api/scripts/dump_cc0.py`, `api/tests/test_dump_cc0.py` (test_batching asserts log + exclusion + header-count equality)
- **Commit:** `bdae24e`

**Total deviations:** 1 (Rule 1). No stubs, no skipped tests, no weakened assertions elsewhere.

## Ops Checkpoint Notes (for 04-07 — live-container items deliberately NOT in pytest)

- **Retention:** run `docker compose run --rm api python scripts/dump_cc0.py --snapshots-root /srv/snapshots --retain --dry-run` on holodeck first; the printed list is the exact delete set (D-07 counts 8+12). `run_dump.sh monthly` already appends `--retain` after `--monthly`.
- **Dead-man ping:** create the healthchecks.io check, put the URL in holodeck `.env` as `HEALTHCHECK_DUMP_PING_URL` (never echoed by the wrapper; logs name only). Run one manual weekly dump and confirm the check turns green; failure path is the `/fail` suffix (monthly pg_dump failure only — the daemon fail URL is 04-04's).
- **Monthly mode container requirement (flag for 04-07):** `run_monthly` shells out to `docker compose exec -T db pg_dump` from *inside* the one-shot api container, per plan. That requires the api container to see the docker CLI + socket and the compose project (`OVID_COMPOSE_PROJECT_DIR`), and the snapshots volume mounted at `/srv/snapshots`. If mounting the socket is unacceptable on holodeck, the 04-07 owner checkpoint should move the `pg_dump` step host-side (`run_dump.sh` running the exec itself, same command string) — the NDJSON/key semantics in dump_cc0.py are unaffected. No live-container path is exercised by tests (subprocess mocked, per plan).
- **Crontab:** exact lines are comments at the top of `deploy/run_dump.sh`; owner installs in 04-07 (D-05).

## Deferred Items (owned by sibling plans — untouched here by design)

- Root `scripts/dump_cc0.py` + `.github/workflows/cc0-dump.yml` — 04-08 retires (T-04-04); credential rotation note from 04-01 still stands.
- snapshots volume / Caddy mount of `/srv/snapshots`, crontab install, ping check creation — 04-05/04-07.
- Staleness gate, Range-resume, parity/freeze, daemon ping hooks — 04-04.

## Next Plan Readiness

- 04-05 can mount the real snapshots root: layout is `{root}/YYYY/…` + relative `latest` symlink, exactly what Caddy `file_server` serves (Pattern 2).
- 04-06 spec can cite implemented behavior: retention counts, abort ordering, ping rules, null-seq exclusion rule are all in code + tests now.
- 04-07 has one documented host entrypoint (`deploy/run_dump.sh`) for both cadences.

## Self-Check: PASSED

- `api/tests/test_dump_cc0.py`, `deploy/run_dump.sh` present on disk; `api/scripts/dump_cc0.py` carries the committed changes.
- Commits `bdae24e`, `a3eddd2` are ancestors of HEAD on `gsd/phase-04-sync-protocol-mirror-hardening`; ledger-measured plan commit count: 2.
- Full suite re-run post-commits: 358 passed.

---
*Phase: 04-sync-protocol-mirror-hardening*
*Completed: 2026-11-30*
