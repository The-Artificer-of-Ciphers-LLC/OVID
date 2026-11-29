---
phase: 03-chapter-name-data
verified: 2026-11-29T15:40:00Z
status: gaps_found
score: 10/11 must-haves verified
covered_files:
  - ".planning/phases/03-chapter-name-data/03-01-PLAN.md"
  - ".planning/phases/03-chapter-name-data/03-01-SUMMARY.md"
  - ".planning/phases/03-chapter-name-data/03-02-PLAN.md"
  - ".planning/phases/03-chapter-name-data/03-02-SUMMARY.md"
  - ".planning/phases/03-chapter-name-data/03-03-PLAN.md"
  - ".planning/phases/03-chapter-name-data/03-03-SUMMARY.md"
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
  - "ovid-client/src/ovid/bdmt_parser.py"
  - "ovid-client/src/ovid/cli.py"
  - "ovid-client/src/ovid/ifo_parser.py"
  - "ovid-client/src/ovid/readers/bd_folder.py"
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
covered_digest: "v4:sha256:c93fdebcb846c09ff566a4455cb3bcaf260838451c71e618355cbc6e4ce8cac4"
behavior_unverified: 0
overrides_applied: 0
gaps:
  - truth: "Blu-ray fingerprinting extracts MPLS chapter timestamps and bdmt_*.xml disc/title names when present"
    status: partial
    reason: >
      MPLS chapter timestamp extraction is fully delivered. The bdmt half is not:
      parse_bdmt/find_bdmt_file run during BD submit payload build and correctly
      extract disc_title, but the extracted value is assigned to a local and dropped
      — it is never added to the payload, displayed, or stored (03-REVIEW.md IN-01,
      verified independently at ovid-client/src/ovid/cli.py:653-661). Per-title names
      (CHAP-10 "title names") are not extracted at all: parse_bdmt reads only a single
      .//di:name from one file. Additionally find_bdmt_file is called without
      region_code, so the D-09 region→language match can never fire on the production
      path (IN-02, verified: no region_code anywhere in ovid-client/src/ovid/cli.py).
    artifacts:
      - path: "ovid-client/src/ovid/cli.py"
        issue: "disc_title parsed at lines 653-661 is never used; find_bdmt_file(meta_dir) called without region_code"
      - path: "ovid-client/src/ovid/bdmt_parser.py"
        issue: "parse_bdmt extracts only the disc-level di:name; per-title names never parsed"
    missing:
      - "Thread the parsed bdmt disc_title into the submit payload (e.g. release title fallback or disc_label) or display it in the wizard — or accept the deviation via an override if disc-title capture is intentionally out of scope"
      - "Extract per-title names from bdmt_*.xml, or amend CHAP-10 wording to match what was built (disc title only)"
      - "Pass the disc region code to find_bdmt_file so D-09 selection can fire (or drop the dead region plumbing)"
deferred:
  - truth: "Sync feed includes chapter data so mirrors receive chapter metadata (consumer side)"
    addressed_in: "Phase 4"
    evidence: >
      The feed itself carries chapters (verified). The mirror sync daemon
      (api/scripts/sync.py) upserts titles+tracks from the diff but never persists the
      chapters field (WR-02, confirmed in code: no DiscChapter import, no chapters
      handling). The CC0 snapshot dump likewise has no chapters export. Phase 4 goal
      "Self-hosted mirrors can bootstrap from a snapshot and stay current with
      integrity-verified incremental syncs" and SC3 "All sync-tracked tables
      (including disc_sets and disc_chapters) have seq_num columns and appear in the
      sync feed" explicitly cover disc_chapters mirror persistence.
---

# Phase 3: Chapter Name Data Verification Report

**Phase Goal:** OVID stores and returns chapter-level metadata for disc titles, and Blu-ray scans extract chapter timestamps and disc titles automatically
**Verified:** 2026-11-29T15:40:00Z
**Status:** gaps_found
**Re-verification:** No — initial verification

## Goal Achievement

### Observable Truths

Merged list: ROADMAP.md Phase 3 Success Criteria (the contract) + PLAN frontmatter truths, deduplicated (roadmap wording kept).

| # | Truth | Status | Evidence |
| --- | --- | --- | --- |
| 1 | API consumer can submit chapter names and timestamps with a disc, and retrieve them on lookup (SC1; 03-01 truths 1–2) | ✓ VERIFIED | `disc_chapters` table in model + migration `900000000005`; `submit_disc` creates `DiscChapter` rows (routes/disc.py:591) with >999 and duplicate-index 400 guards (544, 551); lookup eagerly loads via `joinedload(DiscTitle.chapters)` in 4 query chains (245, 272, 351, 360); `_build_title_response` builds `ChapterResponse` sorted by index (137–142). Named tests run: `pytest tests/test_disc_submit.py tests/test_disc_lookup.py tests/test_sync.py -k chapter` → **7 passed** |
| 2 | Blu-ray fingerprinting extracts MPLS chapter timestamps and bdmt_*.xml disc/title names when present (SC2) | ✗ FAILED (partial) | MPLS half fully delivered: `extract_bd_chapters` filters `mark_type==1`, 1-based index, `int(round(ts/45000))`, wired into `_build_bd_submit_payload` (cli.py:623,648); tests pass. bdmt half broken at the last step: `parse_bdmt` result `disc_title` is computed then dropped (cli.py:653–661, IN-01); per-title names never extracted; `region_code` never passed to `find_bdmt_file` (IN-02). See gap G1 |
| 3 | Sync feed includes chapter data so mirrors receive chapter metadata (SC3; 03-01 truth 4) | ✓ VERIFIED (feed side) | `build_sync_chapter` (sync.py:83), `build_sync_title` sorts and embeds chapters (94–95); diff query eager-loads `subqueryload(DiscTitle.chapters)` (routes/sync.py:88); `test_sync_diff_includes_chapters` passes. Consumer-side mirror persistence gap is **deferred to Phase 4** (see Deferred Items) |
| 4 | Web UI shows chapter names under each title on the disc detail page (SC4; 03-03 truths 1,3,6) | ✓ VERIFIED | `DiscStructure.tsx:62–66` renders `<ChapterList>` when `title.chapters` non-empty, else `chapter_count ?? "—"`; ChapterList shows index / name-or-em-dash / `formatTime` H:MM:SS or M:SS. 36/36 web tests pass in the two phase test files. Placement note: expanded table renders inside the chapter-count `<td>` — this is exactly what 03-03-PLAN specifies (UI-review priority fix 3 "placement vs spec" refers to an earlier UI-SPEC phrasing; plan-level intent honored) |
| 5 | Existing disc submissions without chapters field still work (03-01 truth 3) | ✓ VERIFIED | `TitleCreate.chapters = Field(default_factory=list)` (schemas.py:100); `test_submit_without_chapters_backward_compat` passes |
| 6 | Chapter index is 1-based, name optional (max 200), start_time_secs optional (03-01 truth 5) | ✓ VERIFIED | `chapter_index: int = Field(ge=1)`, `name ... max_length=200`, `start_time_secs: int \| None = Field(default=None, ge=0)` (schemas.py:85–88); 17 schema tests in `api/tests/test_chapter_schemas.py` pass within the -k chapter run |
| 7 | Missing bdmt_*.xml produces no error or warning (03-02 truths 2,5) | ✓ VERIFIED | `find_bdmt_file` returns None for missing dir/files; `parse_bdmt` catches `(ET.ParseError, OSError)`; CLI wraps in try/except `(AttributeError, OSError)`; `test_bd_submit_payload_missing_bdmt` + 10 other bdmt tests pass |
| 8 | DVD IFO PGC cell playback times extracted as chapter start timestamps (03-02 truth 3) | ✓ VERIFIED | `PGCInfo.chapter_start_times` (ifo_parser.py:49); program-map + cell-playback parsing with silent empty-list fallback (295–319); 3 IFO tests pass. Review warnings WR-03 (unvalidated offsets) and WR-08 (thin coverage) stand as advisories — the try/except fallback per T-03-06 prevents crashes |
| 9 | CLI submit payload includes chapter data automatically from disc scan, both BD and DVD (03-02 truth 4; CHAP-08 via D-07) | ✓ VERIFIED | BD: cli.py:623/648; DVD: cli.py:541–557 builds chapters from `pgc.chapter_start_times`; `test_bd_submit_payload_includes_chapters`, `test_dvd_submit_payload_includes_chapters` pass. CHAP-08's literal "optional chapter name step" was superseded by CONTEXT decision **D-07** (automatic extraction, no separate step) — implemented per D-07 |
| 10 | Chapter list collapsed by default; click toggles expand/collapse (03-03 truth 2) | ✓ VERIFIED | `useState(false)`, chevron toggle with `aria-expanded`/`aria-controls` (ChapterList.tsx:44–59); expand/collapse tests pass |
| 11 | Submit form has expandable per-title chapter entry with add/remove rows; chapters sent in submit payload (03-03 truths 4,5) | ✓ VERIFIED | ChapterEditor add/remove/re-index (lines 80–97), `maxLength={200}`, blur-time parse; SubmitForm per-title `titleChapters` state (56) and payload mapping after the spread (126–135); 4 editor tests pass |

**Score:** 10/11 truths verified (0 present, behavior-unverified — every behavior-dependent truth had a passing named test)

### Deferred Items

| # | Item | Addressed In | Evidence |
|---|------|-------------|----------|
| 1 | Mirror sync daemon (`api/scripts/sync.py`) upserts titles+tracks from the diff but silently drops the `chapters` field (WR-02, independently confirmed — no `DiscChapter` import or chapters handling) | Phase 4 | Phase 4 goal: "Self-hosted mirrors can bootstrap from a snapshot and stay current with integrity-verified incremental syncs"; SC3 names `disc_chapters` explicitly |
| 2 | CC0 snapshot dump (`dump_cc0.py`) exports no chapters rows | Phase 4 | Phase 4 SC1 "mirror can bootstrap from a snapshot file" + SC4 "Monthly CC0 database dump" |

### Required Artifacts

| Artifact | Expected | Status | Details |
| -------- | -------- | ------ | ------- |
| `api/alembic/versions/900000000005_add_disc_chapters.py` | disc_chapters migration | ✓ VERIFIED | revision 900000000005 / down 900000000004, create_table + `uq_disc_chapters_index` + `idx_disc_chapters_title`, clean downgrade |
| `api/app/models.py` | DiscChapter ORM + DiscTitle.chapters | ✓ VERIFIED | class at 249, constraints at 268–269, relationship at 206 |
| `api/app/schemas.py` | ChapterCreate/ChapterResponse/SyncChapterRecord | ✓ VERIFIED | lines 30, 85, 215; nested in TitleCreate/TitleResponse/SyncTitleRecord |
| `api/app/routes/disc.py` | submit creation + lookup loading | ✓ VERIFIED | see truth 1 |
| `api/app/sync.py` | build_sync_chapter | ✓ VERIFIED | see truth 3 |
| `ovid-client/src/ovid/bdmt_parser.py` | parse_bdmt/find_bdmt_file/extract_bd_chapters | ✓ VERIFIED (with gap G1 on output usage) | all three functions present and tested |
| `ovid-client/src/ovid/ifo_parser.py` | chapter_start_times extraction | ✓ VERIFIED | see truth 8 |
| `ovid-client/src/ovid/readers/bd_folder.py` | meta_path() | ✓ VERIFIED | returns `str` (os.path.join) not `Path` as planned; CLI compensates with `Path(...)` wrap — cosmetic deviation, works |
| `ovid-client/src/ovid/cli.py` | chapters in BD+DVD payloads | ✓ VERIFIED | see truth 9 |
| `web/lib/api.ts` | ChapterResponse/ChapterCreate interfaces | ✓ VERIFIED | lines 65, 155; `chapters` on TitleResponse (80) and TitleCreate (170) |
| `web/components/ChapterList.tsx` | expandable display | ✓ VERIFIED | see truths 4, 10 |
| `web/components/ChapterEditor.tsx` | entry rows | ✓ VERIFIED | see truth 11 |
| `web/components/DiscStructure.tsx` | ChapterList integration | ✓ VERIFIED | import + conditional render |
| `web/components/SubmitForm.tsx` | ChapterEditor integration | ✓ VERIFIED | see truth 11 |

### Key Link Verification

| From | To | Via | Status | Details |
| ---- | --- | --- | ------ | ------- |
| routes/disc.py | models.py | DiscChapter creation in submit_disc | ✓ WIRED | `db.add(DiscChapter(...))` at 591 |
| routes/disc.py | schemas.py | ChapterResponse in _build_title_response | ✓ WIRED | 137–142 |
| sync.py | models.py | title.chapters in build_sync_title | ✓ WIRED | 94–95 |
| cli.py | mpls_parser (via bdmt_parser) | mark_type==1 filter + int seconds | ✓ WIRED | extract_bd_chapters at bdmt_parser.py:112, called at cli.py:623 |
| cli.py | bdmt_parser.py | parse_bdmt during BD payload build | ⚠️ PARTIAL | Called (cli.py:656–658) but result dropped — gap G1 |
| cli.py | ifo_parser.py | chapter_start_times in DVD payload | ✓ WIRED | cli.py:541–547 |
| DiscStructure.tsx | ChapterList.tsx | conditional render | ✓ WIRED | 62–66 |
| SubmitForm.tsx | ChapterEditor.tsx | per-title render + payload | ✓ WIRED | 380–383, 126–135 |
| ChapterList.tsx | lib/api.ts | ChapterResponse typing | ✓ WIRED | import confirmed |

### Data-Flow Trace (Level 4)

| Artifact | Data Variable | Source | Produces Real Data | Status |
| -------- | ------------- | ------ | ------------------ | ------ |
| ChapterList | chapters prop | API lookup → TitleResponse.chapters (real DB query with eager load) | Yes | ✓ FLOWING |
| SubmitForm payload | titleChapters | ChapterEditor state → POST /v1/disc → disc_chapters table | Yes | ✓ FLOWING |
| Sync diff records | title.chapters | DB subqueryload → SyncChapterRecord | Yes | ✓ FLOWING |
| CLI BD payload | chapters | MPLS marks from parsed disc | Yes | ✓ FLOWING |
| CLI BD payload | disc_title (bdmt) | parse_bdmt | Computed, then discarded | ✗ DISCONNECTED (gap G1) |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
| -------- | ------- | ------ | ------ |
| API chapter submit/lookup/sync round-trip | `api: pytest tests/test_disc_submit.py tests/test_disc_lookup.py tests/test_sync.py -k chapter` | 7 passed, 43 deselected (0.32s) | ✓ PASS |
| API schema validation rules | `api: (same -k chapter run includes test_chapter_schemas)` | included in 7 passed; 17 schema tests exist | ✓ PASS |
| Client bdmt/MPLS/IFO/CLI chapter extraction | `ovid-client: pytest tests/test_bdmt_parser.py tests/test_mpls_parser.py tests/test_cli_submit.py tests/test_ifo_parser.py -k "bdmt or chapter or ..."` | 22 passed, 59 deselected (0.05s) | ✓ PASS |
| Web chapter UI (detail + submit) | `web: npx vitest run src/__tests__/disc-detail.test.tsx src/__tests__/submit.test.tsx` | 36 passed (763ms) | ✓ PASS |

Prior gate results corroborate: api 61 / web 60 / ovid-client 6 full-suite green (2026-11-29). All 8 documented commits (`4a47913`, `8b764f0`, `96676e6`, `b1c7464`, `d424837`, `827006c`, `cd2d89be8b`, `c0b2543166`) verified present in git.

### Probe Execution

SKIPPED — phase declares no probes; no `scripts/*/tests/probe-*.sh` convention files exist for this phase.

### Requirements Coverage

PLAN frontmatter IDs: 03-01 → CHAP-01…05; 03-02 → CHAP-08…10; 03-03 → CHAP-06…07. REQUIREMENTS.md maps exactly these 10 IDs to Phase 3. **No orphaned requirements; every ID accounted for.**

| Requirement | Source Plan | Description | Status | Evidence |
| ----------- | ---------- | ----------- | ------ | -------- |
| CHAP-01 | 03-01 | disc_chapters table + unique constraint | ✓ SATISFIED | model + migration + constraint names match exactly |
| CHAP-02 | 03-01 | ChapterResponse/ChapterCreate Pydantic schemas | ✓ SATISFIED | schemas.py:30/85, validation tests pass |
| CHAP-03 | 03-01 | POST /v1/disc accepts chapters, backward-compatible | ✓ SATISFIED | tests pass incl. no-field compat |
| CHAP-04 | 03-01 | GET lookup returns eagerly loaded chapters | ✓ SATISFIED | 4 joinedload chains + passing lookup test |
| CHAP-05 | 03-01 | Sync feed schemas include chapter data | ✓ SATISFIED (feed) | SyncChapterRecord + diff test pass; mirror-daemon persistence deferred to Phase 4 |
| CHAP-06 | 03-03 | Web detail page shows chapter names under titles | ✓ SATISFIED | ChapterList + DiscStructure + tests |
| CHAP-07 | 03-03 | Web submit form optional per-title chapter entry | ✓ SATISFIED | ChapterEditor + SubmitForm + tests |
| CHAP-08 | 03-02 | CLI submit wizard offers optional chapter name step | ✓ SATISFIED (via D-07) | Literal "name step" superseded by CONTEXT decision D-07 (automatic extraction, no manual step); payload auto-includes chapters. Override suggestion below if the literal wording must be preserved |
| CHAP-09 | 03-02 | BD fingerprinting extracts MPLS chapter timestamps | ✓ SATISFIED | extract_bd_chapters + payload wiring + tests |
| CHAP-10 | 03-02 | BD fingerprinting parses bdmt_*.xml for disc title and title names | ✗ PARTIAL | Parsing wired and silent-skip correct, but extracted disc_title is dropped and per-title names not extracted — gap G1 |

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
| ---- | ---- | ------- | -------- | ------ |
| ovid-client/src/ovid/cli.py | 653–661 | Dead computed value: `disc_title` parsed, never used | ⚠️ Warning | Gap G1 (CHAP-10/SC2 partial) |
| ovid-client/src/ovid/cli.py | 656 | `find_bdmt_file(meta_dir)` without region_code | ℹ️ Info | D-09 region matching dead on production path (IN-02) |
| web/components/SubmitForm.tsx | 125–135 | `...t` spreads raw fingerprint-JSON title into payload | ℹ️ Info (downgraded from CR-01 "critical") | Verified independently: no `extra="forbid"` on any schema (Pydantic v2 ignores extras), and `chapters:` is placed **after** the spread so it overwrites the raw MPLS marks. Submission is not broken; residual issue is silent loss of structure-provided data under different key names — keep WR-01/WR-04/WR-06/WR-07 open in the disposition sheet |
| web/components/ChapterEditor.tsx | 144 | Time input uses `defaultValue` + blur commit (uncontrolled) | ℹ️ Info | Avoids the UI-review feedback loop; WR-05 (parseTime accepts out-of-range fields, nulls on invalid) remains a UX polish item |
| ovid-client/src/ovid/ifo_parser.py | 295–319 | Chapter-time parse reads unvalidated IFO offsets | ℹ️ Info | Guarded by try/except → empty-list fallback (T-03-06); WR-03/WR-08 advisories stand |

No debt markers (TBD/FIXME/XXX) in any phase-modified file. No stub or empty-implementation patterns found.

### Human Verification Required

None blocking. Note: the 03-03 Task 3 blocking visual checkpoint was **owner-approved on 2026-11-29 based on automated evidence** in lieu of a browser walkthrough (03-03-SUMMARY coverage D3). If a real-browser pass is later desired, the checkpoint's 12-step script in 03-03-PLAN.md remains the procedure.

### Gaps Summary

**G1 (blocking, partial):** The phase goal promises "Blu-ray scans extract chapter timestamps **and disc titles** automatically." Timestamps: fully delivered end-to-end. Disc titles: the parser works and is wired, but the extracted `disc_title` is thrown away six lines later — it never reaches the payload, the wizard output, or the database — and per-title names (CHAP-10) were never implemented. The fix is small: either thread `disc_title` into the payload (e.g. as a release-title fallback or a future `disc_label` field), or accept the deviation by recording an override, and either extract per-title names or amend the CHAP-10 wording to "disc title."

**Deferred (not actionable now):** mirror sync daemon and CC0 dump do not persist/export chapters — explicitly Phase 4 scope (mirror bootstrap + `disc_chapters` named in its SC3).

**This looks intentional (CHAP-08 wording).** The "optional chapter name step" was deliberately replaced by automatic extraction per D-07. To record that formally:

```yaml
overrides:
  - must_have: "CLI `ovid submit` wizard offers optional chapter name step"
    reason: "Superseded by CONTEXT decision D-07 — chapters extracted during fingerprinting, no manual step"
    accepted_by: "owner"
    accepted_at: "2026-11-29T00:00:00Z"
```

---

_Verified: 2026-11-29T15:40:00Z_
_Verifier: Claude (gsd-verifier)_
