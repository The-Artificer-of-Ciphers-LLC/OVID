# How to run a federated node

Run your own OVID node in **federated mode** (`OVID_MODE=federated`) to accept local disc submissions and edits while staying synchronized with the canonical community database (`api.oviddb.org`).

Unlike `mirror` mode (which is read-only) and `standalone` mode (which never syncs), a federated node uses a **push-then-pull** cycle: local writes are queued in `federation_outbox` (`local_<install_uuid>`), pushed upstream using your `SYNC_UPSTREAM_TOKEN`, and reconciled against canonical updates via [Sync Protocol v1](sync-spec.md).

---

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/) (`24.0+`) and Docker Compose (`v2.0+`)
- An OVID account and API token on the upstream canonical server (`https://api.oviddb.org`) for `SYNC_UPSTREAM_TOKEN`
- Familiarity with [How to self-host an OVID mirror](self-hosting.md)

---

## 1. Configure environment variables

Clone the repository and copy `.env.example` if you have not already:

```bash
git clone https://github.com/The-Artificer-of-Ciphers-LLC/OVID.git
cd OVID
cp .env.example .env
```

Edit `.env` and configure federated mode:

```bash
# Required — the API refuses to boot without this
OVID_ENV=development

# Enable bi-directional federated mode
OVID_MODE=federated

# Upstream canonical server to push to and pull from
SYNC_SOURCE_URL=https://api.oviddb.org

# Upstream bearer token used to authenticate pushed submissions/edits
SYNC_UPSTREAM_TOKEN=your_upstream_api_token_here

# How often the sync daemon runs push-then-pull (in minutes)
SYNC_INTERVAL_MINUTES=60

# Database credentials (change in production)
OVID_DB_PASSWORD=change_me_to_something_secure
```

> **Note:** Keep `SYNC_UPSTREAM_TOKEN` secret. If it is missing or invalid (`401`/`403`), outbound items remain `pending` in `federation_outbox` and will retry on future cycles.

---

## 2. Start the federated stack

Start the services with the `federated` Compose profile:

```bash
docker compose --profile federated up -d
```

Run database migrations to ensure all 21 tables (including `federation_outbox`) are created:

```bash
docker compose exec api alembic upgrade head
```

Verify the API and sync worker are running:

```bash
curl http://localhost:8000/health
docker compose --profile federated logs sync --tail 20
```

---

## 3. Run a manual push-only sync

By default, the `sync` service runs a **push-then-pull** cycle on `SYNC_INTERVAL_MINUTES`. To push queued local changes upstream immediately without running a pull:

```bash
docker compose exec sync python scripts/sync.py --push-only
```

---

## 4. Review and resolve outbox conflicts

When the upstream server returns `200` with `status: "disputed"`, or `400`, `409`, or `422`, the outbox item transitions to `"conflict"`. Under **canonical-wins** resolution, the local catalog adopts the canonical record on pull, while the outbox item stays in `"conflict"` for operator review.

Transient errors (`401`, `403`, `429`, `5xx`) remain `"pending"` and retry automatically.

### List outbox items

Authenticate as an `editor` or `admin` user and query `/v1/federation/outbox`:

```bash
curl -H "Authorization: Bearer $LOCAL_EDITOR_TOKEN" \
  "http://localhost:8000/v1/federation/outbox?status=conflict"
```

### Retry a conflict

If you resolved an upstream issue (or fixed credentials/state) and want the next sync cycle to re-attempt pushing item `{item_id}`:

```bash
curl -X POST -H "Authorization: Bearer $LOCAL_EDITOR_TOKEN" \
  "http://localhost:8000/v1/federation/outbox/{item_id}/retry"
```

### Dismiss a conflict

If you accept the canonical version and want to clear the conflict from the active queue:

```bash
curl -X POST -H "Authorization: Bearer $LOCAL_EDITOR_TOKEN" \
  "http://localhost:8000/v1/federation/outbox/{item_id}/dismiss"
```

> **Note:** Calling `/v1/federation/*` when `OVID_MODE` is not `federated` returns `404` (`federation_disabled`).

---

## Related Documentation

- [ADR-0004: Federated Node Mode](adr/0004-federated-node-mode.md) — architecture, conflict states, and canonical-wins rationale
- [How to self-host an OVID mirror](self-hosting.md) — operating modes comparison and read-only mirror setup
- [Sync Protocol v1 Specification](sync-spec.md) — `protocol_version = 1` wire protocol and `User-Agent` format
- [REST API Reference](api-reference.md) — `/v1/federation/outbox` endpoints
