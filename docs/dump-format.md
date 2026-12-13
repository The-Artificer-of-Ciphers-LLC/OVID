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
- **Retention**: 8 weekly snapshots + 12 monthly releases. When `dump_cc0.py --retain` prunes an expired weekly or monthly artifact, it also deletes its `.sha256` and `.sig.json` sidecars if present.

## Detached Hybrid Signature Sidecars (`.sig.json`)

When snapshot signing is configured (`OVID_SIGNING_MLDSA87_KEY_PATH` and `OVID_SIGNING_ED25519_KEY_PATH`), each weekly `.ndjson.gz` and monthly `.dump` artifact is accompanied by an optional `<artifact>.sig.json` detached hybrid **FIPS 204 `ML-DSA-87+Ed25519`** signature envelope alongside `.sha256`:

```json
{
  "version": 1,
  "algorithm": "ML-DSA-87+Ed25519",
  "key_id": "ovid-snapshot-v1",
  "signed_at": "2026-12-12T00:00:00Z",
  "filename": "ovid-snapshot-20261212.ndjson.gz",
  "sha256": "<lowercase 64-char hex sha256 of raw file bytes>",
  "mldsa87_sig": "<base64 of raw ML-DSA-87 signature over raw file bytes>",
  "ed25519_sig": "<base64 of raw Ed25519 signature over raw file bytes>"
}
```

| Field | Type | Description |
|---|---|---|
| `version` | integer | Envelope format version (`1`). |
| `algorithm` | string | Always `"ML-DSA-87+Ed25519"`. |
| `key_id` | string | Signing key identifier (defaults to `"ovid-snapshot-v1"` via `OVID_SIGNING_KEY_ID`). |
| `signed_at` | string | ISO-8601 UTC signing timestamp. |
| `filename` | string | Basename of the signed artifact. |
| `sha256` | string | Lowercase 64-char hex SHA-256 digest of the raw artifact bytes. |
| `mldsa87_sig` | string | Base64-encoded raw `ML-DSA-87` signature over the raw artifact bytes. |
| `ed25519_sig` | string | Base64-encoded raw `Ed25519` signature over the raw artifact bytes. |

## Bootstrapping a Mirror

See [How to self-host an OVID mirror](self-hosting.md) and [Sync Protocol v1](sync-spec.md) for the atomic `sync.py --bootstrap` workflow (including Gate 0 hybrid signature verification and Gates 1–3).
