"""Tests for Phase 2 Community Edit Voting (ADR-0003)."""

import uuid

from sqlalchemy.orm import Session

from app.auth.jwt import create_access_token
from app.models import Disc, DiscEdit, DiscVote, User
from tests.conftest import seed_test_disc


def _create_user(
    db: Session,
    username: str,
    role: str = "contributor",
    display_name: str | None = None,
) -> tuple[User, dict[str, str]]:
    user = User(
        username=username,
        email=f"{username}@example.com",
        display_name=display_name or username,
        email_verified=True,
        role=role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_access_token(user_id=user.id)
    return user, {"Authorization": f"Bearer {token}"}


def _seed_disputed_disc(
    db: Session,
    *,
    fingerprint: str = "dvd-ABC123-main",
    submitted_by_id: uuid.UUID | None = None,
) -> Disc:
    seed_test_disc(db, submitted_by_id=submitted_by_id, status="disputed")
    disc = db.query(Disc).filter(Disc.fingerprint == fingerprint).one()
    return disc


class TestVoteValidationAndAuth:
    def test_vote_requires_auth(self, client, db_session: Session) -> None:
        _seed_disputed_disc(db_session)
        resp = client.post("/v1/disc/dvd-ABC123-main/vote", json={"vote": "approve"})
        assert resp.status_code == 401

    def test_vote_nonexistent_disc_404(self, client, auth_header) -> None:
        resp = client.post(
            "/v1/disc/dvd-NOPE-000/vote",
            json={"vote": "approve"},
            headers=auth_header,
        )
        assert resp.status_code == 404
        assert resp.json()["error"] == "not_found"

    def test_get_votes_nonexistent_disc_404(self, client) -> None:
        resp = client.get("/v1/disc/dvd-NOPE-000/votes")
        assert resp.status_code == 404
        assert resp.json()["error"] == "not_found"

    def test_get_votes_empty_open_round(self, client, db_session: Session) -> None:
        _seed_disputed_disc(db_session)
        resp = client.get("/v1/disc/dvd-ABC123-main/votes")
        assert resp.status_code == 200
        body = resp.json()
        assert body["fingerprint"] == "dvd-ABC123-main"
        assert body["status"] == "disputed"
        assert body["quorum_required"] == 3
        assert body["weight_threshold"] == 4
        assert body["approve_count"] == 0
        assert body["reject_count"] == 0
        assert body["abstain_count"] == 0
        assert body["approve_weight"] == 0
        assert body["reject_weight"] == 0
        assert body["total_voters"] == 0
        assert body["auto_resolved"] is False
        assert body["resolved_action"] is None
        assert body["votes"] == []

    def test_vote_on_non_disputed_disc_409(
        self, client, db_session: Session, auth_header
    ) -> None:
        for status in ("unverified", "verified", "pending_identification"):
            fp = f"dvd-STATE-{status}"
            disc = Disc(fingerprint=fp, format="DVD", status=status)
            db_session.add(disc)
        db_session.commit()

        for status in ("unverified", "verified", "pending_identification"):
            resp = client.post(
                f"/v1/disc/dvd-STATE-{status}/vote",
                json={"vote": "approve"},
                headers=auth_header,
            )
            assert resp.status_code == 409
            assert resp.json()["error"] == "invalid_state"

    def test_vote_invalid_choice_or_rationale_422(
        self, client, db_session: Session, auth_header
    ) -> None:
        _seed_disputed_disc(db_session)
        resp = client.post(
            "/v1/disc/dvd-ABC123-main/vote",
            json={"vote": "invalid_choice"},
            headers=auth_header,
        )
        assert resp.status_code == 422

        resp2 = client.post(
            "/v1/disc/dvd-ABC123-main/vote",
            json={"vote": "approve", "rationale": "x" * 1001},
            headers=auth_header,
        )
        assert resp2.status_code == 422


class TestSelfVoteAndRoleWeights:
    def test_submitter_cannot_approve_own_disc_but_can_reject_or_abstain(
        self, client, db_session: Session, test_user, auth_header
    ) -> None:
        _seed_disputed_disc(db_session, submitted_by_id=test_user.id)

        # Approve is forbidden (403 self_vote_forbidden)
        resp = client.post(
            "/v1/disc/dvd-ABC123-main/vote",
            json={"vote": "approve", "rationale": "my own disc"},
            headers=auth_header,
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "self_vote_forbidden"

        # Abstain is allowed with weight 0
        resp_abstain = client.post(
            "/v1/disc/dvd-ABC123-main/vote",
            json={"vote": "abstain", "rationale": "conflict of interest"},
            headers=auth_header,
        )
        assert resp_abstain.status_code == 200
        body = resp_abstain.json()
        assert body["abstain_count"] == 1
        assert body["total_voters"] == 0
        assert body["votes"][0]["weight"] == 0

        # Reject is allowed
        resp_reject = client.post(
            "/v1/disc/dvd-ABC123-main/vote",
            json={"vote": "reject", "rationale": "uploaded wrong disc"},
            headers=auth_header,
        )
        assert resp_reject.status_code == 200
        body2 = resp_reject.json()
        assert body2["abstain_count"] == 0
        assert body2["reject_count"] == 1
        assert body2["reject_weight"] == 1
        assert body2["total_voters"] == 1

    def test_role_weights_and_abstain_excluded_from_quorum(
        self, client, db_session: Session
    ) -> None:
        _seed_disputed_disc(db_session)
        _, h_contrib = _create_user(db_session, "u_contrib", role="contributor")
        _, h_trusted = _create_user(db_session, "u_trusted", role="trusted")
        _, h_editor = _create_user(db_session, "u_editor", role="editor")
        _, h_admin = _create_user(db_session, "u_admin", role="admin")

        # 1 contributor abstain -> weight 0, not in total_voters
        r1 = client.post(
            "/v1/disc/dvd-ABC123-main/vote",
            json={"vote": "abstain", "rationale": "unsure"},
            headers=h_contrib,
        )
        assert r1.status_code == 200
        assert r1.json()["abstain_count"] == 1
        assert r1.json()["total_voters"] == 0
        assert r1.json()["votes"][0]["weight"] == 0

        # 1 trusted approve (weight 2) -> total_voters=1, not resolved
        r2 = client.post(
            "/v1/disc/dvd-ABC123-main/vote",
            json={"vote": "approve"},
            headers=h_trusted,
        )
        assert r2.status_code == 200
        assert r2.json()["approve_weight"] == 2
        assert r2.json()["total_voters"] == 1
        assert r2.json()["auto_resolved"] is False

        # 1 editor reject (weight 3) -> total_voters=2, not resolved
        r3 = client.post(
            "/v1/disc/dvd-ABC123-main/vote",
            json={"vote": "reject"},
            headers=h_editor,
        )
        assert r3.status_code == 200
        assert r3.json()["reject_weight"] == 3
        assert r3.json()["total_voters"] == 2
        assert r3.json()["auto_resolved"] is False

        # 1 admin approve (weight 3) -> total_voters=3, approve_weight=5, reject_weight=3 (< 2*3=6) -> stays disputed
        r4 = client.post(
            "/v1/disc/dvd-ABC123-main/vote",
            json={"vote": "approve"},
            headers=h_admin,
        )
        assert r4.status_code == 200
        b4 = r4.json()
        assert b4["approve_weight"] == 5
        assert b4["reject_weight"] == 3
        assert b4["total_voters"] == 3
        assert b4["abstain_count"] == 1
        assert b4["status"] == "disputed"
        assert b4["auto_resolved"] is False

        # Public GET returns the same open votes
        g = client.get("/v1/disc/dvd-ABC123-main/votes")
        assert g.status_code == 200
        assert len(g.json()["votes"]) == 4


class TestVoteUpsertAndConsensus:
    def test_upsert_re_evaluates_consensus_to_auto_approve(
        self, client, db_session: Session
    ) -> None:
        disc = _seed_disputed_disc(db_session)
        _, h1 = _create_user(db_session, "u1", role="trusted")      # 2
        _, h2 = _create_user(db_session, "u2", role="editor")       # 3
        _, h3 = _create_user(db_session, "u3", role="contributor")  # 1

        # u1=approve(2), u2=reject(3), u3=approve(1) => approve=3, reject=3 => stays disputed
        client.post("/v1/disc/dvd-ABC123-main/vote", json={"vote": "approve"}, headers=h1)
        client.post("/v1/disc/dvd-ABC123-main/vote", json={"vote": "reject"}, headers=h2)
        r3 = client.post(
            "/v1/disc/dvd-ABC123-main/vote", json={"vote": "approve"}, headers=h3
        )
        assert r3.status_code == 200
        assert r3.json()["status"] == "disputed"
        assert r3.json()["auto_resolved"] is False

        # u2 changes vote from reject(3) to approve(3) => approve=6, reject=0, voters=3 => auto-approve!
        r_flip = client.post(
            "/v1/disc/dvd-ABC123-main/vote",
            json={"vote": "approve", "rationale": "verified against retail disc"},
            headers=h2,
        )
        assert r_flip.status_code == 200
        body = r_flip.json()
        assert body["status"] == "verified"
        assert body["auto_resolved"] is True
        assert body["resolved_action"] == "verify"
        assert body["approve_count"] == 3
        assert body["reject_count"] == 0
        assert body["approve_weight"] == 6
        assert body["reject_weight"] == 0
        assert body["total_voters"] == 3
        assert len(body["votes"]) == 3  # upserted in place, not 4 rows

        db_session.expire_all()
        updated_disc = db_session.query(Disc).filter(Disc.id == disc.id).one()
        assert updated_disc.status == "verified"
        assert updated_disc.seq_num is not None and updated_disc.seq_num > 0

        # Open votes are now closed (resolved_at IS NOT NULL)
        open_votes = (
            db_session.query(DiscVote)
            .filter(DiscVote.disc_id == disc.id, DiscVote.resolved_at.is_(None))
            .all()
        )
        assert open_votes == []

        # DiscEdit audit row inserted
        edit = (
            db_session.query(DiscEdit)
            .filter(
                DiscEdit.disc_id == disc.id,
                DiscEdit.edit_type == "vote_resolve",
            )
            .one()
        )
        assert edit.field_changed == "status"
        assert edit.old_value == "disputed"
        assert edit.new_value == "verified"
        assert edit.edit_note is not None

        # GET /votes now returns empty open round
        g = client.get("/v1/disc/dvd-ABC123-main/votes")
        assert g.status_code == 200
        assert g.json()["votes"] == []
        assert g.json()["status"] == "verified"

    def test_auto_reject_consensus(self, client, db_session: Session) -> None:
        disc = _seed_disputed_disc(db_session)
        _, h1 = _create_user(db_session, "r1", role="trusted")      # 2
        _, h2 = _create_user(db_session, "r2", role="contributor")  # 1
        _, h3 = _create_user(db_session, "r3", role="contributor")  # 1

        client.post("/v1/disc/dvd-ABC123-main/vote", json={"vote": "reject"}, headers=h1)
        client.post("/v1/disc/dvd-ABC123-main/vote", json={"vote": "reject"}, headers=h2)
        r3 = client.post(
            "/v1/disc/dvd-ABC123-main/vote", json={"vote": "reject"}, headers=h3
        )
        assert r3.status_code == 200
        body = r3.json()
        assert body["status"] == "unverified"
        assert body["auto_resolved"] is True
        assert body["resolved_action"] == "reject"
        assert body["reject_weight"] == 4
        assert body["total_voters"] == 3

        db_session.expire_all()
        updated_disc = db_session.query(Disc).filter(Disc.id == disc.id).one()
        assert updated_disc.status == "unverified"
        assert updated_disc.seq_num is not None and updated_disc.seq_num > 0

        edit = (
            db_session.query(DiscEdit)
            .filter(
                DiscEdit.disc_id == disc.id,
                DiscEdit.edit_type == "vote_resolve",
            )
            .one()
        )
        assert edit.old_value == "disputed"
        assert edit.new_value == "unverified"


class TestRoundsAndModeratorResolve:
    def test_moderator_resolve_closes_round_and_redispute_opens_round_2(
        self, client, db_session: Session
    ) -> None:
        disc = _seed_disputed_disc(db_session)
        u1, h1 = _create_user(db_session, "m_contrib", role="contributor")
        _, h_mod = _create_user(db_session, "m_trusted", role="trusted")

        # Cast a vote in round 1
        r1 = client.post(
            "/v1/disc/dvd-ABC123-main/vote",
            json={"vote": "approve", "rationale": "round 1 vote"},
            headers=h1,
        )
        assert r1.status_code == 200
        assert r1.json()["approve_count"] == 1

        # Moderator fast-path resolves the dispute
        res = client.post(
            "/v1/disc/dvd-ABC123-main/resolve",
            json={"action": "verify", "reason": "mod checked"},
            headers=h_mod,
        )
        assert res.status_code == 200

        # Open votes are now closed
        g1 = client.get("/v1/disc/dvd-ABC123-main/votes")
        assert g1.status_code == 200
        assert g1.json()["votes"] == []

        # Re-dispute the disc
        disp = client.post(
            "/v1/disc/dvd-ABC123-main/dispute",
            json={"reason": "new evidence found"},
            headers=h_mod,
        )
        assert disp.status_code == 200
        assert disp.json()["status"] == "disputed"

        # Same user can vote again in round 2!
        r2 = client.post(
            "/v1/disc/dvd-ABC123-main/vote",
            json={"vote": "reject", "rationale": "round 2 vote"},
            headers=h1,
        )
        assert r2.status_code == 200
        assert r2.json()["reject_count"] == 1
        assert r2.json()["approve_count"] == 0

        votes = (
            db_session.query(DiscVote)
            .filter(DiscVote.disc_id == disc.id, DiscVote.user_id == u1.id)
            .order_by(DiscVote.dispute_round.asc())
            .all()
        )
        assert len(votes) == 2
        assert votes[0].dispute_round == 1
        assert votes[0].resolved_at is not None
        assert votes[1].dispute_round == 2
        assert votes[1].resolved_at is None


class TestAdminSelfVoteOverride:
    def test_admin_self_approve_allowed(self, client, db_session: Session) -> None:
        admin, h_admin = _create_user(db_session, "admin_owner", role="admin")
        _seed_disputed_disc(db_session, submitted_by_id=admin.id)

        resp = client.post(
            "/v1/disc/dvd-ABC123-main/vote",
            json={"vote": "approve", "rationale": "admin override"},
            headers=h_admin,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["approve_count"] == 1
        assert body["approve_weight"] > 0

    def test_non_admin_self_approve_still_forbidden(
        self, client, db_session: Session
    ) -> None:
        trusted, h_trusted = _create_user(db_session, "trusted_owner", role="trusted")
        _seed_disputed_disc(db_session, submitted_by_id=trusted.id)

        resp = client.post(
            "/v1/disc/dvd-ABC123-main/vote",
            json={"vote": "approve"},
            headers=h_trusted,
        )
        assert resp.status_code == 403
        assert resp.json()["error"] == "self_vote_forbidden"
