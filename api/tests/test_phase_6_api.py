"""Phase 6 API completeness tests: search disc links, PATCH disc, POST dispute, PATCH set, edit usernames, WR-01, IN-01."""

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import seed_test_disc_set


def test_search_returns_linked_disc_summaries(client: TestClient, seeded_disc: dict) -> None:
    resp = client.get("/v1/search?q=Matrix")
    assert resp.status_code == 200
    results = resp.json()["results"]
    assert len(results) == 1
    assert results[0]["disc_count"] == 1
    assert results[0]["discs"][0]["fingerprint"] == "dvd-ABC123-main"


def test_patch_disc_updates_fields_and_records_edit_history_with_username(
    client: TestClient, seeded_disc: dict, trusted_auth_header: dict, trusted_user
) -> None:
    patch_resp = client.patch(
        "/v1/disc/dvd-ABC123-main",
        json={"edition_name": "Criterion Collection", "region_code": "A", "edit_note": "Fix edition"},
        headers=trusted_auth_header,
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["edition_name"] == "Criterion Collection"
    assert patch_resp.json()["region_code"] == "A"

    edits_resp = client.get("/v1/disc/dvd-ABC123-main/edits")
    assert edits_resp.status_code == 200
    edits = edits_resp.json()["edits"]
    assert len(edits) >= 2
    assert edits[0]["username"] == trusted_user.username
    assert edits[0]["display_name"] == trusted_user.display_name


def test_flag_dispute_and_resolve_with_reason_and_conflict_data(
    client: TestClient, seeded_disc: dict, auth_header: dict, trusted_auth_header: dict
) -> None:
    flag_resp = client.post(
        "/v1/disc/dvd-ABC123-main/dispute",
        json={"reason": "Wrong region code on back cover"},
        headers=auth_header,
    )
    assert flag_resp.status_code == 200
    assert flag_resp.json()["status"] == "disputed"

    lookup = client.get("/v1/disc/dvd-ABC123-main")
    assert lookup.status_code == 200
    assert lookup.json()["conflict_data"]["reason"] == "Wrong region code on back cover"

    resolve = client.post(
        "/v1/disc/dvd-ABC123-main/resolve",
        json={"action": "verify", "reason": "Confirmed against scan"},
        headers=trusted_auth_header,
    )
    assert resolve.status_code == 200
    assert resolve.json()["status"] == "verified"


def test_patch_set_links_existing_disc(
    client: TestClient, db_session: Session, seeded_disc: dict, auth_header: dict
) -> None:
    set_id = seed_test_disc_set(db_session, seeded_disc["release_id"], edition_name="Box", total_discs=3)
    resp = client.patch(
        f"/v1/set/{set_id}",
        json={"edition_name": "Ultimate Box", "add_disc_fingerprint": "dvd-ABC123-main", "disc_number": 2},
        headers=auth_header,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["edition_name"] == "Ultimate Box"
    assert len(data["discs"]) == 1
    assert data["discs"][0]["disc_number"] == 2


def test_register_disc_writes_audit_row_and_chapter_index_upper_bound(
    client: TestClient, auth_header: dict
) -> None:
    reg = client.post(
        "/v1/disc/register",
        json={"fingerprint": "dvd1-0123456789abcdef0123456789abcdef01234567", "format": "DVD"},
        headers=auth_header,
    )
    assert reg.status_code == 201
    edits = client.get("/v1/disc/dvd1-0123456789abcdef0123456789abcdef01234567/edits").json()["edits"]
    assert len(edits) == 1
    assert edits[0]["edit_type"] == "register"

    bad = client.post(
        "/v1/disc",
        json={
            "fingerprint": "dvd1-fedcba9876543210fedcba9876543210fedcba98",
            "format": "DVD",
            "release": {"title": "Test", "year": 2020, "content_type": "movie"},
            "titles": [{"title_index": 0, "chapters": [{"chapter_index": 0, "name": "Too low"}]}],
        },
        headers=auth_header,
    )
    assert bad.status_code == 422
