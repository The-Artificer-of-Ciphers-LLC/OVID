# ADR-0003: Community Edit Voting for Disputed Discs

- Status: Accepted
- Date: 2026-12-13

## Context

OVID previously resolved `disputed` discs exclusively through moderator fast-path actions (`POST /v1/disc/{fingerprint}/resolve` by `trusted`, `editor`, or `admin` users). While moderator resolution handles clear-cut conflicts quickly, relying solely on a small moderator pool creates a bottleneck as catalog volume grows and prevents regular `contributor` accounts from participating in dispute resolution.

At the same time, opening dispute resolution to the broader community introduces Sybil and low-effort voting risks: a disc's original submitter could attempt to approve their own disputed submission, or a single newly created account could try to swing a dispute without meaningful community consensus.

## Decision

Adopt a MusicBrainz-inspired community edit-voting model for `disputed` discs, operating alongside the existing moderator fast-path:

### 1. Vote Choices & Semantics

Authenticated users can cast or update their vote on a `disputed` disc in the active dispute round (`POST /v1/disc/{fingerprint}/vote`):

- **`approve`**: Votes to resolve the dispute in favor of the current entry (`disputed` → `verified`).
- **`reject`**: Votes to reject the disputed entry back to unverified (`disputed` → `unverified`).
- **`abstain`**: Records a neutral stance with weight `0`; excluded from both `total_voters` quorum and weighted score calculations.

### 2. Role-Weighted Voting

Votes are weighted by the voter's role at cast time:

| Role | Vote Weight |
|---|---|
| `contributor` | `1` |
| `trusted` | `2` |
| `editor` | `3` |
| `admin` | `3` |

### 3. Quorum & Consensus Threshold

A dispute round resolves automatically when **both** conditions hold among non-abstaining voters (`approve` + `reject`):

1. **Quorum**: `total_voters >= 3` non-abstaining voters.
2. **Weighted supermajority**: The winning side's total weight is `>= 4` **and** `>= 2×` the opposing side's total weight (`approve_weight >= 4 and approve_weight >= 2 * reject_weight` → `verified`; `reject_weight >= 4 and reject_weight >= 2 * approve_weight` → `unverified`).

### 4. Anti-Sybil Self-Vote Block

The disc's original submitter (`submitted_by`) is blocked from voting `approve` on their own disputed disc (`403 Forbidden`, `self_vote_forbidden`), preventing self-confirmation via community voting. The original submitter may still vote `reject` or `abstain`.

### 5. Dispute Rounds & Moderator Fast-Path

- Each dispute cycle is scoped by an incrementing `dispute_round` integer so votes from earlier resolved disputes never carry over if a disc is later re-disputed.
- **Moderator fast-path**: `trusted`, `editor`, and `admin` users retain `POST /v1/disc/{fingerprint}/resolve` (`verify` → `verified`, `reject` → `unverified`). Invoking `/resolve` closes the open `dispute_round` votes and records the resolution in `disc_edits`.

### 6. Data Privacy & Exports

`disc_votes` stores per-user voting records (`user_id`, `vote`, `weight`, `rationale`, `dispute_round`) and is excluded from public monthly `pg_dump` exports alongside `disc_edits` and auth/user tables.

## Consequences

- **Broader community participation**: `contributor` accounts can help resolve disputes without waiting on moderators, while `trusted`/`editor`/`admin` votes carry higher weight (`2`–`3`) and retain fast-path resolution.
- **Sybil resistance**: Requiring at least `3` non-abstaining voters, a `>= 4` weight floor with `2×` margin, and blocking `submitted_by` from self-approving prevents single-account or submitter-driven resolution.
- **Clean re-dispute isolation**: Scoping votes to `dispute_round` ensures a freshly disputed disc starts with a clean tally.

## Related Documentation

- [Verification & Moderation](../moderation.md)
- [Governance Model](../governance.md)
- [API Reference](../api-reference.md)
- [CLI Reference (`ovid-client`)](../cli-reference.md)
- [Web UI Guide](../web-guide.md)
- [Data Dump Format](../dump-format.md)
- [Privacy Policy](../privacy.md)
