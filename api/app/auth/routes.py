"""Auth routes — GitHub OAuth, Apple Sign-In, IndieAuth, and /v1/auth/me."""

import hashlib
import json
import logging
import os
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlparse

import httpx
import jwt as pyjwt
from authlib.integrations.starlette_client import OAuth, OAuthError
from cryptography.hazmat.primitives import serialization
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from pydantic import BaseModel
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.auth import config
from app.auth.crypto import decrypt_secret
from app.auth.deps import SESSION_COOKIE_NAME, get_current_user
from app.auth.indieauth import DiscoveryError, build_pinned_request, discover_endpoints, generate_pkce_pair, validate_url
from app.auth.jwt import create_access_token
from app.auth.merge import (
    MergeReauthMismatchError,
    PendingLinkInvalidError,
    resolve_auth,
)
from app.auth.users import ProviderAlreadyLinkedError
from app.deps import get_db
from app.models import AuthCode, OAuthState, PendingAccountLink, User
from app.rate_limit import AUTH_LIMIT, AUTH_WRITE_LIMIT, UNAUTH_LIMIT, limiter

logger = logging.getLogger(__name__)

_LINK_INTENT_SERIALIZER = URLSafeTimedSerializer(config.SECRET_KEY, salt="ovid-link-intent")


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _cookie_secure() -> bool:
    return os.environ.get("SESSION_COOKIE_SECURE", "false").strip().lower() in ("true", "1", "yes")


def _apply_link_token(
    request: Request, link_token: str, expected_provider: str | None = None
) -> None:
    if not link_token:
        return
    try:
        data = _LINK_INTENT_SERIALIZER.loads(link_token, max_age=300)
        if expected_provider is not None and data.get("provider") != expected_provider:
            raise HTTPException(
                status_code=400,
                detail={"error": "invalid_link_token", "reason": "Link token provider mismatch"},
            )
        uid = data.get("uid")
        if uid:
            request.session["link_to_user_id"] = str(uid)
    except (BadSignature, SignatureExpired):
        raise HTTPException(
            status_code=400,
            detail={"error": "invalid_link_token", "reason": "Link intent expired or invalid"},
        )


class AuthExchangeRequest(BaseModel):
    code: str

auth_router = APIRouter(prefix="/v1/auth", tags=["auth"])

# IndieAuth lives on a SEPARATE router (D-08). It is not one of the four headline
# providers, so main.py registers it only when the operator opts in via
# OVID_ENABLE_INDIEAUTH — disabled by default, its routes 404. This shrinks the
# default auth surface to exactly GitHub / Apple / Google / Mastodon.
indieauth_router = APIRouter(prefix="/v1/auth", tags=["auth"])

# ---------------------------------------------------------------------------
# OAuth client setup (authlib Starlette integration)
# ---------------------------------------------------------------------------
oauth = OAuth()

_GITHUB_CLIENT_ID = os.environ.get("GITHUB_CLIENT_ID", "")
_GITHUB_CLIENT_SECRET = os.environ.get("GITHUB_CLIENT_SECRET", "")
_OVID_API_URL = os.environ.get("OVID_API_URL", "http://localhost:8000")

# Apple Sign-In config (all four required for Apple to be active)
_APPLE_CLIENT_ID = os.environ.get("APPLE_CLIENT_ID", "")
_APPLE_TEAM_ID = os.environ.get("APPLE_TEAM_ID", "")
_APPLE_KEY_ID = os.environ.get("APPLE_KEY_ID", "")
_APPLE_PRIVATE_KEY = os.environ.get("APPLE_PRIVATE_KEY", "")  # PEM or base64-encoded PEM

_APPLE_CONFIGURED = bool(_APPLE_CLIENT_ID and _APPLE_TEAM_ID and _APPLE_KEY_ID and _APPLE_PRIVATE_KEY)

_GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
_GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")

if _GITHUB_CLIENT_ID:
    oauth.register(
        name="github",
        client_id=_GITHUB_CLIENT_ID,
        client_secret=_GITHUB_CLIENT_SECRET,
        access_token_url="https://github.com/login/oauth/access_token",
        authorize_url="https://github.com/login/oauth/authorize",
        api_base_url="https://api.github.com/",
        client_kwargs={"scope": "user:email read:user"},
    )

if _GOOGLE_CLIENT_ID:
    oauth.register(
        name="google",
        client_id=_GOOGLE_CLIENT_ID,
        client_secret=_GOOGLE_CLIENT_SECRET,
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )


# ---------------------------------------------------------------------------
# Shared web_redirect_uri validation (HI-02 — open redirect / JWT exfiltration)
# ---------------------------------------------------------------------------
def _validate_web_redirect_uri(uri: str) -> None:
    """Allowlist-check a caller-supplied ``web_redirect_uri`` before it is stored
    in the session.

    ``finalize_auth`` appends the freshly-minted 30-day JWT to this URL and 302s
    the browser there. A scheme-only check (the old behavior) lets an attacker
    point ``web_redirect_uri`` at an arbitrary absolute URL and exfiltrate the
    victim's JWT via an open redirect. The allowlist is derived from the
    deployment's own ``CORS_ORIGINS`` — the set of web origins this API already
    trusts — so no separate config surface is introduced. Fails CLOSED: an
    empty/unset allowlist or a wildcard ``CORS_ORIGINS`` rejects every specific
    host rather than permitting one.
    """
    parsed = urlparse(uri)
    if parsed.scheme not in ("http", "https"):
        raise HTTPException(
            status_code=400,
            detail={"error": "invalid_redirect_uri", "reason": "Host not allowed"},
        )

    allowed_hosts = {
        urlparse(origin.strip()).netloc
        for origin in os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(",")
        if origin.strip() and origin.strip() != "*"
    }
    # R-D2: Allow loopback callbacks for the CLI `ovid login` local listener
    # (127.0.0.1 with an explicit ephemeral port, http only — keeps localhost:3000
    # governed strictly by CORS_ORIGINS).
    if parsed.scheme == "http" and parsed.hostname == "127.0.0.1" and parsed.port is not None:
        return

    if parsed.netloc not in allowed_hosts:
        raise HTTPException(
            status_code=400,
            detail={"error": "invalid_redirect_uri", "reason": "Host not allowed"},
        )


def _default_web_callback_uri() -> str:
    """Return the deployment's web ``/auth/callback`` URL for browser error redirects."""
    web_url = os.environ.get("OVID_WEB_URL", "").strip()
    if web_url:
        return f"{web_url.rstrip('/')}/auth/callback"
    for origin in os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(","):
        cleaned = origin.strip()
        if cleaned and cleaned != "*" and urlparse(cleaned).scheme in ("http", "https"):
            return f"{cleaned.rstrip('/')}/auth/callback"
    return ""


def _callback_error_response(
    request: Request,
    *,
    status_code: int,
    error_code: str,
    reason: str,
):
    """Redirect browser OAuth callback errors back to the web app; raise HTTPException for API callers."""
    web_redirect_uri = request.session.pop("web_redirect_uri", "")
    accept = request.headers.get("accept", "").lower()
    sec_fetch_mode = request.headers.get("sec-fetch-mode", "").lower()
    is_browser_nav = "text/html" in accept or sec_fetch_mode == "navigate"
    target = web_redirect_uri or (_default_web_callback_uri() if is_browser_nav else "")
    if target:
        from starlette.responses import RedirectResponse

        separator = "&" if "?" in target else "?"
        return RedirectResponse(
            url=f"{target}{separator}{urlencode({'error': error_code})}",
            status_code=303,
        )
    raise HTTPException(
        status_code=status_code,
        detail={"error": error_code, "reason": reason},
    )


# ---------------------------------------------------------------------------
# Shared auth callback helper
# ---------------------------------------------------------------------------
def finalize_auth(
    request: Request,
    db: Session,
    provider: str,
    provider_id: str,
    email: str | None,
    display_name: str | None,
    email_verified: bool = False,
):
    """Thin route wrapper around the pure ``resolve_auth`` choke point.

    Reads the session-carried ROUTING state (``link_to_user_id``,
    ``web_redirect_uri``, ``pending_link_id``), delegates all identity resolution
    to ``resolve_auth`` (which decides login vs. verified-email merge OFFER vs.
    separate identity vs. re-auth consume), then maps the ``AuthResult`` onto the
    existing HTTP shapes.

    The old session-carried ``pending_link`` implicit-merge mechanism is gone: it
    merged the next login in the same browser session regardless of identity (the
    nOAuth flaw, D-04). The ONLY merge path now is ``resolve_auth``'s DB
    ``PendingAccountLink`` consumed by a matching re-auth. ``pending_link_id`` only
    ROUTES the callback; ownership is proven by the fresh OAuth round-trip.
    """
    link_to_user_id = request.session.pop("link_to_user_id", None)
    pending_link_id = request.session.pop("pending_link_id", None)

    try:
        result = resolve_auth(
            db,
            provider=provider,
            provider_id=provider_id,
            email=email,
            email_verified=email_verified,
            display_name=display_name,
            link_to_user_id=link_to_user_id,
            pending_link_id=pending_link_id,
        )
    except ProviderAlreadyLinkedError:
        return _callback_error_response(
            request,
            status_code=400,
            error_code="already_linked",
            reason="Provider is linked to another account",
        )
    except MergeReauthMismatchError:
        return _callback_error_response(
            request,
            status_code=400,
            error_code="merge_reauth_required",
            reason="Re-authenticate through an already-linked provider to complete the merge",
        )
    except PendingLinkInvalidError:
        return _callback_error_response(
            request,
            status_code=409,
            error_code="pending_link_invalid",
            reason="The merge request is invalid, expired, or already used",
        )

    # Verified-email match → a merge OFFER (never an attach). The merge only
    # completes when the existing account re-auths through an already-linked
    # provider (see resolve_auth's consume path).
    if result.merge_offer is not None:
        # ME-02: the internal existing_user_id is deliberately NOT included — the
        # client only needs pending_link_id to drive re-auth, and returning the
        # internal user UUID here would enable user/email enumeration.
        merge_payload = {
            "error": "email_conflict",
            "pending_link_id": str(result.merge_offer.id),
        }

        # D-04: with a web_redirect_uri in session, 302 the browser back to the web
        # app carrying the same enumeration-safe payload (mirrors the success-path
        # redirect below) instead of dead-ending on raw JSON on the API host. Popped
        # here (not just at l.193) so the merge branch consumes it exactly once —
        # the success-path pop below never runs on this branch.
        web_redirect_uri = request.session.pop("web_redirect_uri", "")
        if web_redirect_uri:
            from starlette.responses import RedirectResponse
            separator = "&" if "?" in web_redirect_uri else "?"
            redirect_url = f"{web_redirect_uri}{separator}{urlencode(merge_payload)}"
            return RedirectResponse(url=redirect_url, status_code=302)

        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=409, content=merge_payload)

    user = result.user

    web_redirect_uri = request.session.pop("web_redirect_uri", "")
    if web_redirect_uri:
        # SEC-01: issue a single-use 60s auth code instead of putting JWT in URL
        code = secrets.token_urlsafe(32)
        db.add(
            AuthCode(
                code_hash=_hash_token(code),
                user_id=user.id,
                expires_at=datetime.now(timezone.utc) + timedelta(seconds=60),
            )
        )
        db.commit()
        from starlette.responses import RedirectResponse
        separator = "&" if "?" in web_redirect_uri else "?"
        redirect_url = f"{web_redirect_uri}{separator}{urlencode({'code': code})}"
        return RedirectResponse(url=redirect_url, status_code=302)

    jwt_token = create_access_token(user.id)
    return {
        "token": jwt_token,
        "user": {
            "id": str(user.id),
            "username": user.username,
            "display_name": user.display_name,
        },
    }


@auth_router.post("/exchange")
@limiter.limit(AUTH_WRITE_LIMIT)
def exchange_auth_code(
    request: Request,
    body: AuthExchangeRequest,
    db: Session = Depends(get_db),
):
    """Exchange a single-use authorization code for an HttpOnly session cookie + JWT."""
    now = datetime.now(timezone.utc)
    auth_code = db.query(AuthCode).filter_by(code_hash=_hash_token(body.code)).first()
    if auth_code is None or _ensure_utc(auth_code.expires_at) <= now:
        raise HTTPException(
            status_code=401,
            detail={"error": "invalid_code", "reason": "Authorization code is invalid or expired"},
        )

    result = db.execute(
        update(AuthCode)
        .where(AuthCode.code_hash == auth_code.code_hash, AuthCode.used_at.is_(None))
        .values(used_at=now)
    )
    db.commit()
    if result.rowcount != 1:
        raise HTTPException(
            status_code=401,
            detail={"error": "invalid_code", "reason": "Authorization code is invalid or expired"},
        )

    user = db.query(User).filter(User.id == auth_code.user_id).first()
    if user is None:
        raise HTTPException(status_code=401, detail={"error": "invalid_code"})

    jwt_token = create_access_token(user.id)
    resp = JSONResponse(
        content={
            "token": jwt_token,
            "user": {
                "id": str(user.id),
                "username": user.username,
                "display_name": user.display_name,
                "role": user.role,
            },
        }
    )
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=jwt_token,
        httponly=True,
        secure=_cookie_secure(),
        samesite="lax",
        path="/",
        max_age=config.JWT_EXPIRY_DAYS * 86400,
    )
    return resp


@auth_router.post("/logout")
@limiter.limit(UNAUTH_LIMIT)
def auth_logout(request: Request):
    """Clear the HttpOnly session cookie."""
    resp = JSONResponse(content={"status": "logged_out"})
    resp.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return resp


@auth_router.get("/pending-link/{pending_link_id}")
@limiter.limit(UNAUTH_LIMIT)
def validate_pending_link(
    request: Request,
    pending_link_id: str,
    db: Session = Depends(get_db),
):
    """Check whether a pending_link_id is active without leaking user/email info (WR-04)."""
    try:
        pid = uuid.UUID(pending_link_id)
    except ValueError:
        raise HTTPException(status_code=404, detail={"error": "not_found"})

    now = datetime.now(timezone.utc)
    row = db.query(PendingAccountLink).filter(PendingAccountLink.id == pid).first()
    if row is None or row.consumed_at is not None or _ensure_utc(row.expires_at) <= now:
        raise HTTPException(status_code=404, detail={"error": "not_found"})

    return {"valid": True}


# ---------------------------------------------------------------------------
# GitHub OAuth
# ---------------------------------------------------------------------------
@auth_router.get("/github/login")
@limiter.limit(UNAUTH_LIMIT)
async def github_login(
    request: Request,
    web_redirect_uri: str = "",
    pending_link_id: str = "",
    link_token: str = "",
):
    """Redirect to GitHub authorization page."""
    if not _GITHUB_CLIENT_ID:
        raise HTTPException(status_code=501, detail="GitHub OAuth not configured")

    _apply_link_token(request, link_token, expected_provider="github")

    if web_redirect_uri:
        _validate_web_redirect_uri(web_redirect_uri)
        request.session["web_redirect_uri"] = web_redirect_uri

    if pending_link_id:
        request.session["pending_link_id"] = pending_link_id

    redirect_uri = f"{_OVID_API_URL}/v1/auth/github/callback"
    return await oauth.github.authorize_redirect(request, redirect_uri)


@auth_router.get("/github/callback")
@limiter.limit(AUTH_WRITE_LIMIT)
async def github_callback(request: Request, db: Session = Depends(get_db)):
    """Exchange GitHub auth code for token, upsert user, return JWT."""
    if not _GITHUB_CLIENT_ID:
        raise HTTPException(status_code=501, detail="GitHub OAuth not configured")

    # Exchange code for access token
    try:
        token = await oauth.github.authorize_access_token(request)
    except OAuthError as e:
        logger.warning("auth_failed provider=github reason=oauth_error detail=%s", str(e))
        return _callback_error_response(request, status_code=401, error_code="auth_failed", reason=str(e))
    except Exception as e:
        logger.warning("auth_failed provider=github reason=token_exchange detail=%s", str(e))
        return _callback_error_response(request, status_code=502, error_code="gateway_timeout", reason="Token exchange failed")

    if not token or "access_token" not in token:
        logger.warning("auth_failed provider=github reason=no_access_token")
        return _callback_error_response(request, status_code=401, error_code="auth_failed", reason="No access token received")

    # Fetch user profile from GitHub API
    try:
        resp = await oauth.github.get("user", token=token)
        if resp.status_code != 200:
            logger.warning("auth_failed provider=github reason=api_error status=%d", resp.status_code)
            return _callback_error_response(
                request,
                status_code=401 if resp.status_code == 401 else 502,
                error_code="provider_error",
                reason=f"GitHub API returned {resp.status_code}",
            )
        github_user = resp.json()
    except HTTPException:
        raise
    except Exception as e:
        logger.warning("auth_failed provider=github reason=api_fetch detail=%s", str(e))
        return _callback_error_response(request, status_code=502, error_code="provider_error", reason="Failed to fetch user profile")

    github_id = github_user.get("id")
    if not github_id:
        logger.warning("auth_failed provider=github reason=malformed_response")
        return _callback_error_response(request, status_code=401, error_code="provider_error", reason="Malformed GitHub response")

    # Verified-email signal (D-05, Pitfall 2): GET /user's `email` is a display value
    # GitHub does NOT guarantee is verified. The trust signal is GET /user/emails'
    # primary+verified entry (the `user:email` scope is already requested). Fall back
    # to the profile email (display-only, email_verified=False) if the call is
    # unavailable or has no primary+verified entry — never 500 on this path.
    github_email = github_user.get("email")
    email_verified = False
    try:
        emails_resp = await oauth.github.get("user/emails", token=token)
        if emails_resp.status_code == 200:
            entries = emails_resp.json()
            if isinstance(entries, list):
                primary_verified = next(
                    (e for e in entries if e.get("primary") and e.get("verified")),
                    None,
                )
                if primary_verified is not None:
                    github_email = primary_verified.get("email")
                    email_verified = True
    except Exception as e:
        logger.warning("github_user_emails_fetch_failed detail=%s", str(e))

    return finalize_auth(
        request,
        db,
        provider="github",
        provider_id=str(github_id),
        email=github_email,
        display_name=github_user.get("name") or github_user.get("login"),
        email_verified=email_verified,
    )


# ---------------------------------------------------------------------------
# /v1/auth/me — current user info
# ---------------------------------------------------------------------------
@auth_router.get("/me")
@limiter.limit(AUTH_LIMIT)
def auth_me(request: Request, current_user: User = Depends(get_current_user)):
    """Return the authenticated user's profile."""
    return {
        "id": str(current_user.id),
        "username": current_user.username,
        "email": current_user.email,
        "display_name": current_user.display_name,
        "role": current_user.role,
        "email_verified": current_user.email_verified,
    }


# ---------------------------------------------------------------------------
# Apple Sign-In helpers
# ---------------------------------------------------------------------------

def _load_apple_private_key():
    """Load Apple ES256 private key from env (PEM text or base64-encoded PEM)."""
    import base64

    raw = _APPLE_PRIVATE_KEY
    if not raw:
        return None

    # If it doesn't look like PEM, try base64 decode
    if "BEGIN" not in raw:
        try:
            raw = base64.b64decode(raw).decode("utf-8")
        except Exception:
            return None

    try:
        return serialization.load_pem_private_key(raw.encode("utf-8"), password=None)
    except Exception:
        return None


def generate_apple_client_secret() -> str:
    """Generate the JWT client_secret Apple requires for token exchange.

    Apple's client_secret is itself a JWT signed with ES256 using the team's
    private key. Apple permits up to 6 months, but we deliberately mint a
    short-lived (~300s) secret regenerated on every token exchange (AUTH-03,
    D-10): per-exchange regeneration IS the automated rotation, and the short
    exp collapses the credential-theft/replay window from months to minutes.
    The ~5-minute lifetime tolerates clock skew and retries (D-11).
    """
    private_key = _load_apple_private_key()
    if not private_key:
        raise RuntimeError("Apple private key not loaded")

    now = int(time.time())
    payload = {
        "iss": _APPLE_TEAM_ID,
        "iat": now,
        "exp": now + 300,  # ~5 minutes — regenerated per exchange (AUTH-03, D-10/D-11)
        "aud": "https://appleid.apple.com",
        "sub": _APPLE_CLIENT_ID,
    }
    headers = {
        "kid": _APPLE_KEY_ID,
        "alg": "ES256",
    }
    return pyjwt.encode(payload, private_key, algorithm="ES256", headers=headers)


# ---------------------------------------------------------------------------
# Apple Sign-In
# ---------------------------------------------------------------------------

_APPLE_AUTH_URL = "https://appleid.apple.com/auth/authorize"
_APPLE_TOKEN_URL = "https://appleid.apple.com/auth/token"


@auth_router.get("/apple/login")
@limiter.limit(UNAUTH_LIMIT)
async def apple_login(
    request: Request,
    web_redirect_uri: str = "",
    pending_link_id: str = "",
    link_token: str = "",
    db: Session = Depends(get_db),
):
    """Redirect to Apple's OIDC authorization endpoint."""
    if not _APPLE_CONFIGURED:
        if web_redirect_uri:
            _validate_web_redirect_uri(web_redirect_uri)
            from starlette.responses import RedirectResponse

            separator = "&" if "?" in web_redirect_uri else "?"
            return RedirectResponse(
                url=f"{web_redirect_uri}{separator}{urlencode({'error': 'provider_not_configured'})}",
                status_code=303,
            )
        raise HTTPException(status_code=501, detail="Apple Sign-In not configured")

    _apply_link_token(request, link_token, expected_provider="apple")

    if web_redirect_uri:
        _validate_web_redirect_uri(web_redirect_uri)
        request.session["web_redirect_uri"] = web_redirect_uri

    if pending_link_id:
        request.session["pending_link_id"] = pending_link_id

    redirect_uri = f"{_OVID_API_URL}/v1/auth/apple/callback"
    state = secrets.token_urlsafe(32)
    request.session["apple_state"] = state

    # Persist state server-side so cross-site POST (response_mode=form_post)
    # survives SameSite=Lax cookie suppression (G-07-3 / SEC-06).
    db.add(
        OAuthState(
            state_hash=_hash_token(state),
            provider="apple",
            web_redirect_uri=request.session.get("web_redirect_uri"),
            link_to_user_id=request.session.get("link_to_user_id"),
            pending_link_id=request.session.get("pending_link_id"),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        )
    )
    db.commit()

    params = {
        "client_id": _APPLE_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "name email",
        "response_mode": "form_post",
        "state": state,
    }
    qs = urlencode(params)
    from starlette.responses import RedirectResponse
    return RedirectResponse(url=f"{_APPLE_AUTH_URL}?{qs}")


@auth_router.api_route("/apple/callback", methods=["POST", "GET"])
@limiter.limit(AUTH_WRITE_LIMIT)
async def apple_callback(request: Request, db: Session = Depends(get_db)):
    """Exchange Apple auth code for tokens, decode ID token, upsert user."""
    if not _APPLE_CONFIGURED:
        raise HTTPException(status_code=501, detail="Apple Sign-In not configured")

    code: str | None = None
    state: str | None = None
    apple_display_name: str | None = None
    if request.method == "POST":
        from urllib.parse import parse_qs

        raw_body = (await request.body()).decode("utf-8", errors="replace")
        form_qs = parse_qs(raw_body)
        code = form_qs.get("code", [None])[0]
        state = form_qs.get("state", [None])[0]
        user_raw = form_qs.get("user", [None])[0]
        if user_raw:
            try:
                user_data = json.loads(user_raw)
                if isinstance(user_data, dict):
                    name_obj = user_data.get("name")
                    if isinstance(name_obj, dict):
                        parts = [
                            part.strip()
                            for part in (name_obj.get("firstName"), name_obj.get("lastName"))
                            if isinstance(part, str) and part.strip()
                        ]
                        if parts:
                            apple_display_name = " ".join(parts)[:100].strip() or None
            except (json.JSONDecodeError, TypeError, ValueError):
                pass
    if not code:
        code = request.query_params.get("code")
    if not state:
        state = request.query_params.get("state")

    if not code:
        return _callback_error_response(request, status_code=401, error_code="auth_failed", reason="No authorization code")

    now = datetime.now(timezone.utc)
    db_state = (
        db.query(OAuthState).filter_by(state_hash=_hash_token(state), provider="apple").first()
        if state
        else None
    )
    if db_state is not None:
        if _ensure_utc(db_state.expires_at) <= now:
            return _callback_error_response(request, status_code=401, error_code="auth_failed", reason="State mismatch")
        result = db.execute(
            update(OAuthState)
            .where(OAuthState.state_hash == db_state.state_hash, OAuthState.used_at.is_(None))
            .values(used_at=now)
        )
        db.commit()
        if result.rowcount != 1:
            return _callback_error_response(request, status_code=401, error_code="auth_failed", reason="State mismatch")
        if db_state.web_redirect_uri and not request.session.get("web_redirect_uri"):
            request.session["web_redirect_uri"] = db_state.web_redirect_uri
        if db_state.link_to_user_id and not request.session.get("link_to_user_id"):
            request.session["link_to_user_id"] = db_state.link_to_user_id
        if db_state.pending_link_id and not request.session.get("pending_link_id"):
            request.session["pending_link_id"] = db_state.pending_link_id
    else:
        expected_state = request.session.pop("apple_state", None)
        if not expected_state or not state or not secrets.compare_digest(state, expected_state):
            return _callback_error_response(request, status_code=401, error_code="auth_failed", reason="State mismatch")

    # Generate the JWT client_secret Apple requires
    try:
        client_secret = generate_apple_client_secret()
    except Exception as e:
        logger.error("apple_client_secret_failed detail=%s", str(e))
        return _callback_error_response(request, status_code=502, error_code="provider_error", reason="Failed to generate client secret")

    redirect_uri = f"{_OVID_API_URL}/v1/auth/apple/callback"

    # Exchange code for tokens
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                _APPLE_TOKEN_URL,
                data={
                    "client_id": _APPLE_CLIENT_ID,
                    "client_secret": client_secret,
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": redirect_uri,
                },
                timeout=10.0,
            )
    except httpx.TimeoutException:
        logger.warning("auth_failed provider=apple reason=timeout")
        return _callback_error_response(request, status_code=502, error_code="gateway_timeout", reason="Apple token exchange timed out")
    except Exception as e:
        logger.warning("auth_failed provider=apple reason=token_exchange detail=%s", str(e))
        return _callback_error_response(request, status_code=502, error_code="provider_error", reason="Token exchange failed")

    if resp.status_code != 200:
        logger.warning("auth_failed provider=apple reason=token_error status=%d", resp.status_code)
        return _callback_error_response(request, status_code=401, error_code="auth_failed", reason="Apple token exchange failed")

    token_data = resp.json()
    id_token = token_data.get("id_token")
    if not id_token:
        logger.warning("auth_failed provider=apple reason=no_id_token")
        return _callback_error_response(request, status_code=401, error_code="provider_error", reason="No ID token in response")

    # Decode the ID token verifying against Apple's JWKS
    try:
        jwks_client = pyjwt.PyJWKClient("https://appleid.apple.com/auth/keys", cache_keys=True)
        signing_key = jwks_client.get_signing_key_from_jwt(id_token)
        claims = pyjwt.decode(
            id_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=_APPLE_CLIENT_ID,
            issuer="https://appleid.apple.com",
            options={"verify_signature": True}
        )
    except pyjwt.PyJWKClientError as e:
        logger.warning("auth_failed provider=apple reason=jwks_error detail=%s", str(e))
        return _callback_error_response(request, status_code=502, error_code="provider_error", reason="Failed to fetch Apple JWKS")
    except pyjwt.InvalidTokenError as e:
        logger.warning("auth_failed provider=apple reason=invalid_id_token detail=%s", str(e))
        return _callback_error_response(request, status_code=401, error_code="invalid_token", reason="Invalid Apple ID token")

    apple_sub = claims.get("sub")
    if not apple_sub:
        logger.warning("auth_failed provider=apple reason=malformed_id_token")
        return _callback_error_response(request, status_code=401, error_code="invalid_token", reason="ID token missing sub claim")

    apple_email = claims.get("email")
    # Apple returns email_verified from its already-JWKS-verified ID token, but as a
    # string "true"/"false" in some issuance paths (Pitfall 3) — normalize both forms.
    apple_email_verified = str(claims.get("email_verified", "")).strip().lower() == "true"

    return finalize_auth(
        request,
        db,
        provider="apple",
        provider_id=apple_sub,
        email=apple_email,
        display_name=apple_display_name,
        email_verified=apple_email_verified,
    )


# ---------------------------------------------------------------------------
# IndieAuth
# ---------------------------------------------------------------------------

@indieauth_router.get("/indieauth/login")
@limiter.limit(UNAUTH_LIMIT)
async def indieauth_login(request: Request, url: str = "", web_redirect_uri: str = "", pending_link_id: str = ""):
    """Begin IndieAuth flow: discover endpoints, redirect to authorization_endpoint."""
    if not url:
        raise HTTPException(status_code=400, detail={"error": "missing_url", "reason": "url query param required"})

    if web_redirect_uri:
        _validate_web_redirect_uri(web_redirect_uri)
        request.session["web_redirect_uri"] = web_redirect_uri

    if pending_link_id:
        request.session["pending_link_id"] = pending_link_id

    try:
        # AUTH-10 / D-09: the localhost bypass is derived from the single source of
        # truth (config.ALLOW_LOCALHOST_BYPASS, False under OVID_ENV=production),
        # read as a MODULE attribute at call time — never a hardcoded truthy literal.
        # This makes the dev-only bypass provably unreachable in production.
        validated_url = validate_url(url, allow_localhost=config.ALLOW_LOCALHOST_BYPASS)
    except ValueError as e:
        raise HTTPException(status_code=400, detail={"error": "invalid_url", "reason": str(e)})

    try:
        endpoints = await discover_endpoints(
            validated_url, allow_localhost=config.ALLOW_LOCALHOST_BYPASS
        )
    except DiscoveryError as e:
        raise HTTPException(status_code=400, detail={"error": "discovery_failed", "reason": str(e)})

    # Generate PKCE pair
    code_verifier, code_challenge = generate_pkce_pair()

    # Generate state
    state = secrets.token_urlsafe(32)

    # Store in session for callback
    request.session["indieauth_state"] = state
    request.session["indieauth_code_verifier"] = code_verifier
    request.session["indieauth_me"] = validated_url
    request.session["indieauth_token_endpoint"] = endpoints["token_endpoint"]

    redirect_uri = f"{_OVID_API_URL}/v1/auth/indieauth/callback"
    client_id = _OVID_API_URL

    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "me": validated_url,
    }
    qs = urlencode(params)

    from starlette.responses import RedirectResponse
    return RedirectResponse(url=f"{endpoints['authorization_endpoint']}?{qs}")


@indieauth_router.get("/indieauth/callback")
@limiter.limit(AUTH_WRITE_LIMIT)
async def indieauth_callback(request: Request, db: Session = Depends(get_db)):
    """Exchange IndieAuth code for token, upsert user."""
    code = request.query_params.get("code")
    state = request.query_params.get("state")

    if not code:
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "No authorization code"})

    # Verify state (pop before token exchange to prevent replay)
    expected_state = request.session.pop("indieauth_state", None)
    code_verifier = request.session.pop("indieauth_code_verifier", "")
    request.session.pop("indieauth_me", None)
    token_endpoint = request.session.pop("indieauth_token_endpoint", "")
    if not expected_state or not state or not secrets.compare_digest(state, expected_state):
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "State mismatch"})

    if not token_endpoint:
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "No token endpoint in session"})

    redirect_uri = f"{_OVID_API_URL}/v1/auth/indieauth/callback"
    client_id = _OVID_API_URL

    # Exchange code at token endpoint (SSRF-hardened IP pinning)
    try:
        pinned_url, pin_headers, pin_extensions = build_pinned_request(
            token_endpoint, allow_localhost=config.ALLOW_LOCALHOST_BYPASS
        )
    except DiscoveryError as e:
        raise HTTPException(status_code=400, detail={"error": "invalid_token_endpoint", "reason": str(e)})

    try:
        async with httpx.AsyncClient(follow_redirects=False) as client:
            resp = await client.post(
                pinned_url,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "client_id": client_id,
                    "redirect_uri": redirect_uri,
                    "code_verifier": code_verifier,
                },
                headers=pin_headers,
                extensions=pin_extensions,
                timeout=10.0,
            )
    except httpx.TimeoutException:
        logger.warning("auth_failed provider=indieauth reason=timeout")
        raise HTTPException(status_code=502, detail={"error": "gateway_timeout", "reason": "Token exchange timed out"})
    except Exception as e:
        logger.warning("auth_failed provider=indieauth reason=token_exchange detail=%s", str(e))
        raise HTTPException(status_code=502, detail={"error": "provider_error", "reason": "Token exchange failed"})

    if resp.status_code != 200:
        logger.warning("auth_failed provider=indieauth reason=token_error status=%d body=%s", resp.status_code, resp.text[:200])
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "Token exchange failed"})

    token_data = resp.json()
    me_url = token_data.get("me")
    if not me_url:
        logger.warning("auth_failed provider=indieauth reason=no_me_field")
        raise HTTPException(status_code=401, detail={"error": "provider_error", "reason": "Token response missing 'me' field"})

    return finalize_auth(
        request,
        db,
        provider="indieauth",
        provider_id=me_url,
        email=None,
        display_name=me_url,
        # D-06: IndieAuth never yields a verified email — never eligible to merge.
        email_verified=False,
    )

# ---------------------------------------------------------------------------
# Google OAuth
# ---------------------------------------------------------------------------
@auth_router.get("/google/login")
@limiter.limit(UNAUTH_LIMIT)
async def google_login(
    request: Request,
    web_redirect_uri: str = "",
    pending_link_id: str = "",
    link_token: str = "",
):
    """Redirect to Google authorization page."""
    if not _GOOGLE_CLIENT_ID:
        raise HTTPException(status_code=501, detail="Google OAuth not configured")

    _apply_link_token(request, link_token, expected_provider="google")

    if web_redirect_uri:
        _validate_web_redirect_uri(web_redirect_uri)
        request.session["web_redirect_uri"] = web_redirect_uri

    if pending_link_id:
        request.session["pending_link_id"] = pending_link_id

    redirect_uri = f"{_OVID_API_URL}/v1/auth/google/callback"
    return await oauth.google.authorize_redirect(request, redirect_uri)


@auth_router.get("/google/callback")
@limiter.limit(AUTH_WRITE_LIMIT)
async def google_callback(request: Request, db: Session = Depends(get_db)):
    """Exchange Google auth code for token, upsert user, return JWT."""
    if not _GOOGLE_CLIENT_ID:
        raise HTTPException(status_code=501, detail="Google OAuth not configured")

    # Exchange code for access token
    try:
        token = await oauth.google.authorize_access_token(request)
    except OAuthError as e:
        logger.warning("auth_failed provider=google reason=oauth_error detail=%s", str(e))
        return _callback_error_response(request, status_code=401, error_code="auth_failed", reason=str(e))
    except Exception as e:
        logger.warning("auth_failed provider=google reason=token_exchange detail=%s", str(e))
        return _callback_error_response(request, status_code=502, error_code="gateway_timeout", reason="Token exchange failed")

    if not token:
        logger.warning("auth_failed provider=google reason=no_token")
        return _callback_error_response(request, status_code=401, error_code="auth_failed", reason="No token received")

    # Since we use OpenID Connect, userinfo is parsed automatically by authlib
    # if we have server_metadata_url.
    userinfo = token.get("userinfo")
    if not userinfo:
        logger.warning("auth_failed provider=google reason=no_userinfo")
        return _callback_error_response(request, status_code=401, error_code="auth_failed", reason="No userinfo received")

    google_sub = userinfo.get("sub")
    if not google_sub:
        logger.warning("auth_failed provider=google reason=malformed_response")
        return _callback_error_response(request, status_code=401, error_code="provider_error", reason="Malformed Google response")

    # authlib's OIDC client already verified the id_token signature/iss/aud/nonce and
    # populated token["userinfo"] from those verified claims — read email_verified
    # directly (no extra HTTP call needed).
    email_verified = bool(userinfo.get("email_verified"))

    return finalize_auth(
        request,
        db,
        provider="google",
        provider_id=google_sub,
        email=userinfo.get("email"),
        display_name=userinfo.get("name"),
        email_verified=email_verified,
    )

# ---------------------------------------------------------------------------
# Mastodon OAuth
# ---------------------------------------------------------------------------

from app.auth.mastodon import validate_mastodon_domain, get_or_register_client
from app.models import MastodonOAuthClient

@auth_router.get("/mastodon/login")
@limiter.limit(UNAUTH_LIMIT)
async def mastodon_login(
    request: Request,
    domain: str = "",
    web_redirect_uri: str = "",
    pending_link_id: str = "",
    link_token: str = "",
    db: Session = Depends(get_db),
):
    """Begin Mastodon OAuth flow."""
    _apply_link_token(request, link_token, expected_provider="mastodon")

    if not domain:
        raise HTTPException(status_code=400, detail={"error": "missing_domain", "reason": "domain query param required"})

    if web_redirect_uri:
        _validate_web_redirect_uri(web_redirect_uri)
        request.session["web_redirect_uri"] = web_redirect_uri

    if pending_link_id:
        request.session["pending_link_id"] = pending_link_id

    try:
        domain, pinned_ip = validate_mastodon_domain(domain)
    except ValueError as e:
        raise HTTPException(status_code=400, detail={"error": "invalid_domain", "reason": str(e)})

    # Get or register client — registration connects to the IP validated
    # above (T-1-07), and the callback reuses it from the session so no
    # outbound call in this flow ever re-resolves the domain.
    client = await get_or_register_client(db, domain, pinned_ip=pinned_ip)
    request.session["mastodon_ip"] = pinned_ip
    
    # Generate state
    state = secrets.token_urlsafe(32)
    request.session["mastodon_state"] = state
    request.session["mastodon_domain"] = domain

    redirect_uri = f"{_OVID_API_URL}/v1/auth/mastodon/callback"
    params = {
        "client_id": client.client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "read",
        "state": state,
    }
    qs = urlencode(params)

    from starlette.responses import RedirectResponse
    return RedirectResponse(url=f"https://{domain}/oauth/authorize?{qs}")

@auth_router.get("/mastodon/callback")
@limiter.limit(AUTH_WRITE_LIMIT)
async def mastodon_callback(request: Request, db: Session = Depends(get_db)):
    """Exchange Mastodon code for token, verify account, upsert user."""
    code = request.query_params.get("code")
    state = request.query_params.get("state")
    
    if not code:
        return _callback_error_response(request, status_code=401, error_code="auth_failed", reason="No authorization code")
        
    expected_state = request.session.pop("mastodon_state", None)
    domain = request.session.pop("mastodon_domain", None)
    pinned_ip = request.session.pop("mastodon_ip", None)

    if not expected_state or not state or not secrets.compare_digest(state, expected_state):
        return _callback_error_response(request, status_code=401, error_code="auth_failed", reason="State mismatch")
        
    if not domain:
        return _callback_error_response(request, status_code=401, error_code="auth_failed", reason="Session missing domain")
        
    client = db.query(MastodonOAuthClient).filter_by(domain=domain).first()
    if not client:
        return _callback_error_response(request, status_code=500, error_code="internal_error", reason="Client registration lost")
        
    redirect_uri = f"{_OVID_API_URL}/v1/auth/mastodon/callback"

    # T-1-07: reuse the IP validated at login time for the token exchange
    # and account-verify calls — rebinding the domain between login and
    # callback must not send these requests to an internal address.  The
    # URL host is the pinned IP while Host/SNI carry the real domain, so
    # TLS still verifies the instance certificate against the domain.
    # Sessions created before this fix carry no pin; they keep the old
    # (re-resolving) behavior until they expire.
    if pinned_ip:
        connect_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
        pinned_headers = {"Host": domain}
        pinned_extensions = {"sni_hostname": domain.encode("ascii")}
    else:
        connect_host = domain
        pinned_headers = {}
        pinned_extensions = {}

    try:
        async with httpx.AsyncClient() as http_client:
            # Token exchange
            token_resp = await http_client.post(
                f"https://{connect_host}/oauth/token",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "client_id": client.client_id,
                    "client_secret": decrypt_secret(client.client_secret),
                    "redirect_uri": redirect_uri,
                },
                headers=pinned_headers,
                extensions=pinned_extensions,
                timeout=10.0
            )
            
            if token_resp.status_code != 200:
                logger.warning("auth_failed provider=mastodon reason=token_error status=%d", token_resp.status_code)
                return _callback_error_response(request, status_code=401, error_code="auth_failed", reason="Token exchange failed")
                
            token_data = token_resp.json()
            access_token = token_data.get("access_token")
            if not access_token:
                logger.warning("auth_failed provider=mastodon reason=no_access_token")
                return _callback_error_response(request, status_code=401, error_code="provider_error", reason="No access token received")
                
            # Verify credentials
            verify_resp = await http_client.get(
                f"https://{connect_host}/api/v1/accounts/verify_credentials",
                headers={**pinned_headers, "Authorization": f"Bearer {access_token}"},
                extensions=pinned_extensions,
                timeout=10.0
            )
            
            if verify_resp.status_code != 200:
                logger.warning("auth_failed provider=mastodon reason=verify_error status=%d", verify_resp.status_code)
                return _callback_error_response(request, status_code=502, error_code="provider_error", reason="Failed to verify credentials")
                
            account_data = verify_resp.json()
            account_id = account_data.get("id")
            username = account_data.get("username")
            display_name = account_data.get("display_name")
            
            if not account_id or not username:
                logger.warning("auth_failed provider=mastodon reason=malformed_account")
                return _callback_error_response(request, status_code=502, error_code="provider_error", reason="Malformed account data")
                
    except httpx.TimeoutException:
        logger.warning("auth_failed provider=mastodon reason=timeout")
        return _callback_error_response(request, status_code=504, error_code="gateway_timeout", reason="Communication with Mastodon instance timed out")
    except Exception as e:
        if isinstance(e, HTTPException):
            raise e
        # LO-02: log the real exception server-side only — reflecting str(e)
        # to the client can leak internal DNS/host/connection details for a
        # user-supplied Mastodon domain.
        logger.warning("auth_failed provider=mastodon reason=request_error detail=%s", str(e))
        return _callback_error_response(request, status_code=502, error_code="bad_gateway", reason="Request to the Mastodon instance failed")

    # Upsert user
    provider_id = f"{domain}:{account_id}"
    
    # Provide placeholder email scoped by instance domain to avoid cross-instance collision (BUG-01)
    placeholder_email = f"mastodon_{domain}_{account_id}@noemail.placeholder"
    
    return finalize_auth(
        request,
        db,
        provider="mastodon",
        provider_id=provider_id,
        email=placeholder_email,
        display_name=display_name or username,
        # D-06: Mastodon gives no verified email (placeholder) — never eligible to merge.
        email_verified=False,
    )

# ---------------------------------------------------------------------------
# Account Linking
# ---------------------------------------------------------------------------
@auth_router.get("/providers")
@limiter.limit(AUTH_LIMIT)
def list_providers(request: Request, current_user: User = Depends(get_current_user)):
    """List all OAuth providers linked to the current user."""
    return {"providers": [link.provider for link in current_user.oauth_links]}

@auth_router.post("/link/{provider}")
@limiter.limit(AUTH_WRITE_LIMIT)
def link_provider(
    provider: str,
    request: Request,
    mode: str = "",
    web_redirect_uri: str = "",
    domain: str = "",
    current_user: User = Depends(get_current_user),
):
    """Begin explicit linking flow for a provider."""
    if provider not in ["github", "apple", "google", "mastodon", "indieauth"]:
        raise HTTPException(status_code=400, detail={"error": "invalid_provider", "reason": "Unsupported provider"})
    
    # indieauth (and mastodon without a domain) need a url/domain to begin
    # their flow (see their respective /login routes' `url`/`domain` query
    # params) — refuse explicitly rather than redirecting to a login route that
    # will itself 400 on a missing domain/url (R-3).
    normalized_domain = ""
    if provider == "indieauth":
        raise HTTPException(
            status_code=400,
            detail={
                "error": "link_requires_domain",
                "reason": "This provider requires a domain/url; link via the provider's own login flow with that parameter set.",
            },
        )
    if provider == "mastodon":
        stripped_domain = domain.strip()
        if not stripped_domain:
            raise HTTPException(
                status_code=400,
                detail={
                    "error": "link_requires_domain",
                    "reason": "This provider requires a domain/url; link via the provider's own login flow with that parameter set.",
                },
            )
        try:
            normalized_domain, _ = validate_mastodon_domain(stripped_domain)
        except ValueError as e:
            raise HTTPException(status_code=400, detail={"error": "invalid_domain", "reason": str(e)})

    request.session["link_to_user_id"] = str(current_user.id)
    link_token = _LINK_INTENT_SERIALIZER.dumps({"uid": str(current_user.id), "provider": provider})

    params: dict[str, str] = {"link_token": link_token}
    if normalized_domain:
        params["domain"] = normalized_domain
    if web_redirect_uri:
        _validate_web_redirect_uri(web_redirect_uri)
        params["web_redirect_uri"] = web_redirect_uri

    if mode == "json":
        base = _OVID_API_URL.rstrip("/") if _OVID_API_URL else ""
        return {"authorize_url": f"{base}/v1/auth/{provider}/login?{urlencode(params)}"}

    from starlette.responses import RedirectResponse
    return RedirectResponse(url=f"/v1/auth/{provider}/login?{urlencode(params)}")

@auth_router.delete("/unlink/{provider}")
@limiter.limit(AUTH_WRITE_LIMIT)
def unlink_provider(provider: str, request: Request, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Unlink a provider from the current user."""
    link = next((l for l in current_user.oauth_links if l.provider == provider), None)
    if not link:
        raise HTTPException(status_code=404, detail={"error": "not_found", "reason": "Provider not linked to this account"})

    if len(current_user.oauth_links) <= 1:
        raise HTTPException(status_code=400, detail={"error": "cannot_unlink_last", "reason": "Cannot unlink the only remaining provider"})

    db.delete(link)
    db.commit()
    return {"status": "unlinked", "provider": provider}
