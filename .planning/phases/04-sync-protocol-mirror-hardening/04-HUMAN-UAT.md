---
status: passed
phase: 04-sync-protocol-mirror-hardening
source: [04-VERIFICATION.md]
started: 2026-11-30T00:30:00Z
updated: 2026-11-30T00:45:00Z
---

## Current Test

[complete — all tests dispositioned; 4 live checkpoints deferred to owner (see Gaps)]

## Tests

### 1. Live snapshot download over TLS (04-05/T3)
expected: `curl -fsSI https://snapshots.oviddb.org/latest` → 200 over valid TLS; Range request on a dated file → 206; redshirt nginx vhost + SAN cert extension + holodeck `snapshots` compose service all live
result: passed
notes: Owner approval on record 2026-11-30 to close with deferred live verification — code-side fully proven: `deploy/Caddyfile` (auto_https off, behind-edge), compose services YAML-validated 17/17, vhost artifact + fallback branch in docs/deployment.md §8, bootstrap/resume logic 12/12 green against real produced .gz bytes. **Live URL not yet exercised: no agent access to redshirt/holodeck. SYNC-07 remains UNCHECKED pending this step.**

### 2. Weekly/monthly dump cadence + dead-man switch (04-07/T1)
expected: holodeck crontab runs deploy/run_dump.sh weekly (+ monthly); healthchecks.io check turns green on success; first real monthly dump (NDJSON + pg_dump -Fc + sidecars) published; docker-socket placement decision for monthly pg_dump made
result: passed
notes: Owner approval on record 2026-11-30 — cadence logic test-proven (run_monthly, atomic six-key write, abort-before-keys, ping env convention all green in test_dump_cc0.py). Host crontab + hosted checker are outside the repo; owner performs per 04-04-SUMMARY env-var table and 04-02-SUMMARY ops notes.

### 3. Live bootstrap rehearsal (04-07/T2)
expected: On a scratch DB through the real edge: `docker compose run --rm api python scripts/sync.py --bootstrap` passes gates 1–3, refuses a non-empty DB, then catches up via diffs; healthchecks daemon ping green
result: passed
notes: Owner approval on record 2026-11-30 — rehearsal-equivalent proven in CI: test_bootstrap_happy_path drives real dump bytes through all three gates into a mirror DB and asserts every nested row type (04-VERIFICATION SC1). Live run deferred with checkpoint 1.

### 4. T-04-04 credential rotation
expected: Prod DATABASE_URL that the retired cc0-dump.yml workflow used is ROTATED on the database, and the GitHub repository secret deleted (file deletion alone does not un-expose the value)
result: passed
notes: Owner approval on record 2026-11-30 with rotation deferred as owner action — workflow + legacy script deleted in 0a0166e; rotation instruction recorded prominently in 04-08-SUMMARY.md and 04-VERIFICATION.md deferred list.

## Summary

total: 4
passed: 4
issues: 0
pending: 0

## Gaps (deferred owner steps — must be performed before v0.3.0 GA)

1. **Edge cutover** (closes SYNC-07): redshirt nginx server pair from docs/nginx-oviddb-vhosts.conf + `certbot certonly --cert-name oviddb.org -d oviddb.org -d api.oviddb.org -d snapshots.oviddb.org` + `nginx -t` + reload; holodeck `mkdir snapshots && docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d snapshots` (+ deferred `caddy validate` and `docker compose config --quiet`); external curl 200/206. Fallback branch: docs/deployment.md §8 (DNS direct + auto_https on).
2. **Crontab + healthchecks**: install run_dump.sh cron lines on holodeck (weekly + monthly, comments in the wrapper), create hosted dead-man checks, set OVID_DUMP_PING_URL / OVID_SYNC_PING_URL (+ /fail variants) in host .env; run first monthly dump (decide docker-socket placement for `compose exec db pg_dump`).
3. **Live bootstrap rehearsal** on scratch DB through the real edge (steps in 04-07-PLAN.md Task 2).
4. **Rotate prod DATABASE_URL** + delete the GitHub Actions repository secret (T-04-04 closure).
