---
gsd_state_version: "1.0"
milestone: v0.3.0
milestone_name: Beta to Public Launch
current_phase: 5
current_phase_name: CLI Scanner Tool
status: planning
stopped_at: "v0.3.0 port landed on v0.3.0-port (Areas A-D, all gates green: api 519 / client 276 / web 99). Phase 5 unblocked."
last_updated: "2026-11-30T23:30:00.000Z"
last_activity: 2026-11-30
last_activity_desc: Port complete on v0.3.0-port; planning re-planted from the two-line reconciliation
state_head: 4d5fec2
progress:
  total_phases: 8
  completed_phases: 4
  total_plans: 18
  completed_plans: 18
  percent: 50
---

# Project State

## Project Reference

See: .planning/PROJECT.md (updated 2026-04-04)

**Core value:** When a disc is inserted, OVID identifies it by structure and returns the full disc layout so ripping tools know what's on the disc.
**Current focus:** Phase 05 — CLI Scanner Tool (unblocked by the port)

## Current Position

Phase: 5 — CLI Scanner Tool
Plan: Not started
Status: Ready to plan
Last activity: 2026-11-30 — v0.3.0 port landed on `v0.3.0-port`; Phase 5 unblocked

Progress: [█████░░░░░] 50%

## Two-Line Reconciliation (2026-11-30)

Per `.planning/DIVERGENCE-2026-11-30.md`: **origin/main (v0.2.0) is the canonical
trunk; the v0.3.0 work was PORTED onto it, not merged.**

**v0.2.0 shipped on origin/main (its phase dirs remain under `phases/` as
shipped-history):** Phases 1–7 — alias-layer hardening, two-contributor
verification, Redis rate limiting, Blu-ray/UHD fingerprinting, `dvdread1-*`
promotion (ADR 0001), OAuth providers, Web UI production readiness + live
staging. Phase 8 (launch readiness) was open at divergence time.

**v0.3.0 milestone (this plan):** Phases 1–4 complete on `develop` (the
`01-security…`–`04-sync…` dirs), then ported onto origin/main as branch
**`v0.3.0-port`** — per-area dispositions in `.planning/PORT-LOG.md`:

| Area | Disposition |
|---|---|
| A — disc sets | Already subsumed on main (`f2c7a20` + newer hardening); overlap map was stale. No code ported. |
| B — chapter names/bdmt | API+web already on main (`63d9417`); CHAP-10/IN-01/02/03 client delta grafted onto main's normalization path (+ reader-retention defect fixed). |
| C — sync/mirror | Ported wholesale (byte-identical pre-Phase-04 base; clean `-3` apply). |
| D — security deltas | T-1-07 pinned; T-1-01/T-1-10 verified already covered on main. |

Also landed: `pytest.ini` starlette-category crash fix (`d433d82`, PR to main
recommended — CI exposure) and `.planning/PORT-LOG.md`.

**Final port-branch gates:** api 519 passed, ovid-client 276 passed/16 skipped,
web 99 passed — including v0.2.0's own regression suites (aliases, dvdread1
promotion, BD fingerprints).

## Performance Metrics

**Velocity:**

- Total plans completed: 18
- Average duration: -
- Total execution time: 0 hours

**By Phase:**

| Phase | Plans | Total | Avg/Plan |
|-------|-------|-------|----------|
| 1 | 3 | - | - |
| 2 | 3 | - | - |
| 03 | 4 | - | - |
| 4 | 8 | - | - |

**Recent Trend:**

- Last 5 plans: -
- Trend: -

*Updated after each plan completion*

## Accumulated Context

### Decisions

Decisions are logged in PROJECT.md Key Decisions table.
Recent decisions affecting current work:

- [Port]: origin/main is canonical trunk; v0.3.0 ported by AREA with check-before-port audits — two overlap-map entries (A, B) were stale and main's newer code was preserved
- [Port]: BDDisc now retains its BDFolderReader (fixes latent develop defect where bdmt lookups silently no-opped on real discs)
- [Roadmap]: 8 phases at fine granularity; data model split into Sets (Phase 2) and Chapters (Phase 3) for parallel execution
- [Roadmap]: Phases 2+3 parallelizable (both data model, no mutual deps); Phases 4+5 parallelizable (sync + CLI, no mutual deps)
- [Roadmap]: Research reference: docs/disc-metadata-enrichment-research.md informs CHAP-09 and CHAP-10 implementation

### Pending Todos

None yet.

### Blockers/Concerns

- [Resolved]: Two-line divergence — port landed on `v0.3.0-port` 2026-11-30 (Areas A–D, all gates green). Phase 5 work may proceed on that branch.
- [Owner]: Merge disposition of `v0.3.0-port` → main is owner-side (branch pushed to origin; PR-flow evidence #2 suggests a PR)
- [Owner]: 4 deferred UAT checkpoints from Phase 4 (04-HUMAN-UAT.md § Gaps: edge cutover, crontab+healthchecks, live bootstrap rehearsal, DATABASE_URL rotation) — target the live v0.2.0 staging deployment, which the port branch now descends from
- [Owner]: SYNC-07 remains open across the port (live edge proof)
- [Research]: PyPI name `ovid-client` not yet registered — should happen before Phase 5 to prevent squatting

## Session Continuity

Last session: 2026-11-30T23:30:00Z
Stopped at: Port complete on `v0.3.0-port`; planning re-planted; Phase 5 ready to plan
Resume file: .planning/PORT-LOG.md
