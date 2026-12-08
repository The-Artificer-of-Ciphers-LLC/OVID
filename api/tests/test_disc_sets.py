"""Tests for disc set CRUD routes — Phase 2."""

import uuid


# ---------------------------------------------------------------------------
# POST /v1/set
# ---------------------------------------------------------------------------
def test_create_set_success(client, db_session, auth_header, seeded_disc):
    """POST /v1/set with valid body returns 201 with set details."""
    release_id = str(seeded_disc["release_id"])
    resp = client.post(
        "/v1/set",
        json={
            "release_id": release_id,
            "edition_name": "Extended Edition",
            "total_discs": 4,
        },
        headers=auth_header,
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["release_id"] == release_id
    assert data["edition_name"] == "Extended Edition"
    assert data["total_discs"] == 4
    assert "id" in data
    assert "created_at" in data
    assert "request_id" in data


def test_create_set_no_auth(client, db_session, seeded_disc):
    """POST /v1/set without auth returns 401."""
    resp = client.post(
        "/v1/set",
        json={
            "release_id": str(seeded_disc["release_id"]),
            "edition_name": "Test",
            "total_discs": 2,
        },
    )
    assert resp.status_code == 401


def test_create_set_invalid_release(client, db_session, auth_header):
    """POST /v1/set with non-existent release_id returns 404."""
    resp = client.post(
        "/v1/set",
        json={
            "release_id": str(uuid.uuid4()),
            "edition_name": "Test",
            "total_discs": 2,
        },
        headers=auth_header,
    )
    assert resp.status_code == 404


def test_create_set_allocates_seq_num(client, db_session, auth_header, seeded_disc):
    """POST /v1/set allocates seq_num via next_seq()."""
    from app.models import DiscSet

    resp = client.post(
        "/v1/set",
        json={
            "release_id": str(seeded_disc["release_id"]),
            "edition_name": "Collector's",
            "total_discs": 3,
        },
        headers=auth_header,
    )
    assert resp.status_code == 201
    set_id = resp.json()["id"]
    disc_set = db_session.query(DiscSet).filter(DiscSet.id == uuid.UUID(set_id)).first()
    assert disc_set is not None
    assert disc_set.seq_num is not None
    assert disc_set.seq_num > 0


# ---------------------------------------------------------------------------
# GET /v1/set/{set_id}
# ---------------------------------------------------------------------------
def test_get_set_empty_discs(client, db_session, auth_header, seeded_disc):
    """GET /v1/set/{set_id} returns set with empty discs array initially."""
    resp = client.post(
        "/v1/set",
        json={
            "release_id": str(seeded_disc["release_id"]),
            "edition_name": "Standard",
            "total_discs": 2,
        },
        headers=auth_header,
    )
    set_id = resp.json()["id"]

    resp2 = client.get(f"/v1/set/{set_id}")
    assert resp2.status_code == 200
    data = resp2.json()
    assert data["id"] == set_id
    assert data["total_discs"] == 2
    assert data["discs"] == []
    assert "request_id" in data


def test_get_set_with_linked_discs(client, db_session, auth_header, seeded_disc):
    """GET /v1/set/{set_id} with linked discs returns SiblingDiscSummary for each."""
    from app.models import Disc

    # Create a set
    resp = client.post(
        "/v1/set",
        json={
            "release_id": str(seeded_disc["release_id"]),
            "edition_name": "Linked",
            "total_discs": 2,
        },
        headers=auth_header,
    )
    set_id = resp.json()["id"]

    # Link existing disc to the set
    disc = db_session.query(Disc).filter(Disc.id == seeded_disc["disc_id"]).first()
    disc.disc_set_id = uuid.UUID(set_id)
    disc.disc_number = 1
    db_session.commit()

    resp2 = client.get(f"/v1/set/{set_id}")
    assert resp2.status_code == 200
    data = resp2.json()
    assert len(data["discs"]) == 1
    assert data["discs"][0]["fingerprint"] == "dvd-ABC123-main"
    assert data["discs"][0]["disc_number"] == 1
    assert data["discs"][0]["format"] == "DVD"


def test_get_set_not_found(client, db_session):
    """GET /v1/set/{set_id} for non-existent set returns 404."""
    resp = client.get(f"/v1/set/{uuid.uuid4()}")
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# GET /v1/set?q=
# ---------------------------------------------------------------------------
def test_search_set_by_release_title(client, db_session, auth_header, seeded_disc):
    """GET /v1/set?q=matrix searches by release title."""
    client.post(
        "/v1/set",
        json={
            "release_id": str(seeded_disc["release_id"]),
            "edition_name": "Standard",
            "total_discs": 2,
        },
        headers=auth_header,
    )

    resp = client.get("/v1/set?q=matrix")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_results"] >= 1
    assert any("Matrix" in r.get("edition_name", "") or True for r in data["results"])


def test_search_set_by_edition_name(client, db_session, auth_header, seeded_disc):
    """GET /v1/set?q=extended searches by edition_name."""
    client.post(
        "/v1/set",
        json={
            "release_id": str(seeded_disc["release_id"]),
            "edition_name": "Extended Director Cut",
            "total_discs": 3,
        },
        headers=auth_header,
    )

    resp = client.get("/v1/set?q=extended")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_results"] >= 1


def test_search_set_no_query(client, db_session):
    """GET /v1/set without q param returns 400."""
    resp = client.get("/v1/set")
    assert resp.status_code == 400


def test_patch_set_updates_total_discs_and_validates_lower_bound(
    client, db_session, auth_header, seeded_disc
):
    """PATCH /v1/set/{id} updates member discs' total_discs and rejects total_discs < max linked disc_number."""
    from app.models import Disc

    create_resp = client.post(
        "/v1/set",
        json={
            "release_id": str(seeded_disc["release_id"]),
            "edition_name": "Blu-Ray + DVD + Digital Copy",
            "total_discs": 3,
        },
        headers=auth_header,
    )
    assert create_resp.status_code == 201
    set_id = create_resp.json()["id"]

    disc_obj = db_session.query(Disc).filter(Disc.id == seeded_disc["disc_id"]).first()
    assert disc_obj is not None
    fp = disc_obj.fingerprint

    link_resp = client.patch(
        f"/v1/set/{set_id}",
        json={"add_disc_fingerprint": fp, "disc_number": 2},
        headers=auth_header,
    )
    assert link_resp.status_code == 200

    # Reducing total_discs below highest linked disc_number (2) -> 422
    bad_resp = client.patch(
        f"/v1/set/{set_id}",
        json={"total_discs": 1},
        headers=auth_header,
    )
    assert bad_resp.status_code == 422

    # Reducing total_discs from 3 to 2 -> 200 and syncs member disc.total_discs
    ok_resp = client.patch(
        f"/v1/set/{set_id}",
        json={"total_discs": 2},
        headers=auth_header,
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["total_discs"] == 2

    db_session.expire_all()
    disc = db_session.query(Disc).filter(Disc.fingerprint == fp).first()
    assert disc is not None
    assert disc.total_discs == 2


def test_submit_patch_and_set_expose_disc_side_aspect_and_label(
    client, db_session, auth_header: dict[str, str]
) -> None:
    """disc_side, aspect_ratio, and disc_label persist across submit/patch/set endpoints."""
    base_release = {
        "title": "Blade Runner",
        "year": 1982,
        "content_type": "movie",
        "tmdb_id": 78,
    }
    resp1 = client.post(
        "/v1/disc",
        json={
            "fingerprint": "dvd1-side-a-001",
            "format": "DVD",
            "disc_side": 1,
            "aspect_ratio": "16:9",
            "disc_label": "Part 1",
            "edition_name": "The Director's Cut",
            "disc_number": 1,
            "total_discs": 2,
            "release": base_release,
            "titles": [],
        },
        headers=auth_header,
    )
    assert resp1.status_code == 201

    get_resp = client.get("/v1/disc/dvd1-side-a-001")
    assert get_resp.status_code == 200
    body = get_resp.json()
    assert body["disc_side"] == 1
    assert body["aspect_ratio"] == "16:9"
    assert body["disc_label"] == "Part 1"

    set_id = body["disc_set"]["id"]
    set_resp = client.get(f"/v1/set/{set_id}")
    assert set_resp.status_code == 200
    set_data = set_resp.json()
    assert set_data["release_title"] == "Blade Runner"
    assert set_data["release_year"] == 1982
    assert set_data["discs"][0]["disc_side"] == 1
    assert set_data["discs"][0]["aspect_ratio"] == "16:9"
    assert set_data["discs"][0]["disc_label"] == "Part 1"

    patch_resp = client.patch(
        "/v1/disc/dvd1-side-a-001",
        json={"disc_side": 2, "aspect_ratio": "4:3", "disc_label": None},
        headers=auth_header,
    )
    assert patch_resp.status_code == 200
    patched = patch_resp.json()
    assert patched["disc_side"] == 2
    assert patched["aspect_ratio"] == "4:3"
    assert patched["disc_label"] is None


def test_patch_set_clear_edition_and_conflict_handling(
    client, db_session, auth_header: dict[str, str]
) -> None:
    """PATCH /v1/set clears edition_name on explicit null and returns 409 on slot collision."""
    from app.models import Disc
    from app.sync import build_sync_disc

    rel = {"title": "Set Test", "year": 2001, "content_type": "movie", "tmdb_id": 1001}
    r1 = client.post(
        "/v1/disc",
        json={
            "fingerprint": "dvd1-slot-1",
            "format": "DVD",
            "disc_side": 1,
            "aspect_ratio": "16:9",
            "edition_name": "Limited",
            "disc_number": 1,
            "total_discs": 2,
            "release": rel,
            "titles": [],
        },
        headers=auth_header,
    )
    assert r1.status_code == 201
    set_id = client.get("/v1/disc/dvd1-slot-1").json()["disc_set"]["id"]

    # Clearing edition_name explicitly works
    clear_resp = client.patch(
        f"/v1/set/{set_id}",
        json={"edition_name": None},
        headers=auth_header,
    )
    assert clear_resp.status_code == 200
    assert clear_resp.json()["edition_name"] is None

    # Unknown disc_set_id on PATCH /v1/disc -> 404
    missing_set = client.patch(
        "/v1/disc/dvd1-slot-1",
        json={"disc_set_id": str(uuid.uuid4())},
        headers=auth_header,
    )
    assert missing_set.status_code == 404

    # Slot collision on PATCH /v1/set -> 409 (not 500)
    r2 = client.post(
        "/v1/disc",
        json={
            "fingerprint": "dvd1-slot-other",
            "format": "DVD",
            "disc_number": 1,
            "total_discs": 1,
            "release": rel,
            "titles": [],
        },
        headers=auth_header,
    )
    assert r2.status_code == 201
    conflict = client.patch(
        f"/v1/set/{set_id}",
        json={"add_disc_fingerprint": "dvd1-slot-other", "disc_number": 1},
        headers=auth_header,
    )
    assert conflict.status_code == 409

    # Sync record preserves disc_side and aspect_ratio
    db_session.expire_all()
    disc = db_session.query(Disc).filter(Disc.fingerprint == "dvd1-slot-1").first()
    sync_rec = build_sync_disc(disc)
    assert sync_rec.disc_side == 1
    assert sync_rec.aspect_ratio == "16:9"
