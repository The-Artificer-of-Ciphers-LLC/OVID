# Divergence Report — 2026-11-30

> Read this FIRST in the port session. It records the two-line divergence discovered during branch-hygiene cleanup after Phase 4 closed, and the owner-approved reconciliation strategy.

## Decision (owner, 2026-11-30)

**origin/main (v0.2.0) is the canonical trunk. The v0.3.0 work on `develop` gets PORTED onto it, not merged into it.** `develop` was pushed to origin (`origin/develop`) for safekeeping; nothing was merged or deleted.

## Topology

```
                 9c098ed (merge-base, old origin/main tip)
                /        \
 origin/main   /          \  develop (= old local gsd/phase-04 stack)
 (v0.2.0)     /            \ (v0.3.0)
 344 commits               148 commits
 last: e291837 2026-08-09  last: 10b131c 2026-11-30
```

- **origin/main = v0.2.0 MVP milestone** — Phases 1–7 complete (2026-07): alias-layer hardening, two-contributor verification, Redis rate limiting, Blu-ray/UHD fingerprinting, `dvdread1-*` promotion (ADR 0001), OAuth providers, Web UI production readiness, staging deploy. Phase 8 (launch readiness) open. Has PR-flow evidence (#2) and live staging — treat its app-code semantics as production-proven.
- **develop = v0.3.0 milestone** — Phases 1–4 of 8 complete (this session + predecessors): security hardening, multi-disc sets, chapter names, sync protocol & mirrors. Built on the stale base; never saw v0.2.0.

`git merge-tree` (read-only sim): **~40 conflicted files**, including `api/app/auth/{mastodon,routes}.py`, `models.py`, `schemas.py`, `sync.py`, `routes/{disc,set}.py`, `rate_limit.py`, `main.py`, `requirements.txt`, 6 test files, all `.planning/` docs, both compose files.

## Overlap map (why a plain merge is wrong)

| v0.3.0 work | v0.2.0 counterpart on origin/main | Port disposition |
|---|---|---|
| Phase 1: Redis/Valkey rate limiting | Phase 3 (Redis-backed rate limiting) | **Diff, don't port** — keep only deltas our audit added (fail-open flags T-1-01, dynamic limits) after checking v0.2.0's implementation |
| Phase 1: OAuth/cookie/refresh/Apple/Mastodon | Phase 6 (all four providers) | **Diff** — v0.2.0 fixed Apple/SameSite (G-07-3); our SSRF IP-pinning (T-1-07) and error-sanitization are likely net-new — port those |
| Phase 1: verification/state-machine | Phase 2 (two-contributor verification) | **Diff** — our T-1-10 submit-path guard must be re-expressed against v0.2.0's consolidated verify flow |
| Phase 1: env validation, session secret | — | Port (verify no v0.2.0 equivalent) |
| Phase 2: disc sets (model/API/web/CLI) | none | **Port wholesale** — additive; conflicts limited to models/schemas/routes anchors |
| Phase 3: chapter names + bdmt | Phase 4 added Blu-ray fingerprinting | Port with care around `ovid-client` BD code (both lines touched it) |
| Phase 4: sync/mirror/dumps | none | **Port wholesale** — largest coherent additive block |
| All `.planning/` artifacts | v0.2.0 planning docs | Do NOT port docs as history — take v0.2.0's tree, re-plant v0.3.0 phase dirs, reconcile REQUIREMENTS/ROADMAP/STATE by hand |

## Recommended port procedure (dedicated session)

1. Branch `v0.3.0-port` from `origin/main`. Re-plant `.planning/` from develop (v0.3.0 PROJECT/REQUIREMENTS/ROADMAP + phases/01..04 dirs + STATE) as a docs commit — the v0.3.0 milestone plan supersedes, but record in STATE that v0.2.0 Phases 1–7 shipped.
2. Port by AREA, not by commit (148 commits incl. 2 suspicious `gsd snapshot: uncommitted changes…` commits — never cherry-pick blindly):
   - Area A: disc sets → Area B: chapters → Area C: sync/mirror (each = code + tests + docs, one green suite per area)
   - Area D: security deltas — for each 01-sec finding, FIRST check origin/main's code; port only genuinely-missing mitigations (expect: T-1-07 pinning, T-1-10 guard re-expressed, T-1-01 flags if v0.2.0 limiter lacks them)
3. After each area: run ALL THREE suites (api `../.venv/bin/python -m pytest -q`, web `npx vitest run`, client `.venv/bin/python -m pytest tests/ -q`) PLUS v0.2.0's own regression suites — `dvdread1-*` promotion, aliases, BD fingerprints have tests on origin/main our stack never ran.
4. Re-run the Phase 4 verification digest at the end (covered_files will differ post-port).
5. SYNC-07 + the 4 owner UAT gaps (04-HUMAN-UAT.md § Gaps) remain open across the port — the edge/crontab/rehearsal/rotation steps should target the v0.2.0-era staging deployment, which is live.

## Loose ends

- Local `main` is stale (d75ad90, 6-ahead/344-behind) — reset it to origin/main or delete; do not develop on it.
- `worktree-agent-a461aaf1/a4a909a9/a572d480/aa816afa` — orphan branches from old agent worktrees, ancestors/behind, no live worktrees; candidates for deletion with owner OK.
- 2 `gsd snapshot: uncommitted changes after 32m inactivity` commits inside the stack — inspect before any cherry-pick of their ranges.
- gh-pages had a forced update on origin (unrelated, fetch-visible).
