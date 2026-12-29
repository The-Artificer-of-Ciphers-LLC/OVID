#!/usr/bin/env bash
# OVID CC0 dump — host cron entrypoint (D-05).
#
# One wrapper for both cadences; the crontab itself is installed by the
# owner in plan 04-07.  Exact cron lines (host crontab -e on holodeck):
#
#   # Weekly CC0 snapshot — Sundays 03:10 UTC
#   10 3 * * 0  /srv/ovid/deploy/run_dump.sh weekly >> /var/log/ovid-dump/cron-weekly.log 2>&1
#   # Monthly CC0 release (NDJSON + pg_dump + retention prune) — 1st 04:10 UTC
#   10 4 1 * *  /srv/ovid/deploy/run_dump.sh monthly >> /var/log/ovid-dump/cron-monthly.log 2>&1
#
# The script itself tees to $OVID_DUMP_LOG_DIR/<mode>.log; the cron
# redirects above additionally capture cron's own mail output.
#
# Secrets (DATABASE credentials, HEALTHCHECK ping URLs) come from the
# host .env next to the compose files — sourced, never echoed (T-04-07).
set -euo pipefail

MODE="${1:-weekly}"

# Repo root = parent of this script's deploy/ dir; override via env.
REPO_ROOT="${OVID_REPO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$REPO_ROOT"

ENV_FILE="${OVID_ENV_FILE:-.env.production}"
if [ ! -f "$ENV_FILE" ] && [ -f .env ]; then
  ENV_FILE=".env"
fi

COMPOSE_ARGS=()
if [ -f "$ENV_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
  COMPOSE_ARGS+=(--env-file "$ENV_FILE")
fi

# Container path mounted from ./snapshots (docker-compose.prod.yml)
CONTAINER_SNAPSHOTS_ROOT="/srv/snapshots"
HOST_SNAPSHOTS_ROOT="${OVID_SNAPSHOTS_ROOT:-${REPO_ROOT}/snapshots}"
LOG_DIR="${OVID_DUMP_LOG_DIR:-${HOME}/.local/state/ovid-dump}"
mkdir -p "$LOG_DIR" "$HOST_SNAPSHOTS_ROOT"

case "$MODE" in
  weekly|monthly) ;;
  *) echo "usage: $0 [weekly|monthly]" >&2; exit 2 ;;
esac

# Optional Tier-2 PQC snapshot signing (ADR-0002).
# When configured (in .env.production or host env), pass signing env vars into
# the api container. Mount the host key directory read-only into the container
# (e.g., via a docker-compose.prod.yml volume ./keys:/srv/keys:ro) and set
# OVID_SIGNING_MLDSA87_KEY_PATH / OVID_SIGNING_ED25519_KEY_PATH to the
# container-side paths (e.g., /srv/keys/mldsa87.pem). When unset, dump_cc0.py
# skips signing and cron behavior is unchanged.
SIGNING_ENV_ARGS=()
if [ -n "${OVID_SIGNING_MLDSA87_KEY_PATH:-}" ]; then
  SIGNING_ENV_ARGS+=(-e "OVID_SIGNING_MLDSA87_KEY_PATH=${OVID_SIGNING_MLDSA87_KEY_PATH}")
fi
if [ -n "${OVID_SIGNING_ED25519_KEY_PATH:-}" ]; then
  SIGNING_ENV_ARGS+=(-e "OVID_SIGNING_ED25519_KEY_PATH=${OVID_SIGNING_ED25519_KEY_PATH}")
fi
if [ -n "${OVID_SIGNING_KEY_ID:-}" ]; then
  SIGNING_ENV_ARGS+=(-e "OVID_SIGNING_KEY_ID=${OVID_SIGNING_KEY_ID}")
fi

# Prod compose file pair (holodeck style, docs/deployment.md). The api container
# mounts ./snapshots:/srv/snapshots and never needs Docker socket access; in
# monthly mode pg_dump runs host-side directly against the db container.
echo "[$(date -u +%FT%TZ)] run_dump mode=$MODE root=$REPO_ROOT snapshots=$HOST_SNAPSHOTS_ROOT"
docker compose "${COMPOSE_ARGS[@]}" -f docker-compose.yml -f docker-compose.prod.yml \
  run --rm --user "$(id -u):$(id -g)" ${SIGNING_ENV_ARGS[@]+"${SIGNING_ENV_ARGS[@]}"} \
  api python scripts/dump_cc0.py --snapshots-root "$CONTAINER_SNAPSHOTS_ROOT" \
  2>&1 | tee -a "$LOG_DIR/${MODE}.log"

if [ "$MODE" = "monthly" ]; then
  YEAR_DIR="${HOST_SNAPSHOTS_ROOT}/$(date -u +%Y)"
  DUMP_PATH="${YEAR_DIR}/ovid-pgdump-$(date -u +%Y%m).dump"
  mkdir -p "$YEAR_DIR"
  docker compose "${COMPOSE_ARGS[@]}" -f docker-compose.yml -f docker-compose.prod.yml \
    exec -T db pg_dump -U "${OVID_DB_USER:-ovid}" -Fc \
    --exclude-table=users \
    --exclude-table=user_oauth_links \
    --exclude-table=pending_account_links \
    --exclude-table=auth_codes \
    --exclude-table=oauth_states \
    --exclude-table=mastodon_oauth_clients \
    --exclude-table=disc_edits \
    --exclude-table=disc_votes \
    --exclude-table=federation_outbox \
    "${OVID_DB_NAME:-ovid}" > "${DUMP_PATH}.tmp"
  mv -f "${DUMP_PATH}.tmp" "$DUMP_PATH"
  (cd "$YEAR_DIR" && (sha256sum "$(basename "$DUMP_PATH")" || shasum -a 256 "$(basename "$DUMP_PATH")") > "$(basename "$DUMP_PATH").sha256")
  echo "[$(date -u +%FT%TZ)] monthly_pgdump_complete path=$DUMP_PATH" | tee -a "$LOG_DIR/${MODE}.log"
  docker compose "${COMPOSE_ARGS[@]}" -f docker-compose.yml -f docker-compose.prod.yml \
    run --rm --user "$(id -u):$(id -g)" api python scripts/dump_cc0.py --snapshots-root "$CONTAINER_SNAPSHOTS_ROOT" --retain \
    2>&1 | tee -a "$LOG_DIR/${MODE}.log"
fi
