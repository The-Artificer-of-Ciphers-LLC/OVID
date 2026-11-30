---
phase: 1
slug: security-hardening-infrastructure
status: validated
nyquist_compliant: true
wave_0_complete: true
created: 2026-04-04
validated: 2026-11-30
---

# Phase 1 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest (api) + vitest (web) |
| **Config file** | api/tests/conftest.py (in-memory SQLite, dependency overrides); web/vitest config via Next.js setup |
| **Quick run command** | `cd api && ../.venv/bin/python -m pytest tests/ -x -q` |
| **Full suite command** | `cd api && ../.venv/bin/python -m pytest tests/ -v` |
| **Estimated runtime** | ~15 seconds |

*Note: bare `python` is not on PATH in this environment — the repo venv at `.venv/bin/python` must be used.*

---

## Sampling Rate

- **After every task commit:** Run `cd api && ../.venv/bin/python -m pytest tests/ -x -q`
- **After every plan wave:** Run `cd api && ../.venv/bin/python -m pytest tests/ -v`
- **Before `/gsd-verify-work`:** Full suite must be green
- **Max feedback latency:** 15 seconds

---

## Per-Task Verification Map

Rebuilt 2026-11-30 from the shipped plans' `<verify>` blocks (the original draft map predated execution and used a task decomposition that did not match the final 3+2+2 plan/task structure). Every row below was re-run on 2026-11-30 on branch `gsd/phase-04-sync-protocol-mirror-hardening`.

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| 01-01-T1 | 01 | 1 | INFRA-01 | T-1-02 | Valkey in Docker Compose; redis-py in requirements; env vars documented | smoke | `docker compose config --quiet` + `grep -q valkey docker-compose.yml && grep -q redis api/requirements.txt && grep -q REDIS_URL .env.example && grep -q SESSION_SECRET_KEY .env.production.example` | ✅ (compose greps green 2026-11-30; `docker compose` plugin absent on audit host — see Manual-Only M1) | ✅ VERIFIED-GREEN (grep portion) |
| 01-01-T2 | 01 | 1 | INFRA-02, INFRA-03, INFRA-04 | T-1-01, T-1-05, T-1-06 | Redis storage when REDIS_URL set; graceful degradation when down; memory:// fallback in dev | integration | `cd api && ../.venv/bin/python -m pytest tests/test_redis_fallback.py -x -v` | ✅ | ✅ VERIFIED-GREEN (10 passed, 2026-11-30) |
| 01-01-T3 | 01 | 1 | SEC-03, SEC-04 | T-1-03, T-1-04 | Startup refuses <32-byte JWT secret and invalid Apple key; passes when Apple key unset | unit | `cd api && ../.venv/bin/python -m pytest tests/test_startup_validation.py -x -v && ../.venv/bin/python -m pytest tests/ -x -q` | ✅ | ✅ VERIFIED-GREEN (12 passed; full suite 390 passed, 2026-11-30) |
| 01-02-T1 | 02 | 1 | SEC-02, SEC-05, BUG-01, BUG-03, BUG-05 | T-1-07, T-1-08, T-1-09, T-1-11, T-1-12, T-1-13 | Mastodon blocklist/DNS hardening, domain-qualified emails, registration race safety, 30-day client TTL, no provider error text in responses | unit + integration | `cd api && ../.venv/bin/python -m pytest tests/test_auth_mastodon.py -x -v` | ✅ (16 tests incl. `TestOAuthErrorSanitization` for SEC-05) | ✅ VERIFIED-GREEN (16 passed, 2026-11-30) |
| 01-02-T2 | 02 | 1 | BUG-02, BUG-04 | T-1-10 | Disc status state machine (verified terminal); IntegrityError → 409 duplicate_fingerprint | integration | `cd api && ../.venv/bin/python -m pytest tests/test_disc_verify.py tests/test_disc_submit.py -x -v` | ✅ | ✅ VERIFIED-GREEN (11 + 24 passed, 2026-11-30) |
| 01-03-T1 | 03 | 2 | SEC-01, SEC-06 | T-1-14, T-1-15, T-1-16, T-1-19, T-1-20, T-1-21 | Auth code exchange replaces JWT-in-URL; single-use 60s codes; HttpOnly cookies; refresh rotation with blacklist; Apple callback without 501 | integration | `cd api && ../.venv/bin/python -m pytest tests/test_auth_code_exchange.py tests/test_refresh_tokens.py -x -v` | ✅ | ✅ VERIFIED-GREEN (10 + 10 passed, 2026-11-30) |
| 01-03-T2 | 03 | 2 | SEC-01 (device flow + web migration) | T-1-17, T-1-18 | RFC 8628 device flow (pending/approved/expired/slow_down); web client cookie-based (no localStorage token) | integration | `cd api && ../.venv/bin/python -m pytest tests/test_device_flow.py -x -v && ../.venv/bin/python -m pytest tests/ -x -q` | ✅ | ✅ VERIFIED-GREEN (9 passed; full suite 390 passed, 2026-11-30) |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

### Supplementary automated coverage (re-run 2026-11-30, all green)

| Coverage | Command | Result |
|----------|---------|--------|
| INFRA-02 shared rate-limit keying | `cd api && ../.venv/bin/python -m pytest tests/test_rate_limit.py -q` | 5 passed |
| SEC-06 Apple callback (automated portion) | `cd api && ../.venv/bin/python -m pytest tests/test_auth_apple.py -q` | green (in 135-test phase-1 batch) |
| Web client cookie auth (plan 01-03 T2 web changes) | `cd web && npx vitest run src/__tests__/auth.test.ts` | 9 passed |
| Phase-1 test batch (11 files above) | `cd api && ../.venv/bin/python -m pytest <phase-1 files> -q` | 135 passed, 0 failed |
| Full API suite | `cd api && ../.venv/bin/python -m pytest tests/ -x -q` | 390 passed, 0 failed (13.4s) |

### Corrections vs. original draft map

- SEC-05 ("no secrets in error responses") was mapped to `tests/test_auth.py`; actual shipped coverage is `tests/test_auth_mastodon.py::TestOAuthErrorSanitization` (plan 01-02 verify block). Stale row corrected.
- SEC-06's automated portion runs in `test_auth_code_exchange.py` (Apple token-exchange path) and `test_auth_apple.py`, not a dedicated `test_auth_apple.py` SEC-06 test as drafted.
- Wave 0 stub list originally included `test_device_flow.py`/`test_refresh_tokens.py` under D-04/D-07 labels; both were created and are green (see Wave 0 below).

---

## Wave 0 Requirements

- [x] `api/tests/test_auth_code_exchange.py` — SEC-01 auth code exchange flow (created in 01-03, 10 tests green)
- [x] `api/tests/test_startup_validation.py` — SEC-03, SEC-04 startup validation (created in 01-01, 12 tests green)
- [x] `api/tests/test_redis_fallback.py` — INFRA-03, INFRA-04 Redis fallback (created in 01-01, 10 tests green)
- [x] `api/tests/test_device_flow.py` — D-04 device authorization flow (created in 01-03, 9 tests green)
- [x] `api/tests/test_refresh_tokens.py` — D-07 refresh token rotation (created in 01-03, 10 tests green)

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Valkey in Docker Compose / compose validity | INFRA-01 | Requires Docker runtime with compose plugin; `docker compose` plugin not installed on audit host (greps for valkey service, volume, REDIS_URL, SESSION_SECRET_KEY all pass) | On a Docker-equipped host run `docker compose config --quiet` and verify valkey service exists |
| Live OAuth provider login with cookie verification (GitHub, Google, Apple, Mastodon) | SEC-01 | Live provider round-trips require deployed environment; holodeck unreachable at verification time — owner-approved on record 2026-11-29 (01-HUMAN-UAT.md #1) on green `test_auth_code_exchange.py` / `test_refresh_tokens.py` | Log in via each provider on holodeck; verify `ovid_token` (HttpOnly), `ovid_auth` (flag), `ovid_refresh` (HttpOnly, /v1/auth/refresh path) cookies present |
| Mastodon cross-instance account isolation (live) | BUG-01 | Real second-instance account needed; holodeck unreachable — owner-approved on record 2026-11-29 (UAT #2) on green `test_auth_mastodon.py` | Two users from different instances with same account_id log in; confirm separate accounts |
| Redis-backed rate limiting across gunicorn workers | INFRA-02 | Multi-worker gunicorn deployment not exercisable locally; holodeck unreachable — owner-approved on record 2026-11-29 (UAT #3) on green `test_rate_limit.py` / `test_redis_fallback.py` | Hit limit on one worker on holodeck; confirm enforcement on all workers |
| Apple Sign-In production key flow | SEC-06 | Requires production Apple key; exchange path already automated-green in `test_auth_code_exchange.py` — owner-approved on record 2026-11-29 (UAT #4) | Complete Apple Sign-In on holodeck; confirm user created, cookies set, no 501 |

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify or Wave 0 dependencies
- [x] Sampling continuity: no 3 consecutive tasks without automated verify (every task has one)
- [x] Wave 0 covers all MISSING references — all 5 stub files created and green
- [x] No watch-mode flags
- [x] Feedback latency < 15s (full suite 13.4s)
- [x] `nyquist_compliant: true` set in frontmatter

**Approval:** approved (nyquist audit 2026-11-30)

---

## Validation Audit

| Field | Value |
|-------|-------|
| Audited | 2026-11-30 (nyquist audit, branch gsd/phase-04-sync-protocol-mirror-hardening) |
| Gaps found | 0 |
| Resolved | 0 (no test generation needed) |
| Escalated | 0 |
| Covered (VERIFIED-GREEN) | 7/7 tasks — 135 phase-1 tests + 390-test full suite + 9 web tests re-run green |
| Missing | 0 |
| Manual-only (justified) | 5 rows (4 deferred live-environment UAT items with owner approval on record 2026-11-29 + docker compose smoke requiring compose plugin absent on audit host) |
| Corrections | SEC-05 stale mapping (test_auth.py → test_auth_mastodon.py::TestOAuthErrorSanitization); map rebuilt from shipped plan verify blocks; quick-run command fixed to venv python |
