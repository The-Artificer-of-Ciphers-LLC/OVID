"""IndieAuth endpoint discovery and PKCE helpers.

IndieAuth uses link-rel discovery to find a user's authorization and token
endpoints from their personal URL.  PKCE (RFC 7636) protects the code exchange.
"""

import base64
import hashlib
import ipaddress
import logging
import os
import re
import socket
from urllib.parse import urljoin, urlparse

import httpx

logger = logging.getLogger(__name__)

# Timeout for discovery fetch (seconds)
_DISCOVERY_TIMEOUT = 10.0
_MAX_REDIRECTS = 5


class DiscoveryError(Exception):
    """Raised when IndieAuth endpoint discovery fails."""


def validate_url(url: str, *, allow_localhost: bool = False) -> str:
    """Validate and normalise an IndieAuth profile URL.

    Rules:
    - Must be https (or http://localhost for dev)
    - Must have a host
    - Trailing slash normalisation

    Returns the normalised URL.  Raises ValueError on invalid input.
    """
    parsed = urlparse(url)

    if not parsed.scheme:
        # Try adding https if bare domain
        url = f"https://{url}"
        parsed = urlparse(url)

    if parsed.scheme == "http":
        if allow_localhost and parsed.hostname in ("localhost", "127.0.0.1"):
            pass  # OK for dev
        else:
            raise ValueError("IndieAuth URLs must use https")
    elif parsed.scheme != "https":
        raise ValueError("IndieAuth URLs must use https")

    if not parsed.hostname:
        raise ValueError("IndieAuth URL must have a host")

    # Normalise: ensure path has trailing slash if it's just the domain
    if not parsed.path or parsed.path == "/":
        url = f"{parsed.scheme}://{parsed.netloc}/"
    
    return url


def resolve_public_ip(hostname: str, *, allow_localhost: bool = False) -> str:
    """Resolve *hostname* and reject private, loopback, link-local, or reserved IPs."""
    if allow_localhost and hostname in ("localhost", "127.0.0.1"):
        return "127.0.0.1"

    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise DiscoveryError("Could not resolve host") from exc

    resolved_ips = list(dict.fromkeys(info[4][0] for info in infos))
    if not resolved_ips:
        raise DiscoveryError("Could not resolve host")

    for ip_str in resolved_ips:
        ip = ipaddress.ip_address(ip_str)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise DiscoveryError("URL resolves to a private or restricted IP address")

    return str(ipaddress.ip_address(resolved_ips[0]))


def _build_pinned_request(
    url: str, *, allow_localhost: bool = False
) -> tuple[str, dict[str, str], dict[str, bytes]]:
    """Validate *url*, pin its resolved public IP, and return (pinned_url, headers, extensions)."""
    try:
        validated = validate_url(url, allow_localhost=allow_localhost)
    except ValueError as exc:
        raise DiscoveryError(str(exc)) from exc

    parsed = urlparse(validated)
    scheme = "http" if (allow_localhost and parsed.scheme == "http") else "https"
    hostname = parsed.hostname or ""
    pinned_ip = resolve_public_ip(hostname, allow_localhost=allow_localhost)

    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    port_suffix = f":{parsed.port}" if parsed.port else ""
    host_header = parsed.netloc

    raw_path = parsed.path or "/"
    if "@" in raw_path:
        raise DiscoveryError("Invalid URL path")
    clean_path = "/" + raw_path.lstrip("/")
    path_and_query = f"{clean_path}?{parsed.query}" if parsed.query else clean_path

    pinned_url = f"{scheme}://{ip_host}{port_suffix}{path_and_query}"
    extensions = {"sni_hostname": hostname.encode("ascii")} if scheme == "https" else {}
    return pinned_url, {"Host": host_header}, extensions


build_pinned_request = _build_pinned_request


async def discover_endpoints(url: str, *, allow_localhost: bool = False) -> dict[str, str]:
    """Fetch *url* and discover IndieAuth endpoints from HTML link rels.

    Looks for:
    - ``<link rel="authorization_endpoint" href="...">``
    - ``<link rel="token_endpoint" href="...">``

    Also checks HTTP Link headers.

    Returns ``{"authorization_endpoint": ..., "token_endpoint": ...}``.
    Raises ``DiscoveryError`` on failure.
    """
    current_url = url
    resp: httpx.Response | None = None
    try:
        async with httpx.AsyncClient(follow_redirects=False) as client:
            for _ in range(_MAX_REDIRECTS + 1):
                pinned_url, headers, extensions = _build_pinned_request(
                    current_url, allow_localhost=allow_localhost
                )
                resp = await client.get(
                    pinned_url,
                    headers=headers,
                    extensions=extensions,
                    timeout=_DISCOVERY_TIMEOUT,
                )
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        break
                    current_url = urljoin(current_url, location)
                    continue
                break
            else:
                raise DiscoveryError("Too many redirects during endpoint discovery")
            assert resp is not None
            resp.raise_for_status()
    except httpx.TimeoutException:
        logger.warning("indieauth_discovery timeout url=%s", url)
        raise DiscoveryError("Endpoint discovery timed out")
    except httpx.HTTPError as e:
        logger.warning("indieauth_discovery fetch_error url=%s detail=%s", url, str(e))
        raise DiscoveryError("Failed to fetch URL")

    endpoints: dict[str, str] = {}

    # Check HTTP Link headers first
    link_header = resp.headers.get("link", "")
    for rel_name in ("authorization_endpoint", "token_endpoint"):
        # Match: <https://example.com/auth>; rel="authorization_endpoint"
        pattern = r'<([^>]+)>\s*;\s*rel="?' + re.escape(rel_name) + r'"?'
        m = re.search(pattern, link_header)
        if m:
            endpoints[rel_name] = m.group(1)

    # Parse HTML for <link rel="..."> tags (simple regex — no BS4 needed)
    body = resp.text
    for rel_name in ("authorization_endpoint", "token_endpoint"):
        if rel_name in endpoints:
            continue  # already found in Link header
        # Match <link rel="authorization_endpoint" href="...">
        # Handle attributes in either order
        patterns = [
            rf'<link[^>]+rel=["\']?{re.escape(rel_name)}["\']?[^>]+href=["\']([^"\']+)["\']',
            rf'<link[^>]+href=["\']([^"\']+)["\'][^>]+rel=["\']?{re.escape(rel_name)}["\']?',
        ]
        for pat in patterns:
            m = re.search(pat, body, re.IGNORECASE)
            if m:
                endpoints[rel_name] = m.group(1)
                break

    if "authorization_endpoint" not in endpoints:
        raise DiscoveryError("No authorization_endpoint found")
    if "token_endpoint" not in endpoints:
        raise DiscoveryError("No token_endpoint found")

    for ep_key in ("authorization_endpoint", "token_endpoint"):
        try:
            endpoints[ep_key] = validate_url(endpoints[ep_key], allow_localhost=allow_localhost)
        except ValueError as exc:
            raise DiscoveryError(f"Invalid {ep_key}: {exc}") from exc
    token_host = urlparse(endpoints["token_endpoint"]).hostname or ""
    resolve_public_ip(token_host, allow_localhost=allow_localhost)

    logger.info(
        "indieauth_discovery url=%s auth_endpoint=%s token_endpoint=%s",
        url, endpoints["authorization_endpoint"], endpoints["token_endpoint"],
    )
    return endpoints


def generate_pkce_pair() -> tuple[str, str]:
    """Generate a PKCE code_verifier and code_challenge (S256).

    Returns ``(code_verifier, code_challenge)``.
    """
    code_verifier = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return code_verifier, code_challenge
