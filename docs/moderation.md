# About Verification and Moderation

OVID maintains catalog accuracy through two-contributor proof-of-possession verification, structured dispute flagging, and role-gated moderation.

## Disc Status Lifecycle

- **`pending_identification`**: Pre-registered fingerprint (via ARM or untitled `ovid scan` calling `POST /v1/disc/register`) awaiting release metadata.
- **`unverified`**: Initial submission. Structural layout (`titles`, `chapters`, `tracks`) is withheld (`titles: []`) on public `GET /v1/disc/{fingerprint}` and `GET /v1/set/{set_id}` responses until a second distinct contributor independently submits matching structure. The original submitter (`submitted_by`) and `admin` users can still view and edit their own `unverified` disc's titles inline in the Web UI without filing a dispute.
- **`verified`**: Confirmed by two independent contributors (or accepted by a moderator). Full structure is returned publicly.
- **`disputed`**: Flagged automatically when a second contributor submits conflicting structure/metadata for an `unverified` disc, or explicitly by an authenticated user via `POST /v1/disc/{fingerprint}/dispute` (which can also flag `verified` discs).
- **`rejected`**: Administrative removal (database/admin-only; no HTTP endpoint sets `rejected`). Excluded from snapshots and triggers cascade delete on mirror sync feeds.

## Community Edit Voting

Disputed discs can be resolved through MusicBrainz-inspired community edit voting (`POST /v1/disc/{fingerprint}/vote`, see [ADR-0003](adr/0003-community-edit-voting.md)). Each dispute cycle is scoped to an incrementing `dispute_round` so votes from prior resolved disputes do not carry over.

- **Vote choices:**
  - `approve`: Votes to promote the disc to `verified`.
  - `reject`: Votes to revert the disc to `unverified`.
  - `abstain`: Records a neutral stance with weight `0` (excluded from `total_voters` quorum and score calculations).
- **Role weights:** `contributor` = `1`, `trusted` = `2`, `editor` = `3`, `admin` = `3`.
- **Quorum & consensus:** A dispute round resolves automatically when at least `3` non-abstaining voters (`total_voters >= 3`) have voted **and** the winning side has total weight `>= 4` with `>= 2×` the opposing side's weight.
- **Anti-Sybil self-vote block:** Non-admin original submitters (`submitted_by`) cannot vote `approve` on their own disputed disc (`403 self_vote_forbidden`), though they may vote `reject` or `abstain`. Users with role `admin` may cast `approve` on their own disputed discs.

## Moderator & Submitter Resolution Actions

Users with role `trusted`, `editor`, or `admin` can review `/disputes` and resolve entries immediately via `POST /v1/disc/{fingerprint}/resolve` (which closes any open votes in the active `dispute_round`):

- **`verify`**: Promotes the disc to `verified` (with optional audit note).
- **`reject`**: Reverts the disc to `unverified` (with optional audit note).

In addition, the original submitter (`submitted_by`) can call `POST /v1/disc/{fingerprint}/resolve` with `action: "reject"` (revert `disputed` → `unverified`, never `verify`) to clear their own resolved `bad_import` dispute.

All state changes, metadata edits (`PATCH /v1/disc/{fingerprint}`), and dispute resolutions are permanently recorded in `disc_edits` and visible on each disc's Edit History. Community votes are recorded in `disc_votes` and visible via `GET /v1/disc/{fingerprint}/votes`. See [API Reference](api-reference.md) for endpoint details.
