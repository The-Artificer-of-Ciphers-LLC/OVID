"""Unit tests for ``scripts/purge_ip_hashes.py``."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.models import DiscEdit
from scripts.purge_ip_hashes import purge_expired_ip_hashes


def _make_edit(
    *,
    created_at: datetime,
    ip_hash: str | None,
    edit_note: str = "confirm",
) -> DiscEdit:
    return DiscEdit(
        id=uuid.uuid4(),
        disc_id=None,
        user_id=None,
        edit_type="verify",
        field_changed="status",
        old_value="unverified",
        new_value="verified",
        edit_note=edit_note,
        ip_hash=ip_hash,
        created_at=created_at,
    )


def test_purge_expired_ip_hashes_clears_only_expired_rows(db_session):
    now = datetime(2026, 12, 12, 12, 0, 0, tzinfo=timezone.utc)
    expired = _make_edit(
        created_at=now - timedelta(days=91),
        ip_hash="a" * 64,
        edit_note="old-with-hash",
    )
    boundary = _make_edit(
        created_at=now - timedelta(days=89),
        ip_hash="b" * 64,
        edit_note="recent-with-hash",
    )
    already_null = _make_edit(
        created_at=now - timedelta(days=120),
        ip_hash=None,
        edit_note="old-no-hash",
    )
    db_session.add_all([expired, boundary, already_null])
    db_session.commit()

    purged = purge_expired_ip_hashes(db_session, retention_days=90, now=now)
    assert purged == 1

    db_session.expire_all()
    refreshed_expired = db_session.get(DiscEdit, expired.id)
    refreshed_boundary = db_session.get(DiscEdit, boundary.id)
    refreshed_null = db_session.get(DiscEdit, already_null.id)

    assert refreshed_expired is not None
    assert refreshed_expired.ip_hash is None
    assert refreshed_expired.edit_note == "old-with-hash"

    assert refreshed_boundary is not None
    assert refreshed_boundary.ip_hash == "b" * 64

    assert refreshed_null is not None
    assert refreshed_null.ip_hash is None


def test_purge_expired_ip_hashes_dry_run_does_not_mutate(db_session):
    now = datetime(2026, 12, 12, 12, 0, 0, tzinfo=timezone.utc)
    expired = _make_edit(
        created_at=now - timedelta(days=95),
        ip_hash="c" * 64,
    )
    db_session.add(expired)
    db_session.commit()

    would_purge = purge_expired_ip_hashes(
        db_session, retention_days=90, now=now, dry_run=True
    )
    assert would_purge == 1

    db_session.expire_all()
    refreshed = db_session.get(DiscEdit, expired.id)
    assert refreshed is not None
    assert refreshed.ip_hash == "c" * 64


def test_purge_expired_ip_hashes_custom_retention_and_validation(db_session):
    now = datetime(2026, 12, 12, 12, 0, 0, tzinfo=timezone.utc)
    row_10d = _make_edit(created_at=now - timedelta(days=10), ip_hash="d" * 64)
    row_5d = _make_edit(created_at=now - timedelta(days=5), ip_hash="e" * 64)
    db_session.add_all([row_10d, row_5d])
    db_session.commit()

    purged = purge_expired_ip_hashes(db_session, retention_days=7, now=now)
    assert purged == 1

    db_session.expire_all()
    assert db_session.get(DiscEdit, row_10d.id).ip_hash is None
    assert db_session.get(DiscEdit, row_5d.id).ip_hash == "e" * 64

    with pytest.raises(ValueError, match="retention_days"):
        purge_expired_ip_hashes(db_session, retention_days=0, now=now)
