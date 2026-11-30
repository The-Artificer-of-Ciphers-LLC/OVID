---
phase: 04-sync-protocol-mirror-hardening
plan: 03
status: complete
subsystem: api-sync
tags: [sync, mirror-daemon, chapters, wholesale-replace, wr-02, disc-set, monotonic-seq, protocol-version, rejected-disc]

# Dependency graph
requires:
  - phase: 04-sync-protocol-mirror-hardening
    plan: 01
    provides: "minimal nested disc_set + chapters apply in apply_diff/_replace_titles (deviation handoff) and the MagicMock/_mock_response daemon-test patterns"
  - phase: 03-chapter-name-data
    provides: "WR-02 deferral (chapter apply) closed here"
provides:
  - "api/scripts/sync.py — hardened apply_diff: monotonic-seq drop guard (D-15), rejected-disc local delete (D-03), disc_set missing-payload guard; sync_once protocol_version refusal (D-21); SUPPORTED_PROTOCOL_VERSION constant"
  - "api/tests/test_sync_daemon.py — 16 new daemon tests: chapter wholesale-replace incl. zero-orphan, disc_set apply (5), out-of-order/duplicate drop (2), protocol refusal (2), rejected-delete (3)"
  - "WR-02 closure evidence: mutation-verified orphan-chapter regression tests"
affects: [04-04, 04-06]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "drop-and-continue monotonic guard inside apply_diff: prev = max(get_last_seq at batch start, highest seq accepted this batch); never raises, never mints seqs"
    - "rejected-disc local delete at the top of the per-record loop (after the seq guard so a replayed stale rejected record cannot delete a re-added disc); ORM cascade covers titles->tracks/chapters on SQLite without PRAGMA foreign_keys"
    - "mutation-check to prove zero-orphan tests detect the Pitfall 3 failure mode when TDD RED is impossible (implementation pre-shipped)"

key-files:
  created: []
  modified:
    - api/scripts/sync.py
    - api/tests/test_sync_daemon.py

key-decisions:
  - "seq guard lives in apply_diff (RESEARCH Pattern 4 sanctioned location) so both the diff loop and bootstrap pass through it; snapshot seq is strictly increasing so bootstrap never drops, and the guard reads the per-page-committed cursor at each batch start (Pitfall 8 per-page commits intact)"
  - "rejected-disc delete runs AFTER the seq guard — a replayed old rejected record must not delete a disc the canonical re-added at a higher seq"
  - "kept wave-1's 3-arg _find_or_create_disc_set(db, set_data, release) instead of the plan's 2-arg sketch — DiscSet.release_id is NOT NULL and wave 1 shipped the release-sourced form (smaller diff, per plan step 3's 'choose the smaller diff')"
  - "protocol refusal raises ValueError naming advertised vs supported version; missing field = older canonical proceeds (daemon backoff loop makes the error operator-visible via sync_unexpected_error logs)"

requirements-completed: [SYNC-04, SYNC-06]

commits: 3
plan_head_before: 1a37eb44000ec1b8c75eb145f4b3c9b2604c1da1
plan_head_after: a13955f64db50fe902066b67686af9e9bee6797d
actuals:
  tokens: 5800
  tasks: 3
  commits: 3

# Metrics
duration: 6min
completed: 2026-11-30
---

# Phase 4 Plan 3: Daemon Guards — Chapter Wholesale-Replace, disc_set Apply, Seq Guard, Protocol Refusal, Rejected-Delete Summary

**Mirror daemon hardened to the locked v1 contract: WR-02 closed by mutation-proven zero-orphan chapter wholesale-replace tests (D-17), disc_set membership flows through the feed upserted by canonical UUID with FK-safe ordering (SYNC-06), out-of-order records drop-and-continue with a seq-naming warning and unchanged per-page cursor commits (D-15/SYNC-04), a head advertising protocol_version != 1 is refused (D-21), and rejected discs vanish from mirrors idempotently (D-03) — 16 new daemon tests, full suite 374 green**

## Performance

- **Duration:** ~6 min (started 2026-11-30T13:52:52Z)
- **Completed:** 2026-11-30
- **Tasks:** 3
- **Files:** 2 (both modified)

## What Was Built

### Task 1 — WR-02 chapter wholesale-replace tests (`eeafd32`, `test(04-03)`)

The D-17 implementation shipped minimally in wave 1 (`6413633`, Pattern 5 verbatim: explicit `DiscChapter` delete-by-title before title delete + reinsert from `title_data["chapters"]` with `SyncChapterRecord` field names). This task owns the verification:

1. `test_chapters_inserted_verbatim` — chapter_index/name/start_time_secs round-trip verbatim.
2. `test_removed_chapters_and_titles_leave_no_orphans` — follow-up record with fewer chapters AND a dropped title leaves exactly 1 `disc_chapters` row in the whole DB. **This is the WR-02 closure test.**
3. `test_title_without_chapters_key_yields_no_chapters` — no crash, no rows.
4. `test_idempotent_second_apply` — re-apply yields identical counts.

**WR-02 closure evidence:** mutation check — commenting out the explicit `db.query(DiscChapter).filter_by(disc_title_id=t.id).delete()` line in `_replace_titles` turns `test_removed_chapters_and_titles_leave_no_orphans` and `test_idempotent_second_apply` RED (2 failed), proving the tests exercise the explicit delete-by-title, not a cascade the SQLite test engine never enforces (Pitfall 3). The removed-chapter test asserts a removed chapter (and a whole removed title's chapters) disappear on the mirror. Mutation reverted; suite re-verified green.

### Task 2 — disc_set propagation completion (`50481b3`, `feat(04-03)`)

1. **New guard branch in `apply_diff`:** a record with bare `disc_set_id` and no nested `disc_set` object (older canonical) logs `sync_disc_set_missing_payload fingerprint=%s seq=%s` and treats membership as unknown — never assigns a raw UUID that could FK-violate (T-04-11).
2. Five tests (`-k disc_set`): nested object creates the `DiscSet` with exactly the canonical UUID and wires `disc.disc_set_id`; same id with changed `edition_name`/`total_discs` UPDATES without duplicating; bare id warns without IntegrityError; unparseable id logs `sync_disc_set_invalid` and skips without crashing; and a monkeypatched call-order spy proves the set resolves BEFORE the disc row is written (FK order: releases → disc_sets → discs, Pitfall 2).
3. Wave-1's `_find_or_create_disc_set` (upsert by canonical UUID, UUID parsed before any SQL) and post-upsert membership wiring were kept and locked by these tests; `disc_set_id` stays out of `_upsert_disc`'s blind `scalar_fields` copy loop.

### Task 3 — seq guard, protocol refusal, rejected-delete (`a13955f`, `feat(04-03)`)

1. **Monotonic guard (D-15/SYNC-04)** in `apply_diff`: `prev_seq = get_last_seq(db)` at batch start; a record with `seq_num <= prev_seq` logs `sync_out_of_order seq=%d last_seq=%d fingerprint=%s` and is dropped — the batch always finishes (no raise, no early stop), `prev_seq` advances via `max()` per accepted record. Per-page `set_last_seq(next_since)` + `db.commit()` in `sync_once` stay exactly as-is (Pitfall 8: diff-cursor resumability intact). The daemon copies feed seq values only — `next_seq()` is never called (global_seq contention is canonical-only).
   - `fails_when` gate honored: `test_out_of_order_record_dropped` feeds [seq 7, seq 5, seq 8] and asserts result == 2 with `fp-later` (seq 8) applied — an aborting guard leaves it unapplied (red), a raising guard propagates (red); only drop-and-continue is green. `test_duplicate_seq_dropped` covers `seq_num == last accepted`.
2. **Protocol refusal (D-21)** in `sync_once` after the head GET: `head_data.get("protocol_version")` present and != `SUPPORTED_PROTOCOL_VERSION` (= 1) → `logger.error("sync_protocol_unsupported ...")` + `ValueError` naming advertised vs supported; missing field proceeds (`test_head_without_protocol_version_proceeds`). The refusal happens before any diff request (`mock_client.get.assert_called_once`).
3. **Rejected-disc rule (D-03/Pitfall 4/A6)** in `apply_diff` before any upsert: `status == "rejected"` → look up local disc by fingerprint, `db.delete(disc)` (ORM `cascade="all, delete-orphan"` on Disc.titles and DiscTitle.tracks/chapters removes children on SQLite; PG FK ondelete covers the DB level), log `sync_rejected_deleted fingerprint=%s`, skip the upsert. Idempotent; a rejected record for an unknown fingerprint creates nothing; the guard runs after the seq check so a replayed stale rejected record cannot delete a re-added disc.

## Verify Outputs

- `cd api && ../.venv/bin/python -m pytest tests/test_sync_daemon.py -q` → **26 passed** (10 pre-existing + 16 new, no existing assertion touched)
- `cd api && ../.venv/bin/python -m pytest tests/test_sync_daemon.py -q -k "disc_set"` → 5 passed; `-k "out_of_order or protocol or rejected"` → 7 passed
- `cd api && ../.venv/bin/python -m pytest -q` (full suite) → **374 passed, 0 failed** (358 wave-2 baseline + 16 new; no regressions)
- `tests/test_bootstrap.py` re-run green inside the file run → bootstrap still imports under one transaction through the guarded `apply_diff` (Pitfall 8 not regressed); `sync_once` retains per-page `db.commit()` (sync.py:413)
- Acceptance greps: `DiscChapter` import + delete-by-title + chapters insert loop; `def _find_or_create_disc_set(`; `sync_out_of_order`; `sync_rejected_deleted`; `SUPPORTED_PROTOCOL_VERSION` check — all present
- `python -c "import sync"` spot check → ok

## WR-02 Closure Evidence

**Test:** `api/tests/test_sync_daemon.py::TestChapterWholesaleReplace::test_removed_chapters_and_titles_leave_no_orphans` — applies 2 titles with 5 chapters total, then a follow-up record with 1 title and 1 chapter; asserts the removed chapter rows and the dropped title's chapter rows are GONE (`DiscChapter` count == 1 DB-wide). Mutation-verified: removing the explicit `DiscChapter` delete-by-title makes this test fail, so the guarantee is the wholesale-replace delete itself, not cascade behavior — closing Phase 3 WR-02 (D-17).

## Task Commits

1. **Task 1** — `eeafd32` `test(04-03): WR-02 chapter wholesale-replace regression tests (D-17)` (test_sync_daemon.py)
2. **Task 2** — `50481b3` `feat(04-03): disc_set apply validation + bare-id missing-payload guard (SYNC-06)` (sync.py + test_sync_daemon.py)
3. **Task 3** — `a13955f` `feat(04-03): monotonic-seq drop guard, protocol_version refusal, rejected-disc local delete (D-15/D-21/D-03)` (sync.py + test_sync_daemon.py)

Ledger-measured plan commit count: 3.

## Deviations from Plan

### Auto-fixed / reconciled Issues

**1. [Plan-vs-shipped reconciliation] `_find_or_create_disc_set` kept 3-arg (release-sourced) signature**
- **Found during:** Task 2
- **Issue:** The plan sketches `_find_or_create_disc_set(db, set_data)`; wave 1 shipped `(db, set_data, release)` because `DiscSet.release_id` is NOT NULL and a set arriving without a release in the same record must skip (logged `sync_disc_set_no_release`) rather than crash.
- **Fix:** Kept the shipped signature — plan step 3 explicitly says "choose the smaller diff", and 04-01's overlap note pre-declared this shape. Semantics the plan asked for (upsert BY canonical id, unparseable-id rejection) were already present and are now locked by tests.
- **Files modified:** none (tests only, in `50481b3`)

**2. [TDD adaptation] RED phase not achievable for Tasks 1-2 (implementation pre-shipped by wave 1)**
- **Found during:** Tasks 1 and 2
- **Issue:** Both tasks are `tdd="true"`, but 04-01's documented Rule 2 deviations shipped the minimal implementations, so new tests are green on first run — a literal RED commit is impossible without reverting committed work.
- **Fix:** Substituted a **mutation check** for the RED gate on Task 1 (temporarily removing the explicit chapter delete turns the orphan + idempotency tests RED, then reverted — see WR-02 Closure Evidence). Task 2's genuinely new behavior (missing-payload warning) was test-first against the pre-change code: the warning test fails without `50481b3`'s branch.
- **Files modified:** none beyond task files; no committed work reverted

**Total deviations:** 2 (1 signature reconciliation pre-declared by 04-01, 1 TDD-gate adaptation). No stubs, no skipped tests, no weakened assertions.

## Deferred Items (owned by sibling plans — untouched here by design)

- Staleness gate D-14, Range-resume download, parity/freeze (D-18/19), ping hooks, install-uuid/UA (D-23) — 04-04 extends `test_sync_daemon.py` further (`-k "install_uuid or user_agent or ping or backoff"`, `-k "parity or frozen or unfreeze"`); this plan left `bootstrap()`, `run_daemon()`, and client construction untouched.
- `bootstrap()` still hardcodes `!= 1` instead of `SUPPORTED_PROTOCOL_VERSION` — bootstrap is 04-04's ownership per the phase plan; the constant is there for it to adopt.
- Root `scripts/dump_cc0.py` + workflow retirement — 04-08.

## Next Plan Readiness

- 04-04 slots staleness/resume/ping/parity into `sync_once`/`run_daemon` — the head handling now carries the protocol gate; per-page commit structure is unchanged and test-pinned.
- 04-06 (sync-spec.md) can cite implemented normative rules: rejected-delete (D-03/A6), drop-and-continue (D-15), refusal on version mismatch (D-21), wholesale-replace chapter semantics (D-17).

## Self-Check: PASSED

- `api/scripts/sync.py`, `api/tests/test_sync_daemon.py` carry the committed changes (acceptance greps above).
- Commits `eeafd32`, `50481b3`, `a13955f` are ancestors of HEAD on `gsd/phase-04-sync-protocol-mirror-hardening`; ledger-measured plan commit count: 3.
- Full suite re-run post-commits: 374 passed.

---
*Phase: 04-sync-protocol-mirror-hardening*
*Completed: 2026-11-30*
