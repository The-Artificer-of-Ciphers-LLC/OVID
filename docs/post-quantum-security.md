# Post-Quantum Security Posture

OVID's post-quantum cryptography (PQC) strategy prioritizes **confidentiality and key-exchange layers today** to defeat **Harvest-Now, Decrypt-Later (HNDL)** attacks, while keeping public disc fingerprints immutable and preserving interoperability with external OAuth providers and older HTTP clients.

For the underlying architectural decision record, see [ADR-0002](adr/0002-post-quantum-cryptography-posture.md).

## Threat Model: HNDL vs. Active Forgery vs. Public Identifiers

- **Confidentiality and key exchange (high HNDL urgency):** Auth callbacks, session cookies, Bearer JWTs, user emails, and off-site PostgreSQL backups (`users`, `disc_edits.ip_hash`, `mastodon_oauth_clients.client_secret`) must be protected against passive recording today.
- **Signatures and authentication (CRQC active forgery only):** Public X.509 certificates and external OAuth ID tokens (Apple RS256, GitHub/Google OAuth) cannot be retroactively forged against past recorded traffic. They transition as CAs and OAuth providers standardize FIPS 204 (`ML-DSA`).
- **Public disc fingerprints (non-secret identifiers):** `dvd1-*` / `bd2-*` / `uhd2-*` already use SHA-256 (128-bit post-quantum collision floor). `dvdread1-*` (MD5) and `bd1-aacs-*` / `uhd1-aacs-*` (SHA-1) are fixed by external `libdvdread` and AACS conventions and carry zero confidentiality requirements.

## Layer-by-Layer Cryptographic Inventory

| Surface | Tier 1 Posture (v0.3.0) | Notes |
|---|---|---|
| **Visitor ↔ Cloudflare Edge** | TLS 1.3 + `X25519MLKEM768` | Automatic on Cloudflare; `Full (strict)` SSL/TLS mode |
| **Cloudflare ↔ `redshirt` nginx** | OpenSSL 3.5+, unpinned curves (`X25519MLKEM768`), ECDSA P-384 SAN cert, HSTS | Configured in `docs/nginx-oviddb-vhosts.conf` |
| **Outbound API & Sync TLS** | `python:3.12-slim-trixie` (Debian 13 / OpenSSL 3.5 LTS) | Automatic `X25519MLKEM768` on `httpx` OAuth & mirror sync |
| **Snapshots Origin (`Caddy`)** | `caddy:2.10-alpine` (Go 1.24+ native `X25519MLKEM768`) | Behind `redshirt` edge (`auto_https off`) |
| **Session JWTs** | `HS384` (HMAC-SHA384), ≥ 32-byte `OVID_SECRET_KEY` enforced at boot | Accepts `HS256` during rolling upgrade |
| **DB OAuth Client Secrets** | **AES-256-GCM** (`enc:v1:...`) via HKDF-SHA384 | Protects `mastodon_oauth_clients.client_secret` at rest |
| **Off-Site DB Backups** | `age` v1.3+ hybrid **ML-KEM-768 + X25519** (`age1pq1...`) | Implemented in `deploy/backup_db.sh` |
| **Anti-Sybil IP Hash** | Salted `HMAC-SHA256` on truncated `/24` or `/48` | Symmetric; no asymmetric exposure |

## Tier 2 Roadmap (v0.3.1 / v0.4.0)

1. **Redshirt ↔ Holodeck LAN Hop:** Wrap the internal `192.168.0.28` proxy hop in WireGuard with a 256-bit `PresharedKey` (and optional Rosenpass sidecar).
2. **Signed Snapshots & Releases:** Attach FIPS 204 `ML-DSA-87` (+ Ed25519 hybrid) signatures to weekly/monthly CC0 snapshots and GitHub Release `SHA256SUMS`, verified in `api/scripts/sync.py --bootstrap`.

## Operator Verification

Run `scripts/verify-pqc-tls.sh` from a host with OpenSSL 3.5+ to verify `X25519MLKEM768` negotiation and HSTS headers across `oviddb.org`, `api.oviddb.org`, and `snapshots.oviddb.org`:

```bash
./scripts/verify-pqc-tls.sh
```

Or check an individual endpoint directly:

```bash
openssl s_client -connect api.oviddb.org:443 -servername api.oviddb.org \
  -tls1_3 -groups X25519MLKEM768 </dev/null 2>&1 | grep -E "Protocol|Negotiated TLS1.3 group"
```
