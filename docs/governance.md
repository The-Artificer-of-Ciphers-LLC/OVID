# Governance Model

OVID is an open-source, community-governed infrastructure project.

## Licensing & Stewardship

- **Software**: Licensed under `AGPL-3.0-or-later` (`LICENSE`), ensuring self-hosted improvements remain open to the community.
- **Catalog Data**: All disc metadata is dedicated to the public domain under **CC0 1.0 Universal** (`docs/data-license.md`).

## Roles & Decision Making

- **Contributors**: Authenticated users who submit, edit, and flag disc entries.
- **Trusted / Editors**: Long-standing contributors authorized to resolve disputes (`/disputes`) with full audit trails in `disc_edits`.
- **Maintainers / Admins**: Oversee core architecture (via ADRs in `docs/adr/`), releases, and canonical server operations (`oviddb.org`).

## Architectural Changes

Fingerprint algorithms and breaking protocol changes require a formal ADR (see [ADR-0001](adr/0001-stage-libdvdread-disc-identity-migration.md) and [ADR-0002](adr/0002-post-quantum-cryptography-posture.md)).
