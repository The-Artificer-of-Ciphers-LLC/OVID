"""Unit and 2-node E2E integration tests for Phase 4 Federated Node Mode (ADR-0004)."""

from __future__ import annotations

import logging
import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.auth.jwt import create_access_token
from app.database import Base
from app.deps import get_db
from app.federation import (
    enqueue_federated_submission,
    get_source_node_id,
    push_federated_outbox,
)
from app.middleware import RequestIdMiddleware
from app.models import Disc, FederationOutbox, GlobalSeq, SyncState, User
from app.rate_limit import limiter
from app.routes.disc import router as disc_router
from app.routes.federation import router as federation_router
from app.routes.sync import router as sync_router
from main import app
from scripts import sync as sync_daemon


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _disc_payload(
    fingerprint: str = "dvdread1-fed-001",
    title: str = "Federated Test Movie",
    year: int = 2024,
) -> dict[str, Any]:
    return {
        "fingerprint": fingerprint,
        "format": "dvd",
        "region_code": "1",
        "disc_label": "FED_TEST",
        "release": {
            "title": title,
            "year": year,
            "content_type": "movie",
        },
        "titles": [
            {
                "title_index": 1,
                "duration_secs": 5400,
                "chapter_count": 12,
                "is_main_feature": True,
                "audio_tracks": [
                    {
                        "track_index": 0,
                        "language_code": "en",
                        "codec": "ac3",
                        "channels": 6,
                        "is_default": True,
                    }
                ],
                "subtitle_tracks": [],
                "chapters": [],
            }
        ],
    }


def _make_user(
    db: Session,
    *,
    username: str,
    role: str = "contributor",
    user_id: uuid.UUID | None = None,
) -> User:
    user = User(
        id=user_id or uuid.uuid4(),
        username=username,
        email=f"{username}@example.test",
        role=role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _auth_header(user: User) -> dict[str, str]:
    token = create_access_token(user_id=user.id)
    return {"Authorization": f"Bearer {token}"}


def _make_isolated_db():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    with SessionLocal() as db:
        db.add(GlobalSeq(id=1, current_seq=0))
        db.commit()
    return engine, SessionLocal


def _build_canonical_app(SessionLocal) -> FastAPI:
    canon = FastAPI()
    canon.add_middleware(RequestIdMiddleware)
    canon.state.limiter = limiter
    canon.include_router(disc_router)
    canon.include_router(sync_router)

    def _get_canon_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    canon.dependency_overrides[get_db] = _get_canon_db
    return canon


class _CanonicalBridgeClient(TestClient):
    """Routes sync_daemon / push_federated_outbox requests to an in-process canonical FastAPI app."""

    def __init__(self, canonical_app: FastAPI, monkeypatch: pytest.MonkeyPatch):
        super().__init__(canonical_app, base_url="http://canonical.test")
        self._monkeypatch = monkeypatch

    def request(self, method: str, url: str | httpx.URL, **kwargs: Any) -> httpx.Response:
        # Canonical node runs in OVID_MODE=canonical so it does not enqueue its own outbox.
        import os

        old_mode = os.environ.get("OVID_MODE")
        os.environ["OVID_MODE"] = "canonical"
        try:
            return super().request(method, url, **kwargs)
        finally:
            if old_mode is None:
                os.environ.pop("OVID_MODE", None)
            else:
                os.environ["OVID_MODE"] = old_mode


# ---------------------------------------------------------------------------
# Unit tests: enqueue, RBAC, mode gate, retry/dismiss, parity skip, User-Agent
# ---------------------------------------------------------------------------

def test_enqueue_only_in_federated_mode(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
):
    user = _make_user(db_session, username="contrib_standalone", role="contributor")

    # Standalone mode (default) -> no outbox row
    monkeypatch.setenv("OVID_MODE", "standalone")
    resp = client.post(
        "/v1/disc",
        json=_disc_payload("dvdread1-standalone-1"),
        headers=_auth_header(user),
    )
    assert resp.status_code == 201
    assert db_session.query(FederationOutbox).count() == 0

    # Federated mode -> disc persisted AND outbox row created
    monkeypatch.setenv("OVID_MODE", "federated")
    resp2 = client.post(
        "/v1/disc",
        json=_disc_payload("dvdread1-federated-1"),
        headers=_auth_header(user),
    )
    assert resp2.status_code == 201

    outbox_rows = db_session.query(FederationOutbox).all()
    assert len(outbox_rows) == 1
    row = outbox_rows[0]
    assert row.fingerprint == "dvdread1-federated-1"
    assert row.status == "pending"
    assert row.source_node_id.startswith("local_")
    assert row.disc_id is not None

    install_uuid_row = (
        db_session.query(SyncState).filter(SyncState.key == "install_uuid").first()
    )
    assert install_uuid_row is not None
    assert row.source_node_id == f"local_{install_uuid_row.value}"


def test_outbox_endpoints_rbac_and_mode_gate(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
):
    contrib = _make_user(db_session, username="fed_contrib", role="contributor")
    trusted = _make_user(db_session, username="fed_trusted", role="trusted")
    editor = _make_user(db_session, username="fed_editor", role="editor")
    admin = _make_user(db_session, username="fed_admin", role="admin")

    # Non-federated -> 404 federation_disabled (even unauthenticated)
    monkeypatch.setenv("OVID_MODE", "standalone")
    r_disabled = client.get("/v1/federation/outbox")
    assert r_disabled.status_code == 404
    assert r_disabled.json()["detail"]["error"] == "federation_disabled"

    r_disabled_auth = client.get(
        "/v1/federation/outbox", headers=_auth_header(admin)
    )
    assert r_disabled_auth.status_code == 404

    # Federated mode -> 401 unauthenticated, 403 for contributor/trusted, 200 for editor/admin
    monkeypatch.setenv("OVID_MODE", "federated")
    assert client.get("/v1/federation/outbox").status_code == 401

    r_contrib = client.get(
        "/v1/federation/outbox", headers=_auth_header(contrib)
    )
    assert r_contrib.status_code == 403
    assert r_contrib.json()["error"] == "forbidden"

    r_trusted = client.get(
        "/v1/federation/outbox", headers=_auth_header(trusted)
    )
    assert r_trusted.status_code == 403

    r_editor = client.get(
        "/v1/federation/outbox", headers=_auth_header(editor)
    )
    assert r_editor.status_code == 200
    body = r_editor.json()
    assert body["mode"] == "federated"
    assert body["source_node_id"].startswith("local_")
    assert body["total"] == 0
    assert body["items"] == []

    r_admin = client.get(
        "/v1/federation/outbox", headers=_auth_header(admin)
    )
    assert r_admin.status_code == 200


def test_outbox_retry_and_dismiss(
    client: TestClient, db_session: Session, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("OVID_MODE", "federated")
    editor = _make_user(db_session, username="fed_editor2", role="editor")

    item = enqueue_federated_submission(
        db_session,
        disc_id=None,
        fingerprint="dvdread1-conflict-1",
        payload=_disc_payload("dvdread1-conflict-1"),
    )
    assert item is not None
    item.status = "conflict"
    item.upstream_status_code = 409
    item.last_error = "Disc already exists"
    db_session.commit()

    # Retry transitions conflict -> pending and clears last_error
    r_retry = client.post(
        f"/v1/federation/outbox/{item.id}/retry",
        headers=_auth_header(editor),
    )
    assert r_retry.status_code == 200
    assert r_retry.json()["status"] == "pending"
    assert r_retry.json()["last_error"] is None

    # Retrying a pending item returns 409 invalid_state
    r_retry_again = client.post(
        f"/v1/federation/outbox/{item.id}/retry",
        headers=_auth_header(editor),
    )
    assert r_retry_again.status_code == 409
    assert r_retry_again.json()["error"] == "invalid_state"

    # Put back into conflict, then dismiss
    db_session.refresh(item)
    item.status = "conflict"
    db_session.commit()

    r_dismiss = client.post(
        f"/v1/federation/outbox/{item.id}/dismiss",
        headers=_auth_header(editor),
    )
    assert r_dismiss.status_code == 200
    assert r_dismiss.json()["status"] == "dismissed"

    # Dismissing again returns 409 invalid_state
    r_dismiss_again = client.post(
        f"/v1/federation/outbox/{item.id}/dismiss",
        headers=_auth_header(editor),
    )
    assert r_dismiss_again.status_code == 409

    # Missing item -> 404
    r_missing = client.post(
        f"/v1/federation/outbox/{uuid.uuid4()}/retry",
        headers=_auth_header(editor),
    )
    assert r_missing.status_code == 404


def test_push_conflict_and_transient_retry(
    db_session: Session, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    monkeypatch.setenv("OVID_MODE", "federated")
    secret_token = "super-secret-upstream-token-xyz"
    monkeypatch.setenv("SYNC_UPSTREAM_TOKEN", secret_token)

    item_disputed = enqueue_federated_submission(
        db_session,
        disc_id=None,
        fingerprint="dvdread1-disputed-1",
        payload=_disc_payload("dvdread1-disputed-1"),
    )
    item_transient = enqueue_federated_submission(
        db_session,
        disc_id=None,
        fingerprint="dvdread1-transient-1",
        payload=_disc_payload("dvdread1-transient-1"),
    )
    assert item_disputed is not None and item_transient is not None
    db_session.commit()

    call_count = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        call_count["n"] += 1
        assert request.headers.get("Authorization") == f"Bearer {secret_token}"
        if call_count["n"] == 1:
            return httpx.Response(
                200,
                json={"status": "disputed", "message": "Metadata conflict"},
            )
        return httpx.Response(503, json={"message": "Upstream unavailable"})

    transport = httpx.MockTransport(handler)
    with caplog.at_level(logging.INFO):
        with httpx.Client(transport=transport) as mock_client:
            stats = push_federated_outbox(
                "http://canonical.test", db_session, client=mock_client
            )

    assert stats == {"pushed": 2, "synced": 0, "conflict": 1, "failed": 1}

    db_session.refresh(item_disputed)
    db_session.refresh(item_transient)
    assert item_disputed.status == "conflict"
    assert item_disputed.upstream_status_code == 200
    assert item_disputed.last_error == "Metadata conflict"

    assert item_transient.status == "pending"
    assert item_transient.attempts == 1
    assert item_transient.upstream_status_code == 503
    assert item_transient.last_error == "Upstream unavailable"

    # CodeQL safety: token must never appear in logs
    assert secret_token not in caplog.text


def test_sync_daemon_federated_ua_and_parity_skip(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
):
    assert sync_daemon.__version__ == "0.4.3"

    monkeypatch.setenv("OVID_MODE", "mirror")
    with sync_daemon._sync_client(db_session) as c_mirror:
        assert "ovid-sync-daemon/0.4.3 (mirror;" in c_mirror.headers["User-Agent"]

    monkeypatch.setenv("OVID_MODE", "federated")
    with sync_daemon._sync_client(db_session) as c_fed:
        assert "ovid-sync-daemon/0.4.3 (federated;" in c_fed.headers["User-Agent"]

    # Parity drift-freeze must be skipped while outbox has pending/conflict items
    item = enqueue_federated_submission(
        db_session,
        disc_id=None,
        fingerprint="dvdread1-parity-1",
        payload=_disc_payload("dvdread1-parity-1"),
    )
    assert item is not None
    db_session.commit()

    head_counts = {"discs": 999, "titles": 999, "chapters": 999}
    for _ in range(5):
        res = sync_daemon.check_parity(db_session, head_counts)
        assert res == "skipped"
    assert sync_daemon.get_frozen_reason(db_session) is None


# ---------------------------------------------------------------------------
# 2-Node E2E integration tests (Federated Node <-> Canonical Node)
# ---------------------------------------------------------------------------

def test_two_node_e2e_submit_push_and_downstream_sync(
    monkeypatch: pytest.MonkeyPatch,
):
    canon_engine, CanonSession = _make_isolated_db()
    fed_engine, FedSession = _make_isolated_db()
    canon_app = _build_canonical_app(CanonSession)

    # Create matching contributor users on both nodes (or upstream token user on canonical)
    with CanonSession() as cdb:
        canon_user = _make_user(cdb, username="alice_canon", role="contributor")
        canon_token = create_access_token(user_id=canon_user.id)

    with FedSession() as fdb:
        fed_user = _make_user(fdb, username="alice_fed", role="contributor")
        fed_editor = _make_user(fdb, username="ed_fed", role="editor")
        fed_user_headers = _auth_header(fed_user)
        fed_editor_headers = _auth_header(fed_editor)

    # Build federated FastAPI client pointing at fed_engine
    fed_app = FastAPI()
    fed_app.add_middleware(RequestIdMiddleware)
    fed_app.state.limiter = limiter
    fed_app.include_router(disc_router)
    fed_app.include_router(federation_router)

    def _get_fed_db():
        db = FedSession()
        try:
            yield db
        finally:
            db.close()

    fed_app.dependency_overrides[get_db] = _get_fed_db

    monkeypatch.setenv("OVID_MODE", "federated")
    monkeypatch.setenv("SYNC_UPSTREAM_TOKEN", canon_token)

    with TestClient(fed_app) as fed_client:
        # 1. Submit disc on Federated Node
        r_sub = fed_client.post(
            "/v1/disc",
            json=_disc_payload("dvdread1-e2e-001", title="E2E Movie"),
            headers=fed_user_headers,
        )
        assert r_sub.status_code == 201
        assert r_sub.json()["status"] == "unverified"

        # Verify outbox has 1 pending item
        r_outbox = fed_client.get(
            "/v1/federation/outbox", headers=fed_editor_headers
        )
        assert r_outbox.status_code == 200
        assert r_outbox.json()["pending_count"] == 1

    # 2. Run federated sync_once (push -> canonical 201 -> downstream sync pull)
    with FedSession() as fdb, _CanonicalBridgeClient(canon_app, monkeypatch) as bridge:
        applied = sync_daemon.sync_once("http://canonical.test", fdb, client=bridge)
        assert applied >= 1

        outbox = fdb.query(FederationOutbox).one()
        assert outbox.status == "synced"
        assert outbox.upstream_status_code == 201
        assert outbox.synced_at is not None

        fed_disc = fdb.query(Disc).filter(Disc.fingerprint == "dvdread1-e2e-001").one()
        assert fed_disc.status == "unverified"

    with CanonSession() as cdb:
        canon_disc = cdb.query(Disc).filter(Disc.fingerprint == "dvdread1-e2e-001").one()
        assert canon_disc.status == "unverified"

    # 3. 2nd-contributor confirmation on Federated Node -> push -> canonical verified -> downstream sync
    with CanonSession() as cdb:
        canon_user2 = _make_user(cdb, username="bob_canon", role="contributor")
        canon_token2 = create_access_token(user_id=canon_user2.id)
    with FedSession() as fdb:
        fed_user2 = _make_user(fdb, username="bob_fed", role="contributor")
        fed_user2_headers = _auth_header(fed_user2)

    monkeypatch.setenv("SYNC_UPSTREAM_TOKEN", canon_token2)

    with TestClient(fed_app) as fed_client:
        r_confirm = fed_client.post(
            "/v1/disc",
            json=_disc_payload("dvdread1-e2e-001", title="E2E Movie"),
            headers=fed_user2_headers,
        )
        assert r_confirm.status_code == 200
        assert r_confirm.json()["status"] == "verified"

    with FedSession() as fdb, _CanonicalBridgeClient(canon_app, monkeypatch) as bridge:
        sync_daemon.sync_once("http://canonical.test", fdb, client=bridge)

        outbox_rows = (
            fdb.query(FederationOutbox)
            .order_by(FederationOutbox.created_at.asc())
            .all()
        )
        assert len(outbox_rows) == 2
        assert all(r.status == "synced" for r in outbox_rows)
        assert outbox_rows[1].upstream_status_code == 200

        fed_disc = fdb.query(Disc).filter(Disc.fingerprint == "dvdread1-e2e-001").one()
        assert fed_disc.status == "verified"

    with CanonSession() as cdb:
        canon_disc = cdb.query(Disc).filter(Disc.fingerprint == "dvdread1-e2e-001").one()
        assert canon_disc.status == "verified"
