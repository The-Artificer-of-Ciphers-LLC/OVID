---
phase: 04-sync-protocol-mirror-hardening
plan: 05
status: checkpoint-pending
subsystem: deploy-hosting
tags: [caddy, snapshots, compose, nginx, redshirt, behind-edge, auto-https-off, sync-07, cron, fallback-branch]

# Dependency graph
requires:
  - phase: 04-sync-protocol-mirror-hardening
    plan: 02
    provides: "deploy/run_dump.sh cron wrapper + snapshots-root layout ({root}/YYYY/… + relative latest symlink) that this plan's docs cite and Caddy serves"
  - phase: 04-sync-protocol-mirror-hardening
    plan: 04
    provides: "env names SYNC_SNAPSHOT_MAX_AGE_DAYS / HEALTHCHECK_SYNC_PING_URL / HEALTHCHECK_SYNC_FAIL_URL passed through to the sync service (interface contract, fixed by plan text)"
provides:
  - "deploy/Caddyfile — behind-edge Caddy static hosting for snapshots.oviddb.org (auto_https off, http:// site address, root /srv/snapshots, /latest no-cache, dated files immutable, no browse)"
  - "docker-compose.yml snapshots service — caddy:2, ./snapshots ro + ./deploy/Caddyfile ro mounts, container port 80 exposed; sync env passthroughs added"
  - "docker-compose.prod.yml snapshots override — ovid-prod-snapshots, 8101:80; header comment lists the snapshots hop"
  - "docs/nginx-oviddb-vhosts.conf — ready-to-deploy snapshots.oviddb.org HTTP+HTTPS server pair proxying to 192.168.0.28:8101 with SAN-cert extension command and download-tuned proxy settings"
  - "docs/deployment.md §8 Snapshot hosting (Phase 4) — topology chain, bring-up steps, exact holodeck crontab lines, retention behavior, and the exact-file fallback branch"
affects: [04-07]

# Tech tracking
tech-stack:
  added: ["caddy:2 (official Docker Hub library image — Approved in 04-RESEARCH Package Legitimacy Audit)"]
  patterns:
    - "behind-edge Caddy: global { auto_https off } + http:// site address when TLS terminates at the redshirt nginx/certbot edge (Pitfall 7 defused as primary)"
    - "/latest* handle → Cache-Control no-cache; catch-all handle → public, max-age=604800, immutable; file_server without browse (root never listed)"
    - "nginx download proxying: proxy_buffering off + 300s read/send timeouts for multi-MB .gz"

key-files:
  created:
    - deploy/Caddyfile
  modified:
    - docker-compose.yml
    - docker-compose.prod.yml
    - docs/nginx-oviddb-vhosts.conf
    - docs/deployment.md

key-decisions:
  - "snapshots vhost reuses the existing /etc/letsencrypt/live/oviddb.org SAN cert (extended with -d snapshots.oviddb.org via --cert-name oviddb.org) so renewcert.sh's single-cert renewal keeps working — no second cert"
  - "snapshots service lives in the BASE compose file (no profile) with only expose:80; only the prod override publishes a host port (8101), matching the api 8100 / web 3100 pattern"
  - "caddy validate and docker compose config --quiet deferred to the Task 3 owner checkpoint: local docker daemon is down and the docker CLI has no compose plugin; static YAML check (with !reset/!override tag handling) substituted locally"

requirements-completed: [] # SYNC-07 stays open until the Task 3 checkpoint proves the live TLS URL

commits: 2
plan_head_before: eb496d172a18ae630998022894e45db875071265
plan_head_after: 65594c7ede7360009901791c73e902ed439fa769
actuals:
  tokens: 2859
  tasks: 2
  commits: 2

coverage:
  - deliverable: "deploy/Caddyfile behind-edge static config"
    verification:
      - kind: grep
        ref: "grep -c 'auto_https off' deploy/Caddyfile == 2; brace balance 4/4; no browse/exec directives"
        status: pass
      - kind: command
        ref: "caddy validate inside caddy:2 — DEFERRED (no local caddy binary, docker daemon down)"
        status: deferred
    human_judgment: true
    rationale: "Caddyfile syntax is only authoritatively validated by `caddy validate` inside caddy:2 at the Task 3 owner checkpoint"
  - deliverable: "snapshots compose service (base) + prod 8101 override"
    verification:
      - kind: command
        ref: "python yaml static check (custom !reset/!override loader) — 17/17 assertions pass (service, image, ro mounts, expose 80, env passthroughs, 8101:80, existing api/web/db overrides unchanged)"
        status: pass
    human_judgment: true
    rationale: "docker compose plugin absent locally; `docker compose -f docker-compose.yml -f docker-compose.prod.yml config --quiet` runs at the owner checkpoint"
  - deliverable: "redshirt nginx snapshots vhost pair artifact"
    verification:
      - kind: grep
        ref: "grep -c snapshots.oviddb.org docs/nginx-oviddb-vhosts.conf == 6; proxy_pass http://192.168.0.28:8101 present; braces 15/15"
        status: pass
    human_judgment: true
    rationale: "nginx -t belongs to redshirt (plan assigns live validation to Task 3)"
  - deliverable: "deployment.md §8 (chain, cron, retention, fallback branch)"
    verification:
      - kind: grep
        ref: "grep -q 'Snapshot hosting' + 'run_dump.sh' docs/deployment.md — pass; cron lines match deploy/run_dump.sh header"
        status: pass
    human_judgment: false

# Metrics
duration: 3 min (tasks 1-2; reading/validation session from ~13:56Z)
completed: 2026-11-30
---

# Phase 4 Plan 5: Snapshot Hosting — Behind-Edge Caddy + Redshirt Edge Artifact Summary

**Behind-edge snapshot hosting shipped as config: `auto_https off` Caddyfile serving `/srv/snapshots` with `/latest` no-cache + immutable dated files and no browse, a `caddy:2` snapshots compose service published only as prod `8101:80`, a copy-deploy-ready `snapshots.oviddb.org` nginx vhost pair (SAN-cert extension + download-tuned proxying), and deployment docs carrying the chain, exact crontab lines, 8+12 retention, and the DNS-direct fallback branch — full api suite still 374 green; SYNC-07 closes only at the Task 3 owner checkpoint**

## Performance

- **Duration:** ~3 min of execution (tasks 1–2)
- **Started:** 2026-11-30T14:03:07Z
- **Completed (tasks 1–2):** 2026-11-30T14:06Z
- **Tasks:** 2 of 3 (Task 3 = `checkpoint:human-verify`, pending-owner)
- **Files:** 5 (1 created, 4 modified)

## What Was Built

### Task 1 — Caddyfile + snapshots compose service (`1fad4ec`)

1. **`deploy/Caddyfile`** (new): global `{ auto_https off }` + site `http://snapshots.oviddb.org` (TLS terminates at redshirt per owner decision 2 — the Pitfall 7 behind-edge shape made primary; fallback branch documented in docs). `root * /srv/snapshots`; `handle /latest*` → `Cache-Control: no-cache` + `file_server`; catch-all `handle` → `Cache-Control: public, max-age=604800, immutable` (dated files never change, D-07) + `file_server` **without browse** — root is never listed, no exec (T-04-17). Header comments state the topology, the read-only shared-root writer story, and that `file_server` answers Range with 206 natively for the 04-04 resume path.
2. **`docker-compose.yml`**: new `snapshots` service — `image: caddy:2` (official Docker Hub library image, Approved in the research Package Legitimacy Audit), `restart: unless-stopped`, `./snapshots:/srv/snapshots:ro` + `./deploy/Caddyfile:/etc/caddy/Caddyfile:ro`, default command, `expose: ["80"]`. Sync service gained the three fixed-name passthroughs: `SYNC_SNAPSHOT_MAX_AGE_DAYS: ${SYNC_SNAPSHOT_MAX_AGE_DAYS:-14}`, `HEALTHCHECK_SYNC_PING_URL: ${HEALTHCHECK_SYNC_PING_URL:-}`, `HEALTHCHECK_SYNC_FAIL_URL: ${HEALTHCHECK_SYNC_FAIL_URL:-}` (04-04's interface contract — names not yet in `.env.example`, which 04-04 owns).
3. **`docker-compose.prod.yml`**: `snapshots` override — `container_name: ovid-prod-snapshots`, `ports: 8101:80` (next free in the 81xx pattern; redshirt proxies to it). 80/443 are NOT published. Header comment now lists the snapshots hop.

### Task 2 — redshirt edge artifact + deployment docs (`65594c7`)

1. **`docs/nginx-oviddb-vhosts.conf`**: appended a `snapshots.oviddb.org` server pair following the existing pattern exactly — port-80 block keeps the `/.well-known/acme-challenge/` certbot location and 301s to HTTPS; port-443 block reuses the `/etc/letsencrypt/live/oviddb.org/` SAN cert (comment gives the exact `certonly --cert-name oviddb.org -d … -d snapshots.oviddb.org` extension command so renewcert.sh's single-cert flow keeps working), `proxy_pass http://192.168.0.28:8101` (same upstream style as api→8100), `proxy_set_header Host $host` + the standard X-headers, and `proxy_buffering off` / `proxy_request_buffering off` / 300s read+send timeouts for multi-MB .gz downloads. Header comment updated with the 8101 hop and pending-deploy note.
2. **`docs/deployment.md`**: new **§8 "Snapshot hosting (Phase 4)"** — the `Internet → Cloudflare → redshirt (TLS, certbot) → Caddy origin on holodeck:8101 (auto_https off)` chain (D-06 + owner decision 2), Cloudflare-caches-.gz CDN note, 3-step bring-up (redshirt vhost + SAN extend + reload / Cloudflare A record / holodeck `mkdir snapshots` + `up -d snapshots`), the exact holodeck crontab lines mirrored from `deploy/run_dump.sh` (`10 3 * * 0 …weekly`, `10 4 1 * * …monthly`, install owned by 04-07), dump-side retention (8 weekly / 12 monthly via `--retain`), and the **FALLBACK BRANCH** as exact-file instructions (DNS direct + port-forward → delete the `auto_https off` block, bare site address, `80:80`+`443:80` in prod override, same external curl verification). Consistency updates: ports table row, prod container table row (`ovid-prod-snapshots 8101→80`), Cloudflare DNS table row for `snapshots.oviddb.org`.

No application code changed. Coupling with 04-02 honored: this plan only READ the `deploy/run_dump.sh` path and snapshots-root layout (both verified present/consistent — cron lines copied from the script's current header, layout matches 04-02-SUMMARY's `{root}/YYYY/…` + relative `latest`).

## Verify Outputs

- **Compose validation — static fallback RAN** (`python` yaml parse with a custom loader for the project's `!reset`/`!override` tags, `/private/tmp/opencode/check_compose_0405.py`): **17/17 assertions PASS** — base snapshots service (image `caddy:2`, restart, both `:ro` mounts, `expose:80`, no command override), the three sync env passthroughs verbatim, prod override (`ovid-prod-snapshots`, `8101:80`, mounts kept), and merged api `8100:8000` / web `3100:3000` / db `!reset []` unchanged.
  - *Why fallback:* `docker` CLI exists but has **no compose plugin** (`docker: unknown command: docker compose`) and the daemon is down → the plan's `docker compose config --quiet` could not run locally.
- **`caddy validate` inside `caddy:2` — DEFERRED to Task 3 owner checkpoint** (no local caddy binary; `docker run` needs the dead daemon). Local substitutes: `auto_https off` ×2 and `snapshots.oviddb.org` ×2 present, braces balanced 4/4, no `browse`/`exec` directives (comment mention only). The Caddyfile matches the plan's prescribed shape (Pattern 2 adapted per owner decision 2: `http://` address + auto_https off, no browse — the research snippet's `file_server browse { hide *.key }` is superseded by the plan's "no browse at all", which is strictly safer for T-04-17).
- **Task 2 automated verify**: `grep -c "snapshots.oviddb.org" docs/nginx-oviddb-vhosts.conf` → 6; `grep -q "Snapshot hosting" docs/deployment.md` → pass; `grep -q "run_dump.sh" docs/deployment.md` → pass. `nginx -t` belongs to redshirt (plan: checkpoint owns live validation).
- **Full api suite**: `cd api && ../.venv/bin/python -m pytest -q` → **374 passed** (baseline unchanged — plan touches no python code).

## Task Commits

1. **Task 1** — `1fad4ec` `chore(04-05): behind-edge Caddy origin for snapshots.oviddb.org with snapshots compose service`
2. **Task 2** — `65594c7` `docs(04-05): redshirt snapshots vhost artifact + deployment docs (topology, cron, retention, fallback branch)`

## Pending — Task 3 (checkpoint:human-verify, owner-side; agent has no holodeck/redshirt access)

**SYNC-07 is NOT closed until this checkpoint passes.** Exact steps from the plan (fallback branch included):

1. **On redshirt:** add the `snapshots.oviddb.org` server pair from `docs/nginx-oviddb-vhosts.conf` to the nginx config, obtain/extend the certbot certificate for the subdomain (command in that file's comment), `nginx -t` then reload.
2. **On holodeck:** create the `./snapshots` directory, then `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d snapshots`. (Also run the two deferred local checks here if desired: `docker compose … config --quiet` and `docker run --rm -v "$PWD/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2 caddy validate --config /etc/caddy/Caddyfile`.)
3. Place any test file as `snapshots/latest` (or run `deploy/run_dump.sh` once if the DB has data) and from **OUTSIDE the network** run:
   - `curl -fsSI https://snapshots.oviddb.org/latest` → expect **200 with valid TLS**
   - `curl -fsS -r 0-99 https://snapshots.oviddb.org/<dated-file>` → expect **206**
4. **FALLBACK BRANCH:** if the redshirt edge change is impossible, follow the fallback paragraph in `docs/deployment.md` §8 (DNS direct to holodeck + Caddy `auto_https` on) and re-run step 3.

**Resume signal:** reply "edge verified" (noting which branch was used), or describe what failed.

## Deviations from Plan

None material — plan executed as written for tasks 1–2. Two verification-substitutions (not code deviations), both recorded above: `caddy validate` and `docker compose config --quiet` could not run on this machine (no caddy binary; docker CLI without compose plugin, daemon down) and are handed to the Task 3 checkpoint; the plan's own fallback static check ran in their place.

## Authentication Gates

None.

## Threat Register Disposition (04-RESEARCH T-04-17/18/19/SC)

- **T-04-17** (over-serving): mitigated as planned — `:ro` bind of a dedicated root, `file_server` without browse, dump/retention are the only writers.
- **T-04-18** (ACME behind edge): mitigated — `auto_https off` primary per owner decision 2; live chain proof + fallback branch live in the Task 3 checkpoint.
- **T-04-19** (unbounded downloads): accepted per plan (small files, few mirrors/day, Cloudflare caching).
- **T-04-SC** (image provenance): only new external artifact is `caddy:2`, the approved official library image; no package installs occurred.

## Windows Ledger

No stubs, skipped tests, TODOs, or deviation defects to record — `gsd_run windows append` not invoked (nothing qualifies).

## Next Readiness

- **04-07 (owner ops plan)** inherits: crontab install lines (already mirrored in docs §8 and run_dump.sh), snapshots dir creation, `up -d snapshots`, and this plan's Task 3 checkpoint items (nginx vhost, cert SAN extension, external curl).
- The Caddyfile/compose pair is shaped so a 04-07 retention-cron or ping-check addition needs no changes here.

---
*Phase: 04-sync-protocol-mirror-hardening*
*Tasks 1–2 completed: 2026-11-30 — Task 3 pending owner checkpoint*

## Self-Check: PASSED

- `deploy/Caddyfile`, `docs/nginx-oviddb-vhosts.conf`, `docs/deployment.md`, `docker-compose.yml`, `docker-compose.prod.yml` all present on disk with the committed changes.
- Commits `1fad4ec`, `65594c7` are ancestors of HEAD on `gsd/phase-04-sync-protocol-mirror-hardening`; ledger-measured plan commit count: 2 (before `eb496d1`, after `65594c7`).
- Full api suite re-run post-commits: 374 passed.
