# About Verification and Moderation

OVID maintains catalog accuracy through two-contributor proof-of-possession verification, structured dispute flagging, and role-gated moderation.

## Disc Status Lifecycle

- **`pending_identification`**: Pre-registered fingerprint (via ARM or untitled `ovid scan` calling `POST /v1/disc/register`) awaiting release metadata.
- **`unverified`**: Initial submission. Structural layout (`titles`, `chapters`, `tracks`) is withheld (`titles: []`) on public `GET /v1/disc/{fingerprint}` and `GET /v1/set/{set_id}` responses until a second distinct contributor independently submits matching structure.
- **`verified`**: Confirmed by two independent contributors (or accepted by a moderator). Full structure is returned publicly.
- **`disputed`**: Flagged automatically when a second contributor submits conflicting structure/metadata for an `unverified` disc, or explicitly by an authenticated user via `POST /v1/disc/{fingerprint}/dispute` (which can also flag `verified` discs).
- **`rejected`**: Administrative removal (database/admin-only; no HTTP endpoint sets `rejected`). Excluded from snapshots and triggers cascade delete on mirror sync feeds.

## Moderator Actions

Users with role `trusted`, `editor`, or `admin` can review `/disputes` and resolve entries via `POST /v1/disc/{fingerprint}/resolve`:

- **`accept`**: Promotes the disc to `verified` (with optional audit note).
- **`reject`**: Reverts the disc to `unverified` (with optional audit note).

All state changes, metadata edits (`PATCH /v1/disc/{fingerprint}`), and dispute resolutions are permanently recorded in `disc_edits` and visible on each disc's Edit History. See [API Reference](api-reference.md) for endpoint details.
