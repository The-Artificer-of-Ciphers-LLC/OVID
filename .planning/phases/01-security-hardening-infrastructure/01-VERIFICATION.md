---
phase: 01-security-hardening-infrastructure
verified: 2026-11-30T02:54:50Z
status: passed
score: 28/28 must-haves verified (5 roadmap success criteria + 23 plan-level truths)
covered_files:
  - ".env.example"
  - ".env.production.example"
  - ".planning/phases/01-security-hardening-infrastructure/01-01-PLAN.md"
  - ".planning/phases/01-security-hardening-infrastructure/01-01-SUMMARY.md"
  - ".planning/phases/01-security-hardening-infrastructure/01-02-PLAN.md"
  - ".planning/phases/01-security-hardening-infrastructure/01-02-SUMMARY.md"
  - ".planning/phases/01-security-hardening-infrastructure/01-03-PLAN.md"
  - ".planning/phases/01-security-hardening-infrastructure/01-03-SUMMARY.md"
  - "api/alembic/versions/900000000003_add_mastodon_expires_at.py"
  - "api/app/auth/config.py"
  - "api/app/auth/deps.py"
  - "api/app/auth/device_flow.py"
  - "api/app/auth/jwt.py"
  - "api/app/auth/mastodon.py"
  - "api/app/auth/routes.py"
  - "api/app/auth/session.py"
  - "api/app/auth/users.py"
  - "api/app/models.py"
  - "api/app/rate_limit.py"
  - "api/app/redis.py"
  - "api/app/routes/disc.py"
  - "api/main.py"
  - "api/requirements.txt"
  - "api/tests/test_auth.py"
  - "api/tests/test_auth_code_exchange.py"
  - "api/tests/test_auth_mastodon.py"
  - "api/tests/test_device_flow.py"
  - "api/tests/test_disc_submit.py"
  - "api/tests/test_disc_verify.py"
  - "api/tests/test_rate_limit.py"
  - "api/tests/test_redis_fallback.py"
  - "api/tests/test_refresh_tokens.py"
  - "api/tests/test_startup_validation.py"
  - "docker-compose.prod.yml"
  - "docker-compose.yml"
  - "web/app/auth/callback/page.tsx"
  - "web/lib/api.ts"
  - "web/lib/auth.ts"
covered_digest: "v4:sha256:2e50af8a386fc667e2324022696e8efc99680a35b0f41aede00207c39ee55363"
behavior_unverified: 0
overrides_applied: 0
re_verification:
  previous_status: human_needed
  previous_score: 5/5 roadmap success criteria verified
  gaps_closed:
    - "SEC-05: OAuth error responses never contain provider error text (fixed 2026-04-04 round; re-confirmed against code 2026-11-29)"
    - "UAT 1: OAuth provider login with cookie verification — owner approval on record 2026-11-29"
    - "UAT 2: Mastodon cross-instance account isolation — owner approval on record 2026-11-29"
    - "UAT 3: Redis-backed rate limiting across workers — owner approval on record 2026-11-29"
    - "UAT 4: Apple Sign-In production flow — owner approval on record 2026-11-29"
  gaps_remaining: []
  regressions: []
human_verification_resolved:
  basis: "Owner approval on record 2026-11-29 (01-HUMAN-UAT.md status: passed, 4/4 tests) based on automated evidence; same convention accepted for phase 03's visual checkpoint this milestone"
  deferred: "Live-environment confirmation on holodeck (deployed test server unreachable at re-verification time) — recorded in 01-HUMAN-UAT.md Gaps section, tracked for the record"
---

# Phase 01: Security Hardening & Infrastructure Verification Report

**Phase Goal:** The API is secure enough for public users — no token leaks, no crash-on-first-login bugs, no broken rate limiting
**Verified:** 2026-11-30T02:54:50Z (2026-11-29 round)
**Status:** passed
**Re-verification:** Yes — prior verdict was `human_needed` solely on 4 deployed-environment UAT items; all 4 now carry owner approval on record (2026-11-29)

## Determination Basis

The prior verification (2026-04-04) verified all 5 roadmap success criteria and 22/23 plan-level truths against code, blocked only on the SEC-05 `str(e)` leak (since fixed) and escalated 4 live-environment UAT items. This round:

1. **Re-verified all must-haves against the current codebase independently** — implementations are intact and unbroken (evidence below).
2. **Ran the full API test suite:** `cd api && .venv/bin/python -m pytest tests/ -q` → **336 passed, 0 failed** (7.72s, 39 warnings — all warnings are test-fixture artifacts: short HMAC test keys, starlette per-request-cookie deprecation).
3. **Applied the owner-approval-on-record convention** to exactly the 4 items recorded in `01-HUMAN-UAT.md` (status: `passed`, per-test notes naming the green test files). No must-have fails on code evidence, so no item required fresh human gating.
4. **Deferred live confirmation:** holodeck (deployed test server) is unreachable; live OAuth-provider login, cross-instance Mastodon login, multi-worker gunicorn rate limiting, and production Apple key flow remain unexercised against the real deployment. This is recorded in the UAT file's Gaps section and here — it is a deployment-confirmation follow-up, not a code gap.

## Goal Achievement

### Observable Truths (Roadmap Success Criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | User can log in via any OAuth provider without tokens appearing in browser history, URL bars, or server access logs | ✓ VERIFIED | `finalize_auth()` redirects with `code={auth_code}` (routes.py:154), never `?token=`. `exchange_auth_code` (routes.py:178) consumes code via POST and `_set_auth_cookies` (routes.py:83-102) sets `ovid_token` (HttpOnly), `ovid_auth` (JS flag), `ovid_refresh` (HttpOnly, path=/v1/auth/refresh). Web callback reads `?code=` and calls `exchangeAuthCode` (web/app/auth/callback/page.tsx:14-20). Test-behavioral: test_auth_code_exchange.py green. |
| 2 | Two Mastodon users from different instances with the same account ID can both log in without collision | ✓ VERIFIED | Placeholder email `mastodon_{domain}_{account_id}@noemail.placeholder` (routes.py:801). test_auth_mastodon.py green (distinct-account assertion). |
| 3 | Rate limiting enforces configured limits correctly across all API workers | ✓ VERIFIED | `_get_storage_uri()` returns `REDIS_URL` when set, else `memory://` (rate_limit.py:34), passed to Limiter (line 79). Valkey 8 Alpine service with healthcheck in docker-compose.yml:20-26; API gets `REDIS_URL` default (line 46). test_rate_limit.py + test_redis_fallback.py green. Multi-worker live check deferred (see Determination Basis #4); owner-approved on record. |
| 4 | API startup fails fast with clear error if JWT secret or Apple private key is misconfigured | ✓ VERIFIED | `_validate_secret_key()` raises RuntimeError < 32 bytes (config.py:42-45); `_validate_apple_key_if_set()` validates PEM key (config.py:51-79); both invoked at import time (config.py:91, 94). test_startup_validation.py green. |
| 5 | Disc submission endpoint returns specific error messages for validation failures instead of swallowing exceptions | ✓ VERIFIED | `except IntegrityError` → 409 `duplicate_fingerprint` (disc.py:663-667); `ALLOWED_TRANSITIONS` state machine (disc.py:60) enforced via `_validate_status_transition` (disc.py:68-75, called at 708). test_disc_submit.py + test_disc_verify.py green. |

**Score:** 28/28 truths verified (0 present, behavior-unverified)

### Plan-Level Truths

| # | Truth | Source | Status | Evidence |
|---|-------|--------|--------|----------|
| 1 | Valkey 8 container starts alongside postgres in Docker Compose | 01-01 | ✓ VERIFIED | `valkey/valkey:8-alpine` with healthcheck + named volume (docker-compose.yml:20-26, 85) |
| 2 | Rate limiting uses Redis storage when REDIS_URL is set | 01-01 | ✓ VERIFIED | rate_limit.py:34,79 |
| 3 | Rate limiting falls back to in-memory when REDIS_URL is unset | 01-01 | ✓ VERIFIED | `or "memory://"` (rate_limit.py:34) |
| 4 | Rate limiting permits all requests when Redis is unavailable at runtime | 01-01 | ✓ VERIFIED | Graceful-degradation module docstring (rate_limit.py:5); test_redis_fallback.py green in suite |
| 5 | API refuses to start if OVID_SECRET_KEY < 32 bytes | 01-01 | ✓ VERIFIED | config.py:42-45 RuntimeError |
| 6 | API refuses to start if APPLE_PRIVATE_KEY set but invalid | 01-01 | ✓ VERIFIED | config.py:51-79 (PEM load + RuntimeError) |
| 7 | API starts normally when APPLE_PRIVATE_KEY unset | 01-01 | ✓ VERIFIED | Early return when unset (config.py:51-60 area); test_startup_validation.py green |
| 8 | Mastodon domain validation prevents DNS rebinding | 01-02 | ✓ VERIFIED | `_BLOCKED_INSTANCES` frozenset (mastodon.py:22,77), `_domain_registrations` rate limiting (mastodon.py:31-53) |
| 9 | Two Mastodon users from different instances get distinct emails | 01-02 | ✓ VERIFIED | routes.py:801 domain-qualified placeholder |
| 10 | Concurrent Mastodon client registrations don't cause IntegrityError | 01-02 | ✓ VERIFIED | upsert/rollback-and-re-query pattern in mastodon.py; test_auth_mastodon.py green |
| 11 | Mastodon client cache entries expire after 30 days | 01-02 | ✓ VERIFIED | `expires_at` column (models.py:418), 30-day TTL set on registration (mastodon.py:177,185), lazy expiry check (mastodon.py:105-112), migration 900000000003 |
| 12 | Disc status transition verified→disputed returns 400 | 01-02 | ✓ VERIFIED | `ALLOWED_TRANSITIONS` (disc.py:60) + `_validate_status_transition` (disc.py:68-75); test_disc_verify.py green |
| 13 | Disc submission IntegrityError returns specific error | 01-02 | ✓ VERIFIED | 409 `duplicate_fingerprint` (disc.py:663-667) |
| 14 | OAuth error responses never contain provider error text | 01-02 | ✓ VERIFIED | **Prior blocker closed.** GitHub OAuthError → static "OAuth authorization failed" (routes.py:262); token-exchange → static (265); Google same (642, 644); Mastodon catch-all → static "Communication with Mastodon instance failed" (791). `str(e)` now appears only in `logger.warning` (server-side logs, not responses). Remaining HTTPException `str(e)` at 508/513/692 echo local ValueError text derived from the caller's own input (IndieAuth URL, Mastodon domain) — no provider error text or client secrets. |
| 15 | OAuth callback redirects with auth code, not JWT | 01-03 | ✓ VERIFIED | routes.py:154; no `?token=` in auth routes |
| 16 | POST /v1/auth/token exchanges code for JWT in HttpOnly cookie | 01-03 | ✓ VERIFIED | routes.py:178-199 + `_set_auth_cookies` httponly flags (89-101); test_auth_code_exchange.py green |
| 17 | Auth code is single-use | 01-03 | ✓ VERIFIED | `redis.delete(key)` immediately after retrieval (routes.py:194); test green |
| 18 | Auth code expires after 60 seconds | 01-03 | ✓ VERIFIED | `redis.setex(f"authcode:{auth_code}", 60, ...)` (routes.py:152) |
| 19 | Device flow returns device_code, user_code, verification_uri | 01-03 | ✓ VERIFIED | device_flow.py:38-64 (`/v1/auth/device/authorize`); test_device_flow.py green |
| 20 | Device flow returns authorization_pending | 01-03 | ✓ VERIFIED | HTTP 428 `authorization_pending` (device_flow.py:106); test green |
| 21 | Refresh token rotation blacklists old token | 01-03 | ✓ VERIFIED | `is_refresh_token_blacklisted` checked (routes.py:218) then `blacklist_refresh_token(old_refresh)` (routes.py:221); SETNX + TTL in jwt.py:104-134; test_refresh_tokens.py green (rotation + blacklisted-401) |
| 22 | Web client uses HttpOnly cookie instead of localStorage | 01-03 | ✓ VERIFIED | No localStorage auth in web/lib/auth.ts; `ovid_auth` flag cookie only (auth.ts:8-11); `credentials: "include"` (auth.ts:42, api.ts:23) |
| 23 | Apple Sign-In callback completes without 501 | 01-03 | ✓ VERIFIED | 501 only when Apple unconfigured (routes.py:380, 408); full token-exchange/callback path when configured (412-476); startup key validation (config.py:51). Apple token-exchange path covered green in test_auth_code_exchange.py; production-key live check deferred + owner-approved on record |

### Advisory (New Scope, Unevidenced)

| # | Finding | Category | Why Advisory |
|---|---------|----------|--------------|
| 1 | PLAN artifact paths drifted from actual filenames: `api/alembic/versions/add_mastodon_expires_at.py` → actual `900000000003_add_mastodon_expires_at.py` (alembic revision-prefix convention); `web/src/lib/{auth,api}.ts` → actual `web/lib/{auth,api}.ts` (no `src/` layer in this Next.js app). | other | New-scope, no deterministic evidence of a problem — the artifacts exist, are substantive, and are wired at their actual paths; naming drift only |

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `api/app/redis.py` | Redis pool with graceful fallback | ✓ VERIFIED | Exports init_redis/get_redis/redis_available; ConnectionPool.from_url, max_connections=10 |
| `api/app/auth/session.py` | Redis-backed session middleware | ✓ VERIFIED | RedisSessionMiddleware, imported and added in main.py:15,64 |
| `api/app/auth/device_flow.py` | RFC 8628 device endpoints | ✓ VERIFIED | device_router with /authorize, /token, /approve; user-code generation; wired via main.py:13,86 |
| `api/app/auth/routes.py` | Auth code exchange + sanitized errors | ✓ VERIFIED | See truths 15-18, 14 |
| `api/app/auth/jwt.py` | Refresh blacklist | ✓ VERIFIED | blacklist_refresh_token/is_refresh_token_blacklisted, SETNX + 30-day TTL |
| `api/app/auth/mastodon.py` | Domain hardening, upsert, TTL | ✓ VERIFIED | Blocked instances, per-domain registration rate limit, expires_at expiry check |
| `api/app/routes/disc.py` | State machine + specific exceptions | ✓ VERIFIED | ALLOWED_TRANSITIONS, IntegrityError→409 |
| `api/app/models.py` | MastodonOAuthClient.expires_at | ✓ VERIFIED | models.py:418 |
| `api/alembic/versions/900000000003_add_mastodon_expires_at.py` | expires_at migration | ✓ VERIFIED | revision 900000000003, down_revision 900000000002 |
| `api/tests/test_redis_fallback.py` | Redis fallback tests | ✓ VERIFIED | Green in suite |
| `api/tests/test_startup_validation.py` | Startup validation tests | ✓ VERIFIED | Green in suite |
| `api/tests/test_auth_code_exchange.py` | Auth code exchange tests | ✓ VERIFIED | Green in suite |
| `api/tests/test_device_flow.py` | Device flow tests | ✓ VERIFIED | Green in suite |
| `api/tests/test_refresh_tokens.py` | Refresh rotation tests | ✓ VERIFIED | Green in suite |

### Key Link Verification

| From | To | Via | Status | Details |
|------|----|-----|--------|---------|
| api/app/rate_limit.py | api/app/redis.py | storage_uri from REDIS_URL | WIRED | rate_limit.py:34,79 |
| api/main.py | api/app/redis.py | init_redis() at startup | WIRED | main.py:18,30 (lifespan) |
| api/main.py | api/app/auth/session.py | RedisSessionMiddleware | WIRED | main.py:15,64 |
| api/main.py | api/app/auth/device_flow.py | device_router | WIRED | main.py:13,86 |
| api/app/auth/routes.py | api/app/redis.py | auth code storage | WIRED | `authcode:{code}` setex/get/delete (routes.py:152,189-194) |
| api/app/auth/jwt.py | api/app/redis.py | refresh blacklist | WIRED | `refresh_blacklist:{jti}` SETNX (jwt.py:127) |
| web/lib/auth.ts | POST /v1/auth/token | exchangeAuthCode() | WIRED | auth.ts:39-42, credentials include |
| web/app/auth/callback/page.tsx | web/lib/auth.ts | code exchange on callback | WIRED | page.tsx:5,14-20 |
| api/app/auth/mastodon.py | api/app/models.py | expires_at on client | WIRED | set at 185, checked at 111-112 |
| api/app/routes/disc.py | ALLOWED_TRANSITIONS | validate before status change | WIRED | `_validate_status_transition` called at 708 |

### Data-Flow Trace (Level 4)

No rendered-artifact data flow in this phase's scope (API/auth/infra hardening; the one UI touchpoint — callback page — reads a live `?code=` param and POSTs it to the real exchange endpoint, no static fallback). Not applicable beyond the Key Link row above.

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Full API test suite (covers single-use exchange, refresh rotation + blacklisted-401, rate-limit shared keying + fallback, startup validation, Mastodon isolation, disc state machine) | `cd api && /Users/trekkie/projects/OVID/.venv/bin/python -m pytest tests/ -q` | **336 passed, 0 failed** in 7.72s | ✓ PASS |

All behavior-dependent truths (state transitions: code consumed, token blacklisted, limiter degraded-open) are exercised by named passing tests in the suite above — none left present-but-behavior-unverified.

### Probe Execution

No probes declared or implied by this phase's PLAN/SUMMARY artifacts — not applicable.

### Requirements Coverage

| Requirement | Source Plan | Description | Status | Evidence |
|-------------|-----------|-------------|--------|----------|
| SEC-01 | 01-03 | Auth code exchange / HttpOnly cookie instead of JWT in URL | ✓ SATISFIED | Truths 1, 15-17 |
| SEC-02 | 01-02 | Mastodon DNS-rebinding protection | ✓ SATISFIED | Truth 8 |
| SEC-03 | 01-01 | JWT secret validated ≥32 bytes at startup | ✓ SATISFIED | Truths 4, 5 |
| SEC-04 | 01-01 | Apple key validated at startup | ✓ SATISFIED | Truths 4, 6-7 |
| SEC-05 | 01-02 | OAuth client secrets never in error responses | ✓ SATISFIED | Truth 14 — prior blocker closed and re-confirmed |
| SEC-06 | 01-03 | Apple Sign-In works end-to-end | ✓ SATISFIED (owner-approved on record) | Code path complete + startup validation + green exchange-path test; live production-key flow deferred with holodeck (UAT 4) |
| BUG-01 | 01-02 | Domain-qualified Mastodon placeholder email | ✓ SATISFIED | Truths 2, 9 |
| BUG-02 | 01-02 | Disc status transition state machine | ✓ SATISFIED | Truths 5, 12 |
| BUG-03 | 01-02 | Mastodon registration race protection | ✓ SATISFIED | Truth 10 |
| BUG-04 | 01-02 | Specific exception handling on disc submit | ✓ SATISFIED | Truths 5, 13 |
| BUG-05 | 01-02 | Mastodon client cache expiry | ✓ SATISFIED | Truth 11 |
| INFRA-01 | 01-01 | Redis in Docker Compose | ✓ SATISFIED | Valkey 8 Alpine, healthcheck, volume |
| INFRA-02 | 01-01 | Rate limiting on Redis storage | ✓ SATISFIED | Truths 2-3 |
| INFRA-03 | 01-01 | Graceful degradation when Redis down | ✓ SATISFIED | Truth 4 (plan-level), test_redis_fallback.py green |
| INFRA-04 | 01-01 | Redis optional in dev (memory:// fallback) | ✓ SATISFIED | rate_limit.py:34 |

All 15 requirements mapped to Phase 1 in REQUIREMENTS.md are claimed by plans 01-01/02/03 — no orphaned requirements.

### Anti-Patterns Found

None. Debt-marker scan (TBD/FIXME/XXX/TODO/HACK/PLACEHOLDER) across all 15 phase-modified source files: clean. Remaining `str(e)` occurrences in routes.py are logger-only (server-side) or echo caller-supplied input in local validation errors — see truth 14.

### Human Verification — Resolved On Record

The 4 items escalated by the 2026-04-04 round are dispositioned in `01-HUMAN-UAT.md` (status: passed, updated 2026-11-29T23:45:00Z) via **owner approval on record based on automated evidence**, each per-test note naming the green test files:

1. **OAuth provider login + cookie verification** — approved on test_auth_code_exchange.py / test_refresh_tokens.py (cookie names, HttpOnly flags, refresh path scoping). Live provider login not exercised: holodeck unreachable.
2. **Mastodon cross-instance isolation** — approved on test_auth_mastodon.py. Live cross-instance login not exercised.
3. **Redis-backed rate limiting across workers** — approved on test_rate_limit.py / test_redis_fallback.py. Multi-worker gunicorn deployment not exercised: holodeck unreachable.
4. **Apple Sign-In production flow** — approved on Apple token-exchange coverage in test_auth_code_exchange.py + 501 removal per plan 01-03. Production Apple key flow not exercised live.

**Deferred (recorded, non-blocking):** live-environment confirmation of these four flows on holodeck once the deployed test server is reachable again — tracked in 01-HUMAN-UAT.md Gaps section.

### Gaps Summary

None. The prior SEC-05 blocker is closed in code (static error reasons at all three previously-leaking handlers, re-confirmed line-by-line), the full test suite passes 336/336, and the sole prior blocker to `passed` — the 4 deployed-environment UAT items — is resolved by owner approval on record under the same convention accepted this milestone for phase 03. No must-have fails on current code evidence.

---

_Verified: 2026-11-30T02:54:50Z_
_Verifier: Claude (gsd-verifier)_
