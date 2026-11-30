---
phase: 03-chapter-name-data
plan: 04
type: execute
gap_closure: true
subsystem: client
tags: [bdmt, xml, bluray, cli, submit-payload, region, gap-closure, G1]

# Dependency graph
requires:
  - phase: 03-02
    provides: bdmt_parser (parse_bdmt/find_bdmt_file), BD submit payload builder with silent-skip guard
provides:
  - --region submit option threaded to find_bdmt_file (D-09 reachable on the production path)
  - bdmt disc_title delivered in the payload as disc_label (String(100)-truncated)
  - parse_bdmt title_names (MPLS filename → track name) delivered per-title as display_name (String(200)-truncated)
  - MplsPlaylist.mpls_name populated by BDDisc.from_path without touching the fingerprint canonical string
affects: [03-chapter-name-data, CHAP-10, gap-G1]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "scoped ElementTree lookup (di:discinfo/di:title/di:name) with unscoped .//di:name fallback"
    - "trailing defaulted dataclass field + dataclasses.replace to thread provenance without altering hash inputs"

key-files:
  created: []
  modified:
    - ovid-client/src/ovid/cli.py
    - ovid-client/src/ovid/bdmt_parser.py
    - ovid-client/src/ovid/mpls_parser.py
    - ovid-client/src/ovid/bd_disc.py
    - ovid-client/tests/test_cli_submit.py
    - ovid-client/tests/test_bdmt_parser.py
    - ovid-client/tests/test_bd_disc.py

key-decisions:
  - "disc_title lands in the existing API field disc_label (never release.title, which is the user's TMDB/manual choice); client-side truncation to String(100)/String(200) column widths"
  - "_REGION_LANG_MAP['C'] = 'spa' — deliberate divergence from 03-RESEARCH's implicit C→eng so the D-09 region branch selects observably different files than the sorted-first fallback (IN-02); CONTEXT.md leaves table contents to discretion"
  - "mpls_name added as trailing defaulted field on the frozen MplsPlaylist; stamped via dataclasses.replace in BDDisc.from_path; build_bd_canonical_string untouched → fingerprints bit-stable"

requirements-completed: [CHAP-10]

status: complete
commits: 5
plan_head_before: b14e6385db314fc029b8e88b02d6ce3953559175
plan_head_after: 30f8ed7c9fd14462d4baf84cfd0f8664ae491cae
actuals:
  tokens: 6932
  tasks: 3
  commits: 5

# Metrics
duration: 6min
completed: 2026-11-29
---

# Phase 3 Plan 4: bdmt Gap Closure (G1 / CHAP-10) Summary

**BD submit now delivers parsed bdmt metadata end-to-end: --region → find_bdmt_file(region_code), disc_title → payload disc_label, per-track names → per-title display_name via mpls_name plumbing — with fingerprints bit-stable and D-08 silent skip preserved**

## Performance

- **Duration:** ~6 min
- **Started:** 2026-11-29T23:02:55Z
- **Completed:** 2026-11-29T23:09Z
- **Tasks:** 3
- **Files modified:** 7 (4 source, 3 test)

## Accomplishments

- **Task 1 (tracer, IN-01/IN-02):** `ovid submit --region {A,B,C}` flows through `_build_submit_payload(region_code=...)` into `_build_bd_submit_payload`, which now calls `find_bdmt_file(meta_dir, region_code=region_code)` (D-09 branch reachable) and sets `payload["disc_label"] = disc_title[:100]` when the parsed title is non-empty, plus `payload["region_code"]` when the flag is given. No bdmt / no flag → payload byte-for-byte the old shape.
- **Task 2 (TDD, IN-02/IN-03):** `parse_bdmt` uses the scoped `di:discinfo/di:title/di:name` lookup (fallback `.//di:name` only when the scoped path finds nothing) and returns additive `title_names` — lowercased MPLS filename → track name, read from a track's `di:name` attribute or child text, referenced via the `di:file` child's `di:name` attribute; nameless or file-less tracks skip silently. `_REGION_LANG_MAP["C"] = "spa"` makes region selection behaviorally distinct from the sorted-first fallback.
- **Task 3 (TDD, CHAP-10 delivery):** `MplsPlaylist.mpls_name` (trailing defaulted field) stamped by `BDDisc.from_path` via `dataclasses.replace(pl, mpls_name=fname)`; the bdmt block in `_build_bd_submit_payload` moved before the titles loop and sets `"display_name": name[:200]` on case-insensitive `mpls_name` hits. No hit → no key. No bdmt → no title gains a key (D-08).

## Task Commits

Each task was committed atomically (TDD tasks have separate RED test and GREEN feat commits):

1. **Task 1: --region → find_bdmt_file → disc_label/region_code wire** — `74241e9` (feat)
2. **Task 2: scoped disc-title lookup + title_names + region map** — `259670b` (test: RED), `0461d98` (feat: GREEN)
3. **Task 3: mpls_name plumbing → display_name** — `10d1bc0` (test: RED), `30f8ed7` (feat: GREEN)

## RED Evidence (behavioral gate)

### Task 2 — `test_parse_bdmt_scoped_disc_title` vs the UNMODIFIED parser

Run before touching `bdmt_parser.py` (fixture places `<di:name>Decoy Album</di:name>` under
`di:albumInfo/di:album` BEFORE `di:title` in document order). Verbatim failure:

```
_______________ TestParseBdmt.test_parse_bdmt_scoped_disc_title ________________
            result = parse_bdmt(bdmt_file)
            assert result is not None
>           assert result["disc_title"] == "Real Disc Title"
E           AssertionError: assert 'Decoy Album' == 'Real Disc Title'
E
E             - Real Disc Title
E             + Decoy Album

tests/test_bdmt_parser.py:94: AssertionError
========================= 1 failed in 0.02s =========================
```

Full-file RED run on the unmodified parser: **6 failed, 9 passed** (the two updated
equality tests, the scoped-title test, both title_names tests, and the region-C
distinctness test — the region test failing `'bdmt_deu.xml' == 'bdmt_spa.xml'` proves the
pre-fix map was indistinguishable from the sorted-first fallback). Deleting the scoped
branch makes `test_parse_bdmt_scoped_disc_title` fail again: the retained `.//di:name`
fallback fires only when the scoped path finds nothing, and this fixture contains it.

### Task 3 — RED vs the unmodified mpls_parser/bd_disc/cli

```
FAILED tests/test_bd_disc.py::TestBDDiscTier2::test_playlists_expose_mpls_name
  AttributeError: 'MplsPlaylist' object has no attribute 'mpls_name'
FAILED tests/test_cli_submit.py::TestBdmtPayload::test_bd_submit_payload_display_names
  TypeError: MplsPlaylist.__init__() got an unexpected keyword argument 'mpls_name'
============================== 2 failed in 0.06s ===============================
```

## Verify Command Outputs

| Command | Result |
|---------|--------|
| `pytest tests/test_cli_submit.py -x --tb=short` (Task 1, also re-run post-commit as the tracer feedback gate) | **14 passed** |
| `pytest tests/test_bdmt_parser.py -x --tb=short` (Task 2) | **15 passed** |
| `pytest tests/test_bdmt_parser.py tests/test_cli_submit.py tests/test_bd_disc.py -x --tb=short` (Task 3) | **63 passed** |
| `pytest tests/ -x --tb=short` (full ovid-client suite) | **236 passed, 9 skipped** |
| `pytest tests/ -k "fingerprint or tier2 or canonical or determinis"` (fingerprint-stability guard) | **76 passed, 5 skipped** |
| `python -c "... assert any(f.name == 'mpls_name' for f in dataclasses.fields(MplsPlaylist))"` | `ok` |

## Fingerprint Stability

- Baseline captured from the two-playlist Tier-2 fixture **before** any source change:
  `bd2-6c9d906728fd48445d2c38cb459f389c48824700` / canonical
  `OVID-BD-2|2|1:180:5:AC3+eng+6:eng|1:120:5:AC3+eng+6:eng`.
- `test_playlists_expose_mpls_name` asserts both constants post-change — they pass, so the
  `mpls_name` plumbing does not alter the canonical string or the hash.
- All pre-existing fingerprint tests (`test_bd_fingerprint`, Tier-1/Tier-2 determinism,
  CLI fingerprint tests) pass unchanged within the full suite.

## Data-Flow Re-check (verifier's failing row)

| Artifact | Data Variable | Before (03-VERIFICATION) | Now |
|----------|---------------|--------------------------|-----|
| CLI BD payload | `disc_title` (bdmt) | ✗ DISCONNECTED — computed, then discarded | ✓ FLOWING → `payload["disc_label"]` (`test_bd_submit_payload_includes_disc_label`) |
| CLI BD payload | `title_names` (bdmt) | absent | ✓ FLOWING → `titles[].display_name` (`test_bd_submit_payload_display_names`) |
| CLI BD payload | `region_code` | never passed to `find_bdmt_file` | ✓ FLOWING → `find_bdmt_file(region_code=...)` + `payload["region_code"]` (`test_bd_submit_payload_region_passed`, entry-point `test_submit_accepts_region_flag` with a real Tier-2 BDDisc) |

## Deviations from Plan

None — plan executed exactly as written. Recorded notes required by the plan:

- **`_REGION_LANG_MAP["C"] = "spa"` diverges from 03-RESEARCH.md's implicit C→eng default.**
  Deliberate and prescribed by the plan (Task 2 step 3): CONTEXT.md leaves the table contents
  to Claude's discretion ("need a simple mapping table"), and the IN-02 fix option chosen was
  "populate the map with distinct per-region languages and pass the disc region from the
  caller." Region C must select something observably different from the sorted-first fallback
  or the D-09 branch remains behaviorally indistinguishable (the exact IN-02 defect).
  A comment in the source records it as a deliberately simple region→primary-language default.
- Task 3's `display_name` lookup guards with `getattr(pl, "mpls_name", None)` rather than a
  bare attribute read — defensive against mock/legacy playlist objects lacking the new field;
  behavior for real `MplsPlaylist` objects is identical to the plan's `pl.mpls_name` wording.

## Issues Encountered

None. One mid-edit slip (a loop-header edit briefly dropped the `total_duration` assignment
and left the old post-loop bdmt block) was caught by the immediate post-edit file read and
corrected before any test run or commit — no commit ever contained it.

## Threat Surface Notes (T-03-12 mitigations confirmed in code)

- Only scoped `xml.etree.ElementTree` lookups added (no entity expansion, no eval).
- `disc_label` truncated to 100 and `display_name` to 200 client-side, matching API column
  widths; oversized XML strings cannot reach an INSERT failure (proven by the 250-char
  track-name test asserting a 200-char arrival).
- No packages installed (stdlib `xml.etree.ElementTree` / `dataclasses` only) — T-03-SC holds.

## User Setup Required

None — no external service configuration required. (`--region` is an optional flag; omitting
it preserves the pre-plan payload exactly.)

## Next Phase Readiness

- Gap G1 closed end-to-end: Phase 3 SC2 / CHAP-10 data now reaches the database through the
  API's existing `disc_label` / `region_code` / `display_name` fields — no API, web, or
  migration changes were needed (confirmed at planning time and by this plan's zero-touch on
  `api/` and `web/`).
- Re-verification of 03-VERIFICATION row 2 (Blu-ray bdmt disc/title names) can now pass.
- Deferred WR-02 (mirror-daemon chapters persistence) remains Phase 4 scope, untouched here.

## Self-Check: PASSED

All 7 modified files verified present on disk. All 5 task commits
(`74241e9`, `259670b`, `0461d98`, `10d1bc0`, `30f8ed7`) verified ancestors of HEAD
(`git rev-list --count b14e638..HEAD` = 5). No commit deleted tracked files.

---
*Phase: 03-chapter-name-data*
*Completed: 2026-11-29*
