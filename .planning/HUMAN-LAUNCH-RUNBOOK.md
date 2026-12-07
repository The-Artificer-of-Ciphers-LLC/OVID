# OVID `v0.3.0` Human Launch Runbook

This runbook lists every remaining **human-only** step required before tagging `ovid-client-v0.3.0` and `v0.3.0` (Public Launch) and moving on to `v0.4.0`.

> **Prerequisite:** PR #16 (`fix/v0.3-audit-fixes`) and PR #17 (`docs/diataxis-overhaul`) merged to `main`, and `main` pulled onto `holodeck.nomorestars.com`.

---

## Step 1: Finish Post-Quantum Backup Key Handling on `holodeck`

You already copied `/home/trekkie/.config/ovid/backup-pq-identity.txt` off `holodeck.nomorestars.com`.

1. Verify your local copy is stored safely offline (password manager and/or encrypted USB drive).
2. Remove the private key from `holodeck` (daily backups encrypt using the public `OVID_BACKUP_AGE_PQ_RECIPIENT` in `.env.production` and do not need the private key on the server):
   ```bash
   ssh trekkie@holodeck.nomorestars.com 'rm /home/trekkie/.config/ovid/backup-pq-identity.txt'
   ```
3. Verify daily encrypted backup still succeeds without the private key on host:
   ```bash
   ssh trekkie@holodeck.nomorestars.com 'PATH="$HOME/.local/bin:$PATH" /home/trekkie/OVID/deploy/backup_db.sh'
   ```
   Or trigger the systemd service directly (which already sets `PATH=/home/trekkie/.local/bin:...`):
   ```bash
   ssh trekkie@holodeck.nomorestars.com 'systemctl --user start ovid-backup-daily.service && tail -n 5 ~/.local/state/ovid-dump/cron-backup.log'
   ```

---

## Step 2: Optional Server Config on `holodeck` (Apple Sign-In & Healthchecks.io)

1. Edit `/home/trekkie/OVID/.env.production` on `holodeck` if you want to enable Apple Sign-In and/or Healthchecks.io dead-man's-switch pings:
   - Apple Sign-In (all four required; otherwise Apple Sign-In cleanly returns HTTP `501`):
     ```dotenv
     APPLE_TEAM_ID=...
     APPLE_CLIENT_ID=...
     APPLE_KEY_ID=...
     APPLE_PRIVATE_KEY="-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----"
     ```
   - Healthchecks.io ping URLs (optional):
     ```dotenv
     HEALTHCHECK_DUMP_PING_URL=https://hc-ping.com/...
     HEALTHCHECK_SYNC_PING_URL=https://hc-ping.com/...
     ```
2. Restart the API container if you changed `.env.production`:
   ```bash
   ssh trekkie@holodeck.nomorestars.com 'cd /home/trekkie/OVID && docker compose -f docker-compose.prod.yml --env-file .env.production up -d api'
   ```
3. Verify Apple login endpoint (returns `302` if configured, `501` if intentionally disabled):
   ```bash
   curl -i -s https://api.oviddb.org/v1/auth/apple/login | head -n 5
   ```

---

## Step 3: Live Browser OAuth & Web UI UAT (`01-HUMAN-UAT.md`)

Open `https://oviddb.org` in a browser and verify each item (see `.planning/phases/01-security-hardening-infrastructure/01-HUMAN-UAT.md` for full background):

1. **GitHub OAuth:** Click Sign In → GitHub → authorize → confirm redirect back to `https://oviddb.org` signed in with `HttpOnly` session cookies.
2. **Google OAuth:** Sign out → Sign In → Google → authorize → confirm session works.
3. **Mastodon OAuth:** Sign out → Sign In → Mastodon (enter your instance domain) → authorize → confirm session works.
4. **Apple OAuth (if configured in Step 2):** Sign out → Sign In → Apple → authorize → confirm session works.
5. **Account Link / Unlink / Merge:** In account settings, link a second OAuth provider, confirm both appear, unlink one, and verify login still works.
6. **UI & Accessibility Spot Check:** Toggle light/dark mode and check contrast, keyboard navigation, `/sets`, and disc search/detail pages.

---

## Step 4: Secondary Domain Redirects (`OPS-03`: `oviddb.com` & `oviddb.net`)

`oviddb.org` (and `www.oviddb.org` → `oviddb.org`, `api.oviddb.org`, `snapshots.oviddb.org`) is already live on Cloudflare. However, `oviddb.com` and `oviddb.net` are **not** currently in your Cloudflare account.

Choose one of:

- **Option A — Manage them in Cloudflare:** Add `oviddb.com` and `oviddb.net` as zones in Cloudflare and update their nameservers at your registrar. Once active in Cloudflare, we can configure the `301` redirect rules (`https://oviddb.org/$1`) via the Cloudflare MCP.
- **Option B — Redirect at your registrar:** Configure `301` permanent URL forwarding for `oviddb.com`, `www.oviddb.com`, `oviddb.net`, and `www.oviddb.net` → `https://oviddb.org/` directly in your domain registrar's DNS/forwarding panel (or mark N/A if those domains are not owned).

Verify once configured:
```bash
curl -I -s https://oviddb.com | head -n 5
curl -I -s https://oviddb.net | head -n 5
```

---

## Step 5: Optical-Drive Hardware UAT & `ovid-client-v0.3.0` PyPI Release (`05-07`, Decision D3)

1. Install `ovid-client` locally in editable mode from `/Users/trekkie/projects/OVID`:
   ```bash
   python3 -m pip install -e ./ovid-client
   ```
2. Run physical disc scans (`ovid scan`) on **both macOS and Linux** across physical **DVD** and **Blu-ray / UHD** discs (`05-07`):
   ```bash
   ovid login
   ovid scan
   ```
3. Run the real-disc determinism test across **at least 2 physical optical drives** (`docs/contributing.md`):
   ```bash
   OVID_TEST_DISC_PATH=/dev/rdiskX pytest ovid-client/tests/test_bd_real_disc.py -m real_disc -v
   ```
   Confirm identical fingerprints across drives.
4. Tag and push `ovid-client-v0.3.0` to trigger the PyPI & GitHub Release workflow:
   ```bash
   git checkout main && git pull --ff-only origin main
   git tag -a ovid-client-v0.3.0 -m "ovid-client 0.3.0"
   git push origin ovid-client-v0.3.0
   ```
5. Verify publication:
   - Confirm `ovid-client==0.3.0` is installable from PyPI (`pip install --upgrade ovid-client==0.3.0`).
   - Confirm GitHub Release `ovid-client-v0.3.0` contains source/wheel tarballs and `SHA256SUMS.txt`.

---

## Step 6: Seed >=500 Real Discs (`LAUNCH-01`)

1. Check the current production database disc count (`0` prior to seeding):
   ```bash
   ssh trekkie@holodeck.nomorestars.com 'docker exec ovid-prod-db psql -U ovid -d ovid -c "SELECT count(*) FROM discs;"'
   ```
2. Using `ovid login` + `ovid scan` (and/or authenticated API submissions), seed **at least 500 real disc entries** into production.
3. Run a fresh weekly snapshot dump on `holodeck` and verify `https://snapshots.oviddb.org/latest` reflects the seeded dataset:
   ```bash
   ssh trekkie@holodeck.nomorestars.com '/home/trekkie/OVID/deploy/run_dump.sh weekly'
   curl -I -s https://snapshots.oviddb.org/latest | head -n 10
   ```

---

## Step 7: Upstream ARM Integration PR (`ARM-01`)

1. Verify `arm/entrypoint_wrapper.sh` and `arm/ovid_arm_hook.py` work against the published `ovid-client==0.3.0` PyPI package.
2. Open the upstream PR against Automatic Ripping Machine (`automatic-ripping-machine/automatic-ripping-machine`) referencing `docs/arm-integration.md`.

---

## Step 8: Tag `v0.3.0` & Post Launch Announcements (`LAUNCH-03`)

1. Run final verification gates from `docs/release-checklist.md`:
   ```bash
   ./scripts/verify-pqc-tls.sh
   ```
2. Tag and push `v0.3.0`:
   ```bash
   git checkout main && git pull --ff-only origin main
   git tag -a v0.3.0 -m "OVID v0.3.0 — Public Launch"
   git push origin v0.3.0
   ```
3. Publish the `v0.3.0` GitHub Release and post launch announcements using the drafts in `.planning/phases/08-load-testing-launch/ANNOUNCEMENTS.md`.

---

## Step 9: Start `v0.4.0`

Once `v0.3.0` is tagged and launched, `v0.4.0` begins:
- **Tier 2 Post-Quantum Cryptography (`ADR-0002`):** WireGuard 256-bit PSK tunnel between `redshirt` and `holodeck`, plus ML-DSA-87 snapshot and release signing.
- Remaining `v0.4.0` roadmap features in `.planning/ROADMAP.md`.
