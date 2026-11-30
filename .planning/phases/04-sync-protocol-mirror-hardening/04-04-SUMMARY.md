---
phase: 04-sync-protocol-mirror-hardening
plan: 04
status: complete
subsystem: api-sync
tags: [sync, bootstrap, resume, range, if-range, staleness, install-uuid, user-agent, dead-man-ping, backoff, parity, freeze, unfreeze, env-surface]

# Dependency graph
requires:
  - phase: 04-sync-protocol-mirror-hardening
    plan: 01
    provides: "bootstrap() gates 1-3 + _download_snapshot + _mock_bootstrap_client fixtures (hardened in place, not forked)"
  - phase: 04-sync-protocol-mirror-hardening
    plan: 02
    provides: "dump_cc0._ping env-var convention (mirrored for the daemon side)"
  - phase: 04-sync-protocol-mirror-hardening
    plan: 03
    provides: "sync_once head/protocol handling + run_daemon backoff loop wrapped by parity/freeze + pings"
provides:
  - "api/scripts/sync.py — download_snapshot (HEAD + Range/206/If-Range/416 resume, validator cached in sync_state), check_snapshot_staleness (server-clock age vs SYNC_SNAPSHOT_MAX_AGE_DAYS), get_install_uuid + _sync_client (D-23 UA), _ping (D-22 success/fail dead-man), check_parity + unfreeze + --unfreeze (D-18/D-19, K=3)"
  - ".env.example — Sync daemon / snapshot ops section (5 env vars, secret-marked)"
  - "api/tests/test_bootstrap.py — 6 resume/staleness tests (httpx.MockTransport)"
  - "api/tests/test_sync_daemon.py — 10 identity/ping/backoff/parity/freeze tests"
affects: [04-06, 04-07]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "RFC Range resume: HEAD Accept-Ranges + Range/If-Range on retry; only 206 appends, 200-with-offset restarts from zero, 416 = partial-at-EOF (gate 1 arbitrates)"
    - "server-time-to-server-time staleness (head timestamp - generated_at) so client clock skew cannot fake freshness; local-clock fallback only when head timestamp missing"
    - "httpx.MockTransport handlers must return stream=httpx.ByteStream(...) — content= arrives pre-read and StreamConsumed on iter_raw"
    - "dead-man _ping(env_name, suffix): unset=no-op, httpx.HTTPError logged by env NAME only (T-04-14), never raised"
    - "parity streak in sync_state (parity_mismatch_streak), freeze key frozen_reason (String(255)-truncated), operator-only unfreeze — no auto-wipe, no auto-unfreeze"

key-files:
  created: []
  modified:
    - api/scripts/sync.py
    - api/tests/test_bootstrap.py
    - api/tests/test_sync_daemon.py
    - .env.example

key-decisions:
  - "resume survives process restarts: bootstrap temp moved from one-shot mkdtemp to a persistent {tempdir}/ovid-bootstrap/snapshot.ndjson.gz fixed path; the partial is KEPT only on httpx transport errors (keep_partial) and deleted after any completed/gate-failed run"
  - "a HEAD-discovered validator that differs from the stored one discards the partial immediately (before If-Range is even sent) — refreshing the store first would have defeated the T-04-13 mid-resume-swap guard"
  - "staleness gate lives in bootstrap (the only snapshot consumer); check_snapshot_staleness is exported as the shared helper the daemon path uses per plan wording — the diff-sync path downloads no snapshot, so D-14 refusal bites at bootstrap/--bootstrap"
  - "parity check runs on idle caught-up cycles too (head_seq <= last_seq branch), which is where silent drift actually becomes visible"
  - "freeze check is the first thing in sync_once — a frozen mirror never even fetches head/diff; each frozen cycle logs the reason and fires the /fail ping"
  - "unexpected (non-HTTPError) daemon exceptions ping /fail immediately (D-22 'explicit errors'); plain network errors just back off — the missing success ping flips healthchecks at grace-period horizon"

requirements-completed: [SYNC-03, SYNC-05]

commits: 3
plan_head_before: 8c611104717ad1fba408ac956bd73a1d3cf5c0f0
plan_head_after: ba484d9dc48c939c8eceeef60cdb3b7d3ee86c7f
actuals:
  tokens: 11727
  tasks: 3
  commits: 3

# Metrics
duration: 8min
completed: 2026-11-30
---

# Phase 4 Plan 4: Bootstrap Hardening — Resume, Staleness, Identity, Dead-man, Parity Freeze Summary

**Mirror resilience layer completed on the shipped bootstrap slice: HTTP Range/206/If-Range resumable download with the SHA gate as ultimate validator (D-12/T-04-13), 14-day server-clock staleness refusal (D-14), install-uuid persisted in sync_state + `ovid-sync-daemon/<ver> (mirror; uuid)` UA on every /v1/sync request (D-23), dead-man success/fail pings + regression-locked 1→30 min backoff (D-22/SYNC-05), and the D-18/D-19 row-count parity cross-check that freezes diff application at last known-good after K=3 mismatched cycles with an operator-only `--unfreeze` — 16 new tests, full suite 390 green**

## Performance

- **Duration:** ~8 min (started 2026-11-30T14:20:29Z)
- **Completed:** 2026-11-30
- **Tasks:** 3
- **Files:** 4 (all modified — bootstrap() hardened in place, not forked)

## What Was Built

### Task 1 — Resumable Range download + staleness refusal (`c91832b`, `feat(04-04)`)

1. **`download_snapshot(client, url, dest_path, db=None)`** replaces `_download_snapshot` (RESEARCH Pattern 3 steps 3-4, RFC semantics per Don't-Hand-Roll): HEAD first learns `Accept-Ranges` and caches the ETag/Last-Modified validator in `sync_state` key `snapshot_dl_validator`; a retry with nonzero temp size sends `Range: bytes={n}-` plus `If-Range` when a validator is stored; **only 206 appends** — a 200 with nonzero offset (Range ignored *or* If-Range mismatch = file replaced mid-download, T-04-13) truncates and restarts from zero; 416 treats the temp file as complete and lets gate 1 (SHA-256) be the arbiter. `iter_raw()` keeps the .gz bytes undecoded. A HEAD-discovered validator that differs from the stored one discards the partial up front.
2. **Resume survives restarts:** bootstrap's temp became a persistent fixed path `{tempdir}/ovid-bootstrap/snapshot.ndjson.gz` (filename still never derived from the URL — T-04-02 rule kept); `finally` deletes it after any completed or gate-failed run but **keeps the partial on `httpx.HTTPError`** so the next invocation resumes.
3. **Staleness gate (D-14):** `check_snapshot_staleness(generated_at, head_timestamp)` computes age **server-time-to-server-time** (canonical head `timestamp` − snapshot `generated_at`), compared against `SYNC_SNAPSHOT_MAX_AGE_DAYS` (env, default 14, invalid values warn-and-default). bootstrap GETs `/v1/sync/head` for the reference timestamp after the scheme allow-list and **before downloading**; refusal logs `snapshot_stale age_days=... max_days=...`, exits 2, no download, no import, no last_seq write. Missing head timestamp (older canonical) → local-clock fallback with a warning.
4. Six tests in `test_bootstrap.py` (TDD: 6 RED → 6 GREEN): `test_resume_206_appends`, `test_resume_200_with_offset_restarts` (fails_when honored — append-instead-of-restart shows as byte-length mismatch), `test_if_range_changed_restarts`, `test_stale_snapshot_refused`, `test_staleness_uses_server_clocks` (frozen `datetime.now` in both directions cannot flip the verdict), `test_max_age_configurable`. Resume tests use `httpx.MockTransport` (sanctioned here); non-download stages keep `MagicMock(spec=httpx.Client)`.

### Task 2 — install-uuid UA, dead-man pings, backoff regression, env surface (`d06f764`, `feat(04-04)`)

1. **`get_install_uuid(db)`** (Pattern 8): reads `sync_state.install_uuid`, creates `uuid4` on first call — lives in the mirror's own DB so container rebuilds keep identity (no new volume). **`_sync_client(db, timeout)`** builds every daemon/sync_once/bootstrap client with `User-Agent: ovid-sync-daemon/{__version__} (mirror; {uuid})` (`__version__ = "0.1.0"`, mirroring main.py's version line; T-04-16: opaque, zero auth meaning).
2. **`_ping(env_name, suffix="")`** mirrors dump_cc0's (T-04-14): unset env = silent no-op; `httpx.get(url + suffix, timeout=5.0)`; `httpx.HTTPError` logged by env NAME only — the URL is never logged. `run_daemon` pings `HEALTHCHECK_SYNC_PING_URL` after each successful cycle and `HEALTHCHECK_SYNC_FAIL_URL` + `/fail` on unexpected exceptions (freeze path pings from Task 3).
3. **Backoff untouched** (SYNC-05 already met) — `test_backoff_doubles_to_cap_and_resets` proves it: 7 failing cycles sleep 1,2,4,8,16,30,30 min (monkeypatched `time.sleep`, per-cycle blocks), success resets to the 60-min interval.
4. **`.env.example`** gained a "Sync daemon / snapshot ops" section: `SYNC_SNAPSHOT_MAX_AGE_DAYS` (default 14), `SNAPSHOT_BASE_URL`, `HEALTHCHECK_DUMP_PING_URL`, `HEALTHCHECK_SYNC_PING_URL`, `HEALTHCHECK_SYNC_FAIL_URL` — all commented placeholders, each marked as a secret-bearing URL; `grep -c HEALTHCHECK .env.example` → 3.

### Task 3 — Parity check + drift-freeze (`ba484d9`, `feat(04-04)`)

1. **`_local_counts(db)`** uses the SAME rejected-exclusion rule as canonical `/head` counts (discs `status != 'rejected'`; titles/chapters joined through non-rejected discs). **`check_parity(db, head_counts)`** runs after any cycle that ends caught-up (including idle `head_seq <= last_seq` cycles) and only when the head carried `counts`: match → reset `parity_mismatch_streak`; mismatch → log `sync_parity_mismatch local=... remote=... streak=...` + increment. **K=3** (`PARITY_FREEZE_THRESHOLD`, module constant) consecutive mismatches → `frozen_reason` set (truncated to 255 chars — Pitfall 6), fail ping fired (T-04-15).
2. **Freeze semantics (D-19):** `sync_once` checks `frozen_reason` at its very top — a frozen mirror never fetches head or diff, logs the reason, pings `/fail`, applies nothing, wipes nothing (last known-good keeps serving). **No auto-unfreeze, no auto-wipe.** `sync.py --unfreeze` (and importable `unfreeze(db)`) deletes `frozen_reason` + streak only; data and cursor untouched.
3. Four tests: `test_parity_ok_when_caught_up`, `test_parity_mismatch_defers_then_freezes` (fails_when honored: cycle-2-freeze or never-freeze both go RED — asserts streak "1"/"2" with no freeze, then freeze + exactly one `/fail` ping on cycle 3), `test_frozen_daemon_refuses_diffs` (`client.get.assert_not_called()` + rows/cursor untouched), `test_unfreeze_clears`.

## Verify Outputs

- `cd api && ../.venv/bin/python -m pytest tests/test_bootstrap.py -q` → **12 passed** (6 wave-1 + 6 new)
- `cd api && ../.venv/bin/python -m pytest tests/test_sync_daemon.py -q -k "install_uuid or user_agent or ping or backoff"` → **6 passed**; `-k "parity or frozen or unfreeze"` → **4 passed**; full file **36 passed**
- `cd api && ../.venv/bin/python -m pytest -q` (full suite, twice — after Task 2 and after Task 3) → **390 passed, 0 failed** (374 wave-3 baseline + 16 new; no existing assertion touched)
- `python -c "import sync"` spot check → ok
- Acceptance greps in `api/scripts/sync.py`: `If-Range`, `SYNC_SNAPSHOT_MAX_AGE_DAYS`, 206/200 restart branch, `def get_install_uuid(`, `ovid-sync-daemon/`, `HEALTHCHECK_SYNC_PING_URL`, `HEALTHCHECK_SYNC_FAIL_URL`, `parity_mismatch_streak`, `frozen_reason`, `--unfreeze`, freeze gate — all present
- `grep -c "HEALTHCHECK" .env.example` → 3 (≥3 required)

## Env Vars (for the 04-07 ops checkpoint)

| Var | Side | Default | Meaning | Secret? |
|-----|------|---------|---------|---------|
| `SYNC_SNAPSHOT_MAX_AGE_DAYS` | mirror | `14` | Refuse bootstrap when snapshot age (head ts − generated_at) exceeds this | no |
| `SNAPSHOT_BASE_URL` | canonical dump | `https://snapshots.oviddb.org` | Prefix for published snapshot URLs (already used by dump_cc0; now documented) | no |
| `HEALTHCHECK_DUMP_PING_URL` | canonical dump | unset = no ping | Dump-completion dead-man (04-02 code, registered here) | **yes** |
| `HEALTHCHECK_SYNC_PING_URL` | mirror | unset = no ping | Daemon success ping after each healthy cycle | **yes** |
| `HEALTHCHECK_SYNC_FAIL_URL` | mirror | unset = no ping | Daemon `/fail` ping on drift-freeze or unexpected error | **yes** |

Ops notes for 04-07: create **two** healthchecks.io checks for mirrors (success period = `SYNC_INTERVAL_MINUTES` + grace, plus a separate or same check used with `/fail`); the dump check from 04-02 is the third. URLs live only in the deployment `.env`; logs name env vars only. Backoff keeps trying (1→30 min), so a mirror recovers on its own once the canonical is reachable again — the dead-man goes green again by itself.

## Freeze/Unfreeze Operator Procedure (D-19)

1. **Detect:** healthchecks flips DOWN (fail ping or missed success pings); `docker compose logs sync` shows `sync_parity_mismatch ... streak=3` then `sync_frozen reason=...`.
2. **State while frozen:** mirror keeps serving the last known-good data; every cycle logs `sync_refused_frozen reason=...` and applies nothing. Nothing is ever auto-wiped or auto-rebootstrapped.
3. **Decide (human):** compare `frozen_reason`'s embedded local/remote counts against canonical (`GET /v1/sync/head` counts, recent dump integrity) → choose resume, targeted backfill, or re-bootstrap after a wipe.
4. **Resume:** `docker compose run --rm sync python scripts/sync.py --unfreeze` (deletes `frozen_reason` + `parity_mismatch_streak`; exits immediately). Next cycle applies diffs again; a still-mismatched mirror re-freezes after another 3 cycles.
5. **Re-bootstrap path:** wipe the mirror DB, then `python scripts/sync.py --bootstrap` (staleness gate will refuse a >14-day snapshot — fix the dump cron first).

## Task Commits

1. **Task 1** — `c91832b` `feat(04-04): resumable Range/If-Range snapshot download + 14-day server-clock staleness gate (D-12/D-14)` (sync.py + test_bootstrap.py)
2. **Task 2** — `d06f764` `feat(04-04): install-uuid User-Agent, dead-man pings, backoff regression tests, env surface (D-22/D-23/SYNC-05)` (sync.py + test_sync_daemon.py + .env.example)
3. **Task 3** — `ba484d9` `feat(04-04): row-count parity check + drift-freeze with K=3 tolerance and --unfreeze (D-18/D-19)` (sync.py + test_sync_daemon.py)

Ledger-measured plan commit count: 3.

## Deviations from Plan

### Auto-fixed / Reconciled Issues

**1. [Rule 1 - Bug-in-test-harness] MockTransport `content=` responses are pre-read → `StreamConsumed` on `iter_raw()`**
- **Found during:** Task 1 (first GREEN run of the resume tests)
- **Issue:** `httpx.Response(206, content=...)` from a MockTransport handler arrives with `is_stream_consumed=True`; `iter_raw()` — which the download stage MUST use (no content decoding, the body is a .gz) — raises `StreamConsumed`.
- **Fix:** Handlers return `stream=httpx.ByteStream(bytes)` (verified unread → `iter_raw` yields chunks). Test-only change; implementation unchanged.
- **Files modified:** `api/tests/test_bootstrap.py` — **Commit:** `c91832b`

**2. [Rule 1 - Threat hardening] HEAD validator refresh must not overwrite the If-Range guard**
- **Found during:** Task 1 (reviewing T-04-13 against the plan's step-1 sketch)
- **Issue:** The sketch cached the HEAD-discovered ETag and then sent it as `If-Range` — which would always match and silently stitch mixed-generation bytes when the file was swapped between runs, exactly the T-04-13 threat.
- **Fix:** A HEAD validator differing from the *stored* one discards the partial (offset=0) before any Range request; `If-Range` only ever carries the validator stored when the partial was captured. The 200-to-If-Range restart path remains for swaps discovered mid-GET (test-covered).
- **Files modified:** `api/scripts/sync.py` — **Commit:** `c91832b`

**3. [Rule 3 - Blocking] Resume was impossible with a one-shot `mkdtemp` temp dir**
- **Found during:** Task 1 — wave-1's `tempfile.mkdtemp()` + `shutil.rmtree` in `finally` deleted every partial, so "resumable" could never trigger across process restarts.
- **Fix:** Persistent fixed-path temp `{gettempdir()}/ovid-bootstrap/snapshot.ndjson.gz`; partial kept only on `httpx.HTTPError`, deleted after any completed or gate-failed run. Fixed-filename/never-from-URL rule (T-04-02) preserved; `test_bootstrap.py` gained an autouse fixture isolating the temp dir per test.
- **Files modified:** `api/scripts/sync.py`, `api/tests/test_bootstrap.py` — **Commit:** `c91832b`

**4. [Signature reconciliation] `download_snapshot(client, url, dest_path, db=None)`**
- Plan sketches `(url, dest, client)` but also requires the validator cached in `sync_state` — which needs the session. Kept wave-1's `(client, url, dest_path)` positional order (smaller diff, matches every existing call site) and appended `db`. Acceptance greps (`If-Range`, `SYNC_SNAPSHOT_MAX_AGE_DAYS`, 206/200 branch) unaffected.

**5. [Scope note] Daemon-side staleness surface**
- D-14 says "Bootstrap and the daemon refuse snapshots"; the daemon's diff-sync path never downloads a snapshot, so the refusal point is `bootstrap()` (reached via `--bootstrap`, which IS the daemon's snapshot path). `check_snapshot_staleness` is exported as the shared helper the plan's action-2 wording asks for; the sync loop itself has no snapshot to age-check.

**Total deviations:** 5 (1 test-harness bug, 1 threat-hardening fix, 1 blocking rework, 1 signature note, 1 scope clarification). No stubs, no skipped tests, no weakened assertions; all 374 pre-existing tests untouched and green.

## Deferred Items (owned by sibling plans — untouched here by design)

- `docs/sync-spec.md` normative text for resume/staleness/parity/freeze semantics — 04-06 can now cite implemented behavior (this file's procedures).
- Compose/Caddy side (snapshots mount, Range pass-through verification at the edge, crontab, ping-check creation) — 04-05/04-07; Caddy implements Range natively (RESEARCH Don't-Hand-Roll row).
- STATE/ROADMAP bookkeeping left to the orchestrator per dispatch instructions.

## Next Plan Readiness

- 04-06 (sync-spec.md): every v1 mirror behavior is now implemented + test-pinned — resume Range semantics, staleness refusal, UA convention, parity/freeze with K=3, operator unfreeze.
- 04-07 (ops checkpoint): env-var table + freeze/unfreeze procedure above; three healthchecks URLs to provision; `--unfreeze` is the single operator affordance.

## Self-Check: PASSED

- `api/scripts/sync.py`, `api/tests/test_bootstrap.py`, `api/tests/test_sync_daemon.py`, `.env.example` carry the committed changes (acceptance greps above).
- Commits `c91832b`, `d06f764`, `ba484d9` are ancestors of HEAD on `gsd/phase-04-sync-protocol-mirror-hardening`; ledger-measured plan commit count: 3.
- Full suite re-run post-commits: 390 passed.

---
*Phase: 04-sync-protocol-mirror-hardening*
*Completed: 2026-11-30*
