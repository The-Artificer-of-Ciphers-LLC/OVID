"""Public aggregate catalog and lookup statistics (privacy-preserving)."""

from __future__ import annotations

import os

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.deps import get_db
from app.models import (
    Disc,
    DiscChapter,
    DiscEdit,
    DiscRelease,
    DiscSet,
    DiscTitle,
    DiscTrack,
    Release,
    StatsCounter,
)
from app.rate_limit import UNAUTH_LIMIT, limiter
from app.schemas import StatsResponse

router = APIRouter(prefix="/v1", tags=["stats"])


def increment_stat(db: Session, key: str, delta: int = 1) -> None:
    """Atomically increment a global stats counter (no-op in mirror mode)."""
    if os.environ.get("OVID_MODE") == "mirror":
        return

    dialect_name = db.bind.dialect.name if db.bind is not None else ""
    try:
        if dialect_name == "postgresql":
            stmt = pg_insert(StatsCounter).values(key=key, value=delta)
            stmt = stmt.on_conflict_do_update(
                index_elements=[StatsCounter.key],
                set_={"value": StatsCounter.value + delta},
            )
            db.execute(stmt)
        elif dialect_name == "sqlite":
            stmt = sqlite_insert(StatsCounter).values(key=key, value=delta)
            stmt = stmt.on_conflict_do_update(
                index_elements=[StatsCounter.key],
                set_={"value": StatsCounter.value + delta},
            )
            db.execute(stmt)
        else:
            row = db.query(StatsCounter).filter(StatsCounter.key == key).first()
            if row is None:
                db.add(StatsCounter(key=key, value=delta))
            else:
                row.value += delta
        db.commit()
    except Exception:
        db.rollback()


@router.get("/stats", response_model=StatsResponse)
@limiter.limit(UNAUTH_LIMIT)
def get_stats(
    request: Request,
    db: Session = Depends(get_db),
) -> StatsResponse:
    """Return aggregate catalog and lookup counts with zero user/PII data."""
    request_id: str = request.state.request_id

    linked_releases = (
        db.query(Release)
        .join(DiscRelease, DiscRelease.release_id == Release.id)
        .distinct()
        .all()
    )
    movies: set[str] = set()
    tv_shows: set[str] = set()
    specials: set[str] = set()
    for rel in linked_releases:
        dedup_key = (
            f"tmdb:{rel.tmdb_id}"
            if rel.tmdb_id is not None
            else f"{rel.title.strip().lower()}:{rel.year or ''}"
        )
        if rel.content_type == "movie":
            movies.add(dedup_key)
        elif rel.content_type == "tv_series":
            tv_shows.add(dedup_key)
        else:
            specials.add(dedup_key)

    total_discs = int(db.query(func.count(Disc.id)).scalar() or 0)
    total_sets = int(db.query(func.count(DiscSet.id)).scalar() or 0)
    total_titles = int(db.query(func.count(DiscTitle.id)).scalar() or 0)
    total_tracks = int(db.query(func.count(DiscTrack.id)).scalar() or 0)
    total_chapters = int(db.query(func.count(DiscChapter.id)).scalar() or 0)
    total_edits = int(db.query(func.count(DiscEdit.id)).scalar() or 0)

    discs_by_format = {
        fmt: int(cnt)
        for fmt, cnt in db.query(Disc.format, func.count(Disc.id)).group_by(Disc.format).all()
    }
    discs_by_status = {
        status: int(cnt)
        for status, cnt in db.query(Disc.status, func.count(Disc.id)).group_by(Disc.status).all()
    }

    counters = {row.key: int(row.value) for row in db.query(StatsCounter).all()}
    disc_lookups = counters.get("disc_lookups", 0)
    disc_lookup_hits = counters.get("disc_lookup_hits", 0)
    upc_lookups = counters.get("upc_lookups", 0)

    return StatsResponse(
        request_id=request_id,
        movies_count=len(movies),
        tv_shows_count=len(tv_shows),
        specials_count=len(specials),
        total_discs=total_discs,
        total_sets=total_sets,
        total_titles=total_titles,
        total_tracks=total_tracks,
        total_chapters=total_chapters,
        total_edits=total_edits,
        total_lookups=disc_lookups + upc_lookups,
        disc_lookups=disc_lookups,
        disc_lookup_hits=disc_lookup_hits,
        upc_lookups=upc_lookups,
        discs_by_format=discs_by_format,
        discs_by_status=discs_by_status,
    )
