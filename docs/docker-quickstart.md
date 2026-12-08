# Tutorial: Run OVID locally with Docker Compose

In this tutorial, we will start a local OVID stack with Docker Compose, initialize the PostgreSQL database, seed a sample disc, and query it through the API and Web UI.

## Prerequisites

- [Docker](https://docs.docker.com/get-docker/) and Docker Compose (`v2.0+`)
- Git

## 1. Clone and configure

Clone the repository and copy the example environment file:

```bash
git clone https://github.com/The-Artificer-of-Ciphers-LLC/OVID.git
cd OVID
cp .env.example .env
```

`.env.example` sets `OVID_ENV=development` and a development `OVID_SECRET_KEY` (35 bytes) so the API starts immediately without further edits.

## 2. Start the stack

Start all four services (`db`, `api`, `snapshots`, and `web`):

```bash
docker compose up -d
```

Check that the containers are running and `db` is healthy:

```bash
docker compose ps
```

You will see `ovid-db-1` (`healthy`), `ovid-api-1` (`Up`), `ovid-snapshots-1` (`Up`), and `ovid-web-1` (`Up`).

## 3. Initialize the database and seed a disc

Run the Alembic migrations to create all 19 database tables:

```bash
docker compose exec api alembic upgrade head
```

You will see Alembic log lines ending with the latest revision (`900000000013`).

Now seed the sample disc (*The Matrix*, 1999):

```bash
docker compose exec api python scripts/seed.py
```

The script prints the seeded disc fingerprint (`dvd1-matrix-1999-r1-us`) and exits `0`.

## 4. Query the API and Web UI

Verify the API health endpoint and look up the seeded disc:

```bash
curl http://localhost:8000/health
```

Expected output:

```json
{"status":"ok"}
```

Now fetch the seeded disc metadata:

```bash
curl http://localhost:8000/v1/disc/dvd1-matrix-1999-r1-us
```

You will receive a JSON response with `"title": "The Matrix"`, `"year": 1999`, `"status": "verified"`, and nested `titles` and `tracks`.

Open [http://localhost:3000](http://localhost:3000) in your browser to browse the seeded disc in the Web UI, or open [http://localhost:8000/docs](http://localhost:8000/docs) for the interactive OpenAPI explorer.

## 5. Clean up

When you are finished, stop the stack:

```bash
docker compose down        # stop containers and keep database volume
docker compose down -v     # stop containers and delete database volume
```

## Next Steps

- [API Reference](api-reference.md) — all endpoints, request/response schemas, and rate limits
- [How to set up a local OVID development environment](getting-started-dev.md) — run tests and edit code locally
- [How to submit discs to OVID](submitting-discs.md) — scan and submit physical discs or ISOs
