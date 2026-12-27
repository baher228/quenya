"""Account-wide London calendar allowances. Jobs reserve a slot until terminal."""

import hashlib
import json
import os
import uuid
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app import db, jobs

LONDON = ZoneInfo("Europe/London")
DEFAULTS = {"swipes": 40, "outfits": 3, "previews": 1, "taste": 2}


def enabled():
    return os.getenv("QUENYA_BETA_LIMITS", "1") == "1"


def window(kind, now):
    day = now.astimezone(LONDON).date()
    length = 1 if kind in ("swipes", "taste") else 7
    if length == 7:
        day -= timedelta(days=day.weekday())
    reset = datetime.combine(day + timedelta(days=length), time.min, LONDON)
    return day.isoformat(), reset.astimezone(UTC).isoformat()


def lock(conn, owner):
    if hasattr(conn, "acquire_advisory_xact_lock"):
        digest = hashlib.sha256(f"beta:{owner}".encode()).digest()
        conn.acquire_advisory_xact_lock(int.from_bytes(digest[:8], "big", signed=True))
    else:
        conn.execute("BEGIN IMMEDIATE")


def capacity(kind):
    return max(0, int(os.getenv(f"QUENYA_BETA_{kind.upper()}", DEFAULTS[kind])))


def balance(conn, owner, kind, now):
    start, reset = window(kind, now)
    limit = capacity(kind)
    used = conn.execute(
        """SELECT COUNT(*) AS n FROM beta_usage u
           LEFT JOIN jobs j ON u.job_id=j.id
           WHERE u.owner_id=? AND u.kind=? AND u.period=?
           AND (j.status IS NULL OR j.status <> 'error')
           AND (u.kind <> 'previews' OR u.image IS NOT NULL OR u.created_at>?)""",
        (owner, kind, start, (now - timedelta(minutes=5)).isoformat()),
    ).fetchone()["n"]
    return {"remaining": max(0, limit - used), "limit": limit, "resets_at": reset}


def status(owner):
    now = datetime.now(UTC)
    with db.db_connection() as conn:
        result = {kind: balance(conn, owner, kind, now) for kind in DEFAULTS}
        result["cached_previews"] = [
            json.loads(row["action_key"])
            for row in conn.execute(
                """SELECT action_key FROM beta_usage
                   WHERE owner_id=? AND kind='previews' AND image IS NOT NULL""",
                (owner,),
            ).fetchall()
        ]
        return result


def reserve(conn, owner, kind, key, job_id=None):
    """Call under owner lock. No network work inside the transaction."""
    now = datetime.now(UTC)
    period, _ = window(kind, now)
    info = balance(conn, owner, kind, now)
    if not info["remaining"]:
        raise HTTPException(
            429,
            {
                "code": "allowance_exhausted",
                "kind": kind,
                "error": f"No {kind} left this {'day' if kind in ('swipes', 'taste') else 'week'}.",
                **info,
            },
        )
    conn.execute(
        """INSERT INTO beta_usage(owner_id,kind,period,action_key,job_id,created_at)
           VALUES(?,?,?,?,?,?)""",
        (owner, kind, period, key, job_id, now.isoformat()),
    )


def swipe(owner, board, item, liked):
    key = hashlib.sha256(f"{board}:{item}".encode()).hexdigest()
    with db.db_connection() as conn:
        lock(conn, owner)
        if not conn.execute(
            "SELECT 1 FROM beta_usage WHERE owner_id=? AND kind='swipes' "
            "AND period=? AND action_key=?",
            (owner, window("swipes", datetime.now(UTC))[0], key),
        ).fetchone():
            reserve(conn, owner, "swipes", key)
            db.write_swipe(conn, board, item, liked)
        return balance(conn, owner, "swipes", datetime.now(UTC))


def build(owner, board, payload, action, kind="outfits"):
    with db.db_connection() as conn:
        lock(conn, owner)
        row = conn.execute(
            """SELECT j.id, j.profile_id FROM beta_usage u JOIN jobs j ON u.job_id=j.id
               WHERE u.owner_id=? AND u.kind=? AND u.action_key=?""",
            (owner, kind, action),
        ).fetchone()
        if row:
            if row["profile_id"] != board:
                raise HTTPException(409, "Build belongs to another style.")
            return row["id"], False
        job_id = uuid.uuid4().hex
        reserve(conn, owner, kind, action, job_id)
        jobs.write_job(
            conn, job_id, "taste_update" if kind == "taste" else "outfits", owner, board, payload
        )
        return job_id, True


def release_job(job_id, kind="outfits"):
    with db.db_connection() as conn:
        conn.execute(
            "DELETE FROM beta_usage WHERE job_id=? AND kind=?",
            (job_id, kind),
        )


def preview(owner, pieces, render):
    key = json.dumps(sorted(pieces), separators=(",", ":"))
    now = datetime.now(UTC)
    with db.db_connection() as conn:
        lock(conn, owner)
        conn.execute(
            """DELETE FROM beta_usage WHERE owner_id=? AND kind='previews'
                       AND image IS NULL AND created_at<=?""",
            (owner, (now - timedelta(minutes=5)).isoformat()),
        )
        row = conn.execute(
            """SELECT image FROM beta_usage WHERE owner_id=? AND kind='previews'
               AND action_key=? ORDER BY created_at DESC LIMIT 1""",
            (owner, key),
        ).fetchone()
        if row:
            if row["image"] is None:
                raise HTTPException(409, "This preview is already being made.")
            return bytes(row["image"])
        reserve(conn, owner, "previews", key)
    try:
        image = render()
    except Exception:
        with db.db_connection() as conn:
            conn.execute(
                """DELETE FROM beta_usage WHERE owner_id=? AND kind='previews'
                            AND action_key=? AND image IS NULL""",
                (owner, key),
            )
        raise
    with db.db_connection() as conn:
        conn.execute(
            """UPDATE beta_usage SET image=? WHERE owner_id=? AND kind='previews'
                        AND action_key=? AND image IS NULL""",
            (image, owner, key),
        )
    return image


def summary():
    """Only send aggregate activity to the staff dashboard."""
    now = datetime.now(UTC)
    totals = {}
    with db.db_connection() as conn:
        for kind in ("swipes", "outfits", "previews"):
            rows = conn.execute(
                """SELECT COUNT(*) AS n FROM beta_usage b
                   JOIN users u ON b.owner_id=u.id
                   LEFT JOIN jobs j ON b.job_id=j.id
                   WHERE u.role='tester' AND u.revoked_at IS NULL
                     AND b.period=? AND b.kind=?
                     AND (b.job_id IS NULL OR j.status='done')
                     AND (b.kind <> 'previews' OR b.image IS NOT NULL)
                   GROUP BY b.owner_id""",
                (window(kind, now)[0], kind),
            ).fetchall()
            limit = capacity(kind)
            totals[kind] = {
                "limit": limit,
                "active": len(rows),
                "used": sum(r["n"] for r in rows),
                "at_limit": sum(r["n"] >= limit for r in rows),
            }
    return totals
