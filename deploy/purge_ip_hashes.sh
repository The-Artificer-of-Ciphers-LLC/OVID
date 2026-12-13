#!/usr/bin/env bash
# OVID 90-day anti-Sybil ip_hash retention purge — host cron entrypoint.
#
# Suggested daily cron entry (holodeck):
#   15 3 * * *  /srv/ovid/deploy/purge_ip_hashes.sh >> /var/log/ovid-dump/cron-purge-ip-hash.log 2>&1
set -euo pipefail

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

docker compose "${COMPOSE_ARGS[@]}" -f docker-compose.yml -f docker-compose.prod.yml \
  exec -T api python scripts/purge_ip_hashes.py "$@"
