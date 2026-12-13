"""Tests for the sync daemon (api/scripts/sync.py).

Uses the existing SQLite conftest fixtures (db_session, _reset_tables).
The sync module is imported via sys.path manipulation since api/scripts/
is not a proper Python package.
"""

import logging
import sys
import time
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest

# Make scripts/ importable
_scripts_dir = str(Path(__file__).parent.parent / "scripts")
if _scripts_dir not in sys.path:
    sys.path.insert(0, _scripts_dir)

import sync as sync_daemon  # noqa: E402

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


# ---------------------------------------------------------------------------
# Helpers — build diff record dicts matching the canonical API shape
# ---------------------------------------------------------------------------

def _make_diff_record(
    fingerprint: str = "bluray-TEST001-main",
    seq_num: int = 1,
    *,
    format: str = "Blu-ray",
    status: str = "verified",
    region_code: str | None = "A",
    upc: str | None = "012345678901",
    disc_label: str | None = "TEST_DISC",
    edition_name: str | None = None,
    disc_number: int = 1,
    total_discs: int = 1,
    release: dict | None = None,
    titles: list | None = None,
) -> dict:
    if release is None:
        release = {
            "title": "Test Movie",
            "year": 2024,
            "content_type": "movie",
            "tmdb_id": 99999,
            "imdb_id": "tt9999999",
            "original_language": "en",
        }
    if titles is None:
        titles = [
            {
                "title_index": 0,
                "is_main_feature": True,
                "title_type": "main_feature",
                "display_name": "Test Movie",
                "duration_secs": 7200,
                "chapter_count": 20,
                "tracks": [
                    {
                        "index": 0,
                        "track_type": "audio",
                        "language": "en",
                        "codec": "truehd",
                        "channels": 8,
                        "is_default": True,
                    },
                    {
                        "index": 0,
                        "track_type": "subtitle",
                        "language": "en",
                        "codec": "pgs",
                        "channels": None,
                        "is_default": False,
                    },
                ],
            }
        ]
    return {
        "type": "disc",
        "seq_num": seq_num,
        "fingerprint": fingerprint,
        "format": format,
        "status": status,
        "region_code": region_code,
        "upc": upc,
        "disc_label": disc_label,
        "edition_name": edition_name,
        "disc_number": disc_number,
        "total_discs": total_discs,
        "release": release,
        "titles": titles,
    }


# ---------------------------------------------------------------------------
# sync_state tests
# ---------------------------------------------------------------------------

class TestGetLastSeq:
    def test_empty_returns_zero(self, db_session):
        """Empty sync_state table returns 0."""
        assert sync_daemon.get_last_seq(db_session) == 0

    def test_set_and_get(self, db_session):
        """set_last_seq then get_last_seq round-trips the value."""
        sync_daemon.set_last_seq(db_session, 42)
        db_session.commit()
        assert sync_daemon.get_last_seq(db_session) == 42

    def test_set_idempotent(self, db_session):
        """Repeated set_last_seq overwrites without duplicating rows."""
        sync_daemon.set_last_seq(db_session, 10)
        db_session.commit()
        sync_daemon.set_last_seq(db_session, 20)
        db_session.commit()
        assert sync_daemon.get_last_seq(db_session) == 20
        count = db_session.query(SyncState).filter_by(key="last_seq").count()
        assert count == 1


# ---------------------------------------------------------------------------
# apply_diff tests
# ---------------------------------------------------------------------------

class TestApplyDiff:
    def test_creates_disc(self, db_session):
        """A single diff record creates Disc + DiscTitle + DiscTrack + Release."""
        record = _make_diff_record()
        count = sync_daemon.apply_diff(db_session, [record])
        db_session.commit()

        assert count == 1
        disc = db_session.query(Disc).filter_by(fingerprint="bluray-TEST001-main").one()
        assert disc.format == "Blu-ray"
        assert disc.status == "verified"
        assert disc.seq_num == 1

        # Release created and linked
        releases = disc.releases
        assert len(releases) == 1
        assert releases[0].title == "Test Movie"
        assert releases[0].tmdb_id == 99999

        # Title + tracks
        titles = db_session.query(DiscTitle).filter_by(disc_id=disc.id).all()
        assert len(titles) == 1
        assert titles[0].is_main_feature is True

        tracks = db_session.query(DiscTrack).filter_by(disc_title_id=titles[0].id).all()
        assert len(tracks) == 2

    def test_upserts_disc(self, db_session):
        """Same fingerprint applied twice updates scalar fields, doesn't duplicate titles."""
        record1 = _make_diff_record(seq_num=1, status="unverified")
        sync_daemon.apply_diff(db_session, [record1])
        db_session.commit()

        record2 = _make_diff_record(seq_num=2, status="verified")
        sync_daemon.apply_diff(db_session, [record2])
        db_session.commit()

        discs = db_session.query(Disc).filter_by(fingerprint="bluray-TEST001-main").all()
        assert len(discs) == 1
        assert discs[0].status == "verified"
        assert discs[0].seq_num == 2

        # Titles should not be duplicated
        titles = db_session.query(DiscTitle).filter_by(disc_id=discs[0].id).all()
        assert len(titles) == 1

    def test_copies_seq_num(self, db_session):
        """seq_num in DB matches seq_num from diff record verbatim."""
        record = _make_diff_record(seq_num=777)
        sync_daemon.apply_diff(db_session, [record])
        db_session.commit()

        disc = db_session.query(Disc).filter_by(fingerprint="bluray-TEST001-main").one()
        assert disc.seq_num == 777


# ---------------------------------------------------------------------------
# Chapter wholesale-replace tests (WR-02 / D-17)
# ---------------------------------------------------------------------------

def _chapter(index: int, name: str, start: int) -> dict:
    """Build a SyncChapterRecord-shaped chapter dict."""
    return {"chapter_index": index, "name": name, "start_time_secs": start}


def _title_with_chapters(chapters: list[dict], title_index: int = 0) -> dict:
    """Build a title dict carrying a nested chapters list."""
    return {
        "title_index": title_index,
        "is_main_feature": title_index == 0,
        "title_type": "main_feature" if title_index == 0 else "bonus",
        "display_name": "Test Movie" if title_index == 0 else "Bonus",
        "duration_secs": 7200,
        "chapter_count": len(chapters),
        "tracks": [],
        "chapters": chapters,
    }


class TestChapterWholesaleReplace:
    """D-17: chapters are wholesale-replaced with their title (WR-02 closure).

    The SQLite test engine never enables PRAGMA foreign_keys (conftest only
    sets WAL), so the zero-orphan assertions here prove the *explicit*
    delete-by-title in _replace_titles, not a DB-level cascade (Pitfall 3).
    """

    def test_chapters_inserted_verbatim(self, db_session):
        """Nested chapters insert with chapter_index, name, start_time_secs verbatim."""
        record = _make_diff_record(titles=[_title_with_chapters([
            _chapter(0, "Opening", 0),
            _chapter(1, "The Rabbit Hole", 180),
            _chapter(2, "Red Pill", 420),
        ])])
        assert sync_daemon.apply_diff(db_session, [record]) == 1
        db_session.commit()

        disc = db_session.query(Disc).filter_by(fingerprint="bluray-TEST001-main").one()
        title = db_session.query(DiscTitle).filter_by(disc_id=disc.id).one()
        chapters = (
            db_session.query(DiscChapter)
            .filter_by(disc_title_id=title.id)
            .order_by(DiscChapter.chapter_index)
            .all()
        )
        assert [(c.chapter_index, c.name, c.start_time_secs) for c in chapters] == [
            (0, "Opening", 0),
            (1, "The Rabbit Hole", 180),
            (2, "Red Pill", 420),
        ]

    def test_removed_chapters_and_titles_leave_no_orphans(self, db_session):
        """A follow-up with fewer chapters AND a dropped title leaves ZERO orphan rows."""
        record1 = _make_diff_record(seq_num=1, titles=[
            _title_with_chapters([
                _chapter(0, "A", 0), _chapter(1, "B", 60), _chapter(2, "C", 120),
            ]),
            _title_with_chapters([_chapter(0, "X", 0), _chapter(1, "Y", 30)], title_index=1),
        ])
        sync_daemon.apply_diff(db_session, [record1])
        db_session.commit()
        assert db_session.query(DiscChapter).count() == 5

        record2 = _make_diff_record(seq_num=2, titles=[
            _title_with_chapters([_chapter(0, "A", 0)]),
        ])
        assert sync_daemon.apply_diff(db_session, [record2]) == 1
        db_session.commit()

        disc = db_session.query(Disc).filter_by(fingerprint="bluray-TEST001-main").one()
        titles = db_session.query(DiscTitle).filter_by(disc_id=disc.id).all()
        assert len(titles) == 1
        live = db_session.query(DiscChapter).filter_by(disc_title_id=titles[0].id).all()
        assert [c.name for c in live] == ["A"]
        # No orphaned disc_chapters rows anywhere — the removed title's old
        # chapters (and the dropped title's) are gone, not dangling.
        assert db_session.query(DiscChapter).count() == 1

    def test_title_without_chapters_key_yields_no_chapters(self, db_session):
        """A title with no `chapters` key inserts no chapter rows and does not crash."""
        record = _make_diff_record()  # default helper titles carry no chapters key
        assert sync_daemon.apply_diff(db_session, [record]) == 1
        db_session.commit()
        assert db_session.query(DiscChapter).count() == 0

    def test_idempotent_second_apply(self, db_session):
        """Re-applying the same record yields identical title/chapter counts."""
        chapters = [_chapter(i, f"C{i}", i * 60) for i in range(5)]
        record = _make_diff_record(titles=[_title_with_chapters(chapters)])
        sync_daemon.apply_diff(db_session, [record])
        db_session.commit()
        assert db_session.query(DiscChapter).count() == 5
        assert db_session.query(DiscTitle).count() == 1

        assert sync_daemon.apply_diff(db_session, [record]) == 1
        db_session.commit()
        assert db_session.query(DiscChapter).count() == 5
        assert db_session.query(DiscTitle).count() == 1


# ---------------------------------------------------------------------------
# disc_set propagation tests (owner decision 1 / SYNC-06 mirror side)
# ---------------------------------------------------------------------------

def _set_payload(set_id: str, edition_name: str = "Collector Set", total_discs: int = 3) -> dict:
    """Build a SyncDiscSetRecord-shaped nested object."""
    return {"id": set_id, "edition_name": edition_name, "total_discs": total_discs}


class TestDiscSetApply:
    """Nested disc_set upserts by canonical UUID with FK-safe ordering."""

    def test_disc_set_nested_creates_set_with_canonical_id(self, db_session):
        """Nested {id, edition_name, total_discs} materializes the set verbatim."""
        set_id = str(uuid.uuid4())
        record = _make_diff_record()
        record["disc_set"] = _set_payload(set_id)
        assert sync_daemon.apply_diff(db_session, [record]) == 1
        db_session.commit()

        disc_set = db_session.query(DiscSet).one()
        assert str(disc_set.id) == set_id
        assert disc_set.edition_name == "Collector Set"
        assert disc_set.total_discs == 3

        disc = db_session.query(Disc).filter_by(fingerprint="bluray-TEST001-main").one()
        assert str(disc.disc_set_id) == set_id

    def test_disc_set_upsert_updates_not_duplicates(self, db_session):
        """Same set id with a changed edition_name UPDATES the existing row."""
        set_id = str(uuid.uuid4())
        record1 = _make_diff_record(seq_num=1)
        record1["disc_set"] = _set_payload(set_id, edition_name="v1")
        sync_daemon.apply_diff(db_session, [record1])
        db_session.commit()

        record2 = _make_diff_record(seq_num=2)
        record2["disc_set"] = _set_payload(set_id, edition_name="v2", total_discs=4)
        assert sync_daemon.apply_diff(db_session, [record2]) == 1
        db_session.commit()

        sets = db_session.query(DiscSet).all()
        assert len(sets) == 1
        assert str(sets[0].id) == set_id
        assert sets[0].edition_name == "v2"
        assert sets[0].total_discs == 4

    def test_disc_set_bare_id_without_payload_warns(self, db_session, caplog):
        """Bare disc_set_id (older canonical): membership un-set, warning, no FK error."""
        record = _make_diff_record()
        record["disc_set_id"] = str(uuid.uuid4())  # no nested "disc_set" object
        with caplog.at_level(logging.WARNING, logger="ovid.sync"):
            assert sync_daemon.apply_diff(db_session, [record]) == 1
        db_session.commit()

        disc = db_session.query(Disc).filter_by(fingerprint="bluray-TEST001-main").one()
        assert disc.disc_set_id is None
        assert db_session.query(DiscSet).count() == 0
        assert any(
            "sync_disc_set_missing_payload" in r.getMessage() for r in caplog.records
        )

    def test_disc_set_invalid_id_rejected_pre_sql(self, db_session, caplog):
        """Unparseable canonical id: logged and skipped, batch never crashes."""
        record = _make_diff_record()
        record["disc_set"] = _set_payload("not-a-uuid")
        with caplog.at_level(logging.WARNING, logger="ovid.sync"):
            assert sync_daemon.apply_diff(db_session, [record]) == 1
        db_session.commit()

        assert db_session.query(DiscSet).count() == 0
        disc = db_session.query(Disc).filter_by(fingerprint="bluray-TEST001-main").one()
        assert disc.disc_set_id is None
        assert any("sync_disc_set_invalid" in r.getMessage() for r in caplog.records)

    def test_disc_set_resolved_before_disc_upsert(self, db_session, monkeypatch):
        """FK order holds: the set row is resolved before the disc row is written."""
        order: list[str] = []
        real_set = sync_daemon._find_or_create_disc_set
        real_disc = sync_daemon._upsert_disc

        def spy_set(*args, **kwargs):
            order.append("set")
            return real_set(*args, **kwargs)

        def spy_disc(*args, **kwargs):
            order.append("disc")
            return real_disc(*args, **kwargs)

        monkeypatch.setattr(sync_daemon, "_find_or_create_disc_set", spy_set)
        monkeypatch.setattr(sync_daemon, "_upsert_disc", spy_disc)

        record = _make_diff_record()
        record["disc_set"] = _set_payload(str(uuid.uuid4()))
        assert sync_daemon.apply_diff(db_session, [record]) == 1
        db_session.commit()

        assert order == ["set", "disc"]


# ---------------------------------------------------------------------------
# sync_once tests
# ---------------------------------------------------------------------------

def _mock_response(json_data, status_code=200):
    """Build a mock httpx.Response."""
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status_code
    resp.json.return_value = json_data
    resp.raise_for_status = MagicMock()
    return resp


class TestSyncOnce:
    def test_up_to_date(self, db_session):
        """When head_seq == last_seq, no diff call is made, returns 0."""
        # Seed last_seq=5
        sync_daemon.set_last_seq(db_session, 5)
        db_session.commit()

        mock_client = MagicMock(spec=httpx.Client)
        mock_client.get.return_value = _mock_response({"seq": 5, "timestamp": "2025-01-01T00:00:00Z"})

        result = sync_daemon.sync_once("http://fake", db_session, client=mock_client)

        assert result == 0
        # Only head was called, no diff call
        mock_client.get.assert_called_once_with("http://fake/v1/sync/head")

    def test_applies_records(self, db_session):
        """Mocked head returns seq=5, diff returns 2 records; after sync, 2 discs in DB and last_seq=5."""
        mock_client = MagicMock(spec=httpx.Client)

        head_resp = _mock_response({"seq": 5, "timestamp": "2025-01-01T00:00:00Z"})
        diff_resp = _mock_response({
            "records": [
                _make_diff_record("fp-001", seq_num=4),
                _make_diff_record("fp-002", seq_num=5),
            ],
            "next_since": 5,
            "has_more": False,
        })

        mock_client.get.side_effect = [head_resp, diff_resp]

        result = sync_daemon.sync_once("http://fake", db_session, client=mock_client)

        assert result == 2
        assert db_session.query(Disc).count() == 2
        assert sync_daemon.get_last_seq(db_session) == 5

    def test_paginates(self, db_session):
        """First diff page has_more=True, second has_more=False; both pages applied."""
        mock_client = MagicMock(spec=httpx.Client)

        head_resp = _mock_response({"seq": 10, "timestamp": "2025-01-01T00:00:00Z"})
        page1_resp = _mock_response({
            "records": [_make_diff_record("fp-001", seq_num=5)],
            "next_since": 5,
            "has_more": True,
        })
        page2_resp = _mock_response({
            "records": [_make_diff_record("fp-002", seq_num=10)],
            "next_since": 10,
            "has_more": False,
        })

        mock_client.get.side_effect = [head_resp, page1_resp, page2_resp]

        result = sync_daemon.sync_once("http://fake", db_session, client=mock_client)

        assert result == 2
        assert db_session.query(Disc).count() == 2
        assert sync_daemon.get_last_seq(db_session) == 10

        # Verify 3 calls: head + 2 diff pages
        assert mock_client.get.call_count == 3

    def test_network_error_propagates(self, db_session):
        """httpx.HTTPError raised on head call propagates (caller handles backoff)."""
        mock_client = MagicMock(spec=httpx.Client)
        mock_client.get.side_effect = httpx.ConnectError("connection refused")

        with pytest.raises(httpx.HTTPError):
            sync_daemon.sync_once("http://fake", db_session, client=mock_client)


# ---------------------------------------------------------------------------
# Monotonic-seq guard tests (D-15 / SYNC-04)
# ---------------------------------------------------------------------------

class TestOutOfOrderGuard:
    """Out-of-order records are DROPPED with a warning; the batch never aborts."""

    def test_out_of_order_record_dropped(self, db_session, caplog):
        """seq 5 after seq 7 (last_synced_seq 4): drop+warn, rest applied, no abort."""
        sync_daemon.set_last_seq(db_session, 4)
        db_session.commit()

        mock_client = MagicMock(spec=httpx.Client)
        head_resp = _mock_response({"seq": 8, "timestamp": "2025-01-01T00:00:00Z"})
        diff_resp = _mock_response({
            "records": [
                _make_diff_record("fp-new", seq_num=7),
                _make_diff_record("fp-stale", seq_num=5),  # out of order
                _make_diff_record("fp-later", seq_num=8),  # proves batch continued
            ],
            "next_since": 8,
            "has_more": False,
        })
        mock_client.get.side_effect = [head_resp, diff_resp]

        with caplog.at_level(logging.WARNING, logger="ovid.sync"):
            result = sync_daemon.sync_once("http://fake", db_session, client=mock_client)

        # The batch finished: both good records applied, the stale one dropped —
        # a guard that aborted the batch would leave fp-later unapplied.
        assert result == 2
        assert db_session.query(Disc).filter_by(fingerprint="fp-new").one()
        assert db_session.query(Disc).filter_by(fingerprint="fp-later").one()
        assert db_session.query(Disc).filter_by(fingerprint="fp-stale").first() is None

        # Warning names the dropped record's seq (D-15).
        assert any(
            "sync_out_of_order" in r.getMessage() and "seq=5" in r.getMessage()
            for r in caplog.records
        )

        # Per-page set_last_seq(next_since) is UNCHANGED (Pitfall 8): the cursor
        # advances normally so the next cycle re-pulls from last_synced_seq.
        assert sync_daemon.get_last_seq(db_session) == 8

    def test_duplicate_seq_dropped(self, db_session, caplog):
        """A record with seq_num == the last accepted in the batch drops the same way."""
        mock_client = MagicMock(spec=httpx.Client)
        head_resp = _mock_response({"seq": 6, "timestamp": "2025-01-01T00:00:00Z"})
        diff_resp = _mock_response({
            "records": [
                _make_diff_record("fp-a", seq_num=6),
                _make_diff_record("fp-b", seq_num=6),  # duplicate seq
            ],
            "next_since": 6,
            "has_more": False,
        })
        mock_client.get.side_effect = [head_resp, diff_resp]

        with caplog.at_level(logging.WARNING, logger="ovid.sync"):
            result = sync_daemon.sync_once("http://fake", db_session, client=mock_client)

        assert result == 1
        assert db_session.query(Disc).filter_by(fingerprint="fp-a").one()
        assert db_session.query(Disc).filter_by(fingerprint="fp-b").first() is None
        assert any("sync_out_of_order" in r.getMessage() for r in caplog.records)
        assert sync_daemon.get_last_seq(db_session) == 6


# ---------------------------------------------------------------------------
# protocol_version refusal tests (D-21)
# ---------------------------------------------------------------------------

class TestProtocolVersion:
    """A head advertising an unsupported protocol_version refuses the feed."""

    def test_head_protocol_mismatch(self, db_session):
        """protocol_version 2 aborts the cycle with an error naming both versions."""
        mock_client = MagicMock(spec=httpx.Client)
        head_resp = _mock_response({
            "seq": 5,
            "timestamp": "2025-01-01T00:00:00Z",
            "protocol_version": 2,
        })
        mock_client.get.return_value = head_resp

        with pytest.raises(ValueError) as excinfo:
            sync_daemon.sync_once("http://fake", db_session, client=mock_client)

        message = str(excinfo.value)
        assert "2" in message  # advertised
        assert "1" in message  # supported
        # The refusal happens before any diff request.
        mock_client.get.assert_called_once_with("http://fake/v1/sync/head")

    def test_head_without_protocol_version_proceeds(self, db_session):
        """Older canonical head WITHOUT the field is treated as compatible."""
        mock_client = MagicMock(spec=httpx.Client)
        head_resp = _mock_response({"seq": 5, "timestamp": "2025-01-01T00:00:00Z"})
        diff_resp = _mock_response({
            "records": [_make_diff_record("fp-001", seq_num=5)],
            "next_since": 5,
            "has_more": False,
        })
        mock_client.get.side_effect = [head_resp, diff_resp]

        assert sync_daemon.sync_once("http://fake", db_session, client=mock_client) == 1
        assert db_session.query(Disc).count() == 1


# ---------------------------------------------------------------------------
# Rejected-disc local-delete tests (D-03 / Pitfall 4)
# ---------------------------------------------------------------------------

class TestRejectedDiscDelete:
    """status == 'rejected' deletes the local disc instead of upserting."""

    def test_rejected_disc_deleted(self, db_session, caplog):
        """Rejected record removes the disc AND cascaded titles/tracks/chapters."""
        seed = _make_diff_record(
            seq_num=3,
            titles=[_title_with_chapters([_chapter(0, "A", 0)], title_index=0)],
        )
        sync_daemon.apply_diff(db_session, [seed])
        db_session.commit()
        assert db_session.query(Disc).count() == 1
        assert db_session.query(DiscChapter).count() == 1

        rejected = _make_diff_record(seq_num=4, status="rejected")
        with caplog.at_level(logging.INFO, logger="ovid.sync"):
            assert sync_daemon.apply_diff(db_session, [rejected]) == 1
        db_session.commit()

        assert db_session.query(Disc).filter_by(fingerprint="bluray-TEST001-main").first() is None
        assert db_session.query(DiscTitle).count() == 0
        assert db_session.query(DiscTrack).count() == 0
        assert db_session.query(DiscChapter).count() == 0
        assert any("sync_rejected_deleted" in r.getMessage() for r in caplog.records)

    def test_rejected_disc_delete_idempotent(self, db_session):
        """Applying the rejected record again is a no-op (never resurrects)."""
        seed = _make_diff_record(seq_num=3)
        sync_daemon.apply_diff(db_session, [seed])
        db_session.commit()

        rejected = _make_diff_record(seq_num=4, status="rejected")
        assert sync_daemon.apply_diff(db_session, [rejected]) == 1
        db_session.commit()
        assert sync_daemon.apply_diff(db_session, [rejected]) == 1
        db_session.commit()
        assert db_session.query(Disc).count() == 0

    def test_rejected_record_does_not_create_disc(self, db_session):
        """A rejected record for an unknown fingerprint creates nothing."""
        rejected = _make_diff_record(fingerprint="fp-never", seq_num=9, status="rejected")
        assert sync_daemon.apply_diff(db_session, [rejected]) == 1
        db_session.commit()
        assert db_session.query(Disc).filter_by(fingerprint="fp-never").first() is None


# ---------------------------------------------------------------------------
# install-uuid User-Agent tests (D-23)
# ---------------------------------------------------------------------------

class TestInstallUuidAndUserAgent:
    def test_install_uuid_stable(self, db_session):
        """First call creates the sync_state row; a second call returns the
        identical value (identity survives session/container rebuilds)."""
        first = sync_daemon.get_install_uuid(db_session)
        uuid.UUID(first)  # parses as a real UUID
        row = db_session.query(SyncState).filter_by(key="install_uuid").first()
        assert row is not None and row.value == first

        second = sync_daemon.get_install_uuid(db_session)
        assert second == first
        assert db_session.query(SyncState).filter_by(key="install_uuid").count() == 1

    def test_user_agent_format(self, db_session):
        """The daemon's httpx client carries the D-23 UA convention."""
        import re

        client = sync_daemon._sync_client(db_session)
        try:
            ua = client.headers["user-agent"]
        finally:
            client.close()
        m = re.fullmatch(
            r"ovid-sync-daemon/(\d+\.\d+\.\d+) \(mirror; ([0-9a-f-]{36})\)", ua
        )
        assert m is not None, f"unexpected User-Agent: {ua!r}"
        assert m.group(1) == sync_daemon.__version__
        # The uuid half is the persisted install identity
        assert m.group(2) == sync_daemon.get_install_uuid(db_session)


# ---------------------------------------------------------------------------
# Dead-man ping tests (D-22 / T-04-14)
# ---------------------------------------------------------------------------

class TestDeadManPings:
    def test_success_ping_after_cycle(self, monkeypatch):
        """A successful daemon cycle pings HEALTHCHECK_SYNC_PING_URL."""
        calls = []
        monkeypatch.setenv("HEALTHCHECK_SYNC_PING_URL", "https://hc.test/ping/abc123")
        monkeypatch.delenv("HEALTHCHECK_SYNC_FAIL_URL", raising=False)

        def fake_sync_once(source_url, db, client=None):
            calls.append("sync")
            sync_daemon._shutdown_requested = True  # exit after one cycle
            return 0

        monkeypatch.setattr(sync_daemon, "sync_once", fake_sync_once)
        monkeypatch.setattr(
            sync_daemon.httpx, "get", lambda url, **kw: calls.append(url)
        )
        monkeypatch.setattr(time, "sleep", lambda s: None)

        sync_daemon.run_daemon("http://fake", 60)

        assert calls == ["sync", "https://hc.test/ping/abc123"]

    def test_ping_error_never_raises(self, monkeypatch, caplog):
        """A raising ping transport is logged by env NAME only — never the
        URL (T-04-14) — and never propagates."""
        monkeypatch.setenv(
            "HEALTHCHECK_SYNC_FAIL_URL", "https://hc.test/ping/secret-bearer-token"
        )

        def boom(url, **kw):
            raise httpx.ConnectError("dns failed")

        monkeypatch.setattr(sync_daemon.httpx, "get", boom)

        with caplog.at_level(logging.WARNING, logger="ovid.sync"):
            sync_daemon._ping("HEALTHCHECK_SYNC_FAIL_URL", suffix="/fail")  # no raise

        messages = [r.getMessage() for r in caplog.records]
        assert any(
            "sync_ping_failed" in m and "HEALTHCHECK_SYNC_FAIL_URL" in m
            for m in messages
        )
        assert not any("secret-bearer-token" in m for m in messages)

    def test_ping_unset_skipped(self, monkeypatch):
        """Unset env var = no network call at all (dev default)."""
        monkeypatch.delenv("HEALTHCHECK_SYNC_PING_URL", raising=False)
        get = MagicMock()
        monkeypatch.setattr(sync_daemon.httpx, "get", get)
        sync_daemon._ping("HEALTHCHECK_SYNC_PING_URL")
        get.assert_not_called()


# ---------------------------------------------------------------------------
# Exponential-backoff regression tests (SYNC-05 — proves the shipped loop)
# ---------------------------------------------------------------------------

class TestBackoffRegression:
    def test_backoff_doubles_to_cap_and_resets(self, monkeypatch):
        """Consecutive httpx.HTTPError cycles sleep 1, 2, 4 ... 30, 30 min;
        success resets the sleep to the configured interval (SYNC-05)."""
        ticks = []
        monkeypatch.delenv("HEALTHCHECK_SYNC_PING_URL", raising=False)
        monkeypatch.delenv("HEALTHCHECK_SYNC_FAIL_URL", raising=False)
        monkeypatch.setattr(time, "sleep", lambda s: ticks.append(s))

        state = {"n": 0}

        def failing_sync_once(source_url, db, client=None):
            state["n"] += 1
            ticks.append("cycle")  # separator between sleep blocks
            if state["n"] <= 7:
                raise httpx.ConnectError(f"down-{state['n']}")
            if state["n"] == 9:
                sync_daemon._shutdown_requested = True
            return 0

        monkeypatch.setattr(sync_daemon, "sync_once", failing_sync_once)

        sync_daemon.run_daemon("http://fake", interval_minutes=60)

        # Group the 1-second signal-loop ticks into per-cycle blocks.
        blocks: list[int] = []
        for t in ticks:
            if t == "cycle":
                blocks.append(0)
            else:
                blocks[-1] += 1
        # 7 failures: 1,2,4,8,16,30,30 minutes; then success: 60-minute
        # interval; the 9th (shutdown) cycle breaks out before sleeping.
        assert blocks == [60, 120, 240, 480, 960, 1800, 1800, 3600, 0]


# ---------------------------------------------------------------------------
# Row-count parity + drift-freeze tests (D-18 / D-19 / T-04-15)
# ---------------------------------------------------------------------------

def _head_client(seq: int, counts: dict | None) -> MagicMock:
    """Mock client whose /head GET serves *seq* + optional *counts*."""
    payload = {"seq": seq, "timestamp": "2025-01-01T00:00:00Z"}
    if counts is not None:
        payload["counts"] = counts
    client = MagicMock(spec=httpx.Client)
    client.get.side_effect = lambda url, **kw: _mock_response(dict(payload))
    return client


def _seed_one_disc(db_session):
    """One disc with one title (no chapters) at seq 1, cursor at 5."""
    sync_daemon.apply_diff(db_session, [_make_diff_record(seq_num=1)])
    sync_daemon.set_last_seq(db_session, 5)
    db_session.commit()


class TestParityFreeze:
    def test_parity_ok_when_caught_up(self, db_session):
        """head.counts equal to local counts RESETS the streak counter."""
        db_session.add(SyncState(key="parity_mismatch_streak", value="2"))
        sync_daemon.set_last_seq(db_session, 5)
        db_session.commit()

        client = _head_client(5, {"discs": 0, "titles": 0, "chapters": 0})
        assert sync_daemon.sync_once("http://fake", db_session, client=client) == 0

        row = db_session.query(SyncState).filter_by(key="parity_mismatch_streak").first()
        assert row is not None and row.value == "0"
        assert db_session.query(SyncState).filter_by(key="frozen_reason").first() is None

    def test_parity_mismatch_defers_then_freezes(self, db_session, monkeypatch, caplog):
        """Cycles 1-2 only log + increment; the THIRD (K=3) sets frozen_reason
        (<=255 chars) and fires the fail ping.  Off-by-one freezes surface
        HERE: cycle-2 freezing, or never freezing, both fail this test."""
        _seed_one_disc(db_session)  # local: 1 disc / 1 title / 0 chapters
        monkeypatch.setenv("HEALTHCHECK_SYNC_FAIL_URL", "https://hc.test/ping/xyz")
        pings = []
        monkeypatch.setattr(sync_daemon.httpx, "get", lambda url, **kw: pings.append(url))

        client = _head_client(5, {"discs": 2, "titles": 1, "chapters": 0})

        def streak():
            row = db_session.query(SyncState).filter_by(key="parity_mismatch_streak").first()
            return row.value if row else None

        def frozen():
            row = db_session.query(SyncState).filter_by(key="frozen_reason").first()
            return row.value if row else None

        with caplog.at_level(logging.WARNING, logger="ovid.sync"):
            # Cycle 1 — mismatch logged + counted, deferred (in-flight tolerance)
            sync_daemon.sync_once("http://fake", db_session, client=client)
            assert streak() == "1" and frozen() is None and pings == []
            assert any("sync_parity_mismatch" in r.getMessage() for r in caplog.records)

            # Cycle 2 — still deferring (K=3, not K=2)
            sync_daemon.sync_once("http://fake", db_session, client=client)
            assert streak() == "2" and frozen() is None and pings == []

            # Cycle 3 — freeze: reason persisted, fail ping fired
            sync_daemon.sync_once("http://fake", db_session, client=client)

        assert frozen() is not None and len(frozen()) <= 255
        assert pings == ["https://hc.test/ping/xyz/fail"]

    def test_frozen_daemon_refuses_diffs(self, db_session, caplog):
        """While frozen_reason exists, sync_once applies nothing (diffs are
        never even fetched) and logs the freeze reason — last known-good."""
        _seed_one_disc(db_session)
        db_session.add(
            SyncState(key="frozen_reason", value="parity mismatch 3 consecutive cycles")
        )
        sync_daemon.set_last_seq(db_session, 0)  # behind head: diffs WOULD flow
        db_session.commit()

        client = _head_client(5, {"discs": 1, "titles": 1, "chapters": 0})
        with caplog.at_level(logging.WARNING, logger="ovid.sync"):
            applied = sync_daemon.sync_once("http://fake", db_session, client=client)

        assert applied == 0
        client.get.assert_not_called()  # refused at the top of the cycle
        assert db_session.query(Disc).count() == 1  # untouched, no wipe (D-19)
        assert sync_daemon.get_last_seq(db_session) == 0
        assert any(
            "parity mismatch 3 consecutive cycles" in r.getMessage()
            for r in caplog.records
        )

    def test_unfreeze_clears(self, db_session):
        """--unfreeze (operator-only) deletes frozen_reason AND resets the
        streak; data and cursor are untouched."""
        _seed_one_disc(db_session)
        db_session.add(SyncState(key="frozen_reason", value="parity mismatch"))
        db_session.add(SyncState(key="parity_mismatch_streak", value="3"))
        db_session.commit()

        sync_daemon.unfreeze(db_session)

        assert db_session.query(SyncState).filter_by(key="frozen_reason").first() is None
        assert db_session.query(SyncState).filter_by(key="parity_mismatch_streak").first() is None
        assert db_session.query(Disc).count() == 1  # never wipes data
        assert sync_daemon.get_last_seq(db_session) == 5


# ---------------------------------------------------------------------------
# Replication resiliency safeguards
# ---------------------------------------------------------------------------

class TestReplicationResiliencySafeguards:
    def test_rejected_disc_tombstone_round_trip(self, db_session):
        """Rejection deletes Disc and upserts SyncTombstone; un-rejection removes it."""
        seed = _make_diff_record(fingerprint="dvd-tomb-1", seq_num=3)
        sync_daemon.apply_diff(db_session, [seed])
        db_session.commit()
        assert db_session.query(Disc).filter_by(fingerprint="dvd-tomb-1").count() == 1

        rejected = _make_diff_record(fingerprint="dvd-tomb-1", seq_num=4, status="rejected")
        sync_daemon.apply_diff(db_session, [rejected])
        db_session.commit()

        assert db_session.query(Disc).filter_by(fingerprint="dvd-tomb-1").first() is None
        tomb = db_session.query(SyncTombstone).filter_by(fingerprint="dvd-tomb-1").first()
        assert tomb is not None
        assert tomb.seq_num == 4
        assert tomb.format == "Blu-ray"

        # Un-rejection at a higher seq_num removes the tombstone and restores the disc
        restored = _make_diff_record(fingerprint="dvd-tomb-1", seq_num=5, status="verified")
        sync_daemon.apply_diff(db_session, [restored])
        db_session.commit()

        assert db_session.query(SyncTombstone).filter_by(fingerprint="dvd-tomb-1").first() is None
        assert db_session.query(Disc).filter_by(fingerprint="dvd-tomb-1").first() is not None

    def test_check_local_schema_ready(self, db_session):
        """Refuses downgraded alembic_version; passes on CURRENT_SCHEMA_REVISION."""
        from sqlalchemy import text
        from app.sync import CURRENT_SCHEMA_REVISION

        # Without alembic_version table on SQLite, returns None without error
        assert sync_daemon.check_local_schema_ready(db_session) is None

        db_session.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        db_session.execute(text("INSERT INTO alembic_version (version_num) VALUES ('900000000012')"))
        db_session.commit()

        with pytest.raises(sync_daemon.SchemaVersionError):
            sync_daemon.check_local_schema_ready(db_session)

        db_session.execute(
            text("UPDATE alembic_version SET version_num = :rev"),
            {"rev": CURRENT_SCHEMA_REVISION},
        )
        db_session.commit()

        assert sync_daemon.check_local_schema_ready(db_session) == CURRENT_SCHEMA_REVISION

    def test_upstream_min_schema_revision_refusal(self, db_session):
        """Upstream requiring a newer min_schema_revision raises SchemaVersionError without advancing last_seq."""
        sync_daemon.set_last_seq(db_session, 10)
        db_session.commit()

        client = MagicMock(spec=httpx.Client)
        head_resp = MagicMock()
        head_resp.json.return_value = {
            "seq": 20,
            "timestamp": "2026-12-13T00:00:00+00:00",
            "protocol_version": 1,
            "min_schema_revision": "900000000099",
        }
        client.get.return_value = head_resp

        with pytest.raises(sync_daemon.SchemaVersionError):
            sync_daemon.sync_once("http://fake", db_session, client=client)

        assert sync_daemon.get_last_seq(db_session) == 10

    def test_upstream_schema_ahead_logs_warning(self, db_session, caplog):
        """Upstream advertising an unknown/newer schema_revision logs a warning but proceeds."""
        sync_daemon.set_last_seq(db_session, 10)
        db_session.commit()

        client = MagicMock(spec=httpx.Client)
        head_resp = MagicMock()
        head_resp.json.return_value = {
            "seq": 10,
            "timestamp": "2026-12-13T00:00:00+00:00",
            "protocol_version": 1,
            "schema_revision": "900000000099",
        }
        client.get.return_value = head_resp

        with caplog.at_level(logging.WARNING, logger="ovid.sync"):
            applied = sync_daemon.sync_once("http://fake", db_session, client=client)

        assert applied == 0
        assert any("sync_upstream_schema_ahead" in r.getMessage() for r in caplog.records)

    def test_self_sync_loop_refusal(self, db_session):
        """Matching node_id == local install_uuid raises SyncLoopError."""
        db_session.add(SyncState(key="install_uuid", value="self-node-uuid"))
        db_session.commit()

        client = MagicMock(spec=httpx.Client)
        head_resp = MagicMock()
        head_resp.json.return_value = {
            "seq": 5,
            "timestamp": "2026-12-13T00:00:00+00:00",
            "protocol_version": 1,
            "node_id": "self-node-uuid",
        }
        client.get.return_value = head_resp

        with pytest.raises(sync_daemon.SyncLoopError):
            sync_daemon.sync_once("http://fake", db_session, client=client)

    def test_upstream_seq_regression_freezes_mirror(self, db_session):
        """head_seq < last_seq freezes the mirror and refuses subsequent diffs until unfreeze."""
        sync_daemon.set_last_seq(db_session, 50)
        db_session.commit()

        client = MagicMock(spec=httpx.Client)
        head_resp = MagicMock()
        head_resp.json.return_value = {
            "seq": 25,
            "timestamp": "2026-12-13T00:00:00+00:00",
            "protocol_version": 1,
        }
        client.get.return_value = head_resp

        assert sync_daemon.sync_once("http://fake", db_session, client=client) == 0
        reason = sync_daemon.get_frozen_reason(db_session)
        assert reason is not None
        assert "upstream seq regression" in reason

        # Subsequent sync_once is refused immediately before even calling /head
        client.get.reset_mock()
        assert sync_daemon.sync_once("http://fake", db_session, client=client) == 0
        client.get.assert_not_called()

        # Unfreeze clears it
        assert sync_daemon.unfreeze(db_session) is True
        assert sync_daemon.get_frozen_reason(db_session) is None

    def test_stalled_pagination_raises_value_error(self, db_session):
        """has_more=True with next_since == since raises ValueError and does not advance last_seq."""
        sync_daemon.set_last_seq(db_session, 10)
        db_session.commit()

        head_resp = MagicMock()
        head_resp.json.return_value = {
            "seq": 20,
            "timestamp": "2026-12-13T00:00:00+00:00",
            "protocol_version": 1,
        }
        diff_resp = MagicMock()
        diff_resp.json.return_value = {
            "records": [],
            "next_since": 10,
            "has_more": True,
        }

        client = MagicMock(spec=httpx.Client)
        client.get.side_effect = [head_resp, diff_resp]

        with pytest.raises(ValueError, match="stalled"):
            sync_daemon.sync_once("http://fake", db_session, client=client)

        assert sync_daemon.get_last_seq(db_session) == 10
