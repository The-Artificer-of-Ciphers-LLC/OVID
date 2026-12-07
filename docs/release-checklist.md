# Release Checklist (`v0.3.0` / `ovid-client`)

Run this checklist before tagging any public OVID or `ovid-client` release.

## 1. Automated CI & Tests

- [ ] `PYTHONPATH=api pytest api/tests -q` — 100% passing
- [ ] `pytest ovid-client/tests -q` — 100% passing
- [ ] `pytest arm/tests -q` — 100% passing
- [ ] `cd web && npm test && npm run build` — passing
- [ ] `mkdocs build --strict` — zero errors

## 2. Performance Gate (`PERF-01` / `PERF-02` / `PERF-03`)

- [ ] Run `.github/workflows/loadtest.yml` (`profile=load`, 100 users, 3m against `gunicorn -w 4` + Redis + Postgres 16)
- [ ] Confirm `p95 <= 500ms` and error ratio `<= 1%`

## 3. Post-Quantum TLS & Security Gate (`ADR-0002`)

- [ ] Run `./scripts/verify-pqc-tls.sh` against `oviddb.org`, `api.oviddb.org`, `snapshots.oviddb.org` (`X25519MLKEM768` + HSTS)
- [ ] Confirm `OVID_ENV=production`, `SESSION_COOKIE_SECURE=true`, `OVID_SECRET_KEY` (>= 48 bytes), and daily `deploy/backup_db.sh` (`age -r age1pq1...`)

## 4. Hardware Real-Disc Gate (`docs/contributing.md`)

- [ ] Run `ovid-client/tests/test_bd_real_disc.py -m real_disc` across >= 2 physical drives (Linux + macOS)
- [ ] Verify `ovid scan` against physical DVD and Blu-ray discs (`05-07`)

## 5. Publication

- [ ] Push `ovid-client-v0.3.0` tag → verify PyPI (`ovid-client==0.3.0`) + GitHub Release tarballs & `SHA256SUMS.txt`
- [ ] Verify `https://snapshots.oviddb.org/latest` (200 + Range 206) and `docker compose --profile mirror up`
