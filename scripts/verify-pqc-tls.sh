#!/usr/bin/env bash
# Verify live TLS 1.3 post-quantum hybrid key exchange (X25519MLKEM768) and HSTS headers (PQC-06).
set -euo pipefail

if [ "$#" -gt 0 ]; then
  HOSTS=("$@")
else
  HOSTS=("oviddb.org" "api.oviddb.org" "snapshots.oviddb.org")
fi

command -v openssl >/dev/null 2>&1 || { echo "openssl (3.5+) is required" >&2; exit 1; }
command -v curl >/dev/null 2>&1 || { echo "curl is required" >&2; exit 1; }

openssl_ver_out="$(openssl version 2>/dev/null || true)"
if [[ "$openssl_ver_out" =~ OpenSSL[[:space:]]+([0-9]+)\.([0-9]+) ]]; then
  ossl_major="${BASH_REMATCH[1]}"
  ossl_minor="${BASH_REMATCH[2]}"
  if (( ossl_major < 3 || (ossl_major == 3 && ossl_minor < 5) )); then
    echo "FAIL: client OpenSSL >= 3.5 is required for X25519MLKEM768 (found: ${openssl_ver_out})" >&2
    exit 1
  fi
else
  echo "FAIL: unable to determine OpenSSL version (got: ${openssl_ver_out})" >&2
  exit 1
fi

for host in "${HOSTS[@]}"; do
  echo "=== Checking $host ==="
  rc=0
  tls_out="$(openssl s_client -connect "${host}:443" -servername "$host" -tls1_3 -groups X25519MLKEM768:X25519:secp384r1 -verify_return_error </dev/null 2>&1)" || rc=$?
  echo "$tls_out" | grep -E "Protocol|Negotiated TLS1.3 group|Server Temp Key|Verify return code" || true
  if [ "$rc" -ne 0 ]; then
    echo "FAIL: openssl s_client failed for $host (exit $rc)" >&2
    echo "$tls_out" >&2
    exit 1
  fi
  if ! echo "$tls_out" | grep -q "Negotiated TLS1.3 group: X25519MLKEM768"; then
    echo "FAIL: $host did not negotiate X25519MLKEM768" >&2
    exit 1
  fi
  headers="$(curl -sSI "https://${host}/" || true)"
  hsts_line="$(echo "$headers" | grep -i "^strict-transport-security:" | head -n 1 || true)"
  if [ -z "$hsts_line" ]; then
    echo "FAIL: $host missing Strict-Transport-Security header" >&2
    exit 1
  fi
  if [[ "$hsts_line" =~ max-age=([0-9]+) ]]; then
    max_age="${BASH_REMATCH[1]}"
    if (( max_age < 31536000 )); then
      echo "FAIL: $host Strict-Transport-Security max-age=${max_age} < 31536000" >&2
      exit 1
    fi
  else
    echo "FAIL: $host Strict-Transport-Security missing max-age (${hsts_line})" >&2
    exit 1
  fi
done

echo "PASS: All hosts negotiated TLS 1.3 X25519MLKEM768"
