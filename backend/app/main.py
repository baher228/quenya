import json
import logging
import os
import re
import time
import uuid
from threading import Thread
from typing import Literal

from fastapi import HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import Request

from app import accounts, aws_media, db, jobs, member
from app.accounts import AdminUser, CurrentUser
from app.accounts import router as accounts_router
from app.config import (
    CURSOR_API_KEY,
    PROMPT_VERSION,
    QUENYA_CORS_ORIGINS,
    QUENYA_LLM_API_KEY,
    QUENYA_LLM_PROVIDER,
    QUENYA_WARM_CACHES,
    TAVILY_API_KEY,
)
from app.gallery import router as gallery_router
from app.images import (
    cached_image_path,
    r2_enabled,
    r2_public_url,
    s3_enabled,
    storage_enabled,
    storage_public_url,
)
from app.llm import TaskError
from app.observability import init_sentry
from app.phase2_api import _public_item
from app.phase2_api import router as phase2_router
from app.prompts import (
    DECODER_MODEL,
    READER_MODEL,
    ROUTER_MODEL,
    STYLIST_MODEL,
    TAGGER_MODEL,
    TASTE_MODEL,
)
from app.request_timing import TimedFastAPI
from app.security import SecurityHeadersMiddleware
from app.tagging import tag_item
from app.taste import update_taste
from app.vinted_proxy import router as vinted_proxy_router
from app.waitlist import router as waitlist_router

init_sentry("api")

app = TimedFastAPI(title="Quenya API")
logger = logging.getLogger(__name__)
access_logger = logging.getLogger("quenya.access")
access_logger.setLevel(logging.INFO)
access_logger.propagate = False
if not access_logger.handlers:
    access_handler = logging.StreamHandler()
    access_handler.setFormatter(logging.Formatter("%(message)s"))
    access_logger.addHandler(access_handler)

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9-]{8,64}$")

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in QUENYA_CORS_ORIGINS.split(",")
        if origin.strip()
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    token = accounts._in_request.set(True)
    try:
        return await call_next(request)
    finally:
        accounts._in_request.reset(token)


@app.middleware("http")
async def request_timing(request: Request, call_next):
    incoming_id = request.headers.get("X-Request-ID", "")
    request_id = (
        incoming_id
        if _REQUEST_ID_PATTERN.fullmatch(incoming_id)
        else uuid.uuid4().hex
    )
    started = time.perf_counter()

    def log_access(status_code: int) -> None:
        elapsed_ms = (time.perf_counter() - started) * 1000
        route = getattr(request.scope.get("route"), "path", "unmatched")
        message = (
            "request id=%s method=%s route=%s status=%s ms=%.1f",
            request_id,
            request.method,
            route,
            status_code,
            elapsed_ms,
        )
        if status_code >= 500:
            access_logger.error(*message)
        elif elapsed_ms >= 2000:
            access_logger.warning(*message)
        elif request.url.path != "/api/health":
            access_logger.info(*message)

    try:
        response = await call_next(request)
    except Exception:
        log_access(500)
        raise

    response.headers["X-Request-ID"] = request_id
    log_access(response.status_code)
    return response


@app.exception_handler(HTTPException)
async def http_error_handler(_request: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail
    if (exc.status_code == 429 and isinstance(detail, dict)
            and detail.get("code") == "allowance_exhausted"):
        return JSONResponse(status_code=429, content={"detail": detail}, headers=exc.headers)
    if (
        exc.status_code in {400, 401, 429, 502, 503}
        and isinstance(detail, str)
        and detail in {
            "Sign in with your invite link",
            "Wrong name or password",
            "Too many attempts, try again later",
            "Invalid invite link",
            "Invite link doesn't belong to this tester",
            "Couldn't send the email",
            "Email isn't set up on the server",
            "Too many requests, try again later",
        }
    ) or (
        exc.status_code == 404
        and detail == "Waitlist entry not found"
    ) or (
        exc.status_code == 409
        and detail == "Waitlist entry is not approved"
    ) or (
        exc.status_code == 403
        and isinstance(detail, str)
        and detail in {
            "Tester accounts have one style",
            accounts.APP_ONLY_DETAIL,
        }
    ):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": detail},
            headers=exc.headers,
        )
    if not isinstance(detail, dict) or "error" not in detail:
        detail = {"error": str(detail), "request_ids": []}
    else:
        detail = {
            "error": detail["error"],
            "request_ids": detail.get("request_ids", []),
        }
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": detail},
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    _request: Request, _exc: RequestValidationError
) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"detail": {"error": "Invalid request", "request_ids": []}},
    )


class CorrectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(min_length=1, max_length=1000)


@app.on_event("startup")
def startup() -> None:
    db.init_db()
    if QUENYA_WARM_CACHES:
        Thread(
            target=_warm_caches,
            daemon=True,
            name="cache-warmup",
        ).start()


def _warm_caches() -> None:
    from app.embedding_ranker import catalogue_sample

    for cache_name, warm in (
        ("deck catalogue", db.deck_catalogue),
        ("embedding catalogue sample", catalogue_sample),
    ):
        try:
            warm()
        except Exception:
            logger.exception("Failed to warm %s cache", cache_name)


@app.get("/api/live", include_in_schema=False)
def live() -> dict:
    return {"ok": True}


@app.get("/api/ready", include_in_schema=False)
def ready() -> dict:
    try:
        with db.db_connection() as connection:
            connection.execute("SELECT 1 FROM profiles LIMIT 1").fetchone()
        if os.getenv("QUENYA_DATABASE_URL") and not db.schema_migration_status()["ok"]:
            raise RuntimeError("Schema is not ready")
    except Exception as exc:
        logger.warning("Readiness probe failed")
        raise HTTPException(status_code=503, detail="Service unavailable") from exc
    return {"ok": True}


@app.get("/health", include_in_schema=False)
@app.get("/api/health")
def health() -> dict:
    total, tagged = db.total_counts()
    provider = QUENYA_LLM_PROVIDER.strip().lower()
    llm_ready = (
        bool(CURSOR_API_KEY) if provider == "cursor"
        else bool(QUENYA_LLM_API_KEY) if provider == "openai"
        else False
    )
    try:
        job_stats = jobs.stats()
    except Exception:
        logger.exception("Failed to load job health stats")
        job_stats = None
    return {
        "ok": True,
        # Image tag the deploy set (a git sha or timestamp). Lets anyone confirm
        # which code a server is actually running; not a secret. Some hosts set
        # the variable to an empty string, so treat blank as "not set".
        "release": (os.getenv("QUENYA_RELEASE") or "").strip() or None,
        "llm_provider": provider,
        "llm_ready": llm_ready,
        "tavily_key_present": bool(TAVILY_API_KEY),
        "models": {
            "tagger": TAGGER_MODEL,
            "taste": TASTE_MODEL,
            "stylist": STYLIST_MODEL,
            "reader": READER_MODEL,
            "router": ROUTER_MODEL,
            "decoder": DECODER_MODEL,
        },
        "prompt_version": PROMPT_VERSION,
        "items_total": total,
        "items_tagged": tagged,
        "jobs": job_stats,
        "schema": db.schema_migration_status(),
    }


@app.get("/api/items")
def items(
    _user: CurrentUser,
    slot: str | None = None,
    gender: Literal["m", "w", "u"] | None = None,
    condition: Literal["second-hand", "new"] | None = None,
    source: Literal["vinted", "retail"] | None = None,
    limit: int = Query(default=50, ge=1, le=500),
) -> list[dict]:
    result = []
    for item in db.list_items(
        slot=slot, gender=gender, condition=condition, source=source, limit=limit
    ):
        result.append(_public_item(item))
    return result


@app.post("/api/items/{item_id}/correct-tags")
def correct_tags(item_id: str, body: CorrectionRequest, user: AdminUser) -> dict:
    profile = db.active_profile("user", user["id"])
    if not profile:
        raise HTTPException(status_code=409, detail="Create a profile first")
    item = db.get_item(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    before = item.get("tags_json")
    try:
        tags, meta = tag_item(item, body.note)
    except TaskError as exc:
        raise HTTPException(
            status_code=502,
            detail={"error": str(exc), "request_ids": exc.request_ids},
        ) from exc
    tags_json = tags.model_dump()
    db.save_tags(
        item_id, tags_json, meta.request_id, item.get("image_path"),
        image_preview=item.get("image_preview"),
    )
    db.add_correction(
        profile["id"],
        "tag",
        item_id,
        json.loads(before) if before else {},
        tags_json,
        body.note,
        meta.request_id,
    )
    try:
        version, taste, taste_meta, _ = update_taste(profile)
    except TaskError as exc:
        raise HTTPException(
            status_code=502,
            detail={"error": str(exc), "request_ids": exc.request_ids},
        ) from exc
    return {
        "tags": tags_json,
        "request_id": meta.request_id,
        "taste": {
            "version": version,
            "profile": taste,
            "changes": taste["changes"],
            "request_id": taste_meta.request_id,
        },
    }


@app.get("/api/model/stats")
def model_stats(_user: CurrentUser) -> list[dict]:
    return db.model_stats()


_IMG_CACHE_HEADERS = {
    "Cache-Control": "public, max-age=86400, stale-while-revalidate=604800",
}


@app.get("/img/{filename}")
def get_image(filename: str):
    if not filename.endswith(".jpg"):
        raise HTTPException(status_code=404, detail="Image not found")
    key = filename[:-4]
    try:
        path = cached_image_path(key)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Image not found") from exc
    if s3_enabled():
        return RedirectResponse(
            aws_media.display_url(filename),
            status_code=302,
            headers={"Cache-Control": "private, no-store"},
        )
    if r2_enabled():
        return RedirectResponse(
            r2_public_url(f"{key}.jpg"),
            status_code=302,
            headers=_IMG_CACHE_HEADERS,
        )
    if storage_enabled():
        return RedirectResponse(
            storage_public_url(f"{key}.jpg"),
            status_code=302,
            headers=_IMG_CACHE_HEADERS,
        )
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Image not found")
    return FileResponse(
        path,
        media_type="image/jpeg",
        headers=_IMG_CACHE_HEADERS,
    )


app.include_router(phase2_router)
app.include_router(accounts_router)
app.include_router(member.router)
app.include_router(vinted_proxy_router)
app.include_router(waitlist_router)
app.include_router(gallery_router)
