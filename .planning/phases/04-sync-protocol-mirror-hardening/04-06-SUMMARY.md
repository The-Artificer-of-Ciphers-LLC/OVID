---
phase: 04-sync-protocol-mirror-hardening
plan: 06
status: complete
subsystem: docs-spec
tags: [sync-spec, normative-v1, spec-vs-schema, d-16-amendment, d-20, d-21, protocol-version, snapshot, bootstrap]

# Dependency graph
requires:
  - phase: 04-sync-protocol-mirror-hardening
    plan: 01
    provides: locked v1 wire contract (nested disc_set, protocol_version, head counts, generated_at) the spec tables codify
  - phase: 04-sync-protocol-mirror-hardening
    plan: 02
    provides: implemented layout/retention/monthly/ping rules + null-seq exclusion rule the spec formalizes
  - phase: 04-sync-protocol-mirror-hardening
    plan: 03
    provides: drop-and-continue seq guard, rejected-delete, protocol refusal, wholesale-replace semantics
  - phase: 04-sync-protocol-mirror-hardening
    plan: 04
    provides: Range/If-Range resume, server-clock staleness, K=3 parity freeze, UA convention, env surface
  - phase: 04-sync-protocol-mirror-hardening
    plan: 05
    provides: snapshots.oviddb.org hosting (Range-capable origin) the snapshot-layout section depends on
provides:
  - "docs/sync-spec.md — normative v1 mirror-sync protocol spec (must/shall), 10 mandated sections + env/keys/edge appendices, declared normative over tech-spec §12"
  - "docs/index.md — For-Developers table link to the new spec"
  - "D-16 wording amendment applied to REQUIREMENTS.md SYNC-06 and ROADMAP.md Phase 4 SC3 (this plan was the designated at-execution-time editor)"
affects: [04-07, phase-7-docs]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "spec-vs-schema pass executed programmatically: every Sync* model's model_fields enumerated and grepped against the spec tables, defaults compared against model_fields[f].default"
    - "spec cites shipped shapes only — tech-spec §12 op/latest_seq sketch explicitly superseded in a callout"

key-files:
  created:
    - docs/sync-spec.md
  modified:
    - docs/index.md
    - .planning/REQUIREMENTS.md
    - .planning/ROADMAP.md

key-decisions:
  - "spec states the snapshot contract exactly as shipped: five required sync_state keys all-or-404 + optional sixth snapshot_generated_at (plan wording and code agree; the dispatch brief's 'six-key contract' shorthand refers to the same 5-required+1-optional shape)"
  - "spec uses the shipped cursor name last_seq (sync_state key) rather than the tech-spec sketch's last_synced_seq, and documents it in Appendix A"
  - "spec codifies the 04-02 null-seq deviation (excluded + loud warning) and the 04-03 rejected-after-seq-guard ordering as normative mirror behavior"
  - "requirements-checkbox marking and ROADMAP progress-row/state bookkeeping left to the orchestrator — Task 2's acceptance criterion pins REQUIREMENTS/ROADMAP to the D-16 lines only, and the dispatch forbids STATE.md"

requirements-completed: [SYNC-01, SYNC-02, SYNC-03, SYNC-04, SYNC-05, SYNC-06, SYNC-07, SYNC-08] # declared by plan frontmatter; checkbox marking deferred (see key-decisions)

commits: 2
plan_head_before: e2a899ca242315284a3c3d6c254b43acb1131d16
plan_head_after: 40d7cddeae6400d58fa98d95c3d10a9c02ca3da3
actuals:
  tokens: 7632
  tasks: 2
  commits: 2

# Metrics
duration: 4min
completed: 2026-11-30
---

# Phase 4 Plan 6: docs/sync-spec.md Normative v1 + Spec-vs-Schema Pass + D-16 Amendment Summary

**Normative v1 mirror-sync protocol spec shipped in must/shall language — 10 mandated sections formalizing exactly the shipped contract (endpoints with five-or-404 snapshot + optional generated_at, verbatim SyncDiffRecord field tables incl. nested disc_set and the releases[0] limitation, drop+re-pull sequence rules, three-gate bootstrap handshake with server-clock 14-day staleness, rejected-delete, K=3 parity freeze, 1→30-min backoff + dead-man pings, ovid-sync-daemon UA) with every field table cross-checked programmatically against schemas.py/scripts, tech-spec §12 explicitly superseded, and the D-16 wording amendment applied to SYNC-06 and Phase 4 SC3 — full api suite 390 green, untouched**

## Performance

- **Duration:** ~4 min (started 2026-11-30T14:32:57Z, ended 14:36:56Z)
- **Tasks:** 2
- **Files:** 4 (1 created, 3 modified)

## What Was Built

### Task 1 — `docs/sync-spec.md` normative v1 (D-20) + index link (`eb5cdcf`, `docs(04-06)`)

New spec, RFC-2119 must/shall language, header **"Status: v1 normative (Phase 4)"**, supersession callout declaring `docs/OVID-technical-spec.md` §12 superseded where they differ (its `op: upsert|delete` envelope, `latest_seq` cursor, and per-table records are named as NOT-to-implement). Section map:

| § | Section | Mandated content (D-20) covered |
|---|---------|--------------------------------|
| 1 | Scope & versioning | `protocol_version` on wire (snapshot header + head), `/v1` prefix as human signal, mismatch ⇒ MUST refuse (D-21); missing head field = pre-v1 tolerated, missing header version refused; additive-only evolution |
| 2 | Endpoints | head (`seq`/`timestamp`/`protocol_version`/optional `counts`), diff (`records`/`next_since`/`has_more`, `since` ge 0, limit default 100 clamped 1000), snapshot (five-key all-or-404 + optional `generated_at`) |
| 3 | Record schema | verbatim field tables + application semantics + known-v1-limitations |
| 4 | Sequence rules | monotonic global counter, mirrors never mint, drop+warn+finish-batch+re-pull from cursor (D-15), per-page cursor commit |
| 5 | Snapshot format | header-line schema (type/protocol_version/snapshot_seq/generated_at/record_count), diff-feed-shaped body (D-01), gzip, dated `YYYY/ovid-snapshot-YYYYMMDD.ndjson.gz` + `/latest` (D-07), `.sha256` sidecars over compressed bytes with API field authoritative (D-08), weekly + monthly `pg_dump -Fc` (D-04), 8+12 retention, Range required |
| 6 | Bootstrap handshake | empty-DB refusal (D-11), http(s) allow-list, resumable Range/If-Range/206/200/416 semantics (D-12/T-04-13), single-transaction import, staleness > 14 days (configurable) refused server-clock-to-server-clock (D-14), gates 1–3 in order (D-13) |
| 7 | Rejected-exclusion rule | snapshots exclude rejected; diff `status: "rejected"` ⇒ local delete never upsert (D-03/Pitfall 4); delete runs after the seq guard; disputed replicated with status |
| 8 | Parity & freeze | caught-up counts comparison with same rejected-exclusion, in-flight tolerance, K=3 freeze + fail ping, operator-only `--unfreeze`, no auto-wipe (D-18/D-19) |
| 9 | Error/backoff contract | 1→30 min exponential, reset on success (SYNC-05); dead-man success/fail URLs, env-only secrets, name-only logging, ping outage never fails the job (D-22) |
| 10 | UA convention | `ovid-sync-daemon/<version> (mirror; <install-uuid>)`, persisted install uuid, canonical logs UAs, no registration endpoint (D-23) |
| 11 + A/B | Appendices | reference env vars, canonical + mirror `sync_state` key tables, error/edge behavior matrix |

Known v1 limitations documented honestly: **releases[0] flattening** (Pitfall 9, §3.1), **null-seq discs excluded** with loud warning + feed/snapshot parity rationale (04-02 deviation, §5), bare `disc_set_id` without nested payload leaves membership untouched (04-03 guard, §3.6), set-without-release skip rule (§3.6).

`docs/index.md`: For-Developers table row `[Sync Protocol Spec](sync-spec.md)` added after the Fingerprint Spec row (existing list style).

Verify: `test -s docs/sync-spec.md && grep -q "Bootstrap handshake" docs/sync-spec.md && grep -q "protocol_version" docs/sync-spec.md && grep -q "sync-spec" docs/index.md` → PASS. Acceptance-criteria greps: 10 numbered sections present; drop+re-pull, gates 1–3, 14-day rule, rejected-delete, freeze rule, UA convention all present.

### Task 2 — Spec-vs-schema consistency pass + D-16 amendment (`40d7cdd`, `docs(04-06)`)

**Consistency pass (scripted, not eyeballed):** a venv-python check imported all ten `Sync*` models from `api/app/schemas.py`, enumerated `model_fields`, and asserted every field name appears in the spec as a code-span; compared ten defaults against `model_fields[f].default`; asserted the dump header keys, `_SNAPSHOT_KEYS`/`_SNAPSHOT_OPTIONAL_KEYS`, `MAX_DIFF_LIMIT = 1000`, `Query(100, ge=1`, daemon UA f-string, `SYNC_SNAPSHOT_MAX_AGE_DAYS_DEFAULT = 14`, `PARITY_FREEZE_THRESHOLD = 3`, `max_backoff = 30`, and the five mirror `sync_state` keys against the shipped script/route source; and asserted the spec never uses the superseded `last_synced_seq` name. **Result: ALL CROSS-CHECKS PASS — zero spec corrections, zero code findings.**

#### Spec-vs-schema checklist (section → source)

| Spec table/claim | Copied from (verbatim source) |
|------------------|-------------------------------|
| §2.1 head field table | `api/app/schemas.py:303-309` (`SyncHeadResponse`: seq/timestamp/protocol_version=1/counts=None) + behavior `api/app/routes/sync.py:45-95` (counts same-request, rejected-exclusion 60-82) |
| §2.1 counts table | `api/app/schemas.py:291-300` (`SyncHeadCounts`: discs/titles/chapters) |
| §2.2 diff params | `api/app/routes/sync.py:105-106` (`since` ge 0 required; `limit` default 100 ge 1), `:33`+`:117` (`MAX_DIFF_LIMIT = 1000` clamp) |
| §2.2 diff response table | `api/app/schemas.py:283-288` (`records`/`next_since`/`has_more`) + `routes/sync.py:131-140` (filter/order/next_since/has_more semantics) |
| §2.3 snapshot table | `api/app/schemas.py:312-320` (`SyncSnapshotResponse`, `generated_at: str \| None = None`) |
| §2.3 five-or-404 + optional sixth | `api/app/routes/sync.py:162-173` (`_SNAPSHOT_KEYS` five + `_SNAPSHOT_OPTIONAL_KEYS = ["snapshot_generated_at"]`), 404 detail `:194-200` |
| §3.1 disc record | `api/app/schemas.py:259-280` (`SyncDiffRecord`, 15 fields) + builder `api/app/sync.py:110-150` |
| §3.1 releases[0] limitation | `api/app/sync.py:114-116` (`rel = disc.releases[0]`) — Pitfall 9 |
| §3.2 title record | `api/app/schemas.py:223-233` (`SyncTitleRecord`, tracks unsplit) |
| §3.3 track record | `api/app/schemas.py:204-212` (`SyncTrackRecord`; `track_type` required, values per daemon default `scripts/sync.py:426`) |
| §3.4 chapter record | `api/app/schemas.py:215-220` (`SyncChapterRecord`) + no-seq claim `api/app/sync.py:84-89` |
| §3.5 release record | `api/app/schemas.py:236-244` (`SyncReleaseRecord`, incl. `original_language`) |
| §3.6 disc-set record | `api/app/schemas.py:247-256` (`SyncDiscSetRecord`: id/edition_name/total_discs=1) + upsert-before-disc FK order `api/scripts/sync.py:499-522` |
| §3.6/§3.7 application semantics | `api/scripts/sync.py:294-327` (release find-or-create), `:330-369` (set by canonical UUID), `:397-446` (wholesale replace incl. explicit chapter delete), `:507-514` (bare-id missing-payload guard) |
| §4 sequence rules | `api/app/sync.py:33-66` (`next_seq`, canonical-only), `api/scripts/sync.py:457-468` (drop+warn, `sync_out_of_order`), `:489-490,539-540` (max() advance), `:621-622` (per-page cursor commit), `:93-106` (`last_seq` key) |
| §5 header-line schema | `api/scripts/dump_cc0.py:89-90` (`SNAPSHOT_HEADER_TYPE`/`PROTOCOL_VERSION = 1`), `:280-286` (five header fields) |
| §5 body/layout/hash/sidecar | `:302-303` (`build_sync_disc(disc).model_dump_json()` lines), `:142-145,596-599` (dated names), `:317`+`:121-139` (gz-bytes hash, `"<hex>  <basename>\n"` sidecar), `:320-322` (`<base>/<YYYY>/<basename>` URL), `:352-360` (`/latest` atomic relative symlink), `:98-99` (8/12 retention), `:462-526` (monthly order artifacts→keys→symlink→ping) |
| §5 null-seq exclusion | `:258-276` (`dump_null_seq_excluded` warnings, `record_count` = non-rejected AND non-null-seq) — 04-02 deviation formalized |
| §6 handshake/gates | `api/scripts/sync.py:793-961` (D-11 refusal `:810-813`, scheme allow-list `:835-840`, staleness-before-download `:842-860`, gate 1 `:870-879`, single-txn import `:881-912`, protocol refusal `:914-921`, gate 2 `:923-940`, gate 3 `:942-945`) |
| §6 resume semantics | `:714-791` (HEAD/Accept-Ranges/Range/If-Range, 206-append, 200-restart, 416-at-EOF, `snapshot_dl_validator`) |
| §6 staleness | `:685-711` (`check_snapshot_staleness`, server-time-to-server-time, local-clock fallback) + `:659-674` (default 14, env override) |
| §7 rejected rule | `dump_cc0.py:270-275` (snapshot exclusion) + `scripts/sync.py:470-491` (delete-not-upsert, idempotent, after seq guard) |
| §8 parity & freeze | `scripts/sync.py:194-287` (`_local_counts` same exclusion, streak, K=3 `PARITY_FREEZE_THRESHOLD`, `frozen_reason`, fail ping, `unfreeze`) + `sync_once` freeze gate `:560-570` |
| §9 backoff & pings | `scripts/sync.py:990-1028` (1→30 cap, reset on success, fail ping on unexpected errors), `:171-184` (`_ping`, name-only logging) + `dump_cc0.py:148-161,496-525` |
| §10 UA convention | `scripts/sync.py:63-72,144-168` (format string, uuid4 persisted in `install_uuid`) + UA logging `routes/sync.py:84-86,142-150,202-206` |
| §11 + Appendix A env/keys | `scripts/sync.py:13-19,71-72` + `dump_cc0.py:48-57,102` + `routes/sync.py:162-173` |

#### D-16 amendment — before/after (exact quotes)

`.planning/REQUIREMENTS.md` line 65:

- **Before:** `- [ ] **SYNC-06**: All sync-tracked tables (including disc_sets, disc_chapters) have seq_num columns`
- **After:** `- [ ] **SYNC-06**: All sync-tracked tables appear in the sync feed (chapters nested under their disc per Phase 3 D-06)`

`.planning/ROADMAP.md` line 85 (Phase 4 Success Criterion 3):

- **Before:** `  3. All sync-tracked tables (including disc_sets and disc_chapters) have seq_num columns and appear in the sync feed`
- **After:** `  3. All sync-tracked tables appear in the sync feed (chapters nested under their disc per Phase 3 D-06)`

Composite amendment gate (plan's `fails_when`-annotated check): `grep -q "appear in the sync feed" .planning/REQUIREMENTS.md` ✓ AND `grep -q "nested under their disc" .planning/ROADMAP.md` ✓ AND `! grep -q "have seq_num columns" .planning/ROADMAP.md` ✓ → **PASS** (negated ROADMAP clause confirms SC3 was rewritten, not supplemented). `git diff` audit: exactly 1 changed line in each file, no other lines touched. No seq_num migration proposed or exists; Phase 3 no-column nested inheritance for `disc_chapters` holds.

## Verify Outputs

- Task 1 automated verify → PASS (above)
- Task 2 composite gate → PASS (above)
- Consistency-pass script → **ALL CROSS-CHECKS PASS** (10 models / 57 field names grepped present; 10 defaults matched; header/route/daemon string assertions all matched)
- `cd /Users/trekkie/projects/OVID/api && ../.venv/bin/python -m pytest -q` → **390 passed, 0 failed** (baseline 390 held — docs-only plan, no python touched)
- Post-commit deletion checks on both commits → no deletions

## Task Commits

1. **Task 1** — `eb5cdcf` `docs(04-06): normative v1 mirror sync protocol spec (D-20) + index link` (docs/sync-spec.md created 27,481 chars; docs/index.md row added)
2. **Task 2** — `40d7cdd` `docs(04-06): amend SYNC-06/SC3 to chapters-nested wording (D-16) after spec-vs-schema pass` (.planning/REQUIREMENTS.md + .planning/ROADMAP.md, one line each)

Ledger-measured plan commit count: 2.

## Spec-vs-Code Findings

**None.** No divergence was found that would require changing the spec (post-draft check was clean) and no missing-code behavior was revealed — so per the plan's "stop rather than document a fiction" rule, no code was touched (and none may be, per dispatch). One naming reconciliation, resolved in favor of shipped code: the tech-spec sketch's `last_synced_seq` cursor name is documented as the shipped `sync_state` key `last_seq`; and the snapshot contract is stated as shipped (five required keys all-or-404 + optional sixth `snapshot_generated_at`), matching both the plan wording and `routes/sync.py:162-173`.

## Deviations from Plan

None — plan executed exactly as written. (Bookkeeping note, not a deviation: `requirements.mark-complete` / `roadmap.update-plan-progress` / STATE.md updates were intentionally NOT run — Task 2's acceptance criterion pins REQUIREMENTS/ROADMAP to the D-16 lines only, and the dispatch explicitly forbids STATE.md; the orchestrator owns that bookkeeping. The seven SYNC requirements are materially satisfied by plans 04-01…04-05/04-08; SYNC-07's live-URL proof still rides 04-05's pending owner checkpoint.)

## Threat Register Results

| Threat ID | Category | Disposition | Result |
|-----------|----------|-------------|--------|
| T-04-20 | Tampering (spec/impl drift) | mitigate | Scripted field-by-field cross-check against `schemas.py` + both scripts; checklist recorded above; spec declares itself normative over the §12 sketch |
| T-04-SC | Tampering (dependency installs) | mitigate | Documentation-only plan; zero installs |

## Next Plan Readiness

- **Phase 7** (getting-started guide): links `docs/sync-spec.md` as planned — the file is now the single normative protocol source.
- **Verifier plan**: the "field tables match schemas.py verbatim" must-have truth is evidenced by the reproducible cross-check script output above.

## Self-Check: PASSED

- `docs/sync-spec.md` (27,481 bytes), `docs/index.md`, `.planning/REQUIREMENTS.md`, `.planning/ROADMAP.md` present on disk with the committed changes.
- Commits `eb5cdcf`, `40d7cdd` are ancestors of HEAD on `gsd/phase-04-sync-protocol-mirror-hardening`; ledger-measured plan commit count: 2 (`plan_head_before: e2a899c` → `plan_head_after: 40d7cdd`).
- Plan-level verification re-run at SUMMARY time: checks 1+2 PASS; full api suite 390 passed.

---
*Phase: 04-sync-protocol-mirror-hardening*
*Completed: 2026-11-30*
