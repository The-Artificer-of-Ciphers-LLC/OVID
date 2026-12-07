# Data Dump Format Reference

OVID publishes CC0 1.0 public-domain database snapshots at `https://snapshots.oviddb.org/` on two cadences, conforming strictly to [Sync Protocol v1](sync-spec.md).

## Weekly NDJSON Snapshots

- **Path**: `/{year}/ovid-snapshot-{YYYYMMDD}.ndjson.gz` (plus `/latest` symlink)
- **Checksum sidecar**: `/{year}/ovid-snapshot-{YYYYMMDD}.ndjson.gz.sha256` (`sha256sum` format over compressed bytes)
- **Header line (line 1)**:
  ```json
  {"protocol_version": 1, "snapshot_seq": 4200, "record_count": 512, "generated_at": "2026-12-07T03:10:00+00:00"}
  ```
- **Record lines (lines 2..N)**: One flat `SyncDiscRecord` JSON object per non-rejected disc, including nested `releases[0]`, `disc_set`, `titles`, `tracks`, and `chapters` (sorted deterministically by `seq_num`).

## Monthly Full Releases

- **PostgreSQL custom dump**: `/{year}/ovid-pgdump-{YYYYMM}.dump` + `.sha256` sidecar (`pg_dump -Fc`, excluding private user/auth tables).
- **Retention**: 8 weekly snapshots + 12 monthly releases.

## Bootstrapping a Mirror

See [Self-Hosting Guide](self-hosting.md) and [Sync Protocol v1](sync-spec.md) for the 3-gate atomic `sync.py --bootstrap` workflow.
