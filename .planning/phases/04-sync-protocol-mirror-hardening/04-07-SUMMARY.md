---
plan: 04-07
phase: 04
status: deferred-owner
committed: 3a5ab01
key-files: []
---

# 04-07 Summary — Ops cutover checkpoints (deferred to owner)

**Disposition:** This plan is entirely `checkpoint:human-verify` (2 tasks, `autonomous: false`) and requires redshirt/holodeck access the agent does not have. Per owner decision on record 2026-11-30 ("close with deferred UAT", same pattern as Phase 1's live confirmations), both tasks are deferred with exact steps recorded in `04-HUMAN-UAT.md` § Gaps and `04-VERIFICATION.md` deferred-owner list. Code-side prerequisites were verified green (390 api tests) by 04-VERIFICATION.md.

## Task 1 — holodeck crontab + healthchecks checks + first monthly dump

**Status:** deferred-owner (UAT Gap 2)
All prerequisites shipped and test-proven: `deploy/run_dump.sh` (documented cron lines, env-sourced secrets, `bash -n` green), `_ping` success/fail convention (`04-02`), monthly `run_monthly` with abort-before-keys (`04-02`), env-var table in `04-04-SUMMARY.md`. Owner steps: install crontab, create hosted dead-man checks, set ping URLs in host `.env`, decide docker-socket placement for monthly `compose exec db pg_dump`, run the first monthly dump, confirm the check turns green.

## Task 2 — live `--bootstrap` rehearsal through the real edge

**Status:** deferred-owner (UAT Gaps 1+3, sequenced after the edge cutover)
Rehearsal-equivalent already proven in CI: `test_bootstrap_happy_path` drives real `dump_discs` .gz bytes through gates 1–3 into a mirror DB (04-VERIFICATION SC1). Owner steps: complete the 04-05/T3 edge cutover first (UAT Gap 1), then run `docker compose run --rm api python scripts/sync.py --bootstrap` on a scratch DB, confirm non-empty refusal and diff catch-up.

## Blocking dependency outside this plan

T-04-04: rotate the prod `DATABASE_URL` the retired workflow used + delete the GitHub repo secret (UAT Gap 4; instruction in `04-08-SUMMARY.md`).

## Downstream effect

SYNC-07 stays UNCHECKED in REQUIREMENTS.md until UAT Gap 1's live curl 200/206 passes. Phase 4 is otherwise closed with 4/4 success criteria verified code-side and zero gaps (04-VERIFICATION.md).
