"""Disc-related API endpoints — /v1 router."""

import json
import logging
import math
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import and_, case, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.anti_sybil import (
    CONFIRMATION_COOLDOWN_WINDOW_HOURS,
    client_ip_hash,
    evaluate_confirmation,
)
from app.auth.deps import get_current_user, get_optional_current_user
from app.deps import get_db
from app.federation import enqueue_federated_submission
from app.disc_identity import (
    DiscIdentityConflict,
    attach_lookup_aliases,
    redact_sibling_summary,
    register_fingerprint,
    resolve_disc_identity,
    resolve_existing_disc_for_identities,
)
from app.models import Disc, DiscChapter, DiscEdit, DiscRelease, DiscSet, DiscTitle, DiscTrack, Release, User
from app.search_utils import escape_like, normalize_search_text, score_match, tokenize_query
from app.structural_match import structural_match
from app.rate_limit import AUTH_WRITE_LIMIT, _dynamic_limit, limiter
from app.sync import next_seq
from app.verification import (
    VerificationTransitionError,
    flag_dispute,
    identify,
    resolve_dispute,
    verify,
)
from app.voting import cast_vote, close_open_votes, get_active_vote_summary
from app.schemas import (
    STATUS_CONFIDENCE,
    ChapterResponse,
    DiscEditResponse,
    DiscEditsListResponse,
    DiscLookupResponse,
    DiscPatchRequest,
    DiscRegisterRequest,
    DiscSetNested,
    DiscSubmitRequest,
    DiscSubmitResponse,
    DiscTitlesPatchRequest,
    DiscVoteRequest,
    DiscVoteSummaryResponse,
    DisputeFlagRequest,
    DisputeResolveRequest,
    DisputedDiscsResponse,
    FingerprintAliasResponse,
    ReleaseCreate,
    ReleaseResponse,
    SearchDiscSummary,
    SearchResponse,
    SearchResultRelease,
    TitleResponse,
    TrackResponse,
    UpcLookupResponse,
    episode_mapping_validation_error,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["disc"])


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


def _identity_conflict_response(
    request_id: str, fingerprint: str
) -> JSONResponse:
    """Build a conflict response for Disc Identity collisions."""
    return _error_response(
        request_id,
        "identity_conflict",
        f"Disc Identity '{fingerprint}' already resolves to another disc",
        409,
    )


def _method_of(fingerprint: str) -> str:
    """Derive the Disc Identity Method label from a fingerprint's prefix.

    Method is DERIVED, not stored — ``DiscIdentityAlias`` has no ``method``
    column and this phase adds no migration (D-04, IDENT-01).
    """
    return fingerprint.split("-", 1)[0]


def _select_primary(
    fingerprint: str, aliases: list[str]
) -> tuple[str, list[str]]:
    """Pick the server-side primary among submitted identity strings (D-03).

    On a NEW disc submission the client's declared primary is advisory
    only — the server prefers any ``dvdread1-*`` candidate present among
    ``fingerprint`` + ``aliases``, promoting it to primary and demoting
    the rest (including the client's original declared primary) into the
    returned alias list. If no ``dvdread1-*`` candidate is present, the
    submission passes through unchanged — the server has nothing to
    prefer. This function is only ever reached on the new-disc creation
    branch; ``Disc.fingerprint`` stays immutable on every existing-disc
    code path (the mixed-fleet zero-fragmentation guarantee).
    """
    candidates = [fingerprint, *aliases]
    preferred = next(
        (fp for fp in candidates if _method_of(fp) == "dvdread1"), None
    )
    if preferred is None:
        return fingerprint, aliases
    return preferred, [fp for fp in candidates if fp != preferred]


def _build_track_response(track: DiscTrack) -> TrackResponse:
    return TrackResponse(
        index=track.track_index,
        language=track.language_code,
        codec=track.codec,
        channels=track.channels,
        is_default=track.is_default,
    )


def _releases_match(
    existing_disc: Disc, new_release: ReleaseCreate, db: Session
) -> bool:
    """Check if the existing disc's release matches the new submission's release."""
    existing_release = (
        db.query(Release)
        .join(DiscRelease, DiscRelease.release_id == Release.id)
        .filter(DiscRelease.disc_id == existing_disc.id)
        .first()
    )
    if existing_release is None:
        return False
    if existing_release.tmdb_id is not None and new_release.tmdb_id is not None:
        return existing_release.tmdb_id == new_release.tmdb_id
    return (
        existing_release.title.lower() == new_release.title.lower()
        and existing_release.year == new_release.year
    )


def _get_or_create_release(db: Session, body: DiscSubmitRequest) -> Release:
    """Reuse an existing Release by disc_set, tmdb_id, imdb_id, or (title, year) before creating one."""
    existing: Release | None = None

    if body.disc_set_id:
        try:
            set_uuid = uuid.UUID(body.disc_set_id)
        except ValueError:
            set_uuid = None
        if set_uuid is not None:
            existing_set = db.query(DiscSet).filter(DiscSet.id == set_uuid).first()
            if existing_set is not None:
                existing = db.query(Release).filter(Release.id == existing_set.release_id).first()

    if existing is None and body.release.tmdb_id is not None:
        existing = (
            db.query(Release)
            .filter(
                Release.tmdb_id == body.release.tmdb_id,
                Release.content_type == body.release.content_type,
            )
            .first()
        )

    if existing is None and body.release.imdb_id:
        existing = (
            db.query(Release)
            .filter(
                Release.imdb_id == body.release.imdb_id,
                Release.content_type == body.release.content_type,
            )
            .first()
        )

    if existing is None:
        existing = (
            db.query(Release)
            .filter(
                func.lower(Release.title) == body.release.title.strip().lower(),
                Release.year == body.release.year,
                Release.content_type == body.release.content_type,
            )
            .first()
        )

    if existing is not None:
        if not existing.imdb_id and body.release.imdb_id:
            existing.imdb_id = body.release.imdb_id
        if existing.year is None and body.release.year is not None:
            existing.year = body.release.year
        if not existing.original_language and body.release.original_language:
            existing.original_language = body.release.original_language
        db.flush()
        return existing

    release = Release(
        title=body.release.title,
        year=body.release.year,
        content_type=body.release.content_type,
        tmdb_id=body.release.tmdb_id,
        imdb_id=body.release.imdb_id,
        original_language=body.release.original_language,
    )
    db.add(release)
    db.flush()
    return release


def _identify_existing_disc(
    db: Session,
    existing: Disc,
    body: DiscSubmitRequest,
    current_user: User,
    request_id: str,
    request: Request,
) -> JSONResponse:
    """Attach the first release metadata to a ``pending_identification`` disc.

    A disc pre-registered via ``POST /v1/disc/register`` (ARM registers a
    disc before metadata is known) has no Release/titles/tracks yet. The
    first ``submit_disc`` against it — by ANY user, including the original
    registrant — attaches the submitted metadata and identifies the disc
    via ``verification.identify()`` rather than running the same-submitter
    409 guard or the verify/dispute logic, neither of which applies when
    there is no existing release to conflict against (WR-03).
    """
    try:
        release = _get_or_create_release(db, body)

        # Link disc ↔ release
        db.execute(
            DiscRelease.__table__.insert().values(
                disc_id=existing.id, release_id=release.id
            )
        )

        # Create titles and tracks
        for tc in body.titles:
            title = DiscTitle(
                disc_id=existing.id,
                title_index=tc.title_index,
                title_type=tc.title_type,
                duration_secs=tc.duration_secs,
                chapter_count=tc.chapter_count,
                is_main_feature=tc.is_main_feature,
                display_name=tc.display_name,
                season_number=tc.season_number,
                episode_number=tc.episode_number,
                episode_end_number=tc.episode_end_number,
                episode_name=tc.episode_name,
                tmdb_episode_id=tc.tmdb_episode_id,
            )
            db.add(title)
            db.flush()

            for at in tc.audio_tracks:
                db.add(DiscTrack(
                    disc_title_id=title.id,
                    track_type="audio",
                    track_index=at.track_index,
                    language_code=at.language_code,
                    codec=at.codec,
                    channels=at.channels,
                    is_default=at.is_default,
                ))

            for st in tc.subtitle_tracks:
                db.add(DiscTrack(
                    disc_title_id=title.id,
                    track_type="subtitle",
                    track_index=st.track_index,
                    language_code=st.language_code,
                    codec=st.codec,
                    channels=st.channels,
                    is_default=st.is_default,
                ))

        identify(db, existing, current_user)

        # CR-01: the metadata supplier — not the original bare-fingerprint
        # registrant — becomes the owner of the unverified claim. Without
        # this, submitted_by stays pinned to the registrant forever, so the
        # actual submitter of the first (and only) structural claim is never
        # recognized as "the submitter" by the self-confirm guards in
        # verify() and the same-submitter 409 check in _handle_existing_disc
        # — letting them freely resubmit their own claim and auto-verify it
        # alone. Safe to set unconditionally here: this line only runs after
        # identify() has succeeded, which itself only succeeds on the
        # pending_identification -> unverified transition (identify() raises
        # otherwise) — an already-verified/disputed disc's submitter is
        # never touched by this function.
        existing.submitted_by = current_user.id
        if body.disc_side is not None:
            existing.disc_side = body.disc_side
        if body.aspect_ratio is not None:
            existing.aspect_ratio = body.aspect_ratio

        # Assign sync sequence numbers so mirrors can track this change
        seq = next_seq(db)
        existing.seq_num = seq
        release.seq_num = seq

        # Audit trail: record the identification event. Capture the
        # submitter's salted /24 subnet hash (D-06/W2), the same way the
        # create-edit path does (client_ip_hash), so the IP-diversity
        # anti-Sybil signal has a reference for register->identify discs too
        # (fail-open to NULL when IP/salt absent).
        db.add(
            DiscEdit(
                disc_id=existing.id,
                user_id=current_user.id,
                edit_type="identify",
                edit_note="disc identified — first release metadata attached",
                ip_hash=client_ip_hash(request),
            )
        )

        db.commit()
    except VerificationTransitionError as exc:
        db.rollback()
        logger.warning("verification_transition_failed fingerprint=%s detail=%s", existing.fingerprint, exc)
        return _error_response(request_id, "invalid_state", "Invalid verification state transition", 409)
    except IntegrityError:
        # Consistent with the new-disc path (CR-01): a constraint violation
        # in the metadata inserts (e.g. a duplicate title_index) is a
        # CLIENT error, not a fingerprint race — report 400, never 409/500.
        db.rollback()
        return _error_response(
            request_id,
            "invalid_submission",
            "Duplicate title_index or invalid disc structure in submission",
            400,
        )

    logger.info(
        "disc_identified fingerprint=%s disc_id=%s", existing.fingerprint, existing.id
    )

    return JSONResponse(
        status_code=200,
        content={
            "request_id": request_id,
            "fingerprint": existing.fingerprint,
            "status": "unverified",
            "message": "Disc identified — release metadata attached",
        },
    )


def _handle_existing_disc(
    db: Session,
    existing: Disc,
    body: DiscSubmitRequest,
    current_user: User,
    request_id: str,
    request: Request,
) -> JSONResponse:
    """Handle a submission that resolves to an already-existing disc.

    Attaches any new Lookup Aliases, then applies the two-contributor
    auto-verify / dispute contract (VERIFY-02): matching metadata from a
    different submitter auto-verifies via ``verify()``; mismatched metadata
    calls ``flag_dispute()`` — the sole writer of the disputed status, which
    refuses to touch an already-verified disc. On refusal the disc stays
    verified, an audit ``DiscEdit`` is recorded, and the response is 200
    with an explicit message — never a silent flip to disputed (A2 / crit
    #4). Reused by both the up-front duplicate check and the disc-row
    losing-race recovery path (IDENT-02).

    A disc that is still ``pending_identification`` (WR-03: registered by
    ARM before metadata was known) has no release to conflict/match
    against — the first submission against it always attaches metadata via
    ``_identify_existing_disc``, for any user, before the same-submitter
    409 guard and the verify/dispute logic below (which only apply once a
    disc already carries release metadata).
    """
    try:
        attach_lookup_aliases(
            db,
            existing,
            existing.fingerprint,
            [body.fingerprint, *body.fingerprint_aliases],
        )
    except DiscIdentityConflict as exc:
        return _identity_conflict_response(request_id, exc.fingerprint)

    if existing.status == "pending_identification":
        return _identify_existing_disc(
            db, existing, body, current_user, request_id, request
        )

    # Same user submitting again → conflict
    if existing.submitted_by is not None and str(existing.submitted_by) == str(current_user.id):
        db.commit()
        return _error_response(
            request_id,
            "conflict",
            "Disc already submitted by this user",
            409,
        )

    # Different user — anti-Sybil gate BEFORE any status write (VERIFY-04).
    # The gate only decides; it never mutates disc.status (VERIFY-02).
    #
    # D-10 seam: this Postgres-backed `evaluate_confirmation` cooldown is a
    # NARROW in-handler semantic gate — it counts only successful verify-edits
    # and stays on Postgres (worker-safe, never migrated onto Redis/slowapi).
    # It is distinct from, and layered with, the COARSE pre-handler slowapi
    # `AUTH_WRITE_LIMIT` volumetric ceiling on this route, which caps raw POST
    # request rate over ALL write traffic from a key (including novel-fingerprint
    # floods that never reach this branch). Defense-in-depth, not redundancy:
    # the two measure different things and never decrement each other.
    gate = evaluate_confirmation(db, existing, current_user, request)
    if gate.hard_blocked:
        # Cooldown floor exceeded (D-13). Persist any alias attachments (parity
        # with the same-submitter 409 path) and refuse with 429 + Retry-After.
        db.commit()
        retry_after = str(CONFIRMATION_COOLDOWN_WINDOW_HOURS * 3600)
        return JSONResponse(
            status_code=429,
            content={
                "request_id": request_id,
                "error": "rate_limited",
                "message": "Confirmation cooldown active",
                # IN-02: include retry_after in the body too, matching the
                # slowapi write-ceiling 429 shape (app/rate_limit.py) so every
                # 429 in the API has one consistent body structure.
                "retry_after": int(retry_after),
            },
            headers={"Retry-After": retry_after},
        )
    if not gate.trust_ok:
        # Weighted soft score below threshold (D-04); fail-open already applied
        # inside evaluate_confirmation for absent signals (D-07).
        db.commit()
        return _error_response(
            request_id,
            "insufficient_trust",
            "Confirmation rejected by anti-Sybil weighting",
            403,
        )

    # Structural equality (D-01/D-03) gates VERIFY over the WITHHELD stored
    # structure — a real proof of possession, not a public-metadata echo.
    # Release-consistency is retained as the DISPUTE trigger (A3): a
    # structural match with conflicting release, OR any structural mismatch,
    # falls through to the existing flag_dispute path below.
    if structural_match(existing, body, db) and _releases_match(
        existing, body.release, db
    ):
        try:
            transitioned = verify(db, existing, current_user)
        except VerificationTransitionError as exc:
            db.rollback()
            logger.warning("verification_transition_failed fingerprint=%s detail=%s", existing.fingerprint, exc)
            return _error_response(request_id, "invalid_state", "Invalid verification state transition", 409)
        if transitioned:
            existing.seq_num = next_seq(db)
            db.add(
                DiscEdit(
                    disc_id=existing.id,
                    user_id=current_user.id,
                    edit_type="verify",
                    ip_hash=gate.ip_hash,
                    edit_note="auto-verified by second contributor",
                )
            )
            enqueue_federated_submission(
                db,
                disc_id=existing.id,
                fingerprint=existing.fingerprint,
                payload=body.model_dump(mode="json"),
            )
        db.commit()
        logger.info("disc_auto_verified fingerprint=%s", existing.fingerprint)
        return JSONResponse(
            status_code=200,
            content={
                "request_id": request_id,
                "status": "verified",
                "message": "Disc auto-verified by second contributor",
            },
        )

    flagged = flag_dispute(
        db, existing, current_user, reason="metadata conflict on second submission"
    )
    if flagged:
        existing.seq_num = next_seq(db)
        db.add(
            DiscEdit(
                disc_id=existing.id,
                user_id=current_user.id,
                edit_type="disputed",
                edit_note="metadata conflict on second submission",
                new_value=json.dumps(body.release.model_dump()),
            )
        )
        enqueue_federated_submission(
            db,
            disc_id=existing.id,
            fingerprint=existing.fingerprint,
            payload=body.model_dump(mode="json"),
        )
        db.commit()
        logger.info("disc_disputed fingerprint=%s", existing.fingerprint)
        return JSONResponse(
            status_code=200,
            content={
                "request_id": request_id,
                "status": "disputed",
                "message": "Disc flagged as disputed due to metadata conflict",
            },
        )

    # A2 (VERIFY-02 crit #4): flag_dispute refused — existing is already
    # verified. It stays verified; record an audit DiscEdit and return 200
    # with an explicit message. Never report the disputed status.
    db.add(
        DiscEdit(
            disc_id=existing.id,
            user_id=current_user.id,
            edit_type="dispute_attempted",
            edit_note=(
                "metadata conflict on second submission against a verified "
                "disc — disc remains verified"
            ),
            new_value=json.dumps(body.release.model_dump()),
        )
    )
    db.commit()
    logger.info("disc_dispute_attempt_on_verified fingerprint=%s", existing.fingerprint)
    return JSONResponse(
        status_code=200,
        content={
            "request_id": request_id,
            "status": "verified",
            "message": (
                "Disc is already verified; conflicting metadata recorded "
                "but the disc remains verified"
            ),
        },
    )


def _build_title_response(title: DiscTitle) -> TitleResponse:
    audio = [
        _build_track_response(t) for t in title.tracks if t.track_type == "audio"
    ]
    subs = [
        _build_track_response(t) for t in title.tracks if t.track_type == "subtitle"
    ]
    chapters = [
        ChapterResponse(
            chapter_index=ch.chapter_index,
            name=ch.name,
            start_time_secs=ch.start_time_secs,
        )
        for ch in sorted(title.chapters, key=lambda c: c.chapter_index)
    ]
    return TitleResponse(
        title_index=title.title_index,
        is_main_feature=title.is_main_feature,
        title_type=title.title_type,
        display_name=title.display_name,
        duration_secs=title.duration_secs,
        chapter_count=title.chapter_count,
        season_number=title.season_number,
        episode_number=title.episode_number,
        episode_end_number=title.episode_end_number,
        episode_name=title.episode_name,
        tmdb_episode_id=title.tmdb_episode_id,
        audio_tracks=audio,
        subtitle_tracks=subs,
        chapters=chapters,
    )


def _build_disc_set_nested(disc: Disc) -> DiscSetNested | None:
    """Build a DiscSetNested response if the disc belongs to a set.

    Anti-echo redaction (D-09, carried into the nested set view — R-1): each
    sibling's summary is built via the shared ``redact_sibling_summary`` helper
    (``app/disc_identity.py``, WR-03), which withholds derived structural
    fields (``main_title``/``duration_secs``/``track_count``) when that
    sibling is ``unverified``, reusing the same predicate ``_disc_to_response``
    uses below to redact a direct lookup. A sibling in any other status keeps
    its full structural summary — the gate is per-sibling, never blanket.
    """
    if disc.disc_set is None:
        return None
    ds = disc.disc_set
    siblings = [
        redact_sibling_summary(sibling)
        for sibling in ds.discs
        if sibling.id != disc.id
    ]
    return DiscSetNested(
        id=str(ds.id),
        edition_name=ds.edition_name,
        total_discs=ds.total_discs,
        siblings=siblings,
    )


def _disc_to_response(
    disc: Disc, request_id: str, viewer: User | None = None
) -> DiscLookupResponse:
    """Convert a Disc ORM object to a DiscLookupResponse schema."""
    confidence = STATUS_CONFIDENCE.get(disc.status, "low")

    release_resp = None
    if disc.releases:
        rel = disc.releases[0]
        release_resp = ReleaseResponse(
            title=rel.title,
            year=rel.year,
            content_type=rel.content_type,
            tmdb_id=rel.tmdb_id,
            imdb_id=rel.imdb_id,
        )

    # Anti-echo redaction (D-09/D-12): withhold the submitted structural
    # payload (titles → chapters / main-feature marker / audio+subtitle
    # tracks) for UNVERIFIED discs so a sockpuppet cannot "confirm" by
    # echoing the first submitter's upload — a second contributor must
    # reproduce this from a physical disc. Scoped to "unverified" ONLY:
    # verified, disputed, and pending_identification reads keep full
    # structure (Pitfall 6). release_resp and fingerprint_aliases_resp
    # stay populated for every status (D-11). Sync serialization is a
    # separate builder in sync.py and is untouched.
    can_view_unverified_titles = viewer is not None and (
        viewer.role == "admin"
        or (disc.submitted_by is not None and str(disc.submitted_by) == str(viewer.id))
    )
    titles_resp = (
        []
        if disc.status == "unverified" and not can_view_unverified_titles
        else [_build_title_response(t) for t in disc.titles]
    )

    # fingerprint_aliases (IDENT-01): primary first (is_primary=True), then
    # the identity_aliases relationship's own order (deterministic
    # (created_at, id) order_by on the relationship — D-06; do not
    # re-sort here, per PATTERNS).
    fingerprint_aliases_resp = [
        FingerprintAliasResponse(
            fingerprint=disc.fingerprint,
            method=_method_of(disc.fingerprint),
            is_primary=True,
        )
    ] + [
        FingerprintAliasResponse(
            fingerprint=alias.fingerprint,
            method=_method_of(alias.fingerprint),
            is_primary=False,
        )
        for alias in disc.identity_aliases
    ]

    # Disc set (Phase 2): nested sibling summary, null when the disc is not
    # part of a multi-disc set.
    disc_set_resp = _build_disc_set_nested(disc)

    conflict_data = None
    if disc.status == "disputed":
        latest_dispute = next(
            (e for e in reversed(getattr(disc, "edits", []) or []) if e.edit_type == "dispute"),
            None,
        )
        if latest_dispute is not None:
            conflict_data = {
                "reason": latest_dispute.edit_note,
                "flagged_at": latest_dispute.created_at.isoformat() if latest_dispute.created_at else None,
            }

    return DiscLookupResponse(
        request_id=request_id,
        fingerprint=disc.fingerprint,
        format=disc.format,
        status=disc.status,
        confidence=confidence,
        region_code=disc.region_code,
        upc=disc.upc,
        disc_label=disc.disc_label,
        disc_side=disc.disc_side,
        aspect_ratio=disc.aspect_ratio,
        edition_name=disc.edition_name,
        disc_number=disc.disc_number,
        total_discs=disc.total_discs,
        submitted_by=str(disc.submitted_by) if disc.submitted_by else None,
        verified_by=str(disc.verified_by) if disc.verified_by else None,
        release=release_resp,
        titles=titles_resp,
        fingerprint_aliases=fingerprint_aliases_resp,
        disc_set=disc_set_resp,
        conflict_data=conflict_data,
    )


# ---------------------------------------------------------------------------
# GET /v1/disc/upc/{upc}
# ---------------------------------------------------------------------------
@router.get("/disc/upc/{upc}", response_model=UpcLookupResponse)
@limiter.limit(_dynamic_limit)
def lookup_disc_by_upc(
    upc: str,
    request: Request,
    db: Session = Depends(get_db),
) -> Any:
    """Look up all discs sharing a UPC barcode."""
    from app.routes.stats import increment_stat

    request_id: str = request.state.request_id
    increment_stat(db, "upc_lookups")

    discs = (
        db.query(Disc)
        .filter(Disc.upc == upc)
        .options(
            selectinload(Disc.titles).selectinload(DiscTitle.tracks),
            selectinload(Disc.titles).selectinload(DiscTitle.chapters),
            selectinload(Disc.releases),
            selectinload(Disc.identity_aliases),
        )
        .all()
    )
    results = [_disc_to_response(d, request_id) for d in discs]
    return UpcLookupResponse(request_id=request_id, results=results)


# ---------------------------------------------------------------------------
# GET /v1/disc/disputed  (must register before /disc/{fingerprint})
# ---------------------------------------------------------------------------
@router.get("/disc/disputed", response_model=DisputedDiscsResponse)
@limiter.limit(_dynamic_limit)
async def list_disputed_discs(
    request: Request,
    db: Session = Depends(get_db),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> DisputedDiscsResponse:
    """List all discs currently in 'disputed' status."""
    request_id = str(uuid.uuid4())
    q = db.query(Disc).filter(Disc.status == "disputed")
    total = q.count()
    discs = (
        q.options(
            selectinload(Disc.titles).selectinload(DiscTitle.tracks),
            selectinload(Disc.titles).selectinload(DiscTitle.chapters),
            selectinload(Disc.releases),
            selectinload(Disc.identity_aliases),
        )
        .offset(offset)
        .limit(limit)
        .all()
    )
    results = [_disc_to_response(d, request_id) for d in discs]
    return DisputedDiscsResponse(
        request_id=request_id,
        total=total,
        limit=limit,
        offset=offset,
        results=results,
    )


# ---------------------------------------------------------------------------
# POST /v1/disc/{fingerprint}/resolve
# ---------------------------------------------------------------------------
@router.post("/disc/{fingerprint}/resolve")
# Stacked write ceiling (INFRA-04 / D-07). Unlike submit_disc / register_disc —
# whose URLs are constant so the default "url" key style already buckets every
# POST from a key together — this route carries a `{fingerprint}` path param.
# Under slowapi's default url key style the per-limit scope is the request PATH,
# so each distinct fingerprint would get its own counter and the ceiling would
# never accumulate. `shared_limit` pins an explicit constant scope so the write
# cap is keyed per-user (user:{id}) across ALL fingerprints on this endpoint,
# independent of the other two write routes' buckets (RESEARCH Pattern 3). This
# route is POST-only (@router.post), so the `methods=["POST"]` filter used on
# the other two is redundant here.
@limiter.shared_limit(AUTH_WRITE_LIMIT, scope="disc_write:resolve")
@limiter.limit(_dynamic_limit)
async def resolve_dispute_endpoint(
    fingerprint: str,
    body: DisputeResolveRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> JSONResponse:
    """Resolve a disputed disc — trusted/editor/admin users, or submitter rejecting own dispute."""
    request_id = str(uuid.uuid4())
    resolution = resolve_disc_identity(db, fingerprint)
    if resolution is None:
        if current_user.role not in ("trusted", "editor", "admin"):
            return _error_response(request_id, "forbidden", "Trusted user role required", 403)
        return _error_response(request_id, "not_found", "Disc not found", 404)
    disc = resolution.disc
    is_privileged = current_user.role in ("trusted", "editor", "admin")
    is_submitter_reject = (
        body.action == "reject"
        and disc.submitted_by is not None
        and str(disc.submitted_by) == str(current_user.id)
    )
    if not is_privileged and not is_submitter_reject:
        return _error_response(request_id, "forbidden", "Trusted user role required", 403)
    try:
        resolve_dispute(db, disc, current_user, body.action)
    except VerificationTransitionError as exc:
        logger.warning("verification_transition_failed fingerprint=%s detail=%s", fingerprint, exc)
        return _error_response(request_id, "invalid_state", "Invalid verification state transition", 409)
    if body.action == "verify":
        edit_note = f"Dispute resolved: marked verified by {current_user.username}"
    else:  # reject
        edit_note = f"Dispute resolved: reverted to unverified by {current_user.username}"
    if body.reason:
        edit_note = f"{edit_note} — {body.reason.strip()}"
    disc.seq_num = next_seq(db)
    close_open_votes(db, disc.id)
    db.add(
        DiscEdit(
            disc_id=disc.id,
            user_id=current_user.id,
            edit_type="resolve",
            edit_note=edit_note,
        )
    )
    db.commit()
    logger.info("disc_resolved fingerprint=%s action=%s resolver=%s", fingerprint, body.action, current_user.id)
    return JSONResponse(
        status_code=200,
        content={"request_id": request_id, "status": disc.status, "message": "Dispute resolved"},
    )


# ---------------------------------------------------------------------------
# GET /v1/disc/{fingerprint}
# ---------------------------------------------------------------------------
@router.get("/disc/{fingerprint}", response_model=DiscLookupResponse)
@limiter.limit(_dynamic_limit)
def lookup_disc(
    fingerprint: str,
    request: Request,
    db: Session = Depends(get_db),
    viewer: User | None = Depends(get_optional_current_user),
) -> Any:
    """Look up a disc by fingerprint with full nested metadata."""
    from app.routes.stats import increment_stats

    request_id: str = request.state.request_id

    resolution = resolve_disc_identity(
        db,
        fingerprint,
        options=(
            selectinload(Disc.titles).selectinload(DiscTitle.tracks),
            selectinload(Disc.titles).selectinload(DiscTitle.chapters),
            selectinload(Disc.releases),
            selectinload(Disc.identity_aliases),
            joinedload(Disc.disc_set)
            .selectinload(DiscSet.discs)
            .selectinload(Disc.titles)
            .selectinload(DiscTitle.tracks),
            joinedload(Disc.disc_set)
            .selectinload(DiscSet.discs)
            .selectinload(Disc.titles)
            .selectinload(DiscTitle.chapters),
        ),
    )

    if resolution is None:
        increment_stats(db, {"disc_lookups": 1})
        return _error_response(
            request_id, "not_found", f"No disc with fingerprint '{fingerprint}'", 404
        )

    increment_stats(db, {"disc_lookups": 1, "disc_lookup_hits": 1})
    return _disc_to_response(resolution.disc, request_id, viewer=viewer)


def _handle_existing_registered_disc(
    db: Session,
    existing: Disc,
    body: DiscRegisterRequest,
    request_id: str,
) -> JSONResponse:
    """Handle a ``/disc/register`` submission that resolves to an existing disc.

    Attaches any new Lookup Aliases and returns the idempotent 409
    "already registered" response. Reused by both the up-front duplicate
    check and the disc-row losing-race recovery path (IDENT-02).
    """
    try:
        attach_lookup_aliases(
            db,
            existing,
            existing.fingerprint,
            [body.fingerprint, *body.fingerprint_aliases],
        )
    except DiscIdentityConflict as exc:
        return _identity_conflict_response(request_id, exc.fingerprint)
    db.commit()
    return JSONResponse(
        status_code=409,
        content={
            "request_id": request_id,
            "fingerprint": existing.fingerprint,
            "status": existing.status,
            "message": "Disc already registered",
        },
    )


# ---------------------------------------------------------------------------
# POST /v1/disc/register — fingerprint-only registration (no release metadata)
# ---------------------------------------------------------------------------
@router.post("/disc/register", response_model=DiscSubmitResponse, status_code=201)
@limiter.limit(AUTH_WRITE_LIMIT, methods=["POST"])
@limiter.limit(_dynamic_limit)
def register_disc(
    body: DiscRegisterRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """Register a disc fingerprint without release metadata.

    Used by automated rippers (ARM) to record that a disc exists.
    Creates the disc with status ``pending_identification`` and no
    associated release.  A human must later attach release metadata
    via the web UI, CLI, or ``POST /v1/disc``.

    Returns 409 if the fingerprint already exists (idempotent for ARM).
    """
    request_id: str = request.state.request_id

    try:
        existing_resolution = resolve_existing_disc_for_identities(
            db,
            body.fingerprint,
            body.fingerprint_aliases,
        )
    except DiscIdentityConflict as exc:
        return _identity_conflict_response(request_id, exc.fingerprint)

    if existing_resolution is not None:
        return _handle_existing_registered_disc(
            db, existing_resolution.disc, body, request_id
        )

    try:
        # SAVEPOINT-scoped disc-row insert (IDENT-02): a losing insert here
        # rolls back only this savepoint, never the outer transaction, so
        # we can cleanly recover and re-resolve to the true winner.
        with db.begin_nested():
            # D-03: the server — not the client — picks the primary among
            # the submitted identity strings, preferring dvdread1-* when
            # present. The demoted candidate(s) are attached as aliases
            # below instead of re-declared against the client's original
            # fingerprint.
            primary_fp, alias_fps = _select_primary(body.fingerprint, body.fingerprint_aliases)
            disc = Disc(
                fingerprint=primary_fp,
                format=body.format,
                disc_label=body.disc_label,
                status="pending_identification",
                submitted_by=current_user.id,
                seq_num=next_seq(db),
            )
            db.add(disc)
            db.flush()
            # WR-02: register the chosen primary inside the SAME savepoint
            # as the Disc insert, so a cross-table collision (another
            # worker's alias-attach for this same fingerprint) rolls back
            # atomically together (T-05-12).
            register_fingerprint(db, primary_fp, disc.id)
            db.flush()
    except IntegrityError:
        # Another worker won the race for this fingerprint between our
        # duplicate-check and this insert. Discard the stale identity map
        # (Pitfall 2), re-resolve, and fall through to the same duplicate
        # handling used by the up-front check — never split into two rows.
        db.expire_all()
        try:
            winner_resolution = resolve_existing_disc_for_identities(
                db, body.fingerprint, body.fingerprint_aliases
            )
        except DiscIdentityConflict as exc:
            return _identity_conflict_response(request_id, exc.fingerprint)
        if winner_resolution is None:
            # Genuinely unexpected — the UNIQUE violation implies a row
            # exists, but re-resolve found nothing. Do not swallow.
            raise
        return _handle_existing_registered_disc(
            db, winner_resolution.disc, body, request_id
        )

    try:
        attach_lookup_aliases(db, disc, primary_fp, alias_fps)
    except DiscIdentityConflict as exc:
        db.rollback()
        return _identity_conflict_response(request_id, exc.fingerprint)
    db.add(
        DiscEdit(
            disc_id=disc.id,
            user_id=current_user.id,
            edit_type="register",
            field_changed="status",
            old_value=None,
            new_value="pending_identification",
            edit_note="Registered via /v1/disc/register",
        )
    )
    db.commit()
    logger.info("disc_registered fingerprint=%s by=%s", body.fingerprint, current_user.id)

    return JSONResponse(
        status_code=201,
        content={
            "request_id": request_id,
            "fingerprint": disc.fingerprint,
            "status": "pending_identification",
            "message": "Disc registered — awaiting identification",
        },
    )


# ---------------------------------------------------------------------------
# POST /v1/disc
# ---------------------------------------------------------------------------
@router.post("/disc", response_model=DiscSubmitResponse, status_code=201)
@limiter.limit(AUTH_WRITE_LIMIT, methods=["POST"])
@limiter.limit(_dynamic_limit)
def submit_disc(
    body: DiscSubmitRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Any:
    """Submit a new disc with release, titles, and tracks."""
    request_id: str = request.state.request_id

    # Duplicate check — auto-verify or dispute logic
    try:
        existing_resolution = resolve_existing_disc_for_identities(
            db,
            body.fingerprint,
            body.fingerprint_aliases,
        )
    except DiscIdentityConflict as exc:
        return _identity_conflict_response(request_id, exc.fingerprint)

    if existing_resolution is not None:
        return _handle_existing_disc(
            db, existing_resolution.disc, body, current_user, request_id, request
        )

    try:
        # SAVEPOINT-scoped release+disc-row insert (IDENT-02): a losing
        # insert here rolls back only this savepoint — never the outer
        # transaction — so a losing race can be cleanly recovered and
        # re-resolved instead of leaking an orphaned Release row or
        # splitting into two disc rows.
        #
        # CR-01: this try/except is scoped to ONLY the savepoint. Anything
        # after it (aliases, titles/tracks, commit) has its own try/except
        # below so a post-savepoint IntegrityError (e.g. a duplicate
        # title_index) is never misclassified as a fingerprint race.
        with db.begin_nested():
            # Reuse existing Release or create a new one
            release = _get_or_create_release(db, body)

            # D-03: the server — not the client — picks the primary among
            # the submitted identity strings, preferring dvdread1-* when
            # present. The demoted candidate(s) are attached as aliases
            # below instead of re-declared against the client's original
            # fingerprint.
            primary_fp, alias_fps = _select_primary(body.fingerprint, body.fingerprint_aliases)

            # Create disc
            disc = Disc(
                fingerprint=primary_fp,
                format=body.format,
                region_code=body.region_code,
                upc=body.upc,
                disc_label=body.disc_label,
                disc_side=body.disc_side,
                aspect_ratio=body.aspect_ratio,
                disc_number=body.disc_number,
                total_discs=body.total_discs,
                edition_name=body.edition_name,
                status="unverified",
                submitted_by=current_user.id,
            )
            db.add(disc)
            db.flush()
            # WR-02: register the chosen primary inside the SAME savepoint
            # as the Disc insert, so a cross-table collision (another
            # worker's alias-attach for this same fingerprint) rolls back
            # atomically together (T-05-12).
            register_fingerprint(db, primary_fp, disc.id)
            db.flush()
    except IntegrityError:
        # Another submitter/worker won the race for this fingerprint
        # between our duplicate-check and this insert. Discard the stale
        # identity map (Pitfall 2), re-resolve to find the true winner, and
        # fall through to the same duplicate-submission handling used by
        # the up-front check — never split into two disc rows (IDENT-02).
        db.expire_all()
        try:
            winner_resolution = resolve_existing_disc_for_identities(
                db, body.fingerprint, body.fingerprint_aliases
            )
        except DiscIdentityConflict as exc:
            return _identity_conflict_response(request_id, exc.fingerprint)
        if winner_resolution is None:
            # Genuinely unexpected — the UNIQUE violation implies a row
            # exists, but re-resolve found nothing. Do not swallow.
            raise
        return _handle_existing_disc(
            db, winner_resolution.disc, body, current_user, request_id, request
        )

    try:
        attach_lookup_aliases(db, disc, primary_fp, alias_fps)

        # Link disc <-> release
        db.execute(
            DiscRelease.__table__.insert().values(
                disc_id=disc.id, release_id=release.id
            )
        )

        # Validate chapter data before any DB writes
        for tc in body.titles:
            if len(tc.chapters) > 999:
                db.rollback()
                return _error_response(
                    request_id, "validation_error",
                    "Maximum 999 chapters per title", 400,
                )
            chapter_indices = [ch.chapter_index for ch in tc.chapters]
            if len(set(chapter_indices)) != len(chapter_indices):
                db.rollback()
                return _error_response(
                    request_id, "validation_error",
                    "Duplicate chapter_index in title", 400,
                )

        # Create titles, tracks, and chapters
        for tc in body.titles:
            title = DiscTitle(
                disc_id=disc.id,
                title_index=tc.title_index,
                title_type=tc.title_type,
                duration_secs=tc.duration_secs,
                chapter_count=tc.chapter_count,
                is_main_feature=tc.is_main_feature,
                display_name=tc.display_name,
                season_number=tc.season_number,
                episode_number=tc.episode_number,
                episode_end_number=tc.episode_end_number,
                episode_name=tc.episode_name,
                tmdb_episode_id=tc.tmdb_episode_id,
            )
            db.add(title)
            db.flush()

            for at in tc.audio_tracks:
                db.add(DiscTrack(
                    disc_title_id=title.id,
                    track_type="audio",
                    track_index=at.track_index,
                    language_code=at.language_code,
                    codec=at.codec,
                    channels=at.channels,
                    is_default=at.is_default,
                ))

            for st in tc.subtitle_tracks:
                db.add(DiscTrack(
                    disc_title_id=title.id,
                    track_type="subtitle",
                    track_index=st.track_index,
                    language_code=st.language_code,
                    codec=st.codec,
                    channels=st.channels,
                    is_default=st.is_default,
                ))

            for ch_data in tc.chapters:
                db.add(DiscChapter(
                    disc_title_id=title.id,
                    chapter_index=ch_data.chapter_index,
                    name=ch_data.name,
                    start_time_secs=ch_data.start_time_secs,
                ))

        # --- Set integration (Phase 2: D-01, D-03, D-08, D-14) ---
        if body.disc_set_id is not None:
            try:
                set_uuid = uuid.UUID(body.disc_set_id)
            except ValueError:
                db.rollback()
                return _error_response(request_id, "validation_error", "Invalid disc_set_id format", 422)
            existing_set = db.query(DiscSet).filter(DiscSet.id == set_uuid).first()
            if existing_set is None:
                db.rollback()
                return _error_response(request_id, "not_found", "Disc set not found", 404)
            if body.disc_number > existing_set.total_discs:
                db.rollback()
                return _error_response(
                    request_id, "validation_error",
                    f"Disc number {body.disc_number} exceeds total disc count ({existing_set.total_discs})",
                    422,
                )
            disc.disc_set_id = existing_set.id
            try:
                db.flush()
            except IntegrityError:
                db.rollback()
                return _error_response(
                    request_id, "conflict",
                    f"Disc {body.disc_number} is already assigned in this set. Choose a different disc number or dispute the existing entry.",
                    409,
                )
        elif body.total_discs > 1:
            # D-01: implicit set creation
            new_set = DiscSet(
                release_id=release.id,
                edition_name=body.edition_name,
                total_discs=body.total_discs,
                seq_num=next_seq(db),
            )
            db.add(new_set)
            db.flush()
            disc.disc_set_id = new_set.id

        # Assign sync sequence numbers so mirrors can track this change
        seq = next_seq(db)
        disc.seq_num = seq
        release.seq_num = seq

        # Audit trail: record the creation event. Capture the submitter's
        # salted /24 subnet hash (D-06) so a future confirmer's IP-diversity
        # can be compared against it (fail-open to NULL when IP/salt absent).
        db.add(
            DiscEdit(
                disc_id=disc.id,
                user_id=current_user.id,
                edit_type="create",
                ip_hash=client_ip_hash(request),
            )
        )

        enqueue_federated_submission(
            db,
            disc_id=disc.id,
            fingerprint=disc.fingerprint,
            payload=body.model_dump(mode="json"),
        )

        db.commit()

        logger.info("disc_submitted fingerprint=%s disc_id=%s", body.fingerprint, disc.id)

        return DiscSubmitResponse(
            request_id=request_id,
            fingerprint=disc.fingerprint,
            status=disc.status,
            message="Disc submitted successfully",
        )

    except DiscIdentityConflict as exc:
        db.rollback()
        return _identity_conflict_response(request_id, exc.fingerprint)
    except IntegrityError:
        # A constraint violation AFTER the fingerprint/disc-row savepoint
        # (e.g. a duplicate title_index violating uq_disc_titles_index) is
        # a CLIENT error, not a fingerprint race — the disc row already
        # won its savepoint, so this is invalid submitted structure.
        db.rollback()
        return _error_response(
            request_id,
            "invalid_submission",
            "Duplicate title_index or invalid disc structure in submission",
            400,
        )
    except Exception:
        db.rollback()
        logger.exception("disc_submit_failed fingerprint=%s", body.fingerprint)
        return _error_response(
            request_id, "internal_error", "Failed to submit disc", 500
        )


# ---------------------------------------------------------------------------
# POST /v1/disc/{fingerprint}/verify — RETIRED (D-02)
# ---------------------------------------------------------------------------
# The bodyless verify route was deleted: it flipped status on a bare bearer
# token with no proof of physical possession — a pure Sybil bypass with no
# legitimate caller (the web UI cannot read discs). Confirmation is now ONLY
# structural re-submission via POST /v1/disc, gated by the anti-Sybil
# pre-check and structural_match in _handle_existing_disc above (D-01/D-03).


# ---------------------------------------------------------------------------
# GET /v1/disc/{fingerprint}/edits
# ---------------------------------------------------------------------------
def _check_disc_edit_permission(
    disc: Disc, current_user: User, request_id: str
) -> JSONResponse | None:
    """Enforce status and role gates for disc metadata and title edits."""
    if disc.status == "rejected" and current_user.role != "admin":
        return _error_response(
            request_id,
            "invalid_state",
            "Rejected discs cannot be edited",
            409,
        )
    if disc.status == "verified" and current_user.role not in (
        "trusted",
        "editor",
        "admin",
    ):
        return _error_response(
            request_id,
            "forbidden",
            "Trusted, editor, or admin role required to edit verified discs",
            403,
        )
    return None


@router.patch("/disc/{fingerprint}")
@limiter.shared_limit(AUTH_WRITE_LIMIT, scope="disc_write:patch")
@limiter.limit(_dynamic_limit)
def patch_disc(
    fingerprint: str,
    body: DiscPatchRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Update editable metadata fields on a disc and record DiscEdit audit rows (WEB-03)."""
    request_id: str = request.state.request_id
    resolution = resolve_disc_identity(db, fingerprint)
    if resolution is None:
        return _error_response(request_id, "not_found", f"No disc with fingerprint '{fingerprint}'", 404)
    disc = resolution.disc

    perm_err = _check_disc_edit_permission(disc, current_user, request_id)
    if perm_err is not None:
        return perm_err

    new_disc_num = body.disc_number if body.disc_number is not None else disc.disc_number
    new_total = body.total_discs if body.total_discs is not None else disc.total_discs
    if new_disc_num > new_total:
        return _error_response(request_id, "validation_error", "disc_number cannot exceed total_discs", 422)

    nullable_editable = {"edition_name", "region_code", "upc", "disc_label", "disc_side", "aspect_ratio"}
    editable = ("edition_name", "region_code", "upc", "disc_label", "disc_side", "aspect_ratio", "disc_number", "total_discs")
    changed = False
    for field in editable:
        val = getattr(body, field)
        if val is None and field not in (nullable_editable & body.model_fields_set):
            continue
        if getattr(disc, field) != val:
            old_val = getattr(disc, field)
            setattr(disc, field, val)
            db.add(
                DiscEdit(
                    disc_id=disc.id,
                    user_id=current_user.id,
                    edit_type="edit",
                    field_changed=field,
                    old_value=str(old_val) if old_val is not None else None,
                    new_value=str(val) if val is not None else None,
                    edit_note=body.edit_note,
                )
            )
            changed = True

    if body.disc_set_id is not None:
        try:
            set_uuid = uuid.UUID(body.disc_set_id) if body.disc_set_id else None
        except ValueError:
            return _error_response(request_id, "validation_error", "Invalid disc_set_id format", 422)
        if disc.disc_set_id != set_uuid:
            if set_uuid is not None:
                target_set = db.query(DiscSet).filter(DiscSet.id == set_uuid).first()
                if target_set is None:
                    return _error_response(request_id, "not_found", "Disc set not found", 404)
            old_set = str(disc.disc_set_id) if disc.disc_set_id else None
            disc.disc_set_id = set_uuid
            db.add(
                DiscEdit(
                    disc_id=disc.id,
                    user_id=current_user.id,
                    edit_type="edit",
                    field_changed="disc_set_id",
                    old_value=old_set,
                    new_value=str(set_uuid) if set_uuid else None,
                    edit_note=body.edit_note,
                )
            )
            changed = True

    if changed:
        try:
            disc.seq_num = next_seq(db)
            db.commit()
        except IntegrityError:
            db.rollback()
            return _error_response(
                request_id,
                "conflict",
                "Disc number is already assigned in this set",
                409,
            )
        db.refresh(disc)

    return _disc_to_response(disc, request_id)


@router.patch("/disc/{fingerprint}/titles")
@limiter.shared_limit(AUTH_WRITE_LIMIT, scope="disc_write:patch_titles")
@limiter.limit(_dynamic_limit)
def patch_disc_titles(
    fingerprint: str,
    body: DiscTitlesPatchRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Update editable metadata and episode mapping fields on disc titles."""
    request_id: str = request.state.request_id
    resolution = resolve_disc_identity(db, fingerprint)
    if resolution is None:
        return _error_response(request_id, "not_found", f"No disc with fingerprint '{fingerprint}'", 404)
    disc = resolution.disc

    perm_err = _check_disc_edit_permission(disc, current_user, request_id)
    if perm_err is not None:
        return perm_err

    titles_by_index = {t.title_index: t for t in disc.titles}
    for item in body.titles:
        if item.title_index not in titles_by_index:
            return _error_response(
                request_id,
                "not_found",
                f"No title with title_index {item.title_index} on disc '{fingerprint}'",
                404,
            )

    editable_fields = (
        "title_type",
        "display_name",
        "season_number",
        "episode_number",
        "episode_end_number",
        "episode_name",
        "tmdb_episode_id",
    )

    # Validate merged post-patch episode consistency for every item before mutating
    merged_ep_state: dict[int, dict[str, int | None]] = {}
    for item in body.titles:
        title = titles_by_index[item.title_index]
        state = merged_ep_state.setdefault(
            item.title_index,
            {
                "season_number": title.season_number,
                "episode_number": title.episode_number,
                "episode_end_number": title.episode_end_number,
            },
        )
        for ep_field in ("season_number", "episode_number", "episode_end_number"):
            if ep_field in item.model_fields_set:
                state[ep_field] = getattr(item, ep_field)
        err_msg = episode_mapping_validation_error(
            state["season_number"],
            state["episode_number"],
            state["episode_end_number"],
        )
        if err_msg is not None:
            return _error_response(request_id, "validation_error", err_msg, 422)

    changed = False
    for item in body.titles:
        title = titles_by_index[item.title_index]
        for field in editable_fields:
            if field not in item.model_fields_set:
                continue
            val = getattr(item, field)
            old_val = getattr(title, field)
            if old_val != val:
                setattr(title, field, val)
                db.add(
                    DiscEdit(
                        disc_id=disc.id,
                        user_id=current_user.id,
                        edit_type="update",
                        field_changed=f"title[{item.title_index}].{field}",
                        old_value=str(old_val) if old_val is not None else None,
                        new_value=str(val) if val is not None else None,
                        edit_note=body.edit_note,
                    )
                )
                changed = True

    if changed:
        disc.seq_num = next_seq(db)
        db.commit()
        db.refresh(disc)

    return _disc_to_response(disc, request_id)


@router.post("/disc/{fingerprint}/dispute")
@limiter.shared_limit(AUTH_WRITE_LIMIT, scope="disc_write:dispute")
@limiter.limit(_dynamic_limit)
def flag_disc_dispute(
    fingerprint: str,
    body: DisputeFlagRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Flag a disc entry as disputed with a required reason (WEB-04)."""
    request_id: str = request.state.request_id
    resolution = resolve_disc_identity(db, fingerprint)
    if resolution is None:
        return _error_response(request_id, "not_found", f"No disc with fingerprint '{fingerprint}'", 404)
    disc = resolution.disc

    if disc.status == "rejected":
        return _error_response(request_id, "invalid_state", "Rejected discs cannot be disputed", 409)
    if disc.status == "disputed":
        return _error_response(request_id, "invalid_state", "Disc is already disputed", 409)

    old_status = disc.status
    flag_dispute(db, disc, current_user, body.reason, allow_verified=True)
    disc.seq_num = next_seq(db)
    db.add(
        DiscEdit(
            disc_id=disc.id,
            user_id=current_user.id,
            edit_type="dispute",
            field_changed="status",
            old_value=old_status,
            new_value="disputed",
            edit_note=body.reason.strip(),
        )
    )
    db.commit()
    return {"request_id": request_id, "fingerprint": disc.fingerprint, "status": "disputed"}


@router.post("/disc/{fingerprint}/vote", response_model=DiscVoteSummaryResponse)
@limiter.shared_limit(AUTH_WRITE_LIMIT, scope="disc_write:vote")
@limiter.limit(_dynamic_limit)
def vote_on_disputed_disc(
    fingerprint: str,
    body: DiscVoteRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """Cast or update a weighted community vote on a disputed disc (ADR-0003)."""
    request_id: str = getattr(request.state, "request_id", None) or str(uuid.uuid4())
    resolution = resolve_disc_identity(db, fingerprint)
    if resolution is None:
        return _error_response(request_id, "not_found", "Disc not found", 404)
    disc = resolution.disc

    if disc.status != "disputed":
        return _error_response(
            request_id,
            "invalid_state",
            "Voting is only allowed on disputed discs",
            409,
        )

    if (
        disc.submitted_by is not None
        and str(disc.submitted_by) == str(current_user.id)
        and body.vote == "approve"
        and current_user.role != "admin"
    ):
        return _error_response(
            request_id,
            "self_vote_forbidden",
            "Original submitter cannot vote approve on their own disputed disc",
            403,
        )

    return cast_vote(db, disc, current_user, body.vote, body.rationale, request_id)


@router.get("/disc/{fingerprint}/votes", response_model=DiscVoteSummaryResponse)
@limiter.limit(_dynamic_limit)
def get_disc_votes(
    fingerprint: str,
    request: Request,
    db: Session = Depends(get_db),
) -> Any:
    """Return active dispute round votes and consensus tally for a disc."""
    request_id: str = getattr(request.state, "request_id", None) or str(uuid.uuid4())
    resolution = resolve_disc_identity(db, fingerprint)
    if resolution is None:
        return _error_response(request_id, "not_found", "Disc not found", 404)
    return get_active_vote_summary(db, resolution.disc, request_id)


@router.get("/disc/{fingerprint}/edits", response_model=DiscEditsListResponse)
@limiter.limit(_dynamic_limit)
def get_disc_edits(
    fingerprint: str,
    request: Request,
    db: Session = Depends(get_db),
) -> Any:
    """Return the edit history for a disc (R015)."""
    request_id: str = request.state.request_id

    resolution = resolve_disc_identity(db, fingerprint)
    if resolution is None:
        return _error_response(
            request_id, "not_found", f"No disc with fingerprint '{fingerprint}'", 404
        )
    disc = resolution.disc

    edits = (
        db.query(DiscEdit)
        .filter(DiscEdit.disc_id == disc.id)
        .order_by(DiscEdit.created_at.asc())
        .all()
    )

    user_ids = {e.user_id for e in edits if e.user_id is not None}
    users_by_id: dict[uuid.UUID, User] = {}
    if user_ids:
        for u in db.query(User).filter(User.id.in_(user_ids)).all():
            users_by_id[u.id] = u

    edit_responses = []
    for e in edits:
        u = users_by_id.get(e.user_id) if e.user_id else None
        edit_responses.append(
            DiscEditResponse(
                edit_type=e.edit_type,
                field_changed=e.field_changed,
                old_value=e.old_value,
                new_value=e.new_value,
                edit_note=e.edit_note,
                created_at=e.created_at.isoformat() if e.created_at else "",
                user_id=str(e.user_id) if e.user_id else None,
                username=u.username if u else None,
                display_name=u.display_name if u else None,
            )
        )

    return DiscEditsListResponse(
        request_id=request_id,
        fingerprint=disc.fingerprint,
        edits=edit_responses,
    )


# ---------------------------------------------------------------------------
# GET /v1/search
# ---------------------------------------------------------------------------
PAGE_SIZE = 20


@router.get("/search", response_model=SearchResponse)
@limiter.limit(_dynamic_limit)
def search_releases(
    request: Request,
    q: str | None = Query(default=None, max_length=200),
    type: str | None = Query(default=None),
    year: int | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    db: Session = Depends(get_db),
) -> Any:
    """Search releases by title with optional type/year filters and pagination."""
    request_id: str = request.state.request_id

    if not q or not q.strip():
        return _error_response(
            request_id, "bad_request", "Query parameter 'q' is required", 400
        )

    query_norm = normalize_search_text(q)
    query_tokens = tokenize_query(q)
    if not query_tokens:
        return SearchResponse(
            request_id=request_id,
            results=[],
            page=page,
            total_pages=0,
            total_results=0,
        )

    filtered = db.query(Release)
    if type is not None:
        filtered = filtered.filter(Release.content_type == type)
    if year is not None:
        filtered = filtered.filter(Release.year == year)

    all_title_clause = and_(
        *(Release.title.ilike(f"%{escape_like(tok)}%", escape="\\") for tok in query_tokens)
    )
    fast_total = filtered.filter(all_title_clause).count()

    if fast_total > 200:
        escaped_norm = escape_like(query_norm)
        rank_expr = case(
            (func.lower(Release.title) == query_norm, 0),
            (Release.title.ilike(f"{escaped_norm}%", escape="\\"), 1),
            (Release.title.ilike(f"%{escaped_norm}%", escape="\\"), 2),
            else_=3,
        )
        page_releases = (
            filtered.filter(all_title_clause)
            .options(selectinload(Release.discs))
            .order_by(
                rank_expr.asc(),
                Release.year.desc().nullslast(),
                func.lower(Release.title).asc(),
            )
            .offset((page - 1) * PAGE_SIZE)
            .limit(PAGE_SIZE)
            .all()
        )
        total_results = fast_total
        total_pages = max(1, math.ceil(total_results / PAGE_SIZE))
        page_items = [(100.0, rel) for rel in page_releases]
    else:
        title_ids = [
            row[0]
            for row in filtered.with_entities(Release.id)
            .filter(or_(*(Release.title.ilike(f"%{escape_like(tok)}%", escape="\\") for tok in query_tokens)))
            .limit(250)
            .all()
        ]
        disc_ids = [
            row[0]
            for row in filtered.with_entities(Release.id)
            .join(DiscRelease, DiscRelease.release_id == Release.id)
            .join(Disc, Disc.id == DiscRelease.disc_id)
            .filter(
                or_(
                    *[
                        c
                        for tok in query_tokens
                        for c in (
                            Disc.edition_name.ilike(f"%{escape_like(tok)}%", escape="\\"),
                            Disc.disc_label.ilike(f"%{escape_like(tok)}%", escape="\\"),
                        )
                    ]
                )
            )
            .distinct()
            .limit(100)
            .all()
        ]
        set_ids = [
            row[0]
            for row in filtered.with_entities(Release.id)
            .join(DiscSet, DiscSet.release_id == Release.id)
            .filter(or_(*(DiscSet.edition_name.ilike(f"%{escape_like(tok)}%", escape="\\") for tok in query_tokens)))
            .distinct()
            .limit(100)
            .all()
        ]
        candidate_ids = list(dict.fromkeys([*title_ids, *disc_ids, *set_ids]))

        if candidate_ids:
            candidates = (
                filtered.filter(Release.id.in_(candidate_ids))
                .options(
                    selectinload(Release.discs),
                    selectinload(Release.disc_sets),
                )
                .all()
            )
            scored: list[tuple[float, Release]] = []
            for rel in candidates:
                extra_texts = [
                    *(d.edition_name or "" for d in rel.discs),
                    *(d.disc_label or "" for d in rel.discs),
                    *(ds.edition_name or "" for ds in rel.disc_sets),
                ]
                score = score_match(query_norm, query_tokens, rel.title, extra_texts)
                if score > 0:
                    scored.append((score, rel))

            scored.sort(key=lambda item: (-item[0], -(item[1].year or 0), item[1].title.lower()))
            total_results = len(scored)
            total_pages = max(1, math.ceil(total_results / PAGE_SIZE)) if total_results > 0 else 0
            page_items = scored[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
        else:
            fuzzy_rows = (
                filtered.with_entities(Release.id, Release.title, Release.year)
                .limit(250)
                .all()
            )
            scored_ids: list[tuple[float, int, str, uuid.UUID]] = []
            for rel_id, rel_title, rel_year in fuzzy_rows:
                score = score_match(query_norm, query_tokens, rel_title, None)
                if score > 0:
                    scored_ids.append((score, rel_year or 0, rel_title.lower(), rel_id))
            scored_ids.sort(key=lambda item: (-item[0], -item[1], item[2]))
            total_results = len(scored_ids)
            total_pages = max(1, math.ceil(total_results / PAGE_SIZE)) if total_results > 0 else 0
            winning_ids = [item[3] for item in scored_ids[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]]
            if winning_ids:
                by_id = {
                    rel.id: rel
                    for rel in db.query(Release)
                    .filter(Release.id.in_(winning_ids))
                    .options(selectinload(Release.discs))
                    .all()
                }
                page_items = [(1.0, by_id[rid]) for rid in winning_ids if rid in by_id]
            else:
                page_items = []

    results = []
    for _, rel in page_items:
        linked_discs = rel.discs
        results.append(
            SearchResultRelease(
                id=str(rel.id),
                title=rel.title,
                year=rel.year,
                content_type=rel.content_type,
                tmdb_id=rel.tmdb_id,
                disc_count=len(linked_discs),
                discs=[
                    SearchDiscSummary(
                        fingerprint=d.fingerprint,
                        format=d.format,
                        edition_name=d.edition_name,
                        disc_number=d.disc_number,
                        status=d.status,
                    )
                    for d in linked_discs
                ],
            )
        )

    return SearchResponse(
        request_id=request_id,
        results=results,
        page=page,
        total_pages=total_pages,
        total_results=total_results,
    )
