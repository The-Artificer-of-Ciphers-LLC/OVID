"""Tests for sync feed endpoints — GET /v1/sync/head, /v1/sync/diff, /v1/sync/snapshot."""

from datetime import datetime

from sqlalchemy.orm import Session

from app.models import (
    Disc,
    DiscChapter,
    DiscRelease,
    DiscSet,
    DiscTitle,
    DiscTrack,
    GlobalSeq,
    Release,
    SyncState,
    SyncTombstone,
)


# ---------------------------------------------------------------------------
# Helper — seed a disc with seq_num for sync tests
# ---------------------------------------------------------------------------
def _seed_disc_with_seq(
    db: Session,
    fingerprint: str,
    seq_num: int,
    *,
    title: str = "Test Movie",
    year: int = 2020,
    with_titles: bool = False,
    with_release: bool = True,
) -> Disc:
    """Seed a disc with a specific seq_num for sync diff testing."""
    disc = Disc(
        fingerprint=fingerprint,
        format="DVD",
        status="unverified",
        seq_num=seq_num,
    )
    db.add(disc)
    db.flush()

    if with_release:
        release = Release(
            title=title,
            year=year,
            content_type="movie",
            tmdb_id=None,
        )
        db.add(release)
        db.flush()

        db.execute(
            DiscRelease.__table__.insert().values(
                disc_id=disc.id, release_id=release.id
            )
        )

    if with_titles:
        t = DiscTitle(
            disc_id=disc.id,
            title_index=1,
            title_type="main_feature",
            duration_secs=7200,
            chapter_count=20,
            is_main_feature=True,
            display_name="Main Feature",
        )
        db.add(t)
        db.flush()

        db.add(
            DiscTrack(
                disc_title_id=t.id,
                track_type="audio",
                track_index=0,
                language_code="en",
                codec="ac3",
                channels=6,
                is_default=True,
            )
        )
        db.add(
            DiscTrack(
                disc_title_id=t.id,
                track_type="subtitle",
                track_index=0,
                language_code="es",
                codec="vobsub",
                is_default=False,
            )
        )

    db.commit()
    db.refresh(disc)
    return disc


def _set_global_seq(db: Session, value: int) -> None:
    """Set the global sequence counter to a specific value."""
    row = db.query(GlobalSeq).filter(GlobalSeq.id == 1).one()
    row.current_seq = value
    db.commit()


# ---------------------------------------------------------------------------
# /v1/sync/head tests
# ---------------------------------------------------------------------------
class TestSyncHead:
    def test_sync_head_returns_current_seq(self, client, db_session):
        """Seed GlobalSeq to a known value and verify the response."""
        _set_global_seq(db_session, 42)

        resp = client.get("/v1/sync/head")
        assert resp.status_code == 200

        data = resp.json()
        assert data["seq"] == 42
        assert "timestamp" in data
        # Verify timestamp is valid ISO 8601
        datetime.fromisoformat(data["timestamp"])

    def test_sync_head_empty_db(self, client):
        """Fresh DB with GlobalSeq seeded at 0 returns seq 0."""
        resp = client.get("/v1/sync/head")
        assert resp.status_code == 200

        data = resp.json()
        assert data["seq"] == 0


class TestTier2Cascade:
    def test_sync_head_uses_sync_state_last_seq_on_mirror(self, client, db_session):
        """Mirror with GlobalSeq=0 and SyncState last_seq='34' advertises seq=34 and counts."""
        _set_global_seq(db_session, 0)
        db_session.add(SyncState(key="last_seq", value="34"))
        _seed_disc_with_seq(db_session, "fp-m-1", seq_num=33, with_titles=True)
        _seed_disc_with_seq(db_session, "fp-m-2", seq_num=34, with_titles=False)

        resp = client.get("/v1/sync/head")
        assert resp.status_code == 200

        data = resp.json()
        assert data["seq"] == 34
        assert data["counts"] == {"discs": 2, "titles": 1, "chapters": 0}

    def test_sync_head_uses_max_of_global_seq_and_last_seq(self, client, db_session):
        """effective_head_seq returns max(global_seq, last_seq) and handles malformed values."""
        _set_global_seq(db_session, 50)
        sync_row = SyncState(key="last_seq", value="34")
        db_session.add(sync_row)
        db_session.commit()

        resp = client.get("/v1/sync/head")
        assert resp.status_code == 200
        assert resp.json()["seq"] == 50

        _set_global_seq(db_session, 10)
        resp = client.get("/v1/sync/head")
        assert resp.status_code == 200
        assert resp.json()["seq"] == 34

        sync_row.value = "not-an-int"
        db_session.commit()
        resp = client.get("/v1/sync/head")
        assert resp.status_code == 200
        assert resp.json()["seq"] == 10

    def test_tier2_mirror_can_pull_diff_from_synced_mirror(self, client, db_session):
        """Tier-2 mirror can discover head=3 and pull all 3 discs from a synced mirror."""
        _set_global_seq(db_session, 0)
        db_session.add(SyncState(key="last_seq", value="3"))
        for i in range(1, 4):
            _seed_disc_with_seq(db_session, f"fp-cascade-{i}", seq_num=i)

        head_resp = client.get("/v1/sync/head")
        assert head_resp.status_code == 200
        assert head_resp.json()["seq"] == 3

        diff_resp = client.get("/v1/sync/diff", params={"since": 0})
        assert diff_resp.status_code == 200
        diff = diff_resp.json()
        assert len(diff["records"]) == 3
        assert [r["seq_num"] for r in diff["records"]] == [1, 2, 3]
        assert diff["next_since"] == 3
        assert diff["has_more"] is False


# ---------------------------------------------------------------------------
# /v1/sync/diff tests
# ---------------------------------------------------------------------------
class TestSyncDiff:
    def test_sync_diff_returns_records_after_since(self, client, db_session):
        """Submit 3 discs with sequential seq_nums, diff since=0 returns all 3."""
        for i in range(1, 4):
            _seed_disc_with_seq(db_session, f"fp-{i}", seq_num=i)

        resp = client.get("/v1/sync/diff", params={"since": 0})
        assert resp.status_code == 200

        data = resp.json()
        assert len(data["records"]) == 3
        # Verify ascending seq order
        seqs = [r["seq_num"] for r in data["records"]]
        assert seqs == [1, 2, 3]
        # All records should be type "disc"
        assert all(r["type"] == "disc" for r in data["records"])

    def test_sync_diff_pagination(self, client, db_session):
        """Submit 5 discs, request limit=2, verify pagination mechanics."""
        for i in range(1, 6):
            _seed_disc_with_seq(db_session, f"fp-page-{i}", seq_num=i)

        # First page
        resp = client.get("/v1/sync/diff", params={"since": 0, "limit": 2})
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["records"]) == 2
        assert data["has_more"] is True
        assert data["next_since"] == 2

        # Second page
        resp2 = client.get(
            "/v1/sync/diff", params={"since": data["next_since"], "limit": 2}
        )
        data2 = resp2.json()
        assert len(data2["records"]) == 2
        assert data2["has_more"] is True
        assert data2["next_since"] == 4

        # Third page — only 1 record left
        resp3 = client.get(
            "/v1/sync/diff", params={"since": data2["next_since"], "limit": 2}
        )
        data3 = resp3.json()
        assert len(data3["records"]) == 1
        assert data3["has_more"] is False
        assert data3["next_since"] == 5

    def test_sync_diff_no_new_records(self, client, db_session):
        """since >= current head returns empty with has_more=false."""
        _seed_disc_with_seq(db_session, "fp-only", seq_num=5)

        resp = client.get("/v1/sync/diff", params={"since": 5})
        assert resp.status_code == 200

        data = resp.json()
        assert data["records"] == []
        assert data["has_more"] is False
        assert data["next_since"] == 5  # echoes since when empty

    def test_sync_diff_includes_release_data(self, client, db_session):
        """Verify release title/year present in diff records."""
        _seed_disc_with_seq(
            db_session,
            "fp-rel",
            seq_num=1,
            title="The Matrix",
            year=1999,
        )

        resp = client.get("/v1/sync/diff", params={"since": 0})
        data = resp.json()

        assert len(data["records"]) == 1
        rec = data["records"][0]
        assert rec["release"] is not None
        assert rec["release"]["title"] == "The Matrix"
        assert rec["release"]["year"] == 1999
        assert rec["release"]["content_type"] == "movie"

    def test_sync_diff_includes_titles_and_tracks(self, client, db_session):
        """Verify titles and tracks are fully populated in diff records."""
        _seed_disc_with_seq(
            db_session,
            "fp-full",
            seq_num=1,
            with_titles=True,
        )

        resp = client.get("/v1/sync/diff", params={"since": 0})
        data = resp.json()

        rec = data["records"][0]
        assert len(rec["titles"]) == 1
        title = rec["titles"][0]
        assert title["title_index"] == 1
        assert title["is_main_feature"] is True
        assert title["duration_secs"] == 7200
        assert title["chapter_count"] == 20
        # Should have audio + subtitle tracks
        assert len(title["tracks"]) == 2
        track_types = {t["track_type"] for t in title["tracks"]}
        assert track_types == {"audio", "subtitle"}

    def test_sync_diff_since_required(self, client):
        """Missing since param returns 422 validation error."""
        resp = client.get("/v1/sync/diff")
        assert resp.status_code == 422

    def test_sync_diff_limit_capped(self, client, db_session):
        """limit=9999 is silently capped to 1000 (server doesn't error)."""
        _seed_disc_with_seq(db_session, "fp-cap", seq_num=1)

        resp = client.get("/v1/sync/diff", params={"since": 0, "limit": 9999})
        assert resp.status_code == 200
        # The response is valid — the server capped the limit internally
        data = resp.json()
        assert len(data["records"]) == 1

    def test_sync_diff_disc_fields_complete(self, client, db_session):
        """Verify all disc fields are present for mirror reconstruction."""
        disc = Disc(
            fingerprint="fp-complete",
            format="Blu-ray",
            status="verified",
            region_code="A",
            upc="123456789012",
            disc_label="MATRIX_BD",
            edition_name="4K UHD",
            disc_number=2,
            total_discs=3,
            seq_num=1,
        )
        db_session.add(disc)
        db_session.commit()

        resp = client.get("/v1/sync/diff", params={"since": 0})
        data = resp.json()

        rec = data["records"][0]
        assert rec["fingerprint"] == "fp-complete"
        assert rec["format"] == "Blu-ray"
        assert rec["status"] == "verified"
        assert rec["region_code"] == "A"
        assert rec["upc"] == "123456789012"
        assert rec["disc_label"] == "MATRIX_BD"
        assert rec["edition_name"] == "4K UHD"
        assert rec["disc_number"] == 2
        assert rec["total_discs"] == 3


# ---------------------------------------------------------------------------
# Helper — seed snapshot metadata into sync_state
# ---------------------------------------------------------------------------
def _seed_snapshot_metadata(db: Session, **overrides) -> dict[str, str]:
    """Seed all five snapshot metadata keys into sync_state. Returns the dict."""
    defaults = {
        "snapshot_url": "https://releases.oviddb.org/dumps/ovid-20260401.ndjson.gz",
        "snapshot_seq": "100",
        "snapshot_size_bytes": "524288",
        "snapshot_record_count": "42",
        "snapshot_sha256": "abc123def456789",
    }
    defaults.update(overrides)
    for key, value in defaults.items():
        db.add(SyncState(key=key, value=value))
    db.commit()
    return defaults


# ---------------------------------------------------------------------------
# /v1/sync/snapshot tests
# ---------------------------------------------------------------------------
class TestSyncSnapshot:
    def test_snapshot_no_metadata_returns_404(self, client):
        """No snapshot metadata in sync_state returns 404."""
        resp = client.get("/v1/sync/snapshot")
        assert resp.status_code == 404
        data = resp.json()
        assert "No snapshot available" in data["detail"]

    def test_snapshot_returns_valid_response(self, client, db_session):
        """Seed all five snapshot keys and verify the response schema."""
        meta = _seed_snapshot_metadata(db_session)

        resp = client.get("/v1/sync/snapshot")
        assert resp.status_code == 200

        data = resp.json()
        assert data["snapshot_seq"] == int(meta["snapshot_seq"])
        assert data["url"] == meta["snapshot_url"]
        assert data["size_bytes"] == int(meta["snapshot_size_bytes"])
        assert data["record_count"] == int(meta["snapshot_record_count"])
        assert data["sha256"] == meta["snapshot_sha256"]

    def test_snapshot_partial_metadata_returns_404(self, client, db_session):
        """Only some snapshot keys present — should still return 404."""
        # Seed only 2 of the 5 required keys
        db_session.add(SyncState(key="snapshot_url", value="https://example.com/dump.gz"))
        db_session.add(SyncState(key="snapshot_seq", value="50"))
        db_session.commit()

        resp = client.get("/v1/sync/snapshot")
        assert resp.status_code == 404
        data = resp.json()
        assert "missing keys" in data["detail"]


# ---------------------------------------------------------------------------
# Sync diff chapter tests (Phase 3)
# ---------------------------------------------------------------------------
class TestSyncDiffChapters:
    """Sync diff includes chapter data in title records."""

    def test_sync_diff_includes_chapters(self, client, db_session):
        """Seed disc with chapters, verify sync diff includes chapter data."""
        disc = Disc(
            fingerprint="fp-chap-sync",
            format="BD",
            status="unverified",
            seq_num=1,
        )
        db_session.add(disc)
        db_session.flush()

        release = Release(
            title="Chapter Sync Film",
            year=2024,
            content_type="movie",
        )
        db_session.add(release)
        db_session.flush()
        db_session.execute(
            DiscRelease.__table__.insert().values(
                disc_id=disc.id, release_id=release.id
            )
        )

        t = DiscTitle(
            disc_id=disc.id,
            title_index=1,
            title_type="main_feature",
            duration_secs=5400,
            chapter_count=2,
            is_main_feature=True,
            display_name="Main Feature",
        )
        db_session.add(t)
        db_session.flush()

        db_session.add(DiscChapter(
            disc_title_id=t.id,
            chapter_index=1,
            name="Opening",
            start_time_secs=0,
        ))
        db_session.add(DiscChapter(
            disc_title_id=t.id,
            chapter_index=2,
            name=None,
            start_time_secs=120,
        ))
        db_session.commit()

        resp = client.get("/v1/sync/diff", params={"since": 0})
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["records"]) == 1

        title = data["records"][0]["titles"][0]
        assert len(title["chapters"]) == 2
        assert title["chapters"][0]["chapter_index"] == 1
        assert title["chapters"][0]["name"] == "Opening"
        assert title["chapters"][0]["start_time_secs"] == 0
        assert title["chapters"][1]["chapter_index"] == 2
        assert title["chapters"][1]["name"] is None
        assert title["chapters"][1]["start_time_secs"] == 120

    def test_sync_diff_no_chapters_backward_compat(self, client, db_session):
        """Disc without chapters returns empty chapters list in sync diff."""
        _seed_disc_with_seq(
            db_session, "fp-nochap-sync", seq_num=1, with_titles=True
        )

        resp = client.get("/v1/sync/diff", params={"since": 0})
        data = resp.json()
        title = data["records"][0]["titles"][0]
        assert title["chapters"] == []


# ---------------------------------------------------------------------------
# /v1/sync/head additive fields (Phase 4 — D-18/D-21)
# ---------------------------------------------------------------------------
class TestSyncHeadProtocol:
    def test_head_returns_protocol_version_and_counts(self, client, db_session):
        """head carries protocol_version=1 and counts; discs exclude rejected."""
        _seed_disc_with_seq(db_session, "fp-head-1", seq_num=1, with_titles=True)
        _seed_disc_with_seq(db_session, "fp-head-2", seq_num=2, with_titles=True)

        # One rejected disc with a title+chapter — must not be counted.
        rejected = Disc(
            fingerprint="fp-head-rejected",
            format="DVD",
            status="rejected",
            seq_num=3,
        )
        db_session.add(rejected)
        db_session.flush()
        t = DiscTitle(
            disc_id=rejected.id,
            title_index=1,
            title_type="main_feature",
        )
        db_session.add(t)
        db_session.flush()
        db_session.add(
            DiscChapter(disc_title_id=t.id, chapter_index=1, start_time_secs=0)
        )
        db_session.commit()

        resp = client.get("/v1/sync/head")
        assert resp.status_code == 200
        data = resp.json()

        assert data["protocol_version"] == 1
        assert data["counts"] is not None
        # 2 non-rejected discs (each with 1 title, 0 chapters); rejected excluded
        assert data["counts"]["discs"] == 2
        assert data["counts"]["titles"] == 2
        assert data["counts"]["chapters"] == 0


# ---------------------------------------------------------------------------
# Nested disc_set in diff records (Phase 4 — owner decision 1, SYNC-06)
# ---------------------------------------------------------------------------
class TestSyncDiffDiscSet:
    def test_diff_record_contains_nested_disc_set(self, client, db_session):
        """A set-member disc's diff record carries disc_set id/edition_name/total_discs."""
        release = Release(title="Set Film", year=2021, content_type="movie")
        db_session.add(release)
        db_session.flush()

        disc_set = DiscSet(
            release_id=release.id,
            edition_name="Complete Series",
            total_discs=4,
        )
        db_session.add(disc_set)
        db_session.flush()

        disc = Disc(
            fingerprint="fp-setmember",
            format="Blu-ray",
            status="verified",
            seq_num=1,
            disc_set_id=disc_set.id,
            disc_number=1,
            total_discs=4,
        )
        db_session.add(disc)
        db_session.commit()

        resp = client.get("/v1/sync/diff", params={"since": 0})
        assert resp.status_code == 200
        rec = resp.json()["records"][0]

        assert rec["disc_set_id"] == str(disc_set.id)
        assert rec["disc_set"] is not None
        assert rec["disc_set"]["id"] == str(disc_set.id)
        assert rec["disc_set"]["edition_name"] == "Complete Series"
        assert rec["disc_set"]["total_discs"] == 4

    def test_diff_record_disc_set_null_for_non_member(self, client, db_session):
        """Additive field: discs outside a set return disc_set=None."""
        _seed_disc_with_seq(db_session, "fp-noset", seq_num=1)

        resp = client.get("/v1/sync/diff", params={"since": 0})
        rec = resp.json()["records"][0]
        assert rec["disc_set"] is None


# ---------------------------------------------------------------------------
# /v1/sync/snapshot generated_at (Phase 4 — D-14, sixth sync_state key)
# ---------------------------------------------------------------------------
class TestSyncSnapshotGeneratedAt:
    def test_snapshot_returns_generated_at_when_seeded(self, client, db_session):
        """With the sixth key seeded, the response carries generated_at."""
        meta = _seed_snapshot_metadata(db_session)
        generated_at = "2026-11-30T03:00:00+00:00"
        db_session.add(SyncState(key="snapshot_generated_at", value=generated_at))
        db_session.commit()

        resp = client.get("/v1/sync/snapshot")
        assert resp.status_code == 200
        data = resp.json()
        assert data["generated_at"] == generated_at
        # Existing fields unchanged
        assert data["snapshot_seq"] == int(meta["snapshot_seq"])

    def test_snapshot_generated_at_optional_for_older_canonicals(
        self, client, db_session
    ):
        """Five required keys without the sixth still returns 200, generated_at=None."""
        _seed_snapshot_metadata(db_session)

        resp = client.get("/v1/sync/snapshot")
        assert resp.status_code == 200
        assert resp.json()["generated_at"] is None

    def test_snapshot_still_404_with_generated_at_but_missing_required_key(
        self, client, db_session
    ):
        """The all-five-or-404 rule is unchanged: the optional key never
        rescues a partial snapshot."""
        for key in ("snapshot_url", "snapshot_seq", "snapshot_size_bytes", "snapshot_sha256"):
            db_session.add(SyncState(key=key, value="x"))
        db_session.add(
            SyncState(key="snapshot_generated_at", value="2026-11-30T03:00:00+00:00")
        )
        db_session.commit()

        resp = client.get("/v1/sync/snapshot")
        assert resp.status_code == 404
        assert "snapshot_record_count" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# Schema version advertising & Tier-2 cascading tombstones
# ---------------------------------------------------------------------------
class TestSyncSchemaAndTombstones:
    def test_schema_revision_order_matches_alembic_chain(self):
        """SCHEMA_REVISION_ORDER must match the actual Alembic migration chain."""
        import glob
        import re
        from pathlib import Path

        from app.sync import CURRENT_SCHEMA_REVISION, SCHEMA_REVISION_ORDER

        versions_dir = Path(__file__).parent.parent / "alembic" / "versions"
        revs: dict[str, str | None] = {}
        for path in glob.glob(str(versions_dir / "*.py")):
            text = Path(path).read_text()
            rev = re.search(r"revision[^=]*=\s*['\"]([^'\"]+)['\"]", text).group(1)
            down_m = re.search(
                r"down_revision[^=]*=\s*(?:['\"]([^'\"]+)['\"]|None)", text
            )
            down_rev = down_m.group(1) if down_m else None
            revs[rev] = down_rev

        # Walk from root (down_revision is None) to head
        chain: list[str] = []
        current: str | None = None
        while True:
            nxt = [r for r, d in revs.items() if d == current]
            if not nxt:
                break
            assert len(nxt) == 1, f"Branching migration detected at {current}: {nxt}"
            chain.append(nxt[0])
            current = nxt[0]

        assert tuple(chain) == SCHEMA_REVISION_ORDER
        assert CURRENT_SCHEMA_REVISION == chain[-1]

    def test_sync_head_returns_schema_and_readonly_node_id(self, client, db_session):
        """GET /v1/sync/head advertises schema_revision, min_schema_revision, and read-only node_id."""
        from app.sync import CURRENT_SCHEMA_REVISION, MIN_SYNC_SCHEMA_REVISION

        resp = client.get("/v1/sync/head")
        assert resp.status_code == 200
        data = resp.json()
        assert data["schema_revision"] == CURRENT_SCHEMA_REVISION
        assert data["min_schema_revision"] == MIN_SYNC_SCHEMA_REVISION
        assert data["node_id"] is None
        # Zero writes on GET
        assert db_session.query(SyncState).filter_by(key="install_uuid").first() is None

        # When install_uuid is seeded, /head exposes it
        db_session.add(SyncState(key="install_uuid", value="node-abc-123"))
        db_session.commit()
        resp2 = client.get("/v1/sync/head")
        assert resp2.status_code == 200
        assert resp2.json()["node_id"] == "node-abc-123"

    def test_sync_diff_merges_tombstones_for_tier2(self, client, db_session):
        """GET /v1/sync/diff merges SyncTombstone rows so Tier-2 mirrors see rejections."""
        _seed_disc_with_seq(db_session, "dvd-live-1", seq_num=2)
        db_session.add(
            SyncTombstone(fingerprint="dvd-rejected-1", format="DVD", seq_num=3)
        )
        # Equal seq_num collision: live Disc wins
        _seed_disc_with_seq(db_session, "dvd-collision", seq_num=4)
        db_session.add(
            SyncTombstone(fingerprint="dvd-collision", format="DVD", seq_num=4)
        )
        # Higher seq_num tombstone wins over older live Disc
        _seed_disc_with_seq(db_session, "dvd-re-rejected", seq_num=5)
        db_session.add(
            SyncTombstone(fingerprint="dvd-re-rejected", format="DVD", seq_num=6)
        )
        db_session.commit()

        resp = client.get("/v1/sync/diff", params={"since": 0, "limit": 10})
        assert resp.status_code == 200
        data = resp.json()
        assert data["next_since"] == 6
        assert data["has_more"] is False

        by_fp = {r["fingerprint"]: r for r in data["records"]}
        assert by_fp["dvd-live-1"]["status"] == "unverified"
        assert by_fp["dvd-rejected-1"]["status"] == "rejected"
        assert by_fp["dvd-rejected-1"]["seq_num"] == 3
        assert by_fp["dvd-rejected-1"]["titles"] == []
        assert by_fp["dvd-collision"]["status"] == "unverified"
        assert by_fp["dvd-re-rejected"]["status"] == "rejected"
        assert by_fp["dvd-re-rejected"]["seq_num"] == 6
