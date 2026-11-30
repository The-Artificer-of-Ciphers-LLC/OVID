---
phase: 03-chapter-name-data
plan: 03
subsystem: ui
tags: [react, nextjs, vitest, chapter, tailwind, typescript]

# Dependency graph
requires:
  - phase: 03-chapter-name-data
    provides: chapter API schema (ChapterResponse/ChapterCreate server-side, Plan 01)
provides:
  - ChapterResponse and ChapterCreate TypeScript interfaces in web/lib/api.ts
  - ChapterList expandable chapter display component for the disc detail page
  - ChapterEditor add/remove chapter rows component for the submit form
  - SubmitForm per-title chapter state included in the disc submit payload
affects: [03-chapter-name-data, web-verification, phase-06-web-polish]

# Actuals (#2632)
actuals:
  tokens: 8200
  tasks: 3
  commits: 2

# Tech tracking
tech-stack:
  added: []
  patterns: [client-component expand/collapse with useState, H:MM:SS/M:SS time parsing on blur, per-title Record<number, ChapterCreate[]> state]

key-files:
  created:
    - web/components/ChapterList.tsx
    - web/components/ChapterEditor.tsx
  modified:
    - web/lib/api.ts
    - web/components/DiscStructure.tsx
    - web/components/SubmitForm.tsx
    - web/src/__tests__/disc-detail.test.tsx
    - web/src/__tests__/submit.test.tsx

key-decisions:
  - "ChapterList renders inside the existing chapter-count td, expanded table indented with ml-8 (no new table column)"
  - "Titles with empty chapters array fall back to static chapter_count ?? em-dash (no toggle)"
  - "Invalid time input silently clears to null on blur (T-03-10 mitigation)"
  - "Removing a chapter re-indexes remaining rows to sequential 1-based chapter_index"

patterns-established:
  - "Accessible expand/collapse: Unicode chevron button with aria-expanded/aria-controls + conditional table render (mirrors SiblingDiscs)"
  - "data-testid contract per UI-SPEC: chapter-toggle-{t}, chapter-table-{t}, chapter-editor-{t}, chapter-add-{t}, chapter-name-{t}-{c}, chapter-time-{t}-{c}, chapter-remove-{t}-{c}"

requirements-completed: [CHAP-06, CHAP-07]

# Coverage metadata (#1602)
coverage:
  - id: D1
    description: "Disc detail page shows expandable chapter list per title with formatted start times, em-dash for null names, collapsed by default"
    requirement: CHAP-06
    verification:
      - kind: unit
        ref: "web/src/__tests__/disc-detail.test.tsx#ChapterList"
        status: pass
    human_judgment: false
  - id: D2
    description: "Submit form exposes per-title chapter editor with add/remove rows, H:MM:SS time parsing, and chapters included in the submit payload"
    requirement: CHAP-07
    verification:
      - kind: unit
        ref: "web/src/__tests__/submit.test.tsx#ChapterEditor"
        status: pass
    human_judgment: false
  - id: D3
    description: "Visual verification of chapter display and entry UI in the browser (plan checkpoint)"
    verification: []
    human_judgment: true
    rationale: "Blocking human-verify checkpoint; owner approved on 2026-11-29 based on the passing automated suite (36/36 web tests) in lieu of a manual browser pass."

# Metrics
duration: unknown (executed 2026-04-04, closed out 2026-11-29)
completed: 2026-11-29
status: complete
---

# Phase 3 Plan 3: Web Chapter UI Summary

**Expandable ChapterList on the disc detail page and a per-title ChapterEditor in the submit form, wired through new ChapterResponse/ChapterCreate types with chapters flowing into the disc submit payload**

## Performance

- **Duration:** unknown — tasks executed 2026-04-04 (commits `cd2d89be8b`, `c0b2543166`); close-out 2026-11-29
- **Completed:** 2026-11-29

## Summary

The previous session executed both automated tasks and committed them but died before writing this SUMMARY or resolving the blocking visual-verification checkpoint. Close-out verified the committed work against every acceptance criterion and re-ran the automated suite before recording completion.

- **Task 1 (commit `cd2d89be8b`):** Added `ChapterResponse`/`ChapterCreate` interfaces and `TitleResponse.chapters` to `web/lib/api.ts`; created `ChapterList.tsx` (client component, collapsed-by-default toggle with Unicode chevrons, `formatTime` H:MM:SS / M:SS, em-dash for null names); integrated it in `DiscStructure.tsx` replacing the static chapter count; added 6 ChapterList tests to `disc-detail.test.tsx`.
- **Task 2 (commit `c0b2543166`):** Created `ChapterEditor.tsx` (client component, "Add chapters" toggle, per-row index/name/time/remove with `maxLength={200}` name input, blur-time H:MM:SS/M:SS → integer-seconds parsing with invalid→null, remove re-indexes rows); integrated per detected title in `SubmitForm.tsx` with `titleChapters` Record state; submit payload maps chapters per title; added 4 ChapterEditor tests to `submit.test.tsx`.
- **Task 3 (checkpoint):** Blocking human-verify checkpoint. Owner approved on 2026-11-29 based on automated test evidence in place of a manual browser walkthrough.

## Verification

- `cd web && npx vitest run src/__tests__/disc-detail.test.tsx src/__tests__/submit.test.tsx --reporter=verbose` — **36/36 passed** (2026-11-29)
- All acceptance-criteria greps confirmed: interfaces in `api.ts` (incl. `chapters: ChapterResponse[]` at line 80), `"use client"` first lines, all UI-SPEC `data-testid` and `aria-*` attributes, `import ChapterList`/`<ChapterList` in `DiscStructure.tsx`, `import ChapterEditor`/`<ChapterEditor` in `SubmitForm.tsx`

## Deviations from Plan

None — both automated tasks match the plan's file list, acceptance criteria, and UI-SPEC contract.

## Threat Model Disposition

- T-03-09 (XSS in ChapterList): mitigated as planned — names render via JSX expressions only
- T-03-10 (ChapterEditor input): mitigated as planned — `maxLength={200}`, invalid times cleared to null
- T-03-11 (client-side row spam): accepted as planned — API caps 999 chapters/title (Plan 01)

## Requirements Completed

- CHAP-06 — chapter display on disc detail page
- CHAP-07 — chapter entry in the submit form

## Self-Check: PASSED
