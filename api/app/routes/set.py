"""Disc set CRUD endpoints — /v1 router (Phase 2)."""

import logging
import math
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.auth.deps import get_current_user
from app.deps import get_db
from app.disc_identity import redact_sibling_summary, resolve_disc_identity
from app.models import Disc, DiscEdit, DiscSet, DiscTitle, Release, User
from app.search_utils import escape_like, normalize_search_text, score_match, tokenize_query
from app.rate_limit import AUTH_WRITE_LIMIT, _dynamic_limit, limiter
from app.schemas import (
    DiscSetCreate,
    DiscSetDetailResponse,
    DiscSetPatchRequest,
    DiscSetResponse,
    DiscSetSearchResponse,
)
from app.sync import next_seq

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["set"])

PAGE_SIZE = 20


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _error_response(
    request_id: str, error: str, message: str, status_code: int
) -> JSONResponse:
    """Build a JSON error response with consistent shape."""
    return JSONResponse(
        status_code=status_code,
        content={"request_id": request_id, "error": error, "message": message},
    )


# ---------------------------------------------------------------------------
# POST /v1/set
# ---------------------------------------------------------------------------
@router.post("/set", status_code=201)
# Stacked write ceiling (INFRA-04 / R-2): mirrors submit_disc/register_disc
# (disc.py l.909-910/l.806-807) — the per-account AUTH_WRITE_LIMIT ceiling
# stacks above the existing volumetric _dynamic_limit so set creation from
# the submit flow is throttled consistently with the other write routes.
@limiter.limit(AUTH_WRITE_LIMIT, methods=["POST"])
@limiter.limit(_dynamic_limit)
def create_set(
    body: DiscSetCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """Create a new disc set linked to a release."""
    request_id: str = request.state.request_id

    # Validate release_id exists
    try:
        release_uuid = uuid.UUID(body.release_id)
    except ValueError:
        return _error_response(request_id, "validation_error", "Invalid release_id format", 422)

    release = db.query(Release).filter(Release.id == release_uuid).first()
    if release is None:
        return _error_response(request_id, "not_found", "Release not found", 404)

    disc_set = DiscSet(
        release_id=release_uuid,
        edition_name=body.edition_name,
        total_discs=body.total_discs,
        seq_num=next_seq(db),
    )
    db.add(disc_set)
    db.commit()
    db.refresh(disc_set)

    logger.info("disc_set_created set_id=%s release_id=%s", disc_set.id, release_uuid)

    return JSONResponse(
        status_code=201,
        content=DiscSetResponse(
            request_id=request_id,
            id=str(disc_set.id),
            release_id=str(disc_set.release_id),
            edition_name=disc_set.edition_name,
            total_discs=disc_set.total_discs,
            created_at=disc_set.created_at.isoformat() if disc_set.created_at else "",
        ).model_dump(),
    )


# ---------------------------------------------------------------------------
# GET /v1/set/{set_id}
# ---------------------------------------------------------------------------
@router.get("/set/{set_id}")
@limiter.limit(_dynamic_limit)
def get_set(
    set_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> Any:
    """Retrieve a disc set with all member discs."""
    request_id: str = request.state.request_id

    try:
        set_uuid = uuid.UUID(set_id)
    except ValueError:
        return _error_response(request_id, "validation_error", "Invalid set_id format", 422)

    disc_set = (
        db.query(DiscSet)
        .options(
            joinedload(DiscSet.release),
            selectinload(DiscSet.discs)
            .joinedload(Disc.titles)
            .joinedload(DiscTitle.tracks),
        )
        .filter(DiscSet.id == set_uuid)
        .first()
    )

    if disc_set is None:
        return _error_response(request_id, "not_found", "Disc set not found", 404)

    discs = [redact_sibling_summary(d) for d in disc_set.discs]

    return DiscSetDetailResponse(
        request_id=request_id,
        id=str(disc_set.id),
        release_id=str(disc_set.release_id),
        release_title=disc_set.release.title if disc_set.release else None,
        release_year=disc_set.release.year if disc_set.release else None,
        edition_name=disc_set.edition_name,
        total_discs=disc_set.total_discs,
        discs=discs,
    ).model_dump()


# ---------------------------------------------------------------------------
# GET /v1/set?q=
# ---------------------------------------------------------------------------
@router.get("/set")
@limiter.limit(_dynamic_limit)
def search_sets(
    request: Request,
    q: str | None = Query(default=None, max_length=200),
    page: int = Query(default=1, ge=1),
    db: Session = Depends(get_db),
) -> Any:
    """Search disc sets by release title or edition name."""
    request_id: str = request.state.request_id

    if not q or not q.strip():
        return _error_response(
            request_id, "bad_request", "Query parameter 'q' is required", 400
        )

    query_norm = normalize_search_text(q)
    query_tokens = tokenize_query(q)
    if not query_tokens:
        return DiscSetSearchResponse(
            request_id=request_id,
            results=[],
            page=page,
            total_pages=0,
            total_results=0,
        ).model_dump()

    base_query = (
        db.query(DiscSet)
        .join(Release, DiscSet.release_id == Release.id)
        .options(
            joinedload(DiscSet.release),
            selectinload(DiscSet.discs)
            .joinedload(Disc.titles)
            .joinedload(DiscTitle.tracks),
        )
    )

    token_clauses = []
    for tok in query_tokens:
        pat = f"%{escape_like(tok)}%"
        token_clauses.append(Release.title.ilike(pat, escape="\\"))
        token_clauses.append(DiscSet.edition_name.ilike(pat, escape="\\"))
        token_clauses.append(DiscSet.discs.any(Disc.edition_name.ilike(pat, escape="\\")))
        token_clauses.append(DiscSet.discs.any(Disc.disc_label.ilike(pat, escape="\\")))
    candidates = base_query.filter(or_(*token_clauses)).limit(500).all()

    if not candidates:
        candidates = base_query.limit(500).all()

    scored: list[tuple[float, DiscSet]] = []
    for ds in candidates:
        rel_title = ds.release.title if ds.release else ""
        extra_texts = [
            ds.edition_name or "",
            *(d.edition_name or "" for d in ds.discs),
            *(d.disc_label or "" for d in ds.discs),
        ]
        score = score_match(query_norm, query_tokens, rel_title, extra_texts)
        if score > 0:
            scored.append((score, ds))

    scored.sort(key=lambda item: (-item[0], (item[1].edition_name or "").lower()))
    total_results = len(scored)
    total_pages = max(1, math.ceil(total_results / PAGE_SIZE)) if total_results > 0 else 0
    sets = [ds for _, ds in scored[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]]

    results = []
    for ds in sets:
        discs = [redact_sibling_summary(d) for d in ds.discs]
        results.append(
            DiscSetDetailResponse(
                request_id=request_id,
                id=str(ds.id),
                release_id=str(ds.release_id),
                release_title=ds.release.title if ds.release else None,
                release_year=ds.release.year if ds.release else None,
                edition_name=ds.edition_name,
                total_discs=ds.total_discs,
                discs=discs,
            )
        )

    return DiscSetSearchResponse(
        request_id=request_id,
        results=results,
        page=page,
        total_pages=total_pages,
        total_results=total_results,
    ).model_dump()


# ---------------------------------------------------------------------------
# PATCH /v1/set/{set_id}
# ---------------------------------------------------------------------------
@router.patch("/set/{set_id}")
@limiter.shared_limit(AUTH_WRITE_LIMIT, scope="set_write:patch")
@limiter.limit(_dynamic_limit)
def patch_set(
    set_id: str,
    body: DiscSetPatchRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """Update set metadata or link an existing disc to the set (WEB-05)."""
    request_id: str = request.state.request_id

    try:
        set_uuid = uuid.UUID(set_id)
    except ValueError:
        return _error_response(request_id, "validation_error", "Invalid set_id format", 422)

    disc_set = db.query(DiscSet).filter(DiscSet.id == set_uuid).first()
    if disc_set is None:
        return _error_response(request_id, "not_found", "Disc set not found", 404)

    changed = False
    if "edition_name" in body.model_fields_set:
        new_edition = body.edition_name.strip() or None if body.edition_name is not None else None
        if new_edition != disc_set.edition_name:
            disc_set.edition_name = new_edition
            changed = True
    if body.total_discs is not None and body.total_discs != disc_set.total_discs:
        member_discs = db.query(Disc).filter(Disc.disc_set_id == disc_set.id).all()
        max_linked = max((d.disc_number for d in member_discs), default=0)
        if body.total_discs < max_linked:
            return _error_response(
                request_id,
                "validation_error",
                f"total_discs ({body.total_discs}) cannot be less than highest linked disc number ({max_linked})",
                422,
            )
        disc_set.total_discs = body.total_discs
        for member in member_discs:
            member.total_discs = body.total_discs
            member.seq_num = next_seq(db)
        changed = True

    if body.add_disc_fingerprint:
        resolution = resolve_disc_identity(db, body.add_disc_fingerprint)
        if resolution is None:
            return _error_response(request_id, "not_found", "Disc not found", 404)
        disc = resolution.disc
        disc_num = body.disc_number if body.disc_number is not None else disc.disc_number
        if disc_num > disc_set.total_discs:
            return _error_response(
                request_id, "validation_error", "disc_number cannot exceed set total_discs", 422
            )
        old_set_id = str(disc.disc_set_id) if disc.disc_set_id else None
        disc.disc_set_id = disc_set.id
        disc.disc_number = disc_num
        disc.total_discs = disc_set.total_discs
        try:
            disc.seq_num = next_seq(db)
        except IntegrityError:
            db.rollback()
            return _error_response(
                request_id,
                "conflict",
                "Disc number is already assigned in this set",
                409,
            )
        db.add(
            DiscEdit(
                disc_id=disc.id,
                user_id=current_user.id,
                edit_type="edit",
                field_changed="disc_set_id",
                old_value=old_set_id,
                new_value=str(disc_set.id),
                edit_note=f"Linked to set via /v1/set/{set_id}",
            )
        )
        changed = True

    if changed:
        try:
            disc_set.seq_num = next_seq(db)
            db.commit()
        except IntegrityError:
            db.rollback()
            return _error_response(
                request_id,
                "conflict",
                "Disc number is already assigned in this set",
                409,
            )

    refreshed = (
        db.query(DiscSet)
        .options(
            joinedload(DiscSet.release),
            selectinload(DiscSet.discs)
            .joinedload(Disc.titles)
            .joinedload(DiscTitle.tracks),
        )
        .filter(DiscSet.id == set_uuid)
        .first()
    )
    assert refreshed is not None
    return DiscSetDetailResponse(
        request_id=request_id,
        id=str(refreshed.id),
        release_id=str(refreshed.release_id),
        release_title=refreshed.release.title if refreshed.release else None,
        release_year=refreshed.release.year if refreshed.release else None,
        edition_name=refreshed.edition_name,
        total_discs=refreshed.total_discs,
        discs=[redact_sibling_summary(d) for d in refreshed.discs],
    ).model_dump()
