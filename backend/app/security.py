"""HTTP security helpers (headers + API rate limits)."""

from __future__ import annotations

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


def client_ip(request: Request) -> str:
    """Best-effort client address for rate limiting.

    `X-Real-IP` wins because the bundled nginx overwrites it with
    `$remote_addr` (deploy/vps/nginx-quenya-api.conf). `X-Forwarded-For` is the
    fallback for proxies that only set it; the last hop is the closest thing to
    the connecting client that such a chain offers (the first entry is written
    by the client and can be anything).
    """
    real_ip = request.headers.get("x-real-ip", "").strip()
    if real_ip:
        return real_ip
    forwarded_ip = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
    if forwarded_ip:
        return forwarded_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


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
