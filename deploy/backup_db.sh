#!/usr/bin/env bash
# OVID PostgreSQL off-site backup encrypted with post-quantum hybrid age (ML-KEM-768 + X25519).
# See docs/adr/0002-post-quantum-cryptography-posture.md (PQC-05).
set -euo pipefail
umask 077
export PATH="${HOME}/.local/bin:${PATH}"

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

: "${OVID_BACKUP_AGE_PQ_RECIPIENT:?OVID_BACKUP_AGE_PQ_RECIPIENT (age1pq1...) must be set}"

BACKUP_DIR="${OVID_BACKUP_DIR:-${HOME}/backups/ovid}"
mkdir -p "$BACKUP_DIR"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/ovid-db-${STAMP}.dump.age"

command -v age >/dev/null 2>&1 || { echo "age CLI (v1.3+) is required" >&2; exit 1; }

docker compose "${COMPOSE_ARGS[@]}" -f docker-compose.yml -f docker-compose.prod.yml \
  exec -T db pg_dump -U "${OVID_DB_USER:-ovid}" -Fc "${OVID_DB_NAME:-ovid}" \
  | age -r "$OVID_BACKUP_AGE_PQ_RECIPIENT" -o "$OUT_FILE"

sha256sum "$OUT_FILE" > "${OUT_FILE}.sha256" 2>/dev/null || shasum -a 256 "$OUT_FILE" > "${OUT_FILE}.sha256"
echo "[$(date -u +%FT%TZ)] backup_complete file=$OUT_FILE"
