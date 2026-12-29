# ADR-0002: Post-Quantum Cryptography Posture and Hybrid Transition

- Status: Accepted
- Date: 2026-12-07

## Context

OVID is an open, community-driven video disc identification database (CC0 1.0 metadata, AGPL-3.0 code). While OVID's catalog of disc fingerprints, titles, tracks, and chapters is intentionally public under CC0, OVID also handles confidentiality-sensitive data and credentials:

1. **Authentication and session traffic**: OAuth 2.0 / OIDC authorization codes, provider access tokens, `HttpOnly` session cookies, CLI Bearer JWTs, and user emails/IPs across `Client ↔ Cloudflare ↔ redshirt (nginx) ↔ holodeck (api/web)` and `holodeck ↔ OAuth providers`.
2. **Off-site database backups**: Automated daily PostgreSQL dumps (`pg_dump`) shipped to off-site object storage (S3 / Backblaze B2), which contain `users`, `disc_edits.ip_hash`, `pending_account_links`, and `mastodon_oauth_clients.client_secret`.
3. **Database-stored OAuth client secrets**: Dynamic Mastodon client registrations (`mastodon_oauth_clients.client_secret`) stored in PostgreSQL.

An adversary capable of passive traffic capture or backup exfiltration can record ciphertext today and decrypt it once a cryptanalytically relevant quantum computer (CRQC) breaks classical X25519, ECDH, or RSA key exchange (**Harvest-Now, Decrypt-Later / HNDL**). By contrast, public disc fingerprints (`dvd1-*`, `bd2-*`, `uhd2-*` using SHA-256; `dvdread1-*` using MD5; `bd1-aacs-*`/`uhd1-aacs-*` using SHA-1) are public content-derived identifiers, not cryptographic secrets, and must remain immutable per [ADR-0001](0001-stage-libdvdread-disc-identity-migration.md).

National cybersecurity agencies have converged on concrete post-quantum cryptography (PQC) standards and migration timelines:

- **NIST**: Finalized **FIPS 203** (ML-KEM), **FIPS 204** (ML-DSA), and **FIPS 205** (SLH-DSA) in August 2024, with **NIST IR 8547** targeting deprecation of quantum-vulnerable public-key algorithms after 2030 and disallowance by 2035.
- **NSA CNSA 2.0**: Establishes 2025–2033 transition gates specifying **ML-KEM-1024**, **ML-DSA-87**, **AES-256**, and **SHA-384+**.
- **CISA, BSI (Germany), and NCSC (UK)**: Recommend immediate **hybrid** key exchange (combining classical X25519 or P-384 with NIST FIPS 203 ML-KEM) and 256-bit symmetric keys for confidentiality-critical layers while public X.509/ACME signature ecosystems standardize.

## Decision

Adopt a threat-prioritized, three-tier post-quantum cryptography posture modeled on the HNDL-first boundary principle:

### Tier 1 — Implemented Now (v0.3.0 MVP Launch, Zero Breaking Changes)

1. **Perimeter & Origin TLS (`Cloudflare ↔ redshirt nginx`)**:
   - Serve `oviddb.org`, `api.oviddb.org`, and `snapshots.oviddb.org` behind Cloudflare with `Full (strict)` SSL/TLS and hybrid PQC key exchange (`X25519MLKEM768`) enabled.
   - Run `redshirt` nginx on **OpenSSL 3.5+**, enable `TLSv1.2` + `TLSv1.3` with `ssl_ecdh_curve X25519MLKEM768:X25519:prime256v1:secp384r1;` so `X25519MLKEM768` negotiates first, enforce `Strict-Transport-Security`, `X-Content-Type-Options: nosniff`, and `Referrer-Policy`, and issue Let's Encrypt **ECDSA P-384 (`secp384r1`)** SAN certificates.
2. **Outbound API & Mirror Sync TLS (`api/`, `sync`)**:
   - Build `api` on `python:3.12-slim-trixie` (Debian 13 / **OpenSSL 3.5 LTS**) so `httpx` OAuth callbacks and mirror sync clients negotiate `X25519MLKEM768` automatically.
   - Pin `snapshots` Caddy origin to `caddy:2.10-alpine` (Go 1.24+ native `X25519MLKEM768`).
3. **Symmetric Session Tokens & At-Rest Secret Encryption**:
   - Enforce `OVID_SECRET_KEY` ≥ 32 bytes at startup (rejecting known weak defaults and low-entropy keys in production).
   - Sign OVID JWTs with **`HS384`** (HMAC-SHA384, providing CNSA 2.0-aligned 192-bit post-quantum margin against Grover's algorithm while accepting `HS256` during transition).
   - Encrypt `mastodon_oauth_clients.client_secret` at rest using **AES-256-GCM** (`enc:v1:...` versioned envelope, 256-bit key derived via HKDF-SHA384 from `OVID_ENCRYPTION_KEY` or `OVID_SECRET_KEY`).
4. **Off-Site Database Backups**:
   - Encrypt off-site `pg_dump` archives with **`age` v1.3+ hybrid `ML-KEM-768 + X25519`** (`age1pq1...` strictly enforced / `AGE-SECRET-KEY-PQ-1...`) via `deploy/backup_db.sh`.

### Tier 2 — Implemented (v0.4.0)

1. **Private LAN Proxy Hop (`redshirt ↔ holodeck`)**:
   - Wrap the `192.168.0.28` reverse-proxy hop in a **WireGuard** tunnel (`10.100.0.1` ↔ `10.100.0.2`) with a mandatory 256-bit **`PresharedKey`** (`deploy/wireguard/`), routing `redshirt` nginx `proxy_pass` and `docker-compose.prod.yml` host bindings through `10.100.0.2`, with optional **Rosenpass** sidecar (`rosenpass-ovid.toml.example`, `rosenpass-redshirt.toml.example`) for ~2-minute `ML-KEM-1024` (+ Classic McEliece) PSK rotation.
   - Verified via `scripts/verify-pqc-lan.sh`.
2. **Offline Snapshot & Release Signatures**:
   - Attach detached **FIPS 204 `ML-DSA-87` + `Ed25519`** hybrid `.sig.json` signature envelopes (v2 canonical manifest binding `version`, `algorithm`, `key_id`, `filename`, `sha256`, `signed_at`; v1 backward-compatible verification; multi-key `pubkey-bundle.json` rotation with revocation/`not_after` checks) via OpenSSL 3.5+ (`api/app/pqc_signing.py`, `scripts/pqc_sign.py`) to weekly/monthly CC0 snapshots (`api/scripts/dump_cc0.py`) and GitHub Release `SHA256SUMS.txt` (`.github/workflows/release.yml`, default `key_id`: `ovid-release-v1`).
   - Verified in `api/scripts/sync.py --bootstrap` **Gate 0** prior to Gate 1 SHA-256 verification.

### Tier 3 — Ecosystem-Gated (Public Standards)

- Public Let's Encrypt `ML-DSA` X.509 certificates, PQC OAuth/JOSE (`ML-DSA` ID tokens from Apple/Google/GitHub), and retiring TLS 1.2 fallback remain gated on upstream CA, browser, and OAuth provider standardization.

## Consequences

- **Immediate HNDL protection**: External HTTPS, outbound OAuth/sync TLS, stored Mastodon client secrets, JWTs, and off-site DB backups achieve post-quantum confidentiality and Grover-safe symmetric margins without breaking any existing client or OAuth provider.
- **Zero fingerprint churn**: Public disc fingerprints (`dvd1-*`, `dvdread1-*`, `bd2-*`, `bd1-aacs-*`) are unchanged.
- **Verification**: `scripts/verify-pqc-tls.sh` verifies live `X25519MLKEM768` negotiation and security headers; `api/tests/test_phase_4_1_security_pqc.py` and `api/tests/test_auth_config.py` verify AES-256-GCM roundtrips, HS384 JWTs, and startup secret-strength enforcement.

## Related Documentation

- [Post-Quantum Security Posture](../post-quantum-security.md)
- [ADR-0001: Stage libdvdread Disc Identity Migration](0001-stage-libdvdread-disc-identity-migration.md)
- [Deployment Guide](../deployment.md)
