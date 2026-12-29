# OVID — Open Video Disc Identification Database

[![CI Tests](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/actions/workflows/ci.yml/badge.svg)](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/actions/workflows/ci.yml)
[![Latest Release](https://img.shields.io/github/v/release/The-Artificer-of-Ciphers-LLC/OVID)](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases)
[![PyPI ovid-client](https://img.shields.io/pypi/v/ovid-client?label=PyPI%20ovid-client)](https://pypi.org/project/ovid-client/)
[![npm @oviddb/client](https://img.shields.io/npm/v/%40oviddb/client?label=npm%20%40oviddb%2Fclient)](https://www.npmjs.com/package/@oviddb/client)
[![Docs](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/actions/workflows/docs.yml/badge.svg)](https://docs.oviddb.org/)
[![Code License](https://img.shields.io/badge/license-AGPL--3.0--or--later-blue)](LICENSE)
[![Data License](https://img.shields.io/badge/data%20license-CC0%201.0-lightgrey)](docs/data-license.md)
[![Sponsor](https://img.shields.io/github/sponsors/trek-e?label=Sponsor&logo=githubsponsors&color=ea4aaa)](https://github.com/sponsors/trek-e)

OVID (`v0.5.3`) is an open, community-driven database of optical disc fingerprints (DVD, Blu-ray, and 4K UHD). It lets media software identify discs by structure, retrieve accurate metadata, and integrate with tools like [ARM (Automatic Ripping Machine)](docs/arm-integration.md).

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
| **Tutorials** *(learning by doing)* | [Run OVID locally with Docker Compose](docs/docker-quickstart.md) · [Identify your first disc in ARM with OVID](docs/arm-quickstart.md) |
| **How-to Guides** *(task recipes)* | [Install `ovid-client`](docs/installation.md) · [Submit discs](docs/submitting-discs.md) · [Map TV series episodes](docs/tv-series.md) · [Use the Web UI](docs/web-guide.md) · [Integrate with ARM](docs/arm-integration.md) · [Run OVID + ARM with Docker Compose](docs/arm-docker.md) · [Deploy OVID + ARM on TrueNAS SCALE](docs/arm-truenas-scale.md) · [Self-host a mirror](docs/self-hosting.md) · [Run a federated node](docs/federation.md) · [Configure OAuth & auth](docs/auth-setup.md) · [Enable Sign in with Apple](docs/apple-signin-setup.md) · [Deploy to production](docs/deployment.md) · [Deploy on Kubernetes](docs/kubernetes-deployment.md) · [Set up a dev environment](docs/getting-started-dev.md) · [Contribute](docs/contributing.md) · [Release checklist](docs/release-checklist.md) |
| **Reference** *(specifications & schemas)* | [REST API Reference](docs/api-reference.md) · [CLI Reference (`ovid-client`)](docs/cli-reference.md) · [JS/TS SDK (`@oviddb/client`)](docs/js-client-reference.md) · [ARM Plugin (`ovid-arm`)](docs/ovid-arm-reference.md) · [Disc Fingerprint Spec](docs/fingerprint-spec.md) · [Sync Protocol v1 Spec](docs/sync-spec.md) · [Data Dump Format](docs/dump-format.md) |
| **Explanation** *(concepts, policy & ADRs)* | [Verification & Moderation](docs/moderation.md) · [Post-Quantum Security Posture](docs/post-quantum-security.md) · [Governance](docs/governance.md) · [Data Licensing (CC0)](docs/data-license.md) · [Privacy Policy](docs/privacy.md) · [ARM Upstream Provider Proposal](docs/arm-upstream-proposal.md) · [ADR-0001 (`libdvdread`)](docs/adr/0001-stage-libdvdread-disc-identity-migration.md) · [ADR-0002 (PQC)](docs/adr/0002-post-quantum-cryptography-posture.md) · [ADR-0003 (Voting)](docs/adr/0003-community-edit-voting.md) · [ADR-0004 (Federated)](docs/adr/0004-federated-node-mode.md) |

---

## Status & Releases

- **`v0.5.3`** (2026-12-29, [GitHub Release](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/tag/v0.5.3), `ovid-client` on PyPI, `@oviddb/client` on npm, `ovid-arm` on GHCR) — Completed a full-platform security and post-quantum cryptography (FIPS 203/204) hardening pass across the API, OAuth/IndieAuth, `ovid-client`, `ovid-arm`, Web UI, Kubernetes/Docker/Caddy infrastructure, and CI workflows. Also added a `Docs` link to the Web UI `NavBar`, fixed MkDocs list rendering, and applied production-safety fixes for `holodeck` port bindings and non-root snapshot cron permissions.
- **`v0.5.2`** (2026-12-20, [GitHub Release](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/tag/v0.5.2), `ovid-client` on PyPI, `@oviddb/client` on npm, `ovid-arm` on GHCR) — Added Python 3.10 compatibility (`requires-python = ">=3.10"` with `tomli` fallback) for native installation in upstream ARM's Ubuntu 22.04 container, and published the pre-baked `ovid-arm` GHCR multi-arch image. Also carries everything in `v0.5.1`, which was published to PyPI and npm only and has no GitHub Release or `ovid-arm` image: the pre-unmount disc snapshot fix for `OVID_SUBMIT_MODE=auto` and `pending.json`, Linux Docker Compose example, TrueNAS SCALE 24.10+ community app, and Diátaxis ARM deployment guides.
- **`v0.5.0`** (2026-12-13, [GitHub Release](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/tag/v0.5.0), `ovid-client` on PyPI, `@oviddb/client` on npm) — Shipped Milestone 0.5 with the official `ovid-arm` integration package, CLI (`doctor`, `install`, `uninstall`, `lookup`, `rename`, `pending`), unknown-disc pending queue, and Plex/Jellyfin/Emby post-rip renamer. Added a cloud-ready Kubernetes (Kustomize) deployment stack (`deploy/k8s/`) and automated `ovid-arm` wheel publishing on release tags.
- **`v0.4.4`** (2026-12-13, [GitHub Release](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/tag/v0.4.4)) — Added automatic disc ejection after single-disc wizard runs and DVD volume-title TMDB search hints to speed up imports. Introduced non-TMDB title naming and typing in both the CLI wizard (`n # <name>`, `--label-titles`) and the Web UI so extras and documentaries can be documented cleanly.
- **`v0.4.3`** (2026-12-13, [GitHub Release](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases/tag/v0.4.3)) — Expanded the TV episode mapping wizard with inline editing commands, alternate-cut pair detection, and Disc 1 layout carry-over, alongside Web UI unmapped title filtering and official OAuth brand buttons. Hardened Tier-2 cascading replication with tombstone syncing, schema and sequence-regression guards, and a 10-node QA lab.
- See [CHANGELOG.md](CHANGELOG.md), [GitHub Releases](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/releases), [Product Spec](docs/OVID-product-spec.md), and [Technical Spec](docs/OVID-technical-spec.md) for older releases and full details.

---

## What OVID Is Not

- **Not a piracy tool.** OVID stores structural metadata only (title counts, durations, chapter maps, track layouts). It never stores or distributes disc encryption keys or video/audio content.
- **Not a replacement for TMDB.** OVID identifies exact physical disc pressings; TMDB provides movie/TV artwork and cast metadata.
- **Not affiliated with MusicBrainz or MetaBrainz.** Inspired by their open community model.
