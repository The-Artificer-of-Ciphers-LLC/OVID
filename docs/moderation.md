# Moderation Guide

OVID maintains catalog accuracy through two-contributor proof-of-possession verification, structured dispute flagging, and role-gated moderation.

## Disc Status Lifecycle

- **`pending_identification`**: Pre-registered fingerprint (e.g., via ARM `POST /v1/disc/register`) awaiting release metadata.
- **`unverified`**: Initial submission. Structural layout (`titles`, `chapters`, `tracks`) is withheld on public `GET /v1/disc/{fingerprint}` responses until a second distinct contributor independently submits matching structure.
- **`verified`**: Confirmed by two independent contributors (or resolved by a moderator). Full structure is returned publicly.
- **`disputed`**: Flagged due to conflicting second-contributor structure or an explicit contributor dispute (`POST /v1/disc/{fingerprint}/dispute`).
- **`rejected`**: Removed by moderation. Excluded from snapshots and triggers cascade delete on mirror sync feeds.

## Moderator Actions

Users with role `trusted`, `editor`, or `admin` can review `/disputes` and resolve entries via `POST /v1/disc/{fingerprint}/resolve`:

- **`verify`**: Promotes the disc to `verified` (with optional audit note).
- **`reject`**: Reverts the disc to `unverified` (with optional audit note).

All state changes, metadata edits (`PATCH /v1/disc/{fingerprint}`), and dispute resolutions are permanently recorded in `disc_edits` and visible on each disc's Edit History.
