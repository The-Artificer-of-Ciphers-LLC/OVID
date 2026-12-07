#!/usr/bin/env bash
# Verify live TLS 1.3 post-quantum hybrid key exchange (X25519MLKEM768) and HSTS headers (PQC-06).
set -euo pipefail

HOSTS=("${@:-oviddb.org api.oviddb.org snapshots.oviddb.org}")
if [ "$#" -gt 0 ]; then
  HOSTS=("$@")
else
  HOSTS=("oviddb.org" "api.oviddb.org" "snapshots.oviddb.org")
fi

command -v openssl >/dev/null 2>&1 || { echo "openssl (3.5+) is required" >&2; exit 1; }
command -v curl >/dev/null 2>&1 || { echo "curl is required" >&2; exit 1; }

for host in "${HOSTS[@]}"; do
  echo "=== Checking $host ==="
  tls_out="$(openssl s_client -connect "${host}:443" -servername "$host" -tls1_3 -groups X25519MLKEM768 </dev/null 2>&1 || true)"
  echo "$tls_out" | grep -E "Protocol|Negotiated TLS1.3 group|Server Temp Key" || true
  if ! echo "$tls_out" | grep -q "Negotiated TLS1.3 group: X25519MLKEM768"; then
    echo "FAIL: $host did not negotiate X25519MLKEM768" >&2
    exit 1
  fi
  headers="$(curl -fsSI "https://${host}/" || true)"
  if ! echo "$headers" | grep -qi "^strict-transport-security:"; then
    echo "WARN: $host missing Strict-Transport-Security header" >&2
  fi
done

echo "PASS: All hosts negotiated TLS 1.3 X25519MLKEM768"
