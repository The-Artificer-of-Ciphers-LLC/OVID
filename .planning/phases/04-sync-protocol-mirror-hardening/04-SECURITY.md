---
phase: "04"
slug: "sync-protocol-mirror-hardening"
audited: "2026-11-30"
status: clean
threats_total: 22
threats_closed: 17
threats_open: 0
threats_accepted: 2
threats_deferred_owner: 3
asvs_level: 1
block_on: high
register_authored_at_plan_time: true
mode: register-verification
created: "2026-11-30"
---

# Phase 04 — Security

> Per-phase security contract: threat register, accepted risks, and audit trail.
> Register VERIFICATION mode: the FULL STRIDE register (T-04-01…T-04-21 + T-04-SC)
> was authored at plan time across the eight 04-0x PLAN `<threat_model>` blocks;
> this audit verifies each declared mitigation in the implemented code.
> Evidence re-verified against HEAD of `gsd/phase-04-sync-protocol-mirror-hardening`
> with the full api suite green (390 passed).

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| canonical DB → snapshot .gz file | Untrusted-at-rest artifact downloaded by mirrors over the internet | CC0 disc data + SHA-256 digest |
| canonical API response → mirror | Mirror trusts url/sha256 fields from /v1/sync/snapshot | URL, digest, counts, seq |
| snapshot NDJSON / diff feed → mirror DB | Feed content drives ORM writes and deletes on the mirror | disc/title/track/chapter/set/release records |
| dump job → snapshots root / db container / healthchecks.io | Published artifacts; pg_dump inside prod db container; bearer ping URLs | public CC0 files; DB credentials; monitoring secrets |
| internet → redshirt TLS edge → Caddy origin | Public unauthenticated static downloads | snapshot .gz / .dump / .sha256 |
| host crontab / .env on holodeck | Prod DB credentials + bearer ping URLs at rest on the host | secrets |
| GitHub Actions runners → prod DB | Retired workflow held a live prod DATABASE_URL on third-party infrastructure | DB credential (historical) |
| spec document → third-party mirror implementers | Consumers build against the spec text | protocol contract |

---

## Threat Register

Statuses: closed · open · accepted (documented below) · deferred-owner (closure is an owner-side UAT gap, logged below). Severity/block_on per config (default high): no OPEN threats remain at any severity, so `threats_open: 0`.

| Threat ID | Category | Component | Severity | Disposition | Status | Evidence (file:line / artifact) |
|-----------|----------|-----------|----------|-------------|--------|--------------------------------|
| T-04-01 | Tampering | snapshot .gz consumed by bootstrap | high | mitigate | **closed** | Hash over COMPRESSED bytes on BOTH sides. Producer: `api/scripts/dump_cc0.py:121-130` (`_hash_file` opens the finished `.gz` `"rb"`), called at `:315-317` only after `gzip.open` closes — digest is of the wire bytes. Consumer gate 1: `api/scripts/sync.py:872-879` hashes the downloaded file raw and compares to the **API-authoritative** `sha256` (not the sidecar); download uses `iter_raw()` (`:789`) bypassing content decoding so on-disk bytes == wire bytes. Locked by `test_bootstrap_gate1_hash_mismatch` + `test_hash_of_file_matches_sidecar_and_sync_state`. |
| T-04-02 | Tampering | `url` field of /v1/sync/snapshot | medium | mitigate | **closed** | http(s)-scheme allow-list BEFORE any download: `api/scripts/sync.py:835-840` (`scheme not in ("http","https")` → SystemExit 2). Fixed temp filename `snapshot.ndjson.gz` (`:651`) inside a dedicated tempfile dir (`:824-826`) — path never derived from the URL (no traversal, no `file://` exfil). `test_bootstrap_rejects_non_http_url_scheme` passes. |
| T-04-03 | Tampering | NDJSON lines imported by bootstrap | medium | mitigate | **closed** | Header record mandatory and precedes body (`api/scripts/sync.py:891-895`); `protocol_version != 1` refuses with rollback (`:915-921`); import runs in ONE transaction — any malformed line → `db.rollback()` to empty + non-zero exit (`:887-907`, `:909-912`, `:933`); all writes go through the parameterized ORM path `apply_diff` (`:449-542`). Gate tests green (`tests/test_bootstrap.py`, 12 passed). |
| T-04-04 | Information Disclosure | `.github/workflows/cc0-dump.yml` holding `secrets.DATABASE_URL` | high | mitigate | **deferred-owner** (Gap 4) | File deletion SHIPPED: commit `0a0166e`, absent on disk and in HEAD; remaining workflows (`ci/docs/release.yml`) contain no `DATABASE_URL` (only per-run scoped `GITHUB_TOKEN`). The credential ROTATION + GitHub secret deletion is owner-side — file deletion ≠ un-exposure. Tracked: `04-HUMAN-UAT.md` § Gaps item 4. |
| T-04-05 | Denial of Service | /v1/sync/* routes incl. new head COUNT queries | medium | mitigate | **closed** | `@limiter.limit(_dynamic_limit)` retained on all three routes: `api/app/routes/sync.py:46` (head), `:102` (diff), `:177` (snapshot). Head counts are three indexed COUNT scans (`:61-82`), accepted at beta scale per research A2. |
| T-04-06 | Tampering | monthly pg_dump artifact | medium | mitigate | **closed** | `.sha256` sidecar over the FINISHED dump bytes: `api/scripts/dump_cc0.py:503` (`_write_sidecar(dump_path)` after `run_pg_dump` completes; partial file removed on failure at `:200-202`); weekly sidecar `:317`. `test_monthly_mode_produces_four_artifacts` green. |
| T-04-07 | Information Disclosure | `deploy/run_dump.sh` environment | medium | mitigate | **closed** | `deploy/run_dump.sh:25-30` sources the gitignored `.env` with `set -a`/`set +a`, never echoes it; the only `echo` (`:48`) logs mode/paths, no credential values. `dump_cc0._ping` (`api/scripts/dump_cc0.py:148-161`) logs the env var NAME only; locked by `test_dump_cc0.py:314-322` (caplog asserts name present, URL absent). |
| T-04-08 | Denial of Service | `--retain` prune deleting wrong files | medium | mitigate | **closed** | Deletes ONLY exact dated patterns `^ovid-snapshot-(\d{8})\.ndjson\.gz$` / `^ovid-pgdump-(\d{6})\.dump$` (`api/scripts/dump_cc0.py:105-106`) plus their `.sha256` sidecars, inside the root walk (`:421-448`); `latest` symlink untouched; `--dry-run` (`:446`, CLI `:564-567`). `test_retention_keeps_counts` green. |
| T-04-09 | Tampering | torn snapshot (rows change mid-dump) | high | mitigate | **closed** | Single REPEATABLE READ session (`api/scripts/dump_cc0.py:217-224`) spans ALL keyset batches (`:295-308`). Six `sync_state` keys upserted with ONE commit (`:334-349`) only AFTER file+sidecar fully written and hashed — weekly: `:379-380`; monthly order artifacts→keys→symlink→ping (`:487-513`) with pg_dump failure aborting BEFORE the key write (`:497-502`, `test_monthly_pgdump_failure_aborts_before_key_write`). |
| T-04-10 | Tampering | replayed/out-of-order feed records | medium | mitigate | **closed** | Monotonic guard `api/scripts/sync.py:459-468`: `seq_num <= prev_seq` → warn `sync_out_of_order` with seq+fingerprint, drop-and-continue; batch finishes, cursor advances via `max()` (`:489-490`, `:539-540`); daemon only copies feed seqs. `test_out_of_order_record_dropped` + `test_duplicate_seq_dropped` green. |
| T-04-11 | Tampering | feed data → SQL on the mirror | high | mitigate | **closed** | All writes SQLAlchemy ORM/parameterized (`api/scripts/sync.py:294-446`); nested `disc_set` id parsed to typed `uuid.UUID` with unparseable ids rejected in Python (`:341-346`); raw `disc_set_id` deliberately absent from `_upsert_disc` scalar_fields and never assigned from the wire (`:501-514`). 5 disc_set tests + FK-order spy green. |
| T-04-12 | Repudiation | protocol downgrade / mismatched consumer | low | mitigate | **closed** | `sync_once` refuses head advertising `protocol_version != 1` before any diff request (`api/scripts/sync.py:581-590`); missing field treated as pre-v1-compatible (tested); bootstrap refuses a mismatched header (`:915-921`). |
| T-04-13 | Tampering | snapshot replaced mid-download | medium | mitigate | **closed** | If-Range guard: HEAD validator change vs stored → partial discarded, restart from zero (`api/scripts/sync.py:744-750`); `If-Range` sent only with a nonzero offset (`:758-761`); 200-with-offset never stitched — `"wb"` restart (`:780-790`); post-download gate 1 SHA-256 is the ultimate validator (`:870-879`), including the 416 path (`:772-777`). The 04-04 Rule-1 deviation (HEAD refresh must not overwrite the guard) is present in code at `:744-753`. `TestResumeDownload` (206-append / 200-restart / If-Range-swap) green. |
| T-04-14 | Information Disclosure | healthcheck ping URLs (bearer secrets) | low | mitigate | **closed** | Env-only, never committed (tracked files contain only `hc-ping.com/<uuid>` placeholders, `.env.example:97-104`, marked "BEARER SECRETS" at `:91-93`); `_ping` logs the env var NAME only, never the URL (`api/scripts/sync.py:171-184`). |
| T-04-15 | Tampering | silent mirror divergence | high | mitigate | **closed** | Parity vs canonical `head.counts` with K=3 streak (`api/scripts/sync.py:194`, `:230-276`); on freeze: `frozen_reason` persisted + fail ping (`:262-273`); freeze gate at the TOP of `sync_once` refuses ALL diff application at last known-good (`:563-570`); only operator `--unfreeze` clears it (`:279-287`, CLI `:1070-1080`). 4 parity/freeze tests green. |
| T-04-16 | Spoofing | install-uuid in User-Agent | low | accept | **accepted** (documented) | Opaque `uuid4` with zero auth meaning, stored in the mirror's own DB (`api/scripts/sync.py:144-157`); log-correlation label only. See Accepted Risks Log. |
| T-04-17 | Information Disclosure | snapshots root over-serving unintended files | medium | mitigate | **closed** | Read-only bind of a dedicated directory (`docker-compose.yml:83` `./snapshots:/srv/snapshots:ro`); Caddy `file_server` without `browse` — directory never listed; static file serving only, no exec (`deploy/Caddyfile:26-39`); prod publishes `8101:80` only (`docker-compose.prod.yml:81-82`); dump/retention are the only writers. |
| T-04-18 | Tampering | TLS chain misconfiguration (ACME behind proxied edge never issues) | medium | mitigate | **deferred-owner** (Gap 1) | Code side shipped: `auto_https off` + explicit `http://` site address as primary per owner decision 2 (`deploy/Caddyfile:22-26`); documented fallback branch (`docs/deployment.md:281`); vhost pair + SAN-extension command (`docs/nginx-oviddb-vhosts.conf:89-137, 97-99`). The LIVE chain proof (edge deploy + external curl 200/206) is owner-side: `04-HUMAN-UAT.md` § Gaps item 1. |
| T-04-19 | Denial of Service | unbounded static downloads | low | accept | **accepted** (documented) | Single-digit-MB files, handful of mirrors/day, Cloudflare caching in front; Caddy static serving is efficient. See Accepted Risks Log. |
| T-04-20 | Tampering | spec/implementation drift | medium | mitigate | **closed** | `docs/sync-spec.md` present (27,481 bytes), "Status: v1 normative (Phase 4)", RFC-2119 header, supersession callout over tech-spec §12; field-by-field cross-check against `api/app/schemas.py` recorded in `04-06-SUMMARY.md` Threat Register Results. |
| T-04-21 | Information Disclosure | prod DATABASE_URL + healthcheck URLs in host .env/crontab | medium | mitigate | **deferred-owner** (Gaps 2–3) | Repo-side hygiene verified: `deploy/run_dump.sh:25-30` sources the gitignored `.env` unechoed; no secret values in any tracked file or log statement; legacy GitHub-runner credential retired (T-04-04). Host-side `.env` permissions, crontab install, and healthchecks.io check creation are owner actions: `04-HUMAN-UAT.md` § Gaps items 2–3. |
| T-04-SC | Tampering | dependency installs / image provenance | high | mitigate | **closed** | Zero package-manifest changes across the entire Phase 4 commit range: `git diff 6413633^..HEAD` over `api/requirements.txt`, `ovid-client/pyproject.toml`, `web/package.json` → empty. (The +2 lines in `requirements.txt` vs `main` — `redis`, `cryptography` — landed in Phase 01 commit `15738e5`, outside this phase.) Only new external artifact is the official Docker Hub library image `caddy:2` (`docker-compose.yml:80`), Approved in the 04-RESEARCH Package Legitimacy Audit. |

**Totals:** 22 threats — 17 closed · 2 accepted · 3 deferred-owner · 0 open. `threats_open: 0`.

---

## Deferred-Owner Log (closure = 04-HUMAN-UAT.md § Gaps)

These items' file/config side shipped and is verified above; the remaining closure step is owner-side infrastructure work. Must be performed before v0.3.0 GA.

| Threat | UAT Gap | Owner action required |
|--------|---------|----------------------|
| T-04-18 | Gap 1 (edge cutover) | redshirt nginx vhost pair + certbot SAN extension + `up -d snapshots` + external `curl` 200/206 on `https://snapshots.oviddb.org` (fallback branch: `docs/deployment.md` §8). Closes SYNC-07. |
| T-04-21 | Gaps 2–3 | holodeck crontab install + host `.env` with ping URLs + healthchecks.io checks + first real monthly dump (Gap 2); live bootstrap rehearsal through the real edge (Gap 3). |
| T-04-04 | Gap 4 | ROTATE the prod `DATABASE_URL` the retired `cc0-dump.yml` consumed + delete the GitHub repository secret. File deletion (`0a0166e`) does not un-expose the value. |

---

## Accepted Risks Log

| Risk ID | Threat Ref | Rationale | Accepted By | Date |
|---------|------------|-----------|-------------|------|
| AR-04-A | T-04-16 | `install_uuid` in the D-23 User-Agent is an opaque random UUID with zero auth meaning, stored in the mirror's own DB — no cross-tenant value; a visibility/correlation convention only. | Plan 04-04 register (disposition: accept, D-23) | 2026-11-30 |
| AR-04-B | T-04-19 | Unbounded static downloads of single-digit-MB CC0 files behind Cloudflare caching, handful of mirrors/day; Door exposure judged immaterial at beta scale. | Plan 04-05 register (disposition: accept, D-06 rationale) | 2026-11-30 |

*Accepted risks do not resurface in future audit runs.*

---

## Contract Notes (verified as designed, not threats)

- **Nested `disc_set` one-way contract:** the mirror applies the nested `disc_set` payload by canonical UUID; a legacy bare-`disc_set_id` record without payload is skipped with a warning and never FK-violates (`api/scripts/sync.py:501-514`). Membership edits flow canonical→mirror only.
- **Null-seq exclusion:** discs with `seq_num IS NULL` are excluded from snapshots (the v1 record shape requires an int seq and the diff feed never emits them) — logged loudly twice, never silent (`api/scripts/dump_cc0.py:258-268`); formalized in `docs/sync-spec.md` §5; accepted by verifier as sound.

---

## Unregistered Flags

- **Docker socket visibility for monthly `pg_dump`** (`deploy/run_dump.sh:44-47`, wiring deferred to 04-07): mounting the host docker socket into the one-shot api container is container-escape-equivalent privilege and has no threat ID in the register. Already surfaced in `04-VERIFICATION.md` deferred item 2 as a placement decision ("move the exec host-side at this checkpoint"). Logged informational (non-blocking) — see Residual Recommendations #1.

No other SUMMARY.md `## Threat Flags` entries exist for this phase; the 04-04 Rule-1 threat-hardening deviation maps to T-04-13 (informational, verified in code).

---

## Residual Recommendations (non-blocking)

1. **Gap 2 placement decision:** prefer running the monthly `docker compose exec -T db pg_dump` from the HOST crontab (as two steps) over mounting the docker socket into the api container; if the socket mount is kept, restrict it to the one-shot dump run, never the long-lived api service.
2. **Cosmetic:** `bootstrap` compares `protocol_version != 1` literally (`api/scripts/sync.py:915`) while `SUPPORTED_PROTOCOL_VERSION` (= 1) exists and is used in `sync_once:582` — adopt the constant for consistency (already noted by the verifier).
3. **Close the four UAT gaps before v0.3.0 GA** — until then SYNC-07 stays unchecked and T-04-04/18/21 remain deferred-owner (not closed).

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-11-30 | 22 | 17 (+2 accepted, 3 deferred-owner) | 0 | the agent (gsd-security-auditor persona, subagent dispatch) |

---

## Sign-Off

- [x] All 22 threats have a disposition (mitigate / accept) and a verdict (closed / accepted / deferred-owner)
- [x] Accepted risks documented in Accepted Risks Log
- [x] `threats_open: 0` confirmed (no OPEN threats at any severity; deferred-owner items logged against 04-HUMAN-UAT.md Gaps 1–4)
- [x] Full api suite green at audit time: 390 passed (`cd api && ../.venv/bin/python -m pytest -q`)
- [ ] Owner: close UAT Gaps 1–4 (rotations/edge/crontab/rehearsal) before v0.3.0 GA
