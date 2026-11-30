---
phase: 04-sync-protocol-mirror-hardening
verified: 2026-11-30T17:02:58Z
status: passed
score: 4/4 must-haves verified (code side; live-publication clauses dispositioned in 04-HUMAN-UAT.md — owner approval on record 2026-11-30, close-with-deferred-UAT; 4 live steps tracked as UAT Gaps)
covered_files:
  - ".env.example"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-01-PLAN.md"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-01-SUMMARY.md"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-02-PLAN.md"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-02-SUMMARY.md"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-03-PLAN.md"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-03-SUMMARY.md"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-04-PLAN.md"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-04-SUMMARY.md"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-05-PLAN.md"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-05-SUMMARY.md"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-06-PLAN.md"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-06-SUMMARY.md"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-07-PLAN.md"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-07-SUMMARY.md"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-08-PLAN.md"
  - ".planning/phases/04-sync-protocol-mirror-hardening/04-08-SUMMARY.md"
  - "api/app/routes/sync.py"
  - "api/app/schemas.py"
  - "api/app/sync.py"
  - "api/scripts/dump_cc0.py"
  - "api/scripts/sync.py"
  - "api/tests/test_bootstrap.py"
  - "api/tests/test_dump_cc0.py"
  - "api/tests/test_sync.py"
  - "api/tests/test_sync_daemon.py"
  - "deploy/Caddyfile"
  - "deploy/run_dump.sh"
  - "docker-compose.prod.yml"
  - "docker-compose.yml"
  - "docs/contributing.md"
  - "docs/deployment.md"
  - "docs/index.md"
  - "docs/nginx-oviddb-vhosts.conf"
  - "docs/self-hosting.md"
  - "docs/sync-spec.md"
covered_digest: "v4:sha256:c5ec2451c0384fd862fcb858ad73b41d29e3748dff88988faa016beed6bd61c8"
covered_digest_note: "Re-issued 2026-11-30T17:02:58Z on v0.3.0-port (post-port digest refresh, DIVERGENCE procedure step 4). Prior digest 2416ffeb… computed on the develop tree. Drift sources (7 covered files whose post-port content legitimately differs from develop — main-side content merged in): .env.example, api/app/schemas.py, docker-compose.yml, docker-compose.prod.yml, docs/contributing.md, docs/deployment.md, docs/self-hosting.md. All core verified artifacts (routes/sync.py, app/sync.py, scripts, all sync/dump/bootstrap/daemon tests, deploy/, docs/sync-spec.md) are byte-identical to the verified develop state. Full api suite re-run on the port HEAD: 519 passed, 0 failed. Verdicts unchanged."
behavior_unverified: 0
overrides_applied: 0
human_verification:
  - test: "04-05/T3 edge checkpoint — on redshirt deploy the snapshots.oviddb.org vhost pair (docs/nginx-oviddb-vhosts.conf) + certbot SAN extension; on holodeck `up -d snapshots`; from OUTSIDE the network: `curl -fsSI https://snapshots.oviddb.org/latest` and `curl -fsS -r 0-99 https://snapshots.oviddb.org/<dated-file>`"
    expected: "HEAD /latest → 200 with valid TLS; Range request → 206 (also run the deferred `caddy validate` inside caddy:2 and `docker compose … config --quiet` here)"
    why_human: "DNS/edge topology, TLS issuance, and live curl proofs are outside the repo and this machine (no holodeck/redshirt access, docker daemon down locally)"
  - test: "04-07/T1 — create healthchecks.io checks (weekly dump + hourly sync), put URLs in holodeck .env, install the crontab lines from deploy/run_dump.sh, run `deploy/run_dump.sh monthly` once"
    expected: "Dated .ndjson.gz + .dump + both .sha256 sidecars + latest symlink land under the snapshots root; dump check turns green; /v1/sync/snapshot shows fresh generated_at; /v1/sync/head shows protocol_version 1 with counts; daemon success ping arrives with ovid-sync-daemon UA in canonical logs"
    why_human: "Host crontab, hosted dead-man checks, and prod DB access are owner-side; the subprocess/container paths (docker compose exec -T db pg_dump) are deliberately mocked in tests"
  - test: "04-07/T2 — live bootstrap rehearsal: fresh empty DB, `python scripts/sync.py --bootstrap` against live canonical, one new canonical disc picked up next cycle, re-run on populated DB"
    expected: "Gates 1–3 logged, last_synced_seq == snapshot_seq, subsequent diff applied, clean non-empty refusal (D-11)"
    why_human: "RESEARCH.md phase gate requires the rehearsal against the real snapshots.oviddb.org edge; network + prod access are owner-side"
  - test: "T-04-04 — rotate/deactivate the prod DATABASE_URL credential the retired cc0-dump.yml workflow consumed, and delete the GitHub repository secret"
    expected: "Credential no longer valid from GitHub runners; secret removed from repo settings"
    why_human: "GitHub settings + postgres role password rotation on holodeck are owner-side; deleting the workflow file does not un-expose the secret"
deferred: []
advisory: []
coincidental_reliance_items: []
---

# Phase 4: Sync Protocol & Mirror Hardening — Verification Report

**Phase Goal:** Self-hosted mirrors can bootstrap from a snapshot and stay current with integrity-verified incremental syncs
**Verified:** 2026-11-30T17:02:58Z (re-issued on `v0.3.0-port` — post-port digest refresh; full api suite re-run **519 green** at the port HEAD; verdicts unchanged. Prior: 2026-11-30T14:56:58Z on develop, 390 green)
**Status:** passed (with deferred owner items) — **code side fully verified; owner approval on record 2026-11-30 to close with deferred UAT.** No gaps, no blockers, no failed truths. Every remaining item is an owner-side checkpoint (host access / edge TLS / credential rotation) tracked in 04-HUMAN-UAT.md § Gaps.
**Re-verification:** No — initial verification

## Full test suite (run by verifier)

```
cd /Users/trekkie/projects/OVID/api && ../.venv/bin/python -m pytest -q
→ 390 passed, 39 warnings in 11.28s        (0 failed)
```

Targeted subsets re-run by the verifier (all green):

| Subset | Result |
|---|---|
| `tests/test_bootstrap.py` | 12 passed |
| `tests/test_dump_cc0.py` | 10 passed |
| `tests/test_sync.py` | 21 passed |
| `test_sync_daemon.py -k "out_of_order or duplicate or protocol or rejected"` | 9 passed |
| `test_sync_daemon.py -k "chapters or orphan or idempotent"` | 6 passed |
| `test_sync_daemon.py -k "disc_set"` | 5 passed |
| `test_sync_daemon.py -k "backoff or ping or parity or frozen or unfreeze or user_agent or install_uuid"` | 10 passed |

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| SC1 | A new mirror can bootstrap from a snapshot file (NDJSON + gzip) downloaded from snapshots.oviddb.org, then catch up via incremental diffs | ✓ VERIFIED (code) — live-URL clause → human item 1+3 | **End-to-end proof without network exists:** `test_bootstrap.py::TestBootstrap::test_bootstrap_happy_path` runs the real `dump_cc0.dump_discs` against a seeded file-DB, re-hashes the produced `.gz` bytes and asserts sidecar + `sync_state` equality, asserts the header line (type/protocol_version=1/snapshot_seq/record_count), then feeds the **real produced .gz bytes** through `bootstrap()` past all three gates into a mirror DB — asserting disc/title/track/chapter rows, release link, nested disc_set applied by canonical UUID, and `get_last_seq == 7` (gate 3). Code: `api/scripts/sync.py:793-962` — D-11 non-empty refusal (:811-813), http(s) allow-list (:835-840), staleness-before-download (:842-860), gate 1 SHA-256 of compressed bytes (:870-879), single-transaction import (:881-907), protocol refusal (:914-921), gate 2 disc/title/chapter counts (:923-940), gate 3 `set_last_seq` after gates (:942-945), rollback-to-empty + non-zero exit throughout (D-12). `--bootstrap` falls through into the daemon loop (D-10). Gate-failure tests: `test_bootstrap_refuses_nonempty_db`, `test_bootstrap_gate1_hash_mismatch`, `test_bootstrap_gate2_title_chapter_mismatch`, `test_bootstrap_refuses_unsupported_protocol_version`, `test_bootstrap_rejects_non_http_url_scheme` — all pass. Resume/staleness: `TestResumeDownload` (206-append / 200-restart / If-Range-swap) + `TestStalenessGate` (server-clock 14-day refusal) — all pass. The URL the dump publishes is asserted `https://snapshots.oviddb.org/…` (test_bootstrap.py:230-233); hosting config shipped (Caddyfile, compose, nginx vhost) but the live download clause is owner checkpoints 04-05/T3 + 04-07/T2. |
| SC2 | Diff sync rejects out-of-order sequence numbers and retries transient failures with exponential backoff | ✓ VERIFIED | Seq guard: `api/scripts/sync.py:459-468` (`apply_diff`) — `seq_num <= prev_seq` logs `sync_out_of_order` and **drops-and-continues** (batch finishes, `prev_seq` advances via `max()`, per-page cursor commits in `sync_once` untouched); `test_out_of_order_record_dropped` ([7,5,8] → 2 applied, seq-8 applied) and `test_duplicate_seq_dropped` pass. Backoff: `run_daemon` `api/scripts/sync.py:990-1020` — 1→30 min doubling, reset on success, `/fail` ping on unexpected errors; `test_backoff_doubles_to_cap_and_resets` (sleeps 1,2,4,8,16,30,30 then reset) passes. Protocol-version refusal (D-21) at `sync_once` :579-590 before any diff request; `test_head_without_protocol_version_proceeds` + refusal tests pass. |
| SC3 | All sync-tracked tables appear in the sync feed (chapters nested under their disc per Phase 3 D-06) — **amended wording verified** | ✓ VERIFIED | Feed builder `api/app/sync.py:110-150` (`build_sync_disc`): disc fields + nested `release` (SyncReleaseRecord), nested `disc_set` (SyncDiscSetRecord by canonical UUID), `titles[]` each with `tracks[]` and `chapters[]` (`SyncTitleRecord.chapters`, `SyncChapterRecord` — `api/app/schemas.py:204-280`). Mirror-side apply locked by tests: 5 `disc_set` tests (create-by-UUID, update-in-place, bare-id missing-payload guard, invalid-id skip, FK-order spy) and 4 chapter wholesale-replace tests incl. WR-02 closure `test_removed_chapters_and_titles_leave_no_orphans` (mutation-verified per 04-03 SUMMARY) — all pass. **Amendment spot-check:** ROADMAP.md:85 and REQUIREMENTS.md:65 carry the exact nested-chapters wording; `grep "have seq_num columns"` returns nothing in either file (SC3 rewritten, not supplemented). |
| SC4 | Monthly CC0 database dump is published and downloadable | ✓ VERIFIED (code) — publication/download clauses → human items 1+2 | `dump_cc0.run_monthly` (`api/scripts/dump_cc0.py:462-526`): NDJSON + `pg_dump -Fc` via the db container (`run_pg_dump`, :190) + **two** `.sha256` sidecars (`_write_sidecar`, :133) + atomic six-key `sync_state` commit (`_write_snapshot_keys`, :332) + atomic `/latest` symlink swap (:352) + dead-man ping; abort-before-key-write on pg_dump failure verified by `test_monthly_pgdump_failure_aborts_before_key_write`; four-artifact production by `test_monthly_mode_produces_four_artifacts` — both pass. Hash is over the finished `.gz` bytes (`test_hash_of_file_matches_sidecar_and_sync_state`). Retention 8 weekly + 12 monthly (`test_retention_keeps_counts`). Host entrypoint `deploy/run_dump.sh` ships with exact cron lines; `/v1/sync/snapshot` advertises url/sha256/size/record_count/generated_at with the five-or-404 rule (`api/app/routes/sync.py:162-215`). "Published at snapshots.oviddb.org / downloadable" = owner checkpoints 04-07/T1 (crontab + live dump) and 04-05/T3 (edge curl 200/206). |

**Score:** 4/4 truths verified (0 present-but-behavior-unverified — every behavior-dependent assertion above has a passing named test run by the verifier)

### Required Artifacts

| Artifact | Expected | Status | Details |
|---|---|---|---|
| `api/scripts/sync.py` | bootstrap gates, guards, resume, staleness, parity/freeze, backoff, pings, UA | ✓ VERIFIED | 1107 lines; all functions read and confirmed wired (`bootstrap`, `apply_diff`, `sync_once`, `download_snapshot`, `check_snapshot_staleness`, `check_parity`, `unfreeze`, `run_daemon`, `_sync_client`, `_ping`) |
| `api/scripts/dump_cc0.py` | single canonical generator: header line, gz-bytes hash, sidecars, batching, layout, retention, monthly, ping | ✓ VERIFIED | 613 lines; `_write_ndjson`/`_write_sidecar`/`_write_snapshot_keys`/`_swap_latest`/`prune_snapshots`/`run_pg_dump`/`run_monthly` all substantive |
| `api/app/routes/sync.py` + `api/app/schemas.py` | head counts + protocol_version; snapshot 5-or-404 + optional generated_at; nested `disc_set` on the wire | ✓ VERIFIED | head :43-95 (counts same-request, rejected-excluded, `protocol_version=1`); snapshot :162-215; schemas :204-330 |
| `api/tests/test_bootstrap.py` / `test_dump_cc0.py` / `test_sync_daemon.py` / `test_sync.py` | behavioral lock for all of the above | ✓ VERIFIED | 12 + 10 + 36 + 21 tests, all green |
| `docs/sync-spec.md` | normative v1 spec (D-20) | ✓ VERIFIED | 509 lines, "Status: v1 normative (Phase 4)", RFC-2119 header, 10 numbered sections + Appendices A/B, supersession callout over tech-spec §12; linked from `docs/index.md` |
| `deploy/Caddyfile` | behind-edge static origin | ✓ VERIFIED | `auto_https off`, `http://snapshots.oviddb.org`, `/latest*` no-cache, dated files immutable, no browse/exec; compose `snapshots` service (`caddy:2`, `:ro` mounts, expose 80) + prod `8101:80` override |
| `deploy/run_dump.sh` | host cron wrapper, weekly/monthly | ✓ VERIFIED | `set -euo pipefail`, sources .env unechoed, exact cron lines in header; `bash -n` clean per 04-02 |
| `docs/nginx-oviddb-vhosts.conf` | redshirt snapshots vhost pair | ✓ VERIFIED | `server_name snapshots.oviddb.org` ×2, `proxy_pass http://192.168.0.28:8101`, SAN-extension command in comments |
| `docs/deployment.md` §8 | topology chain, bring-up, cron, retention, fallback branch | ✓ VERIFIED | "Snapshot hosting (Phase 4)" at :254 |
| legacy retirement | root `scripts/dump_cc0.py` + `.github/workflows/cc0-dump.yml` gone | ✓ VERIFIED | Both absent on disk and in HEAD; docs repointed to `docker compose run --rm api python scripts/dump_cc0.py` |

### Key Link Verification

| From | To | Via | Status | Details |
|---|---|---|---|---|
| `dump_cc0.dump_discs` | `bootstrap()` | real .gz bytes + `sync_state` metadata through gates 1-3 | WIRED | Proven by `test_bootstrap_happy_path` (both scripts imported and executed in-process) |
| `bootstrap` | `apply_diff` | line-by-line single-transaction import (no per-page commits) | WIRED | sync.py:896 inside one try/rollback; bootstrap tests green through the guarded apply_diff |
| `run_daemon` | `sync_once` → `apply_diff` | paged diff loop + per-page cursor commit | WIRED | sync.py:605-632; daemon tests (MagicMock client) green |
| head `counts` | `check_parity` → freeze → `--unfreeze` | K=3 streak, `frozen_reason`, freeze gate at sync_once top | WIRED | sync.py:563-570 + 230-292; 4 parity/freeze tests green |
| `run_dump.sh` | `dump_cc0.py` | `docker compose run --rm api` with `--snapshots-root` (+ `--monthly --retain`) | WIRED (static) | Live execution is owner checkpoint 04-07/T1 by design |
| Caddyfile / compose / nginx vhost | snapshots.oviddb.org download path | chain Internet→Cloudflare→redshirt→Caddy:8101 | PRESENT, live proof deferred | `caddy validate` + `docker compose config --quiet` + external curl 200/206 are the 04-05/T3 checkpoint (docker daemon down on this machine) |

### Data-Flow Trace (Level 4)

| Artifact | Data Variable | Source | Produces Real Data | Status |
|---|---|---|---|---|
| `/v1/sync/head` counts | disc/title/chapter counts | SQLAlchemy `func.count` queries over Disc/DiscTitle/DiscChapter (rejected-excluded) | Yes | ✓ FLOWING |
| `/v1/sync/snapshot` | six metadata fields | `sync_state` rows written atomically by dump | Yes | ✓ FLOWING |
| `/v1/sync/diff` records | `SyncDiffRecord` list | `build_sync_disc` over real ORM objects | Yes | ✓ FLOWING |
| mirror rows after bootstrap | Disc/DiscTitle/DiscTrack/DiscChapter/DiscSet/Release | parsed NDJSON from the real gz artifact via `apply_diff` | Yes | ✓ FLOWING (asserted row-by-row in the tracer test) |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|---|---|---|---|
| Full api suite | `../.venv/bin/python -m pytest -q` | 390 passed, 0 failed (develop); **519 passed, 0 failed on `v0.3.0-port`** | ✓ PASS |
| Bootstrap end-to-end (dump→gates→mirror) | `pytest tests/test_bootstrap.py -q` | 12 passed | ✓ PASS |
| Dump contract incl. monthly 4-artifact + abort-before-keys | `pytest tests/test_dump_cc0.py -q` | 10 passed | ✓ PASS |
| Out-of-order drop + protocol refusal + rejected-delete | `pytest tests/test_sync_daemon.py -q -k "out_of_order or duplicate or protocol or rejected"` | 9 passed | ✓ PASS |
| Chapter wholesale-replace / WR-02 | `pytest tests/test_sync_daemon.py -q -k "chapters or orphan or idempotent"` | 6 passed | ✓ PASS |
| disc_set apply | `pytest tests/test_sync_daemon.py -q -k "disc_set"` | 5 passed | ✓ PASS |
| Backoff 1→30 + pings + parity freeze + UA | `pytest tests/test_sync_daemon.py -q -k "backoff or ping or parity or frozen or unfreeze or user_agent or install_uuid"` | 10 passed | ✓ PASS |
| Legacy retirement file-gates | `test ! -e scripts/dump_cc0.py && test ! -e .github/workflows/cc0-dump.yml` | both absent | ✓ PASS |
| D-16 amendment composite | greps REQUIREMENTS/ROADMAP | nested wording present in both; "have seq_num columns" absent | ✓ PASS |

### Probe Execution

No probe scripts declared or conventional for this phase (`find scripts -path '*/tests/probe-*.sh'` → none). SKIPPED (not applicable).

### Requirements Coverage

| Requirement | Source Plans | Description | Status | Evidence |
|---|---|---|---|---|
| SYNC-01 | 04-01,04-02,04-06,04-07,04-08 | NDJSON + gzip + SHA-256 sidecar | ✓ SATISFIED (code); host cadence → owner item 2 | `_write_ndjson`/`_write_sidecar` + 10 dump tests |
| SYNC-02 | 04-01,04-06 | `/v1/sync/snapshot` URL + metadata | ✓ SATISFIED | routes :162-215, five-or-404 + generated_at; test_sync snapshot tests |
| SYNC-03 | 04-01,04-04,04-06,04-07 | Bootstrap from snapshot before diffs | ✓ SATISFIED (code); live rehearsal → owner item 3 | tracer test + 12 bootstrap tests |
| SYNC-04 | 04-03,04-06 | Monotonic seq verification, reject out-of-order | ✓ SATISFIED | drop-and-continue guard + tests |
| SYNC-05 | 04-04,04-06 | Exponential backoff on transient failures | ✓ SATISFIED | run_daemon 1→30 cap + regression test |
| SYNC-06 (amended) | 04-01,04-03,04-06 | All sync-tracked tables in feed, chapters nested | ✓ SATISFIED | build_sync_disc nesting + apply tests; wording amendment verified |
| SYNC-07 | 04-05,04-06 | Snapshots hosted at snapshots.oviddb.org | ⏳ PENDING-OWNER (intentional) | Config shipped; REQUIREMENTS checkbox deliberately unchecked until 04-05/T3 live curl |
| SYNC-08 | 04-02,04-06,04-07,04-08 | Monthly CC0 dump (pg_dump + NDJSON) | ✓ SATISFIED (code); publication cadence → owner item 2 | run_monthly + monthly tests + run_dump.sh |

No orphaned requirements: REQUIREMENTS.md maps exactly SYNC-01…08 to Phase 4 and every ID is claimed by at least one plan.

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|---|---|---|---|---|
| (none) | — | Debt-marker scan (`TBD/FIXME/XXX/TODO/HACK/PLACEHOLDER/placeholder/not yet implemented`) across all phase-modified source, deploy, and docs files → zero hits | ℹ️ Info | Clean |
| `api/scripts/sync.py` | 915 | `bootstrap` compares `protocol_version != 1` literally instead of `SUPPORTED_PROTOCOL_VERSION` (constant exists, = 1) | ℹ️ Info | Functionally identical; pre-declared as 04-04's ownership in 04-03's handoff note but not adopted. Cosmetic consistency nit only. |
| `04-VALIDATION.md` | 45-61 | Per-task map rows still show `⬜ pending` although every row's verify command passes (all re-run green by the verifier) | ℹ️ Info | Bookkeeping not written back by executors; no behavioral impact. Orchestrator may flip statuses or leave as-is. |

### Deferred-Owner Items (NOT failures — deliberate plan-level deferrals)

1. **04-05/T3** — redshirt edge deploy + certbot SAN extension + external `curl` 200 (`/latest`) and 206 (Range) on `https://snapshots.oviddb.org`; plus deferred-in-place `caddy validate` and `docker compose config --quiet`. Closes **SYNC-07**.
2. **04-07/T1** — holodeck crontab install (weekly/monthly/retention), healthchecks.io checks + `.env` ping URLs, first real monthly dump, UA + success-ping observation in canonical logs. Note 04-02's flag: monthly `pg_dump` runs `docker compose exec -T db` from inside the one-shot api container — needs docker CLI+socket visibility, or move the exec host-side at this checkpoint.
3. **04-07/T2** — live `--bootstrap` rehearsal on a fresh scratch DB through the real edge (RESEARCH.md phase gate), incl. non-empty re-run refusal.
4. **T-04-04** — rotate/deactivate the prod `DATABASE_URL` credential retired with `cc0-dump.yml` and delete the GitHub repository secret (workflow deletion landed in `0a0166e`; file deletion ≠ rotation).

SC1's "downloaded from snapshots.oviddb.org" and SC4's "published … and downloadable" clauses depend on items 1-3; their code sides are fully proven above.

### Gaps Summary

**None.** No truth failed, no artifact is missing or stubbed, no key link is unwired, no debt markers, no weakened assertions (every SUMMARY's "no existing test touched" claim held — the suite grew monotonically 336 → 348 → 358 → 374 → 390 and all 390 pass today). The phase is **passed-with-deferred-owner-items**: the automated contract is complete and behaviorally locked; only the four owner-side checkpoints above stand between this branch and SYNC-07's live checkbox.

### Deviations Reviewed (accepted as sound)

- **04-02 null-seq exclusion** (Rule 1): locked v1 `SyncDiffRecord.seq_num: int` cannot represent null-seq discs and the diff feed never emits them; loud double-WARNING + `record_count` = lines-written keeps gate-2 equality. Formalized in sync-spec §5. Sound.
- **04-01/04-03 wave handoffs** (Rule 2): minimal disc_set/chapter apply in the tracer, full verification in 04-03 with mutation-proven WR-02 closure. Verified independently above.
- **04-04 deviations 1-5**: MockTransport stream fix (test-only), If-Range validator guard hardening (improves T-04-13), persistent resume temp (required for D-12 across restarts), signature notes, staleness-scope clarification (daemon diff path downloads no snapshot). All read in code and consistent.

---

_Verified: 2026-11-30T14:56:58Z_
_Verifier: the agent (gsd-verifier persona, subagent dispatch)_
