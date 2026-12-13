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

# 2. Run the QA suite inside the isolated network (14 scenarios)
docker compose -f qa/replication/docker-compose.repl-qa.yml --profile runner run --rm qa-runner

# Optional: run multiple soak/chaos iterations of Scenarios 9-14 after baseline Scenarios 1-8
docker compose -f qa/replication/docker-compose.repl-qa.yml --profile runner run --rm qa-runner python3 /qa/run_qa.py --iterations 3

# 3. Tear down containers, network, and snapshot volume
docker compose -f qa/replication/docker-compose.repl-qa.yml down -v
```

### Scenarios

- **1–8 (Baseline):** Boot & schema check, direct delta fan-out (`mirror-1..3`), CC0 snapshot & bootstrap (`mirror-4..5`), federated push-then-pull (`fed-1..3`), conflict detection & canonical-wins, auth failure recovery & idempotency, Tier-2 cascading replication (`cascade-1`), and 20-disc concurrent burst with 10-node parity matrix.
- **9 (Multi-Iteration Soak & Mutation Chaos):** 3 internal iterations submitting new discs across `primary` + `fed-1..3`, mutating an existing disc's metadata and chapter on `primary`, running Tier-1 + Tier-2 sync twice for idempotency, and asserting 10/10 SQL parity after every iteration.
- **10 (Schema-Skew Corruption Guard):** Downgrades `mirror-5` to `900000000012`, submits a disc with `disc_side=1`, `aspect_ratio="16:9"`, and mapped TV episodes on `primary`, verifies `sync.py --once` refuses non-zero (`sync_refused_local_schema_mismatch` / `SchemaVersionError`) with zero corruption, then runs `alembic upgrade head` and verifies clean catch-up to `PARITY_OK`.
- **11 (Upstream Seq Regression Freeze & `--unfreeze` Recovery):** Bumps `mirror-3` `last_seq` past `primary`, verifies `upstream seq regression` freeze and diff refusal, restores `last_seq`, and verifies `--unfreeze` recovery to `PARITY_OK`.
- **12 (Parity Drift Freeze & Recovery):** Deletes 1 disc row directly on `mirror-2`, verifies 3-strike freeze (`parity mismatch 3 consecutive cycles`), verifies diff refusal while frozen, and heals via `last_seq=0` + `--unfreeze`.
- **13 (Concurrent Sync Lock Contention):** Launches 3 simultaneous `sync.py --once` processes against `mirror-4` during a 5-disc burst and asserts all exit `0` with PostgreSQL advisory lock protection and zero duplicates.
- **14 (Tier-2 Cascading Rejection Tombstone & Final 10-Node Parity Matrix):** Marks a disc `status="rejected"` on `primary`, syncs Tier-1 and Tier-2 `cascade-1`, asserts hard-deletion and `sync_tombstones` rows on both `mirror-1` and `cascade-1`, and prints the final 10/10 SQL parity matrix.

CLI options:
- `--iterations N` (default `1`): number of times to execute Scenarios 9–14 after baseline Scenarios 1–8.

### Tier-2 Cascading Replication (Scenario 7 & 10/10 Parity)

- `cascade-1` replicates from `mirror-1` (`SYNC_SOURCE_URL=http://mirror-1-api:8000`).
- Synced mirrors advertise `effective_head_seq` (`max(global_seq, sync_state.last_seq)`) on `GET /v1/sync/head` and in CC0 snapshot headers without minting local `GlobalSeq` values, allowing `cascade-1` to pull diffs from `mirror-1` and achieve full 10/10 SQL server parity across the cluster.
