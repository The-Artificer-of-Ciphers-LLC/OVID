"""Community edit voting and consensus evaluation for disputed discs (ADR-0003)."""

from datetime import datetime, timezone
import uuid
from typing import Literal

from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.models import Disc, DiscEdit, DiscVote, User
from app.schemas import DiscVoteItem, DiscVoteSummaryResponse
from app.sync import next_seq
from app.verification import resolve_dispute

QUORUM_REQUIRED = 3
WEIGHT_THRESHOLD = 4

ROLE_WEIGHTS: dict[str, int] = {
    "contributor": 1,
    "trusted": 2,
    "editor": 3,
    "admin": 3,
}


def vote_weight(role: str, vote: str) -> int:
    """Return the consensus weight for a user's role and vote choice."""
    if vote == "abstain":
        return 0
    return ROLE_WEIGHTS.get(role, 1)


def get_active_dispute_round(db: Session, disc_id: uuid.UUID) -> int:
    """Return the active dispute round number for ``disc_id``.

    If open (unresolved) votes exist, returns their round. Otherwise returns
    ``max(dispute_round) + 1``, or ``1`` if no prior votes exist.
    """
    open_round = (
        db.query(func.max(DiscVote.dispute_round))
        .filter(DiscVote.disc_id == disc_id, DiscVote.resolved_at.is_(None))
        .scalar()
    )
    if open_round is not None:
        return int(open_round)

    max_round = (
        db.query(func.max(DiscVote.dispute_round))
        .filter(DiscVote.disc_id == disc_id)
        .scalar()
    )
    if max_round is None:
        return 1
    return int(max_round) + 1


def close_open_votes(
    db: Session, disc_id: uuid.UUID, resolved_at: datetime | None = None
) -> int:
    """Stamp ``resolved_at`` on all open votes for ``disc_id``."""
    now = resolved_at or datetime.now(timezone.utc)
    return (
        db.query(DiscVote)
        .filter(DiscVote.disc_id == disc_id, DiscVote.resolved_at.is_(None))
        .update({DiscVote.resolved_at: now}, synchronize_session=False)
    )


def build_vote_summary(
    disc: Disc,
    request_id: str,
    votes: list[DiscVote],
    *,
    auto_resolved: bool = False,
    resolved_action: Literal["verify", "reject"] | None = None,
) -> DiscVoteSummaryResponse:
    """Build a ``DiscVoteSummaryResponse`` from a list of ``DiscVote`` rows."""
    approve_count = 0
    reject_count = 0
    abstain_count = 0
    approve_weight = 0
    reject_weight = 0
    items: list[DiscVoteItem] = []

    for v in votes:
        if v.vote == "approve":
            approve_count += 1
            approve_weight += v.weight
        elif v.vote == "reject":
            reject_count += 1
            reject_weight += v.weight
        elif v.vote == "abstain":
            abstain_count += 1

        user = v.user
        items.append(
            DiscVoteItem(
                user_id=str(v.user_id),
                username=user.username,
                display_name=user.display_name,
                role=user.role,
                vote=v.vote,
                weight=v.weight,
                rationale=v.rationale,
                created_at=v.created_at.isoformat() if v.created_at else "",
                updated_at=v.updated_at.isoformat() if v.updated_at else "",
            )
        )

    return DiscVoteSummaryResponse(
        request_id=request_id,
        fingerprint=disc.fingerprint,
        status=disc.status,
        quorum_required=QUORUM_REQUIRED,
        weight_threshold=WEIGHT_THRESHOLD,
        approve_count=approve_count,
        reject_count=reject_count,
        abstain_count=abstain_count,
        approve_weight=approve_weight,
        reject_weight=reject_weight,
        total_voters=approve_count + reject_count,
        auto_resolved=auto_resolved,
        resolved_action=resolved_action,
        votes=items,
    )


def get_active_vote_summary(
    db: Session, disc: Disc, request_id: str
) -> DiscVoteSummaryResponse:
    """Return the active dispute round's vote summary for ``disc``."""
    open_votes = (
        db.query(DiscVote)
        .options(joinedload(DiscVote.user))
        .filter(DiscVote.disc_id == disc.id, DiscVote.resolved_at.is_(None))
        .order_by(DiscVote.created_at.asc(), DiscVote.id.asc())
        .all()
    )
    return build_vote_summary(disc, request_id, open_votes)


def cast_vote(
    db: Session,
    disc: Disc,
    current_user: User,
    vote: Literal["approve", "reject", "abstain"],
    rationale: str | None,
    request_id: str,
) -> DiscVoteSummaryResponse:
    """Upsert a user's vote in the active dispute round and evaluate consensus."""
    active_round = get_active_dispute_round(db, disc.id)
    now = datetime.now(timezone.utc)
    weight = vote_weight(current_user.role, vote)
    clean_rationale = rationale.strip() if rationale and rationale.strip() else None

    existing = (
        db.query(DiscVote)
        .filter(
            DiscVote.disc_id == disc.id,
            DiscVote.user_id == current_user.id,
            DiscVote.dispute_round == active_round,
        )
        .first()
    )
    if existing is not None:
        existing.vote = vote
        existing.weight = weight
        existing.rationale = clean_rationale
        existing.updated_at = now
    else:
        db.add(
            DiscVote(
                disc_id=disc.id,
                user_id=current_user.id,
                dispute_round=active_round,
                vote=vote,
                weight=weight,
                rationale=clean_rationale,
                created_at=now,
                updated_at=now,
            )
        )
    db.flush()

    round_votes = (
        db.query(DiscVote)
        .options(joinedload(DiscVote.user))
        .filter(
            DiscVote.disc_id == disc.id,
            DiscVote.dispute_round == active_round,
            DiscVote.resolved_at.is_(None),
        )
        .order_by(DiscVote.created_at.asc(), DiscVote.id.asc())
        .all()
    )

    approve_count = sum(1 for v in round_votes if v.vote == "approve")
    reject_count = sum(1 for v in round_votes if v.vote == "reject")
    approve_weight = sum(v.weight for v in round_votes if v.vote == "approve")
    reject_weight = sum(v.weight for v in round_votes if v.vote == "reject")
    total_voters = approve_count + reject_count

    resolved_action: Literal["verify", "reject"] | None = None
    if total_voters >= QUORUM_REQUIRED:
        if approve_weight >= WEIGHT_THRESHOLD and approve_weight >= 2 * reject_weight:
            resolved_action = "verify"
        elif reject_weight >= WEIGHT_THRESHOLD and reject_weight >= 2 * approve_weight:
            resolved_action = "reject"

    auto_resolved = False
    if resolved_action is not None:
        resolve_dispute(db, disc, current_user, action=resolved_action)
        disc.seq_num = next_seq(db)
        close_open_votes(db, disc.id, resolved_at=now)
        edit_note = (
            f"Community vote consensus ({resolved_action}): "
            f"approve_weight={approve_weight}, reject_weight={reject_weight}, "
            f"total_voters={total_voters}"
        )
        db.add(
            DiscEdit(
                disc_id=disc.id,
                user_id=current_user.id,
                edit_type="vote_resolve",
                field_changed="status",
                old_value="disputed",
                new_value=disc.status,
                edit_note=edit_note,
            )
        )
        auto_resolved = True

    db.commit()
    return build_vote_summary(
        disc,
        request_id,
        round_votes,
        auto_resolved=auto_resolved,
        resolved_action=resolved_action,
    )
