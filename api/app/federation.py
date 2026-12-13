"""Federated node mode helpers and outbox push engine (ADR-0004).

In ``OVID_MODE=federated``:
- Local ``POST /v1/disc`` submissions persist locally AND enqueue a ``pending``
  row in ``federation_outbox`` tagged with ``source_node_id = "local_<install_uuid>"``.
- The sync daemon pushes ``pending`` outbox rows upstream to
  ``{SYNC_SOURCE_URL}/v1/disc`` using ``Authorization: Bearer {SYNC_UPSTREAM_TOKEN}``
  before pulling downstream diffs from canonical.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.models import FederationOutbox, SyncState

logger = logging.getLogger(__name__)

FEDERATED_DAEMON_VERSION = "0.4.0"
_MAX_ERROR_LEN = 500


def is_federated_mode() -> bool:
    """Return True when the server/daemon is running in federated mode."""
    return os.environ.get("OVID_MODE", "standalone").strip().lower() == "federated"


def get_install_uuid(db: Session, *, commit: bool = False) -> str:
    """Return the persisted ``sync_state['install_uuid']``, creating one if absent."""
    row = db.query(SyncState).filter(SyncState.key == "install_uuid").first()
    if row is not None and row.value:
        return row.value
    new_uuid = str(uuid.uuid4())
    if row is None:
        db.add(SyncState(key="install_uuid", value=new_uuid))
    else:
        row.value = new_uuid
    db.flush()
    if commit:
        db.commit()
    return new_uuid


def get_source_node_id(db: Session, *, commit: bool = False) -> str:
    """Return ``local_<install_uuid>`` backed by ``sync_state['install_uuid']``."""
    return f"local_{get_install_uuid(db, commit=commit)}"


def enqueue_federated_submission(
    db: Session,
    *,
    disc_id: uuid.UUID | None,
    fingerprint: str,
    payload: dict[str, Any],
) -> FederationOutbox | None:
    """Enqueue a local submission in ``federation_outbox`` when in federated mode.

    Caller owns the transaction commit so the local disc write and outbox
    enqueue are atomic.
    """
    if not is_federated_mode():
        return None

    source_node_id = get_source_node_id(db)
    item = FederationOutbox(
        disc_id=disc_id,
        fingerprint=fingerprint,
        source_node_id=source_node_id,
        payload_json=json.dumps(payload, separators=(",", ":"), sort_keys=True),
        status="pending",
    )
    db.add(item)
    db.flush()
    return item


def has_unsynced_outbox_items(db: Session) -> bool:
    """Return True if any outbox item is still ``pending`` or ``conflict``."""
    return (
        db.query(FederationOutbox.id)
        .filter(FederationOutbox.status.in_(("pending", "conflict")))
        .first()
        is not None
    )


def _extract_error_message(resp: httpx.Response) -> str:
    """Extract a static/truncated error summary from an upstream HTTP response."""
    try:
        data = resp.json()
        if isinstance(data, dict):
            msg = data.get("message") or data.get("detail") or data.get("error")
            if msg:
                return str(msg)[:_MAX_ERROR_LEN]
    except Exception:
        pass
    text = (resp.text or "").strip()
    if text:
        return text[:_MAX_ERROR_LEN]
    return f"HTTP {resp.status_code}"


def push_federated_outbox(
    source_url: str,
    db: Session,
    *,
    client: httpx.Client | None = None,
    upstream_token: str | None = None,
    limit: int = 100,
) -> dict[str, int]:
    """Push ``pending`` outbox items to ``{source_url}/v1/disc``.

    Returns counts: ``{"pushed", "synced", "conflict", "failed"}``.
    Never logs ``SYNC_UPSTREAM_TOKEN``.
    """
    stats = {"pushed": 0, "synced": 0, "conflict": 0, "failed": 0}

    pending = (
        db.query(FederationOutbox)
        .filter(FederationOutbox.status == "pending")
        .order_by(FederationOutbox.created_at.asc())
        .limit(limit)
        .all()
    )
    if not pending:
        return stats

    token = (
        upstream_token
        if upstream_token is not None
        else os.environ.get("SYNC_UPSTREAM_TOKEN", "")
    ).strip()
    if not token:
        logger.warning(
            "federated_push_skipped reason=missing_upstream_token pending=%d",
            len(pending),
        )
        return stats

    install_uuid = get_install_uuid(db, commit=True)
    own_client = client is None
    if own_client:
        client = httpx.Client(
            headers={
                "User-Agent": (
                    f"ovid-sync-daemon/{FEDERATED_DAEMON_VERSION} "
                    f"(federated; {install_uuid})"
                )
            },
            timeout=httpx.Timeout(30.0, read=60.0),
        )

    target_url = f"{source_url.rstrip('/')}/v1/disc"
    auth_headers = {"Authorization": f"Bearer {token}"}

    try:
        for item in pending:
            item.attempts += 1
            stats["pushed"] += 1
            payload = json.loads(item.payload_json)

            try:
                resp = client.post(target_url, json=payload, headers=auth_headers)
            except httpx.HTTPError as exc:
                item.last_error = f"network_error:{type(exc).__name__}"[:_MAX_ERROR_LEN]
                stats["failed"] += 1
                continue

            item.upstream_status_code = resp.status_code

            if resp.status_code == 201:
                item.status = "synced"
                item.synced_at = datetime.now(timezone.utc)
                item.last_error = None
                stats["synced"] += 1
            elif resp.status_code == 200:
                try:
                    body = resp.json()
                except Exception:
                    body = {}
                if isinstance(body, dict) and body.get("status") == "disputed":
                    item.status = "conflict"
                    item.last_error = _extract_error_message(resp)
                    stats["conflict"] += 1
                else:
                    item.status = "synced"
                    item.synced_at = datetime.now(timezone.utc)
                    item.last_error = None
                    stats["synced"] += 1
            elif resp.status_code in (400, 409, 422):
                item.status = "conflict"
                item.last_error = _extract_error_message(resp)
                stats["conflict"] += 1
            else:
                # 401 / 403 / 429 / 5xx / unexpected — keep pending for retry
                item.last_error = _extract_error_message(resp)
                stats["failed"] += 1

        db.commit()
    finally:
        if own_client:
            client.close()

    return stats
