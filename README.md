# OVID — Open Video Disc Identification Database

[![CI Tests](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/actions/workflows/ci.yml/badge.svg)](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/actions/workflows/ci.yml)
[![Latest Release](https://img.shields.io/github/v/release/The-Artificer-of-Ciphers-LLC/OVID)](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases)
[![PyPI ovid-client](https://img.shields.io/pypi/v/ovid-client?label=PyPI%20ovid-client)](https://pypi.org/project/ovid-client/)
[![npm @oviddb/client](https://img.shields.io/npm/v/%40oviddb/client?label=npm%20%40oviddb%2Fclient)](https://www.npmjs.com/package/@oviddb/client)
[![Docs](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/actions/workflows/docs.yml/badge.svg)](https://the-artificer-of-ciphers-llc.github.io/OVID/)
[![Code License](https://img.shields.io/badge/license-AGPL--3.0--or--later-blue)](LICENSE)
[![Data License](https://img.shields.io/badge/data%20license-CC0%201.0-lightgrey)](docs/data-license.md)
[![Sponsor](https://img.shields.io/github/sponsors/trek-e?label=Sponsor&logo=githubsponsors&color=ea4aaa)](https://github.com/sponsors/trek-e)

OVID (`v0.4.4`) is an open, community-driven database of optical disc fingerprints (DVD, Blu-ray, and 4K UHD). It lets media software identify discs by structure, retrieve accurate metadata, and integrate with tools like [ARM (Automatic Ripping Machine)](docs/arm-integration.md).

All disc metadata is dedicated to the public domain under **[CC0 1.0 Universal](docs/data-license.md)**. Software is licensed under **[AGPL-3.0-or-later](LICENSE)**.

---

## Quick Start

### Scan & Submit Discs (`ovid-client`)

```bash
pip install ovid-client
ovid login
ovid scan /dev/sr0
```

### Run OVID Locally (Docker Compose)

```bash
git clone https://github.com/The-Artificer-of-Ciphers-LLC/OVID.git
cd OVID
cp .env.example .env
docker compose up -d
docker compose exec api alembic upgrade head
docker compose exec api python scripts/seed.py
```

---

## Documentation (Diátaxis)

| Need | Documents |
|---|---|
| **Tutorials** *(learning by doing)* | [Run OVID locally with Docker Compose](docs/docker-quickstart.md) |
| **How-to Guides** *(task recipes)* | [Install `ovid-client`](docs/installation.md) · [Submit discs](docs/submitting-discs.md) · [Map TV series episodes](docs/tv-series.md) · [Use the Web UI](docs/web-guide.md) · [Integrate with ARM](docs/arm-integration.md) · [Self-host a mirror](docs/self-hosting.md) · [Run a federated node](docs/federation.md) · [Configure OAuth & auth](docs/auth-setup.md) · [Enable Sign in with Apple](docs/apple-signin-setup.md) · [Deploy to production](docs/deployment.md) · [Deploy on Kubernetes](docs/kubernetes-deployment.md) · [Set up a dev environment](docs/getting-started-dev.md) · [Contribute](docs/contributing.md) · [Release checklist](docs/release-checklist.md) |
| **Reference** *(specifications & schemas)* | [REST API Reference](docs/api-reference.md) · [CLI Reference (`ovid-client`)](docs/cli-reference.md) · [JS/TS SDK (`@oviddb/client`)](docs/js-client-reference.md) · [Disc Fingerprint Spec](docs/fingerprint-spec.md) · [Sync Protocol v1 Spec](docs/sync-spec.md) · [Data Dump Format](docs/dump-format.md) |
| **Explanation** *(concepts, policy & ADRs)* | [Verification & Moderation](docs/moderation.md) · [Post-Quantum Security Posture](docs/post-quantum-security.md) · [Governance](docs/governance.md) · [Data Licensing (CC0)](docs/data-license.md) · [Privacy Policy](docs/privacy.md) · [ADR-0001 (`libdvdread`)](docs/adr/0001-stage-libdvdread-disc-identity-migration.md) · [ADR-0002 (PQC)](docs/adr/0002-post-quantum-cryptography-posture.md) · [ADR-0003 (Voting)](docs/adr/0003-community-edit-voting.md) · [ADR-0004 (Federated)](docs/adr/0004-federated-node-mode.md) |

---

## Status & Releases

- **`v0.4.4`** (2026-12-13, [GitHub Release](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/tag/v0.4.4), `ovid-client` on PyPI, `@oviddb/client` on npm) — Single-disc wizard auto-eject (#88/#89); DVD volume title TMDB search hint (`volume_label()`, `extract_volume_title_hint()`, wizard `Volume:` display & first-prompt default) (#90/#91); and non-TMDB title naming & typing in CLI wizard (`n # <name>`, `n # doc: <name>`, `--label-titles`) and Web UI (`EpisodeMapper` editable `Display Name` + expanded `TITLE_TYPES`, `DiscStructure` formatted `title_type` badges) (#92/#93).
- **`v0.4.3`** (2026-12-13, [GitHub Release](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/tag/v0.4.3), `ovid-client` on PyPI, `@oviddb/client` on npm) — TV episode mapping inline UX (`c #`/`m #`/`x`/`#=1-2`/`p same`/`p drop`/`l`/`u`/`r`/`?`), twin-pair alternate-cut detection, Bonus Features Play-All & `±15%` outlier filtering, Disc 1 -> Disc 2+ layout carry-over & `--tv-layout` (#74, #76, #78); Web UI unmapped titles filter & official OAuth brand SVG buttons + Mastodon linking + Apple first-login `display_name` (#80, #84); Tier-2 cascading replication (`effective_head_seq()`, `sync_tombstones`, schema/self-sync/sequence-regression/stall guards, PostgreSQL advisory locking, 10-node QA lab) (#81, #83); and Milestone 0.5 roadmap, Diátaxis docs audit, Sign in with Apple guide, and unified `v*` npm publish (#82, #85, #86).
- **`v0.4.2`** (2026-12-13, [GitHub Release](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/tag/v0.4.2), `ovid-client` on PyPI) — TV season/edition prompts, volume-label hints, set matching, and inline episode combine/split with re-cascade (#68, #71); Web UI GitHub repository links (#65); README status badges & reverse-chronological releases (#66, #67); and `pypi` Trusted Publisher + unified `v*` release pipeline (#69).
- **`v0.4.1`** (2026-12-13, [GitHub Release](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/tag/v0.4.1), `ovid-client` on PyPI) — Multi-disc & TV wizard UX overhaul (`--no-eject`, carried-forward season/episode/set state, edit-loop re-confirmation with cascading defaults), Play-All / composite & bonus documentary filtering, ARM duplicate-episode suppression, admin self-approve override, and submitter `bad_import` self-revert + inline `unverified` episode editing.
- **`v0.4.0`** (2026-12-12, [GitHub Release](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/tag/v0.4.0), `ovid-client` on PyPI, `@oviddb/client` on npm) — TV series episode-to-title mapping (`PATCH /v1/disc/{fp}/titles`, ARM `SxxEyy`, Web UI `EpisodeMapper`), community edit voting (`ADR-0003`), `@oviddb/client` JS/TS SDK, federated node mode (`OVID_MODE=federated`, `ADR-0004`), Tier-2 PQC hybrid `ML-DSA-87 + Ed25519` signing (`ADR-0002`), and 90-day IP-hash purge.
- **`v0.3.0`** (2026-12-08, [GitHub Release](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/tag/v0.3.0), `ovid-client` on PyPI) — Public Launch: `dvdread1-*` primary migration, multi-disc sets & double-sided DVD metadata (`disc_side`, `aspect_ratio`, `disc_label`), sequential multi-disc `ovid scan --wizard` & `ovid eject`, hybrid DVD-Audio auto-detection, TMDB `/search/multi` + OVID multi-token/fuzzy search, chapter names & `bdmt`, `/stats` & `GET /v1/stats`, Sync Protocol v1 + `snapshots.oviddb.org`, `HttpOnly` cookie auth, Tier-1 Post-Quantum Cryptography (`X25519MLKEM768`, `HS384`, AES-256-GCM, `age1pq1` backups), and hardened release pipelines.
- **`v0.2.0`** ([GitHub Release](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/tag/v0.2.0), `ovid-client` on PyPI) — Soft Launch live on [oviddb.org](https://oviddb.org).
- See [CHANGELOG.md](CHANGELOG.md), [Product Spec](docs/OVID-product-spec.md), and [Technical Spec](docs/OVID-technical-spec.md) for full details.

---

## What OVID Is Not

- **Not a piracy tool.** OVID stores structural metadata only (title counts, durations, chapter maps, track layouts). It never stores or distributes disc encryption keys or video/audio content.
- **Not a replacement for TMDB.** OVID identifies exact physical disc pressings; TMDB provides movie/TV artwork and cast metadata.
- **Not affiliated with MusicBrainz or MetaBrainz.** Inspired by their open community model.
