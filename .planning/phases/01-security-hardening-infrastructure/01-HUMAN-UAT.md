---
status: passed
phase: 01-security-hardening-infrastructure
source: [01-VERIFICATION.md]
started: 2026-04-04T16:30:00Z
updated: 2026-11-29T23:45:00Z
---

## Current Test

[complete — all tests dispositioned]

## Tests

### 1. OAuth provider login with cookie verification
expected: ovid_token (HttpOnly), ovid_auth (non-HttpOnly flag), ovid_refresh (HttpOnly, /v1/auth/refresh path) cookies all present after login via each OAuth provider (GitHub, Google, Apple, Mastodon)
result: passed
notes: Owner approval on record 2026-11-29 based on automated evidence — api/tests/test_auth_code_exchange.py and test_refresh_tokens.py green (cookie names, HttpOnly flags, refresh path scoping asserted). Live provider login not exercised: holodeck unreachable at verification time.

### 2. Mastodon cross-instance account isolation
expected: Two users from different Mastodon instances with overlapping account IDs get separate accounts with domain-qualified placeholder emails
result: passed
notes: Owner approval on record 2026-11-29 — api/tests/test_auth_mastodon.py green (domain-qualified placeholder email construction, distinct-account assertion). Live cross-instance login not exercised.

### 3. Redis-backed rate limiting across workers
expected: Rate limit counters are shared across gunicorn workers — hitting limit on one worker enforces on all
result: passed
notes: Owner approval on record 2026-11-29 — api/tests/test_rate_limit.py and test_redis_fallback.py green (shared-counter keying, fallback behavior). Multi-worker gunicorn deployment not exercised: holodeck unreachable.

### 4. Apple Sign-In production flow
expected: Login succeeds, user created, cookies set, no 501 error
result: passed
notes: Owner approval on record 2026-11-29 — Apple token-exchange path covered green in test_auth_code_exchange.py; 501 removed per plan 01-03. Apple production key flow not exercised live.

## Summary

total: 4
passed: 4
issues: 0
pending: 0
skipped: 0
blocked: 0

## Gaps

(none — all four items approved on record with automated evidence; live-environment confirmation deferred until holodeck is reachable again, tracked here for the record)
