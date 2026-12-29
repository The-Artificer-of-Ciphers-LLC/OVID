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

if [[ "$OVID_BACKUP_AGE_PQ_RECIPIENT" != age1pq1* ]]; then
  echo "FAIL: OVID_BACKUP_AGE_PQ_RECIPIENT must be a post-quantum hybrid recipient (age1pq1...); classical age1... keys are rejected" >&2
  exit 1
fi

BACKUP_DIR="${OVID_BACKUP_DIR:-${HOME}/backups/ovid}"
mkdir -p "$BACKUP_DIR"

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/ovid-db-${STAMP}.dump.age"
TMP_FILE="${OUT_FILE}.tmp"

cleanup() {
  rm -f "$TMP_FILE"
}
trap cleanup EXIT

command -v age >/dev/null 2>&1 || { echo "age CLI (v1.3+) is required" >&2; exit 1; }
age_ver_raw="$(age --version 2>/dev/null || true)"
age_ver="${age_ver_raw#v}"
if [[ "$age_ver" =~ ^([0-9]+)\.([0-9]+) ]]; then
  age_major="${BASH_REMATCH[1]}"
  age_minor="${BASH_REMATCH[2]}"
  if (( age_major < 1 || (age_major == 1 && age_minor < 3) )); then
    echo "FAIL: age >= 1.3.0 is required for ML-KEM-768+X25519 (found: ${age_ver_raw})" >&2
    exit 1
  fi
fi

docker compose "${COMPOSE_ARGS[@]}" -f docker-compose.yml -f docker-compose.prod.yml \
  exec -T db pg_dump -U "${OVID_DB_USER:-ovid}" -Fc "${OVID_DB_NAME:-ovid}" \
  | age -r "$OVID_BACKUP_AGE_PQ_RECIPIENT" -o "$TMP_FILE"

mv -f "$TMP_FILE" "$OUT_FILE"

sha256sum "$OUT_FILE" > "${OUT_FILE}.sha256" 2>/dev/null || shasum -a 256 "$OUT_FILE" > "${OUT_FILE}.sha256"
echo "[$(date -u +%FT%TZ)] backup_complete file=$OUT_FILE"
