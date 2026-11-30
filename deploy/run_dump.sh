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

if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

SNAPSHOTS_ROOT="${OVID_SNAPSHOTS_ROOT:-/srv/snapshots}"
LOG_DIR="${OVID_DUMP_LOG_DIR:-/var/log/ovid-dump}"
mkdir -p "$LOG_DIR" "$SNAPSHOTS_ROOT"

ARGS=(python scripts/dump_cc0.py --snapshots-root "$SNAPSHOTS_ROOT")
case "$MODE" in
  weekly) ;;
  monthly) ARGS+=(--monthly --retain) ;;
  *) echo "usage: $0 [weekly|monthly]" >&2; exit 2 ;;
esac

# Prod compose file pair (holodeck style, docs/deployment.md).  The dump
# job runs in a one-shot api container — no always-on service added (D-05).
# The api container must see the snapshots volume and, for monthly mode,
# the docker socket + CLI so dump_cc0.py can `docker compose exec -T db
# pg_dump` (version-exact client, Pattern 1.8) — wired in plan 04-07.
echo "[$(date -u +%FT%TZ)] run_dump mode=$MODE root=$REPO_ROOT snapshots=$SNAPSHOTS_ROOT"
docker compose -f docker-compose.yml -f docker-compose.prod.yml \
  run --rm api "${ARGS[@]}" 2>&1 | tee -a "$LOG_DIR/${MODE}.log"
