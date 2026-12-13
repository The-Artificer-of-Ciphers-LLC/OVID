# OVID Replication QA Stack

Isolated multi-node Docker Compose stack for end-to-end replication, snapshot bootstrap, federation, and cascade mirror QA.

## Topology

All containers run on an isolated bridge network (`ovid-repl-qa-net`) with **zero host port bindings**, preventing collisions with production or staging ports (`3000`, `3100`, `3200`, `5432`, `6379`, `8000`, `8100`, `8101`, `8200`).

| Role | DB Service | API Service | `OVID_MODE` | Upstream / Snapshot |
| :--- | :--- | :--- | :--- | :--- |
| Primary | `primary-db` | `primary-api` | `standalone` | `SNAPSHOT_BASE_URL=http://primary-snapshots` |
| Snapshot Origin | — | `primary-snapshots` (`caddy:2.10-alpine`) | — | Serves `snapshots_data` over `:80` |
| Mirrors (×5) | `mirror-{1..5}-db` | `mirror-{1..5}-api` | `mirror` | `SYNC_SOURCE_URL=http://primary-api:8000` |
| Federated (×3) | `fed-{1..3}-db` | `fed-{1..3}-api` | `federated` | `SYNC_SOURCE_URL=http://primary-api:8000` |
| Cascade Mirror | `cascade-1-db` | `cascade-1-api` | `mirror` | `SYNC_SOURCE_URL=http://mirror-1-api:8000` |
| QA Runner | — | `qa-runner` (`runner` profile) | — | Runs `/qa/run_qa.py` inside `ovid-repl-qa-net` |

### Key Design Details

- **Single shared API image:** `primary-api` builds `ovid-repl-qa-api:local` from `../../api`; all other API containers and `qa-runner` reuse that image.
- **Ephemeral Postgres instances:** All 10 `postgres:16-alpine` containers use `tmpfs` (`/var/lib/postgresql/data`) and low-memory tuning (`shared_buffers=32MB`, `max_connections=50`) so the full 21+ container stack starts quickly and leaves no stale state on teardown.
- **Caddy snapshot origin:** `qa/replication/Caddyfile` disables `auto_https` and serves `/srv/snapshots` over plain HTTP `:80` with `no-cache` on `/latest*`.

## Usage

From the repository root (or `qa/replication/`):

```bash
# 1. Build the shared API image and start the 10-node cluster + Caddy
docker compose -f qa/replication/docker-compose.repl-qa.yml up -d --build

# 2. Run the QA suite inside the isolated network
docker compose -f qa/replication/docker-compose.repl-qa.yml --profile runner run --rm qa-runner

# 3. Tear down containers, network, and snapshot volume
docker compose -f qa/replication/docker-compose.repl-qa.yml down -v
```

### Tier-2 Cascading Replication (Scenario 7 & 10/10 Parity)

- `cascade-1` replicates from `mirror-1` (`SYNC_SOURCE_URL=http://mirror-1-api:8000`).
- Synced mirrors advertise `effective_head_seq` (`max(global_seq, sync_state.last_seq)`) on `GET /v1/sync/head` and in CC0 snapshot headers without minting local `GlobalSeq` values, allowing `cascade-1` to pull diffs from `mirror-1` and achieve full 10/10 SQL server parity across the cluster.
