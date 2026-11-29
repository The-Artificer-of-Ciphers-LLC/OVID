---
phase: 03-chapter-name-data
verified: 2026-11-29T23:30:00Z
status: passed
score: 11/11 must-haves verified
covered_files:
  - ".planning/phases/03-chapter-name-data/03-01-PLAN.md"
  - ".planning/phases/03-chapter-name-data/03-01-SUMMARY.md"
  - ".planning/phases/03-chapter-name-data/03-02-PLAN.md"
  - ".planning/phases/03-chapter-name-data/03-02-SUMMARY.md"
  - ".planning/phases/03-chapter-name-data/03-03-PLAN.md"
  - ".planning/phases/03-chapter-name-data/03-03-SUMMARY.md"
  - ".planning/phases/03-chapter-name-data/03-04-PLAN.md"
  - ".planning/phases/03-chapter-name-data/03-04-SUMMARY.md"
  - "api/alembic/versions/900000000005_add_disc_chapters.py"
  - "api/app/models.py"
  - "api/app/routes/disc.py"
  - "api/app/schemas.py"
  - "api/app/sync.py"
  - "api/scripts/sync.py"
  - "api/tests/test_chapter_schemas.py"
  - "api/tests/test_disc_lookup.py"
  - "api/tests/test_disc_submit.py"
  - "api/tests/test_sync.py"
  - "ovid-client/src/ovid/bd_disc.py"
  - "ovid-client/src/ovid/bdmt_parser.py"
  - "ovid-client/src/ovid/cli.py"
  - "ovid-client/src/ovid/ifo_parser.py"
  - "ovid-client/src/ovid/mpls_parser.py"
  - "ovid-client/src/ovid/readers/bd_folder.py"
  - "ovid-client/tests/test_bd_disc.py"
  - "ovid-client/tests/test_bdmt_parser.py"
  - "ovid-client/tests/test_cli_submit.py"
  - "ovid-client/tests/test_ifo_parser.py"
  - "ovid-client/tests/test_mpls_parser.py"
  - "web/components/ChapterEditor.tsx"
  - "web/components/ChapterList.tsx"
  - "web/components/DiscStructure.tsx"
  - "web/components/SubmitForm.tsx"
  - "web/lib/api.ts"
  - "web/src/__tests__/disc-detail.test.tsx"
  - "web/src/__tests__/submit.test.tsx"
covered_digest: "v4:sha256:3adfed5fcfcad5988e7bbf4d2a7f31cc6c991552fdeeeda9906c78738733de51"
behavior_unverified: 0
overrides_applied: 0
re_verification:
  round: 2
  previous_status: gaps_found
  previous_score: 10/11
  gaps_closed:
    - "G1 (SC2/CHAP-10): bdmt disc_title now flows to payload disc_label (cli.py:708-709, String(100)-truncated, D-08 conditional); per-title names extracted via scoped di:discinfo/di:title/di:name + di:track/di:file parsing into title_names keyed by MPLS filename and delivered as per-title display_name ([:200], case-insensitive mpls_name match); --region reaches find_bdmt_file(region_code=...) and payload region_code, with _REGION_LANG_MAP C→spa making the D-09 branch behaviorally distinguishable (IN-01/IN-02/IN-03 closed)"
  gaps_remaining: []
  regressions: []
deferred:
  - truth: "Sync feed includes chapter data so mirrors receive chapter metadata (consumer side)"
    addressed_in: "Phase 4"
    evidence: >
      The feed carries chapters (verified both rounds). The mirror sync daemon
      (api/scripts/sync.py) upserts titles+tracks from the diff but never persists the
      chapters field (WR-02), and the CC0 snapshot dump has no chapters export. Phase 4
      goal "Self-hosted mirrors can bootstrap from a snapshot and stay current with
      integrity-verified incremental syncs" and SC3 "All sync-tracked tables (including
      disc_sets and disc_chapters) have seq_num columns and appear in the sync feed"
      explicitly cover disc_chapters mirror persistence. Unchanged from round 1;
      03-04 plan explicitly excluded it and touched no mirror code.
---

# Phase 3: Chapter Name Data Verification Report

**Phase Goal:** OVID stores and returns chapter-level metadata for disc titles, and Blu-ray scans extract chapter timestamps and disc titles automatically
**Verified:** 2026-11-29T23:30:00Z
**Status:** passed
**Re-verification:** Yes — round 2, after gap closure (plan 03-04, gap_closure: true, commits `b14e638..9e30b6d`)

## Gap Closure Verification (G1)

Round 1's single blocking gap — SC2/CHAP-10 "bdmt disc/title names dead-end" — had three sub-items. Each was re-verified against current code and named tests, independently of the executor's claims:

**Sub-item 1 — `disc_title` parsed then dropped (IN-01): CLOSED.**
`_build_bd_submit_payload` now runs the bdmt block **before** the titles loop (cli.py:633–646) and assigns `payload["disc_label"] = disc_title[:100]` when the parsed title is non-empty (cli.py:708–709); key omitted entirely when absent (D-08). API side confirmed real: `DiscSubmitRequest.disc_label` (api/app/schemas.py:134) persisted at api/app/routes/disc.py:411/521. Named test `test_bd_submit_payload_includes_disc_label` passes.

**Sub-item 2 — per-title names never extracted (CHAP-10): CLOSED.**
`parse_bdmt` (bdmt_parser.py:75–126) now returns `{"disc_title", "title_names"}`: scoped `di:discinfo/di:title/di:name` lookup with `.//di:name` fallback only when the scoped path misses (IN-03), plus `.//di:track` iteration reading the `di:name` attribute or child text, keyed by the `di:file` child's `di:name` attribute (lowercased MPLS filename). CLI matches `pl.mpls_name` case-insensitively and sets `title_entry["display_name"] = bdmt_name[:200]` only on a hit (cli.py:679–685). Provenance plumbing: `MplsPlaylist.mpls_name` trailing defaulted field (mpls_parser.py:117), stamped via `dataclasses.replace(pl, mpls_name=fname)` in `BDDisc.from_path` (bd_disc.py:101). API `TitleCreate.display_name` persisted (routes/disc.py:563) and returned (148). Named tests `test_parse_bdmt_scoped_disc_title`, `test_parse_bdmt_title_names`, `test_bd_submit_payload_display_names` pass; the IN-03 RED evidence (unscoped lookup returning "Decoy Album") is recorded verbatim in 03-04-SUMMARY.

**Sub-item 3 — region never passed (IN-02): CLOSED.**
`--region {A,B,C}` click option (cli.py:70–75) → wizard passes `region_code=region` (cli.py:240) → `_build_submit_payload` forwards to the BD builder only (cli.py:489–505) → `find_bdmt_file(meta_dir, region_code=region_code)` (cli.py:639) → `payload["region_code"]` when set (cli.py:715–716). `_REGION_LANG_MAP["C"] = "spa"` makes the region branch select observably different files than the sorted-first fallback (test `test_find_bdmt_file_region_c_distinct` passes; its pre-fix RED failure `'bdmt_deu.xml' == 'bdmt_spa.xml'` is recorded). Entry-point leg `test_submit_accepts_region_flag` uses a **real** Tier-2 `BDDisc` (not a mock) through the wizard and asserts `payload["region_code"] == "B"` — passes. The C→spa divergence from 03-RESEARCH's implicit C→eng is documented as deliberate in both source comment and SUMMARY; acceptable per CONTEXT's discretion over the table.

**Fingerprint stability: CONFIRMED independently.** `build_bd_canonical_string` (bd_fingerprint.py:46–123) reads only `pl.play_items`, `pl.chapter_marks`, `pl.audio_streams`, `pl.subtitle_streams` and the tuple filename for sorting — never `mpls_name`, no dataclass-wide serialization. `test_playlists_expose_mpls_name` asserts the pre-change constant `bd2-6c9d906728fd48445d2c38cb459f389c48824700` and passes.

## Goal Achievement

### Observable Truths

Merged list: ROADMAP.md Phase 3 Success Criteria (the contract) + PLAN frontmatter truths (03-01/02/03/04), deduplicated. Round-1 passed items re-checked for regression (quick sanity: files untouched or re-grepped); failed item got full three-level re-verification.

| # | Truth | Status | Evidence |
| --- | --- | --- | --- |
| 1 | API consumer can submit chapter names and timestamps with a disc, and retrieve them on lookup (SC1) | ✓ VERIFIED | Unchanged since round 1 (diff b14e638..HEAD touches no api/ files): DiscChapter model, migration 900000000005, submit creation + 400 guards, eager `joinedload(DiscTitle.chapters)` ×4, ChapterResponse build. Round-1 named tests passed (7 chapter tests); api suite 61 green at regression gate |
| 2 | Blu-ray fingerprinting extracts MPLS chapter timestamps and bdmt_*.xml disc/title names when present (SC2) | ✓ VERIFIED — was FAILED (partial) in round 1; **closed by 03-04** | MPLS: `extract_bd_chapters` unchanged and still wired (cli.py:651, payload line 676). bdmt: all three sub-items closed with behavioral proof — see Gap Closure section. Data-flow row that was ✗ DISCONNECTED is now ✓ FLOWING |
| 3 | Sync feed includes chapter data so mirrors receive chapter metadata (SC3) | ✓ VERIFIED (feed side) | Unchanged: `build_sync_chapter`/`build_sync_title` (sync.py:83–95), `subqueryload(DiscTitle.chapters)` (routes/sync.py:88), `test_sync_diff_includes_chapters` passes. Mirror-daemon persistence deferred to Phase 4 (see Deferred) |
| 4 | Web UI shows chapter names under each title on the disc detail page (SC4) | ✓ VERIFIED | Unchanged (no web/ files in the closure diff): DiscStructure.tsx:62–66 conditional ChapterList, em-dash fallback; web 60 green at regression gate, 36/36 in the two phase test files |
| 5 | Existing disc submissions without chapters field still work | ✓ VERIFIED | `TitleCreate.chapters` default_factory=list; compat test passes |
| 6 | Chapter index 1-based, name optional (max 200), start_time_secs optional | ✓ VERIFIED | schemas.py:85–88; 17 schema tests pass |
| 7 | Missing bdmt_*.xml produces no error or warning | ✓ VERIFIED | Silent skip preserved and re-verified post-move: try/except (AttributeError, OSError) around the relocated pre-loop block; `test_bd_submit_payload_missing_bdmt` + new `test_bd_submit_payload_no_region_no_disc_label` pass (no disc_label/region_code/display_name keys when absent) |
| 8 | DVD IFO PGC cell playback times extracted as chapter start timestamps | ✓ VERIFIED | Untouched by 03-04 (BD-scoped); 3 IFO tests pass in the full run |
| 9 | CLI submit payload includes chapter data automatically, BD and DVD (CHAP-08 via D-07) | ✓ VERIFIED | BD chapters key intact after refactor (cli.py:676); DVD builder untouched (cli.py:568); payload tests pass |
| 10 | Chapter list collapsed by default; click toggles expand/collapse | ✓ VERIFIED | Unchanged; tests pass |
| 11 | Submit form has expandable per-title chapter entry; chapters sent in submit payload | ✓ VERIFIED | Unchanged; 4 editor tests pass |

**Score:** 11/11 truths verified (0 present, behavior-unverified — every behavior-dependent truth has a passing named test)

### Deferred Items

| # | Item | Addressed In | Evidence |
|---|------|-------------|----------|
| 1 | Mirror sync daemon (api/scripts/sync.py) drops the diff's `chapters` field (WR-02); CC0 dump exports no chapters | Phase 4 | Phase 4 goal (mirror bootstrap + currency) and SC3 naming `disc_chapters` explicitly. Confirmed still unfixed and correctly out of scope: 03-04 excluded it and touched no mirror code. Prior judgment stands |

### Required Artifacts

All round-1 artifacts re-confirmed present (no deletions in the closure diff; `git diff --stat b14e638..HEAD` shows only the 7 claimed client files + SUMMARY docs). New/changed since round 1:

| Artifact | Expected | Status | Details |
| -------- | -------- | ------ | ------- |
| `ovid-client/src/ovid/bdmt_parser.py` | scoped lookup + title_names + distinct region map | ✓ VERIFIED | lines 95–124, `_REGION_LANG_MAP["C"]="spa"` at 33 |
| `ovid-client/src/ovid/cli.py` | --region, disc_label, region_code, display_name | ✓ VERIFIED | see Gap Closure section |
| `ovid-client/src/ovid/mpls_parser.py` | `mpls_name: str \| None = None` trailing field | ✓ VERIFIED | frozen dataclass, line 117 |
| `ovid-client/src/ovid/bd_disc.py` | filename stamping via dataclasses.replace | ✓ VERIFIED | line 101; canonical string untouched |
| `ovid-client/src/ovid/readers/bd_folder.py` | meta_path() | ✓ VERIFIED | unchanged (returns str; CLI Path-wraps it) |
| API + web artifacts (models, schemas, routes, sync, migration, ChapterList/Editor, DiscStructure/SubmitForm, api.ts) | as round 1 | ✓ VERIFIED | untouched by closure; round-1 evidence stands, re-grepped |

### Key Link Verification

| From | To | Via | Status | Details |
| ---- | --- | --- | ------ | ------- |
| cli.py | bdmt_parser.parse_bdmt | disc_title → payload disc_label | ✓ WIRED (was ⚠️ PARTIAL) | cli.py:644→708–709 |
| cli.py | bdmt_parser.find_bdmt_file | --region → region_code | ✓ WIRED (was PARTIAL) | cli.py:70→240→504→639; entry-point test with real BDDisc |
| bdmt title_names | payload titles[].display_name | mpls_name case-insensitive match | ✓ WIRED (new) | cli.py:679–685; display_names test |
| bd_disc.from_path | MplsPlaylist.mpls_name | dataclasses.replace | ✓ WIRED | bd_disc.py:101; constant fingerprint test |
| cli.py | mpls_parser (extract_bd_chapters) | mark_type==1 → int seconds | ✓ WIRED | unchanged, test passes |
| cli.py | ifo_parser | chapter_start_times → DVD payload | ✓ WIRED | unchanged, tests pass |
| routes/disc.py ↔ models/schemas; sync.py ↔ models; DiscStructure↔ChapterList; SubmitForm↔ChapterEditor; ChapterList↔api.ts | as round 1 | ✓ WIRED | untouched, tests pass |

### Data-Flow Trace (Level 4)

| Artifact | Data Variable | Source | Produces Real Data | Status |
| -------- | ------------- | ------ | ------------------ | ------ |
| CLI BD payload | disc_title (bdmt) | parse_bdmt → payload["disc_label"] → API Disc.disc_label | Yes — **round-1 ✗ DISCONNECTED row now flows** | ✓ FLOWING |
| CLI BD payload | title_names (bdmt) | parse_bdmt → titles[].display_name → API DiscTitle.display_name | Yes | ✓ FLOWING |
| CLI BD payload | region_code | --region → find_bdmt_file + payload → API Disc.region_code | Yes | ✓ FLOWING |
| CLI BD/DVD payload | chapters | MPLS marks / IFO PGC times → payload | Yes | ✓ FLOWING |
| ChapterList | chapters prop | API lookup (eager-loaded DB query) | Yes | ✓ FLOWING |
| SubmitForm payload | titleChapters | ChapterEditor → POST /v1/disc → disc_chapters | Yes | ✓ FLOWING |
| Sync diff records | title.chapters | DB subqueryload → SyncChapterRecord | Yes (feed side) | ✓ FLOWING |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
| -------- | ------- | ------ | ------ |
| Full ovid-client suite (verifier-run, round 2) | `cd ovid-client && .venv/bin/python -m pytest tests/ -x` | **236 passed, 9 skipped** (0.37s) | ✓ PASS |
| G1 targeted set (scoped title, title_names, region-C distinct, disc_label, region passed, entry-point flag, display_names, mpls_name+constant, missing-bdmt) | `pytest tests/test_bdmt_parser.py tests/test_cli_submit.py tests/test_bd_disc.py -k "region or disc_label or display_names or scoped or title_names or mpls_name or missing_bdmt"` | 11 passed, 52 deselected | ✓ PASS |
| IN-03 regression pair | named run of `test_parse_bdmt_scoped_disc_title` + `test_parse_bdmt_title_names` | 2 passed; RED recorded verbatim in 03-04-SUMMARY (pre-fix `'Decoy Album' == 'Real Disc Title'`) | ✓ PASS |
| Fingerprint constant | `test_playlists_expose_mpls_name` asserts `bd2-6c9d906728fd48445d2c38cb459f389c48824700` (captured pre-change, test_bd_disc.py:237–238) | passes | ✓ PASS |
| API chapter round-trip (round 1, api untouched since) | `pytest tests/test_disc_submit.py tests/test_disc_lookup.py tests/test_sync.py -k chapter` | 7 passed | ✓ PASS |
| Web chapter UI (round 1, web untouched since) | `npx vitest run src/__tests__/disc-detail.test.tsx src/__tests__/submit.test.tsx` | 36 passed | ✓ PASS |

Probe execution: SKIPPED — no probes declared or present for this phase.

### Requirements Coverage

PLAN frontmatter IDs across 03-01…04: CHAP-01…05, CHAP-08…10, CHAP-06…07, CHAP-10 (closure). REQUIREMENTS.md maps exactly CHAP-01…10 to Phase 3. **No orphans; every ID accounted for.**

| Requirement | Source Plan | Status | Evidence |
| ----------- | ---------- | ------ | -------- |
| CHAP-01 disc_chapters table + unique constraint | 03-01 | ✓ SATISFIED | model + migration 900000000005 |
| CHAP-02 ChapterResponse/ChapterCreate schemas | 03-01 | ✓ SATISFIED | schemas.py:30/85 + 17 schema tests |
| CHAP-03 POST accepts chapters, backward-compatible | 03-01 | ✓ SATISFIED | tests incl. compat |
| CHAP-04 lookup returns eagerly loaded chapters | 03-01 | ✓ SATISFIED | 4 joinedload chains + test |
| CHAP-05 sync feed schemas include chapters | 03-01 | ✓ SATISFIED (feed) | mirror persistence deferred to Phase 4 |
| CHAP-06 web detail shows chapter names per title | 03-03 | ✓ SATISFIED | ChapterList + tests |
| CHAP-07 web submit chapter entry | 03-03 | ✓ SATISFIED | ChapterEditor + tests |
| CHAP-08 CLI wizard chapter data (per D-07) | 03-02 | ✓ SATISFIED (via D-07) | automatic extraction replaces the literal "name step" per documented decision D-07; payload auto-includes chapters |
| CHAP-09 MPLS chapter timestamps extracted | 03-02 | ✓ SATISFIED | extract_bd_chapters + payload + tests |
| CHAP-10 bdmt disc title **and title names** parsed | 03-02 + **03-04** | ✓ SATISFIED — was PARTIAL in round 1 | disc title → disc_label, per-title names → display_name, region selection reachable; scoped lookup proven (IN-03); all named tests pass |

### Anti-Patterns Found

No debt markers (TBD/FIXXX/FIXME/XXX) in any phase-modified file. Round-1's dead-value pattern (disc_title dropped) is resolved. New scan of 03-04 files: clean.

| File | Pattern | Severity | Impact |
| ---- | ------- | -------- | ------ |
| ovid-client/src/ovid/cli.py:708 | `disc_title[:100]` client-side truncation silently clips over-long XML titles | ℹ️ Info | Matches API column width; acceptable, server re-validates |
| ovid-client/src/ovid/bdmt_parser.py:33 | `_REGION_LANG_MAP["C"] = "spa"` | ℹ️ Info | Deliberate, documented divergence from 03-RESEARCH's implicit C→eng so D-09 is behaviorally testable (IN-02 fix); CONTEXT leaves table contents to discretion |
| ovid-client/src/ovid/cli.py:679 | `getattr(pl, "mpls_name", None)` defensive read | ℹ️ Info | Documented deviation; identical behavior for real objects |

**Standing review advisories (open in 03-REVIEW-DISPOSITION.md, none are phase gaps):** WR-01 (chapter_index upper bound → misleading 409), WR-03/WR-08 (IFO offset validation / thin coverage — guarded by try/except fallback), WR-04 (stale chapter state on fingerprint reload), WR-05 (parseTime range acceptance), WR-06 (web 1-based vs CLI 0-based title_index), WR-07 (submit fixtures vs real CLI shape). **CR-01 stays downgraded critical→info** per the round-1 independent finding: no `extra="forbid"` on any schema (Pydantic ignores extras) and `chapters:` is placed after the `...t` spread so it overwrites raw marks.

### Human Verification Required

None blocking. The 03-03 Task 3 blocking visual checkpoint was owner-approved 2026-11-29 on automated evidence (03-03-SUMMARY coverage D3); the plan's 12-step browser procedure remains available if a real-browser pass is later desired.

### Gaps Summary

None. Round 1's sole gap (G1) is closed with independent code + behavioral evidence on all three sub-items, fingerprint stability confirmed structurally and by constant assertion, and no regressions detected: the closure diff touches only ovid-client BD-path sources and tests, leaving all 10 previously verified must-haves byte-untouched (api/, web/) or re-proven (client chapter payload tests within the 236-passing suite). WR-02 mirror-daemon persistence stays deferred to Phase 4.

---

_Verified: 2026-11-29T23:30:00Z_
_Verifier: Claude (gsd-verifier)_
