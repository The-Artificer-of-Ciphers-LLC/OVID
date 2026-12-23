# How to set up a local OVID development environment

Follow these steps to set up a local development environment for the API server, `ovid-client`, Web UI, and ARM integration.

## Prerequisites

- **Python 3.11+** (`3.12+` recommended)
- **Node.js 24+** (for `web/`)
- [Docker](https://docs.docker.com/get-docker/) and Docker Compose (`v2.0+`)
- Git

## Repository Layout

```
OVID/
├── api/            ← FastAPI server, Alembic migrations, sync/dump scripts, tests
├── ovid-client/    ← Python fingerprinting library, CLI (`ovid`), tests
├── web/            ← Next.js 16 Web UI + Vitest tests
├── arm/            ← ARM Docker shim + tests
├── tests/          ← Cross-package E2E tests
├── deploy/         ← Production Caddyfile, dump/backup scripts
├── loadtest/       ← Locust load-test suite
├── qa/replication/ ← 10-node isolated SQL replication QA stack and 8-scenario runner
├── docs/           ← MkDocs documentation
└── docker-compose.yml
```

## 1. Clone and create a virtual environment

```bash
git clone https://github.com/The-Artificer-of-Ciphers-LLC/OVID.git
cd OVID
python3 -m venv .venv
source .venv/bin/activate
```

## 2. Install Python and Node dependencies

```bash
cd ovid-client && pip install -e '.[dev]' && cd ..
pip install -r api/requirements.txt
pip install pytest httpx
cd web && npm ci && cd ..
```

## 3. Start PostgreSQL and run migrations

```bash
cp .env.example .env
docker compose up -d db
docker compose exec db psql -U ovid -c "SELECT 1"
cd api
DATABASE_URL=postgresql://ovid:ovidlocal@localhost:5432/ovid alembic upgrade head
cd ..
```

This creates all 22 database tables.

## 4. Start the API server

Either via Docker:

```bash
docker compose up -d api
```

Or directly for local debugging (`OVID_SECRET_KEY` must be at least 32 bytes):

```bash
cd api
DATABASE_URL=postgresql://ovid:ovidlocal@localhost:5432/ovid \
OVID_SECRET_KEY=dev-secret-change-in-production-32b \
OVID_ENV=development \
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

## 5. Run the test suites

```bash
cd ovid-client && python -m pytest tests/ -v && cd ..
cd api && python -m pytest tests/ -v && cd ..
PYTHONPATH=api python -m pytest tests/ -v
PYTHONPATH=. python -m pytest arm/tests -v
cd web && npx vitest run && cd ..
```

API tests use an in-memory SQLite database — no running PostgreSQL required.

### Run the 10-node replication QA suite

To run the isolated 10-node replication, snapshot bootstrap, federation, and Tier-2 cascade mirror QA harness (zero host port bindings):

```bash
docker compose -f qa/replication/docker-compose.repl-qa.yml up -d --build
docker compose -f qa/replication/docker-compose.repl-qa.yml --profile runner run --rm qa-runner
docker compose -f qa/replication/docker-compose.repl-qa.yml down -v
```

See [`qa/replication/README.md`](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/blob/main/qa/replication/README.md) for cluster topology details.

## Related Documentation

- [CLI Reference (`ovid-client`)](cli-reference.md) — CLI commands, flags, and `OVID_API_URL` (default `https://api.oviddb.org`)
- [How to configure OAuth and authentication](auth-setup.md) — `OVID_ENV` and OAuth provider environment variables
- [API Reference](api-reference.md) — REST endpoints and schemas
- [Tutorial: Run OVID locally with Docker Compose](docker-quickstart.md)
