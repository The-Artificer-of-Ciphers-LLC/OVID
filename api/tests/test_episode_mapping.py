"""Tests for Phase 1 TV series episode-to-title mapping."""

from __future__ import annotations

from app.models import Disc, DiscEdit, DiscRelease, DiscSet, DiscTitle, Release
from scripts.sync import apply_diff


def _tv_submit_payload(
    fingerprint: str = "bd-TV-001",
    titles: list[dict] | None = None,
) -> dict:
    if titles is None:
        titles = [
            {
                "title_index": 0,
                "title_type": "episode",
                "duration_secs": 2700,
                "chapter_count": 8,
                "is_main_feature": True,
                "display_name": "Pilot",
                "season_number": 1,
                "episode_number": 1,
                "episode_name": "Pilot",
                "tmdb_episode_id": 10001,
                "audio_tracks": [
                    {
                        "track_index": 0,
                        "language_code": "en",
                        "codec": "dts",
                        "channels": 6,
                        "is_default": True,
                    }
                ],
                "subtitle_tracks": [],
            },
            {
                "title_index": 1,
                "title_type": "episode",
                "duration_secs": 5200,
                "chapter_count": 14,
                "is_main_feature": False,
                "display_name": "Two-Parter",
                "season_number": 1,
                "episode_number": 2,
                "episode_end_number": 3,
                "episode_name": "The Beginning / The Middle",
                "tmdb_episode_id": 10002,
                "audio_tracks": [],
                "subtitle_tracks": [],
            },
        ]
    return {
        "fingerprint": fingerprint,
        "format": "BD",
        "region_code": "A",
        "release": {
            "title": "Test Series",
            "year": 2024,
            "content_type": "tv_series",
            "tmdb_id": 99999,
            "original_language": "en",
        },
        "titles": titles,
    }


class TestEpisodeCreateAndRead:
    def test_submit_and_confirm_persists_and_returns_episode_fields(
        self, client, auth_header, second_auth_header
    ):
        payload = _tv_submit_payload("bd-TV-CREATE-01")
        r1 = client.post("/v1/disc", json=payload, headers=auth_header)
        assert r1.status_code == 201

        # Second contributor confirms so titles are not redacted
        r2 = client.post("/v1/disc", json=payload, headers=second_auth_header)
        assert r2.status_code == 200
        assert r2.json()["status"] == "verified"

        lookup = client.get("/v1/disc/bd-TV-CREATE-01")
        assert lookup.status_code == 200
        titles = lookup.json()["titles"]
        assert len(titles) == 2

        t0 = titles[0]
        assert t0["season_number"] == 1
        assert t0["episode_number"] == 1
        assert t0["episode_end_number"] is None
        assert t0["episode_name"] == "Pilot"
        assert t0["tmdb_episode_id"] == 10001

        t1 = titles[1]
        assert t1["season_number"] == 1
        assert t1["episode_number"] == 2
        assert t1["episode_end_number"] == 3
        assert t1["episode_name"] == "The Beginning / The Middle"
        assert t1["tmdb_episode_id"] == 10002

    def test_pending_identification_path_persists_episode_fields(
        self, client, auth_header, second_auth_header
    ):
        reg = client.post(
            "/v1/disc/register",
            json={"fingerprint": "bd-TV-PEND-01", "format": "BD"},
            headers=auth_header,
        )
        assert reg.status_code == 201
        assert reg.json()["status"] == "pending_identification"

        payload = _tv_submit_payload(
            "bd-TV-PEND-01",
            titles=[
                {
                    "title_index": 0,
                    "title_type": "special",
                    "duration_secs": 1800,
                    "is_main_feature": True,
                    "display_name": "Holiday Special",
                    "season_number": 0,
                    "episode_number": 1,
                    "episode_name": "Holiday Special",
                    "tmdb_episode_id": 20001,
                }
            ],
        )
        ident = client.post("/v1/disc", json=payload, headers=auth_header)
        assert ident.status_code == 200
        assert ident.json()["status"] == "unverified"

        confirm = client.post("/v1/disc", json=payload, headers=second_auth_header)
        assert confirm.status_code == 200
        assert confirm.json()["status"] == "verified"

        lookup = client.get("/v1/disc/bd-TV-PEND-01")
        assert lookup.status_code == 200
        t0 = lookup.json()["titles"][0]
        assert t0["season_number"] == 0
        assert t0["episode_number"] == 1
        assert t0["episode_end_number"] is None
        assert t0["episode_name"] == "Holiday Special"
        assert t0["tmdb_episode_id"] == 20001

    def test_create_validation_rejects_invalid_episode_combinations(
        self, client, auth_header
    ):
        # episode_number without season_number
        bad1 = _tv_submit_payload(
            "bd-TV-BAD-01",
            titles=[{"title_index": 0, "episode_number": 1}],
        )
        assert client.post("/v1/disc", json=bad1, headers=auth_header).status_code == 422

        # episode_end_number without episode_number
        bad2 = _tv_submit_payload(
            "bd-TV-BAD-02",
            titles=[{"title_index": 0, "season_number": 1, "episode_end_number": 2}],
        )
        assert client.post("/v1/disc", json=bad2, headers=auth_header).status_code == 422

        # episode_end_number < episode_number
        bad3 = _tv_submit_payload(
            "bd-TV-BAD-03",
            titles=[
                {
                    "title_index": 0,
                    "season_number": 1,
                    "episode_number": 5,
                    "episode_end_number": 3,
                }
            ],
        )
        assert client.post("/v1/disc", json=bad3, headers=auth_header).status_code == 422


class TestPatchDiscTitles:
    def _create_verified_disc(self, client, auth_header, second_auth_header, fp: str):
        payload = _tv_submit_payload(fp)
        assert client.post("/v1/disc", json=payload, headers=auth_header).status_code == 201
        assert client.post("/v1/disc", json=payload, headers=second_auth_header).status_code == 200

    def test_patch_titles_requires_auth(self, client, auth_header, second_auth_header):
        self._create_verified_disc(client, auth_header, second_auth_header, "bd-TV-AUTH-01")
        resp = client.patch(
            "/v1/disc/bd-TV-AUTH-01/titles",
            json={"titles": [{"title_index": 0, "episode_name": "Updated"}]},
        )
        assert resp.status_code == 401

    def test_patch_titles_updates_omitted_unchanged_and_explicit_null_clears(
        self, client, db_session, auth_header, second_auth_header, trusted_auth_header
    ):
        self._create_verified_disc(client, auth_header, second_auth_header, "bd-TV-PATCH-01")

        disc_before = db_session.query(Disc).filter_by(fingerprint="bd-TV-PATCH-01").one()
        seq_before = disc_before.seq_num

        # Patch title 0: change episode_name & display_name, omit season_number/episode_number
        # Patch title 1: explicitly clear episode_end_number and tmdb_episode_id with null
        resp = client.patch(
            "/v1/disc/bd-TV-PATCH-01/titles",
            json={
                "titles": [
                    {
                        "title_index": 0,
                        "display_name": "Episode 1: Pilot",
                        "episode_name": "Pilot (Extended)",
                    },
                    {
                        "title_index": 1,
                        "episode_end_number": None,
                        "tmdb_episode_id": None,
                    },
                ],
                "edit_note": "Fix episode metadata",
            },
            headers=trusted_auth_header,
        )
        assert resp.status_code == 200
        data = resp.json()
        t0, t1 = data["titles"][0], data["titles"][1]

        assert t0["display_name"] == "Episode 1: Pilot"
        assert t0["episode_name"] == "Pilot (Extended)"
        # Omitted fields remain unchanged
        assert t0["season_number"] == 1
        assert t0["episode_number"] == 1
        assert t0["tmdb_episode_id"] == 10001

        assert t1["season_number"] == 1
        assert t1["episode_number"] == 2
        assert t1["episode_end_number"] is None
        assert t1["tmdb_episode_id"] is None
        assert t1["episode_name"] == "The Beginning / The Middle"

        # seq_num bumped
        db_session.expire_all()
        disc_after = db_session.query(Disc).filter_by(fingerprint="bd-TV-PATCH-01").one()
        assert disc_after.seq_num > seq_before

        # DiscEdit audit rows recorded with edit_type="update" and field_changed="title[{idx}].{field}"
        edits = (
            db_session.query(DiscEdit)
            .filter_by(disc_id=disc_after.id, edit_type="update")
            .all()
        )
        changed_fields = {e.field_changed for e in edits}
        assert changed_fields == {
            "title[0].display_name",
            "title[0].episode_name",
            "title[1].episode_end_number",
            "title[1].tmdb_episode_id",
        }
        assert all(e.edit_note == "Fix episode metadata" for e in edits)

    def test_patch_titles_404_on_unknown_disc_or_title_index(
        self, client, auth_header, second_auth_header, trusted_auth_header
    ):
        self._create_verified_disc(client, auth_header, second_auth_header, "bd-TV-404-01")

        r_disc = client.patch(
            "/v1/disc/bd-DOES-NOT-EXIST/titles",
            json={"titles": [{"title_index": 0, "episode_name": "X"}]},
            headers=trusted_auth_header,
        )
        assert r_disc.status_code == 404
        assert r_disc.json()["error"] == "not_found"

        r_title = client.patch(
            "/v1/disc/bd-TV-404-01/titles",
            json={"titles": [{"title_index": 99, "episode_name": "X"}]},
            headers=trusted_auth_header,
        )
        assert r_title.status_code == 404
        assert r_title.json()["error"] == "not_found"

    def test_patch_titles_422_on_merged_post_patch_inconsistency(
        self, client, auth_header, second_auth_header, trusted_auth_header
    ):
        self._create_verified_disc(client, auth_header, second_auth_header, "bd-TV-422-01")

        # Clearing season_number while episode_number=1 remains set -> 422
        r1 = client.patch(
            "/v1/disc/bd-TV-422-01/titles",
            json={"titles": [{"title_index": 0, "season_number": None}]},
            headers=trusted_auth_header,
        )
        assert r1.status_code == 422

        # Clearing episode_number while episode_end_number=3 remains set -> 422
        r2 = client.patch(
            "/v1/disc/bd-TV-422-01/titles",
            json={"titles": [{"title_index": 1, "episode_number": None}]},
            headers=trusted_auth_header,
        )
        assert r2.status_code == 422

        # Setting episode_end_number < existing episode_number (2) -> 422
        r3 = client.patch(
            "/v1/disc/bd-TV-422-01/titles",
            json={"titles": [{"title_index": 1, "episode_end_number": 1}]},
            headers=trusted_auth_header,
        )
        assert r3.status_code == 422


class TestSiblingDiscSummaryEpisodeRange:
    def test_sibling_summary_includes_episode_range_and_redacts_unverified(
        self, client, db_session
    ):
        rel = Release(title="Box Set Show", year=2024, content_type="tv_series")
        db_session.add(rel)
        db_session.flush()

        ds = DiscSet(release_id=rel.id, edition_name="Complete Series", total_discs=3)
        db_session.add(ds)
        db_session.flush()

        # Disc 1: verified, multi-episode range S01E01–E04
        d1 = Disc(
            fingerprint="bd-SET-EP-1",
            format="BD",
            status="verified",
            disc_number=1,
            total_discs=3,
            disc_set_id=ds.id,
        )
        # Disc 2: verified, single episode S01E05
        d2 = Disc(
            fingerprint="bd-SET-EP-2",
            format="BD",
            status="verified",
            disc_number=2,
            total_discs=3,
            disc_set_id=ds.id,
        )
        # Disc 3: unverified, has S02E01–E04 in DB -> MUST be redacted to None
        d3 = Disc(
            fingerprint="bd-SET-EP-3",
            format="BD",
            status="unverified",
            disc_number=3,
            total_discs=3,
            disc_set_id=ds.id,
        )
        db_session.add_all([d1, d2, d3])
        db_session.flush()

        for d in (d1, d2, d3):
            db_session.add(DiscRelease(disc_id=d.id, release_id=rel.id))

        db_session.add_all(
            [
                DiscTitle(
                    disc_id=d1.id,
                    title_index=0,
                    is_main_feature=True,
                    display_name="Ep 1",
                    season_number=1,
                    episode_number=1,
                ),
                DiscTitle(
                    disc_id=d1.id,
                    title_index=1,
                    is_main_feature=False,
                    display_name="Ep 3-4",
                    season_number=1,
                    episode_number=3,
                    episode_end_number=4,
                ),
                DiscTitle(
                    disc_id=d2.id,
                    title_index=0,
                    is_main_feature=True,
                    display_name="Ep 5",
                    season_number=1,
                    episode_number=5,
                ),
                DiscTitle(
                    disc_id=d3.id,
                    title_index=0,
                    is_main_feature=True,
                    display_name="Secret Ep",
                    season_number=2,
                    episode_number=1,
                    episode_end_number=4,
                ),
            ]
        )
        db_session.commit()

        # Check GET /v1/set/{id}
        set_resp = client.get(f"/v1/set/{ds.id}")
        assert set_resp.status_code == 200
        by_fp = {s["fingerprint"]: s for s in set_resp.json()["discs"]}

        assert by_fp["bd-SET-EP-1"]["season_number"] == 1
        assert by_fp["bd-SET-EP-1"]["episode_range"] == "S01E01\u2013E04"

        assert by_fp["bd-SET-EP-2"]["season_number"] == 1
        assert by_fp["bd-SET-EP-2"]["episode_range"] == "S01E05"

        assert by_fp["bd-SET-EP-3"]["season_number"] is None
        assert by_fp["bd-SET-EP-3"]["episode_range"] is None

        # Check nested siblings in GET /v1/disc/bd-SET-EP-1
        disc_resp = client.get("/v1/disc/bd-SET-EP-1")
        assert disc_resp.status_code == 200
        sib_by_fp = {
            s["fingerprint"]: s for s in disc_resp.json()["disc_set"]["siblings"]
        }
        assert sib_by_fp["bd-SET-EP-2"]["season_number"] == 1
        assert sib_by_fp["bd-SET-EP-2"]["episode_range"] == "S01E05"
        assert sib_by_fp["bd-SET-EP-3"]["season_number"] is None
        assert sib_by_fp["bd-SET-EP-3"]["episode_range"] is None


class TestSyncEpisodeRoundtrip:
    def test_sync_diff_emits_and_ingests_episode_fields(
        self, client, db_session, auth_header, second_auth_header
    ):
        payload = _tv_submit_payload("bd-TV-SYNC-01")
        assert client.post("/v1/disc", json=payload, headers=auth_header).status_code == 201
        assert client.post("/v1/disc", json=payload, headers=second_auth_header).status_code == 200

        diff_resp = client.get("/v1/sync/diff?since=0&limit=50")
        assert diff_resp.status_code == 200
        diff_data = diff_resp.json()
        rec = next(
            r for r in diff_data["records"] if r["fingerprint"] == "bd-TV-SYNC-01"
        )
        assert rec["titles"][0]["season_number"] == 1
        assert rec["titles"][0]["episode_number"] == 1
        assert rec["titles"][0]["episode_name"] == "Pilot"
        assert rec["titles"][0]["tmdb_episode_id"] == 10001
        assert rec["titles"][1]["episode_number"] == 2
        assert rec["titles"][1]["episode_end_number"] == 3

        # Simulate mirror ingest with a new fingerprint using the same record shape
        mirror_rec = dict(rec)
        mirror_rec["fingerprint"] = "bd-TV-SYNC-MIRROR-01"
        mirror_rec["seq_num"] = rec["seq_num"] + 1000
        applied = apply_diff(db_session, [mirror_rec])
        assert applied == 1

        mirrored_disc = (
            db_session.query(Disc)
            .filter_by(fingerprint="bd-TV-SYNC-MIRROR-01")
            .one()
        )
        titles_by_idx = {t.title_index: t for t in mirrored_disc.titles}
        assert titles_by_idx[0].season_number == 1
        assert titles_by_idx[0].episode_number == 1
        assert titles_by_idx[0].episode_name == "Pilot"
        assert titles_by_idx[0].tmdb_episode_id == 10001
        assert titles_by_idx[1].episode_number == 2
        assert titles_by_idx[1].episode_end_number == 3
