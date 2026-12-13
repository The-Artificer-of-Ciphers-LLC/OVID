"""SQLAlchemy ORM models for OVID — all 9 core tables.

Tables:
  discs, releases, disc_releases, disc_titles, disc_tracks,
  disc_chapters, disc_sets, users, user_oauth_links, disc_edits

Schema follows tech-spec §3 with two additions from S02 research:
  - disc_sets table (R010) with release_id FK
  - user_oauth_links table (R005 OAuth-ready); users drops password_hash,
    adds display_name
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# global_seq — monotonic counter for sync feed sequence numbers (D023)
# ---------------------------------------------------------------------------
class GlobalSeq(Base):
    """Single-row table holding the current sync sequence counter.

    The CHECK constraint ``id = 1`` enforces exactly one row.  Consumers
    call :func:`app.sync.next_seq` which atomically increments
    ``current_seq`` via SELECT … FOR UPDATE (PostgreSQL) — on SQLite the
    FOR UPDATE clause is silently ignored but writes are serialized anyway.
    """

    __tablename__ = "global_seq"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    current_seq: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)

    __table_args__ = (
        CheckConstraint("id = 1", name="ck_global_seq_single_row"),
    )


# ---------------------------------------------------------------------------
# discs — one row per unique physical disc pressing
# ---------------------------------------------------------------------------
class Disc(Base):
    __tablename__ = "discs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    fingerprint: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False
    )
    format: Mapped[str] = mapped_column(String(10), nullable=False)
    region_code: Mapped[str | None] = mapped_column(String(10))
    upc: Mapped[str | None] = mapped_column(String(20))
    disc_label: Mapped[str | None] = mapped_column(String(100))
    disc_side: Mapped[int | None] = mapped_column(SmallInteger)
    aspect_ratio: Mapped[str | None] = mapped_column(String(16))
    disc_number: Mapped[int] = mapped_column(SmallInteger, default=1)
    total_discs: Mapped[int] = mapped_column(SmallInteger, default=1)
    edition_name: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(
        String(32), default="unverified"
    )
    submitted_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    verified_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    disc_set_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("disc_sets.id")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    seq_num: Mapped[int | None] = mapped_column(BigInteger, index=True)

    # relationships
    titles: Mapped[list["DiscTitle"]] = relationship(
        back_populates="disc", cascade="all, delete-orphan"
    )
    releases: Mapped[list["Release"]] = relationship(
        secondary="disc_releases", back_populates="discs"
    )
    edits: Mapped[list["DiscEdit"]] = relationship(back_populates="disc")
    votes: Mapped[list["DiscVote"]] = relationship(
        back_populates="disc", cascade="all, delete-orphan"
    )
    disc_set: Mapped["DiscSet | None"] = relationship(back_populates="discs")
    identity_aliases: Mapped[list["DiscIdentityAlias"]] = relationship(
        back_populates="disc",
        cascade="all, delete-orphan",
        order_by="DiscIdentityAlias.created_at, DiscIdentityAlias.id",
    )

    __table_args__ = (
        Index("idx_discs_fingerprint", "fingerprint"),
        Index("idx_discs_upc", "upc", postgresql_where="upc IS NOT NULL"),
        Index(
            "idx_discs_label",
            "disc_label",
            postgresql_where="disc_label IS NOT NULL",
        ),
        Index("idx_discs_status", "status"),
        UniqueConstraint("disc_set_id", "disc_number", name="uq_disc_set_disc_number"),
    )


# ---------------------------------------------------------------------------
# disc_identity_aliases — secondary Disc Identity strings for one disc pressing
# ---------------------------------------------------------------------------
class DiscIdentityAlias(Base):
    __tablename__ = "disc_identity_aliases"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    disc_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("discs.id"), nullable=False
    )
    fingerprint: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    disc: Mapped["Disc"] = relationship(back_populates="identity_aliases")

    __table_args__ = (
        Index("idx_disc_identity_aliases_fingerprint", "fingerprint"),
        Index("idx_disc_identity_aliases_disc_id", "disc_id"),
    )


# ---------------------------------------------------------------------------
# fingerprint_registry — cross-table fingerprint arbitration (WR-02, D-02)
# ---------------------------------------------------------------------------
class FingerprintRegistry(Base):
    """Write-only global registry of every fingerprint claimed by either
    ``discs.fingerprint`` or ``disc_identity_aliases.fingerprint``.

    A single global ``UNIQUE(fingerprint)`` column arbitrates the cross-table
    race between "new disc claims F" and "attach F as an alias of a
    different disc" (WR-02) — collapsing it into the same
    insert/IntegrityError/re-resolve convergence idiom already used for
    same-table alias races. This table is never read/queried by any lookup
    path; ``resolve_disc_identity()`` is completely unchanged.
    """

    __tablename__ = "fingerprint_registry"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    fingerprint: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False
    )
    disc_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("discs.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    __table_args__ = (
        Index("idx_fingerprint_registry_disc_id", "disc_id"),
    )


# ---------------------------------------------------------------------------
# releases — canonical movie / TV release
# ---------------------------------------------------------------------------
class Release(Base):
    __tablename__ = "releases"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    year: Mapped[int | None] = mapped_column(SmallInteger)
    content_type: Mapped[str] = mapped_column(String(20), nullable=False)
    tmdb_id: Mapped[int | None] = mapped_column(Integer)
    imdb_id: Mapped[str | None] = mapped_column(String(20))
    original_language: Mapped[str | None] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    seq_num: Mapped[int | None] = mapped_column(BigInteger, index=True)

    # relationships
    discs: Mapped[list["Disc"]] = relationship(
        secondary="disc_releases", back_populates="releases"
    )
    disc_sets: Mapped[list["DiscSet"]] = relationship(back_populates="release")

    __table_args__ = (
        Index(
            "idx_releases_tmdb",
            "tmdb_id",
            postgresql_where="tmdb_id IS NOT NULL",
        ),
        Index(
            "idx_releases_imdb",
            "imdb_id",
            postgresql_where="imdb_id IS NOT NULL",
        ),
    )


# ---------------------------------------------------------------------------
# disc_releases — join table: disc ↔ release (many-to-many)
# ---------------------------------------------------------------------------
class DiscRelease(Base):
    __tablename__ = "disc_releases"

    disc_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("discs.id", ondelete="CASCADE"),
        primary_key=True,
    )
    release_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("releases.id"),
        primary_key=True,
    )


# ---------------------------------------------------------------------------
# disc_titles — playback title / program on a disc
# ---------------------------------------------------------------------------
class DiscTitle(Base):
    __tablename__ = "disc_titles"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    disc_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("discs.id", ondelete="CASCADE"), nullable=False
    )
    title_index: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    title_type: Mapped[str | None] = mapped_column(String(30))
    duration_secs: Mapped[int | None] = mapped_column(Integer)
    chapter_count: Mapped[int | None] = mapped_column(SmallInteger)
    is_main_feature: Mapped[bool] = mapped_column(Boolean, default=False)
    display_name: Mapped[str | None] = mapped_column(String(200))
    sort_order: Mapped[int | None] = mapped_column(SmallInteger)
    season_number: Mapped[int | None] = mapped_column(SmallInteger)
    episode_number: Mapped[int | None] = mapped_column(SmallInteger)
    episode_end_number: Mapped[int | None] = mapped_column(SmallInteger)
    episode_name: Mapped[str | None] = mapped_column(String(200))
    tmdb_episode_id: Mapped[int | None] = mapped_column(Integer)

    # relationships
    disc: Mapped["Disc"] = relationship(back_populates="titles")
    tracks: Mapped[list["DiscTrack"]] = relationship(
        back_populates="disc_title", cascade="all, delete-orphan"
    )
    chapters: Mapped[list["DiscChapter"]] = relationship(
        back_populates="disc_title", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("disc_id", "title_index", name="uq_disc_titles_index"),
        Index("idx_disc_titles_disc", "disc_id"),
    )


# ---------------------------------------------------------------------------
# disc_tracks — audio / subtitle / video track on a disc title
# ---------------------------------------------------------------------------
class DiscTrack(Base):
    __tablename__ = "disc_tracks"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    disc_title_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("disc_titles.id", ondelete="CASCADE"),
        nullable=False,
    )
    track_type: Mapped[str] = mapped_column(String(10), nullable=False)
    track_index: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    language_code: Mapped[str | None] = mapped_column(String(10))
    codec: Mapped[str | None] = mapped_column(String(30))
    channels: Mapped[int | None] = mapped_column(SmallInteger)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    description: Mapped[str | None] = mapped_column(String(200))

    # relationships
    disc_title: Mapped["DiscTitle"] = relationship(back_populates="tracks")

    __table_args__ = (
        Index("idx_disc_tracks_title", "disc_title_id"),
    )


# ---------------------------------------------------------------------------
# disc_chapters — chapter metadata per title (Phase 3)
# ---------------------------------------------------------------------------
class DiscChapter(Base):
    __tablename__ = "disc_chapters"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    disc_title_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("disc_titles.id", ondelete="CASCADE"),
        nullable=False,
    )
    chapter_index: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    name: Mapped[str | None] = mapped_column(String(200))
    start_time_secs: Mapped[int | None] = mapped_column(Integer)

    # relationships
    disc_title: Mapped["DiscTitle"] = relationship(back_populates="chapters")

    __table_args__ = (
        UniqueConstraint("disc_title_id", "chapter_index", name="uq_disc_chapters_index"),
        Index("idx_disc_chapters_title", "disc_title_id"),
    )


# ---------------------------------------------------------------------------
# disc_sets — multi-disc grouping per R010
# ---------------------------------------------------------------------------
class DiscSet(Base):
    __tablename__ = "disc_sets"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    release_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("releases.id"), nullable=False
    )
    edition_name: Mapped[str | None] = mapped_column(String(200))
    total_discs: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    seq_num: Mapped[int | None] = mapped_column(BigInteger, index=True)

    # relationships
    release: Mapped["Release"] = relationship(back_populates="disc_sets")
    discs: Mapped[list["Disc"]] = relationship(back_populates="disc_set")

    __table_args__ = (
        Index("idx_disc_sets_release", "release_id"),
    )


# ---------------------------------------------------------------------------
# users — OAuth-ready (no password_hash per R005)
# ---------------------------------------------------------------------------
class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    username: Mapped[str] = mapped_column(
        String(128), unique=True, nullable=False
    )
    email: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False
    )
    display_name: Mapped[str | None] = mapped_column(String(100))
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    role: Mapped[str] = mapped_column(String(20), default="contributor")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    submission_count: Mapped[int] = mapped_column(Integer, default=0)
    verification_count: Mapped[int] = mapped_column(Integer, default=0)

    # relationships
    oauth_links: Mapped[list["UserOAuthLink"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


# ---------------------------------------------------------------------------
# user_oauth_links — OAuth provider links per R005
# ---------------------------------------------------------------------------
class UserOAuthLink(Base):
    __tablename__ = "user_oauth_links"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    provider_id: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    # relationships
    user: Mapped["User"] = relationship(back_populates="oauth_links")

    __table_args__ = (
        UniqueConstraint("provider", "provider_id", name="uq_oauth_provider_id"),
        Index("idx_user_oauth_links_user", "user_id"),
    )


# ---------------------------------------------------------------------------
# pending_account_links — server-side confirm-gated merge state (D-01)
# Replaces the nOAuth-vulnerable session-carried pending-link mechanism: the
# merge decision is a durable, single-use, TTL-bearing row keyed by
# existing_user_id, not "whatever account logs in next in this session".
# ---------------------------------------------------------------------------
class PendingAccountLink(Base):
    __tablename__ = "pending_account_links"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    existing_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    new_provider: Mapped[str] = mapped_column(String(30), nullable=False)
    new_provider_id: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    # TTL — callers set it explicitly (no default); single-use enforced by consumed_at
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    # NULL until the offer is consumed (single-use marker)
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        Index("idx_pending_account_links_existing_user", "existing_user_id"),
    )


# ---------------------------------------------------------------------------
# disc_edits — full edit history log
# ---------------------------------------------------------------------------
class DiscEdit(Base):
    __tablename__ = "disc_edits"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    disc_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("discs.id")
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    edit_type: Mapped[str | None] = mapped_column(String(30))
    field_changed: Mapped[str | None] = mapped_column(String(100))
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    edit_note: Mapped[str | None] = mapped_column(Text)
    # Salted, /24-truncated HMAC-SHA256 hex of the actor's client subnet (D-06).
    # Nullable → historical rows stay NULL → anti-Sybil IP signal fails open (D-07).
    ip_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    # relationships
    disc: Mapped["Disc | None"] = relationship(back_populates="edits")

    __table_args__ = (
        # Backs the Postgres-native confirmation cooldown COUNT (VERIFY-04/D-13):
        # filters DiscEdit by (user_id, edit_type="verify") over a created_at window.
        Index(
            "idx_disc_edits_user_type_created",
            "user_id",
            "edit_type",
            "created_at",
        ),
    )


# ---------------------------------------------------------------------------
# mastodon_oauth_clients — cache for dynamic client registration
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# sync_state — key/value store for mirror-mode sync bookkeeping
# ---------------------------------------------------------------------------
class SyncState(Base):
    """Key-value pairs used by the sync daemon to track state.

    Example rows:
      key='last_seq'  value='42'
      key='snapshot_etag' value='abc123'
    """

    __tablename__ = "sync_state"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(String(255), nullable=False)


class MastodonOAuthClient(Base):
    __tablename__ = "mastodon_oauth_clients"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    domain: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    client_id: Mapped[str] = mapped_column(String(255), nullable=False)
    client_secret: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )


# ---------------------------------------------------------------------------
# auth_codes — single-use short-lived OAuth exchange codes (SEC-01)
# ---------------------------------------------------------------------------
class AuthCode(Base):
    __tablename__ = "auth_codes"

    code_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )


class OAuthState(Base):
    __tablename__ = "oauth_states"

    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    web_redirect_uri: Mapped[str | None] = mapped_column(Text, nullable=True)
    link_to_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pending_link_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )


class StatsCounter(Base):
    __tablename__ = "stats_counters"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


# ---------------------------------------------------------------------------
# disc_votes — community consensus voting on disputed discs (ADR-0003)
# ---------------------------------------------------------------------------
class DiscVote(Base):
    __tablename__ = "disc_votes"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    disc_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("discs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    dispute_round: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    vote: Mapped[str] = mapped_column(String(16), nullable=False)
    weight: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    disc: Mapped["Disc"] = relationship(back_populates="votes")
    user: Mapped["User"] = relationship()

    __table_args__ = (
        UniqueConstraint(
            "disc_id",
            "user_id",
            "dispute_round",
            name="uq_disc_votes_disc_user_round",
        ),
    )


# ---------------------------------------------------------------------------
# federation_outbox — outbound submission queue for federated mode (ADR-0004)
# ---------------------------------------------------------------------------
class FederationOutbox(Base):
    __tablename__ = "federation_outbox"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    disc_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("discs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    fingerprint: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    source_node_id: Mapped[str] = mapped_column(String(80), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", index=True
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    upstream_status_code: Mapped[int | None] = mapped_column(
        SmallInteger, nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    disc: Mapped["Disc | None"] = relationship()


# ---------------------------------------------------------------------------
# sync_tombstones — Tier-2 cascading rejection tombstones
# ---------------------------------------------------------------------------
class SyncTombstone(Base):
    """Tombstone for rejected discs deleted on a Tier-1 mirror.

    Recorded when a mirror processes a ``status == "rejected"`` diff record so
    downstream Tier-2 mirrors cascading from it still receive the rejection
    even though the ``Disc`` row itself was hard-deleted.
    """

    __tablename__ = "sync_tombstones"

    fingerprint: Mapped[str] = mapped_column(String(255), primary_key=True)
    format: Mapped[str] = mapped_column(String(20), nullable=False, default="dvd")
    seq_num: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    rejected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
