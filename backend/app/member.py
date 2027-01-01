"""Cognito authorization-code exchange and private, owner-scoped fit data."""
import io
import json
import os
import re
import uuid
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, Response
from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app import accounts, db
from app.security import enforce_user_rate_limit

router = APIRouter()
CALLBACK = "quenya://auth/callback"
PRIVATE = {"Cache-Control": "private, no-store"}
Slot = Literal["front", "side"]
MAX_BYTES = 3 * 1024 * 1024


def config():
    domain = os.getenv("QUENYA_COGNITO_DOMAIN", "")
    client = os.getenv("QUENYA_COGNITO_CLIENT_ID", "")
    pool = os.getenv("QUENYA_COGNITO_POOL_ID", "")
    if not (re.fullmatch(r"[a-z0-9-]+\.auth\.[a-z0-9-]+\.amazoncognito\.com", domain)
            and re.fullmatch(r"[a-z0-9-]+_[a-zA-Z0-9]+", pool) and client
            and os.getenv("QUENYA_COGNITO_CLIENT_SECRET")):
        return None
    return {"domain": domain, "client_id": client, "pool": pool,
            "open_signup": os.getenv("QUENYA_OPEN_SIGNUP") == "1"}


@router.get("/api/auth/options")
def options(response: Response):
    response.headers.update(PRIVATE)
    return config() or {}


class Exchange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=2048)
    sign_in_only: bool = False
    verifier: str = Field(pattern=r"^[A-Za-z0-9._~-]{43,128}$")


def identity(body: Exchange, request: Request):
    cfg = config()
    if not cfg:
        raise HTTPException(503, "Sign-in is not configured.")
    enforce_user_rate_limit("ip:" + accounts._client_ip(request), "social", limit=15)
    base = "https://" + cfg["domain"] + "/oauth2/"
    try:
        with httpx.Client(timeout=10, follow_redirects=False) as client:
            tokens = client.post(
                base + "token",
                auth=(cfg["client_id"], os.environ["QUENYA_COGNITO_CLIENT_SECRET"]),
                data={"grant_type": "authorization_code", "code": body.code,
                      "redirect_uri": CALLBACK, "code_verifier": body.verifier},
            )
            if tokens.status_code == 400:
                raise HTTPException(400, "Sign-in expired. Please start again.")
            token = tokens.raise_for_status().json()["access_token"]
            info = client.get(base + "userInfo", headers={
                "Authorization": "Bearer " + token
            }).raise_for_status().json()
            subject = str(uuid.UUID(info["sub"]))
    except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError):
        raise HTTPException(502, "Couldn’t verify this account. Try again.") from None
    return cfg, subject


@router.post("/api/auth/exchange")
def exchange(body: Exchange, request: Request, response: Response):
    if accounts.is_browser(request.headers.get("user-agent")):
        raise HTTPException(403, accounts.APP_ONLY_DETAIL)
    cfg, subject = identity(body, request)
    response.headers.update(PRIVATE)
    with db.db_connection() as conn:
        row = conn.execute(
            "SELECT u.* FROM users u JOIN member_identities m ON m.owner_id=u.id "
            "WHERE m.pool=? AND m.subject=?",
            (cfg["pool"], subject),
        ).fetchone()
        if not row:
            if not cfg["open_signup"]:
                raise HTTPException(403, "Use your invite first, then connect sign-in in Profile.")
            if body.sign_in_only:
                raise HTTPException(
                    403, "No Quenya account is linked. Sign up or use your invite first."
                )
            owner = uuid.uuid4().hex
            inserted = conn.execute(
                "INSERT INTO member_identities (owner_id,pool,subject) VALUES (?,?,?) "
                "ON CONFLICT DO NOTHING", (owner, cfg["pool"], subject)
            )
            if inserted.rowcount:
                conn.execute(
                    "INSERT INTO users (id,name,role,created_at) VALUES (?,?,'tester',?)",
                    (owner, "Member " + owner[:8], db.now_iso()),
                )
            row = conn.execute(
                "SELECT u.* FROM users u JOIN member_identities m ON m.owner_id=u.id "
                "WHERE m.pool=? AND m.subject=?", (cfg["pool"], subject),
            ).fetchone()
        if not row or row["revoked_at"] or row["role"] != "tester":
            raise HTTPException(403, "Account unavailable.")
        user = accounts._public(dict(row))
    return {"token": accounts._new_session(user["id"]), "user": user}


@router.post("/api/account/connect")
def connect(body: Exchange, request: Request, user: accounts.CurrentUser):
    if user["role"] != "tester":
        raise HTTPException(403, "Only member accounts can connect sign-in.")
    cfg, subject = identity(body, request)
    with db.db_connection() as conn:
        require_active_owner(conn, user["id"])
        # Insert the mapping first. Its unique constraints arbitrate concurrent claims.
        result = conn.execute(
            "INSERT INTO member_identities (owner_id,pool,subject) VALUES (?,?,?) "
            "ON CONFLICT DO NOTHING", (user["id"], cfg["pool"], subject)
        )
        if not result.rowcount:
            raise HTTPException(409, "This account already has a sign-in connection.")
        conn.execute("UPDATE users SET invite_hash=NULL WHERE id=?", (user["id"],))
        bearer = request.headers["authorization"].removeprefix("Bearer ").strip()
        conn.execute("UPDATE auth_sessions SET revoked_at=? WHERE user_id=? AND token_hash<>?",
                     (db.now_iso(), user["id"], accounts._hash(bearer)))
    return {"ok": True}


def require_active_owner(conn, owner):
    # Serialize private writes against revocation, including slow photo conversions.
    lock = " FOR UPDATE" if hasattr(conn, "acquire_advisory_xact_lock") else ""
    if not lock:
        conn.execute("BEGIN IMMEDIATE")
    if not conn.execute("SELECT id FROM users WHERE id=? AND revoked_at IS NULL" + lock,
                        (owner,)).fetchone():
        raise HTTPException(403, "Account unavailable.")


class Fit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(default="", max_length=50, pattern=r"^[^\x00-\x1f]*$")
    height: int | None = Field(default=None, ge=80, le=250, strict=True)
    chest: int | None = Field(default=None, ge=40, le=220, strict=True)
    hips: int | None = Field(default=None, ge=40, le=240, strict=True)
    inseam: int | None = Field(default=None, ge=30, le=130, strict=True)
    tops: str = Field(default="", pattern=r"^[a-zA-Z0-9 /.-]{0,8}$")
    waist: str = Field(default="", pattern=r"^[a-zA-Z0-9 /.-]{0,8}$")
    shoes: str = Field(default="", pattern=r"^[a-zA-Z0-9 /.-]{0,8}$")


@router.get("/api/account/fit")
def fit(user: accounts.CurrentUser, response: Response):
    response.headers.update(PRIVATE)
    with db.db_connection() as conn:
        owner = (user["id"],)
        row = conn.execute("SELECT details FROM member_fit WHERE owner_id=?", owner).fetchone()
        photos = conn.execute("SELECT slot FROM member_photos WHERE owner_id=?", owner).fetchall()
        linked = conn.execute("SELECT 1 FROM member_identities WHERE owner_id=?", owner).fetchone()
    return {"profile_saved": row is not None,
            "details": Fit.model_validate_json(row["details"]) if row else Fit(),
            "photos": [p["slot"] for p in photos], "connected": bool(linked)}


@router.put("/api/account/fit")
def save_fit(body: Fit, user: accounts.CurrentUser, response: Response):
    response.headers.update(PRIVATE)
    with db.db_connection() as conn:
        require_active_owner(conn, user["id"])
        conn.execute("INSERT INTO member_fit (owner_id,details) VALUES (?,?) "
                     "ON CONFLICT(owner_id) DO UPDATE SET details=excluded.details",
                     (user["id"], body.model_dump_json()))
    return body


def clean_photo(data: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG"]) as source:
            if source.width * source.height > 12_000_000 or min(source.size) < 100:
                raise ValueError
            photo = ImageOps.exif_transpose(source).convert("RGB")
            photo.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            output = io.BytesIO()
            photo.save(output, "JPEG", quality=88)
            return output.getvalue()
    except (OSError, ValueError, Image.DecompressionBombError, SyntaxError):
        raise HTTPException(422, "Choose a valid photo.") from None


def store_photo(owner, slot, data):
    jpeg = clean_photo(data)
    with db.db_connection() as conn:
        require_active_owner(conn, owner)
        conn.execute("INSERT INTO member_photos (owner_id,slot,photo) VALUES (?,?,?) "
                     "ON CONFLICT(owner_id,slot) DO UPDATE SET photo=excluded.photo",
                     (owner, slot, jpeg))


@router.put("/api/account/photos/{slot}")
async def upload(slot: Slot, request: Request, user: accounts.CurrentUser):
    if request.headers.get("content-type") != "image/jpeg":
        raise HTTPException(415, "JPEG required.")
    await run_in_threadpool(enforce_user_rate_limit, user["id"], "member-photo", limit=12)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "Photo too large.")
        data.extend(chunk)
    await run_in_threadpool(store_photo, user["id"], slot, bytes(data))
    return {"ok": True}


@router.get("/api/account/photos/{slot}")
def photo(slot: Slot, user: accounts.CurrentUser):
    with db.db_connection() as conn:
        row = conn.execute("SELECT photo FROM member_photos WHERE owner_id=? AND slot=?",
                           (user["id"], slot)).fetchone()
    if not row:
        raise HTTPException(404, "Photo unavailable.")
    return Response(bytes(row["photo"]), media_type="image/jpeg", headers=PRIVATE)


@router.delete("/api/account/photos/{slot}")
def remove_photo(slot: Slot, user: accounts.CurrentUser):
    with db.db_connection() as conn:
        conn.execute("DELETE FROM member_photos WHERE owner_id=? AND slot=?", (user["id"], slot))
    return {"ok": True}


def delete_identity(owner: str) -> None:
    with db.db_connection() as conn:
        row = conn.execute("SELECT pool,subject FROM member_identities WHERE owner_id=?",
                           (owner,)).fetchone()
    if not row:
        return
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError

    try:
        pool = row["pool"]
        client = boto3.client("cognito-idp", region_name=pool.split("_")[0])
        users = client.list_users(UserPoolId=pool, Filter=f'sub = "{row["subject"]}"')["Users"]
        for account in users:
            client.admin_delete_user(UserPoolId=pool, Username=account["Username"])
    except (BotoCoreError, ClientError):
        raise HTTPException(503, "Couldn’t delete sign-in. Please retry.") from None
    with db.db_connection() as conn:
        conn.execute("DELETE FROM member_identities WHERE owner_id=?", (owner,))


@router.get("/api/account/wardrobe")
def wardrobe(section: Literal["saved", "owned", "outfits"], user: accounts.CurrentUser,
             response: Response, offset: int = Query(0, ge=0)):
    from app.phase2_api import _public_item, _public_outfit

    response.headers.update(PRIVATE)
    owner = user["id"]
    size = 12 if section == "outfits" else 30
    items, owned, looks = [], [], []
    with db.db_connection() as conn:
        if section == "outfits":
            rows = conn.execute(
                """SELECT o.* FROM outfits o JOIN profiles p ON p.id=o.profile_id
                   WHERE p.owner_id=? AND p.kind='user'
                     AND (o.bookmarked=1 OR (o.bookmarked IS NULL AND o.verdict='like'))
                   ORDER BY o.created_at DESC,o.id DESC LIMIT ? OFFSET ?""",
                (owner, size + 1, offset)
            ).fetchall()
            for row in rows[:size]:
                look = dict(row)
                look["piece_ids"] = json.loads(look.pop("piece_ids_json"))
                looks.append(look)
        else:
            if section == "owned":
                rows = conn.execute(
                    """SELECT i.*, w.item_id AS owned_item_id
                       FROM wardrobe_owned w LEFT JOIN items i ON i.id=w.item_id
                       WHERE w.owner_id=?
                       ORDER BY w.created_at DESC,w.item_id DESC LIMIT ? OFFSET ?""",
                    (owner, size + 1, offset)
                ).fetchall()
            else:
                rows = conn.execute(
                    """SELECT i.*, w.item_id AS owned_item_id FROM (
                           SELECT s.item_id, MAX(s.created_at) AS kept_at
                           FROM swipes s JOIN profiles p ON p.id=s.profile_id
                           WHERE p.owner_id=? AND p.kind='user' AND s.liked=1
                             AND s.hidden=0 GROUP BY s.item_id
                       ) k JOIN items i ON i.id=k.item_id
                       LEFT JOIN wardrobe_owned w ON w.item_id=k.item_id AND w.owner_id=?
                       ORDER BY k.kept_at DESC,i.id DESC LIMIT ? OFFSET ?""",
                    (owner, owner, size + 1, offset)
                ).fetchall()
            for row in rows[:size]:
                item = dict(row)
                owned_item_id = item.pop("owned_item_id")
                if owned_item_id:
                    owned.append(owned_item_id)
                if item.get("id") is None:
                    continue
                items.append(_public_item(item))
    pieces = db.get_items_with_tags(list({i for look in looks for i in look["piece_ids"]}))
    return {"items": items, "owned_ids": owned,
            "outfits": [_public_outfit(look, pieces) for look in looks],
            "next_offset": offset + size if len(rows) > size else None}


class SavedPiece(BaseModel):
    item_id: str = Field(min_length=1, max_length=512)
    # A board is required to correct an accidental pass. Removing a saved
    # piece changes its visibility across styles without changing ownership.
    restore_pass_from: str | None = Field(default=None, min_length=1, max_length=512)


@router.put("/api/account/saved-piece")
def change_saved_piece(body: SavedPiece, user: accounts.CurrentUser):
    with db.db_connection() as conn:
        require_active_owner(conn, user["id"])
        if body.restore_pass_from is not None:
            row = conn.execute(
                """UPDATE swipes SET liked=1, hidden=0, consumed_version=NULL
                   WHERE id=(SELECT s.id FROM swipes s JOIN profiles p ON p.id=s.profile_id
                       WHERE p.owner_id=? AND p.kind='user' AND s.profile_id=? AND s.item_id=?
                       ORDER BY s.created_at DESC, s.id DESC LIMIT 1)
                   AND liked=0 RETURNING id""",
                (user["id"], body.restore_pass_from, body.item_id),
            ).fetchone()
            if not row:
                raise HTTPException(404, "This pass is no longer available.")
        else:
            conn.execute(
                """UPDATE swipes SET hidden=1 WHERE item_id=? AND liked=1 AND profile_id IN
                   (SELECT id FROM profiles WHERE owner_id=? AND kind='user')""",
                (body.item_id, user["id"]),
            )
    return {"ok": True}


class Ownership(BaseModel):
    item_id: str = Field(min_length=1, max_length=512)
    owned: bool = Field(strict=True)


@router.put("/api/account/wardrobe")
def set_owned(body: Ownership, user: accounts.CurrentUser):
    owner = user["id"]
    with db.db_connection() as conn:
        require_active_owner(conn, owner)
        if body.owned:
            if not conn.execute(
                """SELECT 1 FROM swipes s JOIN profiles p ON p.id=s.profile_id
                   JOIN items i ON i.id=s.item_id WHERE p.owner_id=? AND p.kind='user'
                   AND s.liked=1 AND s.item_id=? LIMIT 1""", (owner, body.item_id)
            ).fetchone():
                raise HTTPException(404, "Saved piece unavailable.")
            conn.execute(
                "INSERT INTO wardrobe_owned (owner_id,item_id,created_at) VALUES (?,?,?) "
                "ON CONFLICT DO NOTHING", (owner, body.item_id, db.now_iso())
            )
        else:
            conn.execute("DELETE FROM wardrobe_owned WHERE owner_id=? AND item_id=?",
                         (owner, body.item_id))
    return {"ok": True}


class Suggestion(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    item_id: str = Field(min_length=1, max_length=512)
    note: str = Field(min_length=1, max_length=300)


@router.post("/api/account/listing-suggestions")
def suggest(body: Suggestion, user: accounts.CurrentUser):
    enforce_user_rate_limit(user["id"], "listing-suggestions", limit=15)
    with db.db_connection() as conn:
        require_active_owner(conn, user["id"])
        if not conn.execute("SELECT id FROM items WHERE id=?", (body.item_id,)).fetchone():
            raise HTTPException(404, "Listing no longer available.")
        # A revised note gets a fresh ID, so an old review cannot dismiss it.
        conn.execute(
            """INSERT INTO listing_suggestions (id,owner_id,item_id,note,created_at)
               VALUES (?,?,?,?,?) ON CONFLICT(owner_id,item_id) DO UPDATE SET
               id=excluded.id, note=excluded.note, created_at=excluded.created_at""",
            (uuid.uuid4().hex, user["id"], body.item_id, body.note, db.now_iso()),
        )
    return {"ok": True}


@router.get("/api/admin/listing-suggestions")
def suggestions(user: accounts.AdminUser, response: Response):
    response.headers.update(PRIVATE)
    with db.db_connection() as conn:
        rows = conn.execute(
            """SELECT s.id,s.note,s.item_id,s.created_at,i.title,i.source_url
               FROM listing_suggestions s LEFT JOIN items i ON i.id=s.item_id
               ORDER BY s.created_at,s.id LIMIT 50"""
        ).fetchall()
    return [dict(row) for row in rows]


@router.post("/api/admin/listing-suggestions/{suggestion_id}/close")
def close_suggestion(suggestion_id: str, user: accounts.AdminUser):
    with db.db_connection() as conn:
        conn.execute("DELETE FROM listing_suggestions WHERE id=?", (suggestion_id,))
    return {"ok": True}
