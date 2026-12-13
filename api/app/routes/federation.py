"""Operator federation outbox endpoints — /v1/federation router (ADR-0004)."""

from __future__ import annotations

import os
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user
from app.deps import get_db
from app.federation import get_source_node_id, is_federated_mode
from app.models import FederationOutbox, User
from app.rate_limit import _dynamic_limit, limiter
from app.schemas import FederationOutboxItem, FederationOutboxListResponse

router = APIRouter(prefix="/v1/federation", tags=["federation"])


def _error_response(
    request_id: str, error: str, message: str, status_code: int
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "request_id": request_id,
            "error": error,
            "message": message,
        },
    )


def _to_outbox_item(row: FederationOutbox) -> FederationOutboxItem:
    return FederationOutboxItem(
        id=str(row.id),
        disc_id=str(row.disc_id) if row.disc_id is not None else None,
        fingerprint=row.fingerprint,
        source_node_id=row.source_node_id,
        status=row.status,
        attempts=row.attempts,
        upstream_status_code=row.upstream_status_code,
        last_error=row.last_error,
        created_at=row.created_at.isoformat(),
        updated_at=row.updated_at.isoformat(),
        synced_at=row.synced_at.isoformat() if row.synced_at is not None else None,
    )


def _require_federated_mode() -> None:
    if not is_federated_mode():
        raise HTTPException(
            status_code=404,
            detail={
                "error": "federation_disabled",
                "message": "Federation endpoints require OVID_MODE=federated",
            },
        )


def _check_operator_access(
    request: Request, current_user: User
) -> JSONResponse | None:
    request_id: str = request.state.request_id
    if current_user.role not in ("editor", "admin"):
        return _error_response(
            request_id,
            "forbidden",
            "Editor or admin role required",
            403,
        )
    return None


@router.get("/outbox", response_model=FederationOutboxListResponse)
@limiter.limit(_dynamic_limit)
def list_federation_outbox(
    request: Request,
    status: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: None = Depends(_require_federated_mode),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """List federation outbox items for operator review."""
    denied = _check_operator_access(request, current_user)
    if denied is not None:
        return denied

    request_id: str = request.state.request_id
    query = db.query(FederationOutbox)
    if status:
        query = query.filter(FederationOutbox.status == status)

    total = query.count()
    items = (
        query.order_by(FederationOutbox.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    pending_count = (
        db.query(FederationOutbox)
        .filter(FederationOutbox.status == "pending")
        .count()
    )
    conflict_count = (
        db.query(FederationOutbox)
        .filter(FederationOutbox.status == "conflict")
        .count()
    )
    synced_count = (
        db.query(FederationOutbox)
        .filter(FederationOutbox.status == "synced")
        .count()
    )

    return FederationOutboxListResponse(
        request_id=request_id,
        mode=os.environ.get("OVID_MODE", "standalone").strip().lower(),
        source_node_id=get_source_node_id(db, commit=True),
        total=total,
        pending_count=pending_count,
        conflict_count=conflict_count,
        synced_count=synced_count,
        items=[_to_outbox_item(row) for row in items],
    )


def _get_conflict_item_or_error(
    request_id: str, item_id: str, db: Session
) -> tuple[FederationOutbox | None, JSONResponse | None]:
    try:
        parsed_id = uuid.UUID(item_id)
    except ValueError:
        return None, _error_response(request_id, "not_found", "Outbox item not found", 404)

    row = db.query(FederationOutbox).filter(FederationOutbox.id == parsed_id).first()
    if row is None:
        return None, _error_response(request_id, "not_found", "Outbox item not found", 404)

    if row.status != "conflict":
        return None, _error_response(
            request_id,
            "invalid_state",
            "Only conflict outbox items can transition",
            409,
        )
    return row, None


@router.post("/outbox/{item_id}/retry", response_model=FederationOutboxItem)
@limiter.limit(_dynamic_limit)
def retry_federation_outbox_item(
    item_id: str,
    request: Request,
    _: None = Depends(_require_federated_mode),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """Reset a conflict outbox item back to pending for retry."""
    denied = _check_operator_access(request, current_user)
    if denied is not None:
        return denied

    request_id: str = request.state.request_id
    row, err = _get_conflict_item_or_error(request_id, item_id, db)
    if err is not None:
        return err

    assert row is not None
    row.status = "pending"
    row.last_error = None
    db.commit()
    db.refresh(row)
    return _to_outbox_item(row)


@router.post("/outbox/{item_id}/dismiss", response_model=FederationOutboxItem)
@limiter.limit(_dynamic_limit)
def dismiss_federation_outbox_item(
    item_id: str,
    request: Request,
    _: None = Depends(_require_federated_mode),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """Mark a conflict outbox item as dismissed."""
    denied = _check_operator_access(request, current_user)
    if denied is not None:
        return denied

    request_id: str = request.state.request_id
    row, err = _get_conflict_item_or_error(request_id, item_id, db)
    if err is not None:
        return err

    assert row is not None
    row.status = "dismissed"
    db.commit()
    db.refresh(row)
    return _to_outbox_item(row)
