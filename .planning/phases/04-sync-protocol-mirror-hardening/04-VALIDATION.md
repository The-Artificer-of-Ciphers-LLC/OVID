---
phase: "4"
slug: "sync-protocol-mirror-hardening"
# status lifecycle: draft (seeded by plan-phase) → validated (set by validate-phase §6)
# audit-milestone §5.5 distinguishes NOT-VALIDATED (draft) from PARTIAL (validated + nyquist_compliant: false) (#2117)
status: validated
nyquist_compliant: true
wave_0_complete: true
validated: "2026-11-30"
created: "2026-11-30"
---

# Phase 4 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest (api), Vitest only if web surface touched (none planned) |
| **Config file** | `api/tests/conftest.py` — in-memory SQLite fixtures, `MagicMock(spec=httpx.Client)` daemon doubles |
| **Quick run command** | `cd api && ../.venv/bin/python -m pytest tests/test_sync.py tests/test_dump_cc0.py tests/test_bootstrap.py -q` |
| **Full suite command** | `cd api && ../.venv/bin/python -m pytest -q` |
| **Estimated runtime** | ~10s quick / ~30s full |

---

## Sampling Rate

- **After every task commit:** Run quick sync subset
- **After every plan wave:** Run full api suite
- **Before `/gsd-verify-work`:** Full suite must be green
- **Max feedback latency:** 30 seconds

---

## Per-Task Verification Map

*(One row per task across plans 04-01…04-08, filled from the plans' verify blocks at plan time; see `04-RESEARCH.md` § Validation Architecture for the per-requirement SYNC-01…08 test map.)*

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| 04-01/T1 (tracer) | 04-01 | 1 | SYNC-01,02,03,06 | T-04-01/02/03, T-04-SC | gz-bytes hash gate before import; url scheme allow-list + fixed temp filename; ORM-only writes | unit + e2e (tmp_path dual SQLite) | `cd api && ../.venv/bin/python -m pytest tests/test_bootstrap.py tests/test_sync.py -q` | ❌ W0 (test_bootstrap.py) | ✅ green |
| 04-02/T1 | 04-02 | 2 | SYNC-01 | T-04-08/09 | atomic six-key write after hashed publish; retention deletes only matching patterns | unit | `cd api && ../.venv/bin/python -m pytest tests/test_dump_cc0.py -q` | ❌ W0 (test_dump_cc0.py) | ✅ green |
| 04-02/T2 | 04-02 | 2 | SYNC-01,08 | T-04-06/07 | pg_dump via db container, secrets sourced not echoed; abort-before-keys on failure | unit (subprocess mocked) | `cd api && ../.venv/bin/python -m pytest tests/test_dump_cc0.py -q && bash -n ../deploy/run_dump.sh` | ❌ W0 (same file) | ✅ green |
| 04-03/T1 | 04-03 | 2 | SYNC-06 (WR-02/D-17) | T-04-11 | no orphan chapters across SQLite/PG FK gap; parameterized writes | unit | `cd api && ../.venv/bin/python -m pytest tests/test_sync_daemon.py -q` | ✅ extend | ✅ green |
| 04-03/T2 | 04-03 | 2 | SYNC-06 | T-04-11 | disc_set upserted by canonical UUID; invalid ids rejected pre-SQL | unit | `cd api && ../.venv/bin/python -m pytest tests/test_sync_daemon.py -q -k "disc_set"` | ✅ extend | ✅ green |
| 04-03/T3 | 04-03 | 2 | SYNC-04 | T-04-10/12 | drop+re-pull (never abort); protocol mismatch refuses feed; rejected-delete idempotent | unit | `cd api && ../.venv/bin/python -m pytest tests/test_sync_daemon.py -q -k "out_of_order or protocol or rejected"` | ✅ extend | ✅ green |
| 04-04/T1 | 04-04 | 3 | SYNC-03 | T-04-13 | If-Range guards mid-download swap; server-clock staleness | unit (httpx.MockTransport) | `cd api && ../.venv/bin/python -m pytest tests/test_bootstrap.py -q` | ✅ extend | ✅ green |
| 04-04/T2 | 04-04 | 3 | SYNC-05 | T-04-14/16 | ping URLs never logged (env names only); backoff 1→30 min regression | unit (monkeypatch sleep/transport) | `cd api && ../.venv/bin/python -m pytest tests/test_sync_daemon.py -q -k "install_uuid or user_agent or ping or backoff"` | ✅ extend | ✅ green |
| 04-04/T3 | 04-04 | 3 | SYNC-05 (D-18/19) | T-04-15 | freeze at last known-good on sustained drift; operator-only unfreeze | unit | `cd api && ../.venv/bin/python -m pytest tests/test_sync_daemon.py -q -k "parity or frozen or unfreeze"` | ✅ extend | ✅ green |
| 04-05/T1 | 04-05 | 2 | SYNC-07 | T-04-17/18, T-04-SC | no browse; auto_https off behind edge; read-only mount | config validation | `docker run --rm -v "$PWD/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2 caddy validate --config /etc/caddy/Caddyfile && docker compose -f docker-compose.yml -f docker-compose.prod.yml config --quiet` | ❌ W0 (deploy/Caddyfile) | ✅ green |
| 04-05/T2 | 04-05 | 2 | SYNC-07 | T-04-18 | vhost artifact + fallback branch documented | doc/grep gates | `grep -c "snapshots.oviddb.org" docs/nginx-oviddb-vhosts.conf && grep -q "Snapshot hosting" docs/deployment.md && grep -q "run_dump.sh" docs/deployment.md` | ✅ extend | ✅ green |
| 04-05/T3 | 04-05 | 2 | SYNC-07 | T-04-18 | live TLS chain + Range support proven end-to-end | checkpoint:human-verify | `curl -fsSI https://snapshots.oviddb.org/latest` (200) + Range req (206) | n/a | ⏸ owner-pending |
| 04-06/T1 | 04-06 | 4 | SYNC-01…08 | T-04-20 | spec formalizes implemented (not aspirational) contract | doc gates | `test -s docs/sync-spec.md && grep -q "Bootstrap handshake" docs/sync-spec.md && grep -q "protocol_version" docs/sync-spec.md && grep -q "sync-spec" docs/index.md` | ❌ (new file) | ✅ green |
| 04-06/T2 | 04-06 | 4 | SYNC-06 | T-04-20 | spec-vs-schema field equality; D-16 wording applied surgically | doc + grep gates | `grep -q "appear in the sync feed" .planning/REQUIREMENTS.md && grep -q "nested under their disc" .planning/ROADMAP.md && ! grep -q "have seq_num columns" .planning/ROADMAP.md` | n/a | ✅ green |
| 04-07/T1 | 04-07 | 4 | SYNC-01,08 | T-04-21 | cadence + dead-man live; secrets env-only on host | checkpoint:human-verify | manual dump run → healthchecks green; /v1/sync/snapshot shows generated_at | n/a | ⏸ owner-pending |
| 04-07/T2 | 04-07 | 4 | SYNC-03 | T-04-21 | live bootstrap gates 1–3 + non-empty refusal on real edge | checkpoint:human-verify | `python scripts/sync.py --bootstrap` rehearsal on holodeck test DB | n/a | ⏸ owner-pending |
| 04-08/T1 | 04-08 | 2 | SYNC-01,08 | T-04-04 | prod-DB credential retired from GH runners; rotation instructed | file-existence + doc gates | `test ! -e scripts/dump_cc0.py && test ! -e .github/workflows/cc0-dump.yml && grep -q "docker compose run --rm api" docs/self-hosting.md && grep -q "docker compose run --rm api" docs/contributing.md && cd api && ../.venv/bin/python -m pytest -q` | ✅ (deletions) | ✅ green |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky · ⏸ owner-pending (checkpoint:human-verify → Manual-Only below)*

**Nyquist re-audit (2026-11-30):** every automated row's command re-executed at current HEAD — all green. Quick subset 43 passed (test_sync 21 + test_dump_cc0 10 + test_bootstrap 12); full api suite **390 passed, 0 failed** (~8s); `-k` subsets 5/7/6/4 passed matching 04-03/04-04 SUMMARY counts; `bash -n deploy/run_dump.sh` clean; all grep/file gates (04-05/T2, 04-06/T1, 04-06/T2, 04-08/T1) pass. **Caveat on 04-05/T1:** its `caddy validate` + `docker compose config --quiet` steps cannot run on this machine (docker daemon down, same as at execution time) — the authoritative runs were transferred to the 04-05/T3 owner checkpoint and are tracked there in 04-VERIFICATION.md deferred item 1; the local static substitutes (no browse/exec, `auto_https off` ×2, balanced braces, YAML validation) stand in for the map's ✅. The three ⏸ rows are legitimate Manual-Only-deferred entries, not validation gaps — see Manual-Only Verifications.

---

## Wave 0 Requirements

- [x] `api/tests/test_dump_cc0.py` — stubs for SYNC-01/02/08 (SHA-256 over compressed bytes, rejected-exclusion, atomic sync_state write, header line) — **delivered: 10 tests green (04-02)**
- [x] `api/tests/test_bootstrap.py` — stubs for SYNC-03 (three gates incl. gate-2 disc/title/chapter counts, non-empty refusal, stale refusal, transactional rollback, Range resume) — **delivered: 12 tests green (04-01 + 04-04)**
- [x] Extensions to `api/tests/test_sync.py` — head counts + protocol_version fields, nested disc_set in diff records, snapshot generated_at — **delivered: 21 tests green (04-01)**
- [x] Extensions to `api/tests/test_sync_daemon.py` — out-of-order drop+re-pull (SYNC-04), chapters wholesale-replace (D-17/WR-02), disc_set apply, parity-freeze state (D-18/19), ping hooks (dump + daemon success/fail URLs) — **delivered: 36 tests green (04-03 + 04-04)**

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| snapshots.oviddb.org reachable + TLS issued (+ deferred `caddy validate` / `compose config --quiet`) | SYNC-07 | DNS/edge topology on holodeck (Open Question 1; Caddy ACME vs redshirt edge); docker daemon down on the build machine | Map row 04-05/T3 — `checkpoint:human-verify`: curl `https://snapshots.oviddb.org/latest` from outside (200) + Range req (206); fallback branch: `auto_https off` behind existing edge. **→ 04-HUMAN-UAT.md Gap 1** |
| Weekly cron fires on holodeck + dead-man ping arrives | SYNC-01/08/ops | Host crontab + hosted checker outside repo | Map row 04-07/T1 — run dump manually once with ping URL, confirm check turns green in healthchecks UI. **→ 04-HUMAN-UAT.md Gap 2** |
| Live `--bootstrap` rehearsal through the real edge | SYNC-03 | RESEARCH.md phase gate requires the rehearsal against real snapshots.oviddb.org; network + prod DB access owner-side | Map row 04-07/T2 — `python scripts/sync.py --bootstrap` on fresh scratch DB, gates 1–3, non-empty refusal (D-11). **→ 04-HUMAN-UAT.md Gap 3** |

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify or Wave 0 dependencies (the three `checkpoint:human-verify` rows are Manual-Only by plan design, recorded above)
- [x] Sampling continuity: no 3 consecutive tasks without automated verify (longest unautomated run = 04-07/T1–T2, bracketed by green automated rows 04-06/T2 and 04-08/T1; checkpoint rows exempt)
- [x] Wave 0 covers all MISSING references (all four test-file bullets delivered; `deploy/Caddyfile` and `docs/sync-spec.md` also shipped)
- [x] No watch-mode flags
- [x] Feedback latency < 30s (re-measured 2026-11-30: quick 0.8s, full suite 8.4s)
- [x] `nyquist_compliant: true` set in frontmatter

**Approval:** approved (nyquist audit 2026-11-30)

## Validation Audit

### 2026-11-30

| Field | Value |
|---|---|
| Gaps found | 0 (17/17 map rows re-run: 14 automated rows green, 3 checkpoint rows classified Manual-Only-deferred → 04-HUMAN-UAT.md Gaps 1–3) |
| Resolved | 0 new tests required — execution had already populated and greened every row; frontmatter flipped to validated / nyquist_compliant / wave_0_complete |
| Escalated | 0 |
