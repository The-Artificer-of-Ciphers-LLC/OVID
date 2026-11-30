# Phase 4: Sync Protocol & Mirror Hardening - Research

**Researched:** 2026-11-29
**Domain:** Snapshot generation/hosting, mirror bootstrap, replication integrity (Python 3.12/FastAPI/SQLAlchemy + PostgreSQL 16 + Caddy + Docker Compose)
**Confidence:** HIGH (codebase-grounded), MEDIUM on holodeck network topology for Caddy

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions
- **D-01:** Snapshot records are **diff-feed shaped**: one disc record per NDJSON line with nested titles/tracks/chapters, byte-compatible with what `/v1/sync/diff` emits, so bootstrap reuses the daemon's existing `_upsert_disc`/`_replace_titles` import path. First line is a header record carrying `snapshot_seq`, `protocol_version`, `generated_at`, and `record_count`. Follows MusicBrainz's denormalized-JSONL precedent. — **Reversibility:** one-way — once mirrors consume published snapshots, the NDJSON record shape and header schema are a public contract; changing them requires a protocol_version bump and re-bootstrap of every mirror.
- **D-02:** CC0 metadata only: `releases`, `disc_sets`, `discs`, `titles`, `tracks`, `chapters`. Never users, `disc_edits`, disputes, or auth tables.
- **D-03:** Rejected discs are excluded from snapshots and the monthly dump (they aren't served by the public API; mirrors must not resurrect them). Disputed discs are included with their status.
- **D-04:** Cadence: snapshot `.ndjson.gz` regenerated **weekly**; a formal **monthly** CC0 release additionally ships a `pg_dump` custom-format file (SYNC-08's "PostgreSQL dump + NDJSON" read literally for the monthly artifact only). `/v1/sync/snapshot` always points at the newest.
- **D-05:** Generation runs as `api/scripts/dump_cc0.py` (the path the snapshot route's docstring already promises), invoked by host cron/systemd-timer via `docker compose run` — no new always-on container; logs to host.
- **D-06:** **Caddy** serves snapshots.oviddb.org on holodeck (resolves the STATE.md Caddy-vs-nginx blocker): automatic Let's Encrypt, ~5-line Caddyfile, no certbot cron. Chosen over nginx despite nginx's static-throughput edge because snapshot files are single-digit MB and the workload is a handful of mirror downloads/day.
- **D-07:** Layout `snapshots.oviddb.org/YYYY/ovid-snapshot-YYYYMMDD.ndjson.gz` with a `/latest` alias. Retention: last 8 weekly + last 12 monthly, cron-deleted; mirrors may pin an older dated file.
- **D-08:** Every published artifact (weekly NDJSON, monthly NDJSON, monthly pg_dump) gets a `.sha256` sidecar at the same URL; the `/v1/sync/snapshot` API `sha256` field remains authoritative for the current snapshot. No PGP.
- **D-09:** Generation writes the five `sync_state` keys the snapshot route already expects (`snapshot_seq`, `snapshot_url`, `snapshot_size_bytes`, `snapshot_record_count`, `snapshot_sha256`) atomically after a successful upload.
- **D-10:** `sync.py --bootstrap`: fetch `/v1/sync/snapshot` → download + verify → import → set `last_synced_seq` → fall through into the normal daemon loop. One command from clone to running mirror.
- **D-11:** Refuse to bootstrap into a non-empty database (any disc rows) with a clear error. No `--force` flag — the operator wipes or points at a fresh DB explicitly.
- **D-12:** Transactional all-or-nothing: download is resumable (HTTP Range); import runs in a single transaction. Failed import rolls back to empty DB and exits non-zero; re-run restarts cleanly.
- **D-13:** Three verification gates before the mirror ever pulls a diff: (1) SHA-256 of the `.gz` matches sidecar/API before import; (2) imported disc/title/chapter row counts match the header `record_count`; (3) `last_synced_seq` is set to the header `snapshot_seq` only after gates 1–2 pass.
- **D-14:** Bootstrap and the daemon refuse snapshots older than 14 days (`generated_at` from the header/API; configurable) — a silently-dead dump cron can't push mirrors onto ancient data.
- **D-15:** On an out-of-order record (`seq_num <= last_synced_seq`), SYNC-04 rejection = drop that record, log a warning with its seq, finish the batch, and re-pull from `last_synced_seq` next cycle. One bad record never stops a mirror.
- **D-16:** **SYNC-06 / SC3 wording is amended** to "all sync-tracked tables appear in the sync feed (chapters nested under their disc per Phase 3 D-06)" — Phase 3's no-column nested inheritance for `disc_chapters` holds; no seq_num migration. Planner updates REQUIREMENTS.md/ROADMAP.md wording accordingly.
- **D-17:** WR-02 fix: the daemon applies nested chapters with **wholesale replace** semantics inside `_replace_titles` (delete-by-title, reinsert from payload) so canonical chapter edits and deletions propagate. One code path, matches existing titles/tracks behavior.
- **D-18:** Row-count parity cross-check after each sync cycle: local disc/title/chapter counts vs a counts field added to `/v1/sync/head` (canonical side), with in-flight tolerance.
- **D-19:** On parity failure beyond tolerance: log, **stop applying new diffs (mirror freezes at last known-good)**, and hit the dead-man switch fail URL. Operator chooses re-bootstrap vs targeted backfill. No auto-wipe.
- **D-20:** `docs/sync-spec.md` is a **Phase 4 deliverable**: normative v1 protocol spec in must/shall language — record schema, header-line schema, sequence rules and drop+re-pull semantics, bootstrap handshake with the three gates, staleness rule, error/backoff contract, snapshot layout + sidecars, rejected-exclusion rule. Phase 7 writes the getting-started guide that links it.
- **D-21:** `protocol_version: 1` travels on the wire: in the snapshot header line and in `/v1/sync/head` — a version-mismatched mirror refuses the feed with a clear error. The `/v1` URL prefix remains the human-facing signal. — **Reversibility:** one-way — the first published snapshot and head response define the field consumers will validate against.
- **D-22:** Hosted dead-man switch (e.g. Healthchecks.io free tier): dump script pings success URL on completion (weekly period + grace); daemon pings after each successful sync cycle and uses the fail URL for drift-freeze (D-19) and explicit errors. Separate failure domain from holodeck by design.
- **D-23:** Mirror visibility = User-Agent convention only: daemon sends `ovid-sync-daemon/<version> (mirror; install-uuid)`; canonical logs UAs on `/v1/sync/*`. No registration endpoint, no mirror table.

### Claude's Discretion
- gzip compression level, header-line field naming, and NDJSON key casing (keep consistent with existing sync schemas)
- install-uuid generation/storage format for the daemon UA
- grace-period and parity-tolerance tuning numbers
- Caddyfile specifics (caching headers, `/latest` rewrite mechanism)
- retention cron implementation
- test fixture design for snapshot import and bootstrap scenarios

### Deferred Ideas (OUT OF SCOPE)
- Mirror registration endpoint + `mirror_count` + future revocation — new capability; UA convention (D-23) covers curiosity for now. Roadmap backlog candidate if mirrors multiply.
- Per-record spot-hash sampling beyond row-count parity (D-18) — revisit if real drift ever evades counts
- Getting-started guide / one-command installer referencing sync-spec.md — Phase 7 Documentation
- Multi-language chapter names — still deferred from Phase 3
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| SYNC-01 | Snapshot generation script produces NDJSON + gzip + SHA-256 checksum file | §Pattern 1 (dump generator), Pitfall 1 (hash the `.gz`, existing script hashes decompressed bytes), Pitfall 5 (chapters N+1), header-line schema |
| SYNC-02 | `/v1/sync/snapshot` returns URL to latest snapshot with metadata (seq, size, record_count, sha256) | Route + `_SNAPSHOT_KEYS` already exist [VERIFIED: api/app/routes/sync.py:121-162]; needs optional `generated_at` field (D-14) + atomic 5-key write (D-09) |
| SYNC-03 | New mirrors bootstrap from snapshot before pulling diffs | §Pattern 3 (bootstrap flow), Range-resume code example, D-11/D-12/D-13 gate implementation notes |
| SYNC-04 | Diff sync verifies monotonic sequence numbers and rejects out-of-order records | §Pattern 4 (seq guard in `apply_diff`) — today `apply_diff` has no seq check at all [VERIFIED: api/scripts/sync.py:184-213] |
| SYNC-05 | Sync daemon retries with exponential backoff on transient failures | **Already implemented** — `run_daemon` backoff 1→30 min [VERIFIED: api/scripts/sync.py:310-334]; work = add ping/fail hooks around it |
| SYNC-06 (amended per D-16) | All sync-tracked tables appear in the sync feed (chapters nested under their disc) | Chapters already nested in feed [VERIFIED: api/app/schemas.py:233]; **`disc_sets` do NOT appear anywhere in the feed — protocol gap, see Pitfall 2** |
| SYNC-07 | Snapshots hosted at snapshots.oviddb.org (static file serving) | Caddy docs findings + **topology warning: prod chain is Cloudflare → redshirt (nginx) → holodeck; Caddy auto-HTTPS will NOT work unless DNS+80/443 reach Caddy directly** (Open Question 1) |
| SYNC-08 | Monthly CC0 database dump published (PostgreSQL dump + NDJSON) | pg_dump strategy: run from inside the `postgres:16-alpine` db container (api image has no client binaries) — see Pattern 2 |
| WR-02 (folded in as D-17) | Daemon must apply nested chapters | `_replace_titles` currently inserts only tracks [VERIFIED: api/scripts/sync.py:147-181]; fix + SQLite cascade caveat in Pitfall 3 |
</phase_requirements>

## Summary

The sync feed is already half-built: `/v1/sync/head|diff|snapshot` routes, `build_sync_disc` (full nested record incl. chapters), the `global_seq` counter, the daemon with backoff, and the 5-key snapshot contract all exist and are tested against in-memory SQLite. What Phase 4 actually adds is: a *correct* `dump_cc0.py` (the existing root-level `scripts/dump_cc0.py` predates the current contract and has three real bugs for this use — it hashes decompressed bytes instead of the `.gz`, includes rejected discs, and never loads chapters), a bootstrap path in the daemon, ordering/integrity guards, snapshot hosting, and the normative spec.

Two structural gaps the planner must resolve before writing tasks. First, **`disc_sets` are invisible to the feed**: `SyncDiffRecord` carries only `disc_set_id` (a bare UUID) with no set payload and no separate set record type — a mirror that applied it would hit an FK violation against `disc_sets.id`, and today's daemon silently drops the field (`disc_set_id` is not in `_upsert_disc.scalar_fields`). The recommended fix is an additive-optional nested `disc_set` object inside the disc record (mirrors how `release` is nested), upserted by canonical UUID. Second, **the hosting decision (D-06) collides with the real network topology**: docs/deployment.md shows production traffic as Cloudflare → redshirt (nginx + certbot) → holodeck:8100/3100; Caddy on holodeck cannot pass ACME HTTP-01/TLS-ALPN unless `snapshots.oviddb.org` resolves to Caddy itself with ports 80/443 reachable. Plan a `checkpoint:human-verify` for the network path with a safe fallback (Caddy plain-HTTP behind the existing edge, `auto_https off`).

Bulk import at this scale (5–250 MB NDJSON, ≤~50k discs) fits comfortably in one SQLAlchemy transaction using the existing ORM upsert path — no COPY, no ON CONFLICT rewrite, no migration needed (new state lives in the existing `sync_state` KV table; alembic head stays `900000000005`).

**Primary recommendation:** Extend, don't rebuild: fix `scripts/dump_cc0.py` in place by relocating it to `api/scripts/dump_cc0.py` and reusing `build_sync_disc` verbatim; add `--bootstrap` to `api/scripts/sync.py` reusing `apply_diff`; add additive-optional fields (`protocol_version`, `counts`, `generated_at`) to existing Pydantic responses; run pg_dump from the db container; gate Caddy hosting behind a human network checkpoint.

## Project Constraints (from CLAUDE.md)

- Python 3.12 for api (Docker `python:3.12-slim`); local api venv is repo-root `.venv` — **bare `python` is NOT on PATH on this Mac** (verified: `command -v python` → nothing; `.venv/bin/python` is 3.14.10, tests pass anyway).
- PostgreSQL 16; **all queries via SQLAlchemy ORM with parameterized statements**; alembic migrations sequential `9000000000xx` (current head `900000000005_add_disc_chapters.py` — verified by directory listing).
- Env-vars-only configuration, validated at import/startup; secrets never committed.
- AGPL-3.0 code, CC0 for submitted disc metadata (snapshots are CC0).
- Conventions to mirror: %-style structured logging (`logger.warning("sync_error error=%s backoff_secs=%d", ...)`), `_`-prefixed private helpers, module docstrings, `*Response`/`*Record` Pydantic naming, additive-optional fields for backward compat (Phase 2 D-14), `@limiter.limit(_dynamic_limit)` on all `/v1/sync/*` routes.
- Gitflow + conventional commits (this research file: not committed per task constraint).

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Snapshot generation (`dump_cc0.py`) | API container / one-shot `docker compose run` job | Database | Reads ORM models via `build_sync_disc`; writes files + `sync_state` rows |
| pg_dump artifact | Database (db container binaries) | Host cron | Client binary must match server major; run inside `postgres:16-alpine` |
| Snapshot hosting + TLS | CDN/Static tier (Caddy container) | Host cron (retention, `/latest` symlink) | Static file serving only; no application logic |
| Snapshot metadata API | API (`/v1/sync/snapshot`) | — | Already exists; reads `sync_state` keys |
| Bootstrap + import | Mirror sidecar (`sync` service, `api/scripts/sync.py`) | Database (single txn) | HTTP client + ORM writer; canonical never touches mirror DB |
| Ordering guard, parity check, freeze | Mirror sidecar | API (`/head` counts field) | Detection local; reference counts canonical |
| Alerting (dead-man switch) | External SaaS (healthchecks.io) | Dump script + daemon (ping calls) | Separate failure domain (D-22) |
| Normative spec (`docs/sync-spec.md`) | Docs | — | Formalizes implemented contract, must/shall language |

## Standard Stack

### Core (all already present — **no new pip packages**)
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| httpx | >=0.27,<1.0 (requirements.txt) | snapshot download w/ Range resume, head/diff polling, healthchecks pings | already the daemon's HTTP client; supports `httpx.stream()` + custom `User-Agent` headers |
| gzip, hashlib, json (stdlib) | py3.12 | NDJSON.gz writing, SHA-256 + `.sha256` sidecar | existing `scripts/dump_cc0.py` already uses these |
| SQLAlchemy 2.0 + psycopg2-binary | per requirements.txt | import txn, counts queries, `sync_state` KV writes | project-standard ORM access |
| Pydantic v2 (`model_dump_json`) | via fastapi | header line + record serialization — `record.model_dump_json()` already used by existing dump | guarantees feed/snapshot shape parity (D-01) |
| postgres:16-alpine image binaries | 16.x | `pg_dump -Fc` for monthly artifact | version-exact match to server, zero Dockerfile change |

### Supporting
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| caddy (Docker image `caddy:2`) | 2.x | static hosting of snapshots volume | new compose service (D-06) |
| `sqlalchemy.dialects.postgresql.insert(...).on_conflict_do_nothing()` | built-in | optional: releases/disc_sets dedup during import | only if bootstrap profiling shows find-or-create is slow on PG; SQLite tests can't exercise it (dialect-specific) |
| `httpx.MockTransport` | httpx built-in | bootstrap/download tests without network | alternative to existing `MagicMock(spec=httpx.Client)` pattern |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| ORM `_upsert_disc` import path | `psycopg2 copy_expert` COPY into temp tables + `INSERT…SELECT … ON CONFLICT` | ~10× faster at 100k+ rows, but bypasses D-01's "reuse `_upsert_disc`" constraint and is untestable on SQLite; keep as documented escape hatch only |
| Caddy auto-HTTPS | serve plain HTTP behind existing redshirt/Cloudflare edge (`auto_https off`) | works with current topology; loses D-06's "no certbot cron" benefit only if redshirt must terminate TLS |
| `docker compose exec -T db pg_dump` | apt-install `postgresql-client` in api image | apt client version tracks the Debian release and **refuses newer servers** (pg_dump client ≥ server rule) — fragile; exec/one-shot `postgres:16-alpine` is version-exact |
| Sync-state freeze flag | separate `mirror_status` table | KV row (`key='frozen_reason'`) needs no migration and matches existing `get/set_last_seq` pattern |

**Version verification:** no new registry packages are introduced; `httpx>=0.27,<1.0`, `sqlalchemy>=2.0`, `psycopg2-binary>=2.9` confirmed in `api/requirements.txt` [VERIFIED: api/requirements.txt:1-13]. `caddy:2` is the official Docker Hub library image [CITED: hub.docker.com/_/caddy].

## Package Legitimacy Audit

No new pip/npm packages in this phase. New external artifact: `caddy:2` (official Docker Hub library image, ~10 yrs old project, github.com/caddyserver/caddy) — Verdict: OK, Approved. `healthchecks.io` is a hosted SaaS (free tier), not a package.
**Packages removed due to [SLOP] verdict:** none. **Flagged as suspicious [SUS]:** none.

## Pattern 1: Correct CC0 dump (`api/scripts/dump_cc0.py`)

**What:** weekly NDJSON.gz + `.sha256` sidecar + header line; monthly adds pg_dump.
**When:** host cron via `docker compose run`.

Key deltas from the existing root `scripts/dump_cc0.py` [VERIFIED: scripts/dump_cc0.py:51-125] (which already: opens REPEATABLE READ, reads `GlobalSeq.current_seq`, streams `build_sync_disc(...).model_dump_json()` through `gzip.open(..., "wt")`, upserts the 5 keys in one session commit):

1. **Hash the compressed bytes, not the decompressed lines.** Current code does `sha256.update(line.encode())` on the *decompressed* text [VERIFIED: scripts/dump_cc0.py:88-90]; D-13 gate 1 verifies the downloaded `.gz`. After closing the gz file, re-read and hash the file bytes, or hash each compressed chunk via a wrapper. Then write `<file>.sha256` containing `"<hex>  <basename>\n"` (sha256sum format, MusicBrainz-style).
2. **Exclude rejected discs** (D-03): `.filter(Disc.status != "rejected")`.
3. **Eager-load chapters**: add `subqueryload(Disc.titles).subqueryload(DiscTitle.chapters)` — `build_sync_disc` touches `title.chapters` [VERIFIED: api/app/sync.py:92-96] and the current dump options load only tracks+releases [VERIFIED: scripts/dump_cc0.py:73-76] → N+1 lazy loads today. SQLAlchemy docs: `selectinload` is the modern replacement ("subqueryload … mostly legacy, superseded by selectinload") [CITED: docs.sqlalchemy.org/en/20/orm/queryguide/relationships.html]; either works, prefer `selectinload` for new code but keep consistency with the diff route's `subqueryload` unless benchmarked.
4. **Batch with keyset pagination** to bound memory: iterate `Disc.seq_num > :last ORDER BY seq_num LIMIT 5000` inside the single REPEATABLE READ transaction (consistent view holds across batches). At 50k discs the current `.all()` also fits memory (~few hundred MB worst case), but batching keeps RSS flat and lets you log progress every N batches.
5. **Header line first** (D-01), snake_case to match record keys:
   ```json
   {"type":"snapshot_header","protocol_version":1,"snapshot_seq":4820,"generated_at":"2026-11-29T03:00:00+00:00","record_count":4812}
   ```
   `generated_at` = `datetime.now(timezone.utc).isoformat()` (same style as `/head` timestamp [VERIFIED: api/app/routes/sync.py:54]). `record_count` = disc lines (excl. rejected) — gate 2 counts discs and derives expected title/chapter counts by summing nested arrays in the file itself (self-consistent) rather than trusting DB counts.
6. **Atomic key write (D-09):** upsert all five `_SNAPSHOT_KEYS` (+ new `snapshot_generated_at`) in ONE session before a single `session.commit()` — SQLAlchemy commits one transaction; PostgreSQL makes it atomic, so `/v1/sync/snapshot`'s "all five or 404" rule [VERIFIED: api/app/routes/sync.py:148-154] never observes a torn set. Note `SyncState.value` is `String(255)` [VERIFIED: api/app/models.py:402-403] — dated URLs under `https://snapshots.oviddb.org/YYYY/ovid-snapshot-YYYYMMDD.ndjson.gz` fit easily; assert length < 255 in the script.
7. **`snapshot_url` must become the public Caddy URL**, not the existing `file://` value [VERIFIED: scripts/dump_cc0.py:98].
8. **pg_dump (D-04/D-08):** the api image is `python:3.12-slim` + pip only — **no pg_dump binaries** [VERIFIED: api/Dockerfile:1-6]. From the host cron wrapper: `docker compose -f docker-compose.yml -f docker-compose.prod.yml exec -T db pg_dump -U "$OVID_DB_USER" -Fc "$OVID_DB_NAME" > "$OUT/ovid-pgdump-YYYYMM.dump"` then `sha256sum` sidecar. (Alternative: one-shot `docker compose run --rm pgdump pg_dump -h db …` with a `profiles: ["dump"]` service on `postgres:16-alpine`.) Do NOT apt-install postgresql-client in the api image — Debian's client can be older than the PG16 server and pg_dump refuses newer servers [CITED: github.com/rmyndharis/OpenWA commit 993c398 / stackoverflow.com/q/76048089].
9. **Healthchecks ping (D-22):** `httpx.get(os.environ["HEALTHCHECK_DUMP_PING_URL"], timeout=5)` wrapped in try/except that only logs — a monitoring outage must never fail the dump. Skip silently when the env var is unset (dev).
10. **Relocation:** move to `api/scripts/dump_cc0.py` (D-05) so it runs inside the api container (`WORKDIR /app`, `python scripts/dump_cc0.py`); delete the root copy; update references in `docs/self-hosting.md:160`, `docs/contributing.md:176`, and decide on `.github/workflows/cc0-dump.yml` (see Open Questions — it currently streams the prod DB from a GitHub runner and publishes to GH Releases, superseded by D-04/D-07 hosting).

## Pattern 2: Caddy static hosting (SYNC-07)

Caddyfile (discretion area — recommended shape):
```
snapshots.oviddb.org {
    root * /srv/snapshots
    handle /latest* {
        header Cache-Control "no-cache"
        file_server
    }
    handle {
        header ?Cache-Control "public, max-age=604800, immutable"
        file_server browse {
            hide *.key
        }
    }
}
```
- Auto-HTTPS "just works" **iff** the A record points at Caddy and ports 80/443 are externally reachable (HTTP-01/TLS-ALPN challenges) [CITED: caddyserver.com/docs/automatic-https]. **This is the phase's biggest operational unknown here** — see Open Question 1. Fallback with `auto_https off` + `http://` prefix if TLS is terminated upstream.
- **`/latest` without a rewrite:** have the dump script atomically replace a symlink `latest -> 2026/ovid-snapshot-YYYYMMDD.ndjson.gz` in the served root (`ln -sfn` + `mv -T` dance). file_server follows symlinks inside root [CITED: caddyserver.com/docs/caddyfile/directives/file_server]. A dated file never changes → `immutable` long cache is safe; `/latest` gets `no-cache`.
- Caddy's file_server answers 206 for Range requests (docs note status "typically 200, or 206 for partial content") [CITED: caddyserver.com/docs/caddyfile/directives/file_server] — resumable bootstrap works with zero Caddy config.
- Compose service: image `caddy:2`, mount `./snapshots:/srv/snapshots:ro` (host dir so the dump job and retention cron share it) and `./Caddyfile:/etc/caddy/Caddyfile:ro`, publish `80/443` (or an internal port behind the edge).
- Retention (discretion): cron entry `find`-based prune keeping last 8 weekly + 12 monthly by filename date, or a small `--retain` mode in dump_cc0.py.

## Pattern 3: Bootstrap in the daemon (`sync.py --bootstrap`)

Flow (D-10…D-14), all functions importable for tests like the existing daemon:
1. Refuse non-empty DB: `db.query(Disc).first() is not None → exit 2` (D-11).
2. `GET {source}/v1/sync/snapshot` → `SyncSnapshotResponse` fields `snapshot_seq, url, size_bytes, record_count, sha256` [VERIFIED: api/app/schemas.py:285-292]. **Add optional `generated_at: str | None`** (additive per Phase 2 D-14) sourced from a new `snapshot_generated_at` sync_state key — the route's `in_(_SNAPSHOT_KEYS)` query ignores extra keys, so a 6th key is backward-compatible [VERIFIED: api/app/routes/sync.py:141-146].
3. **Staleness gate before downloading:** if `generated_at` present, compute age against the `timestamp` from a `/v1/sync/head` call in the same cycle — comparing two server-generated times sidesteps NAS clock skew (D-14). If absent (older canonical), fall back to local clock and warn.
4. Resumable download to `tmp` file: check `Accept-Ranges` via HEAD; on retry send `Range: bytes={n}-` and require **206** (a `200` means the server ignored Range → restart from 0; `416` → file complete or invalid offset; `If-Range: <etag-or-last-modified>` guards against the file being replaced mid-resume — a 200 response to If-Range means "start over") [CITED: developer.mozilla.org/en-US/docs/Web/HTTP/Guides/Range_requests]. Use `httpx.stream("GET", url, headers={"Range": ...})` + `iter_raw()` — `iter_raw` bypasses content decoding, which matters because the body is a `.gz` file, not gzip content-encoding [CITED: python-httpx.org/quickstart/#streaming-responses]. Use a fixed temp filename (never derive from URL path) — no path traversal from a malicious `url` field.
5. Gate 1: `hashlib.sha256(gz_bytes).hexdigest() == api.sha256` (API value authoritative per D-08; sidecar is the cross-check when API absent).
6. Import in ONE transaction: `for line in gunzip: rec = json.loads(line); if rec.get("type")=="snapshot_header": header=rec; else: apply_diff(db, [rec])` — stream line-by-line via `gzip.open(path,"rt")`; do not load the file into a list. `session.commit()` only after the whole file. Progress log every 1000 records. Ordering is safe *if* the disc_set nesting lands (Pitfall 2): releases and disc sets are nested in each disc record, so `_find_or_create_release` / new `_find_or_create_disc_set` run before the disc insert in the same record.
7. Gate 2: `db.query(Disc).count() == header["record_count"]` (+ titles/chapters equality against sums derived while streaming). On failure: `db.rollback()` (back to empty, D-12), exit non-zero.
8. Gate 3: `set_last_seq(db, header["snapshot_seq"]); db.commit()` — after gates 1-2 only (D-13).
9. Fall through to the normal loop (D-10).

Single-transaction feasibility: 50k discs ≈ 50k + ~150k titles + ~1.5M tracks/chapters ORM inserts worst case — minutes, tens of MB of WAL; PostgreSQL handles it, and D-12 locks the design. No COPY needed at beta scale; note in code that `psycopg2 copy_expert` [CITED: psycopg.org/docs/usage.html#copy] is the documented escape hatch if a snapshot ever exceeds import windows.

## Pattern 4: Ordering guard (SYNC-04 / D-15)

Inside `apply_diff` (or the loop in `sync_once` before calling it): track `prev = max(last_synced_seq at batch start, highest seq accepted this batch)`. For each record: `if rec["seq_num"] <= prev: logger.warning("sync_out_of_order seq=%d last_seq=%d fingerprint=%s", ...); dropped += 1; continue`. Finish the batch; per-page `set_last_seq(next_since)` stays as-is so the *next cycle* re-pulls from `last_synced_seq` naturally (D-15). Do **not** call `next_seq()` anywhere in the daemon — mirrors never mint seq numbers; `global_seq` contention is a canonical-only concern and bulk import must only *copy* feed seq values (this is also why bootstrap must not touch `next_seq` at all).

## Pattern 5: WR-02 chapter apply (D-17)

In `_replace_titles`, mirror the existing track deletion for chapters, then reinsert:
```python
for t in existing_titles:
    db.query(DiscTrack).filter_by(disc_title_id=t.id).delete()
    db.query(DiscChapter).filter_by(disc_title_id=t.id).delete()   # NEW — explicit:
db.query(DiscTitle).filter_by(disc_id=disc.id).delete()            # SQLite test engine does
db.flush()                                                          # NOT enable PRAGMA foreign_keys
```
(The DB-level `ondelete="CASCADE"` on `disc_chapters.disc_title_id` [VERIFIED: api/app/models.py:255-257] saves PostgreSQL, but the test conftest never enables SQLite FK enforcement [VERIFIED: api/tests/conftest.py:42-49] — without the explicit delete, orphan-chapter tests would pass/fail inconsistently across engines.) Insert from `title_data.get("chapters", [])` with fields `chapter_index`, `name`, `start_time_secs` (names verbatim from `SyncChapterRecord` [VERIFIED: api/app/schemas.py:215-220]).

## Pattern 6: head endpoint additive fields (D-18, D-21, D-23)

```python
class SyncHeadCounts(BaseModel):
    discs: int      # WHERE status != 'rejected'  — same exclusion rule as snapshots
    titles: int
    chapters: int

class SyncHeadResponse(BaseModel):     # current shape: seq:int, timestamp:str
    seq: int
    timestamp: str
    protocol_version: int = 1
    counts: SyncHeadCounts | None = None
```
Both new fields optional/additive (Phase 2 D-14 holds). Three `SELECT count(*)` per head poll: at ≤50k discs / low millions of child rows this is index-scan-cheap (tens of ms on PG16) and mirrors poll hourly — no caching layer needed; if canonical ever adds caching, valkey (already in the stack) with 60 s TTL is the drop-in. Compute counts in the same request as `seq` so the mirror can pair them atomically. Log UA: in each sync route handler add `request.headers.get("user-agent")` to the existing structured log line (D-23). Rate limits unchanged (`_dynamic_limit`, UNAUTH 100/min [VERIFIED: api/app/rate_limit.py:24-25]) — hourly head+diff from a mirror is orders of magnitude below; bootstrap download hits Caddy, not the limiter.

## Pattern 7: Parity check + freeze (D-18/D-19)

After a cycle that ends with `last_seq >= head.seq`: compare local counts (discs `status != 'rejected'`, titles, chapters) to `head.counts`. In-flight tolerance: a mismatch immediately after a canonical write is expected — **defer, don't freeze**: on mismatch log + re-check next cycle; freeze only after K consecutive mismatched cycles (recommend K=3, discretion). Freeze state persists in `sync_state` (`key='frozen_reason'`, value = human-readable cause; `String(255)` is enough) and the daemon refuses to apply diffs while the key exists; it then pings the fail URL `https://hc-ping.com/<uuid>/fail` (healthchecks checks also auto-DOWN when the hourly success ping stops — the explicit fail ping is for immediacy) [CITED: healthchecks.io/docs/]. Unfreeze = operator deletes the row or runs `sync.py --unfreeze` (small affordance, discretion).

## Pattern 8: install-uuid + UA (D-23)

`get_install_uuid(db)`: read `sync_state key='install_uuid'`; if absent, `str(uuid.uuid4())` and insert (survives container rebuilds because it lives in the DB, which is the natural persistent state for the sync container — no new volume). Client construction: `httpx.Client(headers={"User-Agent": f"ovid-sync-daemon/{__version__} (mirror; {uuid})"}, timeout=...)`.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Resumable download protocol | custom offset/retry protocol or content-hash stitching | HTTP `Range`/`206`/`If-Range` per RFC semantics [CITED: MDN Range_requests] + sha256 gate as ultimate validator | multipart/416/If-Range edge cases; Caddy already implements it |
| SHA-256 + sidecar | any crypto dep | `hashlib.sha256` + `sha256sum`-format sidecar text | stdlib; matches MusicBrainz SHA256SUMS precedent |
| Cron alerting | self-hosted monitor on holodeck | healthchecks.io ping URLs (success + `/fail`) | D-22 explicitly requires a separate failure domain |
| pg_dump availability in api image | apt layer / pip pg wrapper | exec into `db` container or one-shot `postgres:16-alpine` compose run | version-exact, zero new image surface |
| Release/set upsert dedup | raw SQL string SQL | `sqlalchemy.dialects.postgresql.insert().on_conflict_do_nothing()` if needed | parameterized, dialect-aware, keeps CLAUDE.md ORM rule |
| HTTP mocking in tests | hand-rolled fake server | existing `MagicMock(spec=httpx.Client)` pattern or `httpx.MockTransport` | both already idiomatic here (`test_sync_daemon.py` uses MagicMock) |

## Common Pitfalls

### Pitfall 1: SHA-256 over the wrong bytes (existing bug, will bite SYNC-01/03)
**What goes wrong:** existing dump hashes each decompressed NDJSON line [VERIFIED: scripts/dump_cc0.py:85-91]; mirrors hash the downloaded `.gz` (D-13) → every bootstrap fails gate 1.
**Why:** gzip output isn't reproducible line-for-line with input hashing.
**How to avoid:** hash the finished `.gz` file; write the sidecar from the same digest; add a test that re-hashes the produced file and compares to both the sidecar and the `sync_state` value.
**Warning signs:** gate-1 mismatch on first bootstrap attempt.

### Pitfall 2: `disc_sets` are not in the feed — FK failure + SYNC-06 gap
**What goes wrong:** `SyncDiffRecord` carries `disc_set_id` [VERIFIED: api/app/schemas.py:265] but no set payload and no set record type; `discs.disc_set_id` has an FK to `disc_sets.id` [VERIFIED: api/app/models.py:89-91]. A snapshot of set-member discs imported by a mirror that *does* apply `disc_set_id` violates the FK; a mirror that doesn't (today's daemon: `scalar_fields` lacks `disc_set_id` [VERIFIED: api/scripts/sync.py:126-129]) silently drops set membership — either way SYNC-06 (as amended: "all sync-tracked tables appear in the sync feed") is unmet.
**How to avoid (recommended):** additive-optional nested `disc_set: SyncDiscSetRecord | None` in `SyncDiffRecord` — fields `id` (canonical UUID string), `edition_name`, `total_discs` — populated in `build_sync_disc` (it already has `disc.disc_set` reachable via relationship); daemon `_find_or_create_disc_set` upserts **by canonical id** (`db.query(DiscSet).get(id)` → update or insert with explicit id) before assigning `disc_set_id`. This mirrors the nested-release pattern and keeps D-01's one-line-per-disc shape. A separate `type:"disc_set"` record stream would need feed-order guarantees the disc-ordered feed can't give.
**Warning signs:** `IntegrityError … foreign key constraint "discs_disc_set_id_fkey"` during bootstrap; parity counts fine but sets missing on mirror UI.

### Pitfall 3: chapter cascade invisible on SQLite tests
**What goes wrong:** `query.delete()` bypasses ORM cascade; PG cascades via FK, the SQLite test engine has no `PRAGMA foreign_keys=ON` [VERIFIED: api/tests/conftest.py:44-48] → orphaned `disc_chapters` rows in tests only, or false-green tests hiding a PG-only behavior.
**How to avoid:** explicit chapter delete-by-title before title delete (Pattern 5); add a test seeding chapters, applying a diff with fewer chapters, asserting none orphan.

### Pitfall 4: rejected-disc semantics split between snapshot and diff
**What goes wrong:** snapshots exclude rejected (D-03) but `/v1/sync/diff` has no status filter [VERIFIED: api/app/routes/sync.py:84-95] — a disc rejected *after* a mirror bootstrapped arrives as an upsert with `status="rejected"`. "Mirrors must not resurrect them" needs a defined rule.
**How to avoid:** normative rule for sync-spec.md + daemon: on `status == "rejected"` the mirror **deletes** the local disc (titles/tracks/chapters cascade) — delete is idempotent and satisfies "not served, not resurrected". Log `sync_rejected_deleted fingerprint=…`. (Keep-or-delete is a one-line discretion decision; deletion matches D-03's intent most literally.)
**Warning signs:** mirror serving/verifying a rejected fingerprint.

### Pitfall 5: N+1 chapter loads in the dump (also in diff route? no — route already loads chapters)
The diff route loads chapters via `subqueryload(DiscTitle.chapters)` [VERIFIED: api/app/routes/sync.py:88]; the old dump does not — fix per Pattern 1.3 or the weekly dump does one SELECT per title.

### Pitfall 6: `sync_state.value` is `String(255)`
Every new key (generated_at ISO string, frozen_reason, install_uuid, snapshot URL) must fit 255 chars [VERIFIED: api/app/models.py:403]. Truncate long freeze reasons.

### Pitfall 7: Caddy ACME cannot issue behind the existing edge
**What goes wrong:** deployment.md: production = `Internet → Cloudflare → redshirt (64.98.89.233, nginx+certbot) → holodeck:8100/3100` [VERIFIED: docs/deployment.md:65-131]; existing DNS A records for ovidb.org/api.oviddb.org point at **redshirt**, Cloudflare-proxied. If `snapshots.oviddb.org` follows the same pattern, Caddy on holodeck never sees the ACME challenge → cert never issues (background retries up to 30 days silently) [CITED: caddyserver.com/docs/automatic-https].
**How to avoid:** `checkpoint:human-verify` before Caddy work: either (a) DNS A for snapshots.oviddb.org → holodeck with 80/443 forwarded (then D-06 works verbatim), or (b) keep the Cloudflare/redshirt path and run Caddy with `auto_https off` on an internal port, TLS at redshirt (nginx vhost pattern already exists) or Cloudflare. Plans must not assume (a) without confirmation.
**Warning signs:** `acme: … error getting challenge`/`429` in Caddy logs.

### Pitfall 8: double-committed bootstrap
`sync_once` commits per page [VERIFIED: api/scripts/sync.py:264-265]. Bootstrap must NOT reuse `sync_once`'s loop for the snapshot file — call `apply_diff` directly under one session/txn (D-12). Keep per-page commits for diffs (resumability of the diff cursor depends on them).

### Pitfall 9: `build_sync_disc` flattens multi-release discs
It emits `disc.releases[0]` only [VERIFIED: api/app/sync.py:113-116]. A disc linked to 2+ releases loses the rest in snapshot AND diff (pre-existing, not introduced here). Document as a known v1 limitation in sync-spec.md; changing it is a protocol bump (D-01 one-way).

### Pitfall 10: legacy artifacts will confuse executors
`scripts/dump_cc0.py` (root), `.github/workflows/cc0-dump.yml` (monthly GH-Release dump straight from prod DB), and doc references (`docs/self-hosting.md:160`, `docs/contributing.md:176`) all predate this phase. Plan must relocate/retire them explicitly or two divergent dump generators ship.

## Bootstrap/daemon config (env-only, per CLAUDE.md)

New env vars (add to `.env.example` + compose `sync` service): `SYNC_SNAPSHOT_MAX_AGE_DAYS` (default 14, D-14), `HEALTHCHECK_SYNC_PING_URL`, `HEALTHCHECK_SYNC_FAIL_URL`, `HEALTHCHECK_DUMP_PING_URL` (all optional; unset = no ping). Follow `os.environ.get(..., default)` pattern of `main()` in scripts/sync.py [VERIFIED: api/scripts/sync.py:370-371].

## docs/sync-spec.md structure (D-20)

Normative v1, must/shall language, sections: 1 Scope & versioning (`protocol_version`, /v1 prefix) · 2 Endpoints (head incl. new optional fields, diff pagination `records/next_since/has_more` as implemented, snapshot 5-key contract) · 3 Record schema (verbatim field table from `SyncDiffRecord` incl. nested `disc_set` if adopted, releases[0] limitation) · 4 Sequence rules (monotonic, drop+re-pull D-15) · 5 Snapshot format (header line, one disc per line, gzip, `.sha256` sidecars, dated layout, `/latest`) · 6 Bootstrap handshake (empty-DB requirement, gates 1-3, staleness) · 7 Rejected-exclusion rule · 8 Parity & freeze · 9 Error/backoff contract (1→30 min) · 10 UA convention. Formalize the **implemented** shapes — tech-spec §12's older sketch (`op: upsert|delete`, `latest_seq`, per-table records) does NOT match the code and must not be copied into the spec (State of the Art below).

## State of the Art

| Old Approach (tech-spec §12 sketch / existing artifacts) | Current Approach (implemented / this phase) | When Changed | Impact |
|--------------|--------------|--------------|--------|
| diff records `{type, op, seq, data}` with delete ops, `latest_seq` [docs/OVID-technical-spec.md:1109-1140] | flat `SyncDiffRecord` with `seq_num`, response `records/next_since/has_more` [VERIFIED: api/app/schemas.py:247-275] | Phase MVP implementation | sync-spec.md must codify the implemented shape; do not implement `op`/delete ops |
| snapshot "updated daily, hosted on a CDN" [docs/OVID-technical-spec.md:1148] | weekly NDJSON + monthly formal release on Caddy (D-04/D-06/D-07) | this phase | spec wording follows D-04 |
| root `scripts/dump_cc0.py`, GH-Actions monthly release to GitHub Releases | `api/scripts/dump_cc0.py` via host cron + snapshots.oviddb.org | this phase | retire/relocate legacy copies (Pitfall 10) |
| `subqueryload` everywhere | SQLAlchemy docs now call selectinload the preferred strategy; subqueryload "mostly legacy" [CITED: docs.sqlalchemy.org/en/20/orm/queryguide/relationships.html] | SQLAlchemy 1.4→2.0 | new code may use selectinload; existing diff route intentionally keeps subqueryload for LIMIT correctness |

**Deprecated/outdated:**
- `pg_dump` "already available" note in `.planning/research/STACK.md:81` — true for the *db container*, false for the api image (no client binaries). Use Pattern 1.8.

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| `python` (bare) | any command | ✗ (by design) | — | `.venv/bin/python` (repo root; 3.14.10 locally, 3.12 in Docker) |
| pytest | validation | ✓ | 9.0.2 | — |
| docker CLI | compose run/exec for dump + pg_dump | ✓ | 29.10.1 | — (docker daemon reachability on holodeck assumed per deployment.md) |
| pg_dump on this Mac | local dump testing | ✗ | — | run via `docker run --rm postgres:16-alpine pg_dump …` |
| Caddy | SYNC-07 | ✗ local | — | container image `caddy:2`; validate with `docker run --rm caddy:2 caddy validate --config /etc/caddy/Caddyfile` |
| snapshots.oviddb.org DNS/ports | SYNC-07 | ? | — | Open Question 1 (human checkpoint) |
| healthchecks.io account | D-22 | ? (operator) | — | pings skipped when env unset |
| PostgreSQL (live) | local testing | via compose db service | 16-alpine | tests use in-memory SQLite |

**Missing dependencies with no fallback:** snapshots.oviddb.org reachability (blocking for SYNC-07 as literally worded; fallback plan documented in Pitfall 7).
**Missing dependencies with fallback:** pg_dump host binary → containerized client; healthchecks account → pings optional.

## Runtime State Inventory

(Phase hardens/renames an existing pipeline, so the 5 categories were checked.)

| Category | Items Found | Action Required |
|----------|-------------|------------------|
| Stored data | `sync_state` rows possibly seeded by CI/old script: `snapshot_url` may hold a `file://…` path [VERIFIED: scripts/dump_cc0.py:98]; `snapshot_sha256` holds decompressed-bytes digests | Data migration not needed — first new dump overwrites all 5 keys atomically; mirrors that bootstrapped pre-Phase-4 don't exist yet (no published snapshot) |
| Live service config | redshirt nginx vhosts + Cloudflare DNS for existing subdomains [VERIFIED: docs/deployment.md:127-249]; new subdomain snapshots.oviddb.org not yet configured | Ops task (human): DNS + either redshirt vhost or direct-to-holodeck decision |
| OS-registered state | none in repo scope; host crontab on holodeck gets new weekly+monthly entries | Ops task (human) |
| Secrets/env vars | `secrets.DATABASE_URL` in `.github/workflows/cc0-dump.yml` (prod DB reachable from GH runners — risk if workflow retired) [VERIFIED: .github/workflows/cc0-dump.yml:16]; new: 3 healthcheck ping URLs (secrets by D-22, never committed) | Decide workflow retirement; document env vars in `.env.example` (values uncommitted) |
| Build artifacts | legacy root `scripts/dump_cc0.py`; docs references (`docs/self-hosting.md:160`, `docs/contributing.md:176`) | code edits (relocate + doc updates) |

## Code Examples

### Resumable download with Range + If-Range (httpx)
```python
# Sources: python-httpx.org/quickstart/#streaming-responses + MDN Range_requests
def download_snapshot(url: str, dest: Path, client: httpx.Client) -> None:
    offset = dest.stat().st_size if dest.exists() else 0
    headers = {"Range": f"bytes={offset}-"}
    # etag/last_modified persisted in sync_state after first successful HEAD
    if offset and etag:
        headers["If-Range"] = etag          # 200 response => file changed, restart
    with client.stream("GET", url, headers=headers) as resp:
        resp.raise_for_status()
        if resp.status_code == 200 and offset > 0:
            offset = 0; dest.unlink()        # server ignored Range or file changed
        resp.raise_for_status() if resp.status_code == 416 else None
        mode = "ab" if resp.status_code == 206 else "wb"
        with open(dest, mode) as f:
            for chunk in resp.iter_raw():    # iter_raw: no content decoding — we want the .gz bytes
                f.write(chunk)
```

### Healthchecks ping (never fails the job)
```python
# Source: healthchecks.io/docs/ (ping URL + /fail suffix)
def ping(url_env: str, suffix: str = "") -> None:
    url = os.environ.get(url_env)
    if not url:
        return
    try:
        httpx.get(url + suffix, timeout=5.0)   # suffix "/fail" for D-19 freeze
    except httpx.HTTPError as exc:
        logger.warning("healthcheck_ping_failed env=%s error=%s", url_env, str(exc))
```

### Atomic snapshot key write (D-09)
```python
# upsert all keys, then ONE commit — PostgreSQL transaction makes the
# snapshot route's all-five-or-404 rule unbreakable
for key, value in {**_SNAPSHOT_KEYS_MAP, "snapshot_generated_at": generated_at}.items():
    assert len(value) < 255                      # SyncState.value String(255)
    row = session.query(SyncState).filter_by(key=key).first()
    (setattr(row, "value", value) if row else session.add(SyncState(key=key, value=value)))
session.commit()
```

### Keyset-batched dump loop
```python
last_seq = -1
while True:
    batch = (session.query(Disc)
        .options(selectinload(Disc.titles).selectinload(DiscTitle.tracks),
                 selectinload(Disc.titles).selectinload(DiscTitle.chapters),
                 selectinload(Disc.releases), selectinload(Disc.disc_set))
        .filter(Disc.status != "rejected", Disc.seq_num > last_seq)
        .order_by(Disc.seq_num.asc()).limit(5000).all())
    if not batch: break
    for disc in batch:
        write_line(build_sync_disc(disc).model_dump_json())
    last_seq = batch[-1].seq_num
```
(Handles `seq_num IS NULL` legacy rows: run one batch with `Disc.seq_num.is_(None)` first, or `order_by(nullsfirst)` — check canonical for null-seq discs before shipping.)

## Validation Architecture

### Test Framework
| Property | Value |
|----------|-------|
| Framework | pytest 9.0.2 (root `.venv`, Python 3.14.10 locally; CI/Docker is 3.12) |
| Config file | none — `api/tests/conftest.py` provides in-memory SQLite (`os.environ["DATABASE_URL"] = "sqlite://"` before app import [VERIFIED: api/tests/conftest.py:14]), autouse table-reset + rate-limiter reset, `db_session`/`client` fixtures |
| Quick run command | `cd api && ../.venv/bin/python -m pytest tests/test_sync.py tests/test_sync_daemon.py -q` (verified: 15 passed in 0.27 s for test_sync.py) |
| Full suite command | `cd api && ../.venv/bin/python -m pytest -q` |

### Phase Requirements → Test Map
| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| SYNC-01 | dump produces gz + header + `.sha256`; hash-of-file == sidecar == sync_state | unit | `pytest tests/test_dump_cc0.py -x` | ❌ Wave 0 |
| SYNC-01 | rejected discs excluded; chapters present in lines | unit | same file | ❌ Wave 0 |
| SYNC-02 | snapshot endpoint serves generated_at; 5-or-404 unchanged | unit | `pytest tests/test_sync.py::TestSyncSnapshot -x` | ✅ (extend) |
| SYNC-03 | bootstrap: empty-DB refusal; gate-1 hash fail → rollback empty; happy path sets last_seq=snapshot_seq; stale refused | unit (MagicMock httpx client / tmp gz in tmp_path) | `pytest tests/test_bootstrap.py -x` | ❌ Wave 0 |
| SYNC-03 | resume: 206 continuation appends; 200-with-offset restarts | unit (MockTransport) | same file | ❌ Wave 0 |
| SYNC-04 | out-of-order record dropped + warned, rest of batch applied, next pull re-pulls | unit | `pytest tests/test_sync_daemon.py -x -k out_of_order` | ❌ Wave 0 (extend) |
| SYNC-05 | backoff doubles to cap; ping on success; fail ping on freeze | unit (monkeypatch sleep + ping stub) | `pytest tests/test_sync_daemon.py -x -k backoff` | ❌ Wave 0 (extend) |
| SYNC-06 | head gains protocol_version+counts; diff/snapshot carry nested disc_set; daemon applies disc_set_id + chapters (WR-02) | unit | `pytest tests/test_sync.py tests/test_sync_daemon.py -x -k "head_counts or disc_set or chapters"` | ❌ Wave 0 (extend) |
| SYNC-07 | Caddyfile syntactically valid | manual/CI-check | `docker run --rm -v $PWD/Caddyfile:/etc/caddy/Caddyfile:ro -v $PWD/snapshots:/srv/snapshots:ro caddy:2 caddy validate --config /etc/caddy/Caddyfile` + `checkpoint:human-verify` for live URL (see Pitfall 7) | ❌ Wave 0 |
| SYNC-08 | monthly mode produces ndjson.gz + .dump + two sidecars (pg_dump subprocess mocked) | unit | `pytest tests/test_dump_cc0.py -x -k monthly` | ❌ Wave 0 |
| D-20 | sync-spec.md exists & schema tables match schemas.py | doc review (verifier plan) | manual checklist in plan verification | ❌ |

### Sampling Rate
- **Per task commit:** `cd api && ../.venv/bin/python -m pytest tests/test_sync.py tests/test_sync_daemon.py tests/test_dump_cc0.py tests/test_bootstrap.py -q`
- **Per wave merge:** `cd api && ../.venv/bin/python -m pytest -q` (full suite — conftest is global; watch for cross-fixture breakage)
- **Phase gate:** Full suite green + live bootstrap rehearsal on holodeck test DB (human checkpoint) before `/gsd-verify-work`

### Wave 0 Gaps
- [ ] `api/tests/test_dump_cc0.py` — covers SYNC-01, SYNC-08 (import via sys.path pattern from test_sync_daemon.py:15-20 after relocation to `api/scripts/`)
- [ ] `api/tests/test_bootstrap.py` — covers SYNC-03 (reuse `_make_diff_record` + `_mock_response` helpers; tmp_path gz fixtures built inline with gzip+json)
- [ ] Extend `api/tests/test_sync_daemon.py` — SYNC-04/05/06 daemon side (chapters apply, disc_set apply, out-of-order, ping hooks)
- [ ] Extend `api/tests/test_sync.py` — head counts/protocol_version, snapshot generated_at, nested disc_set in diff records
- [ ] No framework install needed; no PostgreSQL-specific test infra required (suite intentionally SQLite-based; pg_dump path is subprocess-mocked)

## Security Domain

### Applicable ASVS Categories
| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | no (sync endpoints intentionally unauthenticated CC0 reads, per spec §12.2) | unchanged rate limiting |
| V4 Access Control | yes (mirror mode) | existing `MirrorModeMiddleware` 405s all writes when `OVID_MODE=mirror` [VERIFIED: api/app/middleware.py:30-56]; daemon writes via DB, never HTTP, so bootstrap is unaffected |
| V5 Input Validation | yes | parse every NDJSON line through `SyncDiffRecord.model_validate` (Pydantic) rather than trusting raw dicts; reject unknown `protocol_version`; validate `generated_at` parses as ISO-8601 |
| V6 Cryptography | yes (integrity) | stdlib `hashlib.sha256` only; API field authoritative over sidecar (D-08) |
| V14 Build/Config | yes | ping URLs = secrets via env, never logged in full (log only the env var name); Caddy `hide` for any non-public files; snapshots dir served read-only |

### Known Threat Patterns for this stack
| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Tampered snapshot (MITM/corrupt mirror) | Tampering | sha256 gate before import (D-13) + HTTPS from Caddy/edge |
| Malicious `url` in snapshot response (path traversal / file:// exfil) | Tampering | fixed temp filename; http(s)-scheme allow-list on the URL before download |
| SQL injection via feed data | Tampering | all writes through SQLAlchemy ORM/parameterized (CLAUDE.md rule; `_find_or_create_*` pattern already parameterized) |
| Hostile mirror floods `/v1/sync/*` | DoS | existing slowapi `@limiter.limit(_dynamic_limit)` on all three routes — keep on changed routes |
| Leak of prod DB via GH workflow | Info disclosure | retire `cc0-dump.yml` or document rotation of `secrets.DATABASE_URL` (Pitfall 10) |

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | `python:3.12-slim` currently ships no pg_dump and Debian's postgresql-client may mismatch PG16 version rule (based on image layout + ecosystem reports, not a container run this session) | Pattern 1.8 | Low — recommended exec-into-db-container path works regardless |
| A2 | Row-count parity via three COUNT(*) per head poll is cheap at beta scale (no profile against real data) | Pattern 6 | Low — valkey caching fallback noted |
| A3 | Single-transaction import of the worst-case (250 MB / ~50k discs) completes in minutes on the db container (extrapolated, not benchmarked) | Pattern 3 | Medium — COPY escape hatch documented |
| A4 | No disc rows with `seq_num IS NULL` exist on canonical (schema allows NULL) | dump loop example | Medium — one null-seq disc silently excluded from snapshots; plan a pre-check query |
| A5 | holodeck ports 80/443 are not publicly reachable for snapshots.oviddb.org as today configured | Pitfall 7 | High either way — hence human checkpoint, both branches planned |
| A6 | Rejected-disc mirror rule = local delete (D-03 intent; CONTEXT doesn't state the daemon-side mechanism) | Pitfall 4 | Low — spec + one-line daemon rule |

## Open Questions (RESOLVED)

> Resolved 2026-11-29/30 by owner decisions recorded in 04-CONTEXT.md (post-research confirmations) and folded into plans 04-01…04-08. Original question text kept for provenance; each entry annotated with its resolution.

1. **How does snapshots.oviddb.org actually reach Caddy?** → **RESOLVED — owner decision 2 (2026-11-30):** snapshots.oviddb.org proxies through the existing redshirt nginx/certbot edge to Caddy on holodeck with `auto_https off` (TLS terminates at redshirt). Planned in 04-05 (behind-edge Caddyfile + vhost artifact + human-verify checkpoint) with the documented fallback branch (DNS direct to holodeck + auto_https on) if the edge change proves impossible.
   - What we know: prod chain is Cloudflare → redshirt(nginx, LE via certbot) → holodeck:8100/3100; existing A records point at redshirt [VERIFIED: docs/deployment.md:65-131,246-249]. Caddy auto-HTTPS needs DNS→Caddy + 80/443 [CITED: caddyserver.com/docs/automatic-https].
   - What's unclear: whether holodeck has its own public IP/port-forwarding (its name `holodeck.nomorestars.com` hints it may).
   - Recommendation: `checkpoint:human-verify` task before Caddy implementation; plan both branches (direct 80/443 vs `auto_https off` behind edge). Cloudflare also caches `.gz` downloads happily, a free CDN win either way.
2. **Nested `disc_set` vs new record type for set propagation** (Pitfall 2) → **RESOLVED — owner decision 1 (2026-11-30):** additive-optional nested `disc_set: {id, edition_name, total_discs}` object inside the disc record, upserted by canonical UUID. Locked in 04-01 (schema/builder, one-way wire contract) and 04-03 (`_find_or_create_disc_set` consumer). — research recommends nested; it's a one-way wire contract (D-01/D-21), so confirm with owner before first published snapshot. *(Confirmed — the one-way exemption is recorded in 04-CONTEXT.md.)*
3. **Retire `.github/workflows/cc0-dump.yml`?** → **RESOLVED — owner decision 3 (2026-11-30):** retire. Deletion executed by plan 04-08 Task 1 (with doc repointing and the DATABASE_URL secret-rotation instruction; T-04-04). D-04/D-07 replace its hosting target; leaving it running keeps a prod-DB credential on GH runners and publishes a second, divergent artifact stream. Recommendation: remove in this phase, note in changelog.
4. **Local `.venv` is Python 3.14, CLAUDE.md pins 3.12** → **RESOLVED — acknowledged out of scope (2026-11-30):** noted only; suite passes today. Flagged to the owner (slowapi asyncio deprecation warnings already visible) but no Phase 4 plan acts on it.

## Sources

### Primary (HIGH confidence)
- `api/app/routes/sync.py`, `api/app/sync.py`, `api/app/schemas.py`, `api/app/models.py`, `api/scripts/sync.py`, `api/tests/conftest.py`, `api/tests/test_sync.py`, `api/tests/test_sync_daemon.py`, `scripts/dump_cc0.py`, `docker-compose.yml`, `docker-compose.prod.yml`, `api/Dockerfile`, `api/requirements.txt`, `.github/workflows/cc0-dump.yml`, `docs/deployment.md`, `docs/OVID-technical-spec.md §12` — all read this session; line citations inline.
- caddyserver.com/docs/automatic-https + /docs/caddyfile/directives/file_server — fetched this session.
- developer.mozilla.org/en-US/docs/Web/HTTP/Guides/Range_requests — fetched this session (last modified 2026-07-28).
- python-httpx.org/quickstart/#streaming-responses — fetched this session.
- healthchecks.io/docs/ — fetched this session.
- docs.sqlalchemy.org/en/20/orm/queryguide/relationships.html — fetched this session (SQLAlchemy 2.0.58, 2026-11-16).

### Secondary (MEDIUM confidence)
- pg_dump-in-slim / apt-client version mismatch: websearch results (stackoverflow q/76048089; OpenWA commit 993c398) corroborating the pg client≥server rule.
- psycopg.org/docs/usage.html#copy — COPY/copy_expert availability (page not re-fetched this session; standard stable doc).

### Tertiary (LOW confidence)
- COUNT(*) cost and single-txn import timing estimates — extrapolated (see Assumptions A2/A3).

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH — no new dependencies; all in-repo values read from source this session
- Architecture: HIGH for code-side patterns; MEDIUM for hosting (network topology unconfirmed — Open Question 1)
- Pitfalls: HIGH — each derived from verbatim code read this session, except infra ones cited externally

**Research date:** 2026-11-29
**Valid until:** 2026-12-29 (stable stack; re-verify Caddy/httpx doc URLs if drift)
