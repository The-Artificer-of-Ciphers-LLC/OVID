"""Auth routes -- OAuth callbacks, auth code exchange, token refresh, device flow."""

import logging
import os
import secrets
import time
import uuid

import httpx
import jwt as pyjwt
from authlib.integrations.starlette_client import OAuth, OAuthError
from cryptography.hazmat.primitives import serialization
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from starlette.responses import RedirectResponse

from app.auth.deps import get_current_user
from app.auth.indieauth import DiscoveryError, discover_endpoints, generate_pkce_pair, validate_url
from app.auth.jwt import (
    create_access_token,
    create_refresh_token,
    decode_refresh_token,
    blacklist_refresh_token,
    is_refresh_token_blacklisted,
)
from app.auth.users import user_upsert, EmailConflictError, ProviderAlreadyLinkedError
from app.deps import get_db
from app.models import User
from app.rate_limit import limiter
from app.redis import get_redis

logger = logging.getLogger(__name__)

auth_router = APIRouter(prefix="/v1/auth", tags=["auth"])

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
# Cookie helper
# ---------------------------------------------------------------------------

def _set_auth_cookies(response: JSONResponse, request: Request,
                      access_token: str, refresh_token: str) -> None:
    """Set ovid_token (HttpOnly), ovid_auth (JS-visible), and ovid_refresh cookies."""
    secure = request.url.scheme == "https"
    cookie_domain = os.environ.get("COOKIE_DOMAIN") or None

    response.set_cookie(
        "ovid_token", access_token,
        httponly=True, secure=secure, samesite="lax",
        max_age=3600, domain=cookie_domain,
    )
    response.set_cookie(
        "ovid_auth", "1",
        httponly=False, secure=secure, samesite="lax",
        max_age=3600, domain=cookie_domain,
    )
    response.set_cookie(
        "ovid_refresh", refresh_token,
        httponly=True, secure=secure, samesite="lax",
        max_age=2592000, path="/v1/auth/refresh", domain=cookie_domain,
    )


# ---------------------------------------------------------------------------
# Shared auth callback helper
# ---------------------------------------------------------------------------
def finalize_auth(request: Request, db: Session, provider: str, provider_id: str, email: str | None, display_name: str | None):
    """Handle user upsert, explicit linking, implicit linking, and auth code or JWT creation."""
    link_to_user_id = request.session.pop("link_to_user_id", None)
    try:
        user = user_upsert(
            db,
            provider=provider,
            provider_id=provider_id,
            email=email,
            display_name=display_name,
            link_to_user_id=link_to_user_id,
        )
    except EmailConflictError as e:
        request.session["pending_link"] = {
            "provider": provider,
            "provider_id": provider_id,
        }
        return JSONResponse(status_code=409, content={"error": "email_conflict", "existing_user_id": e.existing_user_id})
    except ProviderAlreadyLinkedError:
        raise HTTPException(status_code=400, detail={"error": "already_linked", "reason": "Provider is linked to another account"})

    pending_link = request.session.pop("pending_link", None)
    if pending_link:
        try:
            user_upsert(
                db,
                provider=pending_link["provider"],
                provider_id=pending_link["provider_id"],
                email=None,
                display_name=None,
                link_to_user_id=str(user.id),
            )
        except ProviderAlreadyLinkedError:
            pass

    access_token = create_access_token(user.id)
    refresh_token = create_refresh_token(user.id)

    web_redirect_uri = request.session.pop("web_redirect_uri", "")
    if web_redirect_uri:
        # Store tokens in Redis behind a single-use auth code
        redis = get_redis()
        if redis:
            auth_code = secrets.token_urlsafe(32)
            redis.setex(f"authcode:{auth_code}", 60, f"{access_token}:{refresh_token}")
            separator = "&" if "?" in web_redirect_uri else "?"
            redirect_url = f"{web_redirect_uri}{separator}code={auth_code}"
        else:
            # Fallback: direct token in response (degraded mode without Redis)
            logger.warning("auth_code_fallback reason=redis_unavailable provider=%s", provider)
            separator = "&" if "?" in web_redirect_uri else "?"
            redirect_url = f"{web_redirect_uri}{separator}code=redis_unavailable"
        return RedirectResponse(url=redirect_url, status_code=302)

    return {
        "token": access_token,
        "refresh_token": refresh_token,
        "user": {
            "id": str(user.id),
            "username": user.username,
            "display_name": user.display_name,
        },
    }


# ---------------------------------------------------------------------------
# Auth code exchange -- POST /v1/auth/token
# ---------------------------------------------------------------------------
@auth_router.post("/token")
@limiter.limit("5/minute")
async def exchange_auth_code(request: Request, code: str = Body(..., embed=True)):
    """Exchange a single-use auth code for HttpOnly auth cookies.

    The auth code was stored in Redis by finalize_auth() during the OAuth
    callback.  It expires after 60 seconds and is deleted on first use.
    """
    redis = get_redis()
    if not redis:
        raise HTTPException(status_code=503, detail={"error": "service_unavailable"})

    key = f"authcode:{code}"
    value = redis.get(key)
    if not value:
        raise HTTPException(status_code=401, detail={"error": "invalid_code"})

    redis.delete(key)  # Single-use: delete immediately
    access_token, refresh_token = value.decode().split(":", 1)

    response = JSONResponse(content={"authenticated": True})
    _set_auth_cookies(response, request, access_token, refresh_token)
    return response


# ---------------------------------------------------------------------------
# Token refresh -- POST /v1/auth/refresh
# ---------------------------------------------------------------------------
@auth_router.post("/refresh")
@limiter.limit("5/minute")
async def refresh_tokens(request: Request):
    """Rotate refresh token: issue new access + refresh, blacklist old refresh."""
    old_refresh = request.cookies.get("ovid_refresh")
    if not old_refresh:
        raise HTTPException(status_code=401, detail={"error": "missing_refresh_token"})

    try:
        payload = decode_refresh_token(old_refresh)
    except pyjwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail={"error": "invalid_refresh_token"})

    jti = payload.get("jti")
    if is_refresh_token_blacklisted(jti):
        raise HTTPException(status_code=401, detail={"error": "token_revoked"})

    blacklist_refresh_token(old_refresh)

    user_id = uuid.UUID(payload["sub"])
    new_access = create_access_token(user_id)
    new_refresh = create_refresh_token(user_id)

    response = JSONResponse(content={"authenticated": True})
    _set_auth_cookies(response, request, new_access, new_refresh)
    return response


# ---------------------------------------------------------------------------
# GitHub OAuth
# ---------------------------------------------------------------------------
@auth_router.get("/github/login")
async def github_login(request: Request, web_redirect_uri: str = ""):
    """Redirect to GitHub authorization page."""
    if not _GITHUB_CLIENT_ID:
        raise HTTPException(status_code=501, detail="GitHub OAuth not configured")

    if web_redirect_uri:
        if not web_redirect_uri.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail={"error": "invalid_redirect_uri", "reason": "Only http/https schemes are allowed"})
        request.session["web_redirect_uri"] = web_redirect_uri

    redirect_uri = f"{_OVID_API_URL}/v1/auth/github/callback"
    return await oauth.github.authorize_redirect(request, redirect_uri)


@auth_router.get("/github/callback")
@limiter.limit("10/minute")
async def github_callback(request: Request, db: Session = Depends(get_db)):
    """Exchange GitHub auth code for token, upsert user, return JWT."""
    if not _GITHUB_CLIENT_ID:
        raise HTTPException(status_code=501, detail="GitHub OAuth not configured")

    # Exchange code for access token
    try:
        token = await oauth.github.authorize_access_token(request)
    except OAuthError as e:
        logger.warning("auth_failed provider=github reason=oauth_error detail=%s", str(e))
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "OAuth authorization failed"})
    except Exception as e:
        logger.warning("auth_failed provider=github reason=token_exchange detail=%s", str(e))
        raise HTTPException(status_code=502, detail={"error": "gateway_timeout", "reason": "Token exchange failed"})

    if not token or "access_token" not in token:
        logger.warning("auth_failed provider=github reason=no_access_token")
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "No access token received"})

    # Fetch user profile from GitHub API
    try:
        resp = await oauth.github.get("user", token=token)
        if resp.status_code != 200:
            logger.warning("auth_failed provider=github reason=api_error status=%d", resp.status_code)
            raise HTTPException(
                status_code=401 if resp.status_code == 401 else 502,
                detail={"error": "provider_error", "reason": f"GitHub API returned {resp.status_code}"},
            )
        github_user = resp.json()
    except HTTPException:
        raise
    except Exception as e:
        logger.warning("auth_failed provider=github reason=api_fetch detail=%s", str(e))
        raise HTTPException(status_code=502, detail={"error": "provider_error", "reason": "Failed to fetch user profile"})

    github_id = github_user.get("id")
    if not github_id:
        logger.warning("auth_failed provider=github reason=malformed_response")
        raise HTTPException(status_code=401, detail={"error": "provider_error", "reason": "Malformed GitHub response"})

    return finalize_auth(
        request,
        db,
        provider="github",
        provider_id=str(github_id),
        email=github_user.get("email"),
        display_name=github_user.get("name") or github_user.get("login"),
    )


# ---------------------------------------------------------------------------
# /v1/auth/me -- current user info
# ---------------------------------------------------------------------------
@auth_router.get("/me")
def auth_me(current_user: User = Depends(get_current_user)):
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
    private key, with specific claims.  Valid for up to 6 months.
    """
    private_key = _load_apple_private_key()
    if not private_key:
        raise RuntimeError("Apple private key not loaded")

    now = int(time.time())
    payload = {
        "iss": _APPLE_TEAM_ID,
        "iat": now,
        "exp": now + (86400 * 180),  # 6 months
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
async def apple_login(request: Request, web_redirect_uri: str = ""):
    """Redirect to Apple's OIDC authorization endpoint."""
    if not _APPLE_CONFIGURED:
        raise HTTPException(status_code=501, detail="Apple Sign-In not configured")

    if web_redirect_uri:
        if not web_redirect_uri.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail={"error": "invalid_redirect_uri", "reason": "Only http/https schemes are allowed"})
        request.session["web_redirect_uri"] = web_redirect_uri

    redirect_uri = f"{_OVID_API_URL}/v1/auth/apple/callback"
    state = secrets.token_urlsafe(32)
    request.session["apple_state"] = state

    params = {
        "client_id": _APPLE_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "name email",
        "response_mode": "query",
        "state": state,
    }
    qs = "&".join(f"{k}={v}" for k, v in params.items())
    return RedirectResponse(url=f"{_APPLE_AUTH_URL}?{qs}")


@auth_router.get("/apple/callback")
@limiter.limit("10/minute")
async def apple_callback(request: Request, db: Session = Depends(get_db)):
    """Exchange Apple auth code for tokens, decode ID token, upsert user."""
    if not _APPLE_CONFIGURED:
        raise HTTPException(status_code=501, detail="Apple Sign-In not configured")

    code = request.query_params.get("code")
    if not code:
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "No authorization code"})

    # Generate the JWT client_secret Apple requires
    try:
        client_secret = generate_apple_client_secret()
    except Exception as e:
        logger.error("apple_client_secret_failed detail=%s", str(e))
        raise HTTPException(status_code=502, detail={"error": "provider_error", "reason": "Failed to generate client secret"})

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
        raise HTTPException(status_code=502, detail={"error": "gateway_timeout", "reason": "Apple token exchange timed out"})
    except Exception as e:
        logger.warning("auth_failed provider=apple reason=token_exchange detail=%s", str(e))
        raise HTTPException(status_code=502, detail={"error": "provider_error", "reason": "Token exchange failed"})

    if resp.status_code != 200:
        logger.warning("auth_failed provider=apple reason=token_error status=%d", resp.status_code)
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "Apple token exchange failed"})

    token_data = resp.json()
    id_token = token_data.get("id_token")
    if not id_token:
        logger.warning("auth_failed provider=apple reason=no_id_token")
        raise HTTPException(status_code=401, detail={"error": "provider_error", "reason": "No ID token in response"})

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
        raise HTTPException(status_code=502, detail={"error": "provider_error", "reason": "Failed to fetch Apple JWKS"})
    except pyjwt.InvalidTokenError as e:
        logger.warning("auth_failed provider=apple reason=invalid_id_token detail=%s", str(e))
        raise HTTPException(status_code=401, detail={"error": "invalid_token", "reason": "Invalid Apple ID token"})

    apple_sub = claims.get("sub")
    if not apple_sub:
        logger.warning("auth_failed provider=apple reason=malformed_id_token")
        raise HTTPException(status_code=401, detail={"error": "invalid_token", "reason": "ID token missing sub claim"})

    apple_email = claims.get("email")

    return finalize_auth(
        request,
        db,
        provider="apple",
        provider_id=apple_sub,
        email=apple_email,
        display_name=None,
    )


# ---------------------------------------------------------------------------
# IndieAuth
# ---------------------------------------------------------------------------

@auth_router.get("/indieauth/login")
async def indieauth_login(request: Request, url: str = "", web_redirect_uri: str = ""):
    """Begin IndieAuth flow: discover endpoints, redirect to authorization_endpoint."""
    if not url:
        raise HTTPException(status_code=400, detail={"error": "missing_url", "reason": "url query param required"})

    if web_redirect_uri:
        if not web_redirect_uri.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail={"error": "invalid_redirect_uri", "reason": "Only http/https schemes are allowed"})
        request.session["web_redirect_uri"] = web_redirect_uri

    try:
        validated_url = validate_url(url, allow_localhost=True)
    except ValueError as e:
        raise HTTPException(status_code=400, detail={"error": "invalid_url", "reason": str(e)})

    try:
        endpoints = await discover_endpoints(validated_url)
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
    qs = "&".join(f"{k}={v}" for k, v in params.items())

    return RedirectResponse(url=f"{endpoints['authorization_endpoint']}?{qs}")


@auth_router.get("/indieauth/callback")
@limiter.limit("10/minute")
async def indieauth_callback(request: Request, db: Session = Depends(get_db)):
    """Exchange IndieAuth code for token, upsert user."""
    code = request.query_params.get("code")
    state = request.query_params.get("state")

    if not code:
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "No authorization code"})

    # Verify state
    expected_state = request.session.get("indieauth_state")
    if not expected_state or state != expected_state:
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "State mismatch"})

    code_verifier = request.session.get("indieauth_code_verifier", "")
    token_endpoint = request.session.get("indieauth_token_endpoint", "")

    if not token_endpoint:
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "No token endpoint in session"})

    redirect_uri = f"{_OVID_API_URL}/v1/auth/indieauth/callback"
    client_id = _OVID_API_URL

    # Exchange code at token endpoint
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                token_endpoint,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "client_id": client_id,
                    "redirect_uri": redirect_uri,
                    "code_verifier": code_verifier,
                },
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

    # Clean up session
    for key in ("indieauth_state", "indieauth_code_verifier", "indieauth_me", "indieauth_token_endpoint"):
        request.session.pop(key, None)

    return finalize_auth(
        request,
        db,
        provider="indieauth",
        provider_id=me_url,
        email=None,
        display_name=me_url,
    )

# ---------------------------------------------------------------------------
# Google OAuth
# ---------------------------------------------------------------------------
@auth_router.get("/google/login")
async def google_login(request: Request, web_redirect_uri: str = ""):
    """Redirect to Google authorization page."""
    if not _GOOGLE_CLIENT_ID:
        raise HTTPException(status_code=501, detail="Google OAuth not configured")

    if web_redirect_uri:
        if not web_redirect_uri.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail={"error": "invalid_redirect_uri", "reason": "Only http/https schemes are allowed"})
        request.session["web_redirect_uri"] = web_redirect_uri

    redirect_uri = f"{_OVID_API_URL}/v1/auth/google/callback"
    return await oauth.google.authorize_redirect(request, redirect_uri)


@auth_router.get("/google/callback")
@limiter.limit("10/minute")
async def google_callback(request: Request, db: Session = Depends(get_db)):
    """Exchange Google auth code for token, upsert user, return JWT."""
    if not _GOOGLE_CLIENT_ID:
        raise HTTPException(status_code=501, detail="Google OAuth not configured")

    # Exchange code for access token
    try:
        token = await oauth.google.authorize_access_token(request)
    except OAuthError as e:
        logger.warning("auth_failed provider=google reason=oauth_error detail=%s", str(e))
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "OAuth authorization failed"})
    except Exception as e:
        logger.warning("auth_failed provider=google reason=token_exchange detail=%s", str(e))
        raise HTTPException(status_code=502, detail={"error": "gateway_timeout", "reason": "Token exchange failed"})

    if not token:
        logger.warning("auth_failed provider=google reason=no_token")
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "No token received"})

    # Since we use OpenID Connect, userinfo is parsed automatically by authlib
    userinfo = token.get("userinfo")
    if not userinfo:
        logger.warning("auth_failed provider=google reason=no_userinfo")
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "No userinfo received"})

    google_sub = userinfo.get("sub")
    if not google_sub:
        logger.warning("auth_failed provider=google reason=malformed_response")
        raise HTTPException(status_code=401, detail={"error": "provider_error", "reason": "Malformed Google response"})

    return finalize_auth(
        request,
        db,
        provider="google",
        provider_id=google_sub,
        email=userinfo.get("email"),
        display_name=userinfo.get("name"),
    )

# ---------------------------------------------------------------------------
# Mastodon OAuth
# ---------------------------------------------------------------------------

from app.auth.mastodon import validate_mastodon_domain, get_or_register_client
from app.models import MastodonOAuthClient

@auth_router.get("/mastodon/login")
async def mastodon_login(request: Request, domain: str = "", web_redirect_uri: str = "", db: Session = Depends(get_db)):
    """Begin Mastodon OAuth flow."""
    if not domain:
        raise HTTPException(status_code=400, detail={"error": "missing_domain", "reason": "domain query param required"})

    if web_redirect_uri:
        if not web_redirect_uri.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail={"error": "invalid_redirect_uri", "reason": "Only http/https schemes are allowed"})
        request.session["web_redirect_uri"] = web_redirect_uri

    try:
        domain, pinned_ip = validate_mastodon_domain(domain)
    except ValueError as e:
        raise HTTPException(status_code=400, detail={"error": "invalid_domain", "reason": str(e)})

    # Get or register client — registration connects to the IP validated
    # above (T-1-07), and the callback reuses it from the session so no
    # outbound call in this flow ever re-resolves the domain.
    client = await get_or_register_client(db, domain, pinned_ip=pinned_ip)

    # Generate state
    state = secrets.token_urlsafe(32)
    request.session["mastodon_state"] = state
    request.session["mastodon_domain"] = domain
    request.session["mastodon_ip"] = pinned_ip

    redirect_uri = f"{_OVID_API_URL}/v1/auth/mastodon/callback"
    params = {
        "client_id": client.client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "read",
        "state": state,
    }
    qs = "&".join(f"{k}={v}" for k, v in params.items())

    return RedirectResponse(url=f"https://{domain}/oauth/authorize?{qs}")

@auth_router.get("/mastodon/callback")
@limiter.limit("10/minute")
async def mastodon_callback(request: Request, db: Session = Depends(get_db)):
    """Exchange Mastodon code for token, verify account, upsert user."""
    code = request.query_params.get("code")
    state = request.query_params.get("state")

    if not code:
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "No authorization code"})

    expected_state = request.session.get("mastodon_state")
    domain = request.session.get("mastodon_domain")
    pinned_ip = request.session.get("mastodon_ip")

    if not expected_state or state != expected_state:
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "State mismatch"})

    if not domain:
        raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "Session missing domain"})

    # T-1-07: reuse the IP validated at login time for the token exchange
    # and account-verify calls — rebinding the domain between login and
    # callback must not send these requests to an internal address.  The
    # URL host is the pinned IP while Host/SNI carry the real domain, so
    # TLS still verifies the instance certificate against the domain.
    # Sessions created before this fix carry no pin; they keep the old
    # (re-resolving) behavior until they expire.
    connect_host = pinned_ip or domain
    pinned_headers = {"Host": domain} if pinned_ip else {}
    pinned_extensions = {"sni_hostname": domain} if pinned_ip else {}

    client = db.query(MastodonOAuthClient).filter_by(domain=domain).first()
    if not client:
        raise HTTPException(status_code=500, detail={"error": "internal_error", "reason": "Client registration lost"})

    redirect_uri = f"{_OVID_API_URL}/v1/auth/mastodon/callback"

    try:
        async with httpx.AsyncClient() as http_client:
            # Token exchange
            token_resp = await http_client.post(
                f"https://{connect_host}/oauth/token",
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "client_id": client.client_id,
                    "client_secret": client.client_secret,
                    "redirect_uri": redirect_uri,
                },
                headers=pinned_headers,
                extensions=pinned_extensions,
                timeout=10.0
            )

            if token_resp.status_code != 200:
                logger.warning("auth_failed provider=mastodon reason=token_error status=%d", token_resp.status_code)
                raise HTTPException(status_code=401, detail={"error": "auth_failed", "reason": "Token exchange failed"})

            token_data = token_resp.json()
            access_token = token_data.get("access_token")
            if not access_token:
                logger.warning("auth_failed provider=mastodon reason=no_access_token")
                raise HTTPException(status_code=401, detail={"error": "provider_error", "reason": "No access token received"})

            # Verify credentials
            verify_resp = await http_client.get(
                f"https://{connect_host}/api/v1/accounts/verify_credentials",
                headers={**pinned_headers, "Authorization": f"Bearer {access_token}"},
                extensions=pinned_extensions,
                timeout=10.0
            )

            if verify_resp.status_code != 200:
                logger.warning("auth_failed provider=mastodon reason=verify_error status=%d", verify_resp.status_code)
                raise HTTPException(status_code=502, detail={"error": "provider_error", "reason": "Failed to verify credentials"})

            account_data = verify_resp.json()
            account_id = account_data.get("id")
            username = account_data.get("username")
            display_name = account_data.get("display_name")

            if not account_id or not username:
                logger.warning("auth_failed provider=mastodon reason=malformed_account")
                raise HTTPException(status_code=502, detail={"error": "provider_error", "reason": "Malformed account data"})

    except httpx.TimeoutException:
        logger.warning("auth_failed provider=mastodon reason=timeout")
        raise HTTPException(status_code=504, detail={"error": "gateway_timeout", "reason": "Communication with Mastodon instance timed out"})
    except Exception as e:
        if isinstance(e, HTTPException):
            raise e
        logger.warning("auth_failed provider=mastodon reason=request_error detail=%s", str(e))
        raise HTTPException(status_code=502, detail={"error": "bad_gateway", "reason": "Communication with Mastodon instance failed"})

    # Clean up session
    request.session.pop("mastodon_state", None)
    request.session.pop("mastodon_domain", None)
    request.session.pop("mastodon_ip", None)

    # Upsert user
    provider_id = f"{domain}:{account_id}"

    # Provide placeholder email since Mastodon doesn't give us a verified one
    placeholder_email = f"mastodon_{domain}_{account_id}@noemail.placeholder"

    return finalize_auth(
        request,
        db,
        provider="mastodon",
        provider_id=provider_id,
        email=placeholder_email,
        display_name=display_name or username,
    )

# ---------------------------------------------------------------------------
# Account Linking
# ---------------------------------------------------------------------------
@auth_router.get("/providers")
def list_providers(current_user: User = Depends(get_current_user)):
    """List all OAuth providers linked to the current user."""
    return {"providers": [link.provider for link in current_user.oauth_links]}

@auth_router.post("/link/{provider}")
def link_provider(provider: str, request: Request, current_user: User = Depends(get_current_user)):
    """Begin explicit linking flow for a provider."""
    if provider not in ["github", "apple", "google", "mastodon", "indieauth"]:
        raise HTTPException(status_code=400, detail={"error": "invalid_provider", "reason": "Unsupported provider"})

    request.session["link_to_user_id"] = str(current_user.id)

    if provider == "mastodon" or provider == "indieauth":
        # These require a domain/url which isn't easily supported in a simple POST without body.
        pass
    return RedirectResponse(url=f"/v1/auth/{provider}/login")

@auth_router.delete("/unlink/{provider}")
def unlink_provider(provider: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Unlink a provider from the current user."""
    link = next((l for l in current_user.oauth_links if l.provider == provider), None)
    if not link:
        raise HTTPException(status_code=404, detail={"error": "not_found", "reason": "Provider not linked to this account"})

    if len(current_user.oauth_links) <= 1:
        raise HTTPException(status_code=400, detail={"error": "cannot_unlink_last", "reason": "Cannot unlink the only remaining provider"})

    db.delete(link)
    db.commit()
    return {"status": "unlinked", "provider": provider}
