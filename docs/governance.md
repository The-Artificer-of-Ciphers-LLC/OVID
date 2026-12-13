# About OVID Governance

OVID is an open-source, community-governed infrastructure project.

## Licensing & Stewardship

- **Software**: Licensed under `AGPL-3.0-or-later` ([LICENSE](https://github.com/The-Artificer-of-Ciphers-LLC/OVID/blob/main/LICENSE)), ensuring self-hosted improvements remain open to the community.
- **Catalog Data**: All disc metadata is dedicated to the public domain under **CC0 1.0 Universal** ([Data Licensing](data-license.md)).

## Roles & Decision Making

- **`contributor`** (vote weight `1`): Authenticated users who submit, edit, flag disc entries, and cast community votes on `disputed` discs.
- **`trusted`** (vote weight `2`): Established contributors with higher voting weight and fast-path dispute resolution authority (`/disputes`).
- **`editor`** (vote weight `3`): Senior catalog stewards with top community voting weight and fast-path dispute resolution authority (`/disputes`), with full audit trails in `disc_edits`.
- **`admin`** (vote weight `3`): Maintainers overseeing core architecture (via ADRs), releases, and canonical server operations (`oviddb.org`), with fast-path dispute resolution authority.

### Community Consensus Resolution

Under [ADR-0003](adr/0003-community-edit-voting.md), `disputed` discs can be resolved by weighted community consensus (`total_voters >= 3` non-abstaining voters, winning weight `>= 4`, and winning weight `>= 2×` opposing weight) without waiting for a moderator, while `trusted`, `editor`, and `admin` users retain fast-path resolution (`POST /v1/disc/{fingerprint}/resolve`).

## Architectural Changes

Fingerprint algorithms and breaking protocol changes require a formal ADR (see [ADR-0001](adr/0001-stage-libdvdread-disc-identity-migration.md), [ADR-0002](adr/0002-post-quantum-cryptography-posture.md), and [ADR-0003](adr/0003-community-edit-voting.md)).
