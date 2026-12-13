"""Public aggregate catalog and lookup statistics (privacy-preserving)."""

from __future__ import annotations

import logging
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

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["stats"])

_PENDING_STATS_KEY = "ovid:stats:pending"
_FLUSH_STATS_LUA = (
    "local vals = redis.call('HGETALL', KEYS[1]); "
    "if #vals > 0 then redis.call('DEL', KEYS[1]) end; "
    "return vals"
)
_redis_client = None
_redis_url_cached: str | None = None


def _get_redis_client():
    """Return a lazy-cached Redis client when REDIS_URL is set, or None."""
    global _redis_client, _redis_url_cached
    url = os.environ.get("REDIS_URL", "").strip()
    if not url:
        _redis_client = None
        _redis_url_cached = None
        return None
    if _redis_client is not None and _redis_url_cached == url:
        return _redis_client
    try:
        import redis

        _redis_client = redis.Redis.from_url(
            url,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
            decode_responses=True,
        )
        _redis_url_cached = url
        return _redis_client
    except Exception:
        logger.debug("stats_redis_init_failed", exc_info=True)
        _redis_client = None
        _redis_url_cached = None
        return None


def _upsert_stats_db(db: Session, deltas: dict[str, int]) -> None:
    """Batch-upsert all counter deltas into Postgres/SQLite in one commit."""
    clean = {k: int(v) for k, v in deltas.items() if int(v) != 0}
    if not clean:
        return
    dialect_name = db.bind.dialect.name if db.bind is not None else ""
    try:
        if dialect_name == "postgresql":
            for key, delta in clean.items():
                stmt = pg_insert(StatsCounter).values(key=key, value=delta)
                stmt = stmt.on_conflict_do_update(
                    index_elements=[StatsCounter.key],
                    set_={"value": StatsCounter.value + delta},
                )
                db.execute(stmt)
        elif dialect_name == "sqlite":
            for key, delta in clean.items():
                stmt = sqlite_insert(StatsCounter).values(key=key, value=delta)
                stmt = stmt.on_conflict_do_update(
                    index_elements=[StatsCounter.key],
                    set_={"value": StatsCounter.value + delta},
                )
                db.execute(stmt)
        else:
            for key, delta in clean.items():
                row = db.query(StatsCounter).filter(StatsCounter.key == key).first()
                if row is None:
                    db.add(StatsCounter(key=key, value=delta))
                else:
                    row.value += delta
        db.commit()
    except Exception:
        db.rollback()


def _flush_redis_stats(db: Session) -> None:
    """Atomically pop pending Redis stat deltas and flush them to the DB."""
    client = _get_redis_client()
    if client is None:
        return
    try:
        raw = client.eval(_FLUSH_STATS_LUA, 1, _PENDING_STATS_KEY)
        if not raw:
            return
        pending: dict[str, int] = {}
        if isinstance(raw, dict):
            for k, v in raw.items():
                pending[str(k)] = int(v)
        elif isinstance(raw, (list, tuple)):
            for i in range(0, len(raw) - 1, 2):
                pending[str(raw[i])] = int(raw[i + 1])
        if pending:
            _upsert_stats_db(db, pending)
    except Exception:
        logger.debug("stats_redis_flush_failed", exc_info=True)


def increment_stats(db: Session, deltas: dict[str, int]) -> None:
    """Atomically increment global stats counters (Redis-buffered when available)."""
    if os.environ.get("OVID_MODE") == "mirror" or not deltas:
        return

    client = _get_redis_client()
    if client is not None:
        try:
            pipe = client.pipeline()
            for key, delta in deltas.items():
                if int(delta) != 0:
                    pipe.hincrby(_PENDING_STATS_KEY, key, int(delta))
            pipe.execute()
            return
        except Exception:
            logger.debug("stats_redis_incr_failed_fallback_db", exc_info=True)

    _upsert_stats_db(db, deltas)


def increment_stat(db: Session, key: str, delta: int = 1) -> None:
    """Atomically increment a single global stats counter (no-op in mirror mode)."""
    increment_stats(db, {key: delta})


@router.get("/stats", response_model=StatsResponse)
@limiter.limit(UNAUTH_LIMIT)
def get_stats(
    request: Request,
    db: Session = Depends(get_db),
) -> StatsResponse:
    """Return aggregate catalog and lookup counts with zero user/PII data."""
    request_id: str = request.state.request_id
    _flush_redis_stats(db)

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
