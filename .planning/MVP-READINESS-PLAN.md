# OVID Unified MVP Readiness & Quantum-Resistant Security Plan (v0.3.0 Public Launch)

**Created:** 2026-12-07
**Baseline Branch:** `main` (`5e2ad84`)
**Target Milestone:** `v0.3.0` — Beta to Public Launch on `oviddb.org`

## Locked Decisions

| ID | Decision | Choice |
|---|---|---|
| **D1** | `SEC-01` Auth Flow vs. Phase 5 `05-04` | **Option A:** Re-land one-time auth-code exchange (`POST /v1/auth/exchange`) + `HttpOnly` cookies (web) and code exchange (CLI `ovid login`) in **Phase 4.1** before `05-04`. |
| **D2** | `PERF-01` Load-Testing Tool | **Option A:** Keep and extend **Locust** (`loadtest/locustfile.py` + `.github/workflows/loadtest.yml`) with smoke/load/stress scenarios; amend `PERF-01`. |
| **D3** | PyPI `ovid-client 0.3.0` Publish Gate | **Option A:** Hold `ovid-client-v0.3.0` tag (`hold-for-uat`) until after manual macOS/Linux drive UAT and >=2-drive real-disc BD/UHD determinism check (`docs/contributing.md`). |
| **D4** | Quantum-Resistant Security Scope | **Option A:** Implement **Tier 1** (Immediate HNDL & Symmetric Hardening + `ADR-0002` + `docs/post-quantum-security.md` + `scripts/verify-pqc-tls.sh`) in Phases 4.1 & 7; schedule **Tier 2** (WireGuard 256-bit PSK redshirt↔holodeck + ML-DSA-87 snapshot/release signing) for v0.3.1/v0.4.0. |

## PR Delivery Sequence

1. **PR 1 (`docs/mvp-qrp-plan` → `main`):** Unified MVP + QRP plan, `ADR-0002`, `docs/post-quantum-security.md`, reconciled `.planning/` docs.
2. **PR 2 (`feat/phase-4.1-security-pqc` → `docs/mvp-qrp-plan`):** Phase 4.1 — dropped Phase 1 security/bug fixes (`SEC-01`, `SEC-03`, `SEC-04`, `SEC-06`/`G-07-3`, `BUG-01`, `BUG-03`, `BUG-05`, `WR-01`, `G-07-4`, `WR-04`), `starlette<1.0` pin, Tier-1 PQC (`python:3.12-slim-trixie`, `caddy:2.10-alpine`, `HS384`, `AES-256-GCM`, `deploy/backup_db.sh`, `scripts/verify-pqc-tls.sh`, `docs/nginx-oviddb-vhosts.conf`), and `docker-compose.prod.yml` fixes.
3. **PR 3 (`feat/phase-5-cli-scanner` → `feat/phase-4.1-security-pqc`):** Phase 5 Waves 1–5 (`05-01`..`05-06`) + `G-07-2` additive `titles` in `disc_structure.py`, `client.py` HTTP `200|201`, `05-04` code-exchange `ovid login`, updated `release.yml` (holding `05-07` tag push).
4. **PR 4 (`feat/phase-6-web-ui` → `feat/phase-5-cli-scanner`):** Phase 6 — missing API endpoints (`GET /v1/search` disc links, `PATCH /v1/disc/{fp}`, `POST /v1/disc/{fp}/dispute`, `PATCH /v1/set/{id}`, `EditHistory` usernames) + Web UI completeness (multi-provider login, clickable `DiscCard`, fingerprint/UPC lookup, `SubmitForm` fixes, disc edit, dispute flag, `/sets` & `/set/[id]`).
5. **PR 5 (`docs/phase-7-docs-arm` → `feat/phase-6-web-ui`):** Phase 7 — missing docs (`moderation.md`, `dump-format.md`, `governance.md`, `data-license.md`, `web-guide.md`, `submitting-discs.md`, `CODE_OF_CONDUCT.md`, `CONTRIBUTING.md`, `.env.production.example`), drift cleanup across existing docs, and ARM hardening (`ARM-02` `entrypoint_wrapper.sh` wheel/signature contract).
6. **PR 6 (`feat/phase-8-loadtest` → `docs/phase-7-docs-arm`):** Phase 8 prep — Locust smoke/load/stress profiles (`PERF-01`), `docs/release-checklist.md` (`PERF-03`), and launch announcement drafts (`LAUNCH-02`).

## Human-Only Operational Launch Checklist (Post-PR Merge)

- [ ] **Phase 4 / 4.1 Live Ops (`holodeck` + `redshirt`):**
  - Rotate `DATABASE_URL` password & delete GitHub Actions secret from retired `cc0-dump.yml` (`T-04-04`).
  - Upgrade `redshirt` nginx to OpenSSL 3.5+, deploy updated `docs/nginx-oviddb-vhosts.conf`, re-issue ECDSA P-384 SAN cert including `snapshots.oviddb.org` (and staging SAN), start `snapshots` Caddy service (`SYNC-07`), and run `./scripts/verify-pqc-tls.sh`.
  - Install weekly/monthly `deploy/run_dump.sh` cron, `deploy/backup_db.sh` (`age -r age1pq1...`) daily cron, and Healthchecks.io monitors.
  - Run live Postgres `python scripts/sync.py --bootstrap` rehearsal on a fresh scratch DB (`04-HUMAN-UAT.md` Gap 3).
  - Confirm `python scripts/promote_dvdread1.py` has run on canonical DB (`ADR-0001`).
  - Run live browser OAuth UAT (GitHub, Google, Apple, Mastodon + link/unlink/merge + light/dark WCAG AA a11y pass).
- [ ] **Phase 5 Hardware UAT & PyPI Publish (`05-07`, D3=A):**
  - Run macOS/Linux optical drive scan UAT + `ovid-client/tests/test_bd_real_disc.py -m real_disc` across >=2 drives.
  - Push `ovid-client-v0.3.0` tag and verify PyPI + GitHub Release.
- [ ] **Phase 8 Apex Cutover, Seeding & Launch:**
  - Cut over `oviddb.org` / `www.oviddb.org` / `api.oviddb.org` with `Full (strict)` TLS and verify `oviddb.com` / `oviddb.net` redirects (`OPS-03`).
  - Run Locust 100-user load profile against prod-equivalent `gunicorn -w 4` + Redis + Postgres (`PERF-02`, p95 <= 500ms).
  - Seed >=500 real disc entries (`LAUNCH-01`), open upstream ARM PR (`ARM-01`), tag `v0.3.0`, and post announcements (`LAUNCH-03`).
