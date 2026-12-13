# Data Dump Format Reference

OVID publishes CC0 1.0 public-domain database snapshots at `https://snapshots.oviddb.org/` on two cadences, conforming strictly to [Sync Protocol v1](sync-spec.md).

## Weekly NDJSON Snapshots

- **Path**: `/{year}/ovid-snapshot-{YYYYMMDD}.ndjson.gz` (plus `/latest` symlink)
- **Checksum sidecar**: `/{year}/ovid-snapshot-{YYYYMMDD}.ndjson.gz.sha256` (`sha256sum` format over compressed bytes)
- **Header line (line 1)**:
  ```json
  {"type": "snapshot_header", "protocol_version": 1, "snapshot_seq": 4200, "record_count": 512, "generated_at": "2026-12-07T03:10:00+00:00"}
  ```
- **Record lines (lines 2..N)**: One flat `SyncDiffRecord` JSON object per non-rejected disc, including nested `release` (singular object or `null`), `disc_set`, `titles`, `tracks`, and `chapters` (sorted deterministically by `seq_num`).

## Monthly Full Releases

- **PostgreSQL custom dump**: `/{year}/ovid-pgdump-{YYYYMM}.dump` + `.sha256` sidecar (`pg_dump -Fc`, excluding private user/auth and node-local operational tables: `users`, `user_oauth_links`, `pending_account_links`, `auth_codes`, `oauth_states`, `mastodon_oauth_clients`, `disc_edits`, `disc_votes`, and `federation_outbox`).
- **Retention**: 8 weekly snapshots + 12 monthly releases.

## Bootstrapping a Mirror

See [How to self-host an OVID mirror](self-hosting.md) and [Sync Protocol v1](sync-spec.md) for the 3-gate atomic `sync.py --bootstrap` workflow.
