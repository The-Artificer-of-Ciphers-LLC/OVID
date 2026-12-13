# ADR-0004: Federated Node Mode (`OVID_MODE=federated`)

- Status: Accepted
- Date: 2026-12-13

## Context

OVID previously supported three operating modes: `standalone` (isolated local writes, no upstream sync), `mirror` (read-only local copy pulling from canonical via [Sync Protocol v1](../sync-spec.md)), and `canonical` (the authoritative primary server at `oviddb.org`).

Self-hosters and community contributors who run local OVID instances (e.g., alongside [ARM](../arm-integration.md) on a home server or NAS) often want both:

1. **Local writes** — the ability to scan, submit, and edit discs locally even when offline or behind intermittent connectivity.
2. **Bi-directional synchronization** — pulling canonical updates while pushing local contributions upstream so the broader community benefits.

Introducing bi-directional sync must preserve Sync Protocol v1 (`protocol_version = 1`) compatibility on the canonical server, avoid split-brain state, and give operators clear visibility and control when a local submission conflicts with canonical state.

## Decision

Introduce a fourth operating mode, `OVID_MODE=federated`, implementing a **push-then-pull** synchronization model backed by a durable local `federation_outbox` table and **canonical-wins** conflict resolution.

### 1. Local Outbox (`federation_outbox`) & Node Origin

- Federated nodes accept local disc writes (`POST /v1/disc`, edits) just like `standalone` nodes, while also enqueuing outbound operations in the `federation_outbox` table.
- Each node identifies its local origin using `local_<install_uuid>`, derived from the persistent `install_uuid` stored in `sync_state`.
- `federation_outbox` is node-local operational state and is excluded from public monthly `pg_dump` exports alongside `disc_edits`, `disc_votes`, and user/auth tables.

### 2. Push-then-Pull Sync Cycle (`protocol_version = 1`)

Each sync cycle (`api/scripts/sync.py`) in `OVID_MODE=federated` runs in two ordered phases:

1. **Push phase**: Reads pending items from `federation_outbox` and submits them to the upstream canonical server (`SYNC_SOURCE_URL`) authenticated with `SYNC_UPSTREAM_TOKEN`. Operators can also trigger only this phase via `sync.py --push-only`.
2. **Pull phase**: Runs the standard Sync Protocol v1 (`protocol_version = 1`) incremental pull (`/v1/sync/head`, `/v1/sync/diff`) from `SYNC_SOURCE_URL`.

Running **push before pull** ensures that accepted local submissions receive their canonical sequence numbers and are reconciled during the immediately following pull phase. Every request carries `User-Agent: ovid-sync-daemon/0.4.0 (federated; <install_uuid>)`.

### 3. Conflict Handling & Retry Semantics

Upstream responses during the push phase are classified deterministically:

| Upstream Response | Outbox Item State | Behavior |
|---|---|---|
| `200` / `201` (accepted, not disputed) | `synced` | Push succeeded; canonical state will be confirmed on pull. |
| `200` with `status: "disputed"` | `conflict` | Canonical already has a conflicting record; flagged for operator review. |
| `400`, `409`, `422` | `conflict` | Permanent client/validation/conflict rejection; flagged for operator review. |
| `401`, `403`, `429`, `5xx` (or network/timeout error) | `pending` (retry) | Transient or auth/rate-limit failure; retained in `federation_outbox` for automatic retry on subsequent cycles. |

### 4. Canonical-Wins Resolution

When a local record conflicts with canonical state during the pull phase, **canonical wins**: the canonical record overwrites the local copy so the federated node converges to canonical truth, while the conflicting outbox entry remains in `"conflict"` status for operator inspection.

### 5. Operator Review Endpoints

Privileged node operators (`editor` or `admin` role) can inspect and manage `federation_outbox` items via the REST API:

- `GET /v1/federation/outbox` — list outbox items (filterable by status, e.g. `pending`, `conflict`, `synced`, `dismissed`).
- `POST /v1/federation/outbox/{item_id}/retry` — reset a `conflict` item back to `pending` so the next sync cycle re-attempts pushing it.
- `POST /v1/federation/outbox/{item_id}/dismiss` — mark a `conflict` item as `dismissed` when the operator accepts the canonical state.

All `/v1/federation/*` endpoints return `404` (`federation_disabled`) when `OVID_MODE` is not `federated`.

## Consequences

- **Sync Protocol v1 compatibility**: Canonical servers require no breaking protocol changes (`protocol_version = 1` remains unchanged for pulls; pushes use standard authenticated API endpoints).
- **No silent data loss**: Rejected or disputed local submissions are preserved in `federation_outbox` as `"conflict"` until an operator retries or dismisses them, even as canonical-wins keeps the local catalog consistent.
- **Token management**: Federated nodes require a valid `SYNC_UPSTREAM_TOKEN` for pushing; if the token expires or is revoked (`401`/`403`), items stay `pending` for retry without data loss.

## Related Documentation

- [How to run a federated node](../federation.md)
- [How to self-host an OVID mirror](../self-hosting.md)
- [Sync Protocol v1 Specification](../sync-spec.md)
- [REST API Reference](../api-reference.md)
- [Data Dump Format](../dump-format.md)
