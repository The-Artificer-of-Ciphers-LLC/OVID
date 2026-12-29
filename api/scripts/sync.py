"""Sync daemon — polls canonical server's head/diff endpoints and upserts locally.

Runs as a standalone process (sidecar in Docker Compose mirror profile).
All functions are importable for testing; the daemon loop is guarded
behind ``if __name__ == '__main__'``.

Usage:
    python scripts/sync.py --bootstrap       # snapshot import, then sync loop
    python scripts/sync.py --once            # single sync pass then exit
    python scripts/sync.py --daemon          # continuous polling (default)
    python scripts/sync.py --unfreeze        # clear a parity drift-freeze (operator only)

Environment:
    DATABASE_URL               SQLAlchemy database URL (required)
    SYNC_SOURCE_URL            Canonical API base URL (default: https://api.oviddb.org)
    SYNC_INTERVAL_MINUTES      Minutes between polls (default: 60)
    SYNC_SNAPSHOT_MAX_AGE_DAYS Bootstrap/dump staleness window (default: 14)
    HEALTHCHECK_SYNC_PING_URL  Dead-man success ping URL (optional; secret)
    HEALTHCHECK_SYNC_FAIL_URL  Dead-man fail ping URL (optional; secret)
"""

import argparse
import gzip
import hashlib
import httpx
import json
import logging
import os
import signal
import sys
import tempfile
import time
import urllib.parse
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from sqlalchemy import create_engine, func, text
from sqlalchemy.orm import Session, sessionmaker

# Ensure the api/ package root is on sys.path so `app.*` imports work
# when the script is invoked as `python scripts/sync.py` from the api/ dir.
_script_dir = os.path.dirname(os.path.abspath(__file__))
_api_root = os.path.dirname(_script_dir)
if _api_root not in sys.path:
    sys.path.insert(0, _api_root)

from app.database import Base  # noqa: E402
from app.federation import (  # noqa: E402
    has_unsynced_outbox_items,
    is_federated_mode,
    push_federated_outbox,
)
from app.models import (  # noqa: E402
    Disc,
    DiscChapter,
    DiscRelease,
    DiscSet,
    DiscTitle,
    DiscTrack,
    Release,
    SyncState,
    SyncTombstone,
)
from app.pqc_signing import PqcSigningError, verify_file_signature  # noqa: E402
from app.sync import (  # noqa: E402
    CURRENT_SCHEMA_REVISION,
    get_db_schema_revision,
    is_schema_revision_compatible,
)

logger = logging.getLogger("ovid.sync")

# The sync protocol version this daemon understands (D-21).  Mirrors refuse
# any feed advertising a different version; absence of the field means a
# pre-v1 canonical and is treated as compatible.
SUPPORTED_PROTOCOL_VERSION = 1

# Daemon version reported in the D-23 User-Agent convention (mirrors the
# FastAPI app version line in main.py).
__version__ = "0.5.3"

# Dead-man switch env vars (D-22).  Ping URLs are bearer secrets: env-only,
# never committed, never logged — _ping logs the env var NAME only (T-04-14).
SYNC_PING_URL_ENV = "HEALTHCHECK_SYNC_PING_URL"
SYNC_FAIL_URL_ENV = "HEALTHCHECK_SYNC_FAIL_URL"

_SYNC_ADVISORY_LOCK_KEY = 5716851618749576771


class SchemaVersionError(RuntimeError):
    """Raised when local or upstream Alembic schema revision is incompatible."""


class SyncLoopError(RuntimeError):
    """Raised when a mirror attempts to sync from itself (matching node_id)."""


def check_local_schema_ready(db: Session) -> str | None:
    """Verify the local database schema matches ``CURRENT_SCHEMA_REVISION``."""
    local_rev = get_db_schema_revision(db)
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql" and local_rev is None:
        logger.error(
            "sync_refused_alembic_missing — run 'alembic upgrade head'"
        )
        _ping(SYNC_FAIL_URL_ENV, suffix="/fail")
        raise SchemaVersionError(
            "alembic_version table missing — run 'alembic upgrade head'"
        )
    if local_rev is not None and local_rev != CURRENT_SCHEMA_REVISION:
        logger.error(
            "sync_refused_local_schema_mismatch local_rev=%s expected_rev=%s — run 'alembic upgrade head'",
            local_rev,
            CURRENT_SCHEMA_REVISION,
        )
        _ping(SYNC_FAIL_URL_ENV, suffix="/fail")
        raise SchemaVersionError(
            f"local schema revision {local_rev} != expected {CURRENT_SCHEMA_REVISION} — run 'alembic upgrade head'"
        )
    return local_rev


@contextmanager
def _sync_advisory_lock(db: Session):
    """Acquire a session-level PostgreSQL advisory lock against concurrent syncs."""
    dialect = db.get_bind().dialect.name
    if dialect != "postgresql":
        yield True
        return

    acquired = bool(
        db.execute(
            text("SELECT pg_try_advisory_lock(:key)"),
            {"key": _SYNC_ADVISORY_LOCK_KEY},
        ).scalar()
    )
    try:
        yield acquired
    finally:
        if acquired:
            try:
                db.rollback()
                db.execute(
                    text("SELECT pg_advisory_unlock(:key)"),
                    {"key": _SYNC_ADVISORY_LOCK_KEY},
                )
            except Exception:
                logger.warning("sync_advisory_unlock_failed", exc_info=True)

# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def make_engine(database_url: str | None = None):
    """Create a standalone engine from DATABASE_URL (no FastAPI side-effects)."""
    url = database_url or os.environ["DATABASE_URL"]
    return create_engine(url, pool_pre_ping=True)


def make_session_factory(engine):
    """Create a sessionmaker bound to the given engine."""
    return sessionmaker(bind=engine, autocommit=False, autoflush=False)


# ---------------------------------------------------------------------------
# sync_state helpers
# ---------------------------------------------------------------------------

def get_last_seq(db: Session) -> int:
    """Return the last synced sequence number, or 0 if never synced."""
    row = db.query(SyncState).filter_by(key="last_seq").first()
    return int(row.value) if row else 0


def set_last_seq(db: Session, seq: int) -> None:
    """Upsert the last_seq value into sync_state."""
    row = db.query(SyncState).filter_by(key="last_seq").first()
    if row:
        row.value = str(seq)
    else:
        db.add(SyncState(key="last_seq", value=str(seq)))
    db.flush()


def _get_state(db: Session | None, key: str) -> str | None:
    """Read one sync_state value (None when absent or no session given)."""
    if db is None:
        return None
    row = db.query(SyncState).filter_by(key=key).first()
    return row.value if row else None


def _set_state(db: Session | None, key: str, value: str) -> None:
    """Upsert one sync_state value and COMMIT — these keys carry state that
    must survive a crash mid-run (resume validator, install uuid, freeze).
    ``SyncState.value`` is String(255): callers truncate long causes (#Pitfall 6).
    """
    if db is None:
        return
    value = value[:255]
    row = db.query(SyncState).filter_by(key=key).first()
    if row:
        row.value = value
    else:
        db.add(SyncState(key=key, value=value))
    db.commit()


def _delete_state(db: Session, key: str) -> None:
    """Delete one sync_state key if present (operator affordances, unfreeze)."""
    deleted = db.query(SyncState).filter_by(key=key).delete()
    if deleted:
        db.commit()


# ---------------------------------------------------------------------------
# Mirror identity + HTTP client (D-23) + dead-man pings (D-22)
# ---------------------------------------------------------------------------

def get_install_uuid(db: Session) -> str:
    """Opaque per-install UUID (D-23), persisted in sync_state.

    Created on first call and reused forever after — it lives in the
    mirror's own database, so container rebuilds keep the same identity
    (no new volume needed).  Zero auth meaning; a log-correlation label
    only (T-04-16).
    """
    existing = _get_state(db, "install_uuid")
    if existing:
        return existing
    new_uuid = str(uuid.uuid4())
    _set_state(db, "install_uuid", new_uuid)
    return new_uuid


def _sync_client(db: Session | None = None, timeout: httpx.Timeout | None = None) -> httpx.Client:
    """httpx.Client carrying the D-23 User-Agent on every /v1/sync request."""
    install_uuid = get_install_uuid(db) if db is not None else "no-db"
    mode_label = "federated" if is_federated_mode() else "mirror"
    headers = {
        "User-Agent": f"ovid-sync-daemon/{__version__} ({mode_label}; {install_uuid})"
    }
    if timeout is None:
        timeout = httpx.Timeout(30.0, read=60.0)
    return httpx.Client(headers=headers, timeout=timeout)


def _ping(env_name: str, suffix: str = "") -> None:
    """Best-effort dead-man ping (D-22), mirroring dump_cc0._ping.

    Unset env var is a silent no-op (dev).  Any httpx error is logged by
    env var NAME only — never the URL, which is a bearer secret (T-04-14)
    — and swallowed: a monitoring outage must never kill the daemon.
    """
    url = os.environ.get(env_name)
    if not url:
        return
    try:
        httpx.get(url + suffix, timeout=5.0)
    except httpx.HTTPError:
        logger.warning("sync_ping_failed env=%s suffix=%s", env_name, suffix or "success")


# ---------------------------------------------------------------------------
# Row-count parity + drift-freeze (D-18 / D-19 / T-04-15)
# ---------------------------------------------------------------------------

# Consecutive mismatched caught-up cycles tolerated before freezing.  A
# mismatch immediately after canonical writes is expected (in-flight
# tolerance, Pattern 7) — defer, don't freeze.  Discretion tuning number.
PARITY_FREEZE_THRESHOLD = 3
PARITY_STREAK_KEY = "parity_mismatch_streak"
FROZEN_REASON_KEY = "frozen_reason"


def _local_counts(db: Session) -> dict:
    """Local disc/title/chapter counts with the SAME rejected-exclusion rule
    the canonical /head counts use (discs status != 'rejected'; titles and
    chapters joined through non-rejected discs)."""
    not_rejected = Disc.status != "rejected"
    discs = (
        db.query(func.count()).select_from(Disc).filter(not_rejected).scalar() or 0
    )
    titles = (
        db.query(func.count(DiscTitle.id))
        .join(Disc, DiscTitle.disc_id == Disc.id)
        .filter(not_rejected)
        .scalar()
        or 0
    )
    chapters = (
        db.query(func.count(DiscChapter.id))
        .join(DiscTitle, DiscChapter.disc_title_id == DiscTitle.id)
        .join(Disc, DiscTitle.disc_id == Disc.id)
        .filter(not_rejected)
        .scalar()
        or 0
    )
    return {"discs": discs, "titles": titles, "chapters": chapters}


def get_frozen_reason(db: Session) -> str | None:
    """The freeze cause while the mirror refuses diffs (D-19), else None."""
    return _get_state(db, FROZEN_REASON_KEY)


def check_parity(db: Session, head_counts: dict | None) -> str:
    """Compare local row counts to the canonical head counts (D-18).

    Called after a cycle that ends caught-up, only when the head response
    carried ``counts``.  Mismatches increment a persisted streak; the mirror
    FREEZES (sets ``frozen_reason``, fires the fail ping) only after
    ``PARITY_FREEZE_THRESHOLD`` consecutive mismatched cycles — one-off
    skew from in-flight canonical writes merely defers (Pattern 7).  A match
    resets the streak.  Returns "ok" | "mismatch" | "frozen" | "skipped".
    """
    if not head_counts:
        return "skipped"

    if is_federated_mode() and has_unsynced_outbox_items(db):
        logger.info("sync_parity_skipped reason=federated_unsynced_outbox")
        return "skipped"

    local = _local_counts(db)
    remote = {k: head_counts.get(k) for k in ("discs", "titles", "chapters")}

    if local == remote:
        streak = int(_get_state(db, PARITY_STREAK_KEY) or 0)
        if streak:
            logger.info("sync_parity_ok streak_reset=%d", streak)
        _set_state(db, PARITY_STREAK_KEY, "0")
        return "ok"

    streak = int(_get_state(db, PARITY_STREAK_KEY) or 0) + 1
    logger.warning(
        "sync_parity_mismatch local=discs:%d/titles:%d/chapters:%d "
        "remote=discs:%s/titles:%s/chapters:%s streak=%d",
        local["discs"], local["titles"], local["chapters"],
        remote["discs"], remote["titles"], remote["chapters"],
        streak,
    )

    if streak >= PARITY_FREEZE_THRESHOLD:
        # D-19: freeze diff application at last known-good.  NO auto-wipe,
        # NO auto-rebootstrap — the operator decides (sync.py --unfreeze).
        reason = (
            f"parity mismatch {streak} consecutive cycles: "
            f"local discs={local['discs']} titles={local['titles']} chapters={local['chapters']} "
            f"remote discs={remote['discs']} titles={remote['titles']} chapters={remote['chapters']}"
        )
        _set_state(db, FROZEN_REASON_KEY, reason)  # String(255) truncation in _set_state
        logger.error("sync_frozen reason=%s — refusing further diffs", reason)
        _ping(SYNC_FAIL_URL_ENV, suffix="/fail")
        return "frozen"

    _set_state(db, PARITY_STREAK_KEY, str(streak))
    return "mismatch"


def unfreeze(db: Session) -> bool:
    """Operator affordance for ``--unfreeze`` (D-19): clear the freeze and the
    streak so the next cycle resumes applying diffs.  Returns True if a
    freeze was cleared.  Never touches disc data or the sync cursor."""
    was_frozen = get_frozen_reason(db) is not None
    _delete_state(db, FROZEN_REASON_KEY)
    _delete_state(db, PARITY_STREAK_KEY)
    logger.info("sync_unfrozen was_frozen=%s", was_frozen)
    return was_frozen


# ---------------------------------------------------------------------------
# Diff application
# ---------------------------------------------------------------------------

def _find_or_create_release(db: Session, release_data: dict) -> Release:
    """Find an existing release by tmdb_id or (title+year+content_type), or create one."""
    release = None

    # Prefer tmdb_id match
    tmdb_id = release_data.get("tmdb_id")
    if tmdb_id is not None:
        release = db.query(Release).filter_by(tmdb_id=tmdb_id).first()

    # Fallback: match on title + year + content_type
    if release is None:
        release = (
            db.query(Release)
            .filter_by(
                title=release_data["title"],
                year=release_data.get("year"),
                content_type=release_data["content_type"],
            )
            .first()
        )

    if release is None:
        release = Release(
            title=release_data["title"],
            year=release_data.get("year"),
            content_type=release_data["content_type"],
            tmdb_id=tmdb_id,
            imdb_id=release_data.get("imdb_id"),
            original_language=release_data.get("original_language"),
        )
        db.add(release)
        db.flush()

    return release


def _find_or_create_disc_set(
    db: Session, set_data: dict, release: Release | None
) -> DiscSet | None:
    """Find-or-create a DiscSet by canonical UUID (owner decision 1 nesting).

    Mirrors upsert sets by the canonical id carried in the nested
    ``disc_set`` object so set membership survives the sync boundary.
    Returns None (with a warning) when the set is unknown and no release
    is available to satisfy the ``release_id`` NOT NULL constraint.
    """
    try:
        set_id = uuid.UUID(str(set_data["id"]))
    except (KeyError, ValueError):
        logger.warning(
            "sync_disc_set_invalid id=%s", set_data.get("id") if set_data else None
        )
        return None

    disc_set = db.get(DiscSet, set_id)
    if disc_set is not None:
        disc_set.edition_name = set_data.get("edition_name", disc_set.edition_name)
        total_discs = set_data.get("total_discs")
        if total_discs is not None:
            disc_set.total_discs = total_discs
        db.flush()
        return disc_set

    if release is None:
        logger.warning("sync_disc_set_no_release set_id=%s", str(set_id))
        return None

    disc_set = DiscSet(
        id=set_id,
        release_id=release.id,
        edition_name=set_data.get("edition_name"),
        total_discs=set_data.get("total_discs", 1),
    )
    db.add(disc_set)
    db.flush()
    return disc_set


def _upsert_disc(db: Session, record: dict) -> Disc:
    """Find-or-create a Disc by fingerprint, updating scalar fields."""
    disc = db.query(Disc).filter_by(fingerprint=record["fingerprint"]).first()

    scalar_fields = [
        "format", "status", "region_code", "upc", "disc_label",
        "disc_side", "aspect_ratio", "edition_name", "disc_number",
        "total_discs", "seq_num",
    ]

    if disc is None:
        disc = Disc(fingerprint=record["fingerprint"])
        for field in scalar_fields:
            if field in record:
                setattr(disc, field, record[field])
        db.add(disc)
        db.flush()
    else:
        for field in scalar_fields:
            if field in record:
                setattr(disc, field, record[field])
        db.flush()

    return disc


def _replace_titles(db: Session, disc: Disc, titles_data: list[dict]) -> None:
    """Delete existing titles+tracks+chapters for a disc and insert fresh ones."""
    # Delete existing tracks/chapters first, then titles.  The explicit
    # chapter delete matters on SQLite (the test engine never enables
    # PRAGMA foreign_keys, so the disc_chapters FK cascade is a no-op
    # there — Pattern 5 / Pitfall 3); PostgreSQL cascades anyway.
    existing_titles = db.query(DiscTitle).filter_by(disc_id=disc.id).all()
    for t in existing_titles:
        db.query(DiscTrack).filter_by(disc_title_id=t.id).delete()
        db.query(DiscChapter).filter_by(disc_title_id=t.id).delete()
    db.query(DiscTitle).filter_by(disc_id=disc.id).delete()
    db.flush()

    for title_data in titles_data:
        title = DiscTitle(
            disc_id=disc.id,
            title_index=title_data["title_index"],
            title_type=title_data.get("title_type"),
            duration_secs=title_data.get("duration_secs"),
            chapter_count=title_data.get("chapter_count"),
            is_main_feature=title_data.get("is_main_feature", False),
            display_name=title_data.get("display_name"),
            season_number=title_data.get("season_number"),
            episode_number=title_data.get("episode_number"),
            episode_end_number=title_data.get("episode_end_number"),
            episode_name=title_data.get("episode_name"),
            tmdb_episode_id=title_data.get("tmdb_episode_id"),
        )
        db.add(title)
        db.flush()

        for track_data in title_data.get("tracks", []):
            track = DiscTrack(
                disc_title_id=title.id,
                track_type=track_data.get("track_type", "audio"),
                track_index=track_data.get("index", 0),
                language_code=track_data.get("language"),
                codec=track_data.get("codec"),
                channels=track_data.get("channels"),
                is_default=track_data.get("is_default", False),
            )
            db.add(track)

        # Nested chapters apply (D-17/WR-02): wholesale replace with the
        # parent title, fields verbatim from SyncChapterRecord.
        for chapter_data in title_data.get("chapters", []):
            chapter = DiscChapter(
                disc_title_id=title.id,
                chapter_index=chapter_data["chapter_index"],
                name=chapter_data.get("name"),
                start_time_secs=chapter_data.get("start_time_secs"),
            )
            db.add(chapter)

    db.flush()


def apply_diff(db: Session, records: list[dict]) -> int:
    """Apply a list of diff records to the local database. Returns count applied.

    Monotonic guard (D-15/SYNC-04): a record whose ``seq_num`` is not strictly
    greater than the highest seq accepted so far (the sync_state cursor at
    batch start, or a higher record earlier in this batch) is dropped with a
    warning — the batch always finishes; one bad record never stops a mirror.
    The daemon only ever *copies* feed seq values, never mints them.
    """
    count = 0
    prev_seq = get_last_seq(db)
    for record in records:
        # 0. Ordering guard (D-15): drop out-of-order / duplicate records.
        seq = record.get("seq_num")
        if isinstance(seq, int) and seq <= prev_seq:
            logger.warning(
                "sync_out_of_order seq=%d last_seq=%d fingerprint=%s",
                seq, prev_seq, record.get("fingerprint"),
            )
            continue

        # 0b. Rejected-disc rule (D-03/Pitfall 4): the mirror deletes its
        # local copy instead of upserting — "not served, not resurrected".
        # ORM cascade on the relationships removes titles -> tracks and
        # chapters (works on SQLite without PRAGMA foreign_keys; PG FK
        # ondelete covers the DB level).  Idempotent: a second application
        # finds no disc and is a no-op.
        if record.get("status") == "rejected":
            rejected_disc = (
                db.query(Disc)
                .filter_by(fingerprint=record["fingerprint"])
                .first()
            )
            if rejected_disc is not None:
                db.delete(rejected_disc)
                db.flush()
                logger.info(
                    "sync_rejected_deleted fingerprint=%s", record["fingerprint"]
                )
            if isinstance(seq, int):
                tombstone = (
                    db.query(SyncTombstone)
                    .filter_by(fingerprint=record["fingerprint"])
                    .first()
                )
                fmt = record.get("format") or "dvd"
                if tombstone is None:
                    db.add(
                        SyncTombstone(
                            fingerprint=record["fingerprint"],
                            format=fmt,
                            seq_num=seq,
                            rejected_at=datetime.now(timezone.utc),
                        )
                    )
                else:
                    tombstone.format = fmt
                    tombstone.seq_num = seq
                    tombstone.rejected_at = datetime.now(timezone.utc)
                db.flush()
            count += 1
            if isinstance(seq, int):
                prev_seq = max(prev_seq, seq)
            continue

        # 1. Find-or-create release
        release = None
        release_data = record.get("release")
        if release_data:
            release = _find_or_create_release(db, release_data)

        # 1b. Find-or-create nested disc set (by canonical UUID) before the
        # disc upsert so the FK to disc_sets is satisfiable (Pitfall 2).
        # disc_set_id is deliberately NOT in _upsert_disc's scalar_fields —
        # a raw feed UUID string is never assigned unvalidated (T-04-11).
        disc_set = None
        set_data = record.get("disc_set")
        if set_data:
            disc_set = _find_or_create_disc_set(db, set_data, release)
        elif record.get("disc_set_id"):
            # Older canonical: bare disc_set_id without the nested payload.
            # Membership is unknown — never assign a raw UUID that could
            # FK-violate; leave the disc's current membership untouched.
            logger.warning(
                "sync_disc_set_missing_payload fingerprint=%s seq=%s",
                record.get("fingerprint"), record.get("seq_num"),
            )

        # 2. Upsert disc (and remove any prior rejection tombstone on un-rejection)
        db.query(SyncTombstone).filter_by(fingerprint=record["fingerprint"]).delete()
        disc = _upsert_disc(db, record)

        # 2b. Apply set membership from the nested object
        if disc_set is not None:
            disc.disc_set_id = disc_set.id
            db.flush()

        # 3. Link disc ↔ release if not already linked
        if release is not None:
            existing_link = (
                db.query(DiscRelease)
                .filter_by(disc_id=disc.id, release_id=release.id)
                .first()
            )
            if existing_link is None:
                db.add(DiscRelease(disc_id=disc.id, release_id=release.id))
                db.flush()

        # 4. Replace titles + tracks
        _replace_titles(db, disc, record.get("titles", []))

        count += 1
        if isinstance(seq, int):
            prev_seq = max(prev_seq, seq)

    return count


# ---------------------------------------------------------------------------
# Sync orchestration
# ---------------------------------------------------------------------------

def sync_once(source_url: str, db: Session, client: httpx.Client | None = None) -> int:
    """Run a single sync pass. Returns total records applied.

    If *client* is None a new httpx.Client is created (and closed) for
    this call.  Tests pass a mock client.
    """
    with _sync_advisory_lock(db) as acquired:
        if not acquired:
            logger.info("sync_skipped reason=advisory_lock_held")
            return 0

        local_rev = check_local_schema_ready(db)

        own_client = client is None
        if own_client:
            client = _sync_client(db, httpx.Timeout(30.0, read=60.0))

        try:
            # D-19: while frozen, the mirror serves last known-good and refuses
            # to apply ANY diffs — no auto-unfreeze, no auto-wipe.  The operator
            # decides between resume, backfill, or re-bootstrap (--unfreeze).
            frozen = get_frozen_reason(db)
            if frozen is not None:
                logger.warning(
                    "sync_refused_frozen reason=%s — diffs not applied "
                    "(sync.py --unfreeze to resume)", frozen,
                )
                _ping(SYNC_FAIL_URL_ENV, suffix="/fail")
                return 0

            if is_federated_mode():
                push_federated_outbox(source_url, db, client=client)

            # Check head
            logger.info("sync_check_head url=%s", source_url)
            head_resp = client.get(f"{source_url}/v1/sync/head")
            head_resp.raise_for_status()
            head_data = head_resp.json()
            head_seq = head_data["seq"]

            # Self-sync loop guard
            upstream_node_id = head_data.get("node_id")
            local_node_id = _get_state(db, "install_uuid")
            if upstream_node_id and local_node_id and upstream_node_id == local_node_id:
                logger.error("sync_refused_self_loop node_id=%s", local_node_id)
                _ping(SYNC_FAIL_URL_ENV, suffix="/fail")
                raise SyncLoopError(
                    f"refusing self-sync loop (node_id={local_node_id})"
                )

            # Upstream schema compatibility guards
            effective_local_rev = local_rev or CURRENT_SCHEMA_REVISION
            upstream_min_rev = head_data.get("min_schema_revision")
            if upstream_min_rev and not is_schema_revision_compatible(
                effective_local_rev, upstream_min_rev
            ):
                logger.error(
                    "sync_refused_upstream_schema_required local_rev=%s min_required=%s",
                    effective_local_rev,
                    upstream_min_rev,
                )
                _ping(SYNC_FAIL_URL_ENV, suffix="/fail")
                raise SchemaVersionError(
                    f"local schema {effective_local_rev} older than upstream min_schema_revision={upstream_min_rev}"
                )

            upstream_rev = head_data.get("schema_revision")
            if upstream_rev and not is_schema_revision_compatible(
                effective_local_rev, upstream_rev
            ):
                logger.warning(
                    "sync_upstream_schema_ahead local_rev=%s upstream_rev=%s",
                    effective_local_rev,
                    upstream_rev,
                )

            # D-21: refuse a feed advertising an unsupported protocol version.
            # A missing field means an older canonical — proceed (pre-v1 compatible).
            advertised = head_data.get("protocol_version")
            if advertised is not None and advertised != SUPPORTED_PROTOCOL_VERSION:
                logger.error(
                    "sync_protocol_unsupported advertised=%s supported=%s",
                    advertised, SUPPORTED_PROTOCOL_VERSION,
                )
                raise ValueError(
                    f"canonical feed advertises protocol_version={advertised}, "
                    f"daemon supports {SUPPORTED_PROTOCOL_VERSION} — refusing sync"
                )

            last_seq = get_last_seq(db)

            if head_seq < last_seq:
                reason = (
                    f"upstream seq regression: head_seq={head_seq} < last_seq={last_seq}"
                )
                _set_state(db, FROZEN_REASON_KEY, reason)
                logger.error("sync_upstream_seq_regression %s", reason)
                _ping(SYNC_FAIL_URL_ENV, suffix="/fail")
                return 0

            if head_seq == last_seq:
                logger.info("sync_up_to_date seq=%d", last_seq)
                # D-18: parity cross-check even on idle caught-up cycles — this
                # is where silent drift becomes visible.
                check_parity(db, head_data.get("counts"))
                return 0

            # Paged diff loop
            total = 0
            since = last_seq

            while True:
                logger.info("sync_page since=%d", since)
                diff_resp = client.get(
                    f"{source_url}/v1/sync/diff",
                    params={"since": since, "limit": 500},
                )
                diff_resp.raise_for_status()
                diff_data = diff_resp.json()

                records = diff_data["records"]
                next_since = diff_data["next_since"]
                has_more = diff_data["has_more"]

                if next_since < since:
                    db.rollback()
                    raise ValueError(
                        f"sync_diff pagination regressed: next_since={next_since} < since={since}"
                    )
                if has_more and next_since <= since:
                    db.rollback()
                    raise ValueError("sync_diff pagination stalled")

                try:
                    applied = apply_diff(db, records)
                    set_last_seq(db, next_since)
                    db.commit()
                except Exception:
                    db.rollback()
                    raise

                total += applied

                logger.info(
                    "sync_page records=%d next_since=%d has_more=%s",
                    applied, next_since, has_more,
                )

                if not has_more:
                    break

                since = next_since

            logger.info("sync_complete total=%d", total)
            # D-18: the cycle ended caught-up (cursor advanced to the head) —
            # cross-check row counts against the canonical head counts.
            check_parity(db, head_data.get("counts"))
            return total

        finally:
            if own_client:
                client.close()


# ---------------------------------------------------------------------------
# Snapshot bootstrap (D-10..D-13, SYNC-03)
# ---------------------------------------------------------------------------

# Fixed temp filename for the download — the path is NEVER derived from the
# url field of /v1/sync/snapshot (T-04-02: no traversal, no file:// exfil).
_BOOTSTRAP_FILENAME = "snapshot.ndjson.gz"

# sync_state key caching the ETag/Last-Modified validator used as If-Range
# on resumed downloads (T-04-13: guards against the file being swapped at the
# edge mid-download; the post-download SHA-256 gate 1 stays the ultimate validator).
_SNAPSHOT_DL_VALIDATOR_KEY = "snapshot_dl_validator"

# D-14: snapshots older than this many days are refused (env-overridable).
SYNC_SNAPSHOT_MAX_AGE_DAYS_DEFAULT = 14


def _snapshot_max_age_days() -> int:
    """SYNC_SNAPSHOT_MAX_AGE_DAYS (default 14); invalid values warn and default."""
    raw = os.environ.get("SYNC_SNAPSHOT_MAX_AGE_DAYS", "")
    if not raw:
        return SYNC_SNAPSHOT_MAX_AGE_DAYS_DEFAULT
    try:
        return int(raw)
    except ValueError:
        logger.warning(
            "snapshot_max_age_invalid value=%s — falling back to %d",
            raw, SYNC_SNAPSHOT_MAX_AGE_DAYS_DEFAULT,
        )
        return SYNC_SNAPSHOT_MAX_AGE_DAYS_DEFAULT


def _parse_iso(ts: str) -> datetime:
    """Parse a canonical-server ISO-8601 timestamp; naive times are UTC."""
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def check_snapshot_staleness(
    generated_at: str | None, head_timestamp: str | None
) -> tuple[bool, float | None]:
    """D-14 staleness gate: is the snapshot older than SYNC_SNAPSHOT_MAX_AGE_DAYS?

    Age is computed server-time-to-server-time (head ``timestamp`` minus the
    snapshot ``generated_at``), both produced by the canonical server, so NAS
    clock skew can never fake freshness.  When the head timestamp is missing
    (older canonical) we fall back to the LOCAL clock and warn.  When
    ``generated_at`` is missing there is no verdict to make — not stale.

    Returns ``(stale, age_days)``; ``age_days`` is None when not computable.
    """
    if not generated_at:
        return False, None
    max_days = _snapshot_max_age_days()
    gen = _parse_iso(generated_at)
    if head_timestamp:
        reference = _parse_iso(head_timestamp)
    else:
        logger.warning(
            "snapshot_staleness_local_clock_fallback reason=head_timestamp_missing "
            "— verdict uses the local clock (skew possible)"
        )
        reference = datetime.now(timezone.utc)
    age_days = (reference - gen).total_seconds() / 86400.0
    return age_days > max_days, age_days


def download_snapshot(
    client: httpx.Client, url: str, dest_path: str, db: Session | None = None
) -> None:
    """Resumable streaming download (D-12) with If-Range guard (T-04-13).

    Plain RFC Range semantics — no custom resume protocol (Don't-Hand-Roll):
    HEAD first to learn ``Accept-Ranges`` and cache the ETag/Last-Modified
    validator in sync_state; with a nonzero temp size send
    ``Range: bytes={n}-`` plus ``If-Range`` when a validator is stored;
    only a 206 appends — a 200 (Range ignored, or If-Range mismatch meaning
    the file was replaced mid-download) truncates and restarts from zero;
    416 means the temp file is at/past EOF, so treat it as complete and let
    gate 1 be the arbiter.  ``iter_raw()`` bypasses content decoding — the
    body is a .gz file, not gzip content-encoding.
    """
    stored_validator = _get_state(db, _SNAPSHOT_DL_VALIDATOR_KEY)
    offset = os.path.getsize(dest_path) if os.path.exists(dest_path) else 0

    # HEAD: learn range support and refresh the cached validator (best effort
    # — a HEAD failure never blocks the GET below).  A validator that changed
    # since the partial was captured means the file was already replaced: the
    # partial is unusable and we restart from zero (T-04-13).
    accept_ranges = True
    try:
        head = client.head(url)
        if isinstance(head.status_code, int) and head.status_code < 400:
            if str(head.headers.get("accept-ranges", "bytes")).lower() == "none":
                accept_ranges = False
            validator = head.headers.get("etag") or head.headers.get("last-modified")
            if isinstance(validator, str) and validator:
                if stored_validator and validator != stored_validator:
                    logger.info(
                        "snapshot_dl_validator_changed old=%s new=%s — discarding partial",
                        stored_validator, validator,
                    )
                    offset = 0
                    stored_validator = None
                elif not stored_validator:
                    stored_validator = validator
                _set_state(db, _SNAPSHOT_DL_VALIDATOR_KEY, validator)
    except httpx.HTTPError as exc:
        logger.warning("snapshot_dl_head_failed error=%s", str(exc))

    headers: dict[str, str] = {}
    if offset > 0 and accept_ranges:
        headers["Range"] = f"bytes={offset}-"
        if stored_validator:
            headers["If-Range"] = stored_validator
    elif offset > 0:
        # Edge serves no ranges — the partial can never be continued.
        offset = 0

    with client.stream("GET", url, headers=headers) as resp:
        validator = resp.headers.get("etag") or resp.headers.get("last-modified")
        if isinstance(validator, str) and validator and validator != stored_validator:
            _set_state(db, _SNAPSHOT_DL_VALIDATOR_KEY, validator)

        status = resp.status_code
        if status == 416:
            # Requested range unsatisfiable: the temp file is at (or past)
            # EOF.  Treat the partial as the complete artifact; gate 1 either
            # passes or the caller discards it.
            logger.info("snapshot_dl_416 offset=%d — temp file treated as complete", offset)
            return
        resp.raise_for_status()

        if offset > 0 and status != 206:
            # 200 with a nonzero offset: Range ignored OR If-Range mismatch
            # (file replaced mid-download, T-04-13).  Never stitch — restart.
            logger.info(
                "snapshot_dl_restart offset=%d status=%s reason=range_not_honored",
                offset, status,
            )
        mode = "ab" if (offset > 0 and status == 206) else "wb"
        with open(dest_path, mode) as f:
            for chunk in resp.iter_raw():
                f.write(chunk)


def _truthy_env(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _build_sig_url(snapshot_url: str) -> str:
    """Append .sig.json to the URL path before any query string or fragment."""
    parts = urllib.parse.urlsplit(snapshot_url)
    return urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, f"{parts.path}.sig.json", parts.query, parts.fragment)
    )


def bootstrap(
    source_url: str,
    db: Session,
    client: httpx.Client | None = None,
    pubkey_bundle_path: str | None = None,
    require_signature: bool | None = None,
) -> int:
    """Import the canonical CC0 snapshot into an empty mirror database.

    Three verification gates (D-13) run before ``last_synced_seq`` is set:
    (1) SHA-256 over the downloaded .gz bytes equals the API-authoritative
    ``sha256`` field; (2) imported disc/title/chapter row counts match the
    header ``record_count`` and the title/chapter sums accumulated while
    streaming; (3) ``last_synced_seq`` is set to the header ``snapshot_seq``
    only after gates 1-2 pass.  The import runs in ONE transaction (D-12):
    any failure rolls back to an empty database and exits non-zero.

    Returns the number of disc records imported.

    Raises:
        SystemExit: non-zero on refusal (non-empty DB, D-11) or any gate
            failure — the DB is left untouched / rolled back.
    """
    with _sync_advisory_lock(db) as acquired:
        if not acquired:
            logger.info("sync_skipped reason=advisory_lock_held")
            return 0
        check_local_schema_ready(db)
        return _bootstrap_impl(
            source_url,
            db,
            client=client,
            pubkey_bundle_path=pubkey_bundle_path,
            require_signature=require_signature,
        )


def _bootstrap_impl(
    source_url: str,
    db: Session,
    client: httpx.Client | None = None,
    pubkey_bundle_path: str | None = None,
    require_signature: bool | None = None,
) -> int:
    if pubkey_bundle_path is None:
        pubkey_bundle_path = os.environ.get("SYNC_VERIFY_PUBKEY_BUNDLE", "").strip() or None
    if require_signature is None:
        require_signature = _truthy_env("SYNC_REQUIRE_SIGNATURE")

    # D-11: refuse to bootstrap into a database that already has discs.
    if db.query(Disc).first() is not None:
        logger.error("bootstrap_refused reason=non_empty_database — wipe or point at a fresh DB")
        raise SystemExit(2)

    own_client = client is None
    if own_client:
        # D-23: the snapshot metadata GET is a /v1/sync request too — UA
        # convention applies (the CDN download carries it harmlessly).
        client = _sync_client(db, httpx.Timeout(30.0, read=300.0))

    # Persistent temp path (fixed filename, never derived from the URL,
    # T-04-02) so a killed run's partial file is RESUMED by the next
    # invocation (D-12) instead of restarting from zero.
    tmp_dir = os.path.join(tempfile.gettempdir(), "ovid-bootstrap")
    os.makedirs(tmp_dir, exist_ok=True)
    gz_path = os.path.join(tmp_dir, _BOOTSTRAP_FILENAME)
    keep_partial = False

    try:
        # Snapshot metadata from the canonical API.
        meta_resp = client.get(f"{source_url}/v1/sync/snapshot")
        meta_resp.raise_for_status()
        meta = meta_resp.json()

        # T-04-02: HTTPS-only allow-list (allow HTTP only for localhost or explicit override).
        url = meta.get("url", "")
        parsed_url = urllib.parse.urlsplit(url)
        scheme = parsed_url.scheme.lower()
        hostname = (parsed_url.hostname or "").lower()
        if scheme == "https":
            pass
        elif scheme == "http" and (
            _truthy_env("SYNC_ALLOW_INSECURE_HTTP")
            or hostname in ("localhost", "127.0.0.1", "::1")
        ):
            logger.warning("bootstrap_insecure_http_allowed url=%s", url)
        else:
            logger.error(
                "bootstrap_aborted reason=url_scheme_not_allowed scheme=%s host=%s",
                scheme,
                hostname,
            )
            raise SystemExit(2)

        # D-14: staleness gate BEFORE downloading.  Age is measured
        # server-time-to-server-time (head timestamp - generated_at); a
        # missing head timestamp (older canonical) falls back to the local
        # clock with a warning inside the helper.
        head_timestamp = None
        try:
            head_resp = client.get(f"{source_url}/v1/sync/head")
            head_resp.raise_for_status()
            head_timestamp = head_resp.json().get("timestamp")
        except (httpx.HTTPError, ValueError):
            logger.warning("bootstrap_head_timestamp_unavailable — staleness verdict uses local clock")
        stale, age_days = check_snapshot_staleness(meta.get("generated_at"), head_timestamp)
        if stale:
            logger.error(
                "snapshot_stale age_days=%.1f max_days=%d — refusing bootstrap "
                "(dump cron dead? see SYNC_SNAPSHOT_MAX_AGE_DAYS)",
                age_days, _snapshot_max_age_days(),
            )
            raise SystemExit(2)

        try:
            download_snapshot(client, url, gz_path, db)
        except httpx.HTTPError:
            # Interrupted transfer: KEEP the partial for the next run to
            # resume via Range (D-12); the error propagates to the caller.
            keep_partial = True
            raise

        # Gate 0: Hybrid ML-DSA-87+Ed25519 signature verification (ADR-0002).
        if require_signature and not pubkey_bundle_path:
            logger.error("bootstrap_gate0_failed reason=missing_pubkey_bundle")
            raise SystemExit(1)

        if not pubkey_bundle_path:
            if os.environ.get("OVID_ENV", "").strip().lower() in ("production", "prod"):
                logger.warning(
                    "bootstrap_gate0_skipped reason=SYNC_VERIFY_PUBKEY_BUNDLE_unset "
                    "env=production — set SYNC_VERIFY_PUBKEY_BUNDLE and SYNC_REQUIRE_SIGNATURE=1"
                )
        else:
            sig_url = _build_sig_url(url)
            try:
                sig_resp = client.get(sig_url)
                if sig_resp.status_code != 200:
                    logger.error(
                        "bootstrap_gate0_failed reason=sig_fetch_status status=%s url=%s",
                        sig_resp.status_code, sig_url,
                    )
                    raise SystemExit(1)
                sig_envelope = sig_resp.json()
            except httpx.HTTPError as exc:
                logger.error("bootstrap_gate0_failed reason=sig_fetch_error error=%s", exc)
                raise SystemExit(1)
            except (ValueError, json.JSONDecodeError) as exc:
                logger.error("bootstrap_gate0_failed reason=sig_invalid_json error=%s", exc)
                raise SystemExit(1)

            try:
                verified = verify_file_signature(
                    gz_path,
                    sig_envelope,
                    pubkey_bundle_path,
                    allow_filename_mismatch=True,
                )
            except PqcSigningError as exc:
                logger.error("bootstrap_gate0_failed error=%s", exc)
                raise SystemExit(1)

            logger.info(
                "bootstrap_gate0_verified key_id=%s algorithm=%s",
                verified.get("key_id"),
                verified.get("algorithm"),
            )

        # Gate 1: SHA-256 over the compressed bytes vs the API value
        # (authoritative per D-08).  DB untouched on mismatch.
        with open(gz_path, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        if digest != meta.get("sha256"):
            logger.error(
                "bootstrap_gate1_failed downloaded_sha256=%s expected_sha256=%s",
                digest, meta.get("sha256"),
            )
            raise SystemExit(1)

        # Import in ONE transaction (Pitfall 8: NOT sync_once's per-page
        # commit loop) — stream the gunzipped file line-by-line.
        header: dict | None = None
        applied = 0
        title_sum = 0
        chapter_sum = 0
        try:
            with gzip.open(gz_path, "rt", encoding="utf-8") as gz:
                for line in gz:
                    record = json.loads(line)
                    if record.get("type") == "snapshot_header":
                        header = record
                        continue
                    if header is None:
                        raise ValueError("snapshot body precedes the header line")
                    apply_diff(db, [record])
                    applied += 1
                    for title_data in record.get("titles", []):
                        title_sum += 1
                        chapter_sum += len(title_data.get("chapters", []))
                    if applied % 1000 == 0:
                        logger.info("bootstrap_progress records=%d", applied)
        except Exception as exc:
            # Malformed line / protocol error: rollback to empty (D-12).
            db.rollback()
            logger.error("bootstrap_import_failed error=%s", str(exc))
            raise SystemExit(1)

        if header is None:
            db.rollback()
            logger.error("bootstrap_aborted reason=missing_header_line")
            raise SystemExit(1)

        # D-21: a version-mismatched mirror refuses the feed.
        if header.get("protocol_version") != 1:
            db.rollback()
            logger.error(
                "bootstrap_aborted reason=protocol_version_unsupported version=%s",
                header.get("protocol_version"),
            )
            raise SystemExit(2)

        # Gate 2: disc count vs header record_count AND title/chapter row
        # counts vs the nested-array sums (self-consistent, Pattern 3 step 7).
        disc_count = db.query(Disc).count()
        title_count = db.query(DiscTitle).count()
        chapter_count = db.query(DiscChapter).count()
        if (
            disc_count != header.get("record_count")
            or title_count != title_sum
            or chapter_count != chapter_sum
        ):
            db.rollback()  # back to empty (D-12)
            logger.error(
                "bootstrap_gate2_failed discs=%d/%d titles=%d/%d chapters=%d/%d",
                disc_count, header.get("record_count"),
                title_count, title_sum,
                chapter_count, chapter_sum,
            )
            raise SystemExit(1)

        # Gate 3: only after gates 1-2 pass (D-13).  Bootstrap copies feed
        # seq values; it never calls next_seq() — mirrors don't mint seqs.
        set_last_seq(db, header["snapshot_seq"])
        db.commit()

        logger.info(
            "bootstrap_complete records=%d titles=%d chapters=%d snapshot_seq=%d",
            applied, title_count, chapter_count, header["snapshot_seq"],
        )
        return applied

    finally:
        if own_client:
            client.close()
        if not keep_partial:
            # Finished (success or a verified-but-bad file): the resume copy
            # has no future value — drop it so the next run starts clean.
            try:
                os.remove(gz_path)
            except FileNotFoundError:
                pass


# ---------------------------------------------------------------------------
# Daemon loop
# ---------------------------------------------------------------------------

_shutdown_requested = False


def _handle_signal(signum, _frame):
    """Signal handler for graceful shutdown."""
    global _shutdown_requested
    logger.info("sync_shutdown signal=%d", signum)
    _shutdown_requested = True


def run_daemon(source_url: str, interval_minutes: int, database_url: str | None = None):
    """Run the sync daemon in a continuous loop with exponential backoff on errors."""
    global _shutdown_requested
    _shutdown_requested = False

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    engine = make_engine(database_url)
    SessionLocal = make_session_factory(engine)

    backoff = 1  # minutes
    max_backoff = 30  # minutes

    logger.info(
        "sync_daemon_start source=%s interval=%dm",
        source_url, interval_minutes,
    )

    while not _shutdown_requested:
        db = SessionLocal()
        try:
            sync_once(source_url, db)
            backoff = 1  # reset on success
            sleep_secs = interval_minutes * 60
            # D-22: dead-man success ping after each healthy cycle.
            _ping(SYNC_PING_URL_ENV)
        except httpx.HTTPError as exc:
            logger.error(
                "sync_error error=%s backoff_secs=%d",
                str(exc), backoff * 60,
            )
            sleep_secs = backoff * 60
            backoff = min(backoff * 2, max_backoff)
        except Exception:
            logger.exception("sync_unexpected_error")
            # D-22: explicit (non-network) errors flip the dead-man switch
            # immediately — the missing success ping would only notice at
            # the grace-period horizon.
            _ping(SYNC_FAIL_URL_ENV, suffix="/fail")
            sleep_secs = backoff * 60
            backoff = min(backoff * 2, max_backoff)
        finally:
            db.close()

        # Sleep in small increments so we can respond to signals
        for _ in range(sleep_secs):
            if _shutdown_requested:
                break
            time.sleep(1)

    logger.info("sync_daemon_stopped")


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="OVID sync daemon")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--bootstrap", action="store_true",
        help="Import the canonical CC0 snapshot into an empty DB, then "
        "continue into --once/--daemon (one command from clone to mirror)",
    )
    group.add_argument(
        "--once", action="store_true",
        help="Run a single sync pass and exit",
    )
    group.add_argument(
        "--push-only", action="store_true",
        help="Push pending federated outbox items upstream and exit",
    )
    group.add_argument(
        "--daemon", action="store_true", default=True,
        help="Run continuously (default)",
    )
    parser.add_argument(
        "--unfreeze", action="store_true",
        help="Clear a drift-freeze (frozen_reason) set by the parity check, "
        "then exit.  Operator-owned decision: resume/backfill/re-bootstrap "
        "is a human call — this never wipes data (D-19).",
    )
    parser.add_argument(
        "--pubkey-bundle", default=None,
        help="Path to trusted pubkey-bundle.json for Gate 0 snapshot signature verification",
    )
    parser.add_argument(
        "--require-signature", action="store_true", default=None,
        help="Fail closed in --bootstrap if pubkey-bundle is not configured",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    source_url = os.environ.get("SYNC_SOURCE_URL", "https://api.oviddb.org")
    interval = int(os.environ.get("SYNC_INTERVAL_MINUTES", "60"))

    if args.unfreeze:
        # D-19: explicit operator action clears the freeze; nothing else
        # ever deletes frozen_reason.
        engine = make_engine()
        SessionLocal = make_session_factory(engine)
        db = SessionLocal()
        try:
            unfreeze(db)
        finally:
            db.close()
        return

    if args.bootstrap:
        # D-10: bootstrap, then fall through into the normal sync path.
        engine = make_engine()
        SessionLocal = make_session_factory(engine)
        db = SessionLocal()
        try:
            imported = bootstrap(
                source_url,
                db,
                pubkey_bundle_path=args.pubkey_bundle,
                require_signature=args.require_signature,
            )
            logger.info("bootstrap_done records=%d", imported)
        finally:
            db.close()

    if args.push_only:
        engine = make_engine()
        SessionLocal = make_session_factory(engine)
        db = SessionLocal()
        try:
            stats = push_federated_outbox(source_url, db)
            logger.info(
                "federated_push_only_complete pushed=%d synced=%d conflict=%d failed=%d",
                stats["pushed"], stats["synced"], stats["conflict"], stats["failed"],
            )
        finally:
            db.close()
        return

    if args.once:
        engine = make_engine()
        SessionLocal = make_session_factory(engine)
        db = SessionLocal()
        try:
            total = sync_once(source_url, db)
            logger.info("sync_once_complete total=%d", total)
        finally:
            db.close()
    else:
        run_daemon(source_url, interval)


if __name__ == "__main__":
    main()
