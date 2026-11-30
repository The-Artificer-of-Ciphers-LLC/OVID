# Phase 4: Sync Protocol & Mirror Hardening - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-11-29
**Phase:** 04-sync-protocol-mirror-hardening
**Areas discussed:** Snapshot generation & contents; Snapshot hosting & retention; Mirror bootstrap UX; Ordering policy & chapter-sync gap; sync-spec.md scope; Failure alerting; Integrity cross-check; Mirror visibility

---

## Snapshot generation & contents

| Option | Description | Selected |
|--------|-------------|----------|
| Diff-feed records | One disc record per line, nested titles/tracks/chapters; bootstrap reuses daemon import path; MusicBrainz precedent; snapshot_seq header line | ✓ |
| Raw table rows | Type-tagged rows per table; smaller files, second import path, FK ordering | |
| Hybrid | Feed discs + raw rows for releases/disc_sets | |

**User's choice:** Diff-feed records
**Notes:** Research pass surfaced MusicBrainz JSONL dumps (denormalized for easy import, sequence embedded, SHA256SUMS verification).

| Option | Description | Selected |
|--------|-------------|----------|
| CC0 metadata only | releases + disc_sets + discs + titles + tracks + chapters; no users/edits/disputes/auth | ✓ |
| Metadata + anon counts | Plus anonymised submitter/verifier counts per disc | |
| Full history minus auth | Plus edit history for provenance; bigger, attribution questions | |

**User's choice:** CC0 metadata only

| Option | Description | Selected |
|--------|-------------|----------|
| Weekly snapshot + monthly dump | Weekly .ndjson.gz for fast bootstrap + formal monthly CC0 release; API points at newest | ✓ |
| Monthly only | Matches SC4 wording; stale bootstraps + big diff replay | |
| Daily | Tech-spec wording; most disk/bandwidth | |

**User's choice:** Weekly snapshot + monthly dump (resolves ROADMAP-SC4-vs-tech-spec contradiction)

| Option | Description | Selected |
|--------|-------------|----------|
| Script + host cron | api/scripts/dump_cc0.py via docker compose run under host cron/systemd-timer; logs to host | ✓ |
| Sidecar container | Dedicated scheduled container | |
| Lazy generate-on-read | Generate when snapshot endpoint hits stale artifact | |

**User's choice:** Script + host cron

## Snapshot hosting & retention

| Option | Description | Selected |
|--------|-------------|----------|
| Caddy | New container on holodeck; automatic LE certs; ~5-line Caddyfile | ✓ |
| nginx + certbot | 2x static throughput headroom; own cert renewal | |
| Existing redshirt proxy | Extend whatever already fronts the stack | |

**User's choice:** Caddy — **resolves the STATE.md pending hosting blocker**
**Notes:** 2026 research consensus: Caddy for new single-host deployments; nginx's static edge irrelevant at single-digit-MB snapshot scale.

| Option | Description | Selected |
|--------|-------------|----------|
| Dated dirs + latest alias | /YYYY/ovid-snapshot-YYYYMMDD.ndjson.gz + /latest; keep 8 weekly + 12 monthly cron-deleted | ✓ |
| Latest-only | One stable URL; no rollback/audit trail | |
| Keep everything | Unbounded disk | |

**User's choice:** Dated dirs + latest alias

| Option | Description | Selected |
|--------|-------------|----------|
| NDJSON + pg_dump | Monthly artifact ships both; same NDJSON builder; both checksummed in sync_state | ✓ |
| NDJSON only | One format; defer pg_dump | |
| pg_dump only | Monthly = pg only; two readers needed | |

**User's choice:** NDJSON + pg_dump (keeps SYNC-08 wording literal for the monthly release)

| Option | Description | Selected |
|--------|-------------|----------|
| SHA256 sidecars | .sha256 at same URL + API sha256 field; curl+sha256sum verification | ✓ |
| SHA256 + GPG | Plus detached signatures; key-management burden | |
| API checksum only | URL-alone downloaders can't self-verify | |

**User's choice:** SHA256 sidecars

## Mirror bootstrap UX

| Option | Description | Selected |
|--------|-------------|----------|
| sync.py --bootstrap | Fetch snapshot metadata → verify → import → set last_synced_seq → daemon loop; one command | ✓ |
| Separate bootstrap.py | Clear one-time vs steady-state split; two commands | |
| Auto-detect empty DB | Zero flags; silent-wipe risk | |

**User's choice:** sync.py --bootstrap

| Option | Description | Selected |
|--------|-------------|----------|
| Refuse on non-empty | Abort if any disc rows; no --force footgun | ✓ |
| Confirm-then-wipe | Interactive prompt; needs no-tty fallback | |
| Always wipe first | Destructive by default | |

**User's choice:** Refuse on non-empty

| Option | Description | Selected |
|--------|-------------|----------|
| Transactional all-or-nothing | Resumable download (HTTP Range) + single-transaction import; rollback to empty on failure | ✓ |
| Batched resumable import | Per-batch commits + import cursor; half-imported state cleanup | |
| Crash = manual redo | Operator deletes DB and reruns | |

**User's choice:** Transactional all-or-nothing (5–250MB snapshots fit one transaction comfortably)

| Option | Description | Selected |
|--------|-------------|----------|
| Three gates | SHA256 pre-import → row-count match vs header → last_synced_seq set only after both | ✓ |
| Checksum only | Skip row-count cross-check | |
| Three gates + spot hashes | Plus random per-record sampling | |

**User's choice:** Three gates

## Ordering policy & chapter-sync gap

| Option | Description | Selected |
|--------|-------------|----------|
| Drop record + re-pull | Discard out-of-order record, warn, finish batch, re-pull next cycle | ✓ |
| Drop batch + backoff | Atomic batches; persistent bad record wedges mirror | |
| Stop daemon | Hardest signal, worst availability | |

**User's choice:** Drop record + re-pull (SYNC-04 semantics)

| Option | Description | Selected |
|--------|-------------|----------|
| Amend requirement wording | SC3/SYNC-06 reworded to "sync-tracked tables appear in feed (chapters nested per Phase 3 D-06)"; no migration | ✓ |
| Add seq_num column | Literal compliance; redundant column + write-path stamping | |
| Wording + sync-spec definition | Amendment formalized in sync-spec.md section | |

**User's choice:** Amend requirement wording (Phase 3 D-06 nested inheritance holds; wording fix happens at planning time)

| Option | Description | Selected |
|--------|-------------|----------|
| Wholesale replace | Chapters join _replace_titles delete-and-reinsert; deletions propagate; fixes WR-02 in one path | ✓ |
| Upsert, never delete | Preserves local state; diverges from canonical | |

**User's choice:** Wholesale replace

| Option | Description | Selected |
|--------|-------------|----------|
| Exclude rejected | Snapshots skip status=rejected (API doesn't serve them); disputed included | ✓ |
| Include all statuses | Faithful DB copy; mirrors diverge from API behavior | |
| Verified only | Hides normal unverified submissions from mirrors | |

**User's choice:** Exclude rejected

## sync-spec.md scope

| Option | Description | Selected |
|--------|-------------|----------|
| Phase 4 deliverable | Normative semantics written while decisions fresh; Phase 7 guide links it | ✓ |
| Defer to Phase 7 | Code-only phase; implementers work from code meanwhile | |

**User's choice:** Phase 4 deliverable

| Option | Description | Selected |
|--------|-------------|----------|
| Normative v1 spec | must/shall language: schemas, seq rules, bootstrap handshake, error contract, layout, sidecars, rejected-exclusion | ✓ |
| Informal overview | Explanatory, non-normative | |

**User's choice:** Normative v1 spec

| Option | Description | Selected |
|--------|-------------|----------|
| Explicit version field | protocol_version: 1 in snapshot header + /v1/sync/head; mismatched mirrors refuse feed | ✓ |
| URL prefix only | /v1 is the whole story | |

**User's choice:** Explicit version field

## Failure alerting

| Option | Description | Selected |
|--------|-------------|----------|
| Hosted dead-man switch | healthchecks.io-style pings: dump on success (weekly+grace), daemon per cycle, fail URL on drift/explicit errors | ✓ |
| Staleness fields only | sync_state timestamps + head exposure; nobody notified | |
| Self-hosted monitor | Healthchecks/Uptime Kuma on holodeck; shares failure domain | |

**User's choice:** Hosted dead-man switch
**Notes:** Research: heartbeat/dead-man-switch is the consensus fix for silent cron failure; hosted checker keeps the failure domain separate from holodeck.

| Option | Description | Selected |
|--------|-------------|----------|
| Refuse stale snapshots | Bootstrap/daemon refuse snapshots > 14 days old (configurable) | ✓ |
| Report staleness, never refuse | Trust the dead-man switch to catch dead crons | |

**User's choice:** Refuse stale snapshots

## Integrity cross-check

| Option | Description | Selected |
|--------|-------------|----------|
| Row-count parity per cycle | Local vs canonical counts (new optional field on /v1/sync/head) after each cycle | ✓ |
| Seq-only, no cross-check | Monotonic seq + bootstrap gates only | |
| Counts + record sampling | Plus nightly ~20-disc field comparison | |

**User's choice:** Row-count parity per cycle

| Option | Description | Selected |
|--------|-------------|----------|
| Freeze + alert | Stop applying diffs at last known-good, ping fail URL; operator picks re-bootstrap vs backfill | ✓ |
| Warn and continue | Keep syncing through drift | |
| Auto re-bootstrap | Self-heal via wipe-and-reimport; destructive | |

**User's choice:** Freeze + alert — "a mirror serving knowingly-divergent data is worse than a stale one"

## Mirror visibility

| Option | Description | Selected |
|--------|-------------|----------|
| UA convention + logs | ovid-sync-daemon/<ver> (mirror; install-uuid) UA logged on /v1/sync/* | ✓ |
| Registration endpoint | New table/endpoint/abuse surface for mirror_count + revocation | |
| No visibility | Canonical blind to mirror pulls | |

**User's choice:** UA convention + logs

## Claude's Discretion

gzip level and header-line field naming; install-uuid format; grace-period/parity-tolerance tuning; Caddyfile specifics (caching headers, /latest rewrite); retention cron mechanics; snapshot/bootstrap test fixture design.

## Deferred Ideas

- Mirror registration endpoint + `mirror_count` + revocation — roadmap backlog if mirrors multiply
- Per-record spot-hash sampling beyond counts — revisit only if counts-evasion drift appears
- Getting-started guide / one-command installer — Phase 7
- Multi-language chapter names — still deferred from Phase 3
