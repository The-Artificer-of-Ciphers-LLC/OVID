---
phase: "01"
slug: "security-hardening-infrastructure"
status: secured
# threats_open = count of OPEN threats at or above workflow.security_block_on severity (the blocking gate)
threats_open: 0
threats_total: 21
threats_closed: 21
asvs_level: 1
block_on: high
audited: "2026-11-30"
created: "2026-11-30"
mode: register-verification  # all three PLAN files contain <threat_model> blocks (register_authored_at_plan_time: true)
---

# Phase 01 — Security

> Per-phase security contract: threat register, accepted risks, and audit trail.
> Retroactive audit (debt paid 2026-11-30): verifies the T-1-01…T-1-21 register authored in
> 01-01/02/03-PLAN.md against the implemented code on branch
> `gsd/phase-04-sync-protocol-mirror-hardening`. Method: gsd-security-auditor — mitigation
> presence verified by reading current code; documentation/intent not accepted as evidence.

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| env vars → app config | Secrets loaded from environment at startup | JWT secret, Apple private key (high sensitivity) |
| Redis client → Valkey server | Internal Docker network, no auth by default | Rate counters, sessions, auth codes, token blacklist |
| session middleware → Redis | Session data stored server-side | OAuth state, redirect URIs |
| Mastodon instance → OVID API | External Mastodon instance could be malicious | Domain, OAuth codes, account IDs |
| browser → API (cookie) | HttpOnly auth cookie on same-origin requests | Access/refresh JWTs (high sensitivity) |
| OAuth provider → API callback | External redirect carries auth code | Auth code (single-use, 60s) |
| CLI → API (device flow) | CLI polls after user approves in browser | Device code, tokens |
| refresh token → new tokens | Rotation with blacklist | Refresh JWT (high sensitivity) |
| User input → disc status | Authenticated user attempts state transitions | Disc verification state |
| Provider error → API response | External provider error text | Potentially secrets (mitigated) |

---

## Threat Register

Severity note: the plan-time register predates the Severity column. Per the fail-closed rule,
every OPEN threat in an unranked legacy register is treated as **critical** for the
`threats_open` gate regardless of assessed severity. "Severity (assessed)" is the auditor's
impact×likelihood annotation for triage priority only.

| Threat ID | Category | Component | Severity (assessed) | Disposition | Mitigation | Status |
|-----------|----------|-----------|--------------------|-------------|------------|--------|
| T-1-01 | Denial of Service | Redis unavailable → API unavailable | high | mitigate | **Fixed `02155a1`, re-verified 2026-11-30:** `rate_limit.py:97-98` `swallow_errors=True` + `in_memory_fallback_enabled=True` (both required — auditor probe: both flags → `[200,200,200,429,429,429]`, swallow-only → `[500,500,500]`); `limiter.logger` re-pointed (:104); `TestRateLimiterRuntimeFallback` green | closed |
| T-1-02 | Information Disclosure | Redis URL password in logs | low | mitigate | `api/app/redis.py:47` `redis_url.split("@")[-1]`; masked value used in every log call (lines 48, 54, 58) | closed |
| T-1-03 | Tampering | Weak JWT secret | high | mitigate | `api/app/auth/config.py:29-48` `_validate_secret_key()` ≥32 bytes, called at import (config.py:91); test_startup_validation.py green | closed |
| T-1-04 | Information Disclosure | Apple key misconfig error leak | low | mitigate | `api/app/auth/config.py:51-83` `_validate_apple_key_if_set()`, import-time call (config.py:94); RuntimeError carries parser text only, no key material | closed |
| T-1-05 | Elevation of Privilege | Session cookie without HttpOnly | medium | mitigate | `api/app/auth/session.py:163-169` — `HttpOnly`, `SameSite=Lax` always set; `Secure`/`Domain` env-configurable (57-62) | closed |
| T-1-06 | Spoofing | Session secret = JWT secret | medium | mitigate | `api/main.py:62` `SESSION_SECRET_KEY` read separately (OVID_SECRET_KEY fallback = documented D-06 migration path, see AR-02) | closed |
| T-1-07 | Spoofing | Mastodon DNS rebinding | high | mitigate | **Fixed `2daafd2`, re-verified 2026-11-30:** `validate_mastodon_domain()` returns `(domain, ip)` (mastodon.py:60-99); registration connects to pinned IP with `Host` + `sni_hostname` (mastodon.py:157-169), re-validates if pin omitted (:155-156); login stashes `mastodon_ip` (routes.py:690-703), callback token exchange + verify_credentials use it (routes.py:729, 744-746, 758, 783), popped on completion (:814); tests assert exactly one DNS resolution per flow (`mock_dns.call_count == 1`) | closed |
| T-1-08 | Spoofing | Mastodon blocked instances | low | mitigate | `api/app/auth/mastodon.py:22-26` `_BLOCKED_INSTANCES` frozenset, checked before DNS resolution (mastodon.py:77-81) | closed |
| T-1-09 | Denial of Service | Domain registration flood | medium | mitigate | `api/app/auth/mastodon.py:31-53` per-IP 3/hour window; enforced pre-registration (mastodon.py:123-124), recorded post-success (:200-201) | closed |
| T-1-10 | Tampering | Disc status invalid transition | medium | mitigate | **Fixed `8498119`, re-verified 2026-11-30:** `_validate_status_transition` now guards **all** status writes — submit auto-verify (disc.py:463, before write at :469), submit auto-dispute (disc.py:497, before write at :503), verify (disc.py:730), resolve (disc.py:308 guard); verified+conflicting/matching submit → 400 `invalid_status_transition`, status + `verified_by` untouched, no edit row; test diff genuinely re-seeds `unverified` (original intent preserved) | closed |
| T-1-11 | Information Disclosure | OAuth provider error text in response | medium | mitigate | Static reasons at all provider-error handlers (routes.py:262, 265, 285, 290, 419, 442, 468, 642, 645, 791); `str(e)` logger-only server-side; remaining response `str(e)` (508, 513, 692) echoes caller-supplied IndieAuth URL / Mastodon domain validation errors — see AR-03 | closed |
| T-1-12 | Tampering | Concurrent Mastodon client registration | medium | mitigate | `api/app/auth/mastodon.py:180-198` insert race caught → rollback → re-query; unique constraint `models.py:412` (`domain` unique=True). Deviation from literal `ON CONFLICT` wording documented in 01-02-SUMMARY decisions (SQLite compat; plan's Pitfall-1 fallback path) | closed |
| T-1-13 | Spoofing | Mastodon placeholder email collision | medium | mitigate | `api/app/auth/routes.py:801` `mastodon_{domain}_{account_id}@noemail.placeholder` | closed |
| T-1-14 | Information Disclosure | JWT in URL | high | mitigate | `routes.py:152-154` single-use 256-bit code stored `authcode:{code}` 60s TTL, redirect carries `?code=`; repo-wide grep: no `?token=`/`&token=` in `api/app/` | closed |
| T-1-15 | Elevation of Privilege | Auth code replay | high | mitigate | `routes.py:189-193` `redis.delete(key)` immediately after first exchange; second attempt → 401 `invalid_code`; test green (test_auth_code_exchange.py) | closed |
| T-1-16 | Elevation of Privilege | Refresh token theft/replay | high | mitigate | `routes.py:218-221` blacklist check → blacklist old → issue new; `jwt.py:104-131` SETNX + 30d TTL on `refresh_blacklist:{jti}`; alg-pinned decode (`jwt.py:54-59, 89-97`); rotation + blacklisted-401 tests green | closed |
| T-1-17 | Denial of Service | Device flow polling abuse | low | mitigate | `api/app/auth/device_flow.py:96-99` server-side 4.5s interval enforcement → 429 `slow_down`; endpoint limiter 12/min (:75) | closed |
| T-1-18 | Spoofing | Device code brute force | medium | mitigate | `device_flow.py:50` `secrets.token_urlsafe(32)` (256-bit); :53 900s TTL; :39/:75/:128 rate limits on all three endpoints | closed |
| T-1-19 | Tampering | Cookie without Secure flag | medium | mitigate | `routes.py:85-102` `secure=request.url.scheme=="https"`, `httponly=True` on token/refresh, `SameSite=Lax`, refresh path-scoped `/v1/auth/refresh` — implemented as register words it; see residual R-2 (proxy scheme) | closed |
| T-1-20 | Elevation of Privilege | localStorage token theft via XSS | high | mitigate | `web/lib/auth.ts` — no localStorage token storage; only non-HttpOnly `ovid_auth` flag cookie read (:11, :25); `credentials: "include"` (auth.ts:42, api.ts:23); callback page consumes `?code=` (page.tsx:5, 20) | closed |
| T-1-21 | Denial of Service | Auth endpoint brute force | medium | mitigate | `routes.py:177, 205` 5/min on `/token` and `/refresh`; `:251, :404, :545, :631, :715` 10/min on GitHub/Apple/IndieAuth/Google/Mastodon callbacks | closed |

*Status: open · closed · open — below high threshold (non-blocking)*
*Disposition: mitigate (implementation required) · accept (documented risk) · transfer (third-party)*

---

## Open Findings (all resolved 2026-11-30 — kept as audit history)

> **RESOLVED 2026-11-30:** all three findings below were remediated in commits
> `02155a1` / `2daafd2` / `8498119` and **independently re-verified** by the auditor
> against current code — see *Remediation 2026-11-30* and *Re-verification 2026-11-30*
> below. `threats_open` is now 0; the register rows read **closed**.

The legacy register carries no Severity column, so per the fail-closed rule all three count
toward `threats_open` even where the assessed severity would sit below `high`.

### T-1-01 — Runtime rate-limiter fail-open is not implemented
- **Register claim:** graceful degradation "rate limiter falls back to memory:// … (D-17, INFRA-03)"; plan truth INFRA-03: *"Rate limiting permits all requests when Redis is unavailable at runtime."*
- **Code shows:** `api/app/rate_limit.py:76-80` constructs `Limiter(...)` with **no `swallow_errors` and no `in_memory_fallback_enabled`** — both default `False` in the installed slowapi (`slowapi/extension.py:140-142`). The module docstring (rate_limit.py:5-6) *asserts* fail-open, but the behavior is not implemented.
- **Empirical proof:** probe replicating the production topology (REDIS_URL set, storage dead) → **every `@limiter.limit()`-wrapped endpoint returns 500** (script output: `status with dead redis storage: 500`). Since production compose always sets `REDIS_URL` (docker-compose default), losing Valkey takes down all rate-limited endpoints — the exact availability failure this threat registers.
- **Also:** `api/tests/test_redis_fallback.py` header claims "Graceful degradation when Redis unavailable at runtime" coverage, but `TestRateLimiterStorage` only asserts `storage_uri` *selection* — no runtime-degradation test exists. 01-VERIFICATION truth 4 cited the docstring + green tests, neither of which exercises the dead-storage path.
- **Fix options:** `Limiter(..., in_memory_fallback_enabled=True)` (limits ≥2 supports it in pinned slowapi), or `swallow_errors=True`, plus a real test with a dead storage URI.

### T-1-07 — Mastodon DNS-rebinding: declared IP pinning absent
- **Register claim (D-10/SEC-02):** "Pin resolved IP in `validate_mastodon_domain()`"; plan action: *"return the resolved IP so callers can pin it for httpx calls."*
- **Code shows:** `api/app/auth/mastodon.py:85-93` resolves via `socket.gethostbyname`, checks private/loopback ranges, then **discards the IP** (returns `domain: str`). `get_or_register_client()` connects to `f"https://{domain}/api/v1/apps"` (mastodon.py:133) — a *second* DNS resolution. The callback's token exchange and account-verify calls likewise re-resolve `domain`. Grep for pinning/caching of the resolved IP across `mastodon.py` + `routes.py`: no matches.
- **Impact:** classic TOCTOU rebinding — attacker's domain passes validation with a public IP, then re-resolves to an internal address on the outbound connection (SSRF against internal HTTPS services). The private-IP check at validate time does not cover the connect time. 01-VERIFICATION truth 8 cited the blocklist and registration rate limit — neither is the pinning mitigation.
- **Fix options:** return the validated IP and connect with `httpx` to the pinned IP + `Host`/SNI header, or cache `{domain: ip}` with short TTL and force outgoing requests through it.

### T-1-10 — Disc state machine bypassed by submit auto-verify/auto-dispute
- **Register claim:** "`ALLOWED_TRANSITIONS` state machine enforced before status update (BUG-02, D-21)"; plan behavior test 6: *dispute path rejects verified→disputed with 400*.
- **Code shows:** enforced in the verify endpoint (`api/app/routes/disc.py:708`) and effectively in resolve (`disc.py:308` — 409 unless current status is `disputed`). **Not** applied to `submit_disc`'s second-contributor paths: `disc.py:458` sets `existing.status = "verified"` (verified→verified re-verify) and `disc.py:480` sets `existing.status = "disputed"` — a **verified→disputed flip**, which `ALLOWED_TRANSITIONS` declares illegal (`"verified": set()`, disc.py:63). An authenticated user can flip a verified disc to disputed simply by submitting conflicting metadata. No test covers this path (test_disc_verify.py covers verify/resolve only).
- **Note:** the plan assumed a standalone "dispute endpoint" that does not exist in this API — disputes arise via submit. The executor applied the check where an endpoint existed; the submit mutation was left unguarded and the deviation is not documented as accepted anywhere.
- **Fix:** call `_validate_status_transition` before both submit-path mutations (or gate auto-dispute to non-terminal source states), plus a regression test for verified + conflicting submit.

---

## Accepted Risks Log

| Risk ID | Threat Ref | Rationale | Accepted By | Date |
|---------|------------|-----------|-------------|------|
| AR-01 | T-1-16 (partial) | Refresh blacklist check and blacklisting are permissive when Redis is unavailable (`jwt.py:122-125, 139-141` return False → refresh allowed, old token not revoked). Explicit design decision D-17 (graceful degradation), documented in jwt.py docstrings. | Plan 01-03 (D-17), 01-03-SUMMARY | 2026-04-04 |
| AR-02 | T-1-06 (partial) | `SESSION_SECRET_KEY` falls back to `OVID_SECRET_KEY` when unset (main.py:62) — documented D-06 migration path; production template requires a distinct value (.env.production.example). | Plan 01-01 (D-06), 01-01-SUMMARY | 2026-04-04 |
| AR-03 | T-1-11 (partial) | `str(e)` retained in IndieAuth/Mastodon-domain *input-validation* error responses (routes.py:508, 513, 692) — messages echo the caller's own URL/domain input, not provider secrets. | 01-02-SUMMARY decisions | 2026-04-04 |
| AR-04 | T-1-12 (form) | Race protection implemented as insert → rollback → re-query instead of literal `ON CONFLICT DO NOTHING` (SQLite test compatibility, plan Pitfall 1). Unique constraint (models.py:412) preserves correctness. | 01-02-SUMMARY decisions | 2026-04-04 |
| AR-05 | UAT-1 (deferred live) | Live OAuth provider login (GitHub/Google/Apple/Mastodon) on holodeck not exercised — approved on automated evidence (test_auth_code_exchange.py, test_refresh_tokens.py green); holodeck unreachable. Live confirmation owed when server is reachable. | Owner approval on record, 01-HUMAN-UAT.md | 2026-11-29 |
| AR-06 | UAT-2 (deferred live) | Mastodon cross-instance login on live instances not exercised — approved on test_auth_mastodon.py green. Live confirmation owed. | Owner approval on record, 01-HUMAN-UAT.md | 2026-11-29 |
| AR-07 | UAT-3 / T-1-01, T-1-09 (deferred live) | Multi-worker gunicorn shared-counter rate limiting and per-IP domain-registration limiting not exercised in deployment; note domain-reg limit is in-memory per-process (`mastodon.py:31`), so effective limit = 3/hr × workers. Approved on test_rate_limit.py / test_redis_fallback.py green. | Owner approval on record, 01-HUMAN-UAT.md | 2026-11-29 |
| AR-08 | UAT-4 (deferred live) | Apple production-key flow not exercised live — approved on exchange-path test + startup validation + 501 removal. Live confirmation owed. | Owner approval on record, 01-HUMAN-UAT.md | 2026-11-29 |
| AR-09 | T-1-07 (transitional) | Sessions created **before** the `2daafd2` deploy carry no `mastodon_ip`; their in-flight Mastodon callbacks fall back to re-resolving `domain` (routes.py:744 `connect_host = pinned_ip or domain`). Window bounded by session `max_age` (24h, session.py:49) — after one expiry cycle no session lacks the pin. Auditor judged: acceptable transitional residual. | gsd-security-auditor re-verification | 2026-11-30 |
| AR-10 | T-1-07 (scope) | Pinning covers the IPv4 answer from `socket.gethostbyname` (mastodon.py:91). The connection is made **only** to the checked IPv4 — no AAAA is ever contacted — so no rebinding path reopens; the validator's pre-existing IPv4-only coverage (an IPv6-only instance fails validation) is unchanged by the fix. | gsd-security-auditor re-verification | 2026-11-30 |
| AR-11 | T-1-01 (degraded mode) | During a Redis outage the in-memory fallback counters are per-worker, so the effective limit is per-worker (`limit × workers`) until the backend recovers (slowapi probes for recovery). Availability-over-strictness tradeoff inherent to fail-open; same class as AR-07. | gsd-security-auditor re-verification | 2026-11-30 |

---

## Residual Recommendations (non-blocking, not register threats)

- **R-1 — Auth code exchange is GET-then-DELETE, not atomic** (routes.py:189-193): two concurrent exchanges inside the 60s window could both read the code before either deletes it (double-spend race). Use `GETDEL` (Redis ≥6.2 / Valkey) or a Lua `GET`+`DEL`. Matches the plan's literal reference code, so not an OPEN verdict.
- **R-2 — `Secure` cookie flag depends on `request.url.scheme`** (routes.py:85): behind the TLS-terminating proxy without `ProxyHeadersMiddleware`/`TrustedHostProxy`, scheme reads `http` and cookies ship without `Secure`. Session middleware already has a `COOKIE_SECURE` env override (session.py:57) — give auth cookies the same escape hatch, or install proxy-headers middleware.
- **R-3 — Blacklist SETNX + EXPIRE not atomic** (jwt.py:128-130): a crash between the two leaves a TTL-less blacklist key (fails safe — token stays revoked — but leaks memory). Use `SET key 1 NX EX ttl`.
- **R-4 — Cookie-mode session fallback embeds session data client-side** (session.py:158-160, deviation from 01-01-SUMMARY): signed and HttpOnly, but OAuth state becomes visible to the holder's browser (not encrypted by itsdangerous). Acceptable for current payloads; consider `Fernet` encryption if sessions ever carry secrets.
- **R-5 — Valkey exposes 6379 on the host** (docker-compose.yml): fine on an isolated internal network; drop the `ports:` mapping in the production compose override.

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-11-30 | 21 | 18 | 3 | gsd-security-auditor (retroactive audit, subagent) |
| 2026-11-30 | 21 | 21 | 0 | gsd-security-auditor (re-verification of `02155a1`/`2daafd2`/`8498119`, subagent) |

**Evidence base:** register read from 01-01/02/03-PLAN.md `<threat_model>` blocks; mitigations
verified by reading current code on `gsd/phase-04-sync-protocol-mirror-hardening`; security test
subset re-run at audit time: `cd api && ../.venv/bin/python -m pytest <8 security test files> -q`
→ **102 passed**; dead-storage fail-open probe → 500 (T-1-01); repo-wide `?token=` grep → clean.

---

## Sign-Off

- [x] All threats have a disposition (all 21: mitigate)
- [x] Accepted risks documented in Accepted Risks Log (AR-01…AR-11)
- [x] `threats_open: 0` confirmed — 2026-11-30, gsd-security-auditor re-verification (see below)

---

## Re-verification 2026-11-30 (independent, post-remediation)

Each remediation was re-verified against current code without trusting the fix notes.
All three findings **hold CLOSED**; residuals judged and logged (AR-09…AR-11).

- **T-1-01 (`02155a1`) — CLOSED.** `rate_limit.py:97-98` carries both flags; `limiter.logger`
  re-pointed (:104). Auditor's own dead-storage probe against the shipped combination:
  both flags → `[200,200,200,429,429,429]` (serves, then in-memory limit enforced, never 500);
  `swallow_errors` alone → `[500,500,500]` — confirming the fixer's finding that **both** flags
  are required in slowapi 0.1.9. `TestRateLimiterRuntimeFallback` asserts no-500, 200×3→429×3,
  production error body, logged-not-raised failure. `tests/test_redis_fallback.py` → 12 passed.
  Fail-open is per-worker during outage (AR-11).
- **T-1-07 (`2daafd2`) — CLOSED.** One DNS resolution per flow; every outbound hop binds to
  the validated IPv4 (URL host = IP; `Host` header + `sni_hostname` = domain, which httpcore
  also uses for certificate hostname verification — no SNI/Host mismatch residual). Omitted-pin
  path re-validates internally (mastodon.py:155-156) rather than connecting unchecked.
  `tests/test_auth_mastodon.py` → 18 passed, incl. `mock_dns.call_count == 1` on both login and
  callback flows and pinned-URL/Host/SNI assertions. Transitional legacy-session window → AR-09;
  IPv4-only scope → AR-10. The `/oauth/authorize` redirect (routes.py:715) targets the user's
  browser, not a server-side fetch — out of SSRF scope.
- **T-1-10 (`8498119`) — CLOSED.** Guards precede **both** submit mutations
  (disc.py:463 → write :469; :497 → write :503); the 400 returns before any `db.add`/`commit`,
  so status, `verified_by`, and edit history are untouched. `git show 8498119` test diff:
  the four rewritten tests re-seed `disc.status = "unverified"` with rationale comments and
  keep their original 200-path assertions intact — intent preserved, not weakened; new
  `TestSubmitStateMachineGuard` tests assert 400 + state/verified_by/edit-row immutability and
  the intact unverified→disputed flow. Contract consistency: `ovid-client/src/ovid/` contains
  **no** coupling to submit-time status flips (grep clean; client tests mock generic 409 only);
  `web/components/SubmitForm.tsx` handles errors generically. Cross-suite: web vitest **60
  passed**; ovid-client pytest **236 passed, 9 skipped**.
- **Full API suite:** `cd api && ../.venv/bin/python -m pytest -q` → **397 passed**
  (390 baseline + 7 new), matching the remediation note.

---

## Remediation 2026-11-30

The three OPEN findings were fixed in a quick batch on
`gsd/phase-04-sync-protocol-mirror-hardening`. Register rows and frontmatter
statuses are deliberately **not** flipped — the auditor re-verifies each fix
and closes its row. Full suite after all three: `cd api && ../.venv/bin/python
-m pytest -q` → **397 passed** (baseline 390 + 7 new).

### T-1-01 — rate limiter runtime fail-open — commit `02155a1`
- `api/app/rate_limit.py`: `Limiter(..., swallow_errors=True,
  in_memory_fallback_enabled=True)`; slowapi now flips to per-worker
  in-memory counters inheriting the configured limits on the first storage
  error and periodically probes for recovery; residual storage errors are
  logged and swallowed instead of 500ing. `limiter.logger` is re-pointed at
  the `app.rate_limit` logger so storage failures land in app logs. Both
  flags are required: with only `swallow_errors`, slowapi 0.1.9's wrapper
  still raises on the unset `request.state.view_rate_limit` after a
  swallowed check error.
- Tests (`api/tests/test_redis_fallback.py` →
  `TestRateLimiterRuntimeFallback`): config guard + dead-storage probe
  (storage raises on every hit) → endpoint serves 200s, in-memory fallback
  still enforces the limit (429s past it, production error body), never
  500, failure logged not raised.
- Residual: fallback counters are per-worker, so during an outage the
  effective limit is per-worker (same caveat AR-07 already logs for
  multi-worker deployment).

### T-1-07 — Mastodon DNS-rebinding TOCTOU — commit `2daafd2`
- `api/app/auth/mastodon.py`: `validate_mastodon_domain()` now returns
  `(domain, ip)` — the plan's "return the resolved IP so callers can pin
  it" (D-10/SEC-02). `get_or_register_client()` connects the registration
  POST to `https://{pinned_ip}/api/v1/apps` with `Host: domain` and
  `extensions={"sni_hostname": domain}` (httpx 0.28 → httpcore uses it for
  the TLS server name, so SNI **and** certificate hostname verification
  stay bound to the real domain — no SNI residual). `_BLOCKED_INSTANCES`
  pre-DNS check untouched. If a caller omits the pin the function
  re-validates internally rather than re-resolving unchecked.
- `api/app/auth/routes.py`: login passes the validated IP and stores it in
  the session (`mastodon_ip`); the callback's token exchange and
  account-verify calls connect to the pinned IP with the same Host/SNI
  pattern, closing the re-resolution window between login and callback.
- Tests (`api/tests/test_auth_mastodon.py` → `TestMastodonIPPinning`):
  registration URL host == pinned IP, Host + sni_hostname == domain,
  exactly one DNS resolution per flow; callback asserts both outbound calls
  target the session-pinned IP with zero re-resolution. Two
  `validate_mastodon_domain` return-shape tests updated for the tuple.
- Residuals: (1) sessions created before this deploy carry no
  `mastodon_ip`; their callbacks keep the old re-resolving behavior until
  the session expires (transitional). (2) Pinning covers the IPv4 answer
  from `socket.gethostbyname` — pre-existing IPv6 gap of the validator,
  unchanged by this fix.

### T-1-10 — submit-path state-machine bypass — commit `8498119`
- `api/app/routes/disc.py`: `submit_disc` calls
  `_validate_status_transition()` before **both** duplicate-submit
  mutations (auto-verify and auto-dispute), matching the verify endpoint.
  Chosen semantics per plan 01-02 register wording ("state machine enforced
  before status update") and behavior test 6 ("dispute path rejects
  verified→disputed with 400"): a conflicting submit against a `verified`
  disc returns **400 `invalid_status_transition`** — status untouched, no
  edit recorded; disputes arise only from non-terminal states and are
  settled by the existing resolve flow.
- Tests (`api/tests/test_disc_submit.py` → `TestSubmitStateMachineGuard`):
  verified + conflicting → 400, status stays verified, no disputed edit;
  verified + matching → 400, `verified_by` untouched, no verify edit;
  unverified + conflicting → 200 disputed (flow intact). Four existing
  tests (`test_submit_duplicate_fingerprint_conflicting_metadata`,
  `test_duplicate_matching_metadata_auto_verifies`,
  `test_duplicate_conflicting_metadata_disputes`,
  `test_submit_stores_conflict_data`) were asserting the bypass itself —
  they seeded a *verified* disc and expected 200 disputed/verified; they
  now re-seed `unverified` first, preserving their original intent (the
  legitimate auto-verify/auto-dispute paths).
- API contract note: duplicate submissions against an already-verified
  disc now return 400 `invalid_status_transition` instead of 200 — same
  behavior the verify endpoint already exhibits for terminal-state
  transitions.
