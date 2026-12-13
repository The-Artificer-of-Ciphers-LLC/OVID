"""Sync feed utilities — monotonic sequence counter and helpers.

The global sequence counter lives in the ``global_seq`` single-row table
(enforced by CHECK id = 1).  ``next_seq()`` atomically increments it
and returns the new value, suitable for stamping Disc/Release/DiscSet
records so downstream mirrors can request "changes since seq N".

On PostgreSQL the row is locked with ``FOR UPDATE`` to serialise
concurrent writers.  On SQLite ``with_for_update()`` is silently
ignored by SQLAlchemy's dialect compiler, and SQLite serialises all
writes to a single connection anyway, so test-harness correctness
is preserved.
"""

import logging

from sqlalchemy import inspect as sa_inspect, select, text
from sqlalchemy.orm import Session

from app.models import Disc, DiscChapter, DiscTitle, DiscTrack, GlobalSeq, SyncState
from app.schemas import (
    SyncChapterRecord,
    SyncDiffRecord,
    SyncDiscSetRecord,
    SyncReleaseRecord,
    SyncTitleRecord,
    SyncTrackRecord,
)

logger = logging.getLogger(__name__)

# Ordered Alembic revision chain (oldest -> newest).  Used to compare schema
# compatibility between canonical/upstream servers and sync mirrors.
SCHEMA_REVISION_ORDER: tuple[str, ...] = (
    "7ffb31fc807f",
    "800000000000",
    "900000000001",
    "900000000002",
    "900000000003",
    "900000000004",
    "900000000005",
    "900000000006",
    "900000000007",
    "900000000008",
    "900000000009",
    "900000000010",
    "900000000011",
    "900000000012",
    "900000000013",
    "900000000014",
    "900000000015",
    "900000000016",
    "900000000017",
)

CURRENT_SCHEMA_REVISION: str = SCHEMA_REVISION_ORDER[-1]
MIN_SYNC_SCHEMA_REVISION: str = "900000000014"


def get_db_schema_revision(db: Session) -> str | None:
    """Safely return the current Alembic revision from ``alembic_version``, or None.

    Checks table existence via ``sqlalchemy.inspect`` first so an active
    PostgreSQL transaction is never aborted by querying a missing table.
    """
    bind = db.get_bind()
    if not sa_inspect(bind).has_table("alembic_version"):
        return None
    row = db.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).first()
    return row[0] if row is not None else None


def is_schema_revision_compatible(local_rev: str, required_rev: str) -> bool:
    """Return True if ``local_rev`` is at or ahead of ``required_rev``."""
    try:
        local_idx = SCHEMA_REVISION_ORDER.index(local_rev)
        req_idx = SCHEMA_REVISION_ORDER.index(required_rev)
    except ValueError:
        return False
    return local_idx >= req_idx


def next_seq(db: Session) -> int:
    """Atomically increment the global sequence counter and return the new value.

    Must be called inside an existing transaction (the caller's request
    transaction).  The counter row is locked with ``FOR UPDATE`` on
    PostgreSQL; SQLAlchemy omits the clause on SQLite automatically.

    Returns:
        The new (post-increment) sequence number.

    Raises:
        RuntimeError: If the ``global_seq`` row is missing (DB not seeded).
    """
    # Use SQLAlchemy's with_for_update() — on PostgreSQL it emits
    # "SELECT ... FOR UPDATE"; on SQLite the clause is omitted by
    # the dialect compiler (see D023).
    stmt = (
        select(GlobalSeq)
        .where(GlobalSeq.id == 1)
        .with_for_update()
    )
    row = db.execute(stmt).scalar_one_or_none()

    if row is None:
        raise RuntimeError(
            "global_seq row missing — run the seed migration or call "
            "_seed_global_seq() in tests"
        )

    row.current_seq += 1
    db.flush()

    logger.debug("sync_seq_incremented new_seq=%d", row.current_seq)
    return row.current_seq


def effective_head_seq(db: Session) -> int:
    """Return the effective sync head sequence number for this node.

    Takes ``max(global_seq.current_seq, int(sync_state['last_seq']))`` so
    synced mirrors (which never mint local ``GlobalSeq`` values) advertise
    their replicated head sequence to downstream Tier-2 mirrors, while
    standalone/federated nodes continue to reflect their local ``next_seq()``
    counter when it is higher.
    """
    row = db.execute(select(GlobalSeq).where(GlobalSeq.id == 1)).scalar_one_or_none()
    global_seq = row.current_seq if row is not None else 0

    sync_row = db.execute(
        select(SyncState).where(SyncState.key == "last_seq")
    ).scalar_one_or_none()
    synced_seq = 0
    if sync_row is not None and sync_row.value is not None:
        try:
            synced_seq = int(sync_row.value)
        except (ValueError, TypeError):
            synced_seq = 0

    return max(global_seq, synced_seq)


# ---------------------------------------------------------------------------
# Sync record builders — used by /v1/sync/diff route and dump_cc0.py script
# ---------------------------------------------------------------------------

def build_sync_track(track: DiscTrack) -> SyncTrackRecord:
    return SyncTrackRecord(
        index=track.track_index,
        track_type=track.track_type,
        language=track.language_code,
        codec=track.codec,
        channels=track.channels,
        is_default=track.is_default,
    )


def build_sync_chapter(chapter: DiscChapter) -> SyncChapterRecord:
    return SyncChapterRecord(
        chapter_index=chapter.chapter_index,
        name=chapter.name,
        start_time_secs=chapter.start_time_secs,
    )


def build_sync_title(title: DiscTitle) -> SyncTitleRecord:
    tracks = [build_sync_track(t) for t in title.tracks]
    chapters = [
        build_sync_chapter(ch)
        for ch in sorted(title.chapters, key=lambda c: c.chapter_index)
    ]
    return SyncTitleRecord(
        title_index=title.title_index,
        is_main_feature=title.is_main_feature,
        title_type=title.title_type,
        display_name=title.display_name,
        duration_secs=title.duration_secs,
        chapter_count=title.chapter_count,
        season_number=title.season_number,
        episode_number=title.episode_number,
        episode_end_number=title.episode_end_number,
        episode_name=title.episode_name,
        tmdb_episode_id=title.tmdb_episode_id,
        tracks=tracks,
        chapters=chapters,
    )


def build_sync_disc(disc: Disc) -> SyncDiffRecord:
    """Build a full sync record for a disc, including nested titles/tracks/release."""
    titles = [build_sync_title(t) for t in disc.titles]

    release_resp = None
    if disc.releases:
        rel = disc.releases[0]
        release_resp = SyncReleaseRecord(
            title=rel.title,
            year=rel.year,
            content_type=rel.content_type,
            tmdb_id=rel.tmdb_id,
            imdb_id=rel.imdb_id,
            original_language=rel.original_language,
        )

    disc_set_resp = None
    if disc.disc_set is not None:
        disc_set_resp = SyncDiscSetRecord(
            id=str(disc.disc_set.id),
            edition_name=disc.disc_set.edition_name,
            total_discs=disc.disc_set.total_discs,
        )

    return SyncDiffRecord(
        type="disc",
        seq_num=disc.seq_num,
        fingerprint=disc.fingerprint,
        format=disc.format,
        status=disc.status,
        region_code=disc.region_code,
        upc=disc.upc,
        disc_label=disc.disc_label,
        disc_side=disc.disc_side,
        aspect_ratio=disc.aspect_ratio,
        edition_name=disc.edition_name,
        disc_number=disc.disc_number,
        total_discs=disc.total_discs,
        disc_set_id=str(disc.disc_set_id) if disc.disc_set_id else None,
        disc_set=disc_set_resp,
        titles=titles,
        release=release_resp,
    )
