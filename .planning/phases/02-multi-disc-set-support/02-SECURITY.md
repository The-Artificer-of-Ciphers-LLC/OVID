---
phase: 02-multi-disc-set-support
audited: 2026-11-30
mode: retroactive (debt payment — no 02-SECURITY.md existed at execution time)
register_authored_at_plan_time: true
threats_total: 11
threats_closed: 11
threats_open: 0
asvs_level: 1 (default — no workflow.security_asvs_level override configured)
block_on: high (default)
status: secured
tests_at_audit: "390 passed, 0 failed (cd api && ../.venv/bin/python -m pytest -q)"
---

# Phase 02: Multi-Disc Set Support — Security Audit

**Audited:** 2026-11-30 · **Auditor:** gsd-security-auditor (retroactive-STRIDE verification)
**Branch:** `gsd/phase-04-sync-protocol-mirror-hardening` (phase 2 code verified as present on branch)
**Mode:** Retroactive audit paying security-documentation debt — threat registers existed in all three plans (`register_authored_at_plan_time: true`), but no SECURITY.md was ever written. All dispositions verified against current code, not artifacts.

## Method

- Registers extracted from `<threat_model>` blocks in 02-01-PLAN.md (T-02-01…T-02-06), 02-02-PLAN.md (T-02-07…T-02-09), 02-03-PLAN.md (T-02-10…T-02-11).
- Register has no Severity column (legacy format); severities below were assigned by the auditor at impact × likelihood. Fail-closed rules for open threats were not triggered — no threats are open.
- No SUMMARY.md file contains a `## Threat Flags` section → no executor-detected new attack surface to incorporate; zero `unregistered_flag` findings.
- Per-agent stance: every mitigation verified by reading current implementation code (boundary placement checked, i.e. L2-style depth applied despite L1 default).
- Adjacent-regression sweep per phase focus: FK integrity on set joins, unauthenticated exposure, write-path auth, input validation on join payloads, mirror-mode write blocking.

## Threat Register — Verdicts

| Threat ID | Category | Component | Severity | Disposition | Status | Evidence (current code) |
|-----------|----------|-----------|----------|-------------|--------|-------------------------|
| T-02-01 | Tampering | POST /v1/set | high | mitigate | CLOSED | Pydantic `DiscSetCreate`: release_id `min_length=1`, total_discs `ge=1` (api/app/schemas.py:342-345). UUID parse + 422 on bad format (api/app/routes/set.py:80-83); release-exists DB check + 404 (set.py:85-87). Auth at route boundary via `Depends(get_current_user)` (set.py:73). Covered by `test_create_set_no_auth` 401 test (api/tests/test_disc_sets.py:31). |
| T-02-02 | Tampering | POST /v1/disc disc_set_id | high | mitigate | CLOSED | UUID validation + 422 (api/app/routes/disc.py:600-604); set-exists check + 404 (disc.py:605-608); `disc_number > total_discs` → 422 (disc.py:609-615); `IntegrityError` → rollback + 409 (disc.py:617-625). DB-level `UniqueConstraint("disc_set_id","disc_number", name="uq_disc_set_disc_number")` (api/app/models.py:119); migration api/alembic/versions/900000000004_add_disc_set_number_unique.py:22-25, chain intact (900000000002 → 900000000003 → 900000000004 → 900000000005, single linear head). Tests: `test_disc_number_exceeds_total_returns_422` (test_disc_submit.py:302), `test_duplicate_disc_number_returns_409` (:317), `test_nonexistent_set_returns_404` (:344). |
| T-02-03 | Information Disclosure | GET /v1/set/{id} | low | accept | CLOSED (accepted, documented below) | Public read is the project contract ("Read endpoints unauthenticated" — CLAUDE.md constraints). No PII in `DiscSet` (api/app/models.py:276-298: id, release_id, edition_name, total_discs, created_at, seq_num only). |
| T-02-04 | Denial of Service | POST /v1/set spam | medium | mitigate | CLOSED | `@limiter.limit(_dynamic_limit)` on POST /v1/set (api/app/routes/set.py:69; `_dynamic_limit` defined api/app/rate_limit.py:60) and on both GET set routes (set.py:118, 162). Write requires auth (set.py:73), so anonymous spam is bounded by the unauthenticated tier. Orphan-set persistence is a documented design decision (D-09). |
| T-02-05 | Tampering | GET /v1/set?q= injection | high | mitigate | CLOSED | Search uses SQLAlchemy ORM `.filter(Release.title.ilike(...) \| DiscSet.edition_name.ilike(...))` (api/app/routes/set.py:177-183) — the `f"%{q}%"` builds a LIKE *pattern value* that is bound as a query parameter, not SQL text. No `text()` / raw SQL anywhere in set.py (full-file read). PostgreSQL `LIKE` wildcards inside user input affect match breadth only, not query structure. |
| T-02-06 | Denial of Service | disc_number squatting | low | accept | CLOSED (accepted, documented below) | First-come-first-served per D-08; auth required for the write path plus rate limiting (see T-02-04); dispute workflow exists (POST /v1/disc/{fingerprint}/resolve, api/app/routes/disc.py:292-299). |
| T-02-07 | Tampering | SetSearchInput query | low | accept | CLOSED (accepted, documented below) | Server-side handling is the parameterized path verified under T-02-05. Client debounce 300 ms confirmed (web/components/SetSearchInput.tsx:47-57). Acceptance covers client-side behavior only; the authoritative boundary is the server. |
| T-02-08 | Spoofing | SubmitForm disc_set_id | medium | mitigate | CLOSED | Client-supplied `disc_set_id` is fully re-validated server-side — the Plan 01 path verified under T-02-02 (api/app/routes/disc.py:599-625: format, existence, cardinality, uniqueness). The client passing "the ID from search results" is not relied upon; a forged ID hits the same 404/422/409 checks. |
| T-02-09 | Information Disclosure | SiblingDiscs | low | accept | CLOSED (accepted, documented below) | `SiblingDiscSummary` exposes fingerprint, disc_number, format, main_title, duration_secs, track_count (api/app/schemas.py:326-332) — all already public via GET /v1/disc/{fp} per the API contract. No PII fields. |
| T-02-10 | Tampering | OVIDClient.create_set | medium | mitigate | CLOSED | Bearer token sent when present (ovid-client/src/ovid/client.py:112-114); server independently enforces auth + Pydantic + release existence (see T-02-01 evidence) — client-side auth is convenience, not the control. Error path raises via `_raise_for_status` (client.py:124-125). Header presence covered in ovid-client/tests/test_client_sets.py. |
| T-02-11 | Spoofing | CLI set selection | low | accept | CLOSED (accepted, documented below) | Selection happens locally in the user's terminal from results the API returned (ovid-client/src/ovid/cli.py wizard); any selected ID is re-validated server-side (T-02-02 path). No remote spoofing vector identified. |

**Totals:** 11/11 CLOSED (6 mitigations verified in code, 5 accepted risks documented below). **threats_open: 0.**

## Accepted Risk Log

| Threat ID | Risk | Rationale | Review trigger |
|-----------|------|-----------|----------------|
| T-02-03 | Set metadata (edition name, total_discs, member fingerprints) readable unauthenticated | By design: project contract states read endpoints are unauthenticated; set records contain no PII. | If user-attributed data is ever added to set records. |
| T-02-06 | A registered user can claim disc_number slots in a set ahead of another contributor | Auth + dynamic rate limiting bound bulk squatting; existing dispute/resolve workflow (disc.py:292) provides redress; D-08 chose first-come-first-served deliberately. | If squatting appears in practice (moderation load). |
| T-02-07 | Client-side set-search query is only debounced, not throttled | Server-side rate limiter (set.py:162) and parameterized queries are the actual controls; a hostile client bypassing the UI hits them anyway. | If public search load becomes a problem. |
| T-02-09 | Sibling disc summaries (fingerprints, titles, durations) rendered publicly | Same data is already returned by the public disc-lookup endpoint; component adds no new exposure and displays no PII. | If lookup responses ever gain non-public fields. |
| T-02-11 | CLI trust in locally displayed set choices (user could pick wrong/edited entry) | Local machine is the user's trust domain; every submitted ID is re-validated server-side. | None anticipated. |

## Phase-2 Focus Areas — Adjacent Regression Sweep

- **FK / integrity on set joins:** `discs.disc_set_id` → `disc_sets.id` FK (models.py:89-91); `disc_sets.release_id` → `releases.id` FK, NOT NULL (models.py:282-283). Both failure paths in the submit flow roll back the whole transaction before responding (disc.py:603, 607, 610, 620) — no partial join is persisted on rejection.
- **No unauthenticated write path leaked:** the only mutating routes in set.py is POST /v1/set (auth: set.py:73). All POST routes in disc.py carry `Depends(get_current_user)` (disc.py:299, 382, 439, 685). GET routes are public by contract.
- **Mirror-mode write blocking:** `MirrorModeMiddleware` rejects POST/PUT/DELETE/PATCH with 405 (api/app/middleware.py:14, 40-47), wired when `OVID_MODE=mirror` (api/main.py:72-73) — covers POST /v1/set and POST /v1/disc on mirrors.
- **Input validation on join payloads:** covered by T-02-01 / T-02-02 evidence; implicit-creation branch (disc.py:626-636) uses the server-side `release.id` from the same transaction, so no client-controlled FK enters via that path.
- **Test suite:** 390 passed / 0 failed at audit time (2026-11-30).

## Residual Recommendations (non-blocking, no threat-register impact)

1. **Unbounded `total_discs` / `edition_name` at the API edge:** `DiscSetCreate.total_discs` has `ge=1` but no upper bound; the column is `SmallInteger` (models.py:286), so a value > 32767 will surface as a Postgres range error → 500 instead of a clean 422. Likewise `edition_name` has no `max_length` against the `String(200)` column (models.py:285). Recommend `Field(ge=1, le=100)` and `max_length=200`.
2. **Implicit set creation has no dedupe:** repeated `total_discs > 1` submissions of the same pressing mint fresh sets each time (disc.py:626-636). Documented as acceptable (D-09), but set sprawl will degrade search relevance; consider a uniqueness check on (release_id, edition_name, total_discs) or a "match existing set" prompt later.
3. **Search cost:** `q` has no length cap and the `ilike '%…%'` on `Release.title`/`edition_name` is unindexed; `page` has no upper bound (deep-offset scans). Fine at current scale — revisit with mirror traffic (Phase 4 territory).

## Audit Trail

| Date | Mode | Threats found | Closed | Open | Result |
|------|------|---------------|--------|------|--------|
| 2026-11-30 | retroactive (debt payment) | 11 | 11 | 0 | SECURED — threats_open: 0 |
