#!/usr/bin/env bash
# Verify LAN WireGuard PQC-protected tunnel (PSK configured, fresh handshake, optional Rosenpass sidecar) (ADR-0002).
set -euo pipefail

IFACE="wg-ovid"
MAX_AGE=180
IFACE_SET=false

usage() {
  cat <<EOF
Usage: $(basename "$0") [INTERFACE] [--max-handshake-age SECONDS]

Verify WireGuard interface PSK configuration, handshake freshness, and optional Rosenpass service.
  INTERFACE                  WireGuard interface name (default: wg-ovid)
  --max-handshake-age SEC    Maximum allowed handshake age in seconds (default: 180)
EOF
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --max-handshake-age)
      if [ "$#" -lt 2 ]; then
        echo "FAIL: --max-handshake-age requires a numeric argument" >&2
        exit 2
      fi
      MAX_AGE="$2"
      shift 2
      ;;
    --max-handshake-age=*)
      MAX_AGE="${1#*=}"
      shift
      ;;
    -*)
      echo "FAIL: unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      if [ "$IFACE_SET" = true ]; then
        echo "FAIL: unexpected positional argument: $1" >&2
        usage >&2
        exit 2
      fi
      IFACE="$1"
      IFACE_SET=true
      shift
      ;;
  esac
done

case "$MAX_AGE" in
  ''|*[!0-9]*)
    echo "FAIL: --max-handshake-age must be a non-negative integer (got '$MAX_AGE')" >&2
    exit 2
    ;;
esac

command -v wg >/dev/null 2>&1 || { echo "wg (wireguard-tools) is required" >&2; exit 1; }

echo "=== Checking WireGuard interface $IFACE ==="
if ! dump_out="$(wg show "$IFACE" dump 2>&1)"; then
  echo "FAIL: wg show $IFACE dump failed: $dump_out" >&2
  exit 1
fi

now_epoch="$(date +%s)"
peer_count=0
missing_psk=0
fresh_ok=0
best_age=""

# wg show <iface> dump: line 1 is interface; subsequent lines are peers:
# public_key  preshared_key  endpoint  allowed_ips  latest_handshake  rx  tx  keepalive
while IFS=$'\t' read -r pubkey psk _endpoint _allowed handshake _rest; do
  peer_count=$((peer_count + 1))
  if [ "$peer_count" -eq 1 ]; then
    continue
  fi

  if [ -z "$psk" ] || [ "$psk" = "(none)" ]; then
    missing_psk=$((missing_psk + 1))
  fi

  if [ -n "$handshake" ] && [ "$handshake" -gt 0 ] 2>/dev/null; then
    age=$((now_epoch - handshake))
    if [ "$age" -lt 0 ]; then
      age=0
    fi
    if [ "$age" -le "$MAX_AGE" ]; then
      fresh_ok=1
    fi
    if [ -z "$best_age" ] || [ "$age" -lt "$best_age" ]; then
      best_age="$age"
    fi
    echo "Peer ${pubkey:0:12}... psk=$([ "$psk" != "(none)" ] && echo configured || echo NONE) handshake_age=${age}s"
  else
    echo "Peer ${pubkey:0:12}... psk=$([ "$psk" != "(none)" ] && echo configured || echo NONE) handshake=NEVER"
  fi
done <<< "$dump_out"

if [ "$peer_count" -le 1 ]; then
  echo "FAIL: no WireGuard peers configured on $IFACE" >&2
  exit 1
fi

if [ "$missing_psk" -gt 0 ]; then
  echo "FAIL: $missing_psk peer(s) on $IFACE are missing a preshared-key" >&2
  exit 1
fi

if [ "$fresh_ok" -eq 0 ]; then
  echo "FAIL: no peer on $IFACE has a handshake within ${MAX_AGE}s (best=${best_age:-never})" >&2
  exit 1
fi

_check_mode_0600() {
  local path="$1"
  if [ -e "$path" ]; then
    local mode
    mode="$(stat -c '%a' "$path" 2>/dev/null || stat -f '%Lp' "$path" 2>/dev/null || true)"
    if [ "$mode" != "600" ]; then
      echo "FAIL: $path permissions are ${mode:-unknown} (expected 600)" >&2
      exit 1
    fi
    echo "PASS: $path permissions are 0600"
  fi
}

_check_mode_0600 "/etc/wireguard/${IFACE}.conf"
_check_mode_0600 "/etc/rosenpass/pqsk"

# Check optional Rosenpass systemd service status
if command -v systemctl >/dev/null 2>&1; then
  if systemctl is-active --quiet rosenpass 2>/dev/null || systemctl is-active --quiet rosenpass.service 2>/dev/null; then
    echo "PASS: rosenpass systemd service is active (ML-KEM-1024 + Classic McEliece PSK rotation)"
  elif systemctl list-unit-files 'rosenpass*' --no-legend 2>/dev/null | grep -q 'rosenpass'; then
    echo "WARN: rosenpass systemd service is installed but not active; using static WireGuard PSK" >&2
  else
    echo "INFO: rosenpass systemd service is not installed; using static WireGuard PSK"
  fi
else
  echo "INFO: systemctl not available; skipping rosenpass service check"
fi

echo "PASS: WireGuard $IFACE has PSK configured and fresh handshake (age=${best_age}s <= ${MAX_AGE}s)"
