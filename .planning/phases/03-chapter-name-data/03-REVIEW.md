---
phase: 03-chapter-name-data
reviewed: 2026-11-29T12:00:00Z
depth: standard
files_reviewed: 23
files_reviewed_list:
  - api/app/models.py
  - api/app/schemas.py
  - api/app/routes/disc.py
  - api/app/sync.py
  - api/alembic/versions/900000000005_add_disc_chapters.py
  - api/tests/test_chapter_schemas.py
  - api/tests/test_disc_submit.py
  - api/tests/test_disc_lookup.py
  - api/tests/test_sync.py
  - ovid-client/src/ovid/bdmt_parser.py
  - ovid-client/src/ovid/ifo_parser.py
  - ovid-client/src/ovid/cli.py
  - ovid-client/src/ovid/readers/bd_folder.py
  - ovid-client/tests/test_bdmt_parser.py
  - ovid-client/tests/test_ifo_parser.py
  - ovid-client/tests/test_mpls_parser.py
  - ovid-client/tests/test_cli_submit.py
  - web/lib/api.ts
  - web/components/ChapterList.tsx
  - web/components/ChapterEditor.tsx
  - web/components/DiscStructure.tsx
  - web/components/SubmitForm.tsx
  - web/src/__tests__/disc-detail.test.tsx
findings:
  critical: 1
  warning: 8
  info: 10
  total: 19
  necessity: 2
status: issues_found
---

# Phase 03: Code Review Report

**Reviewed:** 2026-11-29T12:00:00Z
**Depth:** standard
**Files Reviewed:** 23
**Status:** issues_found

## Summary

Reviewed the Phase 03 chapter-name-data change set across the API (model, schemas, submit/lookup routes, sync serialization, migration), the ovid-client parsers (bdmt, IFO chapter times, MPLS→chapter conversion, CLI payload builders), and the web chapter components.

The API-side chapter pipeline (model → migration → schemas → submit validation → eager-loaded lookup → sync diff) is coherent and well-tested, with one validation-gap warning (unbounded `chapter_index`) and one cross-file gap: the mirror sync daemon never consumes the new `chapters` field it now receives.

The weakest link is the **web submit path**: `SubmitForm` now builds the `titles` payload by spreading raw `ovid fingerprint --json` structure entries, but those entries do not match `TitleCreate` field names (`_bd_structure` emits `duration_seconds`, no `display_name`/`title_type`/`chapter_count`; the DVD structure emits `vts_list`, which the form never reads). The `as TitleCreate[]` cast and tests written against a fixture shape the CLI never emits hide this. Also flagged: an unvalidated IFO cell-offset path that can silently read from the end of the buffer, and effectively untested IFO chapter-time extraction.

Necessity findings were assessed against `~/.claude/gsd-core/references/necessity-review.md` (read successfully); 2 findings carry `Category: necessity`.

## Critical Issues

### CR-01: Web submit payload built by spreading raw fingerprint-JSON entries that don't match `TitleCreate`

**File:** `web/components/SubmitForm.tsx:124-136`
**Issue:** The phase changed the submit payload from `titles: []` to mapping raw fingerprint-JSON structure entries via `{ ...t, title_index: tIdx, chapters } as TitleCreate[]`. But the entries of `structure.playlists` produced by `ovid fingerprint --json` (`ovid-client/src/ovid/cli.py:315-360`, `_bd_structure`) have fields `version`, `play_items`, `audio_streams`, `subtitle_streams`, `chapters` (raw marks with `mark_type`/`timestamp`) — **none** of which are `TitleCreate` fields (`title_type`, `duration_secs`, `chapter_count`, `is_main_feature`, `display_name`, `audio_tracks`, `subtitle_tracks`). Pydantic's `TitleCreate` (`api/app/schemas.py:91-100`, no `extra="forbid"`) silently drops all of them, so every web-submitted disc creates titles with `duration_secs=None`, `chapter_count=None`, and no tracks — worse than the previous empty-titles behavior, because the disc now appears to have structure it doesn't. The raw pre-parsed chapters in the JSON are also dropped (overwritten by the editor state, which is empty unless manually re-entered). The DVD structure key is `vts_list` (`cli.py:363-387`), which `structure?.titles ?? structure?.playlists` never matches, so DVD submits silently send `titles: []` and the chapter editor section never renders for real DVD JSON. The `as TitleCreate[]` cast (line 136) defeats the type checker entirely.
**Fix:** Map explicitly instead of spreading, and derive real fields from the playlist shape:
```tsx
titles: ((fpData.structure?.playlists ?? []) as BdPlaylist[]).map((pl, i) => ({
  title_index: i,
  title_type: null,
  duration_secs: Math.round(pl.play_items.reduce((s, pi) => s + pi.duration_seconds, 0)),
  chapter_count: pl.chapters.filter((m) => m.mark_type === 1).length,
  is_main_feature: false,
  display_name: null,
  audio_tracks: pl.audio_streams.map((s, ai) => ({ track_index: ai, language_code: s.language, codec: s.codec, channels: s.channels, is_default: false })),
  subtitle_tracks: pl.subtitle_streams.map((s, si) => ({ track_index: si, language_code: s.language, codec: null, channels: null, is_default: false })),
  chapters: (titleChapters[i] ?? seedChaptersFromMarks(pl.chapters)),
}))
```
(Also add a `vts_list` branch for DVD, or keep `titles: []` for shapes the form cannot map. Remove the `as TitleCreate[]` cast so `tsc` validates the mapping.)

## Warnings

### WR-01: `chapter_index` has no upper bound — out-of-range values surface as a misleading 409 and can flip disc status on retry

**File:** `api/app/schemas.py:86`, `api/app/routes/disc.py:538-552, 663-668`
**Issue:** `ChapterCreate.chapter_index = Field(ge=1)` has no `le`, but the column is `SmallInteger` (max 32767, `api/app/models.py:260`). A payload with `chapter_index: 40000` passes Pydantic and the route's count/duplicate checks, then fails at INSERT; the `IntegrityError` handler returns 409 `"A disc with this fingerprint already exists"` even though nothing was committed. A client that retries the same payload now hits the existing-disc path (`routes/disc.py:446-500`) — wait, nothing was committed, so the retry instead re-attempts and can auto-verify/dispute via `_releases_match`, writing `DiscEdit` rows and changing `status`/`seq_num` as a side effect of a request that contains invalid chapter data.
**Fix:**
```python
chapter_index: int = Field(ge=1, le=32767)
start_time_secs: int | None = Field(default=None, ge=0, le=2**31 - 1)
```

### WR-02: Mirror sync daemon silently drops the new `chapters` field from the feed

**File:** `api/scripts/sync.py:147-181` (`_replace_titles`; cross-file gap created by this phase's `SyncChapterRecord`)
**Issue:** The canonical `/v1/sync/diff` feed now serializes `chapters` per title (`api/app/sync.py:91-106`), but the mirror-side applier `_replace_titles` reads only `title_type`, `duration_secs`, `chapter_count`, `is_main_feature`, `display_name`, and `tracks` — `title_data.get("chapters")` is never read and no `DiscChapter` rows are ever inserted. Every mirror will permanently lack chapter data (old rows are removed only incidentally via the FK `ondelete="CASCADE"` when titles are replaced).
**Fix:** In `_replace_titles`, after flushing each title, insert chapters:
```python
for ch in title_data.get("chapters", []):
    db.add(DiscChapter(
        disc_title_id=title.id,
        chapter_index=ch["chapter_index"],
        name=ch.get("name"),
        start_time_secs=ch.get("start_time_secs"),
    ))
```
and add a `DiscChapter` import + a mirror round-trip test.

### WR-03: IFO chapter-time extraction reads unvalidated offsets — `cell_index == 0` silently reads from the end of the buffer

**File:** `ovid-client/src/ovid/ifo_parser.py:301-317`
**Issue:** `pgm_map_rel`, `cell_pb_rel` and the 1-byte `cell_index` come straight from the IFO with no sanity checks. If a malformed (or stub-generated) IFO has `cell_index == 0`, then `cell_entry_abs = cell_pb_abs - 24` can be a **negative** absolute offset; Python negative indexing then silently reads bytes from the *end* of the buffer and `decode_bcd_time` returns plausible-looking garbage chapter start times that flow into submitted disc data. A zero `cell_pb_rel` likewise reads cell times from the PGC header itself. No exception is raised, so the `except` fallback never fires.
**Fix:**
```python
if cell_index < 1 or pgm_map_rel == 0 or cell_pb_rel == 0:
    break
cell_entry_abs = cell_pb_abs + (cell_index - 1) * 24
if cell_entry_abs + 4 > len(data):
    break
```
Also consider clearing `chapter_start_times` entirely (rather than keeping a partial list) when the loop `break`s early, so a partial list never disagrees with `chapter_count`.

### WR-04: Stale chapter state survives loading a different fingerprint file

**File:** `web/components/SubmitForm.tsx:67-93, 124-136`
**Issue:** `handleFileChange` resets `parseError`, `submitError`, `submitSuccess`, and `fpData`, but not `titleChapters`. A user who uploads disc A, enters chapter names, then uploads disc B gets disc A's chapters silently mapped onto disc B's titles by positional index and submitted under B's fingerprint.
**Fix:** add `setTitleChapters({});` in `handleFileChange` alongside `setFpData(null)`.

### WR-05: `parseTime` accepts out-of-range fields and silently nulls existing times on invalid input

**File:** `web/components/ChapterEditor.tsx:25-35, 72-78`
**Issue:** `parseTime("99:99")` → 5994 s and `"0:0:0:0"` (4 parts) falls through to `null`; a bare-seconds entry like `"90"` is rejected. On `onBlur`, any unparseable edit replaces an existing valid `start_time_secs` with `null` (line 73-77) with no visual feedback — the user loses a time by mistyping.
**Fix:** validate each part (`0 <= m,s < 60`, `parts.length <= 3`), accept a bare-seconds form, and on parse failure keep the previous value (or flag the input) instead of writing `null`.

### WR-06: Web and CLI disagree on `title_index` base for the same disc

**File:** `web/components/SubmitForm.tsx:125`, vs `ovid-client/src/ovid/cli.py:609-650`
**Issue:** The web fallback `t.title_index ?? i + 1` produces **1-based** title indices (real fingerprint-JSON entries have no `title_index` field — `_bd_structure` never emits one), while `_build_bd_submit_payload`/`_build_dvd_submit_payload` emit **0-based** indices. The same physical disc submitted via web and via CLI therefore stores different `title_index` sets under the same fingerprint; because structure is the identity in this database, the second submission's conflict/dispute machinery operates on two records that describe the same disc differently.
**Fix:** use `const tIdx = t.title_index ?? i;` (0-based, matching the CLI), or better, emit `title_index` in `_bd_structure`/`_dvd_structure` so the web never has to guess.

### WR-07: Submit test fixtures use a fingerprint-JSON shape the CLI never produces, masking CR-01

**File:** `web/src/__tests__/submit.test.tsx:45-62`
**Issue:** `validFingerprint` uses `structure.playlists: [{id: 1}, ...]` and `fingerprintWithTitles` uses `structure.titles: [{title_index, duration_secs}]`. Real `ovid fingerprint --json` output is `structure.playlists` with `play_items`/`chapter_marks` and **no** `title_index` (BD), or `structure.vts_list` (DVD). The chapter-editor tests therefore exercise a phantom input shape, and no test asserts the submitted payload contents — the CR-01 mapping defect passes CI.
**Fix:** rebuild fixtures from actual `_bd_structure`/`_dvd_structure` output and add a submit test that asserts the `submitDisc` payload's `titles` entries (duration, chapter list) for both formats.

### WR-08: IFO chapter-time extraction has no meaningful test coverage

**File:** `ovid-client/tests/test_ifo_parser.py:256-268`
**Issue:** `test_pgc_chapter_start_times` asserts only `isinstance(..., list)` and `len(...) <= pgc.chapter_count` — both pass when the new code path produces an empty list, i.e., when it is completely broken. The other two tests construct `PGCInfo` directly and test the dataclass, not the parser. The new `0xE6/0xE8` offset arithmetic, cell indexing, and BCD decoding (ifo_parser.py:295-325) are effectively untested.
**Fix:** extend the `make_vts_ifo` conftest helper to write a program map and cell playback info with distinct BCD times, and assert exact values, e.g. `assert pgc.chapter_start_times == [0.0, 300.0, 1200.0]`.

## Info

### IN-01: bdmt disc title parsed but never used in the BD payload

**File:** `ovid-client/src/ovid/cli.py:652-662`
**Issue:** `disc_title` is extracted from `bdmt_*.xml` and then never referenced — `release["title"]` still comes from the `title` argument. The entire discovery/parse block is dead work on every BD submit.
**Fix:** either use it (e.g., `title = title or disc_title`) or delete the block; don't ship parse work whose result is discarded.

### IN-02: Impossible-state guard — region→language map is constant, and the region parameter is never passed

**File:** `ovid-client/src/ovid/bdmt_parser.py:22-27, 52-58`; `ovid-client/src/ovid/cli.py:656`
**Category:** necessity
**Issue:** `_REGION_LANG_MAP` maps `"A"`, `"B"`, and `"C"` all to `"eng"`, so the region-matched branch at lines 55-58 can only ever select the same file the fallback (line 60, first sorted file, `bdmt_eng.xml` sorts before `bdmt_deu.xml` in the tested case) would. The sole production caller, `cli.py:656`, invokes `find_bdmt_file(meta_dir)` without `region_code` at all, so the entire D-09 region-matching mechanism cannot fire in this stack — proven by the map literal and the single call site.
**Fix:** drop the region parameter/map until a real per-region mapping exists (keep the sorted-first fallback), or populate the map with distinct per-region languages and pass the disc region from the caller.

### IN-03: `.//di:name` picks the first `name` element at any depth — may return a track name, not the disc title

**File:** `ovid-client/src/ovid/bdmt_parser.py:82`
**Issue:** real `bdmt_eng.xml` files contain multiple `<name>` elements (disc `title`, `albumInfo/album/name`, `trackInfo/track/name`). A document-order `.//name` search returns whichever comes first; the test fixture (test_bdmt_parser.py:20-33) is a two-element file too minimal to catch a mis-pick.
**Fix:** scope the search, e.g. `root.find("di:discinfo/di:title/di:name", _BDMT_NS)` with a fallback, and add a fixture with album/track names after the disc title.

### IN-04: Eager-loaded sibling chapters are never consumed

**File:** `api/app/routes/disc.py:357-360`
**Issue:** the new `joinedload(Disc.disc_set).selectinload(DiscSet.discs).joinedload(Disc.titles).joinedload(DiscTitle.chapters)` option loads chapters for set siblings, but `_build_disc_set_nested` (lines 157-187) only reads `tracks`, `display_name`, and `duration_secs` — the chapters join is never read, and it multiplies join rows against the sibling `tracks` join for every sibling title.
**Fix:** remove the second eager-load chain (lines 357-360).

### IN-05: Impossible-state guard — null check on a non-nullable `chapters` array

**File:** `web/components/ChapterList.tsx:37` (and the `title.chapters &&` guard at `web/components/DiscStructure.tsx:62`)
**Category:** necessity
**Issue:** `ChapterListProps.chapters` is typed `ChapterResponse[]` (`web/lib/api.ts:66-69, 80`), `TitleResponse.chapters` is a non-optional serialized list with `default_factory=list` on the server (`api/app/schemas.py:45`), and both call sites pass a typed array. The `!chapters ||` null branch cannot be reached from any code path in this repo (web and API ship from this repo with matching schemas); the empty-array branch on the same line is reachable and needed.
**Fix:** reduce to `if (chapters.length === 0)`.

### IN-06: Redundant index duplicating the unique constraint's leading column

**File:** `api/app/models.py:268-269`, `api/alembic/versions/900000000005_add_disc_chapters.py:36-38`
**Issue:** `idx_disc_chapters_title` on `(disc_title_id)` is fully covered by the leading column of `uq_disc_chapters_index (disc_title_id, chapter_index)`; it only adds write overhead and a second object to keep in sync on downgrade.
**Fix:** drop the extra `Index` from the model and migration (or drop it in a follow-up migration if 900000000005 has not yet run anywhere).

### IN-07: `ChapterCreate` re-declared locally instead of imported from `@/lib/api`

**File:** `web/components/ChapterEditor.tsx:9-13`
**Issue:** duplicates the exported `ChapterCreate` interface (`web/lib/api.ts:155-159`); the two copies can drift (the phase already exports the identical type used by `SubmitForm`).
**Fix:** `import type { ChapterCreate } from "@/lib/api";`

### IN-08: Chapter time input is uncontrolled (`defaultValue` only)

**File:** `web/components/ChapterEditor.tsx:144`
**Issue:** the time field uses `defaultValue={formatTimeValue(...)}` with no `value`, so state changes never update the displayed text; the input only survives re-indexing because the `data-testid`-derived key happens to change (remounting the input). Any change to the key scheme would surface stale text, and the name input on line 125-135 is fully controlled — inconsistent patterns in one row.
**Fix:** make it controlled (`value={formatTimeValue(ch.start_time_secs)}` with `onChange`/`onBlur` commit), or key the row on a stable per-chapter id instead of the mutable index.

### IN-09: Duplicated `extract_bd_chapters` test class in two test files

**File:** `ovid-client/tests/test_mpls_parser.py:474-496` vs `ovid-client/tests/test_bdmt_parser.py:100-132`
**Issue:** both files define `TestExtractBdChapters` covering the same `bdmt_parser.extract_bd_chapters` function (the mpls file even imports from `ovid.bdmt_parser`). Duplicate maintenance; the misplaced copy signals copy-paste rather than coverage planning.
**Fix:** delete the copy in `test_mpls_parser.py`.

### IN-10: Project architecture doc still describes chapter timestamps as milliseconds

**File:** `CLAUDE.md` (GSD ARCHITECTURE section, `DiscChapter` entry), vs `api/app/models.py:262`
**Issue:** the doc says "timestamp in milliseconds"; the shipped column, schemas, sync feed, and UI all use `start_time_secs` (integer seconds). Stale generated docs will mislead the next contributor (and the next review).
**Fix:** regenerate/update the architecture doc's `DiscChapter` description to seconds (`start_time_secs`).

---

_Reviewed: 2026-11-29T12:00:00Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
