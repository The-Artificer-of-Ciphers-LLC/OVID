# Phase 4: Sync Protocol & Mirror Hardening - Context

**Gathered:** 2026-11-29
**Status:** Ready for planning

<domain>
## Phase Boundary

Self-hosted mirrors can bootstrap from a snapshot and stay current with integrity-verified incremental syncs. Delivers: `dump_cc0.py` snapshot generation (NDJSON + gzip + SHA-256), snapshot hosting at snapshots.oviddb.org, mirror bootstrap in the sync daemon, out-of-order sequence rejection, row-count integrity parity, the monthly CC0 release (NDJSON + pg_dump), the normative `docs/sync-spec.md`, and failure alerting. Also absorbs the deferred Phase 3 item WR-02: the mirror daemon must apply nested `chapters` from the diff feed.

Not in scope: mirror registration/revocation, mirror web UI, moderation propagation beyond upsert semantics.

</domain>

<decisions>
## Implementation Decisions

### Snapshot Generation
- **D-01:** Snapshot records are **diff-feed shaped**: one disc record per NDJSON line with nested titles/tracks/chapters, byte-compatible with what `/v1/sync/diff` emits, so bootstrap reuses the daemon's existing `_upsert_disc`/`_replace_titles` import path. First line is a header record carrying `snapshot_seq`, `protocol_version`, `generated_at`, and `record_count`. Follows MusicBrainz's denormalized-JSONL precedent. — **Reversibility:** one-way — once mirrors consume published snapshots, the NDJSON record shape and header schema are a public contract; changing them requires a protocol_version bump and re-bootstrap of every mirror.
- **D-02:** CC0 metadata only: `releases`, `disc_sets`, `discs`, `titles`, `tracks`, `chapters`. Never users, `disc_edits`, disputes, or auth tables.
- **D-03:** Rejected discs are excluded from snapshots and the monthly dump (they aren't served by the public API; mirrors must not resurrect them). Disputed discs are included with their status.
- **D-04:** Cadence: snapshot `.ndjson.gz` regenerated **weekly**; a formal **monthly** CC0 release additionally ships a `pg_dump` custom-format file (SYNC-08's "PostgreSQL dump + NDJSON" read literally for the monthly artifact only). `/v1/sync/snapshot` always points at the newest.
- **D-05:** Generation runs as `api/scripts/dump_cc0.py` (the path the snapshot route's docstring already promises), invoked by host cron/systemd-timer via `docker compose run` — no new always-on container; logs to host.

### Snapshot Hosting
- **D-06:** **Caddy** serves snapshots.oviddb.org on holodeck (resolves the STATE.md Caddy-vs-nginx blocker): automatic Let's Encrypt, ~5-line Caddyfile, no certbot cron. Chosen over nginx despite nginx's static-throughput edge because snapshot files are single-digit MB and the workload is a handful of mirror downloads/day.
- **D-07:** Layout `snapshots.oviddb.org/YYYY/ovid-snapshot-YYYYMMDD.ndjson.gz` with a `/latest` alias. Retention: last 8 weekly + last 12 monthly, cron-deleted; mirrors may pin an older dated file.
- **D-08:** Every published artifact (weekly NDJSON, monthly NDJSON, monthly pg_dump) gets a `.sha256` sidecar at the same URL; the `/v1/sync/snapshot` API `sha256` field remains authoritative for the current snapshot. No PGP.
- **D-09:** Generation writes the five `sync_state` keys the snapshot route already expects (`snapshot_seq`, `snapshot_url`, `snapshot_size_bytes`, `snapshot_record_count`, `snapshot_sha256`) atomically after a successful upload.

### Mirror Bootstrap
- **D-10:** `sync.py --bootstrap`: fetch `/v1/sync/snapshot` → download + verify → import → set `last_synced_seq` → fall through into the normal daemon loop. One command from clone to running mirror.
- **D-11:** Refuse to bootstrap into a non-empty database (any disc rows) with a clear error. No `--force` flag — the operator wipes or points at a fresh DB explicitly.
- **D-12:** Transactional all-or-nothing: download is resumable (HTTP Range); import runs in a single transaction. Failed import rolls back to empty DB and exits non-zero; re-run restarts cleanly.
- **D-13:** Three verification gates before the mirror ever pulls a diff: (1) SHA-256 of the `.gz` matches sidecar/API before import; (2) imported disc/title/chapter row counts match the header `record_count`; (3) `last_synced_seq` is set to the header `snapshot_seq` only after gates 1–2 pass.
- **D-14:** Bootstrap and the daemon refuse snapshots older than 14 days (`generated_at` from the header/API; configurable) — a silently-dead dump cron can't push mirrors onto ancient data.

### Ordering & Integrity
- **D-15:** On an out-of-order record (`seq_num <= last_synced_seq`), SYNC-04 rejection = drop that record, log a warning with its seq, finish the batch, and re-pull from `last_synced_seq` next cycle. One bad record never stops a mirror.
- **D-16:** **SYNC-06 / SC3 wording is amended** to "all sync-tracked tables appear in the sync feed (chapters nested under their disc per Phase 3 D-06)" — Phase 3's no-column nested inheritance for `disc_chapters` holds; no seq_num migration. Planner updates REQUIREMENTS.md/ROADMAP.md wording accordingly.
- **D-17:** WR-02 fix: the daemon applies nested chapters with **wholesale replace** semantics inside `_replace_titles` (delete-by-title, reinsert from payload) so canonical chapter edits and deletions propagate. One code path, matches existing titles/tracks behavior.
- **D-18:** Row-count parity cross-check after each sync cycle: local disc/title/chapter counts vs a counts field added to `/v1/sync/head` (canonical side), with in-flight tolerance.
- **D-19:** On parity failure beyond tolerance: log, **stop applying new diffs (mirror freezes at last known-good)**, and hit the dead-man switch fail URL. Operator chooses re-bootstrap vs targeted backfill. No auto-wipe.

### Spec & Versioning
- **D-20:** `docs/sync-spec.md` is a **Phase 4 deliverable**: normative v1 protocol spec in must/shall language — record schema, header-line schema, sequence rules and drop+re-pull semantics, bootstrap handshake with the three gates, staleness rule, error/backoff contract, snapshot layout + sidecars, rejected-exclusion rule. Phase 7 writes the getting-started guide that links it.
- **D-21:** `protocol_version: 1` travels on the wire: in the snapshot header line and in `/v1/sync/head` — a version-mismatched mirror refuses the feed with a clear error. The `/v1` URL prefix remains the human-facing signal. — **Reversibility:** one-way — the first published snapshot and head response define the field consumers will validate against.

### Operations & Observability
- **D-22:** Hosted dead-man switch (e.g. Healthchecks.io free tier): dump script pings success URL on completion (weekly period + grace); daemon pings after each successful sync cycle and uses the fail URL for drift-freeze (D-19) and explicit errors. Separate failure domain from holodeck by design.
- **D-23:** Mirror visibility = User-Agent convention only: daemon sends `ovid-sync-daemon/<version> (mirror; install-uuid)`; canonical logs UAs on `/v1/sync/*`. No registration endpoint, no mirror table.

### Post-research owner confirmations (2026-11-30 — planning-time, machine-visible)
- **Owner decision 1 (CONFIRMS D-01/D-21 one-way contract):** additive-optional nested `disc_set: {id, edition_name, total_discs}` object inside the disc record of the sync feed/snapshot, upserted by canonical UUID — confirmed AFTER research, so the one-way reversibility on the record shape is settled and needs no planning-time `checkpoint:decision`.
- **Owner decision 2:** snapshot edge = behind redshirt (TLS at redshirt, Caddy origin `auto_https off`) — resolves RESEARCH Open Question 1; fallback branch retained in plan 04-05.
- **Owner decision 3:** legacy `.github/workflows/cc0-dump.yml` retired (plan 04-08, T-04-04); generation relocated to `api/scripts/dump_cc0.py`.

### Claude's Discretion
- gzip compression level, header-line field naming, and NDJSON key casing (keep consistent with existing sync schemas)
- install-uuid generation/storage format for the daemon UA
- grace-period and parity-tolerance tuning numbers
- Caddyfile specifics (caching headers, `/latest` rewrite mechanism)
- retention cron implementation
- test fixture design for snapshot import and bootstrap scenarios

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Protocol design source of truth
- `docs/OVID-technical-spec.md` §12 (sync endpoints, snapshot bootstrap flow lines ~1142-1165, node modes, size estimates) — the behavior sync-spec.md must formalize
- `docs/mvp-beta-definition.md` — beta checklist incl. `docs/sync-spec.md` and monthly CC0 dump items
- `.planning/REQUIREMENTS.md` §Sync — SYNC-01…SYNC-08 (note D-16 wording amendment for SYNC-06)

### Existing sync implementation being extended
- `api/app/routes/sync.py` — `/v1/sync/head`, `/v1/sync/diff`, `/v1/sync/snapshot` (5-key `sync_state` contract in `sync_snapshot` docstring)
- `api/app/sync.py` — `next_seq()`, `build_sync_disc/title/track/chapter` builders (reuse verbatim in dump_cc0.py)
- `api/scripts/sync.py` — mirror daemon: `get/set_last_seq`, `_find_or_create_release`, `_upsert_disc`, `_replace_titles` (WR-02 fix site), `sync_once`, backoff loop (WR-02: chapters currently dropped)
- `docker-compose.yml` — mirror profile service the bootstrap flag lands in; `MirrorModeMiddleware` in `api/app/middleware.py`

### Prior-phase constraints
- `.planning/phases/03-chapter-name-data/03-CONTEXT.md` D-06 — chapters sync by nested inheritance, no seq_num column (D-16 here protects it)
- `.planning/phases/03-chapter-name-data/03-VERIFICATION.md` — WR-02 deferral to Phase 4 SC3 (now D-17)
- `.planning/phases/02-multi-disc-set-support/02-CONTEXT.md` D-14 — additive-only API changes (counts field on head response must be optional)

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `api/app/sync.py:build_sync_disc()` — already emits the full nested diff record including chapters; dump_cc0.py iterates discs and serializes these same Pydantic models, guaranteeing feed/snapshot shape parity
- `api/scripts/sync.py:apply_diff/_upsert_disc/_replace_titles` — bootstrap import path (D-01's payoff); WR-02 fix extends `_replace_titles`
- `api/scripts/sync.py:get_last_seq/set_last_seq` + `sync_state` KV table — bootstrap gate 3 writes through these
- `api/app/routes/sync.py:_SNAPSHOT_KEYS` — the exact five keys dump_cc0.py must write (D-09)
- Daemon's existing exponential backoff loop — SYNC-05 is already met; add ping/fail hooks around it

### Established Patterns
- Single-row `global_seq` table with atomic `next_seq()` — never bypass when writing seq-bearing code
- `@limiter.limit(_dynamic_limit)` on all `/v1/sync/*` routes — new/changed endpoints keep it
- Pydantic `*Response`/`*Record` naming; additive-optional fields for backward compat (Phase 2 D-14)
- %-style structured logging (`logger.warning("sync_error error=%s backoff_secs=%d", ...)`)

### Integration Points
- `api/scripts/dump_cc0.py` (new) — path already promised by the snapshot route docstring; writes artifacts + `.sha256` sidecars + `sync_state` keys
- Caddy container added to `docker-compose.yml` (canonical profile) serving the snapshots volume; host crontab entry for weekly dump + monthly release
- `/v1/sync/head` response gains optional `counts` + `protocol_version` fields (additive)
- `docs/sync-spec.md` (new) — normative v1 spec written from D-01…D-23
- Dead-man switch ping URLs via env vars (never committed) for dump + daemon

</code_context>

<specifics>
## Specific Ideas

- MusicBrainz is the explicit design patron: denormalized JSONL dumps + replication packets = OVID's snapshot + diff; SHA256SUMS-style sidecars; bootstrap always from fresh DB
- Snapshot URL pattern from the tech spec stays: `https://snapshots.oviddb.org/ovid-snapshot-YYYYMMDD.ndjson.gz` (now under a `YYYY/` dir per D-07)
- Mirror freeze-on-drift rationale: "a mirror serving knowingly-divergent data is worse than a stale one"

</specifics>

<deferred>
## Deferred Ideas

- Mirror registration endpoint + `mirror_count` + future revocation — new capability; UA convention (D-23) covers curiosity for now. Roadmap backlog candidate if mirrors multiply.
- Per-record spot-hash sampling beyond row-count parity (D-18) — revisit if real drift ever evades counts
- Getting-started guide / one-command installer referencing sync-spec.md — Phase 7 Documentation
- Multi-language chapter names — still deferred from Phase 3

</deferred>

---

*Phase: 04-sync-protocol-mirror-hardening*
*Context gathered: 2026-11-29*
