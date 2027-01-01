"""Private beta only. Local order snapshots, no payment or merchant clients."""

import json
import os
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, HttpUrl, field_validator

from app import db
from app.accounts import AdminUser, CurrentUser
from app.inventory import pence, verify_items
from app.schemas import CheckoutRequest, StrictModel


def enabled():
    if os.getenv("QUENYA_TEST_ORDERS", "1") != "1":
        raise HTTPException(503, "Test orders are paused")


router = APIRouter(dependencies=[Depends(enabled)])


class QuoteLine(StrictModel):
    item_id: str
    price_pence: int = Field(gt=0, strict=True)
    size: str


class Confirm(CheckoutRequest):
    confirmation_id: uuid.UUID
    lines: list[QuoteLine] = Field(min_length=1, max_length=24)


class Offer(StrictModel):
    source: str | None = Field(default=None, min_length=1, max_length=80, pattern=r"\S")
    condition: str | None = Field(default=None, min_length=1, max_length=80, pattern=r"\S")
    image_url: HttpUrl | None = None
    source_url: HttpUrl | None = None

    @field_validator("source_url", "image_url")
    @classmethod
    def https_only(cls, value):
        if value and (value.scheme != "https" or value.username or value.password):
            raise ValueError("Use a public HTTPS URL without credentials")
        return value

    title: str = Field(min_length=1, max_length=120, pattern=r"\S")
    size: str = Field(min_length=1, max_length=48, pattern=r"\S")
    price_pence: int = Field(gt=0, le=1_000_000, strict=True)


class Action(StrictModel):
    version: int = Field(gt=0, strict=True)
    line_id: str
    action: Literal[
        "secure",
        "unavailable",
        "offer",
        "dispatch",
        "deliver",
        "receive",
        "refund",
        "accept",
        "return",
    ]
    replacement: Offer | None = None


def preview(body: CheckoutRequest, board: dict) -> dict:
    outfit = db.get_outfit(body.outfit_id)
    if not outfit or outfit["profile_id"] != board["id"]:
        raise HTTPException(404, "Outfit not found")
    ids = outfit["piece_ids"]
    if not ids or len(ids) != len(set(ids)):
        raise HTTPException(409, "Refresh the outfit before checkout")
    existing = None
    if board.get("owner_id") and not isinstance(body, Confirm):
        with db.db_connection() as conn:
            existing = _previous(conn, board["owner_id"], body.outfit_id, set(ids))
        if existing and body.repeat_of != existing["id"]:
            return {
                "existing_order": existing,
                "order_ref": existing["id"],
                "outfit_id": body.outfit_id,
                "total_gbp": existing["total_pence"] / 100,
                "simulated": True,
                "lines": [],
            }
    raw = db.get_items_with_tags(ids)
    if len(raw) != len(ids):
        raise HTTPException(409, "A piece is missing. Refresh the outfit.")
    checked = verify_items([dict(raw[key], id=key) for key in ids], board["brief"])
    lines = [
        {
            "item_id": row["id"],
            "title": row["title"],
            "source": row["source"],
            "source_url": row["source_url"],
            "size": row["size"],
            "size_confirmed": row["size_confirmed"],
            "price_gbp": row["price_gbp"],
        }
        for row in checked
    ]
    return {
        "existing_order": existing,
        "order_ref": "DEMO-PREVIEW",
        "outfit_id": body.outfit_id,
        "total_gbp": sum(pence(line["price_gbp"]) for line in lines) / 100,
        "simulated": True,
        "lines": lines,
    }


def _public(order):
    # Keep the actor ID for internal audits without disclosing it to other accounts.
    return {
        **order,
        "history": [
            {k: v for k, v in event.items() if k != "actor_id"} for event in order["history"]
        ],
    }


def _previous(conn, owner: str, outfit_id: str, item_ids: set[str]):
    # Also recognise legacy receipts. Their immutable request holds the original
    # selection even after an operator has replaced or refunded an item.
    outfit_field = (
        "request_json::jsonb ->> 'outfit_id'"
        if isinstance(conn, db._PostgresConnection)
        else "json_extract(request_json, '$.outfit_id')"
    )
    rows = conn.execute(
        f"""SELECT request_json, data FROM test_orders
            WHERE owner_id=? AND {outfit_field}=?
            ORDER BY created_at DESC, id DESC""",
        (owner, outfit_id),
    )
    for row in rows:
        original = json.loads(row["request_json"])
        if original["outfit_id"] == outfit_id and {
            line["item_id"] for line in original["lines"]
        } == item_ids:
            return _public(json.loads(row["data"]))
    return None


def _stored(conn, owner: str, confirmation: str, request: str):
    row = conn.execute(
        "SELECT request_json, data FROM test_orders WHERE owner_id=? AND confirmation_id=?",
        (owner, confirmation),
    ).fetchone()
    if row:
        if row["request_json"] != request:
            raise HTTPException(409, "Confirmation already used for another selection")
        return _public(json.loads(row["data"]))


@router.post("/api/test-orders")
def confirm(body: Confirm, user: CurrentUser):
    from app.phase2_api import _board_profile

    owner = user["id"]
    key = str(body.confirmation_id)
    request = body.model_dump_json(exclude={"repeat_of"} if body.repeat_of is None else set())
    with db.db_connection() as conn:
        saved = _stored(conn, owner, key, request)
    if saved:
        return saved
    board = _board_profile(body.board_id)
    quote = preview(body, board)
    lines = []
    for item in quote["lines"]:
        if not item["size_confirmed"]:
            raise HTTPException(409, "Confirm all sizes before placing a test order")
        lines.append(
            {k: item[k] for k in ("item_id", "title", "size", "source")}
            | {"price_pence": pence(item["price_gbp"]), "status": "pending"}
        )
    if [line.model_dump() for line in body.lines] != [
        {k: line[k] for k in ("item_id", "size", "price_pence")} for line in lines
    ]:
        raise HTTPException(409, "The outfit changed. Review it again before confirming.")
    now = db.now_iso()
    quote_total = sum(line["price_pence"] for line in lines)
    order = {
        "id": "TEST-" + uuid.uuid4().hex,
        "version": 1,
        "created_at": now,
        "simulated": True,
        "total_pence": quote_total,
        "lines": lines,
        "history": [
            {
                "at": now,
                "message": "Test order confirmed",
                "actor_id": owner,
                "actor": "tester",
                "total_pence": quote_total,
            }
        ],
    }
    with db.db_connection() as conn:
        # Two devices can send different confirmation IDs for one selection.
        # Serialize only the final check and insert, never the inventory probe.
        if isinstance(conn, db._PostgresConnection):
            conn.execute("SELECT id FROM outfits WHERE id=? FOR UPDATE", (body.outfit_id,))
        else:
            conn.execute("BEGIN IMMEDIATE")
        saved = _stored(conn, owner, key, request)
        if saved:
            return saved
        prior = _previous(conn, owner, body.outfit_id, {line.item_id for line in body.lines})
        if (prior["id"] if prior else None) != body.repeat_of:
            raise HTTPException(
                409,
                "Order history changed. Review the existing order before repeating.",
            )
        conn.execute(
            """INSERT INTO test_orders
               (id, owner_id, confirmation_id, request_json, created_at, version, data)
               VALUES (?,?,?,?,?,1,?) ON CONFLICT(owner_id, confirmation_id) DO NOTHING""",
            (order["id"], owner, key, request, now, json.dumps(order)),
        )
        return _stored(conn, owner, key, request)


@router.get("/api/test-orders")
def mine(user: CurrentUser):
    with db.db_connection() as conn:
        rows = conn.execute(
            "SELECT data FROM test_orders WHERE owner_id=? ORDER BY created_at DESC",
            (user["id"],),
        ).fetchall()
    return {"orders": [_public(json.loads(row["data"])) for row in rows]}


@router.get("/api/admin/test-orders")
def queue(_user: AdminUser):
    with db.db_connection() as conn:
        rows = conn.execute("SELECT data FROM test_orders ORDER BY created_at DESC").fetchall()
    return {"orders": [_public(json.loads(row["data"])) for row in rows]}


# Every transition belongs to one actor. The immutable item_id identifies the
# original order line even when the tester approves a replacement.
STAFF = {
    "secure": ({"pending"}, "secured"),
    "unavailable": ({"pending", "secured", "offered"}, "unavailable"),
    "offer": ({"unavailable"}, "offered"),
    "dispatch": ({"secured"}, "dispatched"),
    "deliver": ({"dispatched"}, "delivered"),
    "receive": ({"return_requested"}, "returned"),
    "refund": ({"returned"}, "refunded"),
}
TESTER = {
    "accept": ({"offered"}, "pending"),
    "refund": ({"offered", "unavailable"}, "refunded"),
    "return": ({"delivered"}, "return_requested"),
}


def _transition(order: dict, body: Action, staff: bool) -> None:
    step = (STAFF if staff else TESTER).get(body.action)
    if not step:
        raise HTTPException(403, "This action is not available")
    line = next((x for x in order["lines"] if x["item_id"] == body.line_id), None)
    if not line or line["status"] not in step[0] or order["version"] != body.version:
        raise HTTPException(409, "Order changed. Refresh before continuing.")
    if (body.action == "offer") != (body.replacement is not None):
        raise HTTPException(422, "A replacement is required only for an offer")
    event = {
        "at": db.now_iso(),
        "line_id": body.line_id,
        "action": body.action,
        "actor": "staff" if staff else "tester",
    }
    if body.replacement:
        line["replacement"] = body.replacement.model_dump(mode="json", exclude_none=True)
        event["replacement"] = line["replacement"]
    elif body.action == "accept":
        original = line["title"]
        offer = line.pop("replacement")
        line.update(offer)
        line["source"] = offer.get("source", "Simulated replacement")
    elif body.action in {"refund", "unavailable"}:
        line.pop("replacement", None)
    elif body.action == "dispatch":
        line["parcel"] = "DEMO-" + uuid.uuid4().hex[:12]
    line["status"] = step[1]
    order["version"] += 1
    order["total_pence"] = sum(
        x["price_pence"] for x in order["lines"] if x["status"] != "refunded"
    )
    event["message"] = f"{line['title']} · {line['status'].replace('_', ' ')}"
    if body.action == "accept":
        event["message"] = f"Accepted {line['title']} in place of {original}"
    event["total_pence"] = order["total_pence"]
    order["history"].append(event)


def _change(order_id: str, body: Action, user: dict, *, staff=False):
    with db.db_connection() as conn:
        row = conn.execute(
            "SELECT data, owner_id FROM test_orders WHERE id=?", (order_id,)
        ).fetchone()
    if not row or (not staff and row["owner_id"] != user["id"]):
        raise HTTPException(404, "Test order not found")
    order = json.loads(row["data"])
    _transition(order, body, staff)
    order["history"][-1]["actor_id"] = user["id"]
    with db.db_connection() as conn:
        changed = conn.execute(
            "UPDATE test_orders SET version=?, data=? WHERE id=? AND version=?",
            (order["version"], json.dumps(order), order_id, body.version),
        )
        if changed.rowcount != 1:
            raise HTTPException(409, "Order changed. Refresh before continuing.")
    return _public(order)


@router.post("/api/admin/test-orders/{order_id}/actions")
def process(order_id: str, body: Action, user: AdminUser):
    return _change(order_id, body, user, staff=True)


@router.post("/api/test-orders/{order_id}/actions")
def respond(order_id: str, body: Action, user: CurrentUser):
    return _change(order_id, body, user)
