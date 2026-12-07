# About OVID Governance

OVID is an open-source, community-governed infrastructure project.

## Licensing & Stewardship

- **Software**: Licensed under `AGPL-3.0-or-later` ([LICENSE](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/blob/main/LICENSE)), ensuring self-hosted improvements remain open to the community.
- **Catalog Data**: All disc metadata is dedicated to the public domain under **CC0 1.0 Universal** ([Data Licensing](data-license.md)).

## Roles & Decision Making

- **`contributor`**: Authenticated users who submit, edit, and flag disc entries.
- **`trusted` / `editor`**: Long-standing contributors authorized to resolve disputes (`/disputes`) with full audit trails in `disc_edits`.
- **`admin`**: Maintainers overseeing core architecture (via ADRs), releases, and canonical server operations (`oviddb.org`).

## Architectural Changes

Fingerprint algorithms and breaking protocol changes require a formal ADR (see [ADR-0001](adr/0001-stage-libdvdread-disc-identity-migration.md) and [ADR-0002](adr/0002-post-quantum-cryptography-posture.md)).
