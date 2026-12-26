import hashlib
import json
import logging
import os
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from threading import Lock, Thread
from typing import Any

import sentry_sdk
from fastapi import HTTPException

from app import db

logger = logging.getLogger(__name__)
_SQLITE_CLAIM_LOCK = Lock()
# A job whose worker stopped heartbeating is re-queued after this long. Keep it
# above the slowest real job (outfit builds run several model calls); raise
# QUENYA_JOB_STALE_S if job latency grows, because requeueing a live job runs
# it twice. Lease fencing (_lease_clause) keeps that from corrupting results.
_STALE_AFTER = timedelta(seconds=int(os.getenv("QUENYA_JOB_STALE_S") or "300"))
_MAX_ATTEMPTS = 2
_TIMEOUT_ERROR = {"status_code": 504, "detail": "Outfit job timed out"}


def _is_postgres(connection: Any) -> bool:
    return hasattr(connection, "acquire_advisory_xact_lock")


def _decode_job(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    job = dict(row)
    for field in ("payload", "result", "error"):
        value = job.pop(f"{field}_json", None)
        job[field] = json.loads(value) if value is not None else None
    return job


def enqueue(
    kind: str,
    owner_id: str | None,
    profile_id: str | None,
    payload: dict[str, Any],
) -> str:
    db.init_db()
    job_id = uuid.uuid4().hex
    with db.db_connection() as connection:
        write_job(connection, job_id, kind, owner_id, profile_id, payload)
    return job_id


def write_job(connection, job_id, kind, owner_id, profile_id, payload):
    connection.execute(
        """INSERT INTO jobs
           (id, kind, owner_id, profile_id, status, payload_json, created_at)
           VALUES (?, ?, ?, ?, 'queued', ?, ?)""",
        (
            job_id,
            kind,
            owner_id,
            profile_id,
            json.dumps(payload, ensure_ascii=False),
            db.now_iso(),
        ),
    )


def _profile_lock_key(profile_id: str) -> int:
    digest = hashlib.sha256(f"outfit-prefetch:{profile_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _lock_profile_jobs(connection: Any, profile_id: str) -> None:
    if _is_postgres(connection):
        connection.acquire_advisory_xact_lock(_profile_lock_key(profile_id))
    else:
        connection.execute("BEGIN IMMEDIATE")


def _owner_clause(owner_id: str | None) -> tuple[str, tuple[str, ...]]:
    if owner_id is None:
        return "owner_id IS NULL", ()
    return "owner_id=?", (owner_id,)


def enqueue_outfit_prefetch(
    owner_id: str,
    profile_id: str,
    payload: dict[str, Any],
    queue_key: str,
    *,
    max_age: timedelta,
    before_create: Callable[[Any], None] | None = None,
) -> tuple[str, bool]:
    """Queue one unclaimed set; run `before_create` only when inserting a new job."""
    db.init_db()
    owner_clause, owner_params = _owner_clause(owner_id)
    with db.db_connection() as connection:
        _lock_profile_jobs(connection, profile_id)
        row_lock = " FOR UPDATE" if _is_postgres(connection) else ""
        rows = connection.execute(
            f"""SELECT * FROM jobs
                WHERE kind='outfits' AND profile_id=? AND {owner_clause}
                  AND status IN ('queued', 'running', 'done')
                ORDER BY created_at DESC{row_lock}""",
            (profile_id, *owner_params),
        ).fetchall()
        now = datetime.now(UTC)
        for row in rows:
            existing = _decode_job(row)
            if existing is None:
                continue
            metadata = (existing.get("payload") or {}).get("_prefetch")
            if not metadata:
                if existing["status"] in {"queued", "running"}:
                    created = _parse_timestamp(existing.get("created_at"))
                    if created is not None and now - created <= max_age:
                        return existing["id"], False
                continue
            if metadata.get("claimed"):
                continue
            if existing["status"] == "running":
                # Let the active build finish, then its runner refreshes stale state.
                return existing["id"], False
            created = _parse_timestamp(existing.get("created_at"))
            is_fresh = created is not None and now - created <= max_age
            if (
                metadata.get("queue_key") == queue_key
                and is_fresh
                and existing["status"] in {"queued", "running", "done"}
            ):
                return existing["id"], False
            if existing["status"] in {"queued", "done"}:
                connection.execute(
                    "UPDATE jobs SET status='stale' WHERE id=? AND status=?",
                    (existing["id"], existing["status"]),
                )

        if before_create is not None:
            before_create(connection)

        job_id = uuid.uuid4().hex
        queued_payload = {
            **payload,
            "_prefetch": {"queue_key": queue_key, "claimed": False},
        }
        connection.execute(
            """INSERT INTO jobs
               (id, kind, owner_id, profile_id, status, payload_json, created_at)
               VALUES (?, 'outfits', ?, ?, 'queued', ?, ?)""",
            (
                job_id,
                owner_id,
                profile_id,
                json.dumps(queued_payload, ensure_ascii=False),
                db.now_iso(),
            ),
        )
    return job_id, True


def _prefetch_result_is_available(connection: Any, result: dict[str, Any]) -> bool:
    outfits = result.get("outfits")
    if not isinstance(outfits, list) or not outfits:
        return False

    item_ids: set[str] = set()
    for outfit in outfits:
        pieces = outfit.get("pieces") if isinstance(outfit, dict) else None
        if not isinstance(pieces, list) or not pieces:
            return False
        for piece in pieces:
            item_id = piece.get("id") if isinstance(piece, dict) else None
            if not item_id:
                return False
            item_ids.add(item_id)

    placeholders = ",".join("?" for _ in item_ids)
    rows = connection.execute(
        f"SELECT id, availability FROM items WHERE id IN ({placeholders})",
        tuple(item_ids),
    ).fetchall()
    if len(rows) != len(item_ids):
        return False

    unavailable_markers = ("soldout", "outofstock", "discontinued")
    return all(
        not any(
            marker in str(row["availability"] or "").lower()
            for marker in unavailable_markers
        )
        for row in rows
    )


def claim_outfit_prefetch(
    owner_id: str,
    profile_id: str,
    queue_key: str,
    *,
    max_age: timedelta,
) -> str | None:
    """Claim a matching prepared outfit job once for its owning style."""
    db.init_db()
    owner_clause, owner_params = _owner_clause(owner_id)
    with db.db_connection() as connection:
        _lock_profile_jobs(connection, profile_id)
        row_lock = " FOR UPDATE" if _is_postgres(connection) else ""
        rows = connection.execute(
            f"""SELECT * FROM jobs
                WHERE kind='outfits' AND profile_id=? AND {owner_clause}
                  AND status IN ('queued', 'running', 'done')
                ORDER BY created_at DESC{row_lock}""",
            (profile_id, *owner_params),
        ).fetchall()
        now = datetime.now(UTC)
        for row in rows:
            existing = _decode_job(row)
            if existing is None:
                continue
            payload = existing.get("payload") or {}
            metadata = payload.get("_prefetch")
            if not metadata or metadata.get("claimed"):
                continue
            created = _parse_timestamp(existing.get("created_at"))
            is_fresh = created is not None and now - created <= max_age
            result = existing.get("result") or {}
            result_key_matches = (
                existing["status"] != "done"
                or (
                    result.get("_prefetch_key") == queue_key
                    and _prefetch_result_is_available(connection, result)
                )
            )
            if (
                metadata.get("queue_key") == queue_key
                and is_fresh
                and result_key_matches
            ):
                metadata["claimed"] = True
                connection.execute(
                    "UPDATE jobs SET payload_json=? WHERE id=? AND status=?",
                    (
                        json.dumps(payload, ensure_ascii=False),
                        existing["id"],
                        existing["status"],
                    ),
                )
                return existing["id"]
            if existing["status"] in {"queued", "done"}:
                connection.execute(
                    "UPDATE jobs SET status='stale' WHERE id=? AND status=?",
                    (existing["id"], existing["status"]),
                )
    return None


def find_active(
    kind: str, profile_id: str, *, max_age: timedelta
) -> dict[str, Any] | None:
    """The newest queued or running job of this kind for a board, if it is recent.

    The age limit keeps a job orphaned by a crashed inline runner from being reused forever.
    """
    db.init_db()
    with db.db_connection() as connection:
        row = connection.execute(
            """SELECT * FROM jobs WHERE kind=? AND profile_id=?
               AND status IN ('queued', 'running')
               ORDER BY created_at DESC LIMIT 1""",
            (kind, profile_id),
        ).fetchone()
    job = _decode_job(row)
    if job is None:
        return None
    created = _parse_timestamp(job.get("created_at"))
    if created is None or datetime.now(UTC) - created > max_age:
        return None
    return job


def get(job_id: str, owner_id: str | None) -> dict[str, Any] | None:
    db.init_db()
    owner_clause = "owner_id IS NULL" if owner_id is None else "owner_id=?"
    params = (job_id,) if owner_id is None else (job_id, owner_id)
    with db.db_connection() as connection:
        row = connection.execute(
            f"SELECT * FROM jobs WHERE id=? AND {owner_clause}",
            params,
        ).fetchone()
    return _decode_job(row)


def claim_next(kinds: list[str], worker_id: str) -> dict[str, Any] | None:
    if not kinds:
        return None
    db.init_db()
    with db.db_connection() as connection:
        if _is_postgres(connection):
            row = connection.execute(
                """UPDATE jobs
                   SET status='running', worker_id=?, attempts=attempts + 1,
                       started_at=now(), heartbeat_at=now(), finished_at=NULL
                   WHERE id=(
                       SELECT id FROM jobs
                       WHERE status='queued' AND kind = ANY(?) AND attempts < ?
                       ORDER BY created_at
                       FOR UPDATE SKIP LOCKED
                       LIMIT 1
                   )
                   RETURNING *""",
                (worker_id, kinds, _MAX_ATTEMPTS),
            ).fetchone()
        else:
            with _SQLITE_CLAIM_LOCK:
                connection.execute("BEGIN IMMEDIATE")
                placeholders = ",".join("?" for _ in kinds)
                row = connection.execute(
                    f"""SELECT id FROM jobs
                        WHERE status='queued' AND kind IN ({placeholders})
                          AND attempts < ?
                        ORDER BY created_at LIMIT 1""",
                    (*kinds, _MAX_ATTEMPTS),
                ).fetchone()
                if row is None:
                    return None
                job_id = row["id"]
                connection.execute(
                    """UPDATE jobs
                       SET status='running', worker_id=?, attempts=attempts + 1,
                           started_at=?, heartbeat_at=?, finished_at=NULL
                       WHERE id=? AND status='queued'""",
                    (worker_id, db.now_iso(), db.now_iso(), job_id),
                )
                row = connection.execute(
                    "SELECT * FROM jobs WHERE id=?",
                    (job_id,),
                ).fetchone()
    return _decode_job(row)


def claim(job_id: str, worker_id: str) -> dict[str, Any] | None:
    db.init_db()
    with db.db_connection() as connection:
        if _is_postgres(connection):
            row = connection.execute(
                """UPDATE jobs
                   SET status='running', worker_id=?, attempts=attempts + 1,
                       started_at=now(), heartbeat_at=now(), finished_at=NULL
                   WHERE id=? AND status='queued'
                   RETURNING *""",
                (worker_id, job_id),
            ).fetchone()
        else:
            with _SQLITE_CLAIM_LOCK:
                connection.execute("BEGIN IMMEDIATE")
                queued = connection.execute(
                    "SELECT attempts FROM jobs WHERE id=? AND status='queued'",
                    (job_id,),
                ).fetchone()
                if queued is None:
                    return None
                updated = connection.execute(
                    """UPDATE jobs
                       SET status='running', worker_id=?, attempts=attempts + 1,
                           started_at=?, heartbeat_at=?, finished_at=NULL
                       WHERE id=? AND status='queued'""",
                    (worker_id, db.now_iso(), db.now_iso(), job_id),
                )
                # Some sqlite wrappers omit rowcount; re-read and trust status.
                row = connection.execute(
                    "SELECT * FROM jobs WHERE id=?",
                    (job_id,),
                ).fetchone()
                if (
                    row is None
                    or dict(row).get("status") != "running"
                    or dict(row).get("worker_id") != worker_id
                    or dict(row).get("attempts") != queued["attempts"] + 1
                ):
                    row = None
                del updated
    return _decode_job(row)


def heartbeat(job: dict[str, Any] | str) -> bool:
    """Extend a running lease. Returns False once this worker lost the job."""
    db.init_db()
    job_id = _job_key(job)
    clause, lease_params = _lease_clause(job)
    with db.db_connection() as connection:
        result = connection.execute(
            f"""UPDATE jobs SET heartbeat_at=?
                WHERE id=? AND status='running'{clause}""",
            (db.now_iso(), job_id, *lease_params),
        )
    return result.rowcount > 0


def release(job: dict[str, Any]) -> bool:
    """Hand a claimed job back to the queue (graceful shutdown, lost lease)."""
    db.init_db()
    clause, lease_params = _lease_clause(job)
    with db.db_connection() as connection:
        result = connection.execute(
            f"""UPDATE jobs
                SET status='queued', worker_id=NULL, started_at=NULL,
                    heartbeat_at=NULL, finished_at=NULL,
                    attempts=CASE WHEN attempts > 0 THEN attempts - 1 ELSE 0 END
                WHERE id=?{clause}""",
            (job["id"], *lease_params),
        )
    return result.rowcount > 0


def _lease_clause(job: dict[str, Any] | str) -> tuple[str, tuple[Any, ...]]:
    """Only the worker that currently holds a running lease may finish it.

    Without this, a run that overran the stale-lease timeout (and was requeued
    for another worker) would overwrite the newer run's result when it finished.
    Callers that do not hold a claimed job (scripts, tests) pass a bare id.
    """
    worker_id = job.get("worker_id") if isinstance(job, dict) else None
    if not worker_id:
        return "", ()
    return " AND worker_id=? AND status='running'", (worker_id,)


def _job_key(job: dict[str, Any] | str) -> str:
    return job["id"] if isinstance(job, dict) else job


def complete(job: dict[str, Any] | str, result: dict[str, Any]) -> bool:
    """Mark a claimed job done. Returns False when the lease was lost."""
    db.init_db()
    job_id = _job_key(job)
    clause, lease_params = _lease_clause(job)
    with db.db_connection() as connection:
        updated = connection.execute(
            f"""UPDATE jobs
                SET status='done', result_json=?, error_json=NULL,
                    finished_at=?, heartbeat_at=?
                WHERE id=?{clause}""",
            (
                json.dumps(result, ensure_ascii=False),
                db.now_iso(),
                db.now_iso(),
                job_id,
                *lease_params,
            ),
        )
        if updated.rowcount > 0 and result.get("outfits") == []:
            connection.execute("DELETE FROM beta_usage WHERE job_id=?", (job_id,))
    if updated.rowcount > 0:
        return True
    logger.warning("Job lease lost before completion id=%s", job_id)
    return False


def fail(job: dict[str, Any] | str, status_code: int, detail: Any) -> bool:
    """Mark a claimed job failed. Returns False when the lease was lost."""
    db.init_db()
    job_id = _job_key(job)
    clause, lease_params = _lease_clause(job)
    with db.db_connection() as connection:
        updated = connection.execute(
            f"""UPDATE jobs
                SET status='error', error_json=?, result_json=NULL,
                    finished_at=?, heartbeat_at=?
                WHERE id=?{clause}""",
            (
                json.dumps(
                    {"status_code": status_code, "detail": detail},
                    ensure_ascii=False,
                ),
                db.now_iso(),
                db.now_iso(),
                job_id,
                *lease_params,
            ),
        )
    if updated.rowcount > 0:
        return True
    logger.warning("Job lease lost before failure id=%s", job_id)
    return False


def _resolve_stale_outfit_prefetch(
    job_id: str, owner_id: str | None, profile_id: str
) -> bool:
    """Discard stale warmups, or requeue one already claimed by a user."""
    db.init_db()
    owner_clause, owner_params = _owner_clause(owner_id)
    with db.db_connection() as connection:
        _lock_profile_jobs(connection, profile_id)
        row_lock = " FOR UPDATE" if _is_postgres(connection) else ""
        row = connection.execute(
            f"""SELECT * FROM jobs
                WHERE id=? AND profile_id=? AND {owner_clause}
                  AND status='running'{row_lock}""",
            (job_id, profile_id, *owner_params),
        ).fetchone()
        existing = _decode_job(row)
        if existing is None:
            return False
        payload = existing.get("payload") or {}
        metadata = payload.get("_prefetch") or {}
        if not metadata.get("claimed"):
            connection.execute(
                "UPDATE jobs SET status='stale', finished_at=? "
                "WHERE id=? AND status='running'",
                (db.now_iso(), job_id),
            )
            return False

        request_payload = {
            key: value for key, value in payload.items() if key != "_prefetch"
        }
        connection.execute(
            """UPDATE jobs
               SET status='queued', payload_json=?, result_json=NULL, error_json=NULL,
                   attempts=0, worker_id=NULL, started_at=NULL, heartbeat_at=NULL,
                   finished_at=NULL
               WHERE id=? AND status='running'""",
            (json.dumps(request_payload, ensure_ascii=False), job_id),
        )
        return True


def _parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        timestamp = value
    elif isinstance(value, str):
        try:
            timestamp = datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    return timestamp.replace(tzinfo=UTC) if timestamp.tzinfo is None else timestamp


def requeue_stale() -> int:
    db.init_db()
    changed = 0
    stale_seconds = int(_STALE_AFTER.total_seconds())
    with db.db_connection() as connection:
        if _is_postgres(connection):
            stale_filter = (
                "status='running' AND (heartbeat_at IS NULL OR "
                "heartbeat_at < now() - make_interval(secs => ?))"
            )
            requeued = connection.execute(
                f"""UPDATE jobs
                    SET status='queued', worker_id=NULL, started_at=NULL,
                        heartbeat_at=NULL, finished_at=NULL, error_json=NULL
                    WHERE {stale_filter}
                      AND attempts < ?""",
                (stale_seconds, _MAX_ATTEMPTS),
            )
            failed = connection.execute(
                f"""UPDATE jobs
                    SET status='error', worker_id=NULL, error_json=?,
                        finished_at=now()
                    WHERE {stale_filter}
                      AND attempts >= ?""",
                (json.dumps(_TIMEOUT_ERROR), stale_seconds, _MAX_ATTEMPTS),
            )
            changed = requeued.rowcount + failed.rowcount
        else:
            connection.execute("BEGIN IMMEDIATE")
            now = datetime.now(UTC)
            stale = connection.execute(
                """SELECT id, attempts, heartbeat_at FROM jobs
                   WHERE status='running'"""
            ).fetchall()
            for row in stale:
                heartbeat_at = _parse_timestamp(row["heartbeat_at"])
                if heartbeat_at is None or now - heartbeat_at <= _STALE_AFTER:
                    continue
                if row["attempts"] < _MAX_ATTEMPTS:
                    updated = connection.execute(
                        """UPDATE jobs
                           SET status='queued', worker_id=NULL, started_at=NULL,
                               heartbeat_at=NULL, finished_at=NULL, error_json=NULL
                           WHERE id=? AND status='running'""",
                        (row["id"],),
                    )
                else:
                    updated = connection.execute(
                        """UPDATE jobs
                           SET status='error', worker_id=NULL, error_json=?,
                               finished_at=?
                           WHERE id=? AND status='running'""",
                        (json.dumps(_TIMEOUT_ERROR), db.now_iso(), row["id"]),
                    )
                changed += updated.rowcount
    return changed


def stats() -> dict[str, int | float | None]:
    db.init_db()
    with db.db_connection() as connection:
        row = connection.execute(
            """SELECT
                   COALESCE(SUM(CASE WHEN status='queued' THEN 1 ELSE 0 END), 0)
                       AS queued,
                   COALESCE(SUM(CASE WHEN status='running' THEN 1 ELSE 0 END), 0)
                       AS running,
                   MIN(CASE WHEN status='queued' THEN created_at END)
                       AS oldest_queued
               FROM jobs"""
        ).fetchone()
    queued = int(row["queued"])
    running = int(row["running"])
    oldest = _parse_timestamp(row["oldest_queued"])
    oldest_queued_s = (
        max(0.0, (datetime.now(UTC) - oldest).total_seconds())
        if oldest is not None
        else None
    )
    return {
        "queued": queued,
        "running": running,
        "oldest_queued_s": oldest_queued_s,
    }


def _load_owner(owner_id: str | None) -> dict[str, Any] | None:
    if owner_id is None:
        return None
    with db.db_connection() as connection:
        row = connection.execute(
            "SELECT * FROM users WHERE id=?",
            (owner_id,),
        ).fetchone()
    if row is None:
        return None
    owner = dict(row)
    return None if owner.get("revoked_at") is not None else owner


WORKER_KINDS = (
    "outfits",
    "taste_update",
    "catalogue_fetch",
    "vinted_refill",
    "live_tag",
    "vinted_retention",
)


def run_job(job: dict[str, Any]) -> None:
    from app import accounts, telemetry_retention
    from app.phase2_api import (
        _board_profile,
        _current_outfit_prefetch_key,
        _fetch_profile_items,
        _refill_vinted,
        _run_inline_job,
        _schedule_outfit_prefetch,
        _tag_pending_live,
        generate_outfits,
        update_board_taste,
    )
    from app.schemas import OutfitRequest
    from app.vinted_retention import run_retention

    job_id = job["id"]
    kind = job.get("kind")
    owner = _load_owner(job.get("owner_id"))
    if owner is None:
        fail(job, 401, "Sign in with your invite link")
        return
    if kind not in WORKER_KINDS:
        fail(job, 400, "Unsupported job kind")
        return

    user_token = accounts._user_context.set(owner)
    request_token = accounts._in_request.set(True)
    try:
        payload = job.get("payload") or {}
        if kind == "outfits":
            prefetch = payload.get("_prefetch") or {}
            request_payload = {
                key: value for key, value in payload.items() if key != "_prefetch"
            }
            outfit_request = OutfitRequest.model_validate(request_payload)
            if prefetch.get("queue_key"):
                result = generate_outfits(
                    outfit_request, prefetch_key=prefetch["queue_key"]
                )
            else:
                result = generate_outfits(outfit_request)
            if prefetch.get("queue_key") and (
                result.get("_prefetch_key") != prefetch["queue_key"]
                or _current_outfit_prefetch_key(
                    _board_profile(payload.get("board_id") or job["profile_id"])
                )
                != prefetch["queue_key"]
            ):
                raise HTTPException(409, "Outfit prefetch is stale")
            complete(job, result)
            try:
                latest = get(job_id, job.get("owner_id"))
                latest_prefetch = (
                    ((latest or {}).get("payload") or {}).get("_prefetch") or {}
                )
                active = _board_profile(payload.get("board_id") or job["profile_id"])
                current_key = _current_outfit_prefetch_key(active)
                if (
                    not prefetch
                    or latest_prefetch.get("claimed")
                    or result.get("_prefetch_key") != current_key
                ):
                    _schedule_outfit_prefetch(active)
            except Exception:
                logger.exception("Unable to refresh outfit prefetch after job %s", job_id)
            return
        if kind == "taste_update":
            complete(job, update_board_taste(payload.get("board_id") or job["profile_id"]))
            return
        if kind == "catalogue_fetch":
            _fetch_profile_items(
                payload["fetch_job_id"],
                job["profile_id"],
                payload.get("queries") or [],
                payload.get("gender") or "both",
                payload.get("context") or "other",
            )
            complete(job, {"fetch_job_id": payload["fetch_job_id"]})
            return
        if kind == "vinted_refill":
            _refill_vinted(
                payload["fetch_job_id"],
                job["profile_id"],
                int(payload.get("page") or 1),
            )
            complete(job, {"fetch_job_id": payload["fetch_job_id"]})
            return
        if kind == "live_tag":
            tagged, failed, errors, domain_counts = _tag_pending_live(
                job["profile_id"],
                source_urls=payload.get("source_urls"),
            )
            complete(
                job,
                {
                    "tagged": tagged,
                    "failed": failed,
                    "errors": errors,
                    "domain_counts": domain_counts,
                },
            )
            return
        if kind == "vinted_retention":
            result = run_retention(
                days=payload.get("days"),
                limit=int(payload.get("limit") or 5000),
                dry_run=bool(payload.get("dry_run")),
                clear_raw_json=bool(payload.get("clear_raw_json")),
            )
            # Same scheduled sweep: telemetry has no other cleanup path, and a
            # dry run must not delete it either. A failure here must not fail
            # the catalogue retention that already committed.
            try:
                result["telemetry"] = telemetry_retention.run_retention(
                    dry_run=bool(payload.get("dry_run"))
                )
            except Exception as exc:
                logger.exception("Telemetry retention failed")
                result["telemetry"] = {"error": str(exc)}
            complete(job, result)
            return
        fail(job, 400, "Unsupported job kind")
    except HTTPException as exc:
        prefetch = (job.get("payload") or {}).get("_prefetch") or {}
        if (
            kind == "outfits"
            and prefetch
            and exc.status_code == 409
            and exc.detail == "Outfit prefetch is stale"
        ):
            was_claimed = _resolve_stale_outfit_prefetch(
                job_id, job.get("owner_id"), job["profile_id"]
            )
            if was_claimed:
                if os.getenv("QUENYA_JOB_RUNNER", "inline").strip().lower() == "inline":
                    Thread(
                        target=_run_inline_job,
                        args=(job_id,),
                        name=f"outfit-refresh-{job_id[:8]}",
                        daemon=True,
                    ).start()
            else:
                try:
                    active = _board_profile(
                        (job.get("payload") or {}).get("board_id") or job["profile_id"]
                    )
                    _schedule_outfit_prefetch(active)
                except Exception:
                    logger.exception(
                        "Unable to refresh stale outfit prefetch for job %s", job_id
                    )
            return
        fail(job, exc.status_code, exc.detail)
    except Exception:
        logger.exception("Job %s (%s) failed", job_id, kind)
        sentry_sdk.capture_exception()
        detail = (
            "Outfit generation failed"
            if kind == "outfits"
            else "Taste update failed"
            if kind == "taste_update"
            else f"{kind} job failed"
        )
        fail(job, 500, detail)
    finally:
        accounts._in_request.reset(request_token)
        accounts._user_context.reset(user_token)
