# How to deploy OVID

This guide shows you how to deploy the OVID stack (API, web UI, PostgreSQL, Redis, and Caddy snapshots) in development, staging, and production environments.

## Environments

| Environment | API URL | Web URL | Host | Notes |
|---|---|---|---|---|
| Development | `http://localhost:8000` | `http://localhost:3000` | holodeck (LAN) | Direct port access, hot-reload |
| Production | `https://api.oviddb.org` | `https://oviddb.org` | holodeck → redshirt → Cloudflare | Reverse-proxied, `Full (strict)` TLS |
| Staging | `https://staging-api.oviddb.org` | `https://staging.oviddb.org` | holodeck → redshirt → Cloudflare | Reverse-proxied, `Full (strict)` TLS (reuses `x200` ports) |

All environments run on **holodeck.nomorestars.com** on separate port ranges:

| Service | Dev ports | Prod ports | Staging ports |
|---|---|---|---|
| PostgreSQL | 5432 (exposed) | not exposed | not exposed |
| API | 8000 | 8100 → 8000 (internal) | 8200 → 8000 (internal) |
| Web | 3000 | 3100 → 3000 (internal) | 3200 → 3000 (internal) |
| Snapshots (Caddy) | 80 (internal) | 8101 → 80 (internal) | — |

---

## Development (holodeck, direct access)

### Prerequisites

| Requirement | Notes |
|---|---|
| Docker Engine | 24.0+ recommended |
| `docker compose` plugin | Use the **plugin** subcommand (`docker compose`), not the legacy hyphenated `docker-compose` binary. |

### Setup

```bash
git clone https://github.com/The-Artificer-of-Ciphers-LLC/OVID.git
cd OVID
cp .env.example .env
# Edit .env — set OVID_DB_PASSWORD and OVID_SECRET_KEY at minimum
```

**`OVID_ENV` is required** — the API refuses to boot without it. Set
`OVID_ENV=development` for this environment; `docker-compose.yml` already
supplies this default, so a plain `docker compose up` works as-is. This only
matters if you're setting up `.env` by hand or running the API outside the
provided compose files. See [`auth-setup.md`](auth-setup.md#the-ovid_env-requirement-required)
for the full `OVID_ENV`/OAuth reference, and for configuring OAuth providers.

### Run

```bash
docker compose up
```

Services are available directly on the LAN:

- **API:** `http://holodeck.nomorestars.com:8000`
- **Web:** `http://holodeck.nomorestars.com:3000`
- **DB:** `holodeck.nomorestars.com:5432` (for direct psql access)

The dev stack uses volume mounts and `--reload` for hot-reloading during development.

### Migrations

```bash
docker compose run --rm api alembic upgrade head
```

---

## Production (api.oviddb.org / oviddb.org)

Production runs on holodeck using the prod Compose override, exposed to the internet via a reverse proxy chain:

```
Internet → Cloudflare → redshirt (reverse proxy) → holodeck:8100/3100
```

### Prerequisites

| Requirement | Notes |
|---|---|
| Docker Engine 24.0+ | On holodeck |
| `docker compose` plugin | v2 plugin subcommand |
| SSH access to redshirt | For reverse proxy configuration |
| Cloudflare account | DNS management for oviddb.org |

### 1. Configure Environment

On holodeck:

```bash
cd /path/to/ovid
cp .env.production.example .env
```

Fill in all values in `.env`:

- `OVID_ENV` — **required**, must be `production` here. The API refuses to
  boot without it (or with any value other than `development`/`production`).
  `docker-compose.prod.yml` already hardcodes `OVID_ENV=production`, so this
  only matters if you're assembling `.env` by hand for a non-standard deploy.
  Setting `production` also disables the localhost/loopback bypass in OAuth
  redirect validation.
- `OVID_DB_PASSWORD` — strong random password
- `OVID_SECRET_KEY` — generate with `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`
- OAuth credentials for each provider (GitHub, Apple, Google) — see
  [`auth-setup.md`](auth-setup.md) for the authoritative per-provider setup reference

### 2. Build Images

```bash
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml build
```

### 3. Run Database Migrations

**Run this before every deploy**, including the first one:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm api alembic upgrade head
```

#### One-time dvdread1-* promotion cutover

The `900000000006_promote_dvdread1_primary` migration (part of ADR 0001's
staged libdvdread identity migration) promotes any disc that already
carries a `dvdread1-*` alias to have that value as its primary
fingerprint. Unlike a self-hosted mirror (which is already permanently
read-only and just picks this up via its normal update routine — see
[Promoting to dvdread1-* Primary](self-hosting.md#promoting-to-dvdread1-primary-one-time-cutover)
in the self-hosting runbook), **the canonical server accepts live writes
and genuinely needs write-quiesce for this migration** — it is not
already read-only the way a mirror is.

Use the same one-command wrapper, with the prod-specific compose files:

```bash
python scripts/promote_dvdread1.py -f docker-compose.yml -f docker-compose.prod.yml
```

This captures the server's current `OVID_MODE` (`canonical`), toggles it
to `mirror` (read-only) for the migration, and restores `canonical`
afterward — even if the migration step fails. As documented in the
self-hosting runbook, this **also briefly interrupts reads**, not just
writes, during each of the two `api` service restarts it performs — plan
for a short window of full API unavailability, not just a write-only
quiesce.

### 4. Start the Stack

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

The production services start with container name prefixes (`ovid-prod-*`) and on separate ports from dev:

| Container | Host port | Internal port | Description |
|---|---|---|---|
| `ovid-prod-db` | — (not exposed) | 5432 | PostgreSQL 16 |
| `ovid-prod-redis` | — (not exposed) | 6379 | Redis 7 — shared rate-limit store |
| `ovid-prod-api` | 8100 | 8000 | FastAPI + Gunicorn (4 workers) |
| `ovid-prod-web` | 3100 | 3000 | Next.js production server |
| `ovid-prod-snapshots` | 8101 | 80 | Caddy static CC0 snapshot origin (`auto_https off`, TLS at redshirt) |

The `redis` service is defined in `docker-compose.prod.yml` (and
`docker-compose.test.yml`) and is **internal-only** — it publishes no host port,
mirroring the prod `db`. It is ephemeral by design (`--save "" --appendonly no`,
no volume): rate-limit counters are short-window and disposable, so there is
nothing to persist across restarts. See **Rate Limiting Backend (Redis)** below
for why it exists and how it behaves.

### Rate Limiting Backend (Redis)

The prod and test stacks run the API under `gunicorn -w 4` (four workers). The
API rate limiter (`slowapi`) needs a **shared** counter store so a limit like
"100 requests/minute" is enforced across all four workers rather than per-worker.

- **Env-driven backend selection.** The limiter reads `REDIS_URL`:
  - **set** (prod/test: `redis://redis:6379/0`) → shared `RedisStorage`;
    counters are correct across every worker.
  - **unset** (single-worker dev/mirror/self-host) → per-worker `memory://`,
    which is correct only at one worker. This is why the base
    `docker-compose.yml` has no `redis` service and needs none.
- **When Redis is required.** Whenever `OVID_WORKERS` (or `WEB_CONCURRENCY`) > 1.
  On `memory://` each worker keeps an independent counter, so N workers inflate
  every rate limit up to Nx.
- **Fail-fast guard.** The API **refuses to boot** if `OVID_WORKERS` > 1 while
  `REDIS_URL` is unset — a loud startup `RuntimeError` instead of silently
  serving inflated limits. The prod/test compose files always pass
  `OVID_WORKERS=4` and `REDIS_URL` together, so a correct deploy never trips it;
  the guard exists to catch a misconfigured hand-rolled deploy.
- **Redis outage behavior (fail-open, self-healing — the documented decision).**
  On a Redis outage the limiter does **not** fail closed. It degrades to a
  bounded per-worker in-memory fallback (a single conservative global cap per
  worker while Redis is down) and automatically probes Redis and switches back
  when it recovers. This is a deliberate choice: OVID's rate limiting is
  **abuse-prevention over public/CC0 data, not an authorization boundary**, so a
  transient Redis blip must never take down the read-heavy, ARM-facing lookup
  path over a newly introduced dependency. Pure fail-open (dropping all
  protection) was rejected because the library ships this self-healing middle
  path for free. A per-route-type fail-open/fail-closed split is deferred
  (D-04) — revisit only if write-path abuse becomes a materially distinct threat.
- **Write-ceiling outage loosening.** The write ceiling (`AUTH_WRITE_LIMIT`,
  `20/minute;300/hour` per account) is not exempt from the fallback above — during a
  Redis outage it also collapses to the shared `FALLBACK_LIMIT` (60/minute)
  **per worker**, so across the 4-worker prod/test stacks the effective write
  ceiling loosens to roughly 60/minute × running workers (≈240/minute) for the
  outage's duration. This is the same intentional fail-open-on-writes choice
  described above (per-route-type split deferred, D-04) — called out
  separately here because it's easy to miss that the write path is affected too.
- **Reverse-proxy IP requirement.** Per-IP unauthenticated rate limiting is
  only correct if `OVID_FORWARDED_ALLOW_IPS` is set to the actual proxy/
  Docker-gateway source the `api` container observes — see **Trusted proxy
  IP** under "Configure Reverse Proxy" below. Left at its default, every
  external visitor collapses into a single "client IP" bucket for both rate
  limiting and anti-Sybil IP-diversity checks.

If you ever expose Redis beyond the compose network, switch to `rediss://` with
AUTH; the current internal-only, no-published-port setup needs neither. A p95
≤ 500 ms load test against this exact Redis-backed multi-worker config is run by
the load-test harness (INFRA-03) — see `docs/OVID-technical-spec.md`.

### 5. Configure Reverse Proxy (redshirt)

The prod stack listens on holodeck ports 8100 (API) and 3100 (web). The **redshirt** server (`64.98.89.233`) acts as the public-facing reverse proxy with TLS termination via Let's Encrypt.

Redshirt runs nginx inside Docker (`/root/compose/`). The vhost config is appended to `/root/compose/nginx/nginx.conf`. See [`docs/nginx-oviddb-vhosts.conf`](nginx-oviddb-vhosts.conf) for the complete reference blocks (`oviddb.org`, `www.oviddb.org`, `api.oviddb.org`, and `snapshots.oviddb.org`, including `X25519MLKEM768` and HSTS headers).

Key details:

- **TLS certs:** Let's Encrypt ECDSA P-384 (`secp384r1`) SAN certificate at `/etc/letsencrypt/live/oviddb.org/` covering `oviddb.org`, `www.oviddb.org`, `api.oviddb.org`, `snapshots.oviddb.org`, `staging.oviddb.org`, and `staging-api.oviddb.org`.
- **ACME challenges:** Port-80 blocks serve `/.well-known/acme-challenge/` from `/var/www/certbot` for certbot renewal.
- **Proxy targets:** holodeck at `192.168.0.28` (LAN IP) — web UI on port `3100`, API on port `8100`, snapshots Caddy on port `8101`.
- **HTTP/2 & PQC TLS:** Enabled on port-443 blocks (`ssl_protocols TLSv1.2 TLSv1.3;`, `ssl_ecdh_curve X25519MLKEM768:X25519:secp384r1;`), with `client_max_body_size 10m;` for multi-title disc submissions.

**Trusted proxy IP (`OVID_FORWARDED_ALLOW_IPS`):** Gunicorn requires exact comma-separated IPs or `*` (CIDR notation is rejected). Set `OVID_FORWARDED_ALLOW_IPS` in `.env.production` to the exact Docker bridge gateway + `redshirt` IP observed by the `api` container (e.g., `172.18.0.1,192.168.0.26,127.0.0.1`) so rate limiting and anti-Sybil IP-diversity checks see real client IPs.

### 6. Verify Post-Quantum TLS & Headers

Run `./scripts/verify-pqc-tls.sh` from a host with OpenSSL 3.5+ to verify `X25519MLKEM768` negotiation and HSTS headers across `oviddb.org`, `api.oviddb.org`, and `snapshots.oviddb.org`:

```bash
./scripts/verify-pqc-tls.sh
```

Or check an individual endpoint directly:

```bash
openssl s_client -connect api.oviddb.org:443 -servername api.oviddb.org \
  -tls1_3 -groups X25519MLKEM768 </dev/null 2>&1 | grep -E "Protocol|Negotiated TLS1.3 group"
```

### Harden the redshirt ↔ holodeck LAN Hop (WireGuard + Rosenpass)

To protect internal reverse-proxy traffic (`192.168.0.28`) against passive LAN capture, wrap the `redshirt ↔ holodeck` hop in a WireGuard tunnel (`10.100.0.1/24` ↔ `10.100.0.2/24`) with a mandatory 256-bit `PresharedKey` and optional Rosenpass `ML-KEM-1024` PSK rotation:

1. **Generate keys and configure WireGuard on both hosts:**
   - Generate a shared 256-bit `PresharedKey` with `wg genpsk`, plus interface keypairs (`wg genkey | tee privatekey | wg pubkey > publickey`).
   - On **holodeck**, copy `deploy/wireguard/wg-ovid-holodeck.conf.example` to `/etc/wireguard/wg-ovid.conf` (`10.100.0.2/24`, `ListenPort = 51820`), insert the keys, and allow ports `3100`, `8100`, and `8101` on the `wg-ovid` interface (e.g. via UFW).
   - On **redshirt**, copy `deploy/wireguard/wg-ovid-redshirt.conf.example` to `/etc/wireguard/wg-ovid.conf` (`10.100.0.1/24`, peer `Endpoint = 192.168.0.28:51820`, `AllowedIPs = 10.100.0.2/32`), and insert the matching `PresharedKey` and public/private keys.
   - Enable and start the tunnel on both hosts: `sudo systemctl enable --now wg-quick@wg-ovid`.
2. **(Optional) Enable Rosenpass PQ PSK rotation:**
   - Copy `deploy/wireguard/rosenpass-ovid.toml.example` to configure the Rosenpass sidecar to rotate the `wg-ovid` `PresharedKey` approximately every 2 minutes using `ML-KEM-1024` (+ Classic McEliece) hybrid key exchange.
3. **Switch nginx `proxy_pass` and update `OVID_FORWARDED_ALLOW_IPS`:**
   - On **redshirt** (`/root/compose/nginx/nginx.conf`), change all `proxy_pass` targets from `192.168.0.28` to `10.100.0.2` (ports `3100`, `8100`, `8101`), then run `nginx -t` and reload nginx.
   - On **holodeck**, update `OVID_FORWARDED_ALLOW_IPS` in `.env.production` to include `10.100.0.1` (e.g. `172.18.0.1,10.100.0.1,127.0.0.1`) so Gunicorn trusts `X-Forwarded-For` headers arriving over the tunnel.
4. **Verify the tunnel:**

   ```bash
   ./scripts/verify-pqc-lan.sh
   ```

### 7. TLS Certificate Renewal

Certs are issued by Let's Encrypt via certbot running as a Docker service (`certbot_www`) on redshirt. A **weekly cron job** already handles automatic renewal:

```
# root crontab on redshirt — runs every Sunday at midnight
0 0 * * 0 /root/compose/renewcert.sh > /var/log/renewcert.log 2>&1
```

The renewal script (`/root/compose/renewcert.sh`):

```bash
#!/bin/sh
cd ~/compose
/usr/bin/docker compose run certbot_www renew --quiet
/usr/bin/docker system prune
```

To manually trigger a renewal or dry-run:

```bash
# Dry-run (test only, no cert changes)
ssh trekkie@redshirt.nomorestars.com 'sudo docker compose -f /root/compose/compose.yaml run --rm certbot_www renew --dry-run'

# Real renewal
ssh trekkie@redshirt.nomorestars.com 'sudo docker compose -f /root/compose/compose.yaml run --rm certbot_www renew'

# Check renewal log
ssh trekkie@redshirt.nomorestars.com 'sudo cat /var/log/renewcert.log'
```

After renewal, nginx picks up the new certs automatically (certbot stores them as symlinks that point to the latest version).

### 7. Configure Cloudflare DNS

In the Cloudflare dashboard for the `oviddb.org` zone:

| Type | Name | Content | Proxy |
|---|---|---|---|
| A | `oviddb.org` | `64.98.89.233` (redshirt) | Proxied (orange cloud) |
| A | `api.oviddb.org` | `64.98.89.233` (redshirt) | Proxied (orange cloud) |
| A | `snapshots.oviddb.org` | `64.98.89.233` (redshirt) | Proxied (orange cloud) |

Cloudflare SSL/TLS mode must be set to **Full (strict)** — Cloudflare will validate the Let's Encrypt origin cert on redshirt.

### 8. Snapshot hosting (Phase 4)

`snapshots.oviddb.org` serves the CC0 snapshot artifacts (dated NDJSON + `pg_dump` files, `/latest` alias — layout per D-07) through the **same edge** as the API, with Caddy as a plain-HTTP origin on holodeck (D-06 + owner decision 2):

```
Internet → Cloudflare → redshirt (nginx + certbot — TLS terminates here) → Caddy origin on holodeck:8101
```

Because TLS terminates at redshirt, `deploy/Caddyfile` runs Caddy with `auto_https off` and an `http://` site address — Caddy never attempts ACME (it could not pass the challenges behind the edge). Caddy's `file_server` answers `Range` requests with 206 natively, so the daemon's resumable bootstrap (04-04) needs no extra config. Cloudflare in front additionally caches the `.gz` downloads — a free CDN for the mirror fleet.

**One-liner bring-up:**

1. **redshirt:** append the `snapshots.oviddb.org` server pair from [`docs/nginx-oviddb-vhosts.conf`](nginx-oviddb-vhosts.conf) to `/root/compose/nginx/nginx.conf`, extend the certbot SAN cert with the new name (commands in that file's comment), then `nginx -t` and reload.
2. **Cloudflare:** add the `snapshots.oviddb.org` A record from the table in step 7 above (Proxied).
3. **holodeck:** `mkdir -p snapshots` in the repo root, then `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d snapshots` (publishes Caddy on host port 8101; `./snapshots` is mounted read-only at `/srv/snapshots`).

**Dump cron entries.** The snapshot files are produced by `deploy/run_dump.sh` (host cron wrapper, D-05). Exact host crontab lines on holodeck (`crontab -e`, mirrored from the script's header — installed by the owner in plan 04-07):

```cron
# Weekly CC0 snapshot — Sundays 03:10 UTC
10 3 * * 0  /srv/ovid/deploy/run_dump.sh weekly >> /var/log/ovid-dump/cron-weekly.log 2>&1
# Monthly CC0 release (NDJSON + pg_dump + retention prune) — 1st 04:10 UTC
10 4 1 * *  /srv/ovid/deploy/run_dump.sh monthly >> /var/log/ovid-dump/cron-monthly.log 2>&1
# Daily 90-day anti-Sybil ip_hash retention purge — 03:15 UTC
15 3 * * *  /srv/ovid/deploy/purge_ip_hashes.sh >> /var/log/ovid-dump/cron-purge-ip-hash.log 2>&1
```

**Retention** is dump-side, not serving-side: `dump_cc0.py --retain` (appended automatically by the monthly `run_dump.sh` mode) keeps the last **8 weekly** and **12 monthly** artifacts by filename date and prunes the rest with their `.sha256` and `.sig.json` sidecars. Caddy serves whatever is in the root; dated files are immutable and cached (`Cache-Control: public, max-age=604800, immutable`), `/latest` is `no-cache`, and the root is never browse-listed.

**Snapshot Signing & Mirror Verification (Tier 2 PQC):**

- **Canonical snapshot signing:** Generate a hybrid `ML-DSA-87+Ed25519` keypair with `python3 scripts/pqc_sign.py keygen --out-dir /etc/ovid/signing --key-id ovid-snapshot-v1` (OpenSSL 3.5+ required), then set `OVID_SIGNING_MLDSA87_KEY_PATH` and `OVID_SIGNING_ED25519_KEY_PATH` (and optionally `OVID_SIGNING_KEY_ID`) in the canonical host environment for `deploy/run_dump.sh` / `api/scripts/dump_cc0.py`. Both key variables must be set together; leaving both unset skips signing for backwards compatibility.
- **Mirror bootstrap verification:** On self-hosted mirrors, set `SYNC_VERIFY_PUBKEY_BUNDLE` to the path of the trusted `pubkey-bundle.json` and `SYNC_REQUIRE_SIGNATURE=true` so `api/scripts/sync.py --bootstrap` verifies `<snapshot_url>.sig.json` in Gate 0 before Gate 1 SHA-256 checks.

**FALLBACK BRANCH (if the redshirt edge change proves impossible):** point `snapshots.oviddb.org` directly at holodeck's public address (DNS-only in Cloudflare), port-forward `80`/`443`, remove `{ auto_https off }` from `deploy/Caddyfile`, change `http://snapshots.oviddb.org` to `snapshots.oviddb.org`, and publish `80:80` + `443:443` in `docker-compose.prod.yml`. Verify with `curl -fsSI https://snapshots.oviddb.org/latest` (`200`).

---

## Staging (`staging.oviddb.org` / `staging-api.oviddb.org`)

Staging exercises the production-shaped container, TLS, and OAuth wiring on holodeck's `x200` ports (`3200`/`8200`).

### Chosen staging hosts

The API host is a single label, `staging-api.oviddb.org`, rather than the nested
`api.staging.oviddb.org` — Cloudflare's free Universal SSL edge cert for this zone covers
`oviddb.org` and `*.oviddb.org`, and a wildcard matches only **one** label, so a second-level host
like `api.staging.oviddb.org` would **not** be covered, whereas the single-level
`staging-api.oviddb.org` is.

| Service | Host | Redshirt target | Notes |
|---|---|---|---|
| Web | `https://staging.oviddb.org` | `holodeck:3200` → container `:3000` | Its own `NEXT_PUBLIC_API_URL` build (Pitfall 3) |
| API | `https://staging-api.oviddb.org` | `holodeck:8200` → container `:8000` | Own DB — a near-empty catalog is expected pre-Phase-8 seeding |
| DB | not exposed | — | mirrors prod (`db.ports: !reset []`) |

Staging reuses the `x200` port slot on holodeck (replacing the former isolated test stack).

### Prerequisites (external host infra — not automatable)

1. **DNS:** add `staging.oviddb.org` and `staging-api.oviddb.org` as **proxied CNAME** records in
   Cloudflare, both pointing at `oviddb.org` (Cloudflare-proxied) — this is equivalent to an A
   record at redshirt's IP, since a proxied CNAME flattens to the same proxied edge as the apex.
   This differs from the apex/`api.oviddb.org` **A** records under
   [Configure Cloudflare DNS](#7-configure-cloudflare-dns) above, which point directly at
   redshirt's IP (`64.98.89.233`).
2. **TLS + routing:** extend the `oviddb.org` Let's Encrypt SAN certificate and `redshirt` nginx config (`docs/nginx-oviddb-vhosts.conf`) to include `staging.oviddb.org` and `staging-api.oviddb.org` so Cloudflare stays in **Full (strict)** mode across the entire zone.

### Required env wiring

1. **`CORS_ORIGINS` must include the staging web origin** (Pitfall 2 / threat T-07-08-01), or
   `_validate_web_redirect_uri` (`api/app/auth/routes.py:83-112`) fails **CLOSED** and every login — plus
   the D-04 account-merge redirect — 400s with `invalid_redirect_uri`. Set
   `CORS_ORIGINS=https://staging.oviddb.org` on the staging API (no wildcard, no comma-appended prod
   origin — see the commented example in `.env.example`).
2. **`NEXT_PUBLIC_API_URL` is a distinct BUILD-time arg** (Pitfall 3, `web/Dockerfile:12-15`) — it is
   baked into the client JS bundle at image-build time and is **not** runtime-overridable. The staging web
   image must be built with its own `--build-arg NEXT_PUBLIC_API_URL=https://staging-api.oviddb.org`,
   separate from the prod image's `https://api.oviddb.org`. The server-side `API_URL` env var (used for
   server-component/route-handler fetches) still points at the internal Docker service URL
   (`http://api:8000`), matching the prod/test pattern.
3. **`OVID_ENV` stays `production` on staging**, not a third value — the API only accepts
   `development`/`production` and refuses to boot otherwise (see `.env.example`). Staging is a public
   HTTPS deployment, so it needs the same `production` security posture as real prod (disables the
   localhost auth bypass); "staging" is a DNS/hostname distinction, not a third `OVID_ENV` value.
4. **Cross-origin session cookie for adding providers:** Settings' "Link a provider" calls `POST /v1/auth/link/{provider}?mode=json` with credentials (`link_token` query param passed to `/login`), and OAuth callbacks return a single-use `?code=` traded via `POST /v1/auth/exchange` for an `HttpOnly` `ovid_session` cookie.
5. **`SESSION_COOKIE_SECURE=true` is required for any HTTPS deployment** (staging and production alike) —
   set it on the staging API alongside wiring #1-4 above. The session cookie carries OAuth CSRF state and,
   per the provider-link flow in #4, `link_to_user_id`, so it must never be sent over plain HTTP; leaving
   it unset defaults to `false` (correct only for local `http://localhost` dev, see `.env.example`).

### Build + run (local, uncommitted overlay — follows the prod/test pattern)

This repo does not ship a `docker-compose.staging.yml`: `docker-compose.prod.yml` and
`docker-compose.test.yml` both hardcode their own container names/ports/`NEXT_PUBLIC_API_URL` build arg
per environment, so staging needs the same per-environment treatment to avoid colliding with a
simultaneously-running prod stack (and to bake the *staging* API URL, not prod's, per Pitfall 3). Create a
local, gitignored `docker-compose.staging.yml` on the deploy host (mirrors `docker-compose.prod.yml`'s
shape, analogous to how `.env.test` is gitignored — do not commit it). This overlay reuses the retired
test (`x200`) port slot rather than introducing a new bracket, per [Chosen staging hosts](#chosen-staging-hosts) above:

```yaml
# docker-compose.staging.yml — LOCAL ONLY, not committed. Merge with base:
#   docker compose -f docker-compose.yml -f docker-compose.staging.yml \
#     --env-file .env.staging -p ovid-staging up -d
name: ovid-staging

services:
  db:
    container_name: ovid-staging-db
    ports: !reset []

  redis:
    image: redis:7-alpine
    container_name: ovid-staging-redis
    restart: unless-stopped
    command: ["redis-server", "--save", "", "--appendonly", "no"]
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 5s
      timeout: 3s
      retries: 5

  api:
    container_name: ovid-staging-api
    volumes: !reset []
    depends_on:
      redis:
        condition: service_healthy
    ports: !override
      - "8200:8000"
    command: >-
      gunicorn -w "${OVID_WORKERS:-4}" -k uvicorn.workers.UvicornWorker
      main:app --bind 0.0.0.0:8000
      --forwarded-allow-ips "${OVID_FORWARDED_ALLOW_IPS:-127.0.0.1}"
    environment:
      DATABASE_URL:          postgresql://${OVID_DB_USER:-ovid}:${OVID_DB_PASSWORD:-ovidlocal}@db:5432/${OVID_DB_NAME:-ovid}
      REDIS_URL:             redis://redis:6379/0
      OVID_WORKERS:          "${OVID_WORKERS:-4}"
      OVID_SECRET_KEY:       ${OVID_SECRET_KEY}
      SESSION_COOKIE_SECURE: "true"
      OVID_MODE:             standalone
      OVID_ENV:              production
      OVID_FORWARDED_ALLOW_IPS: "${OVID_FORWARDED_ALLOW_IPS:-127.0.0.1}"
      LOG_LEVEL:             ${LOG_LEVEL:-info}
      CORS_ORIGINS:          ${CORS_ORIGINS:-https://staging.oviddb.org}
      OVID_API_URL:          https://staging-api.oviddb.org
      GITHUB_CLIENT_ID:      ${GITHUB_CLIENT_ID}
      GITHUB_CLIENT_SECRET:  ${GITHUB_CLIENT_SECRET}
      GOOGLE_CLIENT_ID:      ${GOOGLE_CLIENT_ID}
      GOOGLE_CLIENT_SECRET:  ${GOOGLE_CLIENT_SECRET}
      APPLE_CLIENT_ID:       ${APPLE_CLIENT_ID}
      APPLE_TEAM_ID:         ${APPLE_TEAM_ID}
      APPLE_KEY_ID:          ${APPLE_KEY_ID}
      APPLE_PRIVATE_KEY:     ${APPLE_PRIVATE_KEY}

  web:
    container_name: ovid-staging-web
    build:
      context: ./web
      args:
        NEXT_PUBLIC_API_URL: 'https://staging-api.oviddb.org'
    ports: !override
      - "3200:3000"
    environment:
      NEXT_PUBLIC_API_URL: https://staging-api.oviddb.org
      API_URL: http://api:8000
```

Then, from the repo root on holodeck:

```bash
cp .env.example .env.staging
# Edit .env.staging: OVID_DB_PASSWORD, OVID_SECRET_KEY, OAuth provider creds,
# and CORS_ORIGINS=https://staging.oviddb.org (see .env.example's staging example)

docker compose -f docker-compose.yml -f docker-compose.staging.yml --env-file .env.staging -p ovid-staging build
docker compose -f docker-compose.yml -f docker-compose.staging.yml --env-file .env.staging -p ovid-staging up -d db
docker compose -f docker-compose.yml -f docker-compose.staging.yml --env-file .env.staging -p ovid-staging run --rm api alembic upgrade head
docker compose -f docker-compose.yml -f docker-compose.staging.yml --env-file .env.staging -p ovid-staging up -d
```

---

## Running Dev, Staging, and Prod Simultaneously

The dev (`8000`/`3000`), prod (`8100`/`3100`/`8101`), and staging (`8200`/`3200`) stacks run side-by-side on holodeck using distinct Compose project names (`ovid`, `ovid-prod`, `ovid-staging`) and separate Docker volumes.

---

## Health Check

```bash
# Dev
curl http://localhost:8000/health

# Prod (from holodeck)
curl http://localhost:8100/health

# Prod (from internet)
curl https://api.oviddb.org/health

# Staging (from holodeck)
curl http://localhost:8200/health
```

Expected: `{"status": "ok"}`

---

## Updating Production

To deploy a new version to production:

```bash
git pull --ff-only origin main
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker exec ovid-prod-api alembic upgrade head
```

---

## Troubleshooting

### Check Logs

```bash
# All services (prod)
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml logs -f

# Single service
docker compose --env-file .env.production -f docker-compose.yml -f docker-compose.prod.yml logs -f api
```

### Database Connection Issues

If the API can't reach PostgreSQL, check:

1. The `db` healthcheck is passing: `docker compose ps`
2. `OVID_DB_PASSWORD` in `.env.production` matches what PostgreSQL was initialized with
3. If the password was changed after first run, rotate it in Postgres (`ALTER USER ovid WITH PASSWORD ...;`) or reset the volume (`docker compose down -v`, ⚠️ destroys data)

### Migration Failures

```bash
docker exec ovid-prod-api alembic current
docker exec ovid-prod-api alembic history
```
