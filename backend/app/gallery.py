"""Editorial review of tester likes. Only approved product details are public."""
import json
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import Field

from app import db
from app.accounts import AdminUser
from app.schemas import StrictModel

router = APIRouter()
_QUERY = """
SELECT o.id, o.piece_ids_json, f.caption, f.published_at
FROM outfits o JOIN profiles p ON p.id=o.profile_id
JOIN users u ON u.id=p.owner_id
LEFT JOIN featured_outfits f ON f.outfit_id=o.id AND f.selection=o.piece_ids_json
WHERE o.verdict='like' AND COALESCE(o.bookmarked,1)=1 AND u.role='tester'
  AND u.revoked_at IS NULL AND p.kind='user'
"""


def _pieces(ids, items):
    pieces = []
    for key in ids:
        row = items.get(key)
        if not row:
            return []
        url = row["image_url"]
        try:
            target = urlsplit(url)
            if target.scheme != "https" or not target.hostname or target.username is not None:
                return []
        except ValueError:
            return []
        pieces.append({"title": row["title"], "brand": row["brand"], "src": url})
    return pieces


def _list(rows, staff=False):
    selections = [json.loads(row["piece_ids_json"]) for row in rows]
    items = db.get_items_with_tags(list({key for ids in selections for key in ids}))
    result = []
    for row, ids in zip(rows, selections, strict=True):
        pieces = _pieces(ids, items)
        look = {"name": row["caption"], "pieces": pieces}
        if staff:
            look.update(id=row["id"], selection=ids)
        if pieces or staff:
            result.append(look)
    return result


@router.get("/api/featured-outfits")
def featured(response: Response):
    response.headers["Cache-Control"] = "no-store"
    looks = []
    offset = 0
    while len(looks) < 24:
        with db.db_connection() as conn:
            rows = conn.execute(
                _QUERY + " AND f.caption IS NOT NULL "
                "ORDER BY f.published_at DESC, o.id LIMIT 24 OFFSET ?",
                (offset,),
            ).fetchall()
        looks.extend(_list(rows))
        if len(rows) < 24:
            break
        offset += len(rows)
    return {"looks": looks[:24]}


@router.get("/api/admin/liked-outfits")
def liked(user: AdminUser, response: Response, offset: int = Query(0, ge=0)):
    response.headers["Cache-Control"] = "no-store"
    with db.db_connection() as conn:
        rows = conn.execute(
            _QUERY + " ORDER BY o.created_at DESC, o.id LIMIT 21 OFFSET ?", (offset,)
        ).fetchall()
    return {"looks": _list(rows[:20], staff=True), "more": len(rows) > 20}


class Decision(StrictModel):
    selection: list[str]
    caption: str | None = Field(max_length=64)


@router.post("/api/admin/liked-outfits/{outfit_id}")
def decide(outfit_id: str, body: Decision, user: AdminUser):
    with db.db_connection() as conn:
        row = conn.execute(_QUERY + " AND o.id=?", (outfit_id,)).fetchone()
        if not row or json.loads(row["piece_ids_json"]) != body.selection:
            raise HTTPException(409, "The look changed. Refresh to review it again.")
        if body.caption is None:
            conn.execute("DELETE FROM featured_outfits WHERE outfit_id=?", (outfit_id,))
        else:
            title = body.caption.strip()
            if not title or not _pieces(body.selection, db.get_items_with_tags(body.selection)):
                raise HTTPException(422, "A title and all product images are required.")
            conn.execute(
                """INSERT INTO featured_outfits(outfit_id, selection, caption, published_at)
                   VALUES(?,?,?,?) ON CONFLICT(outfit_id) DO UPDATE SET
                   selection=excluded.selection, caption=excluded.caption,
                   published_at=excluded.published_at""",
                (outfit_id, row["piece_ids_json"], title, db.now_iso()),
            )
    return {"ok": True}
