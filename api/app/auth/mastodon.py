import ipaddress
import logging
import os
import socket
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth.crypto import encrypt_secret
from app.models import MastodonOAuthClient

logger = logging.getLogger(__name__)

_MASTODON_CLIENT_TTL_DAYS = 90


def _ensure_utc(dt: datetime) -> datetime:
    """Normalize naive SQLite datetimes to UTC for comparison."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)

def validate_mastodon_domain(domain: str) -> tuple[str, str]:
    """Validate Mastodon domain to prevent SSRF.
    
    Rejects private IP ranges, localhost, and invalid hostnames.

    Returns ``(domain, ip)``: the normalized domain string and the IP it
    resolved to during validation (D-10/SEC-02).  Callers MUST connect to
    the returned IP — re-resolving ``domain`` for the actual request
    reopens the DNS-rebinding TOCTOU window this check exists to close
    (T-1-07).
    """
    domain = domain.strip().lower()
    
    # Strip scheme if accidentally provided
    if "://" in domain:
        parsed = urlparse(domain)
        domain = parsed.hostname or domain
        
    if not domain or " " in domain:
        raise ValueError("Invalid domain format")
        
    # Dual-stack DNS resolution (IPv4 + IPv6). An AAAA-only or dual-stack host
    # pointing at a private/loopback IPv6 address must not slip past an
    # IPv4-only check (AUTH-05).
    try:
        infos = socket.getaddrinfo(domain, None)
    except socket.gaierror:
        raise ValueError("Could not resolve domain")

    # Preserve resolver order (a set would make the pinned IP nondeterministic)
    # while still de-duplicating answers.
    resolved_ips = list(dict.fromkeys(info[4][0] for info in infos))
    for ip_str in resolved_ips:
        ip = ipaddress.ip_address(ip_str)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
        ):
            raise ValueError("Domain resolves to private or restricted IP")

    return domain, resolved_ips[0]


async def get_or_register_client(
    db: Session,
    domain: str,
    pinned_ip: str | None = None,
) -> MastodonOAuthClient:
    """Get registered client from DB, or register dynamically.

    ``pinned_ip`` is the IP returned by ``validate_mastodon_domain()``;
    registration connects to that IP (T-1-07).  If it is not supplied the
    domain is (re)validated here so the registration request still pins
    the IP it just checked — the domain is never resolved twice without a
    private-range check in between.
    """
    now = datetime.now(timezone.utc)
    client = db.query(MastodonOAuthClient).filter_by(domain=domain).first()
    if client:
        if client.expires_at is None or _ensure_utc(client.expires_at) > now:
            return client
        # BUG-05: expired cached registration — remove and re-register
        db.delete(client)
        db.commit()
        
    # Dynamic registration
    api_url = os.environ.get("OVID_API_URL", "http://localhost:8000")
    redirect_uris = f"{api_url}/v1/auth/mastodon/callback"
    client_name = "OVID"
    scopes = "read"
    website = api_url
    
    # T-1-07 (audit 2026-11-30): connect to the IP that was validated, not
    # to a fresh DNS resolution of `domain` — a rebinding answer between
    # validation and connect would turn this request into SSRF against
    # internal HTTPS services.  The URL host is the pinned IP; the Host
    # header and the SNI server name (``sni_hostname`` request extension,
    # honored by httpx -> httpcore, which also uses it for certificate
    # hostname verification) carry the real domain.
    if pinned_ip is None:
        _, pinned_ip = validate_mastodon_domain(domain)
    registration_url = f"https://{pinned_ip}/api/v1/apps"
    try:
        async with httpx.AsyncClient() as http_client:
            resp = await http_client.post(
                registration_url,
                data={
                    "client_name": client_name,
                    "redirect_uris": redirect_uris,
                    "scopes": scopes,
                    "website": website
                },
                headers={"Host": domain},
                extensions={"sni_hostname": domain},
                timeout=10.0
            )
    except httpx.TimeoutException:
        logger.warning("mastodon_registration timeout domain=%s", domain)
        raise HTTPException(status_code=504, detail={"error": "gateway_timeout", "reason": "Timeout communicating with Mastodon instance"})
    except Exception as e:
        # LO-02: log the real exception server-side only — reflecting str(e) to
        # the client can leak internal DNS/host/connection details for a
        # user-supplied Mastodon domain (a mild SSRF-adjacent info leak).
        logger.warning("mastodon_registration error domain=%s detail=%s", domain, str(e))
        raise HTTPException(status_code=502, detail={"error": "bad_gateway", "reason": "Connection error communicating with the Mastodon instance"})
        
    if resp.status_code != 200:
        logger.warning("mastodon_registration failed domain=%s status=%d", domain, resp.status_code)
        raise HTTPException(status_code=502, detail={"error": "bad_gateway", "reason": f"Registration failed with status {resp.status_code}"})
        
    data = resp.json()
    client_id = data.get("client_id")
    client_secret = data.get("client_secret")
    
    if not client_id or not client_secret:
        logger.warning("mastodon_registration malformed domain=%s", domain)
        raise HTTPException(status_code=502, detail={"error": "bad_gateway", "reason": "Malformed registration response"})
        
    new_client = MastodonOAuthClient(
        domain=domain,
        client_id=client_id,
        client_secret=encrypt_secret(client_secret),
        expires_at=datetime.now(timezone.utc) + timedelta(days=_MASTODON_CLIENT_TTL_DAYS),
    )
    db.add(new_client)
    try:
        db.commit()
    except IntegrityError:
        # BUG-03: concurrent registration race — another worker won the insert
        db.rollback()
        existing = db.query(MastodonOAuthClient).filter_by(domain=domain).first()
        if existing is not None:
            return existing
        raise
    db.refresh(new_client)
    logger.info("mastodon_registration success domain=%s", domain)
    return new_client
