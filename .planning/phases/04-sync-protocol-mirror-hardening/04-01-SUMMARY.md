---
phase: 04-sync-protocol-mirror-hardening
plan: 01
status: complete
subsystem: api-sync
tags: [sync, snapshot, bootstrap, cc0-dump, ndjson, sha256, mirror, wire-contract]

# Dependency graph
requires:
  - phase: 03-chapter-name-data
    provides: nested chapters in build_sync_disc / SyncTitleRecord
  - phase: 02-multi-disc-set-support
    provides: DiscSet model, additive-only API constraint (D-14)
provides:
  - api/scripts/dump_cc0.py — correct CC0 generator (gz-bytes hash, rejected exclusion, header line, .sha256 sidecar, atomic six-key sync_state write)
  - scripts/sync.py bootstrap() — gated snapshot import (gates 1-3) + --bootstrap CLI
  - v1 wire contract fields: nested disc_set, protocol_version, head counts, snapshot generated_at
  - Wave 0 tests: api/tests/test_bootstrap.py + test_sync.py extensions
affects: [04-02, 04-03, 04-04, 04-05, 04-06, 04-08]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "SHA-256 over compressed .gz bytes (re-read after gzip close), sha256sum-format sidecar"
    - "selectinload eager-loading for dump; subqueryload retained on diff route for LIMIT correctness"
    - "single-transaction bootstrap import via apply_diff line-by-line, commit only after whole file"
    - "http(s)-scheme allow-list + fixed temp filename for snapshot download (T-04-02)"

key-files:
  created:
    - api/scripts/dump_cc0.py
    - api/tests/test_bootstrap.py
  modified:
    - api/app/schemas.py
    - api/app/sync.py
    - api/app/routes/sync.py
    - api/scripts/sync.py
    - api/tests/test_sync.py

key-decisions:
  - "nested disc_set: SyncDiscSetRecord | None shipped additively on SyncDiffRecord (owner decision 1, one-way v1 contract)"
  - "head counts computed with the same rejected-exclusion rule as snapshots; same-request as seq so mirrors pair them atomically (Pattern 6)"
  - "snapshot route keeps the all-five-keys-or-404 rule; snapshot_generated_at fetched as an optional sixth key"
  - "bootstrap gate 2 compares disc AND title AND chapter row counts against header record_count / streamed nested-array sums (literal D-13 reading)"
  - "dump key-length guard raises ValueError (not assert) so it survives python -O (Pitfall 6)"

requirements-completed: [SYNC-01, SYNC-02, SYNC-03, SYNC-06]

commits: 1
plan_head_before: 40c5f293455fa0e996fd3d4259fa4e621bc1241a
plan_head_after: 641363314deb17b9d9bfaaeaeb62be0cec9ad215
actuals:
  tokens: 10974
  tasks: 1
  commits: 1

# Metrics
duration: 10min
completed: 2026-11-30
---

# Phase 4 Plan 1: Snapshot→Bootstrap Tracer Summary

**End-to-end canonical-DB → dump_cc0 snapshot → /v1/sync/snapshot metadata → gate-verified mirror bootstrap import with last_synced_seq set, on the locked v1 wire contract (nested disc_set, protocol_version, head counts, generated_at)**

## Performance

- **Duration:** ~10 min
- **Started:** 2026-11-30T13:25:58Z
- **Completed:** 2026-11-30T13:36Z
- **Tasks:** 1 (tracer)
- **Files:** 7 (2 created, 5 modified)

## What Was Built (Task 1 — tracer, end-to-end)

1. **`api/app/schemas.py`** (additive-only, Phase 2 D-14 holds): `SyncDiscSetRecord` (id/edition_name/total_discs), nested `disc_set` on `SyncDiffRecord` (bare `disc_set_id` kept for back-compat), `SyncHeadCounts`, `protocol_version: int = 1` + `counts` on `SyncHeadResponse`, `generated_at: str | None` on `SyncSnapshotResponse`.
2. **`api/app/sync.py`**: `build_sync_disc` populates the nested object from `disc.disc_set` (CC0-only content per D-02).
3. **`api/app/routes/sync.py`**: head computes discs/titles/chapters (rejected excluded, same rule as snapshots) in the seq request (Pattern 6); diff gains `subqueryload(Disc.disc_set)`; snapshot fetches `snapshot_generated_at` alongside `_SNAPSHOT_KEYS` with the five-or-404 rule unchanged; all three handlers log `ua=%s` (D-23); all three keep `@limiter.limit(_dynamic_limit)` (T-04-05).
4. **`api/scripts/dump_cc0.py`** (new, D-05 relocation): header line first (`type/protocol_version/snapshot_seq/generated_at/record_count`, D-01), one `build_sync_disc(disc).model_dump_json()` line per non-rejected disc (D-03), selectinload eager-loading incl. chapters (kills the legacy N+1), **SHA-256 over the finished .gz file** (Pitfall 1 fixed), `"<hex>  <basename>\n"` sidecar (D-08), atomic six-key `sync_state` upsert in one commit (D-09), `<SNAPSHOT_BASE_URL>/YYYY/<basename>` URL, never `file://` (D-07/Pitfall 10), `dump_discs(database_url, output_path)` importable, `--output` defaults to `ovid-snapshot-YYYYMMDD.ndjson.gz`.
5. **`api/scripts/sync.py`**: `bootstrap(source_url, db, client=None)` — D-11 empty-DB refusal (SystemExit 2, no HTTP), http(s)-scheme allow-list + fixed temp filename in a tempfile dir (T-04-02), streamed download via `client.stream` + `iter_raw()` (no content decoding), **gate 1** compressed-bytes hash vs API-authoritative sha256, single-transaction import through `apply_diff` line-by-line (Pitfall 8 — no per-page commits) with progress log every 1000, **gate 2** disc/title/chapter row counts vs header `record_count` and streamed nested-array sums (Pattern 3 step 7), **gate 3** `set_last_seq(header.snapshot_seq)` + commit only after gates pass; `protocol_version != 1` refused (D-21); failure at any gate → rollback to empty, non-zero exit (D-12). `--bootstrap` CLI flag falls through into `--once`/daemon (D-10).
6. **Tests**: `api/tests/test_bootstrap.py` (6 tests: happy path incl. re-hash-of-file contract assertion, non-empty refusal, gate-1 corruption, gate-2 title/chapter divergence, protocol refusal, non-http scheme refusal) + `api/tests/test_sync.py` extensions (6 tests: head protocol_version/counts-with-rejected-exclusion, nested disc_set present/absent, generated_at seeded/optional/five-or-404 preserved).

## Verify Outputs

- `cd api && ../.venv/bin/python -m pytest tests/test_bootstrap.py tests/test_sync.py tests/test_sync_daemon.py -q` → **37 passed** in 0.63s (first run, no iteration needed)
- `cd api && ../.venv/bin/python -m pytest -q` (full suite) → **348 passed**, 0 failed (baseline 336 + 12 new tests; no regressions, no assertion weakened)
- `python -c "import dump_cc0"` spot check → import ok
- Tracer feedback gate: `<verify>` is automated-only and passed end-to-end → no checkpoint (HUMAN_VERIFY_MODE end-of-phase chain); no expansion tasks in this plan.

## Deliberate Test-Assertion Updates

**None.** No existing test was modified or weakened — all additive-optional fields kept `test_sync.py`/`test_sync_daemon.py` green untouched. `test_sync.py` gained only new classes (plus a `DiscSet` import).

## Task Commits

1. **Task 1 (tracer)** — `6413633` `feat(04-01): tracer end-to-end snapshot->bootstrap path with locked v1 wire contract` (7 files, +1111/−13)

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 2 - Missing critical] Nested `disc_set` application in the daemon import path**
- **Found during:** Task 1 (writing `test_bootstrap_happy_path`)
- **Issue:** The task's own test spec requires "disc_set membership applied" on the mirror, but `apply_diff`/`_upsert_disc` never touched `disc_set_id` — bootstrap of a set-member disc would silently drop set membership (Pitfall 2 SYNC-06 gap) and the required assertion could not pass.
- **Fix:** Added `_find_or_create_disc_set(db, set_data, release)` (upsert by canonical UUID, UUID validated before SQL, `release_id` sourced from the same record since the column is NOT NULL) and applied `disc.disc_set_id` in `apply_diff` before the disc's FK is used. `DiscSet.release_id NOT NULL` means a set arriving without a release in the same record logs `sync_disc_set_no_release` and skips rather than crashing.
- **Files modified:** `api/scripts/sync.py`
- **Overlap note:** plan 04-03/T2 owns full disc_set-apply validation (invalid-id rejection tests, daemon-side tests); this is the minimal version the tracer's end-to-end path requires.
- **Commit:** `6413633`

**2. [Rule 2 - Missing critical] Nested chapters apply in `_replace_titles` (minimal D-17/WR-02)**
- **Found during:** Task 1 (gate 2 design)
- **Issue:** The plan's must-have truth states gate 2 covers "disc, title, AND chapter counts"; the daemon's `_replace_titles` dropped nested chapters (WR-02, deferred from Phase 3), so the happy-path bootstrap could never pass its own gate-2 chapter equality — chapters were streamed, summed, and then never inserted.
- **Fix:** Applied the RESEARCH Pattern 5 code verbatim: explicit `DiscChapter` delete-by-title before title delete (SQLite test engine never enables `PRAGMA foreign_keys` — Pitfall 3) and chapter reinsert from `title_data["chapters"]` with `SyncChapterRecord` field names. Existing daemon tests pass records without chapters → no-op, stayed green.
- **Files modified:** `api/scripts/sync.py`
- **Overlap note:** plan 04-03/T1 owns the full WR-02 verification (wholesale-replace delete semantics tests, orphan-chapter regression test); this is the minimal apply the tracer requires.
- **Commit:** `6413633`

**Total deviations:** 2 auto-fixed (both Rule 2 — behaviors this task's own must-haves/test spec required but the action list omitted). **Impact:** both are the RESEARCH-specified minimal forms (Pattern 5, Pitfall 2 recommendation); expansion plans 04-03 inherit working behavior plus their own test obligations instead of the implementation gap.

## Deferred Items (owned by sibling plans — untouched here by design)

- Root `scripts/dump_cc0.py` and `.github/workflows/cc0-dump.yml` still exist — **plan 04-08 owns their retirement** (T-04-04); 04-01 does NOT delete them.
- Out-of-order seq guard (04-03/T3), staleness gate D-14 (04-04), Range-resume download (04-04), parity/freeze (04-04/T3), monthly/pg_dump modes + `test_dump_cc0.py` (04-02), keyset batching of the dump loop (Pattern 1.4, if ever needed at scale).

## Owner Note — DATABASE_URL rotation (T-04-04 follow-up)

`.github/workflows/cc0-dump.yml` currently holds `secrets.DATABASE_URL` pointing at the prod DB from GitHub runners. Plan 04-08 deletes the workflow, but **rotation of that credential afterward is an owner action on holodeck/ASC-side** — deleting the file does not rotate the secret. Treat the credential as exposed until rotated.

## Next Plan Readiness

- 04-02 (dump hardening) builds on `dump_discs` returning the six-key metadata and the already-correct hash/sidecar/key-write contract.
- 04-03 (guards) can assume chapters + nested disc_set already apply through `apply_diff`.
- 04-04 (staleness/resume) slots into `bootstrap()` around the existing `_download_snapshot` / gate sequence.

## Self-Check: PASSED

- `api/scripts/dump_cc0.py`, `api/tests/test_bootstrap.py` present on disk; all 5 modified files carry the committed changes.
- Commit `6413633` is an ancestor of HEAD on `gsd/phase-04-sync-protocol-mirror-hardening`; ledger-measured plan commit count: 1.
- Full suite re-run post-commit: 348 passed.

---
*Phase: 04-sync-protocol-mirror-hardening*
*Completed: 2026-11-30*
