"""Sync feed endpoints — /v1/sync router.

Provides three unauthenticated read endpoints for downstream mirrors:

- ``GET /v1/sync/head`` — current global sequence number and timestamp
- ``GET /v1/sync/diff`` — paginated disc records changed since a given seq
- ``GET /v1/sync/snapshot`` — metadata for the latest CC0 database dump
"""

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session, subqueryload

from app.deps import get_db
from app.models import Disc, DiscChapter, DiscTitle, SyncState
from app.rate_limit import _dynamic_limit, limiter
from app.schemas import (
    SyncDiffResponse,
    SyncHeadCounts,
    SyncHeadResponse,
    SyncSnapshotResponse,
)
from app.sync import build_sync_disc, effective_head_seq

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/sync", tags=["sync"])

# Maximum records per diff page — clamped server-side regardless of request.
MAX_DIFF_LIMIT = 1000


# ---------------------------------------------------------------------------
# Helpers — builders are in app.sync to avoid auth import chain for scripts
# ---------------------------------------------------------------------------
_build_sync_disc = build_sync_disc


# ---------------------------------------------------------------------------
# GET /v1/sync/head
# ---------------------------------------------------------------------------
@router.get("/head", response_model=SyncHeadResponse)
@limiter.limit(_dynamic_limit)
def sync_head(request: Request, db: Session = Depends(get_db)) -> SyncHeadResponse:
    """Return the current global sequence number and server timestamp.

    Mirrors poll this to decide whether they need to call ``/diff``.
    On synced mirrors, ``seq`` is ``max(global_seq, sync_state.last_seq)``
    so downstream Tier-2 mirrors can cascade from them without mirrors
    minting local ``GlobalSeq`` values.
    Also returns ``protocol_version`` (D-21) and row-count ``counts``
    (D-18) computed in the same request so a mirror can pair them
    atomically with ``seq``.  Counts exclude rejected discs — the same
    exclusion rule snapshots use.  No authentication required.
    """
    seq = effective_head_seq(db)
    now = datetime.now(timezone.utc).isoformat()

    not_rejected = Disc.status != "rejected"
    disc_count = (
        db.query(func.count())
        .select_from(Disc)
        .filter(not_rejected)
        .scalar()
        or 0
    )
    title_count = (
        db.query(func.count(DiscTitle.id))
        .join(Disc, DiscTitle.disc_id == Disc.id)
        .filter(not_rejected)
        .scalar()
        or 0
    )
    chapter_count = (
        db.query(func.count(DiscChapter.id))
        .join(DiscTitle, DiscChapter.disc_title_id == DiscTitle.id)
        .join(Disc, DiscTitle.disc_id == Disc.id)
        .filter(not_rejected)
        .scalar()
        or 0
    )

    logger.info(
        "sync_head seq=%d ua=%s", seq, request.headers.get("user-agent", "")
    )

    return SyncHeadResponse(
        seq=seq,
        timestamp=now,
        protocol_version=1,
        counts=SyncHeadCounts(
            discs=disc_count, titles=title_count, chapters=chapter_count
        ),
    )


# ---------------------------------------------------------------------------
# GET /v1/sync/diff
# ---------------------------------------------------------------------------
@router.get("/diff", response_model=SyncDiffResponse)
@limiter.limit(_dynamic_limit)
def sync_diff(
    request: Request,
    since: int = Query(..., ge=0, description="Return records with seq_num > since"),
    limit: int = Query(100, ge=1, description="Max records to return (capped at 1000)"),
    db: Session = Depends(get_db),
) -> SyncDiffResponse:
    """Return disc records changed since a given sequence number.

    Mirrors call this in a loop, advancing ``since`` to ``next_since``
    each iteration until ``has_more`` is false.

    No authentication required.
    """
    # Clamp limit to server maximum
    effective_limit = min(limit, MAX_DIFF_LIMIT)

    # Use subqueryload (not joinedload) so the LIMIT applies correctly
    # to the parent Disc rows — joinedload + LIMIT applies the limit on
    # the joined result set, which can return fewer unique parents than
    # requested when a disc has multiple titles/tracks.
    discs = (
        db.query(Disc)
        .options(
            subqueryload(Disc.titles).subqueryload(DiscTitle.tracks),
            subqueryload(Disc.titles).subqueryload(DiscTitle.chapters),
            subqueryload(Disc.releases),
            subqueryload(Disc.disc_set),
        )
        .filter(Disc.seq_num > since)
        .order_by(Disc.seq_num.asc())
        .limit(effective_limit)
        .all()
    )

    records = [_build_sync_disc(d) for d in discs]

    next_since = max(r.seq_num for r in records) if records else since
    has_more = len(discs) == effective_limit

    logger.info(
        "sync_diff since=%d limit=%d record_count=%d next_since=%d has_more=%s ua=%s",
        since,
        effective_limit,
        len(records),
        next_since,
        has_more,
        request.headers.get("user-agent", ""),
    )

    return SyncDiffResponse(
        records=records,
        next_since=next_since,
        has_more=has_more,
    )


# ---------------------------------------------------------------------------
# GET /v1/sync/snapshot
# ---------------------------------------------------------------------------
_SNAPSHOT_KEYS = [
    "snapshot_url",
    "snapshot_seq",
    "snapshot_size_bytes",
    "snapshot_record_count",
    "snapshot_sha256",
]

# Optional sixth key (D-14 staleness support).  The all-five-required rule
# below is unchanged — this key is fetched alongside and simply omitted
# when absent, so older canonicals stay compatible.
_SNAPSHOT_OPTIONAL_KEYS = ["snapshot_generated_at"]


@router.get("/snapshot", response_model=SyncSnapshotResponse)
@limiter.limit(_dynamic_limit)
def sync_snapshot(
    request: Request, db: Session = Depends(get_db)
) -> SyncSnapshotResponse:
    """Return metadata for the latest CC0 database snapshot.

    The snapshot is generated offline by ``scripts/dump_cc0.py`` which
    writes the metadata keys into the ``sync_state`` table.  Returns 404
    if no snapshot has been generated yet (any required key is missing).
    """
    rows = (
        db.query(SyncState)
        .filter(SyncState.key.in_(_SNAPSHOT_KEYS + _SNAPSHOT_OPTIONAL_KEYS))
        .all()
    )
    state = {row.key: row.value for row in rows}

    # All five keys must be present — partial metadata is invalid.
    missing = [k for k in _SNAPSHOT_KEYS if k not in state]
    if missing:
        raise HTTPException(
            status_code=404,
            detail=f"No snapshot available (missing keys: {', '.join(missing)})",
        )

    logger.info(
        "sync_snapshot snapshot_seq=%s ua=%s",
        state["snapshot_seq"],
        request.headers.get("user-agent", ""),
    )

    return SyncSnapshotResponse(
        snapshot_seq=int(state["snapshot_seq"]),
        url=state["snapshot_url"],
        size_bytes=int(state["snapshot_size_bytes"]),
        record_count=int(state["snapshot_record_count"]),
        sha256=state["snapshot_sha256"],
        generated_at=state.get("snapshot_generated_at"),
    )
