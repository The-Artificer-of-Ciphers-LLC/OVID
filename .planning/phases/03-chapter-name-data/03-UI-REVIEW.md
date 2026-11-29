# Phase 3 — UI Review

**Audited:** 2026-11-29
**Baseline:** `03-UI-SPEC.md` (approved design contract, chapter-name-data)
**Screenshots:** not captured — no dev server answered on localhost:3000 / 5173 / 8080 (all `000`), and Playwright-MCP was unavailable in this session per orchestrator constraint. Code-only audit (Tailwind class audit, string audit, state-handling check). The gitignore gate was skipped because no captures were produced and the orchestrator restricted writes to this artifact.
**Interaction captures:** off (interaction_capture: false) — all interaction findings below are code-derived, not observed.

> Note on the plan's own evidence: 03-03-SUMMARY records that the blocking visual checkpoint (D3) was approved from the automated suite (36/36 web tests) **in lieu of a manual browser pass**. No human has seen this UI rendered. Every finding below is from source analysis against the contract.

---

## Pillar Scores

| Pillar | Score | Key Finding |
|--------|-------|-------------|
| 1. Copywriting | 3/4 | Contract copy shipped nearly verbatim; one header deviation ("Start" vs "Start Time") |
| 2. Visuals | 3/4 | Expanded chapter table nests inside the `<td>` instead of the spec'd `colSpan={6}` row; never visually verified |
| 3. Color | 2/4 | Dark mode is active (prefers-color-scheme) but accent ships `text-blue-600` only — spec reserves `blue-500` for dark; ~3.1:1 contrast fails AA for the toggle links |
| 4. Typography | 3/4 | New components compliant; audited scope still carries `font-medium`/`font-semibold` against a declared 400/700-only scale |
| 5. Spacing | 3/4 | All values multiples of 4, but `gap-3`/`px-3` (12px) are not in the declared token table (spec's own component clause prescribes them) |
| 6. Experience Design | 2/4 | Declared invalid-time feedback (`border-red-500`, clear-on-blur, format-on-blur) is not implemented — uncontrolled input keeps showing rejected text while state silently holds `null` |

**Overall: 16/24**

---

## Top 3 Priority Fixes

1. **Invalid/valid time feedback loop is broken** (`ChapterEditor.tsx:137-148`) — the time input is uncontrolled (`defaultValue`), so on blur the rejected text stays on screen while `start_time_secs` silently becomes `null`, and a valid `"90:30"` is never normalized to `"1:30:30"`. The user cannot see what was actually captured. Fix: make the input controlled (or write the formatted/cleared value back via `e.target.value` in `onBlur`), and apply `border-red-500` transiently on reject as the UI-SPEC Interaction States table declares.
2. **Dark-mode accent contrast failure** (`ChapterList.tsx:47`, `ChapterEditor.tsx:103,162`) — `text-blue-600` with no `dark:` counterpart on `#0a0a0a` background measures ≈3.1:1, below the 4.5:1 AA floor for the 14px "{N} chapters" / "Add chapters" / "Add chapter" links. The UI-SPEC color table already reserves `blue-500` for dark. Fix: add `dark:text-blue-500` to the three accent-text elements (and consider `dark:hover:text-blue-400`).
3. **Expanded table placement diverges from the contract** (`ChapterList.tsx:56-86` inside `DiscStructure.tsx:61-67`) — the UI-SPEC (§DiscStructure modification) requires the expanded table in a new `<tr>` with `<td colSpan={6}>`; the implementation nests a second `<table>` inside the chapter-count `<td>` (a documented plan decision, 03-03-SUMMARY key-decision #1). Inside a `tabular-nums` cell of a `w-full` table this forces the Chapters column to grow and re-flows every title row's column widths on toggle. Fix: either implement the `colSpan` row as specified, or amend UI-SPEC.md to ratify the td-nesting decision — do not leave contract and code disagreeing.

---

## Detailed Findings

### Pillar 1: Copywriting (3/4)

Audit method: string-literal grep of the four implemented files against the UI-SPEC Copywriting Contract table.

**Contract matches (verbatim):**
- `"{N} chapters"` with singular `"chapter"` — `ChapterList.tsx:41,54` ✓
- `"Add chapters"` section toggle — `ChapterEditor.tsx:109` ✓
- `"Chapter name (optional)"` placeholder — `ChapterEditor.tsx:128` ✓
- `"0:00:00"` time placeholder — `ChapterEditor.tsx:141` ✓
- `"Add chapter"` action — `ChapterEditor.tsx:166` ✓
- Em-dash empty states (`\u2014`) — `ChapterList.tsx:11,38,78`, `DiscStructure.tsx:65` ✓
- `"Submit Disc"` CTA unchanged; submitting variant `"Submitting…"` — `SubmitForm.tsx:415` ✓
- Submit failure banner `"{message} ({code})"` reuses `submitError` pattern — `SubmitForm.tsx:148` ✓
- No generic labels ("Submit"/"OK"/"Click Here"/"No data") in the new components ✓

**Findings:**
- **WARNING** — Table header is `"Start"` (`ChapterList.tsx:66`); UI-SPEC ChapterList Layout declares columns "#, Name, Start Time". One-word deviation on a column header the contract names explicitly.
- Minor — "No chapters" state relies on the em-dash per contract ✓, but a title whose `chapters` array is non-empty yet has no names and no start times renders a table of `—`/`0:00` rows with no explanatory copy; acceptable per contract, flagged for the Phase 6 polish backlog.

### Pillar 2: Visuals (3/4)

Audit method: component structure analysis (no screenshots — see header).

**Passes:**
- Focal-point hierarchy intact: accent toggle → neutral-500 index column → neutral-400 time column (`ChapterList.tsx:75-81`), matching the spec's nesting intent.
- Icon-only remove button (`×`, `ChapterEditor.tsx:149-157`) carries `aria-label="Remove chapter {N}"` ✓ — not an unlabeled glyph.
- Chevron state affordance (`▶`/`▼`, `ChapterList.tsx:53`, `ChapterEditor.tsx:108`) mirrors the established SiblingDiscs pattern ✓.
- `tabular-nums` on index and time columns prevents digit-jitter on expand ✓.

**Findings:**
- **WARNING** — `colSpan={6}` deviation (Priority Fix 3). Toggling one title's chapter table reflows the *sibling* columns of every other title row because the nested table widens the shared Chapters `<td>`. The spec's `colSpan` row exists precisely to avoid this.
- WARNING (process) — this pillar has zero visual evidence: no screenshots, and the plan's human-verify gate was approved from unit tests alone (03-03-SUMMARY D3 rationale). Rendering-level surprises (badge collision, long chapter names wrapping the cell) are unexamined.
- Minor — expanded table has no row hover or zebra treatment; dense 999-chapter discs will be hard to scan. Contract does not require it; note for Phase 6.

### Pillar 3: Color (2/4)

Audit method: accent/hardcoded-color grep across the four files.

**Passes:**
- Accent discipline: `blue-*` appears only on contract-reserved elements — CTA background (`SubmitForm.tsx:413`), link/toggle text (`ChapterList.tsx:47`, `ChapterEditor.tsx:103,162`), focus ring (`ChapterEditor.tsx:50`, `SubmitForm.tsx:167`), file-button chrome (`SubmitForm.tsx:186`), set toggle (`SubmitForm.tsx:313`). 60/30/10 distribution holds; no accent bleed into decorative elements.
- Zero hardcoded hex/rgb in the audited files ✓.
- Destructive red reserved: remove button `hover:text-red-600` (`ChapterEditor.tsx:151`), error banners `red-*` ✓.

**Findings:**
- **WARNING** — Dark-mode accent not implemented (Priority Fix 2). `web/app/globals.css:15` activates dark tokens via `prefers-color-scheme`, so dark mode is the *default experience* for OS-dark users. UI-SPEC Color table: "Accent (10%) | `blue-600` / `blue-500` (dark)". The repo demonstrates the correct idiom elsewhere (`dark:bg-blue-900 dark:text-blue-200` in SiblingDiscs/DiscCard/EditHistory) — the new components simply omit the dark counterpart. `#2563eb` on `#0a0a0a` ≈ 3.1:1 < 4.5:1 (AA fail for the 14px accent links).
- Minor — `border-red-500` invalid-state class is declared in the contract's Interaction States but never emitted anywhere in the codebase (ties into Pillar 6).

### Pillar 4: Typography (3/4)

Audit method: size/weight class grep across the four files.

**Distribution:** sizes — `text-sm` ×32, `text-xs` ×8 (contract declares exactly these two for this surface ✓; chapter table `text-xs` one step below parent `text-sm` per spec ✓). Weights in scope — `font-medium` ×12, `font-semibold` ×5, `font-normal` ×1.

**Findings:**
- WARNING — UI-SPEC Typography declares "2 weights only: 400 (normal) and 700 (bold). No intermediate weights." The audited scope uses 500 and 600, zero 700. The new components themselves are clean (no weight classes); the violations are `SubmitForm.tsx` labels/legends (`font-medium`, `font-semibold`) and `DiscStructure.tsx:52` (`font-medium`). Compounding this, the UI-SPEC's own SubmitForm clause prescribes `text-sm font-medium` for the "Title {N}" header (`03-UI-SPEC.md:212`) — the contract contradicts itself and the code followed the component clause.
- Minor — no `font-bold`/`text-lg` Heading role appears anywhere in the chapter UI; the "Chapters" fieldset legend is `text-sm font-semibold` (`SubmitForm.tsx:374`), below the contract's declared Heading role. Acceptable as a form sub-section, but it means the Display/Heading roles are only exercised by pre-existing page chrome.

### Pillar 5: Spacing (3/4)

Audit method: spacing-class grep, arbitrary-value scan, contract scale comparison.

**Passes:**
- New components use only: `gap-1`, `gap-3`, `mt-1`, `mt-2`, `mb-1`, `mb-2`, `ml-8`, `pr-3`, `px-3`, `py-2`, `w-8`, `w-28`. All multiples of 4; the spec's mandated `ml-8 mt-2 mb-2` table container and `w-8` (32px) index column shipped exactly (`ChapterList.tsx:60,75`) ✓.
- Zero arbitrary spacing values in the new components. The only arbitrary values in scope (`after:top-[2px]`, `py-1.5`, `px-1.5`, `py-0.5`) are pre-existing Phase-1/2 chrome (`SubmitForm.tsx:313,186`, `DiscStructure.tsx:55`) untouched by this phase.

**Findings:**
- WARNING — `gap-3` (12px, `ChapterEditor.tsx:120`) and `px-3` (12px, via `inputClass`) are not in the declared token table (xs 4 / sm 8 / md 16 / lg 24 / xl 32 — "Exceptions: none"). The spec's own ChapterEditor clause prescribes `gap-3` and `px-3 py-2`, so the code is faithful to the component spec while violating the scale section of the same document. Ratify 12px into the scale (or the spec's "Exceptions" line) rather than leaving a self-contradictory contract.
- Minor — `gap-3` (row) vs `gap-1` (toggle) vs `gap-4` (form rows) means three different inter-element gaps within one form; defensible (compact vs default) but undocumented.

### Pillar 6: Experience Design (2/4)

Audit method: state-coverage grep + interaction-logic trace (code-derived; no interaction captures).

**Passes:**
- Expand/collapse accessibility: `aria-expanded` + `aria-controls` on both toggles (`ChapterList.tsx:48-49`, `ChapterEditor.tsx:104-105`); Enter toggles natively via `<button>` ✓.
- Empty states: no-chapters em-dash ✓; no-titles "No title structure available." (`DiscStructure.tsx:28`) ✓; chapter section not rendered when structure absent (`SubmitForm.tsx:372`) per contract ✓.
- Submit path: button disabled while submitting, success banner + redirect, `ApiError` banner with code (`SubmitForm.tsx:412,400-407,392-399`) ✓.
- Remove re-indexes rows to sequential 1-based indices (`ChapterEditor.tsx:89-97`) ✓, covered by tests.
- All 8 contract `data-testid`s present and matching the naming table ✓.

**Findings:**
- **WARNING (highest priority in this review)** — the declared invalid-time feedback loop does not exist. Contract: "Invalid input: red border (`border-red-500`) with no error message (input clears on next focus)" and Interaction States: "Invalid format (on blur) | Field clears, border returns to normal". Implementation (`ChapterEditor.tsx:72-78,137-148`): the input is **uncontrolled** (`defaultValue={formatTimeValue(...)}`), `handleTimeBlur` updates only the parent state, never the DOM value. Typing `abc` → blur leaves `abc` visibly in the box while the payload carries `null`; no red border is ever applied; there is no focus handler to clear on next focus either. The user gets no signal that their input was rejected — silent data loss dressed as an accepted value.
- **WARNING** — "verify time formats on blur" (plan checkpoint step 10) is unmet for typed values: `formatTimeValue` is only consulted at mount (`defaultValue`), so `90:30` stays `90:30` even though state holds 5430. The formatting function exists but the write-back path was never wired.
- Minor — `aria-controls` references `chapter-table-{t}` / `chapter-editor-{t}` ids that do not exist while collapsed (elements are conditionally rendered, `ChapterList.tsx:56`, `ChapterEditor.tsx:111`); AT announces a reference to nothing. Move the id onto an always-rendered wrapper or drop `aria-controls` when collapsed.
- Minor — `inputMode="numeric"` (`ChapterEditor.tsx:139`) shows a digits-only mobile keypad with no `:` key, so `H:MM:SS` entry on a phone requires the full keyboard toggle. The contract mandated `inputmode="numeric"`, so the code is compliant — but the contract choice is wrong in practice; raise against the spec.
- Minor — `parseTime` accepts negatives (`"-1:30"` → −90s, `ChapterEditor.tsx:25-35`); no clamp to ≥ 0 before it reaches the API.
- Minor — no `loading.tsx` / `error.tsx` anywhere under `web/app/` (find returned none). The detail page re-throws non-404 API errors (`page.tsx:76`) into Next's default dev-style error screen. Pre-existing gap, but this phase's detail-page feature inherits it.
- Minor — payload overwrite risk: `SubmitForm.tsx:124-136` spreads `...t` from the fingerprint structure then unconditionally sets `chapters: chs.map(...)`. If a future `ovid fingerprint --json` output embeds extracted chapters in `structure.titles` (Plan 02 wired chapters into the *submit payload*, so this is latent, not current), the empty manual editor would silently erase them. Add a prefilled-initial-state path or an explicit comment.
- Note — destructive-action confirmation: chapter removal is immediate with no undo/confirm. The contract explicitly specifies "Row disappears immediately (no animation)" and no confirmation, so this is compliant; flag only that a mistyped 12-row entry one `×` away from gone.

**Registry audit:** skipped — `shadcn_initialized: false` in UI-SPEC frontmatter, no `components.json`, and the Registry Safety table lists zero third-party blocks. All components are hand-written Tailwind.

---

## Files Audited

Implementation (read-only):
- `web/components/ChapterList.tsx` (new)
- `web/components/ChapterEditor.tsx` (new)
- `web/components/DiscStructure.tsx` (modified)
- `web/components/SubmitForm.tsx` (modified)
- `web/lib/api.ts` (modified — `ChapterResponse`/`ChapterCreate`/`TitleResponse.chapters` match the spec's type extensions exactly)
- `web/app/disc/[fingerprint]/page.tsx` (integration context)
- `web/app/submit/page.tsx`, `web/components/SiblingDiscs.tsx`, `web/app/globals.css` (pattern/context reference)
- `web/src/__tests__/disc-detail.test.tsx`, `web/src/__tests__/submit.test.tsx` (coverage spot-check)

Contract/planning:
- `03-UI-SPEC.md`, `03-CONTEXT.md`, `03-01/02/03-PLAN.md`, `03-01/02/03-SUMMARY.md`

---

*Audit performed by gsd-ui-auditor (code-only fallback; no dev server, no Playwright). Scores reflect source evidence against 03-UI-SPEC.md; visual pillars carry residual uncertainty until a rendered pass exists.*
