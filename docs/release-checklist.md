# How to release OVID and `ovid-client`

Run this checklist before tagging any public OVID or `ovid-client` release.

## 1. Automated CI & Tests

- [ ] `PYTHONPATH=api pytest api/tests -q` — 100% passing
- [ ] `pytest ovid-client/tests -q` — 100% passing
- [ ] `pytest arm/tests -q` — 100% passing
- [ ] `cd js-client && npm ci && npm run typecheck && npm run build && npm test` — passing
- [ ] `PYTHONPATH=api:ovid-client/src pytest tests/test_js_parity.py -v` — 100% passing (without `OVID_SKIP_JS_PARITY=1`)
- [ ] `cd web && npm test && npm run build` — passing
- [ ] `mkdocs build --strict` — zero errors or warnings

## 2. Performance Gate

- [ ] Run `.github/workflows/loadtest.yml` (`profile=load`, 100 users, 3m against `gunicorn -w 4` + Redis + Postgres 16)
- [ ] Confirm `p95 <= 500ms` and error ratio `<= 1%`

## 3. Post-Quantum TLS & Security Gate

- [ ] Run `./scripts/verify-pqc-tls.sh` against `oviddb.org`, `api.oviddb.org`, and `snapshots.oviddb.org` (`X25519MLKEM768` + HSTS)
- [ ] Run `./scripts/verify-pqc-lan.sh` on `redshirt`/`holodeck` when the WireGuard LAN hop (`wg-ovid`) is enabled (verifies non-`(none)` 256-bit PSK, active handshake, and optional Rosenpass service)
- [ ] Verify GitHub Release `SHA256SUMS.txt.sig.json` (`ML-DSA-87+Ed25519`) with `python3 scripts/pqc_sign.py verify SHA256SUMS.txt --sig SHA256SUMS.txt.sig.json --pubkey-bundle <pubkey-bundle.json>` (when release signing keys are configured)
- [ ] Confirm `OVID_ENV=production`, `SESSION_COOKIE_SECURE=true`, `OVID_SECRET_KEY` (≥ 48 bytes), and daily `deploy/backup_db.sh` (`age -r age1pq1...`)
- [ ] Confirm `0` open GitHub CodeQL code-scanning alerts (`gh api 'repos/The-Artificer-of-Ciphers-LLC/OVID/code-scanning/alerts?state=open'` returns `[]`)

## 4. Hardware Real-Disc Gate

- [ ] Run real-disc tests across ≥ 2 physical drives (Linux + macOS):
  ```bash
  cd ovid-client
  OVID_TEST_DISC_PATH=/path/to/drive1 OVID_TEST_DISC_PATH_2=/path/to/drive2 \
    python -m pytest tests/test_bd_real_disc.py -v -m real_disc
  ```
- [ ] Verify `ovid scan` against physical DVD, Blu-ray, and UHD discs

## 5. Publication

- [ ] Tag and push `v<version>` → wait for all release jobs (`Test suite`, `Publish to PyPI` via the `pypi` GitHub Environment, `Publish to npm` for `@oviddb/client` — automatically skipped if `js-client/package.json`'s version is already published on npm, `Docker image`, `Docker web image`, 3 `CLI binary` jobs, and `GitHub Release`) to succeed; verify `ovid-client` on PyPI, `@oviddb/client` on npm (if bumped), and `ovid-api` / `ovid-web` multi-arch (`linux/amd64`, `linux/arm64`) manifests in GHCR *(use `ovid-client-v<version>` only for standalone Python client hotfixes, or `ovid-client-js-v<version>` for standalone JS SDK releases)*
- [ ] If `@oviddb/client` was released standalone via `ovid-client-js-v<version>`, wait for `Test suite`, `Publish to npm` (`@oviddb/client` with `--provenance`), and `GitHub Release (ovid-client-js)` to succeed, and verify `npm view @oviddb/client version`
- [ ] Verify `GET https://api.oviddb.org/v1/sync/snapshot` and `curl -fsSI https://snapshots.oviddb.org/latest` (`200` + `Range` `206`), and `docker compose --profile mirror up`
