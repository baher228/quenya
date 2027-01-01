import asyncio
import base64
import hashlib
import io
import json
import logging
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Thread
from time import monotonic, sleep
from typing import Annotated, Any

import numpy as np
from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from PIL import Image, ImageOps

from app import allowances, db, images, jobs, live_taste, look_preview
from app.accessories import is_accessory_slot
from app.accounts import AdminUser, context_user, current_user, in_request, tester_style_limit
from app.config import CONTEXT_SOURCES, SHARED_CORE_ENABLED, SHOP_TIERS, SPORT_CONTEXTS
from app.core import as_profile, shared_core
from app.embedding_ranker import (
    BootdivContext,
    catalogue_sample,
    choose_bootdiv,
    fallback_arm,
    history_query,
    rank_candidates,
)
from app.inventory import pence, verify_items
from app.llm import TaskError, call_task
from app.orders import router as order_router
from app.outfits import (
    base_layer_subtype,
    build_pool_batches,
    is_outfit_eligible,
    layer_role,
    missing_requirements,
    order_outfit_pieces,
    outfit_errors,
    shopping_notes,
    stylist_user_content,
    validate_outfits,
)
from app.prompts import READER_MODEL, READER_SYSTEM, STYLIST_MODEL, STYLIST_SYSTEM
from app.rank import (
    DECK_ACCESSORY_LIMIT,
    DECK_CANDIDATE_LIMIT,
    DECK_SECONDHAND_LIMIT,
    LOOKALIKE_VECTOR_WINDOW,
    _is_secondhand,
    add_exploration,
    drop_lookalikes,
    image_key,
    item_brand_key,
    item_price_ceiling,
    make_deck,
    preferred_brand_keys,
    product_key,
    rank_items,
    score_item,
    secondhand_share,
    tags_for,
)
from app.routing import route_input
from app.schemas import (
    BoardBriefRequest,
    BoardLabelRequest,
    BoardMergeRequest,
    CheckoutRequest,
    InspirationRead,
    LiveSearchRequest,
    OutfitRequest,
    ProfileCreateRequest,
    RouteCorrectionRequest,
    StylistOutput,
    SwapRequest,
    SwipeRequest,
    TasteUpdateRequest,
    UploadAssignRequest,
    VerdictRequest,
)
from app.security import (
    deck_rate_limit,
    enforce_user_rate_limit,
    outfits_rate_limit,
    search_rate_limit,
)
from app.sizes import fits_brief
from app.sources import catalog, retail, sport, vinted
from app.styles import decode_brief, style_notes, style_queries
from app.tagging import tag_item_with_vectors
from app.taste import create_taste, update_taste

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(current_user)])
router.include_router(order_router)

# Uploads are shrunk to 512px before storage, so a bigger original is a client
# bug or an abuse attempt; refusing early keeps the function's memory bounded.
MAX_UPLOAD_BYTES = 12 * 1024 * 1024
_UPLOAD_CHUNK_BYTES = 256 * 1024


async def _read_bounded_upload(file: UploadFile) -> bytes:
    buffer = bytearray()
    while chunk := await file.read(_UPLOAD_CHUNK_BYTES):
        buffer.extend(chunk)
        if len(buffer) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Image is too large")
    return bytes(buffer)


def _owner_id() -> str | None:
    user = context_user()
    if user:
        return user["id"]
    if in_request():
        raise HTTPException(status_code=401, detail="Sign in with your invite link")
    return None


def _route_input(
    input_kind: str, input_text: str,
) -> tuple[Any, dict[str, Any] | None, Any, str]:
    owner_id = _owner_id()
    if owner_id is None:
        return route_input(input_kind, input_text)
    return route_input(input_kind, input_text, owner_id=owner_id)


def _user_boards() -> list[dict[str, Any]]:
    owner_id = _owner_id()
    return (
        db.profile_boards("user", owner_id)
        if owner_id is not None
        else db.profile_boards("user")
    )


def _core() -> dict[str, Any]:
    if SHARED_CORE_ENABLED:
        owner_id = _owner_id()
        return shared_core(owner_id=owner_id) if owner_id else shared_core()
    return {"rules": [], "likes": {}, "avoids": {}, "palette": [], "sizes": {}}


def _gender_code(gender: str) -> str:
    return {"menswear": "m", "womenswear": "w", "both": "u"}.get(gender, gender)


def _label_from_brief(text: str) -> str | None:
    delimiters = (":", ",", ";", ".", "—", "–", "-", "\n")
    positions = [text.find(delimiter) for delimiter in delimiters]
    positions = [position for position in positions if position >= 0]
    heading = text[: min(positions)] if positions else text
    label = " ".join(heading.strip().split()[:4]).strip()
    if len(label) < 2:
        return None
    label = (label[0].upper() + label[1:])[:32].strip()
    return label if len(label) >= 2 else None


def _unique_board_label(label: str) -> str:
    existing = {board["label"].casefold() for board in _user_boards()}
    if label.casefold() not in existing:
        return label
    suffix = 2
    while f"{label} {suffix}".casefold() in existing:
        suffix += 1
    return f"{label} {suffix}"


def _http_task_error(exc: TaskError) -> HTTPException:
    return HTTPException(
        status_code=502,
        detail={"error": str(exc), "request_ids": exc.request_ids},
    )


def _user_profile() -> dict[str, Any]:
    owner_id = _owner_id()
    profile = db.active_profile("user", owner_id) if owner_id else db.active_profile("user")
    if not profile:
        raise HTTPException(status_code=409, detail="Create a profile first")
    return profile


def _board_profile(board_id: str | None) -> dict[str, Any]:
    if board_id is None:
        return _user_profile()
    owner_id = _owner_id()
    profile = db.get_profile(board_id, kind="user")
    if profile and owner_id is not None and profile.get("owner_id") != owner_id:
        profile = None
    if not profile:
        raise HTTPException(status_code=404, detail="Board not found")
    return profile


def _ensure_can_create_style(user: dict[str, Any] | None = None) -> None:
    user = user or context_user()
    if user and user.get("role") == "tester" and (
        db.profile_count("user", user["id"]) >= tester_style_limit()
    ):
        if tester_style_limit() > 1:
            raise HTTPException(status_code=403, detail="This beta allows two styles")
        raise HTTPException(status_code=403, detail="Tester accounts have one style")


def _board_summary(profile: dict[str, Any]) -> dict[str, Any]:
    with db.db_connection() as connection:
        counts = {
            "swipes": connection.execute(
                "SELECT COUNT(*) FROM swipes WHERE profile_id=?", (profile["id"],)
            ).fetchone()[0],
            "outfits": connection.execute(
                "SELECT COUNT(*) FROM outfits WHERE profile_id=?", (profile["id"],)
            ).fetchone()[0],
            "uploads": connection.execute(
                "SELECT COUNT(*) FROM uploads WHERE profile_id=?", (profile["id"],)
            ).fetchone()[0],
        }
    return {
        "id": profile["id"],
        "label": profile["label"],
        "context": profile["context"],
        "active": bool(profile["active"]),
        "brief": profile["brief"],
        "version": profile["version"],
        "counts": counts,
    }


def _route_response(
    route_id: str, routed: str, output: Any, request_id: str | None
) -> dict[str, Any]:
    def field(key):
        return output.get(key) if isinstance(output, dict) else getattr(output, key)

    return {
        "id": route_id,
        "routed": routed,
        "context": field("context"),
        "label": field("label"),
        "confidence": field("confidence"),
        "reason": field("reason"),
        "request_id": request_id,
    }


def _run_inline_job(job_id: str) -> None:
    job = jobs.claim(job_id, f"inline-{uuid.uuid4().hex[:8]}")
    if job is not None:
        jobs.run_job(job)


def _enqueue_durable_job(
    kind: str,
    profile_id: str,
    payload: dict[str, Any],
    *,
    start_now: bool = False,
) -> str:
    """Record a job and run it: in this process when the runner is inline (or when
    `start_now` asks for it), otherwise by `python -m app.worker`."""
    owner_id = _owner_id()
    runner = os.getenv("QUENYA_JOB_RUNNER", "inline").strip().lower()
    if runner not in {"inline", "worker"}:
        raise ValueError("QUENYA_JOB_RUNNER must be inline or worker")
    if owner_id and kind in ("outfits", "taste_update") and allowances.enabled():
        job_id, created = allowances.build(
            owner_id, profile_id, payload, payload.get("action_id") or uuid.uuid4().hex,
            "taste" if kind == "taste_update" else "outfits",
        )
        if not created:
            return job_id
    else:
        job_id = jobs.enqueue(kind, owner_id, profile_id, payload)
    if runner == "inline" or start_now:
        Thread(
            target=_run_inline_job,
            args=(job_id,),
            name=f"{kind}-{job_id[:8]}",
            daemon=True,
        ).start()
    return job_id


def _start_fetch(
    profile: dict[str, Any], queries: list[str], background_tasks: BackgroundTasks
) -> str:
    queries = list(dict.fromkeys(style_queries(profile.get("brief") or {}) + queries))
    job_id = uuid.uuid4().hex
    job = {
        "id": job_id,
        "started_at": db.now_iso(),
        "status": "running",
        "fetched": 0,
        "tagged": 0,
        "failed": 0,
        "errors": [],
    }
    db.save_fetch_job(job_id, profile["id"], job)
    payload = {
        "fetch_job_id": job_id,
        "queries": queries,
        "gender": profile["brief"]["gender"],
        "context": profile.get("context", "other"),
    }
    runner = os.getenv("QUENYA_JOB_RUNNER", "inline").strip().lower()
    if runner == "worker":
        _enqueue_durable_job("catalogue_fetch", profile["id"], payload)
    elif background_tasks is not None:
        # Keep FastAPI BackgroundTasks for request-scoped tests and simple local runs.
        background_tasks.add_task(
            _fetch_profile_items,
            job_id,
            profile["id"],
            queries,
            profile["brief"]["gender"],
            profile.get("context", "other"),
        )
    else:
        Thread(
            target=_fetch_profile_items,
            args=(
                job_id,
                profile["id"],
                queries,
                profile["brief"]["gender"],
                profile.get("context", "other"),
            ),
            name=f"catalogue-fetch-{job_id[:8]}",
            daemon=True,
        ).start()
    return job_id


def _taste(profile_id: str) -> dict[str, Any]:
    current = db.latest_taste(profile_id)
    if not current:
        raise HTTPException(status_code=409, detail="Profile has no taste version")
    return current["profile"]


def _taste_update_result(profile: dict[str, Any]) -> dict[str, Any]:
    try:
        version, updated, meta, _ = update_taste(profile)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except TaskError as exc:
        raise _http_task_error(exc) from exc
    return {
        "version": version,
        "profile": updated,
        "changes": updated["changes"],
        "request_id": meta.request_id,
        "latency_ms": meta.latency_ms,
    }


def _deck_candidates(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    secondhand = []
    new = []
    extras = []
    for item in items:
        if is_accessory_slot(tags_for(item).get("slot")):
            if len(extras) < DECK_ACCESSORY_LIMIT:
                extras.append(item)
        elif _is_secondhand(item):
            if len(secondhand) < DECK_SECONDHAND_LIMIT:
                secondhand.append(item)
        elif len(new) < DECK_CANDIDATE_LIMIT:
            new.append(item)
        if (
            len(secondhand) == DECK_SECONDHAND_LIMIT
            and len(new) >= DECK_CANDIDATE_LIMIT - len(secondhand)
            and len(extras) == DECK_ACCESSORY_LIMIT
        ):
            break
    new_taken = new[:DECK_CANDIDATE_LIMIT - len(secondhand)]
    return (
        secondhand
        + new_taken
        + extras
    )


def _public_item(item: dict[str, Any]) -> dict[str, Any]:
    from app import media_policy

    result = dict(item)
    tags = result.get("tags")
    if not isinstance(tags, dict):
        try:
            tags = json.loads(result.get("tags_json") or "null")
        except (TypeError, json.JSONDecodeError):
            tags = None
    result.pop("tags_json", None)
    result.pop("raw_json", None)
    result["tags"] = tags
    image_url = result.get("image_url")
    product_photo = images.uniqlo_product_photo(image_url) if image_url else None
    if product_photo:
        # Old listings may also have a stored copy and preview of the swatch.
        result["image"] = result["image_url"] = product_photo
        result["image_preview"] = None
    elif image_url and media_policy.hotlink_listing_images(result.get("source")):
        # Serve the CDN's card-sized variant where one exists. The listing
        # payloads carry multi-megapixel originals (a COS photo is ~1.1 MB as
        # stored and ~0.6 MB as the card variant), and the phone fetches this
        # URL directly for every card.
        card_image = images.card_image_url(image_url)
        # Prefer the marketplace CDN URL; do not advertise re-hosted copies.
        result["image"] = card_image
        result["image_url"] = card_image
        # Vinted photos are never fetched or re-hosted, so they have no
        # placeholder. Other hotlinked sources may carry a blurred preview
        # built from the retailer's own thumbnail (backfill_previews --hotlinked).
        if str(result.get("source") or "").lower() == "vinted":
            result["image_preview"] = None
        else:
            result.setdefault("image_preview", None)
    else:
        local_image = (
            f"/img/{images.image_key(image_url)}.jpg" if image_url else None
        )
        result["image"] = local_image
        result["image_url"] = local_image
    result["origin"] = "live" if str(result.get("query") or "").startswith("live:") else "snapshot"
    result["condition"] = result.get("condition_hint")
    return result


def _public_outfit(
    outfit: dict[str, Any], pieces_by_id: dict[str, dict[str, Any]] | None = None
) -> dict[str, Any]:
    if pieces_by_id is None:
        pieces_by_id = db.get_items_with_tags(list(outfit["piece_ids"]))
    pieces = order_outfit_pieces(
        [
            pieces_by_id[item_id]
            for item_id in outfit["piece_ids"]
            if item_id in pieces_by_id
        ]
    )
    return {
        "id": outfit["id"],
        "title": outfit["title"],
        "mood": outfit["mood"],
        "why": outfit["why"],
        "pieces": [_public_item(item) for item in pieces],
        "preview_available": look_preview.available(pieces),
        "total_gbp": outfit["total_gbp"],
        "verdict": outfit.get("verdict"),
        "bookmarked": (outfit.get("verdict") == "like" if outfit.get("bookmarked") is None
                       else bool(outfit["bookmarked"])),
        "reason": outfit.get("reason"),
        "request_id": outfit.get("request_id"),
        "taste_version": outfit.get("taste_version"),
    }


def _tag_pending_live(
    profile_id: str,
    source_urls: list[str] | None = None,
) -> tuple[int, int, list[str], dict[str, dict[str, int]]]:
    with db.db_connection() as connection:
        if source_urls:
            placeholders = ",".join("?" for _ in source_urls)
            pending = [
                dict(row)
                for row in connection.execute(
                    f"SELECT * FROM items WHERE source_url IN ({placeholders}) "
                    "AND tags_json IS NULL AND tag_error IS NULL",
                    source_urls,
                ).fetchall()
            ]
        else:
            pending = [
                dict(row)
                for row in connection.execute(
                    "SELECT * FROM items WHERE query IN (?, ?) "
                    "AND tags_json IS NULL AND tag_error IS NULL",
                    (f"live:{profile_id}", f"live:search:{profile_id}"),
                ).fetchall()
            ]
    tagged = failed = 0
    errors = []
    domain_counts: dict[str, dict[str, int]] = {}
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {
            executor.submit(tag_item_with_vectors, item): item for item in pending
        }
        for future, item in futures.items():
            domain = item.get("source", "unknown")
            domain_counts.setdefault(
                domain, {"inserted": 0, "tagged": 0, "failed": 0}
            )
            try:
                tags, meta, vectors = future.result()
                db.save_tags(
                    item["id"], tags.model_dump(), meta.request_id,
                    item.get("image_path"), vectors=vectors,
                    image_preview=item.get("image_preview"),
                )
                tagged += 1
                domain_counts[domain]["tagged"] += 1
            except Exception as exc:
                db.save_tag_error(item["id"], str(exc))
                failed += 1
                domain_counts[domain]["failed"] += 1
                errors.append(f"{item['id']}: {exc}")
    return tagged, failed, errors, domain_counts


def _fetch_profile_items(
    job_id: str, profile_id: str, queries: list[str], gender: str, context: str = "other",
    brief: dict[str, Any] | None = None,
) -> None:
    job = db.get_fetch_job(job_id) or {
        "id": job_id,
        "started_at": db.now_iso(),
        "fetched": 0,
        "tagged": 0,
        "failed": 0,
        "errors": [],
    }
    job["status"] = "running"
    job.setdefault("errors", [])
    db.update_fetch_job(job_id, job)
    try:
        source_domains = CONTEXT_SOURCES.get(
            context, CONTEXT_SOURCES["other"]
        )
        source_domains = list(source_domains)
        profile = db.get_profile(profile_id)
        brief = brief or (profile.get("brief") if profile else {}) or {}
        current_taste = db.latest_taste(profile_id)
        taste_profile = current_taste["profile"] if current_taste else {}
        old_money_style = catalog.is_old_money(brief, taste_profile)
        if old_money_style:
            source_domains.extend(
                shop for shop in catalog.OLD_MONEY_SHOPS if shop not in source_domains
            )
        cached_urls = db.source_urls()
        records: list[dict[str, Any]] = []
        for query in queries[:4]:
            if "vinted" in source_domains:
                try:
                    records.extend(vinted.search(query, _gender_code(gender), per_page=5))
                except Exception as exc:
                    job["errors"].append(f"vinted: {exc}"[:300])
        old_money_queries = []
        if old_money_style and "vinted" in source_domains:
            old_money_queries = catalog.old_money_queries(3)
            for query in old_money_queries:
                try:
                    records.extend(vinted.search(query, _gender_code(gender), per_page=5))
                except Exception as exc:
                    job["errors"].append(f"vinted: {exc}"[:300])
        if context in SPORT_CONTEXTS:
            sport_records, sport_report = sport.search_context(
                queries[:4], context, _gender_code(gender),
                cached_urls=cached_urls,
            )
            records.extend(sport_records)
            job["sport_report"] = sport_report
            if "asos.com" in source_domains:
                for query in queries[:1]:
                    records.extend(
                        retail.search(
                            query, 5, _gender_code(gender),
                            include_domains=["asos.com"],
                            cached_urls=cached_urls,
                        )
                    )
        else:
            for query in queries[:2]:
                records.extend(
                    retail.search(
                        query, 2, _gender_code(gender),
                        include_domains=[
                            domain for domain in source_domains
                            if domain in retail.RETAIL_DOMAINS and domain not in catalog.CATALOG
                        ],
                        cached_urls=cached_urls,
                    )
                )
            per_piece = float(brief.get("budget_gbp") or 0) / (
                1 if brief.get("looking_for") == "pieces" else 4
            )
            pieces = brief.get("pieces") or []
            tavily_left = 2
            catalog_report = []
            for domain in source_domains:
                if domain not in catalog.CATALOG:
                    continue
                tier = SHOP_TIERS.get(domain)
                if tier == "luxury" and per_piece < 150:
                    continue
                if tier == "premium" and per_piece < 40:
                    continue
                found, report = catalog.crawl(
                    domain, _gender_code(gender), 4, cached_urls, tavily_left,
                    pieces=pieces,
                )
                records.extend(found)
                tavily_left = max(0, tavily_left - report.get("tavily_urls_used", 0))
                catalog_report.append(report)
            job["catalog_report"] = catalog_report
        job["old_money_queries"] = old_money_queries
        for record in records:
            record["query"] = f"live:{profile_id}"
        inserted_sources: dict[str, int] = {}
        for source in {
            record["source"]
            for record in records
            if record["source_url"] not in cached_urls
        }:
            inserted_sources[source] = sum(
                1
                for record in records
                if record["source"] == source and record["source_url"] not in cached_urls
            )
        inserted = db.insert_items(records)
        tagged, failed, tag_errors, domain_counts = _tag_pending_live(profile_id)
        for source, amount in inserted_sources.items():
            domain_counts.setdefault(
                source, {"inserted": 0, "tagged": 0, "failed": 0}
            )
            domain_counts[source]["inserted"] += amount
        job.update(
            status="done",
            fetched=inserted,
            tagged=tagged,
            failed=failed,
            errors=[*job["errors"], *tag_errors],
            domain_counts=domain_counts,
        )
        db.update_fetch_job(job_id, job)
    except Exception as exc:
        job.update(status="failed", errors=[*job.get("errors", []), str(exc)])
        db.update_fetch_job(job_id, job)


def _refill_vinted(job_id: str, profile_id: str, page: int) -> None:
    job = db.get_fetch_job(job_id) or {
        "id": job_id,
        "started_at": db.now_iso(),
        "status": "running",
        "fetched": 0,
        "tagged": 0,
        "failed": 0,
        "errors": [],
        "kind": "vinted_refill",
        "page": page,
    }
    job.setdefault("errors", [])
    try:
        profile = db.get_profile(profile_id)
        brief = profile["brief"]
        current_taste = db.latest_taste(profile_id)
        taste_profile = current_taste["profile"] if current_taste else {}
        queries = list(
            dict.fromkeys(
                [*(taste_profile.get("search_queries") or []), brief["text"]]
            )
        )[:3]
        records: list[dict[str, Any]] = []
        for query in queries:
            try:
                records.extend(
                    vinted.search(
                        query,
                        _gender_code(brief["gender"]),
                        per_page=20,
                        page=page,
                    )
                )
            except Exception as exc:
                job["errors"].append(f"vinted: {exc}"[:300])
        for record in records:
            record["query"] = f"live:{profile_id}"
        inserted = db.insert_items(records)
        tagged, failed, tag_errors, domain_counts = _tag_pending_live(profile_id)
        domain_counts.setdefault(
            "vinted", {"inserted": 0, "tagged": 0, "failed": 0}
        )
        domain_counts["vinted"]["inserted"] += inserted
        job.update(
            status="done",
            fetched=inserted,
            tagged=tagged,
            failed=failed,
            errors=[*job["errors"], *tag_errors],
            domain_counts=domain_counts,
        )
    except Exception as exc:
        job.update(status="failed", errors=[*job.get("errors", []), str(exc)])
    db.update_fetch_job(job_id, job)


@router.post("/api/profile")
def create_profile(
    body: ProfileCreateRequest, background_tasks: BackgroundTasks
) -> dict[str, Any]:
    brief = body.brief.model_dump(exclude_none=True)
    brief["style_refs"] = decode_brief(brief)
    user = context_user()
    try:
        route_output, existing, route_meta, _content = _route_input(
            "brief", brief["text"]
        )
    except TaskError as exc:
        raise _http_task_error(exc) from exc
    if user and user.get("role") == "tester" and not body.new_board:
        owned_boards = db.profile_boards("user", user["id"])
        if owned_boards and existing is None:
            existing = next(
                (board for board in owned_boards if board["active"]),
                owned_boards[0],
            )
            route_output = route_output.model_copy(
                update={
                    "board_id": existing["id"],
                    "context": existing["context"],
                    "label": existing["label"],
                }
            )
    route_note_output: Any = route_output
    if existing and not body.new_board:
        profile_id = existing["id"]
        for key in ("preferred_brands", "season", "outerwear", "bottoms"):
            if key not in body.brief.model_fields_set:
                brief[key] = existing["brief"].get(key, brief[key])
        profile = db.activate_profile(profile_id, owner_id=_owner_id())
        db.update_profile_brief(profile_id, brief)
        route_id = db.create_route(
            "user", "brief", brief["text"],
            route_output.model_dump() | {
                "input_brief": brief,
                "_previous_brief": existing["brief"],
                "_routed": "existing",
            },
            route_meta.request_id, profile_id, _owner_id(),
        )
        db.add_correction(
            profile_id, "brief", route_id,
            existing["brief"], brief, brief["text"], route_meta.request_id,
        )
        profile = db.get_profile(profile_id)
        current = db.latest_taste(profile_id)
        queries = list(
            dict.fromkeys(
                (current["profile"].get("search_queries") or []) + [brief["text"]]
            )
        )
        job_id = _start_fetch(profile, queries, background_tasks)
        taste = {"version": current["version"], "profile": current["profile"]}
        taste_request_id = route_meta.request_id
        routed = "existing"
    else:
        profile_id = uuid.uuid4().hex
        label = route_output.label
        if body.new_board and existing is not None:
            label = _label_from_brief(brief["text"]) or label
        label = _unique_board_label(label)
        _ensure_can_create_style()
        try:
            taste_profile, taste_meta = create_taste(brief, profile_id)
        except TaskError as exc:
            raise _http_task_error(exc) from exc
        db.create_profile(
            profile_id, brief, label=label, context=route_output.context,
            owner_id=_owner_id(),
            ranker_arm=fallback_arm(profile_id),
        )
        route_output_data = route_output.model_dump() | {
            "input_brief": brief,
            "label": label,
            "_routed": "new",
        }
        route_note_output = route_output_data
        if body.new_board:
            route_output_data["_forced_new"] = True
        route_id = db.create_route(
            "user", "brief", brief["text"],
            route_output_data,
            route_meta.request_id, profile_id, _owner_id(),
        )
        profile = db.get_profile(profile_id)
        job_id = _start_fetch(
            profile,
            taste_profile.get("search_queries", []) + [brief["text"]],
            background_tasks,
        )
        taste = {"version": 1, "profile": taste_profile}
        taste_request_id = taste_meta.request_id
        routed = "new"
    _schedule_outfit_prefetch(profile)
    board = next(item for item in _user_boards() if item["id"] == profile_id)
    return {
        "profile_id": profile_id,
        "brief": brief,
        "taste": taste,
        "version": taste["version"],
        "request_id": taste_request_id,
        "fetch_job_id": job_id,
        "board": _board_summary(board),
        "route": _route_response(
            route_id, routed, route_note_output, route_meta.request_id
        ),
    }


@router.get("/api/boards")
def boards() -> list[dict[str, Any]]:
    return db.profile_board_summaries("user", _owner_id())


@router.put("/api/boards/{board_id}/brief")
def update_board_brief(
    board_id: str, body: BoardBriefRequest, background_tasks: BackgroundTasks
) -> dict[str, Any]:
    previous = db.get_profile(board_id, kind="user")
    if previous and _owner_id() is not None and previous.get("owner_id") != _owner_id():
        previous = None
    if not previous:
        raise HTTPException(status_code=404, detail="Board not found")

    brief = body.brief.model_dump(exclude_none=True)
    for key in ("preferred_brands", "season", "outerwear", "bottoms"):
        if key not in body.brief.model_fields_set:
            brief[key] = previous["brief"].get(key, brief[key])
    brief["style_refs"] = decode_brief(brief)
    profile = db.activate_profile(board_id, kind="user", owner_id=_owner_id())
    if not profile:
        raise HTTPException(status_code=404, detail="Board not found")
    db.update_profile_brief(board_id, brief)
    try:
        db.add_correction(
            board_id,
            "brief",
            board_id,
            previous["brief"],
            brief,
            brief["text"],
            None,
        )
    except Exception:
        logger.exception("Unable to record brief correction for profile %s", board_id)

    profile = db.get_profile(board_id, kind="user")
    try:
        taste_result = _taste_update_result(profile)
    except Exception:
        logger.exception("Taste update failed after saving brief for profile %s", board_id)
        latest_taste = db.latest_taste(board_id)
        taste_result = {
            "version": latest_taste["version"] if latest_taste else 0,
            "profile": latest_taste["profile"] if latest_taste else {
                "summary": "",
                "likes": {},
                "avoids": {},
                "rules": [],
                "palette": [],
                "niche_level": brief["niche"],
                "price_ceiling_gbp": brief["budget_gbp"],
                "condition_preference": brief["condition"],
                "search_queries": [],
                "changes": [],
            },
            "request_id": None,
        }
    taste = {
        "version": taste_result["version"],
        "profile": taste_result["profile"],
    }
    queries = list(
        dict.fromkeys(
            (taste["profile"].get("search_queries") or []) + [brief["text"]]
        )
    )
    try:
        job_id = _start_fetch(profile, queries, background_tasks)
    except Exception:
        logger.exception(
            "Catalogue refresh could not be started after saving profile %s", board_id
        )
        job_id = None
    try:
        _schedule_outfit_prefetch(profile)
    except Exception:
        logger.exception(
            "Outfit prefetch could not be scheduled after saving profile %s", board_id
        )
    board = next(item for item in _user_boards() if item["id"] == board_id)
    return {
        "profile_id": board_id,
        "brief": brief,
        "taste": taste,
        "version": taste["version"],
        "request_id": taste_result["request_id"],
        "fetch_job_id": job_id,
        "board": _board_summary(board),
        "route": None,
    }


@router.post("/api/boards/{board_id}/activate")
def activate_board(board_id: str) -> dict[str, Any]:
    profile = db.activate_profile(board_id, owner_id=_owner_id())
    if not profile:
        raise HTTPException(status_code=404, detail="Board not found")
    board = next(item for item in _user_boards() if item["id"] == board_id)
    return {"board": _board_summary(board)}


@router.patch("/api/boards/{board_id}")
def rename_board(board_id: str, body: BoardLabelRequest) -> dict[str, Any]:
    profile = db.get_profile(board_id)
    if profile and _owner_id() is not None and profile.get("owner_id") != _owner_id():
        profile = None
    if not profile:
        raise HTTPException(status_code=404, detail="Board not found")
    db.set_profile_label(board_id, body.label)
    board = next(item for item in _user_boards() if item["id"] == board_id)
    return {"board": _board_summary(board)}


@router.get("/api/core")
def get_core() -> dict[str, Any]:
    return _core()


def _new_board(brief: dict[str, Any], label: str, context: str) -> dict[str, Any]:
    _ensure_can_create_style()
    profile_id = uuid.uuid4().hex
    try:
        create_taste(brief, profile_id)
    except TaskError as exc:
        raise _http_task_error(exc) from exc
    db.create_profile(
        profile_id, brief, label=label, context=context,
        owner_id=_owner_id(),
        ranker_arm=fallback_arm(profile_id),
    )
    _schedule_outfit_prefetch(db.get_profile(profile_id))
    return next(board for board in _user_boards() if board["id"] == profile_id)


def _taste_payload(profile_id: str) -> dict[str, Any] | None:
    taste = db.latest_taste(profile_id)
    if not taste:
        return None
    return {"version": taste["version"], "profile": taste["profile"]}


@router.post("/api/route/{route_id}/correct")
def correct_route(route_id: str, body: RouteCorrectionRequest) -> dict[str, Any]:
    route = db.get_route(route_id, owner_id=_owner_id())
    if not route:
        raise HTTPException(status_code=404, detail="Route not found")
    output = route["output"]
    original_id = route.get("chosen_board_id")
    original = db.get_profile(original_id) if original_id else None
    if original and _owner_id() is not None and original.get("owner_id") != _owner_id():
        raise HTTPException(status_code=404, detail="Board not found")
    new_board = None
    if body.board_id:
        target = next(
            (board for board in _user_boards() if board["id"] == body.board_id),
            None,
        )
        if not target:
            raise HTTPException(status_code=404, detail="Board not found")
    elif route["input_kind"] == "brief" and output.get("_routed") == "existing":
        brief = output.get("input_brief") or {}
        new_board = _new_board(
            brief,
            body.label or output.get("label", "Your style"),
            output.get("context", "other"),
        )
        target = new_board
        if original:
            previous_brief = output.get("_previous_brief")
            if previous_brief:
                db.update_profile_brief(original_id, previous_brief)
            db.remove_pending_brief_correction(original_id, route_id)
    elif route["input_kind"] == "photo" and body.board_id is None:
        brief = dict(output.get("active_brief") or {})
        brief["text"] = (output.get("read") or {}).get("one_line", route["input_text"])
        new_board = _new_board(
            brief,
            body.label or output.get("label", "Your style"),
            output.get("context", "other"),
        )
        target = new_board
    elif original:
        target = next(
            board for board in _user_boards() if board["id"] == original_id
        )
    else:
        raise HTTPException(status_code=400, detail="Correction needs a board")

    if body.label:
        db.set_profile_label(target["id"], body.label)
        target["label"] = body.label

    if original and original_id != target["id"] and output.get("_routed") == "new":
        db.merge_profile_data(original_id, target["id"])

    if route["input_kind"] == "brief" and original_id != target["id"] and not new_board:
        if original_id:
            db.remove_pending_brief_correction(original_id, route_id)
        db.add_correction(
            target["id"], "brief", route_id, {}, {"context": target["context"]},
            route["input_text"], route["request_id"],
        )
    if route["input_kind"] == "photo":
        upload_id = output.get("upload_id")
        if upload_id:
            db.assign_upload(upload_id, target["id"], _owner_id())
            try:
                version, profile, taste_meta, _ = update_taste(db.get_profile(target["id"]))
                taste_result = {
                    "version": version,
                    "profile": profile,
                    "changes": profile["changes"],
                    "request_id": taste_meta.request_id,
                }
            except ValueError:
                taste_result = _taste_payload(target["id"])
            except TaskError as exc:
                raise _http_task_error(exc) from exc
        else:
            taste_result = _taste_payload(target["id"])
    else:
        taste_result = _taste_payload(target["id"])
    db.activate_profile(target["id"], owner_id=_owner_id())
    correction = {
        "board_id": target["id"],
        "context": target["context"],
        "label": target["label"],
    }
    db.correct_route(route_id, correction, owner_id=_owner_id())
    target = next(board for board in _user_boards() if board["id"] == target["id"])
    return {
        "route": _route_response(route_id, "corrected", route["output"], route["request_id"]),
        "board": _board_summary(target),
        "taste": taste_result,
    }


@router.post("/api/boards/{board_id}/merge")
def merge_board(board_id: str, body: BoardMergeRequest) -> dict[str, Any]:
    if board_id == body.into_id:
        raise HTTPException(status_code=400, detail="Cannot merge a board into itself")
    boards_by_id = {board["id"]: board for board in _user_boards()}
    source, target = boards_by_id.get(board_id), boards_by_id.get(body.into_id)
    if not source or not target:
        raise HTTPException(status_code=404, detail="Board not found")
    db.merge_profile_data(board_id, body.into_id)
    db.activate_profile(body.into_id, owner_id=_owner_id())
    taste_result = _taste_payload(body.into_id)
    if any(db.unconsumed_signals(body.into_id).values()):
        try:
            version, profile, meta, _ = update_taste(db.get_profile(body.into_id))
            taste_result = {
                "version": version,
                "profile": profile,
                "changes": profile["changes"],
                "request_id": meta.request_id,
            }
        except TaskError as exc:
            raise _http_task_error(exc) from exc
    target = next(board for board in _user_boards() if board["id"] == body.into_id)
    return {"board": _board_summary(target), "taste": taste_result}


@router.get("/api/fetch/{job_id}")
def fetch_job(job_id: str) -> dict[str, Any]:
    job = db.get_fetch_job(job_id, _owner_id())
    if not job:
        raise HTTPException(status_code=404, detail="Fetch job not found")
    return {
        "status": "done" if job.get("status") == "complete" else job.get("status"),
        "fetched": job.get("fetched", 0),
        "tagged": job.get("tagged", 0),
        "failed": job.get("failed", 0),
        "errors": job.get("errors", []),
        "domain_counts": job.get("domain_counts", {}),
        "sport_report": job.get("sport_report", {}),
        "catalog_report": job.get("catalog_report", []),
        "old_money_queries": job.get("old_money_queries", []),
    }


def _fetch_job_age_seconds(job: dict[str, Any], now: datetime) -> float | None:
    try:
        started_at = datetime.fromisoformat(job["started_at"])
    except (KeyError, TypeError, ValueError):
        return None
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=UTC)
    return (now - started_at.astimezone(UTC)).total_seconds()


def _schedule_vinted_refill(
    active: dict[str, Any],
    share: float,
    live_items: list[dict[str, Any]],
    swiped: set[str],
    background_tasks: BackgroundTasks,
) -> None:
    context = active.get("context", "other")
    if share <= 0 or "vinted" not in CONTEXT_SOURCES.get(
        context, CONTEXT_SOURCES["other"]
    ):
        return
    unseen_vinted = sum(
        item.get("source") == "vinted" and item.get("id") not in swiped
        for item in live_items
    )
    refill_jobs = db.fetch_jobs(active["id"], kind="vinted_refill")
    now = datetime.now(UTC)
    ages = [(job, _fetch_job_age_seconds(job, now)) for job in refill_jobs]
    recent_running = any(
        job.get("status") == "running" and age is not None and 0 <= age <= 300
        for job, age in ages
    )
    if recent_running:
        return
    last_started_age = min(
        (age for _job, age in ages if age is not None), default=None
    )
    if unseen_vinted >= 10 and (
        last_started_age is None or last_started_age <= 600
    ):
        return
    page = 1 + len(refill_jobs) % 5
    job_id = uuid.uuid4().hex
    db.save_fetch_job(
        job_id,
        active["id"],
        {
            "id": job_id,
            "started_at": db.now_iso(),
            "status": "running",
            "fetched": 0,
            "tagged": 0,
            "failed": 0,
            "errors": [],
            "kind": "vinted_refill",
            "page": page,
        },
    )
    runner = os.getenv("QUENYA_JOB_RUNNER", "inline").strip().lower()
    if runner == "worker":
        _enqueue_durable_job(
            "vinted_refill",
            active["id"],
            {"fetch_job_id": job_id, "page": page},
        )
    elif background_tasks is not None:
        background_tasks.add_task(_refill_vinted, job_id, active["id"], page)
    else:
        Thread(
            target=_refill_vinted,
            args=(job_id, active["id"], page),
            name=f"vinted-refill-{job_id[:8]}",
            daemon=True,
        ).start()


def _ensure_live_vinted_items(
    deck: list[dict[str, Any]],
    ranked: list[dict[str, Any]],
    live_items: list[dict[str, Any]],
    swiped: set[str],
) -> list[dict[str, Any]]:
    live_ids = {
        item["id"] for item in live_items if item.get("source") == "vinted"
    }
    if not deck or not live_ids:
        return deck
    deck_ids = {item["id"] for item in deck}

    own_live_count = sum(item["id"] in live_ids for item in deck)
    needed = min(2, len(deck)) - own_live_count
    if needed <= 0:
        return deck
    candidates = []
    candidate_ids = deck_ids | swiped
    for item in ranked:
        if item["id"] in live_ids and item["id"] not in candidate_ids:
            candidates.append(item)
            candidate_ids.add(item["id"])
    for candidate in candidates[:needed]:
        replaceable = [
            index
            for index, item in enumerate(deck)
            if _is_secondhand(item) and item["id"] not in live_ids
        ]
        if not replaceable:
            replaceable = [
                index for index, item in enumerate(deck) if item["id"] not in live_ids
            ]
        if not replaceable:
            break
        index = replaceable[-1]
        deck_ids.remove(deck[index]["id"])
        deck[index] = candidate
        deck_ids.add(candidate["id"])
    return deck


def _disliked_lookalike_filter(
    swiped_items: list[tuple[dict[str, Any], bool]],
):
    disliked_items = [
        item for item, liked in swiped_items if not liked
    ]
    disliked_ids = {item["id"] for item in disliked_items}
    disliked_products = {product_key(item) for item in disliked_items}
    disliked_images = {
        key for item in disliked_items if (key := image_key(item)) is not None
    }
    return lambda item: (
        item["id"] not in disliked_ids
        and product_key(item) not in disliked_products
        and image_key(item) not in disliked_images
    )


def _without_disliked_lookalikes(
    items: list[dict[str, Any]],
    swiped_items: list[tuple[dict[str, Any], bool]],
) -> list[dict[str, Any]]:
    keep = _disliked_lookalike_filter(swiped_items)
    return [item for item in items if keep(item)]


def _fitting_sizes(
    items: list[dict[str, Any]], brief: dict[str, Any]
) -> list[dict[str, Any]]:
    sizes = brief.get("sizes") or {}
    return [item for item in items if fits_brief(item, sizes)]


@router.get("/api/deck")
def deck(
    n: int = 10,
    background_tasks: BackgroundTasks = None,
    board_id: str | None = None,
    exclude_ids: Annotated[list[str] | None, Query(max_length=64)] = None,
) -> list[dict[str, Any]]:
    if n < 1 or n > 50:
        raise HTTPException(status_code=422, detail="n must be between 1 and 50")
    enforce_user_rate_limit(_owner_id(), "deck", limit=deck_rate_limit())
    if allowances.enabled() and (owner := _owner_id()):
        n = min(n, allowances.status(owner)["swipes"]["remaining"])
        if n == 0:
            return []
    background_tasks = background_tasks or BackgroundTasks()
    active = _board_profile(board_id)
    taste = _taste(active["id"])
    share = secondhand_share(active["brief"], taste)
    # One ordered read serves the exclusion set, the count and the ranker's history.
    swipes = db.profile_swipes(active["id"])
    swiped = {swipe["item_id"] for swipe in swipes}
    swipe_count = len(swipes)
    candidates = db.deck_catalogue()
    profile_live_items = _fitting_sizes(
        db.profile_live_items(active["id"]), active["brief"]
    )
    # The live snapshot is a small per-board subset; it wins over the shared one.
    if profile_live_items:
        candidate_by_id = {item["id"]: item for item in candidates}
        candidate_by_id.update({item["id"]: item for item in profile_live_items})
        candidates = list(candidate_by_id.values())
    _schedule_vinted_refill(
        active, share, profile_live_items, swiped, background_tasks
    )
    excluded = swiped.union(exclude_ids or ())
    configured_arm = os.getenv("QUENYA_RANKER", "ab").lower()
    arm = (
        configured_arm
        if configured_arm in {"tags", "embed"}
        else db.get_or_assign_ranker_arm(
            active["id"], fallback_arm(active["id"], "ab")
        )
    )
    request_number = db.next_deck_request(active["id"])
    core = _core()
    swiped_items = db.profile_swipe_items(active["id"])
    # Optional per-swipe learning: tag keep-rate lifts from this board's swipes so far, so
    # the deck reacts before the background taste update rewrites the profile.
    live_enabled, live_weight, live_half_life = live_taste.settings()
    if allowances.enabled() and _owner_id() and "QUENYA_LIVE_TASTE" not in os.environ:
        live_enabled = True
    live_lifts = (
        live_taste.tag_lifts(swiped_items, half_life=live_half_life) if live_enabled else None
    )
    # Taste scores from the ranking pass, reused below instead of rescoring each item.
    taste_scores: dict[str, float] = {}
    tag_ranked = rank_items(
        candidates,
        active["brief"],
        taste,
        exclude_ids=excluded,
        core_profile=as_profile(core) if SHARED_CORE_ENABLED else None,
        swipe_count=swipe_count,
        taste_scores=taste_scores,
        live_lifts=live_lifts,
        live_weight=live_weight,
    )
    recent_item_ids = db.recent_deck_item_ids(active["id"]) if arm == "embed" else []
    vector_ids = list(dict.fromkeys([
        *[item["id"] for item in tag_ranked[:LOOKALIKE_VECTOR_WINDOW]],
        *recent_item_ids,
        *[item["id"] for item, _liked in swiped_items],
    ]))
    embeddings = db.item_mix_vectors(vector_ids)
    tag_ranked = drop_lookalikes(
        tag_ranked,
        swiped_items,
        {
            item_id: vectors["mix"]
            for item_id, vectors in embeddings.items()
            if vectors.get("mix") is not None
        },
        vector_window=LOOKALIKE_VECTOR_WINDOW,
    )
    tag_ranked = _fitting_sizes(tag_ranked, active["brief"])
    brief_vector = db.profile_embedding(active["id"]) if arm == "embed" else None
    history = history_query(swipes, embeddings) if arm == "embed" else None
    query = history if history is not None else brief_vector
    ranked_ids = [item["id"] for item in tag_ranked]
    nearest_vectors = (
        embeddings
        if all(
            (embeddings.get(item_id) or {}).get("mix") is not None
            for item_id in ranked_ids
        )
        else None
    )
    nearest_rows = (
        db.nearest_item_mix(
            query,
            ranked_ids,
            k=400,
            vectors=nearest_vectors,
        )
        if arm == "embed" and query is not None
        else []
    )
    for item_id, vector in nearest_rows:
        embeddings.setdefault(item_id, {})["mix"] = vector
    nearest_ids = [item_id for item_id, _vector in nearest_rows]
    sample = None
    scores = {}
    use_embed = arm == "embed" and any(
        (embeddings.get(item["id"]) or {}).get("mix") is not None
        for item in tag_ranked
    )
    if use_embed:
        sample = catalogue_sample()
        ranked, scores, _history = rank_candidates(
            tag_ranked,
            active["id"],
            taste,
            brief_vector,
            swipes,
            embeddings,
            sample,
            nearest_ids=nearest_ids,
            tag_scores=taste_scores,
        )
        seed_text = f"{active['id']}:{swipe_count}:{request_number}"
        rng = np.random.default_rng(
            int(hashlib.sha1(seed_text.encode()).hexdigest()[:16], 16)
        )
        recent_vectors = [
            (embeddings.get(item_id) or {}).get("mix")
            for item_id in recent_item_ids
        ]
        bootdiv_context = BootdivContext(
            swipes, embeddings, brief_vector, taste, sample, tag_scores=taste_scores
        )

        def selector(pool, selected):
            return choose_bootdiv(
                pool, selected, swipes, embeddings, scores, brief_vector,
                taste, sample, recent_vectors, rng, context=bootdiv_context,
            )

    else:
        ranked = tag_ranked
        selector = None
    initial_deck = make_deck(
        ranked,
        n,
        active["brief"],
        include_shoes=active["brief"].get("include_shoes", True),
        secondhand_share=share,
        selector=selector,
    )
    explored_deck = (
        initial_deck
        if use_embed
        else add_exploration(
            initial_deck, ranked, n, taste, swipes=swipe_count,
            seed=f"{active['id']}:{swipe_count}",
            brief=active["brief"],
        )
    )
    if share > 0:
        explored_deck = _ensure_live_vinted_items(
            explored_deck, ranked, profile_live_items, excluded
        )
    now = db.now_iso()
    db.record_deck_events([
        {
            "id": uuid.uuid4().hex,
            "profile_id": active["id"],
            "item_id": item["id"],
            "arm": arm,
            "policy": ("clip32_mix_bootdiv" if use_embed else "tags")
            + ("+live" if live_lifts else ""),
            "position": index,
            "score": float(
                scores[item["id"]] if item["id"] in scores
                else taste_scores[item["id"]] if item["id"] in taste_scores
                else score_item(item, taste)
            ),
            "created_at": now,
        }
        for index, item in enumerate(explored_deck, start=1)
    ])
    from app.availability import refresh_items

    # Re-check a few Vinted/retail URLs so sold listings fade out of later decks.
    Thread(
        target=refresh_items,
        args=(explored_deck,),
        kwargs={"limit": 3},
        name="availability-refresh",
        daemon=True,
    ).start()
    return [
        {**_public_item(item), "explore": bool(item.get("explore", False))}
        for item in explored_deck
    ]


@router.get("/api/admin/allowances")
def admin_allowances(_user: AdminUser):
    return allowances.summary() if allowances.enabled() else {}


@router.get("/api/allowances")
def beta_allowances():
    owner = _owner_id()
    return allowances.status(owner) if owner and allowances.enabled() else {}


@router.post("/api/swipe")
def swipe(body: SwipeRequest) -> dict[str, Any]:
    active = _board_profile(body.board_id)
    item = db.get_item_with_tags(body.item_id)
    if not item or not item.get("tags"):
        raise HTTPException(status_code=404, detail="Tagged item not found")
    owner = _owner_id()
    limited = owner and allowances.enabled()
    if limited:
        remaining = allowances.swipe(owner, active["id"], body.item_id, body.liked)
    else:
        db.insert_swipe(active["id"], body.item_id, body.liked)
    pending = db.unconsumed_swipe_count(active["id"])
    return {
        "swipes_since_update": pending,
        "update_due": (pending >= 20 and allowances.status(owner)["taste"]["remaining"] > 0)
        if limited else pending >= 10,
        **({"swipes": remaining} if limited else {}),
    }


# A board's taste update reuses a queued or running job younger than this.
_TASTE_JOB_REUSE_AGE = timedelta(minutes=10)
# A prepared outfit set is useful only while its style state remains recent.
_OUTFIT_PREFETCH_MAX_AGE = timedelta(minutes=20)
# The key changes when the brief, taste, prompt, or swipe history changes.
_OUTFIT_PREFETCH_VERSION = 2
# How long the compatibility endpoint waits, and how often it looks.
_TASTE_JOB_WAIT_S = 300.0
_TASTE_JOB_POLL_S = 0.5
# Synchronous outfit wait: first check after this long, then double up to the max.
_OUTFIT_POLL_MIN_S = 0.25
_OUTFIT_POLL_MAX_S = 2.0


def update_board_taste(board_id: str | None) -> dict[str, Any]:
    """Run one taste update for a board now. The `taste_update` job runs this."""
    active = _board_profile(board_id)
    result = _taste_update_result(active)
    current = db.latest_taste(active["id"])
    if current and current["version"] == result.get("version"):
        _schedule_outfit_prefetch(active)
    return result


def _enqueue_taste_job(board_id: str | None) -> str:
    """Queue a taste update for a board, or join the one already queued or running.

    The model call takes seconds to a minute. Running it as a job keeps it off the request
    threads, and a second request for the same board (a double tap, or the web and iPhone
    apps at once) shares the first job instead of racing it to the next version.
    """
    active = _board_profile(board_id)
    existing = jobs.find_active("taste_update", active["id"], max_age=_TASTE_JOB_REUSE_AGE)
    if existing is not None:
        return existing["id"]
    # Start it here rather than waiting for the worker: the worker runs one job at a time
    # by default, and a taste update shouldn't queue behind a catalogue fetch. The job row
    # still de-duplicates and serves polling, and the worker's stale-job sweep re-runs it
    # if this process dies mid-update.
    return _enqueue_durable_job(
        "taste_update", active["id"], {"board_id": active["id"]}, start_now=True
    )


def _job_status(job_id: str) -> dict[str, Any]:
    job = jobs.get(job_id, _owner_id())
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    result: dict[str, Any] = {"status": job["status"]}
    if job["status"] == "done":
        result["result"] = _public_outfit_result(job["result"], job_id=job_id)
    elif job["status"] == "error":
        result["error"] = job["error"]
    return result


def _public_outfit_result(result: Any, *, job_id: str | None = None) -> Any:
    if not isinstance(result, dict):
        return result
    public = {key: value for key, value in result.items() if key != "_prefetch_key"}
    if public.get("outfits"):
        # Re-read the exact selection even when a job was prepared in advance.
        refreshed = []
        last_error = None
        for look in public["outfits"]:
            if not look.get("id"):
                last_error = HTTPException(409, "Rebuild this outfit to check availability.")
                continue
            try:
                refreshed.append(_refresh_look(look["id"]))
            except HTTPException as exc:
                if exc.status_code != 409:
                    raise
                last_error = exc
        if not refreshed and last_error:
            if job_id and allowances.enabled():
                allowances.release_job(job_id)
            raise last_error
        public["dropped"] = public.get("dropped", 0) + len(public["outfits"]) - len(refreshed)
        public["outfits"] = refreshed
    return public


def _refresh_look(outfit_id: str, board_id: str | None = None) -> dict:
    outfit = db.get_outfit(outfit_id)
    if not outfit or (board_id and board_id != outfit["profile_id"]):
        raise HTTPException(404, "Outfit not found")
    board = _board_profile(outfit["profile_id"])
    items = db.get_items_with_tags(outfit["piece_ids"])
    if not items or len(items) != len(outfit["piece_ids"]):
        raise HTTPException(409, "A piece disappeared. Rebuild this outfit.")
    checked = verify_items([items[key] for key in outfit["piece_ids"]], board["brief"])
    public = {k: outfit.get(k) for k in (
        "id", "title", "mood", "why", "verdict", "reason", "request_id", "taste_version"
    )}
    bookmarked = outfit.get("bookmarked")
    public["bookmarked"] = None if bookmarked is None else bool(bookmarked)
    public["preview_available"] = look_preview.available(checked)
    public["pieces"] = [_public_item(row) for row in checked]
    public["total_gbp"] = sum(pence(item["price_gbp"]) for item in checked) / 100
    return public


@router.post("/api/taste/jobs", status_code=202)
def enqueue_taste_job(body: TasteUpdateRequest | None = None) -> dict[str, str]:
    job_id = _enqueue_taste_job(body.board_id if body else None)
    return {"job_id": job_id, "status": "queued"}


@router.get("/api/taste/jobs/{job_id}")
def get_taste_job(job_id: str) -> dict[str, Any]:
    return _job_status(job_id)


@router.post("/api/taste/update")
async def taste_update(body: TasteUpdateRequest | None = None) -> dict[str, Any]:
    """Compatibility endpoint for app builds that expect the new version in the response.

    It runs the same job as `/api/taste/jobs` and waits for it asynchronously, so no request
    thread is held for the length of the model call.
    """
    job_id = await run_in_threadpool(_enqueue_taste_job, body.board_id if body else None)
    deadline = monotonic() + _TASTE_JOB_WAIT_S
    while True:
        status = await run_in_threadpool(_job_status, job_id)
        if status["status"] == "done":
            return status["result"]
        if status["status"] == "error":
            error = status.get("error") or {}
            raise HTTPException(
                status_code=int(error.get("status_code") or 500),
                detail=error.get("detail") or "Taste update failed",
            )
        if monotonic() >= deadline:
            raise HTTPException(status_code=504, detail="Your taste is still updating")
        await asyncio.sleep(_TASTE_JOB_POLL_S)


@router.get("/api/taste")
def taste_history(board_id: str | None = None) -> dict[str, Any]:
    active = _board_profile(board_id)
    current = db.latest_taste(active["id"])
    if not current:
        raise HTTPException(status_code=404, detail="Taste profile not found")
    counts = db.signal_counts(active["id"])
    signals = db.unconsumed_signals(active["id"])
    counts["unconsumed"] = sum(len(rows) for rows in signals.values())
    counts["swipes_since_update"] = len(signals["swipes"])
    return {
        "profile_id": active["id"],
        "current": {"version": current["version"], "profile": current["profile"]},
        "history": db.get_taste_history(active["id"]),
        "counts": counts,
        "core": _core(),
    }


def _outfit_prefetch_key(
    active: dict[str, Any],
    current: dict[str, Any],
    swiped_items: list[tuple[dict[str, Any], bool]],
) -> str:
    state = {
        "version": _OUTFIT_PREFETCH_VERSION,
        "owner_id": _owner_id(),
        "profile_id": active["id"],
        "brief": active["brief"],
        "taste_version": current["version"],
        "taste_profile": current["profile"],
        "swipes": sorted((item["id"], liked) for item, liked in swiped_items),
        "stylist_model": STYLIST_MODEL,
        "stylist_prompt": hashlib.sha256(STYLIST_SYSTEM.encode()).hexdigest(),
        "shared_core": _core() if SHARED_CORE_ENABLED else None,
    }
    encoded = json.dumps(
        state, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def _schedule_outfit_prefetch(active: dict[str, Any]) -> str | None:
    if allowances.enabled():
        return None
    try:
        owner_id = _owner_id()
        if owner_id is None:
            return None
        current = db.latest_taste(active["id"])
        if not current:
            return None
        swiped_items = db.profile_swipe_items(active["id"])
        queue_key = _outfit_prefetch_key(active, current, swiped_items)
        try:
            job_id, created = jobs.enqueue_outfit_prefetch(
                owner_id,
                active["id"],
                {
                    "board_id": active["id"],
                    "count": 1,
                    "locked_ids": [],
                    "exclude_ids": [],
                },
                queue_key,
                max_age=_OUTFIT_PREFETCH_MAX_AGE,
                # Keep warmups out of the interactive request quota and reserve
                # their own budget before the job becomes visible to workers.
                before_create=lambda connection: enforce_user_rate_limit(
                    owner_id,
                    "outfit_prefetch",
                    limit=outfits_rate_limit(),
                    connection=connection,
                ),
            )
        except HTTPException as exc:
            if exc.status_code == 429:
                return None
            raise
        if not created:
            return job_id

        runner = os.getenv("QUENYA_JOB_RUNNER", "inline").strip().lower()
        if runner not in {"inline", "worker"}:
            raise ValueError("QUENYA_JOB_RUNNER must be inline or worker")
        # Start preparing immediately so it does not sit ahead of a user's request
        # in the single-concurrency worker queue. The durable row is still recoverable.
        Thread(
            target=_run_inline_job,
            args=(job_id,),
            name=f"outfit-prefetch-{job_id[:8]}",
            daemon=True,
        ).start()
        return job_id
    except Exception:
        logger.exception("Unable to schedule outfit prefetch for profile %s", active["id"])
        return None


def _current_outfit_prefetch_key(active: dict[str, Any]) -> str | None:
    current = db.latest_taste(active["id"])
    if not current:
        return None
    return _outfit_prefetch_key(
        active, current, db.profile_swipe_items(active["id"])
    )


def generate_outfits(
    body: OutfitRequest, *, prefetch_key: str | None = None
) -> dict[str, Any]:
    active = _board_profile(body.board_id)
    current = db.latest_taste(active["id"])
    profile = dict(current["profile"])
    if active["brief"].get("budget_gbp"):
        profile["price_ceiling_gbp"] = active["brief"]["budget_gbp"]
    swiped_items = db.profile_swipe_items(active["id"])
    state_key = _outfit_prefetch_key(active, current, swiped_items)
    if prefetch_key is not None and prefetch_key != state_key:
        raise HTTPException(status_code=409, detail="Outfit prefetch is stale")
    disliked_ids = {item["id"] for item, liked in swiped_items if not liked}
    liked_ids = {item["id"] for item, liked in swiped_items if liked} - disliked_ids
    keep = _disliked_lookalike_filter(swiped_items)
    locked_ids = set(body.locked_ids)
    core = _core()
    core_profile = as_profile(core) if SHARED_CORE_ENABLED else None
    with db.live_catalogue_batches() as batches:
        def eligible_batches():
            for batch in batches:
                batch = [item for item in batch if keep(item)]
                fitting = _fitting_sizes(batch, active["brief"])
                fitting_ids = {item["id"] for item in fitting}
                yield [
                    *fitting,
                    *(item for item in batch
                      if item["id"] in locked_ids and item["id"] not in fitting_ids),
                ]

        pool = build_pool_batches(
            eligible_batches(), active["brief"], profile, body.locked_ids,
            list(dict.fromkeys([*body.exclude_ids, *disliked_ids])),
            core_profile=core_profile,
            liked_ids=liked_ids,
        )
    if locked_ids.difference(item["id"] for item in pool):
        raise HTTPException(
            409, "A locked piece is unavailable or conflicts with your brief. Unlock it and retry."
        )
    missing = missing_requirements(pool, active["brief"])
    if missing:
        raise HTTPException(
            409, f"No matching {' or '.join(missing)}. Adjust your brief or try again later."
        )
    if not pool:
        raise HTTPException(status_code=409, detail="No eligible tagged items")
    brands = preferred_brand_keys(active["brief"])
    prompt_style_notes = list(style_notes(active["brief"]))
    if allowances.enabled() and active.get("owner_id"):
        feedback = db.unconsumed_outfit_rejections(active["id"])
        if feedback:
            prompt_style_notes.append(
                "Recent rejected outfits (JSON): "
                + json.dumps(feedback, ensure_ascii=False, separators=(",", ":"))
            )
    content = stylist_user_content(
        profile,
        body.count,
        body.locked_ids,
        pool,
        core_rules=(
            [item["rule"] for item in core["rules"]]
            if SHARED_CORE_ENABLED
            else None
        ),
        history=db.swipe_history(active["id"]),
        include_shoes=active["brief"].get("include_shoes", True),
        style_notes=prompt_style_notes + shopping_notes(active["brief"]),
        liked_ids=liked_ids,
        sizes=active["brief"].get("sizes"),
        preferred_ids={item["id"] for item in pool if item_brand_key(item) in brands},
    )
    request_ids: list[str | None] = []
    try:
        result, meta = call_task(
            "stylist", STYLIST_SYSTEM, STYLIST_MODEL, content, StylistOutput
        )
        request_ids.append(meta.request_id)
        validated, errors = validate_outfits(
            [item.model_dump() for item in result.outfits],
            pool,
            body.count,
            body.locked_ids,
            float(profile["price_ceiling_gbp"]),
            brief=active["brief"],
            include_shoes=active["brief"].get("include_shoes", True),
        )
        if errors:
            repair = [
                {"role": "user", "content": content},
                {"role": "assistant", "content": result.model_dump_json()},
                {
                    "role": "user",
                    "content": (
                        f"These outfits broke rules: {errors}. "
                        f"Return {body.count} corrected outfits."
                    ),
                },
            ]
            result, repair_meta = call_task(
                "stylist", STYLIST_SYSTEM, STYLIST_MODEL, repair, StylistOutput
            )
            request_ids.append(repair_meta.request_id)
            validated, errors = validate_outfits(
                [item.model_dump() for item in result.outfits],
                pool,
                body.count,
                body.locked_ids,
                float(profile["price_ceiling_gbp"]),
                brief=active["brief"],
                include_shoes=active["brief"].get("include_shoes", True),
            )
        if not validated:
            raise HTTPException(
                status_code=502,
                detail={"error": "No valid outfits after repair", "request_ids": request_ids},
            )
    except TaskError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "error": str(exc),
                "request_ids": [*request_ids, *exc.request_ids],
            },
        ) from exc
    if prefetch_key is not None:
        current_active = _board_profile(active["id"])
        if _current_outfit_prefetch_key(current_active) != prefetch_key:
            raise HTTPException(status_code=409, detail="Outfit prefetch is stale")
    saved = []
    pieces_by_id = {item["id"]: item for item in pool}
    for outfit in validated:
        outfit["piece_ids"] = [
            item["id"]
            for item in order_outfit_pieces(
                [pieces_by_id[item_id] for item_id in outfit["piece_ids"]]
            )
        ]
        if allowances.enabled() and active.get("owner_id"):
            stock_items = [pieces_by_id[key] for key in outfit["piece_ids"]]
            if os.getenv("QUENYA_STOCK_HOSTS"):
                stored_items = db.get_items_with_tags(outfit["piece_ids"])
                if len(stored_items) != len(outfit["piece_ids"]):
                    raise HTTPException(409, "A piece disappeared. Rebuild this outfit.")
                stock_items = [stored_items[key] for key in outfit["piece_ids"]]
            checked = verify_items(stock_items, active["brief"])
            pieces_by_id.update({item["id"]: item for item in checked})
            outfit["total_gbp"] = sum(pence(item["price_gbp"]) for item in checked) / 100
        outfit_id = db.save_outfit(
            active["id"], current["version"], outfit, outfit["piece_ids"],
            outfit["total_gbp"], request_ids[-1]
        )
        saved.append(
            {
                "id": outfit_id,
                "preview_available": look_preview.available(
                    [pieces_by_id[key] for key in outfit["piece_ids"]]
                ),
                "title": outfit["title"],
                "mood": outfit["mood"],
                "why": outfit["why"],
                "pieces": [
                    _public_item(pieces_by_id[item_id])
                    for item_id in outfit["piece_ids"]
                    if item_id in pieces_by_id
                ],
                "total_gbp": outfit["total_gbp"],
                "verdict": None,
                "reason": None,
                "request_id": request_ids[-1],
                "taste_version": current["version"],
            }
        )
    result = {
        "outfits": saved,
        "taste_version": current["version"],
        "dropped": max(
            0, body.count - len(validated), len(result.outfits) - len(validated)
        ),
        "request_ids": request_ids,
    }
    if prefetch_key is not None:
        result["_prefetch_key"] = state_key
    return result


def _enqueue_outfit_job(body: OutfitRequest) -> str:
    active = _board_profile(body.board_id)
    if allowances.enabled() and _owner_id():
        if body.count != 1:
            raise HTTPException(422, "Build one outfit at a time.")
        payload = body.model_dump(exclude_none=True) | {"board_id": active["id"]}
        return _enqueue_durable_job("outfits", active["id"], payload)
    if (
        body.count == 1
        and not body.locked_ids
        and not body.exclude_ids
        and _owner_id() is not None
    ):
        queue_key = _current_outfit_prefetch_key(active)
        if queue_key:
            prefetched_job_id = jobs.claim_outfit_prefetch(
                _owner_id(),
                active["id"],
                queue_key,
                max_age=_OUTFIT_PREFETCH_MAX_AGE,
            )
            if prefetched_job_id:
                return prefetched_job_id
    payload = body.model_dump() | {"board_id": active["id"]}
    return _enqueue_durable_job("outfits", active["id"], payload)


@router.post("/api/outfits/jobs", status_code=202)
def enqueue_outfit_job(body: OutfitRequest) -> dict[str, str]:
    enforce_user_rate_limit(_owner_id(), "outfits", limit=outfits_rate_limit())
    job_id = _enqueue_outfit_job(body)
    return {"job_id": job_id, "status": "queued"}


@router.get("/api/outfits/jobs/{job_id}")
def get_outfit_job(job_id: str) -> dict[str, Any]:
    return _job_status(job_id)


@router.post("/api/outfits", response_model=None)
def outfits(body: OutfitRequest) -> dict[str, Any] | JSONResponse:
    enforce_user_rate_limit(_owner_id(), "outfits", limit=outfits_rate_limit())
    job_id = _enqueue_outfit_job(body)
    owner_id = _owner_id()
    wait_s = max(0.0, float(os.getenv("QUENYA_OUTFIT_SYNC_WAIT_S", "100")))
    # Start tight (prefetched jobs usually finish in well under a second) and
    # back off, so a fast job is returned without a fixed 1s delay while a slow
    # one does not hammer the database ~100 times inside one request.
    interval = _OUTFIT_POLL_MIN_S
    deadline = monotonic() + wait_s
    while True:
        job = jobs.get(job_id, owner_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")
        if job["status"] == "done":
            return _public_outfit_result(job["result"], job_id=job_id)
        if job["status"] == "error":
            error = job["error"] or {}
            raise HTTPException(
                status_code=error.get("status_code", 500),
                detail=error.get("detail", "Outfit generation failed"),
            )
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        sleep(min(interval, remaining))
        interval = min(interval * 2, _OUTFIT_POLL_MAX_S)
    return JSONResponse(
        status_code=504,
        content={"error": "Outfits are still being made", "job_id": job_id},
    )


def _interleave_base_candidates(
    candidates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    subtype_order = ("tee", "shirt", "polo", "other")
    groups = {subtype: [] for subtype in subtype_order}
    for item in candidates:
        groups[base_layer_subtype(item)].append(item)
    interleaved = []
    for index in range(max((len(group) for group in groups.values()), default=0)):
        interleaved.extend(
            groups[subtype][index]
            for subtype in subtype_order
            if index < len(groups[subtype])
        )
    return interleaved


@router.get("/api/outfits/history")
def outfit_history(board_id: str, offset: int = Query(0, ge=0)):
    board = _board_profile(board_id)
    # Only show jobs delivered to the user, never speculative warmups.
    with db.db_connection() as conn:
        rows = conn.execute(
            """SELECT payload_json, result_json FROM jobs
               WHERE owner_id=? AND profile_id=? AND kind='outfits' AND status='done'
               ORDER BY created_at DESC, id DESC LIMIT 21 OFFSET ?""",
            (_owner_id(), board["id"], offset),
        ).fetchall()
        ids = []
        for row in rows[:20]:
            metadata = json.loads(row["payload_json"]).get("_prefetch")
            if metadata and not metadata.get("claimed"):
                continue
            result = json.loads(row["result_json"] or "{}")
            ids.extend(look["id"] for look in result.get("outfits", []))
        saved = {}
        if ids:
            placeholders = ",".join("?" for _ in ids)
            for record in conn.execute(
                f"SELECT * FROM outfits WHERE profile_id=? AND id IN ({placeholders})",
                (board["id"], *ids),
            ).fetchall():
                look = dict(record)
                look["piece_ids"] = json.loads(look.pop("piece_ids_json"))
                saved[look["id"]] = look
    piece_ids = {key for look in saved.values() for key in look["piece_ids"]}
    pieces = db.get_items_with_tags(list(piece_ids))
    complete_ids = [
        key
        for key in ids
        if key in saved and all(item_id in pieces for item_id in saved[key]["piece_ids"])
    ]
    return {
        "outfits": [_public_outfit(saved[key], pieces) for key in complete_ids],
        "next_offset": offset + 20 if len(rows) > 20 else None,
    }


@router.post("/api/outfits/{outfit_id}/preview")
def preview_look(outfit_id: str, board_id: str, piece_ids: list[str]):
    owner = _owner_id()
    board = _board_profile(board_id)
    outfit = db.get_outfit(outfit_id)
    if not owner or not outfit or outfit["profile_id"] != board["id"]:
        raise HTTPException(404, "Outfit not found")
    if sorted(piece_ids) != sorted(outfit["piece_ids"]):
        raise HTTPException(409, "Your outfit changed. Refresh it before previewing.")
    items = db.get_items_with_tags(piece_ids)
    if len(items) != len(piece_ids):
        raise HTTPException(409, "A piece is unavailable.")
    return look_preview.render(owner, [items[key] for key in outfit["piece_ids"]])


@router.get("/api/outfits/{outfit_id}")
def refresh_look(outfit_id: str, board_id: str | None = None):
    return _refresh_look(outfit_id, board_id)


@router.post("/api/outfits/{outfit_id}/swap")
def swap(outfit_id: str, body: SwapRequest) -> dict[str, Any]:
    active = _board_profile(body.board_id)
    outfit = db.get_outfit(outfit_id)
    if not outfit or outfit["profile_id"] != active["id"]:
        raise HTTPException(status_code=404, detail="Outfit not found")
    swiped_items = db.profile_swipe_items(active["id"])
    disliked_ids = {item["id"] for item, liked in swiped_items if not liked}
    keep = _disliked_lookalike_filter(swiped_items)
    pieces_by_id = db.get_items_with_tags(list(outfit["piece_ids"]))
    existing = [pieces_by_id.get(item_id) for item_id in outfit["piece_ids"]]
    replaced = next((item for item in existing if item and item["id"] == body.item_id), None)
    if not replaced:
        raise HTTPException(status_code=400, detail="Item is not in this outfit")
    slot = tags_for(replaced).get("slot")
    role = layer_role(replaced)
    current = _taste(active["id"])
    core = _core()
    core_profile = as_profile(core) if SHARED_CORE_ENABLED else None
    excluded_ids = {*body.exclude_ids, *disliked_ids}
    include_shoes = active["brief"].get("include_shoes", True)
    before = set(
        outfit_errors([piece for piece in existing if piece], include_shoes)
    )
    other_pieces = [
        item for item in existing if item and item["id"] != body.item_id
    ]
    def valid_candidate(item):
        if (
            tags_for(item).get("slot") != slot
            or layer_role(item) != role
            or not is_outfit_eligible(item)
            or item["id"] in outfit["piece_ids"]
        ):
            return False
        cost = sum(pence(x["price_gbp"]) for x in other_pieces) + pence(item["price_gbp"])
        if cost > pence(active["brief"].get("budget_gbp") or current["price_ceiling_gbp"]):
            return False
        candidate_errors = set(
            outfit_errors([*other_pieces, item], include_shoes)
        )
        return not (
            "two jackets or coats" in candidate_errors
            or "more than two jackets or coats" in candidate_errors
            or candidate_errors - before
        )

    candidates = []
    # Bound remote stock checks while keeping alternatives for stale listings.
    attempts = 5
    retain = len(set(body.exclude_ids)) + attempts
    price_cap = item_price_ceiling(active["brief"], current)
    with db.live_catalogue_batches(slot=slot, max_price_gbp=price_cap) as batches:
        for batch in batches:
            items = _fitting_sizes([item for item in batch if keep(item)], active["brief"])
            ranked = rank_items(
                [*candidates, *items], active["brief"], current, core_profile=core_profile,
            )
            candidates = []
            counts = {}
            for item in ranked:
                if item["id"] in disliked_ids or not valid_candidate(item):
                    continue
                subtype = base_layer_subtype(item) if role == "base" else "all"
                if counts.get(subtype, 0) < retain:
                    candidates.append(item)
                    counts[subtype] = counts.get(subtype, 0) + 1
    if role == "base":
        candidates = _interleave_base_candidates(candidates)
    candidates = [item for item in candidates if item["id"] not in excluded_ids][:attempts]
    if not candidates:
        raise HTTPException(status_code=409, detail="No eligible same-slot replacement")
    kept_ids = [key for key in outfit["piece_ids"] if key != body.item_id]
    reloaded = db.get_items_with_tags(kept_ids + [item["id"] for item in candidates])
    if any(key not in reloaded for key in kept_ids):
        raise HTTPException(409, "A piece disappeared. Rebuild this outfit.")
    brief = active["brief"]
    kept = verify_items([reloaded[key] for key in kept_ids], brief)
    subtotal = sum(pence(x["price_gbp"]) for x in kept)
    for candidate in candidates:
        replacement = reloaded.get(candidate["id"])
        if replacement is None:
            continue
        try:
            piece = verify_items([replacement], brief)[0]
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            continue
        total_pence = subtotal + pence(piece["price_gbp"])
        if total_pence <= pence(brief.get("budget_gbp") or current["price_ceiling_gbp"]):
            break
    else:
        raise HTTPException(409, "No available replacement within your budget")
    checked = [*kept, piece]
    total = total_pence / 100
    ids = [piece["id"] if key == body.item_id else key for key in outfit["piece_ids"]]
    pieces_by_id = {item["id"]: item for item in checked}
    ordered_ids = [
        item["id"]
        for item in order_outfit_pieces(
            [pieces_by_id[item_id] for item_id in ids if item_id in pieces_by_id]
        )
    ]
    ordered_ids.extend(item_id for item_id in ids if item_id not in pieces_by_id)
    db.update_outfit_pieces(outfit_id, ordered_ids, total)
    updated = db.get_outfit(outfit_id)
    result = _public_outfit(updated)
    result["pieces"] = [_public_item(pieces_by_id[key]) for key in ordered_ids]
    return result


@router.put("/api/outfits/{outfit_id}/bookmark")
def bookmark(outfit_id: str, board_id: str, saved: bool):
    active = _board_profile(board_id)
    with db.db_connection() as conn:
        updated = conn.execute(
            """UPDATE outfits SET bookmarked=?,
               verdict=CASE WHEN ?=1 AND verdict IS NULL THEN 'like' ELSE verdict END
               WHERE id=? AND profile_id=? RETURNING id""",
            (int(saved), int(saved), outfit_id, active["id"]),
        ).fetchone()
        if not updated:
            raise HTTPException(status_code=404, detail="Outfit not found")
    return {"bookmarked": saved}


@router.post("/api/outfits/{outfit_id}/verdict")
def verdict(outfit_id: str, body: VerdictRequest) -> dict[str, Any]:
    active = _board_profile(body.board_id)
    outfit = db.get_outfit(outfit_id)
    if not outfit or outfit["profile_id"] != active["id"]:
        raise HTTPException(status_code=404, detail="Outfit not found")
    db.update_outfit_verdict(outfit_id, body.verdict, body.reason)
    if body.verdict == "reject" and body.reason:
        db.add_correction(
            active["id"], "outfit", outfit_id, {}, {"verdict": body.verdict},
            body.reason, outfit.get("request_id")
        )
    if allowances.enabled() and _owner_id():
        # Save feedback immediately. Fold it into the next scheduled refresh.
        return {"outfit": _public_outfit(db.get_outfit(outfit_id)), "taste": None}
    try:
        version, profile, meta, _ = update_taste(active)
    except ValueError:
        return {"outfit": _public_outfit(db.get_outfit(outfit_id)), "taste": None}
    except TaskError as exc:
        raise _http_task_error(exc) from exc
    _schedule_outfit_prefetch(active)
    return {
        "outfit": _public_outfit(db.get_outfit(outfit_id)),
        "taste": {
            "version": version,
            "profile": profile,
            "changes": profile["changes"],
            "request_id": meta.request_id,
        },
    }


@router.post("/api/checkout")
def checkout(body: CheckoutRequest) -> dict[str, Any]:
    from app.orders import preview

    return preview(body, _board_profile(body.board_id))


@router.get("/api/brands")
def list_brands(q: str = "", limit: int = 40) -> dict[str, list[str]]:
    """Catalogue brands for preferred-brand typeahead (auth required)."""
    if len(q) > 64:
        raise HTTPException(status_code=422, detail="q too long")
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 100")
    return {"brands": db.catalogue_brands(query=q or None, limit=limit)}


@router.get("/api/search")
def keyword_search(q: str, slot: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    enforce_user_rate_limit(_owner_id(), "search", limit=search_rate_limit())
    active = _user_profile()
    current = _taste(active["id"])
    needle = q.strip().lower()
    if not needle:
        return []
    if len(q) > 200:
        raise HTTPException(status_code=422, detail="q too long")
    if slot is not None and len(slot) > 64:
        raise HTTPException(status_code=422, detail="slot too long")
    core = _core()
    core_profile = as_profile(core) if SHARED_CORE_ENABLED else None
    ranked = []
    count = max(1, min(limit, 100))
    with db.live_catalogue_batches(slot=slot, search=needle) as batches:
        for batch in batches:
            ranked = rank_items(
                [*ranked, *batch], active["brief"], current, core_profile=core_profile,
            )[:count]
    return [_public_item(item) for item in ranked]


@router.post("/api/uploads")
async def upload_inspiration(file: Annotated[UploadFile, File()]) -> dict[str, Any]:
    data = await _read_bounded_upload(file)
    active = _user_profile()
    try:
        with Image.open(io.BytesIO(data)) as original:
            image = ImageOps.exif_transpose(original).convert("RGB")
            image.thumbnail((512, 512), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=80)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid image") from exc
    image_bytes = buffer.getvalue()
    path = images.save_upload(uuid.uuid4().hex, image_bytes)
    image_url = (
        "data:image/jpeg;base64,"
        + base64.b64encode(image_bytes).decode("ascii")
    )
    request_ids = []
    try:
        read, meta = call_task(
            "reader", READER_SYSTEM, READER_MODEL,
            [{"type": "text", "text": "Read this fashion inspiration image."},
             {"type": "image_url", "image_url": {"url": image_url}}],
            InspirationRead,
        )
        request_ids.append(meta.request_id)
        read_data = read.model_dump()
        aesthetics = ", ".join(read_data.get("aesthetics") or [])
        garments = ", ".join(
            f"{item.get('slot', '')} {item.get('category', '')}".strip()
            for item in read_data.get("garments") or []
        )
        input_text = (
            f"\"{read_data['one_line']}\" | aesthetics: {aesthetics} | "
            f"garments: {garments}"
        )
        route_output, selected, route_meta, _content = _route_input(
            "photo", input_text
        )
        request_ids.append(route_meta.request_id)
    except TaskError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "error": str(exc),
                "request_ids": [*request_ids, *exc.request_ids],
            },
        ) from exc
    destination = active["id"] if (
        (selected and selected["id"] == active["id"])
        or (not selected and route_output.confidence < 0.6)
    ) else None
    upload_id = db.add_upload(
        destination, path, read_data, meta.request_id, _owner_id()
    )
    route_id = db.create_route(
        "user",
        "photo",
        input_text,
        route_output.model_dump() | {
            "read": read_data,
            "active_brief": active["brief"],
            "upload_id": upload_id,
            "reader_request_id": meta.request_id,
            "_routed": "existing" if destination else "new",
        },
        route_meta.request_id,
        selected["id"] if selected else None, _owner_id(),
    )
    taste_result = None
    if destination:
        try:
            version, profile, taste_meta, _ = update_taste(db.get_profile(destination))
            request_ids.append(taste_meta.request_id)
            taste_result = {
                "version": version,
                "profile": profile,
                "changes": profile["changes"],
                "request_id": taste_meta.request_id,
            }
        except TaskError as exc:
            raise HTTPException(
                status_code=502,
                detail={
                    "error": str(exc),
                    "request_ids": [*request_ids, *exc.request_ids],
                },
            ) from exc
    return {
        "upload_id": upload_id,
        "read": read_data,
        "pending": destination is None,
        "route": _route_response(
            route_id, "existing" if destination else "pending",
            route_output, route_meta.request_id,
        ),
        "taste": taste_result,
        "request_ids": request_ids,
    }


@router.post("/api/uploads/{upload_id}/assign")
def assign_upload(upload_id: str, body: UploadAssignRequest) -> dict[str, Any]:
    upload = db.get_upload(upload_id, _owner_id())
    if not upload:
        raise HTTPException(status_code=404, detail="Upload not found")
    route = db.route_for_upload(upload_id, owner_id=_owner_id())
    active = _user_profile()
    if body.board_id:
        target = next(
            (board for board in _user_boards() if board["id"] == body.board_id),
            None,
        )
        if not target:
            raise HTTPException(status_code=404, detail="Board not found")
    else:
        brief = dict(active["brief"])
        brief["text"] = upload["read"].get("one_line", brief["text"])
        target = _new_board(
            brief,
            body.label or (route["output"].get("label") if route else "Your style"),
            route["output"].get("context", "other") if route else "other",
        )
    db.assign_upload(upload_id, target["id"], _owner_id())
    db.activate_profile(target["id"], owner_id=_owner_id())
    try:
        version, profile, meta, _ = update_taste(db.get_profile(target["id"]))
    except TaskError as exc:
        raise _http_task_error(exc) from exc
    router_board_id = (
        route.get("chosen_board_id") or route["output"].get("board_id")
        if route else None
    )
    if route and (
        router_board_id != target["id"]
        and not (router_board_id is None and body.board_id is None)
    ):
            db.correct_route(
                route["id"],
                {
                    "board_id": target["id"],
                    "context": route["output"].get("context", target["context"]),
                    "label": body.label or target["label"],
                },
                owner_id=_owner_id(),
            )
    board = next(item for item in _user_boards() if item["id"] == target["id"])
    return {
        "upload_id": upload_id,
        "pending": False,
        "board": _board_summary(board),
        "taste": {
            "version": version,
            "profile": profile,
            "changes": profile["changes"],
            "request_id": meta.request_id,
        },
    }


@router.post("/api/search/live")
def live_search(body: LiveSearchRequest) -> dict[str, Any]:
    enforce_user_rate_limit(_owner_id(), "search", limit=search_rate_limit())
    active = _user_profile()
    gender = _gender_code(active["brief"]["gender"])
    try:
        route_output, selected, route_meta, _content = _route_input(
            "search", body.q
        )
    except TaskError as exc:
        raise _http_task_error(exc) from exc
    context = selected["context"] if selected else route_output.context
    route_id = db.create_route(
        "user",
        "search",
        body.q,
        route_output.model_dump() | {"_routed": "existing" if selected else "new"},
        route_meta.request_id,
        selected["id"] if selected else None, _owner_id(),
    )
    domains = CONTEXT_SOURCES.get(context, CONTEXT_SOURCES["other"])
    cached_urls = db.source_urls()
    items: list[dict[str, Any]] = []
    if "vinted" in domains:
        items.extend(vinted.search(body.q, gender, per_page=10))
    if context in SPORT_CONTEXTS:
        sport_items, sport_report = sport.search_context(
            [body.q], context, gender, cached_urls=cached_urls
        )
        items.extend(sport_items)
        retail_items = (
            retail.search(
                body.q, 10, gender, include_domains=["asos.com"],
                cached_urls=cached_urls,
            )
            if "asos.com" in domains else []
        )
    else:
        sport_report = {}
        retail_items = retail.search(
            body.q,
            2,
            gender,
            include_domains=[
                domain for domain in domains
                if domain in retail.RETAIL_DOMAINS and domain not in catalog.CATALOG
            ],
            cached_urls=cached_urls,
        )
        per_piece = float(active["brief"].get("budget_gbp") or 0) / (
            1 if active["brief"].get("looking_for") == "pieces" else 4
        )
        catalog_report = []
        tavily_left = 4
        for domain in domains:
            if domain not in catalog.CATALOG:
                continue
            tier = SHOP_TIERS.get(domain)
            if tier == "luxury" and per_piece < 150:
                continue
            if tier == "premium" and per_piece < 40:
                continue
            catalog_items, report = catalog.crawl(
                domain, gender, 4, cached_urls, tavily_left,
                pieces=active["brief"].get("pieces") or [],
            )
            retail_items.extend(catalog_items)
            tavily_left = max(0, tavily_left - report.get("tavily_urls_used", 0))
            catalog_report.append(report)
    items.extend(retail_items)
    for item in items:
        item["query"] = f"live:search:{active['id']}"
    db.insert_items(items)
    urls = list(dict.fromkeys(item["source_url"] for item in items if item.get("source_url")))
    tag_job_id = None
    runner = os.getenv("QUENYA_JOB_RUNNER", "inline").strip().lower()
    if urls:
        if runner == "worker":
            # Serverless-safe path: tag in the durable worker and return hits now.
            tag_job_id = _enqueue_durable_job(
                "live_tag",
                active["id"],
                {"source_urls": urls},
            )
        else:
            # Local/inline keeps tagging in-process so responses stay tagged.
            _tag_pending_live(active["id"], source_urls=urls)
    item_ids = [row["id"] for row in items]
    items_by_id = db.get_items_with_tags(item_ids)
    results = [
        item
        for item_id in item_ids
        if (item := items_by_id.get(item_id)) and not item.get("tag_error")
    ]
    sized = _fitting_sizes(
        [item for item in results if item.get("tags")],
        active["brief"],
    )
    if runner == "worker":
        # Include untagged hits so the UI is not empty while tagging catches up.
        sized_ids = {item["id"] for item in sized}
        for item in results:
            if item["id"] not in sized_ids and not item.get("tags"):
                sized.append(item)
    return {
        "items": [_public_item(item) for item in sized],
        "job_id": tag_job_id,
        "retail": "fetched" if retail_items else "skipped",
        "route": _route_response(
            route_id,
            "selected" if selected else "new",
            route_output,
            route_meta.request_id,
        ),
        "sport_report": sport_report,
        "catalog_report": catalog_report if context not in SPORT_CONTEXTS else [],
    }


def _wipe_owner_data(owner_id: str | None) -> None:
    with db.db_connection() as connection:
        if owner_id is not None:
            connection.execute("DELETE FROM test_orders WHERE owner_id=?", (owner_id,))
            profiles = "(SELECT id FROM profiles WHERE kind='user' AND owner_id=?)"
            connection.execute(
                "DELETE FROM featured_outfits WHERE outfit_id IN "
                f"(SELECT id FROM outfits WHERE profile_id IN {profiles})", (owner_id,)
            )
            connection.execute(
                f"DELETE FROM fetch_jobs WHERE profile_id IN {profiles}", (owner_id,)
            )
            connection.execute(
                "DELETE FROM jobs WHERE owner_id=?",
                (owner_id,),
            )
            connection.execute(
                "DELETE FROM routes WHERE profile_kind='user' AND owner_id=?", (owner_id,)
            )
            connection.execute(
                f"DELETE FROM uploads WHERE owner_id=? OR profile_id IN {profiles}",
                (owner_id, owner_id),
            )
            connection.execute(
                f"DELETE FROM swipes WHERE profile_id IN {profiles}", (owner_id,)
            )
            for table in (
                "taste_versions",
                "outfits",
                "corrections",
                "uploads",
                "deck_events",
                "profile_embeddings",
            ):
                connection.execute(
                    f"DELETE FROM {table} WHERE profile_id IN {profiles}", (owner_id,)
                )
            connection.execute(
                "DELETE FROM profiles WHERE kind='user' AND owner_id=?", (owner_id,)
            )
            return
        connection.execute("DELETE FROM featured_outfits")
        connection.execute("DELETE FROM fetch_jobs")
        connection.execute("DELETE FROM jobs")
        connection.execute("DELETE FROM routes WHERE profile_kind='user'")
        connection.execute(
            "DELETE FROM uploads WHERE profile_id IS NULL OR profile_id IN "
            "(SELECT id FROM profiles WHERE kind='user')"
        )
        connection.execute(
            "DELETE FROM swipes WHERE profile_id IN (SELECT id FROM profiles WHERE kind='user')"
        )
        for table in (
            "taste_versions",
            "outfits",
            "corrections",
            "uploads",
            "deck_events",
            "profile_embeddings",
        ):
            connection.execute(
                f"DELETE FROM {table} "
                "WHERE profile_id IN (SELECT id FROM profiles WHERE kind='user')"
            )
        connection.execute("DELETE FROM profiles WHERE kind='user'")


@router.post("/api/reset")
def reset() -> dict[str, Any]:
    _wipe_owner_data(_owner_id())
    return {"ok": True}


@router.post("/api/account/delete")
def delete_account() -> dict[str, Any]:
    from app.accounts import revoke_user

    owner_id = _owner_id()
    if not owner_id:
        raise HTTPException(status_code=401, detail="Sign in with your invite link")
    from app.member import delete_identity
    delete_identity(owner_id)
    _wipe_owner_data(owner_id)
    revoke_user(owner_id)
    return {"ok": True}
