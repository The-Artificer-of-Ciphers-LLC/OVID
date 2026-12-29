# About OVID's Post-Quantum Security Posture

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
| **Cloudflare ↔ `redshirt` nginx** | OpenSSL 3.5+, `ssl_ecdh_curve` preferring `X25519MLKEM768`, ECDSA P-384 SAN cert, HSTS | Configured in `docs/nginx-oviddb-vhosts.conf` |
| **Outbound API & Sync TLS** | `python:3.12-slim-trixie` (Debian 13 / OpenSSL 3.5 LTS) | Automatic `X25519MLKEM768` on `httpx` OAuth & mirror sync |
| **Snapshots Origin (`Caddy`)** | `caddy:2.10-alpine` (Go 1.24+ native `X25519MLKEM768`) | Behind `redshirt` edge (`auto_https off`) |
| **Session JWTs** | `HS384` (HMAC-SHA384), ≥ 32-byte `OVID_SECRET_KEY` enforced at boot | Accepts `HS256` during rolling upgrade |
| **DB OAuth Client Secrets** | **AES-256-GCM** (`enc:v1:...`) via HKDF-SHA384 | Protects `mastodon_oauth_clients.client_secret` at rest |
| **Off-Site DB Backups** | `age` v1.3+ hybrid **ML-KEM-768 + X25519** (`age1pq1...` strictly enforced) | Implemented in `deploy/backup_db.sh` |
| **Anti-Sybil IP Hash** | Salted `HMAC-SHA256` on truncated `/24` or `/48` | Symmetric; no asymmetric exposure |

## Tier 2 Posture — Implemented (v0.4.0)

Tier 2 adds post-quantum protection to the internal LAN reverse-proxy hop and provides offline hybrid cryptographic authenticity for CC0 snapshots and GitHub Releases.

### 1. Redshirt ↔ Holodeck LAN Hop

- **WireGuard + 256-bit `PresharedKey`:** Wraps the internal `192.168.0.28` reverse-proxy hop in a WireGuard tunnel (`10.100.0.1` ↔ `10.100.0.2`, templates in `deploy/wireguard/`). WireGuard's Noise_IKpsk2 handshake mixes a 256-bit `PresharedKey` into the session key derivation, providing quantum-resistant confidentiality against passive LAN capture. `redshirt` nginx `proxy_pass` and `docker-compose.prod.yml` port bindings default to `10.100.0.2`.
- **Optional Rosenpass Sidecar:** Rotates the WireGuard `PresharedKey` approximately every two minutes using a hybrid **ML-KEM-1024** (+ Classic McEliece) key exchange (`deploy/wireguard/rosenpass-ovid.toml.example` and `deploy/wireguard/rosenpass-redshirt.toml.example`).
- **Verification:** Run `./scripts/verify-pqc-lan.sh` on `redshirt` or `holodeck` to confirm every `wg-ovid` peer has a non-`(none)` `PresharedKey`, an active handshake, `0600` key/config permissions, and (if installed) an active `rosenpass` service.

### 2. Hybrid Snapshot & Release Signatures (`ML-DSA-87+Ed25519`)

Weekly/monthly CC0 snapshots (`api/scripts/dump_cc0.py`) and GitHub Release `SHA256SUMS.txt` manifests (`.github/workflows/release.yml`) support detached hybrid signatures combining **FIPS 204 `ML-DSA-87`** and **`Ed25519`** via OpenSSL 3.5+ (`api/app/pqc_signing.py`, `scripts/pqc_sign.py`). Both algorithms must verify over the domain-separated canonical v2 manifest (`OVID-PQC-SIG-V2\n...`) binding `version`, `algorithm`, `key_id`, `filename`, `sha256`, and `signed_at` (with backward-compatible verification of `version: 1` raw-bytes envelopes). Verification fails closed and never downgrades to single-algorithm verification.

- **Detached `.sig.json` envelope schema (`<artifact>.sig.json`, version 2):**

  ```json
  {
    "version": 2,
    "algorithm": "ML-DSA-87+Ed25519",
    "key_id": "ovid-release-v1",
    "signed_at": "2026-12-12T00:00:00Z",
    "filename": "ovid-snapshot-20261212.ndjson.gz",
    "sha256": "<lowercase 64-char hex sha256 of raw file bytes>",
    "mldsa87_sig": "<base64 of raw ML-DSA-87 signature over canonical v2 manifest>",
    "ed25519_sig": "<base64 of raw Ed25519 signature over canonical v2 manifest>"
  }
  ```

- **Key rotation (`pubkey-bundle.json`):** Supports both single-key bundles (`key_id` strictly required and matched) and multi-key rotation bundles (`keys` mapping `key_id` to public keys with optional `revoked` and `not_after` ISO-8601 expiry enforcement).

- **Key generation, signing, and verification (`scripts/pqc_sign.py`):**

  ```bash
  # Generate a hybrid keypair + pubkey-bundle.json (requires OpenSSL 3.5+)
  python3 scripts/pqc_sign.py keygen --out-dir ./keys --key-id ovid-release-v1

  # Sign an artifact (produces <file>.sig.json)
  python3 scripts/pqc_sign.py sign SHA256SUMS.txt \
    --mldsa87-key ./keys/mldsa87.key.pem \
    --ed25519-key ./keys/ed25519.key.pem \
    --key-id ovid-release-v1

  # Verify a GitHub Release SHA256SUMS.txt.sig.json or snapshot .sig.json
  python3 scripts/pqc_sign.py verify SHA256SUMS.txt \
    --sig SHA256SUMS.txt.sig.json \
    --pubkey-bundle ./keys/pubkey-bundle.json
  ```

- **Mirror bootstrap Gate 0 (`sync.py --bootstrap`):** When `--pubkey-bundle` (or `SYNC_VERIFY_PUBKEY_BUNDLE`) is configured, `api/scripts/sync.py --bootstrap` fetches `<snapshot_url>.sig.json` and verifies both `ML-DSA-87` and `Ed25519` signatures before Gate 1 SHA-256 verification. Pass `--require-signature` (or `SYNC_REQUIRE_SIGNATURE=true`) to fail closed if no public key bundle is provided.

## Verification

See [How to deploy OVID](deployment.md) for `scripts/verify-pqc-tls.sh`, `scripts/verify-pqc-lan.sh`, `openssl s_client`, and snapshot signing configuration.
