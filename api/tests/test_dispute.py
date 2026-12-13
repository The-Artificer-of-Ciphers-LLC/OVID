"""Tests for dispute resolution — GET /v1/disc/disputed, POST /v1/disc/{fp}/resolve."""

import json
import uuid

import pytest
from sqlalchemy.orm import Session

from app.models import Disc, DiscEdit, DiscRelease, Release, User
from tests.conftest import seed_test_disc


# ---------------------------------------------------------------------------
# Helper payloads
# ---------------------------------------------------------------------------
VALID_PAYLOAD = {
    "fingerprint": "dvd-DISPUTE-test",
    "format": "DVD",
    "region_code": "1",
    "release": {
        "title": "Test Movie A",
        "year": 2020,
        "content_type": "movie",
        "tmdb_id": 1000,
    },
    "titles": [],
}


# ---------------------------------------------------------------------------
# GET /v1/disc/disputed
# ---------------------------------------------------------------------------
class TestListDisputed:
    def test_list_disputed_empty(self, client) -> None:
        """No disputed discs → 200 with empty results list, total=0."""
        resp = client.get("/v1/disc/disputed")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 0
        assert body["results"] == []
        assert "request_id" in body

    def test_list_disputed_with_disc(self, client, db_session: Session) -> None:
        """Seed a disc, force status to 'disputed' → GET /v1/disc/disputed shows it."""
        release = Release(
            title="Disputed Movie",
            year=2021,
            content_type="movie",
        )
        db_session.add(release)
        db_session.flush()

        disc = Disc(
            fingerprint="dvd-DISPUTED-001",
            format="DVD",
            status="disputed",
        )
        db_session.add(disc)
        db_session.flush()

        db_session.execute(
            DiscRelease.__table__.insert().values(
                disc_id=disc.id, release_id=release.id
            )
        )
        db_session.commit()

        resp = client.get("/v1/disc/disputed")
        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == 1
        assert len(body["results"]) == 1
        assert body["results"][0]["fingerprint"] == "dvd-DISPUTED-001"
        assert body["results"][0]["status"] == "disputed"


# ---------------------------------------------------------------------------
# submit_disc stores conflict data in DiscEdit.new_value
# ---------------------------------------------------------------------------
class TestSubmitStoresConflictData:
    def test_submit_stores_conflict_data(
        self, client, db_session: Session, test_user, second_auth_header
    ) -> None:
        """Submit same fingerprint twice with different release titles,
        against an UNVERIFIED disc (the legitimate flag_dispute path per
        VERIFY-02 A2) → DiscEdit with edit_type='disputed' has new_value
        as valid JSON containing the second submission's release data.
        """
        seed_test_disc(db_session, submitted_by_id=test_user.id, status="unverified")
        conflicting_payload = {
            "fingerprint": "dvd-ABC123-main",
            "format": "DVD",
            "release": {
                "title": "Wrong Movie Title",
                "year": 1999,
                "content_type": "movie",
                "tmdb_id": 99999,
            },
            "titles": [],
        }
        resp = client.post(
            "/v1/disc", json=conflicting_payload, headers=second_auth_header
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "disputed"

        # Find the DiscEdit with edit_type='disputed'
        disc = (
            db_session.query(Disc)
            .filter(Disc.fingerprint == "dvd-ABC123-main")
            .first()
        )
        edit = (
            db_session.query(DiscEdit)
            .filter(
                DiscEdit.disc_id == disc.id,
                DiscEdit.edit_type == "disputed",
            )
            .first()
        )
        assert edit is not None
        assert edit.new_value is not None

        conflict_data = json.loads(edit.new_value)
        assert conflict_data["title"] == "Wrong Movie Title"
        assert conflict_data["tmdb_id"] == 99999


# ---------------------------------------------------------------------------
# POST /v1/disc/{fingerprint}/resolve
# ---------------------------------------------------------------------------
class TestResolveDispute:
    def _seed_disputed_disc(self, db_session: Session) -> Disc:
        """Helper: create a disc in 'disputed' status."""
        release = Release(
            title="Disputed Resolve Movie",
            year=2022,
            content_type="movie",
        )
        db_session.add(release)
        db_session.flush()

        disc = Disc(
            fingerprint="dvd-RESOLVE-test",
            format="DVD",
            status="disputed",
        )
        db_session.add(disc)
        db_session.flush()

        db_session.execute(
            DiscRelease.__table__.insert().values(
                disc_id=disc.id, release_id=release.id
            )
        )
        db_session.commit()
        return disc

    def test_resolve_verify_as_trusted(
        self, client, db_session: Session, trusted_auth_header
    ) -> None:
        """POST resolve {"action":"verify"} with trusted user → 200, disc verified."""
        disc = self._seed_disputed_disc(db_session)

        resp = client.post(
            f"/v1/disc/{disc.fingerprint}/resolve",
            json={"action": "verify"},
            headers=trusted_auth_header,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "verified"
        assert body["message"] == "Dispute resolved"

        # Verify disc status in DB
        db_session.expire_all()
        updated = db_session.query(Disc).filter(Disc.id == disc.id).first()
        assert updated.status == "verified"

        # Verify DiscEdit with edit_type='resolve' exists
        edit = (
            db_session.query(DiscEdit)
            .filter(DiscEdit.disc_id == disc.id, DiscEdit.edit_type == "resolve")
            .first()
        )
        assert edit is not None
        assert "marked verified" in edit.edit_note

    def test_resolve_reject_as_trusted(
        self, client, db_session: Session, trusted_auth_header
    ) -> None:
        """POST resolve {"action":"reject"} → disc status is 'unverified'."""
        disc = self._seed_disputed_disc(db_session)

        resp = client.post(
            f"/v1/disc/{disc.fingerprint}/resolve",
            json={"action": "reject"},
            headers=trusted_auth_header,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "unverified"

        db_session.expire_all()
        updated = db_session.query(Disc).filter(Disc.id == disc.id).first()
        assert updated.status == "unverified"

    def test_resolve_as_contributor_forbidden(
        self, client, db_session: Session, auth_header
    ) -> None:
        """POST resolve with regular contributor auth_header → 403."""
        disc = self._seed_disputed_disc(db_session)

        resp = client.post(
            f"/v1/disc/{disc.fingerprint}/resolve",
            json={"action": "verify"},
            headers=auth_header,
        )
        assert resp.status_code == 403
        body = resp.json()
        assert body["error"] == "forbidden"

    def test_resolve_nonexistent_disc(
        self, client, trusted_auth_header
    ) -> None:
        """POST /v1/disc/dvd1-nonexistent/resolve → 404."""
        resp = client.post(
            "/v1/disc/dvd1-nonexistent/resolve",
            json={"action": "verify"},
            headers=trusted_auth_header,
        )
        assert resp.status_code == 404
        body = resp.json()
        assert body["error"] == "not_found"

    def test_resolve_own_unverified_disc_rejected(
        self, client, db_session: Session, trusted_user, trusted_auth_header
    ) -> None:
        """W6: an elevated-role user must not be able to /resolve their OWN
        merely-UNVERIFIED disc straight to verified. (unverified, verified)
        is a LEGAL transition in general (the normal two-contributor
        auto-verify path uses it), so resolve_dispute must require the disc
        to actually be disputed first — otherwise /resolve bypasses
        structural_match, the anti-Sybil gate, and the self-confirm check
        entirely, for the resolver's own submission.
        """
        seeded = seed_test_disc(
            db_session, submitted_by_id=trusted_user.id, status="unverified"
        )
        resp = client.post(
            "/v1/disc/dvd-ABC123-main/resolve",
            json={"action": "verify"},
            headers=trusted_auth_header,
        )
        assert resp.status_code == 409
        body = resp.json()
        assert body["error"] == "invalid_state"

        db_session.expire_all()
        disc = db_session.query(Disc).filter(Disc.id == seeded["disc_id"]).first()
        assert disc.status == "unverified"

    def test_resolve_non_disputed_disc(
        self, client, db_session: Session, seeded_disc, trusted_auth_header
    ) -> None:
        """Seed a verified disc, POST resolve → 409."""
        resp = client.post(
            "/v1/disc/dvd-ABC123-main/resolve",
            json={"action": "verify"},
            headers=trusted_auth_header,
        )
        assert resp.status_code == 409
        body = resp.json()
        assert body["error"] == "invalid_state"

    def test_resolve_assigns_seq_num(
        self, client, db_session: Session, trusted_auth_header
    ) -> None:
        """After resolve, disc.seq_num is not None and > 0."""
        disc = self._seed_disputed_disc(db_session)

        client.post(
            f"/v1/disc/{disc.fingerprint}/resolve",
            json={"action": "verify"},
            headers=trusted_auth_header,
        )

        db_session.expire_all()
        updated = db_session.query(Disc).filter(Disc.id == disc.id).first()
        assert updated.seq_num is not None
        assert updated.seq_num > 0

    def test_submitter_self_reject_revert_to_unverified(
        self, client, db_session: Session, test_user, auth_header
    ) -> None:
        """Original submitter can reject (revert to unverified) their own disputed disc."""
        seeded = seed_test_disc(
            db_session, submitted_by_id=test_user.id, status="disputed"
        )
        resp = client.post(
            "/v1/disc/dvd-ABC123-main/resolve",
            json={"action": "reject", "reason": "Bad import fixed"},
            headers=auth_header,
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "unverified"

        db_session.expire_all()
        updated = db_session.query(Disc).filter(Disc.id == seeded["disc_id"]).one()
        assert updated.status == "unverified"

        edit = (
            db_session.query(DiscEdit)
            .filter(
                DiscEdit.disc_id == updated.id,
                DiscEdit.edit_type == "resolve",
            )
            .one()
        )
        assert "Bad import fixed" in (edit.edit_note or "")

    def test_submitter_self_verify_still_forbidden(
        self, client, db_session: Session, test_user, auth_header
    ) -> None:
        """Original non-trusted submitter cannot verify their own disputed disc."""
        seed_test_disc(db_session, submitted_by_id=test_user.id, status="disputed")
        resp = client.post(
            "/v1/disc/dvd-ABC123-main/resolve",
            json={"action": "verify"},
            headers=auth_header,
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "forbidden"


class TestUnverifiedTitlesVisibility:
    def test_owner_and_admin_see_unverified_titles_others_redacted(
        self, client, db_session: Session, test_user, auth_header
    ) -> None:
        from app.auth.jwt import create_access_token

        seed_test_disc(db_session, submitted_by_id=test_user.id, status="unverified")

        other = User(
            username="other_viewer",
            email="other_viewer@example.com",
            display_name="Other",
            email_verified=True,
            role="contributor",
        )
        admin = User(
            username="admin_viewer",
            email="admin_viewer@example.com",
            display_name="Admin",
            email_verified=True,
            role="admin",
        )
        db_session.add_all([other, admin])
        db_session.commit()
        db_session.refresh(other)
        db_session.refresh(admin)

        other_header = {"Authorization": f"Bearer {create_access_token(user_id=other.id)}"}
        admin_header = {"Authorization": f"Bearer {create_access_token(user_id=admin.id)}"}

        # Anonymous caller gets redacted titles
        anon_resp = client.get("/v1/disc/dvd-ABC123-main")
        assert anon_resp.status_code == 200
        assert anon_resp.json()["titles"] == []

        # Other user gets redacted titles
        other_resp = client.get("/v1/disc/dvd-ABC123-main", headers=other_header)
        assert other_resp.status_code == 200
        assert other_resp.json()["titles"] == []

        # Original submitter sees unverified titles
        owner_resp = client.get("/v1/disc/dvd-ABC123-main", headers=auth_header)
        assert owner_resp.status_code == 200
        assert len(owner_resp.json()["titles"]) > 0

        # Admin sees unverified titles
        admin_resp = client.get("/v1/disc/dvd-ABC123-main", headers=admin_header)
        assert admin_resp.status_code == 200
        assert len(admin_resp.json()["titles"]) > 0
