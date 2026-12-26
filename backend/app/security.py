"""HTTP security helpers (headers + API rate limits)."""

from __future__ import annotations

import ipaddress
import logging
import os
from typing import Any

from fastapi import HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app import rate_limit

logger = logging.getLogger(__name__)

# Invite links carry the token in the query string (`/open?invite=...`), so the
# browser must never attach that URL to outbound requests as a Referer.
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Resource-Policy": "cross-origin",
}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        for key, value in SECURITY_HEADERS.items():
            response.headers.setdefault(key, value)
        return response


def _trusted_proxy_networks() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """Networks (QUENYA_TRUSTED_PROXIES, comma-separated CIDRs) whose
    X-Forwarded-For entries are skipped when resolving the client address."""
    raw = os.getenv("QUENYA_TRUSTED_PROXIES", "")
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            networks.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            logger.warning("Ignoring invalid QUENYA_TRUSTED_PROXIES entry %r", part)
    return networks


def _is_trusted_proxy(address: str, networks: list) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip in network for network in networks)


def client_ip(request: Request) -> str:
    """Best-effort client address for rate limiting.

    `X-Real-IP` is set by the bundled nginx to `$remote_addr` (its immediate
    peer), and `X-Forwarded-For` is appended with that peer as well
    (deploy/vps/nginx-quenya-api.conf), so the rightmost hop is the address
    nginx saw. When that hop is a trusted proxy (QUENYA_TRUSTED_PROXIES, e.g.
    Vercel's egress the marketing/frontend rewrites go through), walk left
    until the first untrusted hop: that is the visitor, not the proxy. Entries
    further left are written by the client and are only used when every hop to
    the right is trusted.
    """
    real_ip = request.headers.get("x-real-ip", "").strip()
    peer = request.client.host if request.client and request.client.host else ""
    hops = [
        part.strip()
        for part in request.headers.get("x-forwarded-for", "").split(",")
        if part.strip()
    ]
    networks = _trusted_proxy_networks()
    if not hops:
        hops = [real_ip] if real_ip else []
    if hops:
        if networks:
            for hop in reversed(hops):
                if not _is_trusted_proxy(hop, networks):
                    return hop
            return hops[0]
        if real_ip and (not peer or real_ip != peer):
            # No trusted-proxy list configured: prefer the proxy-provided value.
            return real_ip
        return hops[-1]
    if real_ip:
        return real_ip
    return peer or "unknown"


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    return int(raw)


def api_rate_window_s() -> float:
    return float(_int_env("QUENYA_API_RATE_WINDOW_S", 60))


def enforce_user_rate_limit(
    owner_id: str | None,
    action: str,
    *,
    limit: int,
    connection: Any | None = None,
) -> None:
    """Raise 429 when the per-user action bucket is exhausted."""
    if not owner_id or limit < 1:
        return
    bucket = f"api:{action}:{owner_id}"
    try:
        limited = rate_limit.check_and_hit(
            bucket,
            limit=limit,
            window_seconds=api_rate_window_s(),
            connection=connection,
        )
    except Exception:
        logger.warning("rate limit check failed for %s; allowing", bucket, exc_info=True)
        return
    if limited:
        raise HTTPException(
            status_code=429,
            detail="Too many requests, try again later",
        )


def deck_rate_limit() -> int:
    return _int_env("QUENYA_API_RATE_DECK", 60)


def search_rate_limit() -> int:
    return _int_env("QUENYA_API_RATE_SEARCH", 30)


def outfits_rate_limit() -> int:
    return _int_env("QUENYA_API_RATE_OUTFITS", 20)


def invite_rate_limit() -> int:
    return _int_env("QUENYA_API_RATE_INVITE", 20)


def proxy_rate_limit() -> int:
    return _int_env("QUENYA_API_RATE_PROXY", 120)


def uploads_rate_limit() -> int:
    # Each upload also triggers reader and router model calls.
    return _int_env("QUENYA_API_RATE_UPLOADS", 30)
