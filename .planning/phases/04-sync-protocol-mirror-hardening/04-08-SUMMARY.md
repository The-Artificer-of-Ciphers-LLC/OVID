---
phase: 04-sync-protocol-mirror-hardening
plan: 08
status: complete
subsystem: api-sync
tags: [cc0-dump, legacy-retirement, github-actions, credential-rotation, docs, t-04-04, pitfall-10]

# Dependency graph
requires:
  - phase: 04-sync-protocol-mirror-hardening
    plan: 01
    provides: relocated canonical generator at api/scripts/dump_cc0.py
  - phase: 04-sync-protocol-mirror-hardening
    plan: 02
    provides: "--snapshots-root dated layout + latest symlink + deploy/run_dump.sh host entrypoint (the interface the repointed docs now describe)"
provides:
  - "Single-generator repo state: root scripts/dump_cc0.py deleted; api/scripts/dump_cc0.py is the only CC0 dump generator (D-05 complete, Pitfall 10 closed)"
  - ".github/workflows/cc0-dump.yml retired — no GitHub-hosted dump stream against the prod DB (owner decision 3, T-04-04 mitigation landed)"
  - "docs/self-hosting.md + docs/contributing.md instruct `docker compose run --rm api python scripts/dump_cc0.py --snapshots-root /srv/snapshots`"
affects: [04-07]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "docs dump invocation = container-relative `python scripts/dump_cc0.py` under `docker compose run --rm api` (WORKDIR /app), matching deploy/run_dump.sh"

key-files:
  created: []
  deleted:
    - scripts/dump_cc0.py
    - .github/workflows/cc0-dump.yml
  modified:
    - docs/self-hosting.md
    - docs/contributing.md

key-decisions:
  - "Legacy root generator + GH dump workflow deleted outright (owner decision 3) rather than kept as shims — the root copy is hash-buggy (decompressed-bytes SHA-256, rejected-disc inclusion) and the workflow streamed the prod DB from GitHub runners"
  - "Docs inspection line updated to `zcat /srv/snapshots/latest` — `latest` is the relative symlink to the newest dated artifact written by 04-02's _swap_latest"

requirements-completed: [SYNC-01, SYNC-08]

coverage:
  - deliverable: "Legacy generator and cc0-dump workflow removed; docs repointed to the relocated invocation"
    verification:
      - kind: file-gate
        ref: "test ! -e scripts/dump_cc0.py && test ! -e .github/workflows/cc0-dump.yml"
        status: pass
      - kind: grep
        ref: "grep -q 'docker compose run --rm api' docs/self-hosting.md docs/contributing.md"
        status: pass
      - kind: test-suite
        ref: "cd api && ../.venv/bin/python -m pytest -q (374 passed)"
        status: pass
    human_judgment: false
  - deliverable: "T-04-04 closed: prod DATABASE_URL GitHub Actions secret rotated/deactivated"
    verification: []
    rationale: "Owner-side action on GitHub repository settings — cannot be verified from the repo; instruction recorded prominently below for batching with 04-07 checkpoints"
    human_judgment: true

commits: 1
plan_head_before: 7a87656316e7d987ce12378c87258fdeb5ebb098
plan_head_after: 0a0166e99a872a9c10e56d1f57db51cc42c23a7b
actuals:
  tokens: 2025
  tasks: 1
  commits: 1

# Metrics
duration: 2min
completed: 2026-11-30
---

# Phase 4 Plan 8: Legacy CC0 Dump Retirement Summary

> ## ⚠️ OWNER ACTION REQUIRED — rotate the retired `DATABASE_URL` credential (closes T-04-04)
>
> `.github/workflows/cc0-dump.yml` held the **production database `DATABASE_URL`** as a GitHub Actions
> repository secret (`secrets.DATABASE_URL`) and streamed the prod DB from GitHub-hosted runners every
> month. The workflow file is now deleted, but **deleting the file does not un-expose the credential** —
> the secret value persists in GitHub's settings and in past workflow run logs.
>
> 1. **Rotate/deactivate the prod DB credential** the `DATABASE_URL` secret pointed at (postgres role
>    password rotation on holodeck), then update any legitimate consumers (holodeck `.env`).
> 2. **Delete the `DATABASE_URL` repository secret**: Settings → Secrets and variables → Actions →
>    `DATABASE_URL` → Delete.
> 3. Batch this with the 04-07 owner checkpoints (crontab install, healthchecks ping, snapshots mount).
>
> Agent cannot perform these — GitHub settings + prod DB access are owner-side. No `gh`/network actions
> were run by this plan.

**Legacy retirement: root `scripts/dump_cc0.py` and `.github/workflows/cc0-dump.yml` deleted (single canonical generator = `api/scripts/dump_cc0.py`, Pitfall 10 closed, T-04-04 mitigation landed), both doc dump commands repointed to the `docker compose run --rm api` invocation — full api suite 374 passed, zero live legacy references remain**

## Performance

- **Duration:** ~2 min
- **Started:** 2026-11-30T14:10:12Z
- **Completed:** 2026-11-30T14:12:31Z
- **Tasks:** 1
- **Files:** 4 (2 deleted, 2 modified)

## What Was Built

### Task 1 — delete legacy generator + workflow, repoint docs (`0a0166e`)

1. **Deleted `scripts/dump_cc0.py`** (148 lines) — the pre-Phase-4 generator verified in research to hash
   decompressed bytes, include rejected discs, and never eager-load chapters. `api/scripts/dump_cc0.py`
   (shipped by 04-01, production-extended by 04-02) is now the **only** dump generator in the repo
   (D-05 relocation complete).
2. **Deleted `.github/workflows/cc0-dump.yml`** (43 lines) — the monthly `schedule` + `workflow_dispatch`
   workflow that ran the root script on `ubuntu-latest` with `DATABASE_URL: ${{ secrets.DATABASE_URL }}`
   and published a divergent dump to GitHub Releases, superseded by D-04/D-07 hosting
   (snapshots.oviddb.org). Owner decision 3. No other workflow file touched.
3. **`docs/self-hosting.md`** (Data Export section, was line 160): dump command replaced with
   `docker compose run --rm api python scripts/dump_cc0.py --snapshots-root /srv/snapshots` (with a
   comment describing the dated `YYYY/` artifact + sidecar + `latest` symlink that 04-02 implements);
   inspection line updated to `zcat /srv/snapshots/latest | head -5`. The `curl …/v1/sync/snapshot`
   example that follows is kept unchanged.
4. **`docs/contributing.md`** (Exporting the database, was line 176): same relocated invocation; the
   `curl https://api.oviddb.org/v1/sync/snapshot` alternative kept unchanged.

**Per-plan executor NOTE honored:** the `--snapshots-root` flag in the new docs lines is provided by
04-02's generator (already on this branch). Verification used the plan's file-content gates, not
execution of the documented docker-compose command (no live container here).

## Verify Outputs

- `test ! -e scripts/dump_cc0.py && test ! -e .github/workflows/cc0-dump.yml` → **PASS** (both absent on disk and in HEAD)
- `grep -q "docker compose run --rm api" docs/self-hosting.md docs/contributing.md` → **PASS** (both)
- `cd api && ../.venv/bin/python -m pytest -q` → **374 passed, 0 failed** (baseline 374 held — no python code touched)
- **Reference sweep** (`grep -rn dump_cc0` across py/md/yml/yaml/sh, excluding .venv/.git/.planning/agent-config dirs): remaining hits are `deploy/run_dump.sh:36,46`, `docs/deployment.md:279`, the two rewritten doc lines, and `api/app/{sync.py,routes/sync.py}` comments — **all container-relative references to `api/scripts/dump_cc0.py`** (compose WORKDIR /app), i.e. the canonical generator. **Zero live references to the deleted root script remain.**
- Post-commit deletion audit: `git show --stat HEAD` lists exactly the two intended deletions — no unexpected file removals.

## Task Commits

1. **Task 1** — `0a0166e` `chore(04-08): retire legacy CC0 dump generator and GitHub Actions dump workflow` (scripts/dump_cc0.py + .github/workflows/cc0-dump.yml deleted; docs/self-hosting.md + docs/contributing.md repointed)

**Commit-mechanics note:** `gsd-tools query commit --files` staged the two doc paths but reported the two
deleted paths under `skipped_files` (its stager filters non-existent paths), leaving the `git rm`-staged
deletions out of the initial `aaf236d`. Fixed by amending that same unpushed commit to fold in the staged
deletions — final state is the single commit `0a0166e` carrying all 4 paths. Ledger-measured plan commit
count: 1.

## Deviations from Plan

None — plan executed exactly as written. (The commit-verb skipped_files behavior above is tooling
mechanics resolved within the same commit, not a scope or content deviation.)

## Threat Register Results

| Threat ID | Category | Disposition | Result |
|-----------|----------|-------------|--------|
| T-04-04 | Information Disclosure | mitigate | Workflow file deleted (`0a0166e`); owner rotation instruction recorded prominently above — **T-04-04 stays open until the owner rotates the credential** |
| T-04-SC | Tampering | mitigate | Deletion + docs plan; zero dependency installs performed |

No new security surface introduced (net removal of surface: one scheduled workflow, one credential
consumer, one divergent artifact stream).

## Deferred Items

- **`.planning/codebase/STRUCTURE.md:112`** still maps the root `scripts/dump_cc0.py` line under
  `scripts/` — the codebase map is owned by the execute-plan `update_codebase_map` step / orchestrator's
  central post-wave sync, outside this plan's `files_modified` scope. One-line fix: drop the
  `dump_cc0.py` entry (the root `scripts/` dir itself still exists — `validate_real_disc.py` etc.).
- Crontab install, snapshots mount, dead-man ping check, **and now DATABASE_URL rotation** — 04-07 owner
  checkpoint batch.

## Next Plan Readiness

- 04-07 owner checkpoint list should include the credential rotation above as its first item.
- Any mirror/operator following docs now reaches the canonical generator through the api container; the
  GitHub-Releases monthly artifact stream is announced-dead by file removal (release assets previously
  published are stale and should not be consumed — the `latest` symlink on snapshots.oviddb.org is the
  contract).

## Self-Check: PASSED

- `scripts/dump_cc0.py` and `.github/workflows/cc0-dump.yml` absent on disk and in HEAD; `docs/self-hosting.md` and `docs/contributing.md` present with the repointed invocation.
- Commit `0a0166e` is HEAD on `gsd/phase-04-sync-protocol-mirror-hardening` and carries all 4 plan paths (2 deletions, 2 modifications); ledger-measured plan commit count: 1.
- Full suite re-run post-commit: 374 passed.

---
*Phase: 04-sync-protocol-mirror-hardening*
*Completed: 2026-11-30*
