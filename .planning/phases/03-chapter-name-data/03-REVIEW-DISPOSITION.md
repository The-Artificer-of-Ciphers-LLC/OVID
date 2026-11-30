---
phase: 03-chapter-name-data
source: 03-REVIEW.md
generated: 2026-11-29
open: 19
total: 19
---

# Phase 03 — Code Review Disposition

One row per finding from `03-REVIEW.md` (status `issues_found`, 2026-11-29).
Default disposition is `open`; edit the Disposition cell to `fixed` / `skipped` / `deferred` and add a reason in Source to triage.

| ID | Severity | Title | Disposition | Source |
|----|----------|-------|-------------|--------|
| CR-01 | critical | Web submit payload spreads raw fingerprint-JSON entries that don't match `TitleCreate` | open | 03-REVIEW.md |
| WR-01 | warning | `chapter_index` has no upper bound — out-of-range values surface as a misleading 409 | open | 03-REVIEW.md |
| WR-02 | warning | Mirror sync daemon silently drops the new `chapters` field from the feed | open | 03-REVIEW.md |
| WR-03 | warning | IFO chapter-time extraction reads unvalidated offsets (`cell_index == 0` reads buffer end) | open | 03-REVIEW.md |
| WR-04 | warning | Stale chapter state survives loading a different fingerprint file | open | 03-REVIEW.md |
| WR-05 | warning | `parseTime` accepts out-of-range fields and silently nulls existing times on invalid input | open | 03-REVIEW.md |
| WR-06 | warning | Web and CLI disagree on `title_index` base for the same disc | open | 03-REVIEW.md |
| WR-07 | warning | Submit test fixtures use a fingerprint-JSON shape the CLI never produces, masking CR-01 | open | 03-REVIEW.md |
| WR-08 | warning | IFO chapter-time extraction has no meaningful test coverage | open | 03-REVIEW.md |
| IN-01 | info | bdmt disc title parsed but never used in the BD payload | open | 03-REVIEW.md |
| IN-02 | info | Region→language map is constant; region parameter never passed (D-09 can't fire) | open | 03-REVIEW.md |
| IN-03 | info | `.//di:name` may return a track name instead of the disc title | open | 03-REVIEW.md |
| IN-04 | info | Eager-loaded sibling chapters are never consumed | open | 03-REVIEW.md |
| IN-05 | info | Null check on a non-nullable `chapters` array | open | 03-REVIEW.md |
| IN-06 | info | `idx_disc_chapters_title` duplicates the unique constraint's leading column | open | 03-REVIEW.md |
| IN-07 | info | `ChapterCreate` re-declared locally instead of imported from `@/lib/api` | open | 03-REVIEW.md |
| IN-08 | info | Chapter time input is uncontrolled (`defaultValue` only) | open | 03-REVIEW.md |
| IN-09 | info | Duplicated `extract_bd_chapters` test class in two test files | open | 03-REVIEW.md |
| IN-10 | info | CLAUDE.md architecture section still says chapter timestamps are milliseconds | open | 03-REVIEW.md |

*Cross-reference: 03-UI-REVIEW.md priority fix 1 (time-input feedback loop) corresponds to WR-05/IN-08; priority fix 3 (table placement vs spec) has no code-review counterpart; UI minor rec "latent payload overwrite of structure-provided chapters" corresponds to CR-01/WR-04.*
