# How to release OVID and `ovid-client`

Run this checklist before tagging any public OVID or `ovid-client` release.

## 1. Automated CI & Tests

- [ ] `PYTHONPATH=api pytest api/tests -q` — 100% passing
- [ ] `pytest ovid-client/tests -q` — 100% passing
- [ ] `pytest arm/tests -q` — 100% passing
- [ ] `cd web && npm test && npm run build` — passing
- [ ] `mkdocs build --strict` — zero errors or warnings

## 2. Performance Gate

- [ ] Run `.github/workflows/loadtest.yml` (`profile=load`, 100 users, 3m against `gunicorn -w 4` + Redis + Postgres 16)
- [ ] Confirm `p95 <= 500ms` and error ratio `<= 1%`

## 3. Post-Quantum TLS & Security Gate

- [ ] Run `./scripts/verify-pqc-tls.sh` against `oviddb.org`, `api.oviddb.org`, and `snapshots.oviddb.org` (`X25519MLKEM768` + HSTS)
- [ ] Confirm `OVID_ENV=production`, `SESSION_COOKIE_SECURE=true`, `OVID_SECRET_KEY` (≥ 48 bytes), and daily `deploy/backup_db.sh` (`age -r age1pq1...`)

## 4. Hardware Real-Disc Gate

- [ ] Run real-disc tests across ≥ 2 physical drives (Linux + macOS):
  ```bash
  cd ovid-client
  OVID_TEST_DISC_PATH=/path/to/drive1 OVID_TEST_DISC_PATH_2=/path/to/drive2 \
    python -m pytest tests/test_bd_real_disc.py -v -m real_disc
  ```
- [ ] Verify `ovid scan` against physical DVD, Blu-ray, and UHD discs

## 5. Publication

- [ ] Push `ovid-client-v<version>` tag → verify PyPI (`ovid-client==<version>`) and GitHub Release tarballs + `SHA256SUMS.txt`
- [ ] Verify `https://snapshots.oviddb.org/latest` (`200` + `Range` `206`) and `docker compose --profile mirror up`
- [ ] Push `v<version>` tag → verify GitHub Release
