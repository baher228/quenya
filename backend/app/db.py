import json
import logging
import math
import os
import re
import statistics
import uuid
from collections import Counter, OrderedDict
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime
from threading import Lock, Thread
from time import monotonic
from time import time as wall_time
from typing import Any

from app.config import DB_PATH, QUENYA_CATALOGUE_TTL_S
from app.rank import (
    DECK_ACCESSORY_LIMIT,
    DECK_CANDIDATE_LIMIT,
    DECK_SECONDHAND_LIMIT,
    tags_for,
    tokens,
)

ORDER_SCHEMA = """
CREATE TABLE IF NOT EXISTS test_orders (
    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, confirmation_id TEXT NOT NULL,
    request_json TEXT NOT NULL, created_at TEXT NOT NULL, version INTEGER NOT NULL,
    data TEXT NOT NULL, UNIQUE(owner_id, confirmation_id)
);
CREATE INDEX IF NOT EXISTS idx_test_orders_owner ON test_orders(owner_id, created_at);
"""

GALLERY_SCHEMA = """
CREATE TABLE IF NOT EXISTS featured_outfits (
    outfit_id TEXT PRIMARY KEY REFERENCES outfits(id) ON DELETE CASCADE,
    selection TEXT NOT NULL, caption TEXT NOT NULL, published_at TEXT NOT NULL
);
"""

USAGE_SCHEMA = """
CREATE TABLE IF NOT EXISTS beta_usage (
    owner_id TEXT NOT NULL, kind TEXT NOT NULL, period TEXT NOT NULL,
    action_key TEXT NOT NULL, job_id TEXT, created_at TEXT NOT NULL, image BYTEA,
    PRIMARY KEY(owner_id,kind,period,action_key)
);
"""

WARDROBE_SCHEMA = """
CREATE TABLE IF NOT EXISTS wardrobe_owned (
    owner_id TEXT NOT NULL, item_id TEXT NOT NULL, created_at TEXT NOT NULL,
    PRIMARY KEY(owner_id, item_id)
);
"""

MEMBER_SCHEMA = """
CREATE TABLE IF NOT EXISTS member_identities (
    owner_id TEXT PRIMARY KEY, pool TEXT NOT NULL, subject TEXT NOT NULL, UNIQUE(pool,subject)
);
CREATE TABLE IF NOT EXISTS member_fit (owner_id TEXT PRIMARY KEY, details TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS member_photos (
    owner_id TEXT NOT NULL, slot TEXT NOT NULL, photo BYTEA NOT NULL, PRIMARY KEY(owner_id,slot)
);
"""

SUGGESTION_SCHEMA = """
CREATE TABLE IF NOT EXISTS listing_suggestions (
    id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, item_id TEXT NOT NULL,
    note TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(owner_id, item_id)
);
"""

SCHEMA = (
    SUGGESTION_SCHEMA
    + WARDROBE_SCHEMA
    + MEMBER_SCHEMA
    + ORDER_SCHEMA
    + GALLERY_SCHEMA
    + USAGE_SCHEMA
    + """
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    brand TEXT,
    price_gbp REAL,
    size TEXT,
    description TEXT,
    image_url TEXT NOT NULL,
    image_path TEXT,
    image_preview TEXT,
    gender_hint TEXT,
    condition_hint TEXT,
    availability TEXT,
    query TEXT,
    fetched_at TEXT NOT NULL,
    raw_json TEXT,
    tags_json TEXT,
    tags_request_id TEXT,
    tagged_at TEXT,
    tag_error TEXT
);
CREATE INDEX IF NOT EXISTS idx_items_untagged ON items(tags_json, tag_error);
CREATE INDEX IF NOT EXISTS idx_items_tags_source ON items(source, gender_hint, condition_hint);
CREATE TABLE IF NOT EXISTS profiles (
    id TEXT PRIMARY KEY, brief_json TEXT NOT NULL, created_at TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'user', active INTEGER NOT NULL DEFAULT 1,
    label TEXT, context TEXT, updated_at TEXT, owner_id TEXT,
    ranker_arm TEXT, deck_request_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'tester', invite_hash TEXT UNIQUE,
    created_at TEXT NOT NULL, revoked_at TEXT, password_hash TEXT
);
CREATE TABLE IF NOT EXISTS auth_sessions (
    token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL,
    created_at TEXT NOT NULL, last_seen_at TEXT, revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS swipes (
    id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, item_id TEXT NOT NULL,
    liked INTEGER NOT NULL, created_at TEXT NOT NULL, consumed_version INTEGER
);
CREATE TABLE IF NOT EXISTS taste_versions (
    id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, version INTEGER NOT NULL,
    profile_json TEXT NOT NULL, signals_json TEXT NOT NULL, request_id TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outfits (
    id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, taste_version INTEGER NOT NULL,
    title TEXT NOT NULL, mood TEXT NOT NULL, piece_ids_json TEXT NOT NULL,
    why TEXT NOT NULL, total_gbp REAL, verdict TEXT, reason TEXT, request_id TEXT,
    created_at TEXT NOT NULL, consumed_version INTEGER
);
CREATE TABLE IF NOT EXISTS corrections (
    id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, kind TEXT NOT NULL,
    target_id TEXT NOT NULL, before_json TEXT NOT NULL, after_json TEXT,
    note TEXT NOT NULL, request_id TEXT, created_at TEXT NOT NULL,
    consumed_version INTEGER
);
CREATE TABLE IF NOT EXISTS uploads (
    id TEXT PRIMARY KEY, profile_id TEXT, image_path TEXT NOT NULL,
    read_json TEXT, request_id TEXT, created_at TEXT NOT NULL,
    consumed_version INTEGER, owner_id TEXT
);
CREATE TABLE IF NOT EXISTS routes (
    id TEXT PRIMARY KEY, profile_kind TEXT NOT NULL, input_kind TEXT NOT NULL,
    input_text TEXT NOT NULL, output_json TEXT NOT NULL, request_id TEXT,
    chosen_board_id TEXT, corrected INTEGER NOT NULL DEFAULT 0,
    corrected_to_json TEXT, created_at TEXT NOT NULL, owner_id TEXT
);
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task TEXT NOT NULL, model_requested TEXT NOT NULL, model_returned TEXT,
    request_id TEXT, latency_ms INTEGER NOT NULL, prompt_tokens INTEGER,
    completion_tokens INTEGER, ok INTEGER NOT NULL, error TEXT,
    prompt_version TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_llm_calls_task_created ON llm_calls(task, created_at);
CREATE TABLE IF NOT EXISTS fetch_jobs (
    id TEXT PRIMARY KEY, profile_id TEXT, state_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fetch_jobs_profile_updated
ON fetch_jobs(profile_id, updated_at);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    owner_id TEXT,
    profile_id TEXT,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    result_json TEXT,
    error_json TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    worker_id TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    started_at TEXT,
    heartbeat_at TEXT,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_status_created ON jobs(status, created_at);
CREATE INDEX IF NOT EXISTS idx_jobs_owner_created ON jobs(owner_id, created_at);
CREATE TABLE IF NOT EXISTS item_embeddings (
    item_id TEXT PRIMARY KEY, model TEXT NOT NULL, img BLOB, txt BLOB,
    mix BLOB NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS profile_embeddings (
    profile_id TEXT PRIMARY KEY, model TEXT NOT NULL, brief BLOB,
    brief_hash TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deck_events (
    id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, item_id TEXT NOT NULL,
    arm TEXT NOT NULL, policy TEXT NOT NULL, position INTEGER NOT NULL,
    score REAL NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_deck_events_profile_created
ON deck_events(profile_id, created_at);
CREATE TABLE IF NOT EXISTS rate_limit_events (
    bucket TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rate_limit_bucket_created
ON rate_limit_events(bucket, created_at);
CREATE TABLE IF NOT EXISTS waitlist (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    name TEXT,
    handle TEXT,
    style_text TEXT,
    wants_testing INTEGER NOT NULL DEFAULT 1,
    devices TEXT,
    source TEXT,
    user_agent TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    consent_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    user_id TEXT,
    reviewed_at TEXT
);
"""
)
_INIT_LOCK = Lock()
_POSTGRES_INIT_ADVISORY_LOCK_KEY = 7301442001
_INITIALIZED_DATABASES: set[str] = set()
_POSTGRES_SCHEMA_STATUS = {"version": None, "latest": None, "ok": False}
_ITEM_MIX_VECTOR_CACHE_MAX_ENTRIES = 6000
_ITEM_MIX_VECTOR_MISSING_TTL_S = 600
_ITEM_MIX_VECTOR_MISSING = object()
_ITEM_MIX_VECTOR_CACHE: OrderedDict[
    str, tuple[Any, float | None]
] = OrderedDict()
_ITEM_MIX_VECTOR_CACHE_LOCK = Lock()
_POSTGRES_POOL_LOCK = Lock()
_POSTGRES_POOL: Any | None = None
_POSTGRES_POOL_PID: int | None = None
_POSTGRES_POOL_DSN: str | None = None
_POSTGRES_POOL_MAX_SIZE: int | None = None
_POSTGRES_CONNECTION_CLASS: Any | None = None
logger = logging.getLogger(__name__)


class _HybridRow(dict):
    def __init__(self, columns: list[str], values: tuple[Any, ...]):
        super().__init__(zip(columns, values, strict=True))
        self._values = values

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return super().__getitem__(key)

    def __iter__(self):
        return iter(self._values)


def _postgres_row_factory(cursor):
    columns = [column.name for column in cursor.description or ()]
    return lambda values: _HybridRow(columns, values)


class _PostgresConnection:
    def __init__(self, connection, pool=None):
        self._connection = connection
        self._pool = pool
        self._in_transaction = False

    def acquire_advisory_xact_lock(self, lock_key: int) -> None:
        self._connection.execute(
            "SELECT pg_advisory_xact_lock(%s)",
            (lock_key,),
        )

    @staticmethod
    def _translate(sql: str, params):
        has_params = bool(params)
        if has_params:
            sql = sql.replace("%", "%%")
            if isinstance(params, dict):
                sql = re.sub(
                    r"(?<!:):([A-Za-z_][A-Za-z0-9_]*)",
                    r"%(\1)s",
                    sql,
                )
            else:
                sql = sql.replace("?", "%s")
        ignore_insert = bool(
            re.match(
                r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\b",
                sql,
                flags=re.IGNORECASE,
            )
        )
        if ignore_insert:
            sql = re.sub(
                r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\b",
                "INSERT INTO",
                sql,
                count=1,
                flags=re.IGNORECASE,
            )
            statement = sql.rstrip().removesuffix(";").rstrip()
            if "ON CONFLICT" not in statement.upper():
                sql = statement + " ON CONFLICT DO NOTHING"
        return sql

    def _start_transaction(self):
        # SET LOCAL keeps search_path inside this transaction, so it never leaks to
        # other apps sharing a pooled Supabase backend.
        if not self._in_transaction:
            self._connection.execute("SET LOCAL search_path TO quenya, extensions")
            self._in_transaction = True

    def server_cursor(self):
        self._start_transaction()
        return self._connection.cursor(name=f"catalogue_{uuid.uuid4().hex}")

    def execute(self, sql: str, params=()):
        self._start_transaction()
        return self._connection.execute(self._translate(sql, params), params or None)

    def executemany(self, sql: str, seq_of_params):
        self._start_transaction()
        rows = list(seq_of_params)
        if not rows:
            return None
        with self._connection.cursor() as cursor:
            cursor.executemany(self._translate(sql, rows[0]), rows)

    def commit(self):
        self._connection.commit()
        self._in_transaction = False

    def rollback(self):
        self._connection.rollback()
        self._in_transaction = False

    def close(self):
        try:
            transaction_status = getattr(
                getattr(self._connection, "info", None),
                "transaction_status",
                0,
            )
            if self._in_transaction or transaction_status != 0:
                self.rollback()
        finally:
            if self._pool is None:
                self._connection.close()
            else:
                try:
                    self._pool.putconn(self._connection)
                except Exception as exc:
                    _raise_redacted_exception(exc)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        return False


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _redact_dsn(value: str) -> str:
    value = re.sub(
        r"(?i)(postgres(?:ql)?://)[^/\s@'\"<>]*@",
        r"\1[REDACTED]@",
        value,
    )
    return re.sub(
        r"(?i)\b(password|sslpassword)\s*=\s*(?:'[^']*'|\"[^\"]*\"|[^\s]+)",
        r"\1=[REDACTED]",
        value,
    )


def _redacted_exception(exc: Exception) -> Exception:
    message = _redact_dsn(str(exc))
    if message == str(exc):
        return exc
    try:
        return type(exc)(message)
    except Exception:
        return RuntimeError(message)


def _raise_redacted_exception(exc: Exception) -> None:
    safe_exception = _redacted_exception(exc)
    if safe_exception is exc:
        raise exc
    raise safe_exception from None


def _postgres_connection_class():
    global _POSTGRES_CONNECTION_CLASS
    if _POSTGRES_CONNECTION_CLASS is None:
        import psycopg

        class RedactingConnection(psycopg.Connection):
            @classmethod
            def connect(cls, conninfo="", **kwargs):
                try:
                    return super().connect(conninfo, **kwargs)
                except Exception as exc:
                    _raise_redacted_exception(exc)

        _POSTGRES_CONNECTION_CLASS = RedactingConnection
    return _POSTGRES_CONNECTION_CLASS


def _get_postgres_pool(dsn: str):
    global _POSTGRES_POOL
    global _POSTGRES_POOL_DSN
    global _POSTGRES_POOL_MAX_SIZE
    global _POSTGRES_POOL_PID

    pid = os.getpid()
    max_size = int(os.getenv("QUENYA_DB_POOL_MAX", "8"))
    with _POSTGRES_POOL_LOCK:
        if (
            _POSTGRES_POOL is not None
            and _POSTGRES_POOL_PID == pid
            and _POSTGRES_POOL_DSN == dsn
            and _POSTGRES_POOL_MAX_SIZE == max_size
        ):
            return _POSTGRES_POOL

        from psycopg_pool import ConnectionPool

        try:
            pool = ConnectionPool(
                conninfo=dsn,
                connection_class=_postgres_connection_class(),
                kwargs={
                    "prepare_threshold": None,
                    "row_factory": _postgres_row_factory,
                },
                min_size=1,
                max_size=max_size,
                max_idle=300,
                max_lifetime=1800,
                timeout=15,
                check=ConnectionPool.check_connection,
                open=True,
            )
        except Exception as exc:
            _raise_redacted_exception(exc)

        previous_pool = _POSTGRES_POOL
        previous_pid = _POSTGRES_POOL_PID
        _POSTGRES_POOL = pool
        _POSTGRES_POOL_PID = pid
        _POSTGRES_POOL_DSN = dsn
        _POSTGRES_POOL_MAX_SIZE = max_size
        if previous_pool is not None and previous_pid == pid:
            try:
                previous_pool.close()
            except Exception:
                logger.warning("Unable to close previous PostgreSQL connection pool")
        return pool


def connect_postgres(dsn: str, **kwargs):
    import psycopg

    try:
        return psycopg.connect(dsn, **kwargs)
    except Exception as exc:
        _raise_redacted_exception(exc)


def connect():
    database_url = os.getenv("QUENYA_DATABASE_URL")
    if database_url:
        if os.getenv("QUENYA_DB_POOL", "1").strip() == "0":
            connection = connect_postgres(
                database_url,
                prepare_threshold=None,
                row_factory=_postgres_row_factory,
            )
            return _PostgresConnection(connection)

        pool = _get_postgres_pool(database_url)
        try:
            connection = pool.getconn()
        except Exception as exc:
            _raise_redacted_exception(exc)
        return _PostgresConnection(connection, pool=pool)

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    import sqlite3

    connection = sqlite3.connect(DB_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout=30000")
    return connection


@contextmanager
def db_connection():
    connection = connect()
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _set_postgres_schema_status(version, latest, ok):
    _POSTGRES_SCHEMA_STATUS.update(
        version=version,
        latest=latest,
        ok=ok,
    )


def schema_migration_status() -> dict[str, Any]:
    from app.migrate import LATEST_VERSION

    return {
        "version": _POSTGRES_SCHEMA_STATUS["version"],
        "latest": LATEST_VERSION,
        "ok": _POSTGRES_SCHEMA_STATUS["ok"],
    }


def _check_postgres_schema_status():
    from psycopg.errors import UndefinedTable

    from app import migrate

    try:
        with db_connection() as connection:
            rows = connection.execute(
                "SELECT version FROM schema_migrations"
            ).fetchall()
    except UndefinedTable:
        rows = []

    applied = {row[0] for row in rows}
    latest_applied = max(applied, default=None)
    missing = [
        version for version, _migration in migrate.MIGRATIONS if version not in applied
    ]
    _set_postgres_schema_status(
        latest_applied,
        migrate.LATEST_VERSION,
        not missing,
    )
    if missing:
        logger.error(
            "Postgres schema migrations are pending: %s",
            ", ".join(missing),
        )


def init_db() -> None:
    if os.getenv("QUENYA_SKIP_DB_INIT") == "1":
        return
    with _INIT_LOCK:
        database_url = os.getenv("QUENYA_DATABASE_URL")
        database_key = f"postgres:{database_url}" if database_url else f"sqlite:{DB_PATH}"
        if database_key in _INITIALIZED_DATABASES:
            return
        if database_url:
            auto_migrate = os.getenv("QUENYA_AUTO_MIGRATE", "1").strip()
            if auto_migrate == "0":
                _check_postgres_schema_status()
            elif auto_migrate == "1":
                from app import migrate

                migrate.run()
                _check_postgres_schema_status()
            else:
                raise ValueError("QUENYA_AUTO_MIGRATE must be 0 or 1")
            _INITIALIZED_DATABASES.add(database_key)
            return
        with db_connection() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(SCHEMA)
            migrations = {
                "items": {"image_preview": "TEXT"},
                "users": {"password_hash": "TEXT"},
                "profiles": {
                    "kind": "TEXT NOT NULL DEFAULT 'user'",
                    "active": "INTEGER NOT NULL DEFAULT 1",
                    "label": "TEXT",
                    "context": "TEXT",
                    "updated_at": "TEXT",
                    "owner_id": "TEXT",
                    "ranker_arm": "TEXT",
                    "deck_request_count": "INTEGER NOT NULL DEFAULT 0",
                },
                "swipes": {"consumed_version": "INTEGER", "hidden": "INTEGER DEFAULT 0 NOT NULL"},
                "outfits": {"consumed_version": "INTEGER", "bookmarked": "INTEGER"},
                "corrections": {"consumed_version": "INTEGER"},
                "routes": {"owner_id": "TEXT"},
                "uploads": {"consumed_version": "INTEGER", "owner_id": "TEXT"},
                "waitlist": {
                    "status": "TEXT NOT NULL DEFAULT 'pending'",
                    "user_id": "TEXT",
                    "reviewed_at": "TEXT",
                },
            }
            if not database_url:
                for table, columns in migrations.items():
                    existing = {
                        row["name"]
                        for row in connection.execute(f"PRAGMA table_info({table})")
                    }
                    for column, definition in columns.items():
                        if column not in existing:
                            connection.execute(
                                f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
                            )
                for table, definition in (
                    ("routes", "owner_id TEXT"),
                    ("uploads", "owner_id TEXT"),
                ):
                    existing = {
                        row["name"]
                        for row in connection.execute(f"PRAGMA table_info({table})")
                    }
                    column = definition.split()[0]
                    if column not in existing:
                        connection.execute(f"ALTER TABLE {table} ADD COLUMN {definition}")
                upload_columns = {
                    row["name"]: row
                    for row in connection.execute("PRAGMA table_info(uploads)")
                }
                if upload_columns["profile_id"]["notnull"]:
                    connection.execute("ALTER TABLE uploads RENAME TO uploads_before_boards")
                    connection.execute(
                        """CREATE TABLE uploads (
                           id TEXT PRIMARY KEY, profile_id TEXT, image_path TEXT NOT NULL,
                           read_json TEXT, request_id TEXT, created_at TEXT NOT NULL,
                           consumed_version INTEGER, owner_id TEXT)"""
                    )
                    connection.execute(
                        """INSERT INTO uploads
                           SELECT id, profile_id, image_path, read_json, request_id,
                                  created_at, consumed_version, owner_id
                           FROM uploads_before_boards"""
                    )
                    connection.execute("DROP TABLE uploads_before_boards")
            connection.execute(
                """UPDATE profiles SET label=COALESCE(label, 'Your style'),
                   context=COALESCE(context, 'other'),
                   updated_at=COALESCE(updated_at, created_at)"""
            )
            connection.execute(
                """UPDATE profiles SET active=0
                   WHERE kind='user' AND active=1 AND id != (
                       SELECT candidate.id FROM profiles AS candidate
                       WHERE candidate.kind='user' AND candidate.active=1
                         AND (
                             candidate.owner_id=profiles.owner_id
                             OR (
                                 candidate.owner_id IS NULL
                                 AND profiles.owner_id IS NULL
                             )
                         )
                       ORDER BY COALESCE(candidate.updated_at, candidate.created_at) DESC,
                                candidate.created_at DESC, candidate.id DESC
                       LIMIT 1
                   )"""
            )
            if not database_url:
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_profiles_active ON profiles(kind, active)"
                )
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_routes_kind_corrected "
                    "ON routes(profile_kind, corrected, created_at)"
                )
        _INITIALIZED_DATABASES.add(database_key)


def insert_items(items: list[dict[str, Any]]) -> int:
    init_db()
    inserted = 0
    inserted_items = []
    refreshed = False
    sql = """
    INSERT OR IGNORE INTO items (
        id, source, source_url, title, brand, price_gbp, size, description,
        image_url, image_path, image_preview, gender_hint, condition_hint, availability,
        query, fetched_at, raw_json
    ) VALUES (
        :id, :source, :source_url, :title, :brand, :price_gbp, :size, :description,
        :image_url, :image_path, :image_preview, :gender_hint, :condition_hint, :availability,
        :query, :fetched_at, :raw_json
    )
    """
    with db_connection() as connection:
        for item in items:
            row = dict(item)
            row.setdefault("fetched_at", now_iso())
            row.setdefault("image_path", None)
            row.setdefault("image_preview", None)
            row.setdefault("description", None)
            row.setdefault("brand", None)
            row.setdefault("size", None)
            row.setdefault("availability", None)
            row.setdefault("query", None)
            row.setdefault("gender_hint", None)
            row.setdefault("condition_hint", None)
            raw_payload = row.get("raw_json", row)
            if raw_payload is None:
                # Intentionally omitted (e.g. Vinted) — do not keep seller payloads.
                row["raw_json"] = None
            elif isinstance(raw_payload, str):
                row["raw_json"] = raw_payload
            else:
                row["raw_json"] = json.dumps(raw_payload, ensure_ascii=False)
            try:
                cursor = connection.execute(sql, row)
            except Exception as exc:
                # Older SQLite schemas still mark raw_json NOT NULL.
                if row["raw_json"] is None and "NOT NULL" in str(exc).upper():
                    row["raw_json"] = "{}"
                    cursor = connection.execute(sql, row)
                else:
                    raise
            inserted += cursor.rowcount
            if cursor.rowcount:
                inserted_items.append(row)
            elif row["availability"] is not None:
                # Refresh the same listing without replacing tags or changing
                # the id used by swipes, locks, and saved outfits.
                update = connection.execute(
                    """UPDATE items SET availability=?, fetched_at=?, price_gbp=?,
                              size=?, raw_json=?
                       WHERE source_url=? AND source=? AND fetched_at < ?""",
                    (row["availability"], row["fetched_at"], row.get("price_gbp"),
                     row["size"], row["raw_json"], row["source_url"], row["source"],
                     row["fetched_at"]),
                )
                refreshed |= bool(update.rowcount)
    if refreshed:
        invalidate_live_catalogue()
    if inserted_items and (
        os.getenv("QUENYA_CLIP_TEXT_PATH") or os.getenv("QUENYA_CLIP_TEXT_URL")
    ):
        from app.embedding import persist_item_text

        for item in inserted_items:
            try:
                persist_item_text(item)
            except Exception as exc:
                logger.error(
                    "Could not create text embedding for item %s (%s)",
                    item["id"], type(exc).__name__,
                )
    return inserted


def _maybe_embed_brief(profile_id: str, brief: dict[str, Any]) -> None:
    if not (os.getenv("QUENYA_CLIP_TEXT_PATH") or os.getenv("QUENYA_CLIP_TEXT_URL")):
        return
    from app.embedding import persist_profile_brief

    try:
        persist_profile_brief(profile_id, brief)
    except Exception as exc:
        logger.error(
            "Could not create text embedding for profile %s (%s)",
            profile_id, type(exc).__name__,
        )


def source_urls() -> set[str]:
    init_db()
    with db_connection() as connection:
        rows = connection.execute("SELECT source_url FROM items").fetchall()
    return {row["source_url"] for row in rows}


def untagged_items(
    limit: int,
    source: str | None = None,
    retry_failed: bool = False,
    item_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    init_db()
    if item_ids is not None and not item_ids:
        return []
    query = "SELECT * FROM items WHERE tags_json IS NULL"
    params: list[Any] = []
    if not retry_failed:
        query += " AND tag_error IS NULL"
    if source:
        query += " AND source=?"
        params.append(source)
    if item_ids is not None:
        placeholders = ",".join("?" for _ in item_ids)
        query += f" AND id IN ({placeholders})"
        params.extend(item_ids)
    query += " ORDER BY fetched_at LIMIT ?"
    params.append(limit)
    with db_connection() as connection:
        rows = connection.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def save_tags(
    item_id: str,
    tags: dict[str, Any],
    request_id: str | None,
    cached_image_path: str | None = None,
    vectors: tuple[Any, Any, Any] | None = None,
    image_preview: str | None = None,
) -> None:
    with db_connection() as connection:
        cursor = connection.execute(
            """UPDATE items SET tags_json=?, tags_request_id=?, tagged_at=?,
               image_path=COALESCE(?, image_path),
               image_preview=COALESCE(?, image_preview), tag_error=NULL
               WHERE id=?""",
            (
                json.dumps(tags, ensure_ascii=False),
                request_id,
                now_iso(),
                cached_image_path,
                image_preview,
                item_id,
            ),
        )
        if vectors is not None and cursor.rowcount:
            from app.embedding import MODEL_NAME

            store_item_embedding(
                item_id, MODEL_NAME, *vectors, connection=connection
            )


def save_tag_error(item_id: str, error: str) -> None:
    with db_connection() as connection:
        connection.execute("UPDATE items SET tag_error=? WHERE id=?", (error, item_id))


def log_llm_call(entry: dict[str, Any]) -> None:
    init_db()
    values = {
        "task": entry["task"],
        "model_requested": entry["model_requested"],
        "model_returned": entry.get("model_returned"),
        "request_id": entry.get("request_id"),
        "latency_ms": entry.get("latency_ms", 0),
        "prompt_tokens": entry.get("prompt_tokens"),
        "completion_tokens": entry.get("completion_tokens"),
        "ok": int(bool(entry.get("ok"))),
        "error": entry.get("error"),
        "prompt_version": entry.get("prompt_version", "unknown"),
        "created_at": entry.get("created_at", now_iso()),
    }
    with db_connection() as connection:
        connection.execute(
            """INSERT INTO llm_calls (task, model_requested, model_returned, request_id,
               latency_ms, prompt_tokens, completion_tokens, ok, error, prompt_version,
               created_at) VALUES (:task, :model_requested, :model_returned, :request_id,
               :latency_ms, :prompt_tokens, :completion_tokens, :ok, :error,
               :prompt_version, :created_at)""",
            values,
        )


def get_item(item_id: str) -> dict[str, Any] | None:
    init_db()
    with db_connection() as connection:
        row = connection.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
    return dict(row) if row else None


def delete_items(item_ids: list[str]) -> int:
    """Hard-delete catalogue rows and their embeddings. Returns deleted count."""
    if not item_ids:
        return 0
    init_db()
    deleted = 0
    with db_connection() as connection:
        for start in range(0, len(item_ids), 200):
            batch = item_ids[start : start + 200]
            placeholders = ",".join("?" for _ in batch)
            connection.execute(
                f"DELETE FROM item_embeddings WHERE item_id IN ({placeholders})",
                batch,
            )
            cursor = connection.execute(
                f"DELETE FROM items WHERE id IN ({placeholders})",
                batch,
            )
            deleted += cursor.rowcount
    invalidate_live_catalogue()
    return deleted


def vinted_items_for_retention(
    *,
    older_than_iso: str,
    limit: int = 5000,
) -> list[dict[str, Any]]:
    """Vinted rows past retention age and/or marked sold/unavailable.

    Uses two index-friendly probes instead of one OR that defeats
    idx_items_source_fetched on Postgres.
    """
    init_db()
    columns = (
        "id, source, image_url, image_path, image_preview, fetched_at, "
        "availability"
    )
    aged_sql = f"""
        SELECT {columns} FROM items
        WHERE source=? AND (fetched_at IS NULL OR fetched_at < ?)
        ORDER BY fetched_at
        LIMIT ?
    """
    sold_sql = f"""
        SELECT {columns} FROM items
        WHERE source=?
          AND fetched_at IS NOT NULL AND fetched_at >= ?
          AND (
            availability LIKE '%SoldOut%'
            OR availability LIKE '%OutOfStock%'
            OR availability LIKE '%Discontinued%'
          )
        ORDER BY fetched_at
        LIMIT ?
    """
    with db_connection() as connection:
        aged = [
            dict(row)
            for row in connection.execute(
                aged_sql, ("vinted", older_than_iso, limit)
            ).fetchall()
        ]
        remaining = max(0, limit - len(aged))
        sold = (
            [
                dict(row)
                for row in connection.execute(
                    sold_sql, ("vinted", older_than_iso, remaining)
                ).fetchall()
            ]
            if remaining
            else []
        )
    merged: dict[str, dict[str, Any]] = {}
    for row in aged + sold:
        merged[row["id"]] = row
    return list(merged.values())[:limit]


def clear_vinted_raw_json() -> int:
    """Null (or empty) stored Vinted raw payloads. Returns rows touched."""
    init_db()
    with db_connection() as connection:
        try:
            cursor = connection.execute(
                "UPDATE items SET raw_json=NULL WHERE source=? AND raw_json IS NOT NULL",
                ("vinted",),
            )
        except Exception as exc:
            if "NOT NULL" not in str(exc).upper():
                raise
            cursor = connection.execute(
                "UPDATE items SET raw_json=? WHERE source=? AND raw_json IS NOT NULL "
                "AND raw_json != ?",
                ("{}", "vinted", "{}"),
            )
        return cursor.rowcount


def clear_vinted_image_previews() -> int:
    """Drop blur-up data URLs for hotlinked Vinted rows. Returns rows touched."""
    init_db()
    with db_connection() as connection:
        cursor = connection.execute(
            "UPDATE items SET image_preview=NULL "
            "WHERE source=? AND image_preview IS NOT NULL",
            ("vinted",),
        )
        return cursor.rowcount


def total_counts() -> tuple[int, int]:
    init_db()
    with db_connection() as connection:
        total, tagged = connection.execute(
            """SELECT COUNT(*),
               SUM(CASE WHEN tags_json IS NOT NULL THEN 1 ELSE 0 END) FROM items"""
        ).fetchone()
    return int(total), int(tagged or 0)


def list_items(
    *,
    slot: str | None = None,
    gender: str | None = None,
    condition: str | None = None,
    source: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    init_db()
    clauses = [
        "tags_json IS NOT NULL",
        "(availability IS NULL OR (availability NOT LIKE '%OutOfStock' "
        "AND availability NOT LIKE '%SoldOut' "
        "AND availability NOT LIKE '%Discontinued'))",
    ]
    params: list[Any] = []
    filters = (
        ("gender_hint", gender),
        ("condition_hint", condition),
        ("source", source),
    )
    for column, value in filters:
        if value:
            clauses.append(f"{column}=?")
            params.append(value)
    if not slot:
        params.append(limit)
    sql = f"SELECT * FROM items WHERE {' AND '.join(clauses)} ORDER BY fetched_at DESC"
    if not slot:
        sql += " LIMIT ?"
    with db_connection() as connection:
        rows = connection.execute(sql, params).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        tags = json.loads(item["tags_json"])
        if slot and tags.get("slot") != slot:
            continue
        item["tags"] = tags
        result.append(item)
        if len(result) == limit:
            break
    return result


# Ranking/API catalogue payload: omit unused fat columns (description, image_path,
# tagging metadata) to cut Postgres IO and JSON response size.
_LIVE_CATALOGUE_COLUMNS = """id, source, source_url, title, brand, price_gbp, size,
    image_url, image_preview, gender_hint, condition_hint,
    availability, query, fetched_at, tags_json"""
# Each deck request loads its board's live-search items to merge into the
# catalogue; five times the deck size keeps recent live finds visible without
# scanning a board's entire live history.
LIVE_ITEMS_FOR_DECK = 250
_LIVE_CATALOGUE_FILTER = """tags_json IS NOT NULL
    AND (availability IS NULL OR
         (availability NOT LIKE '%OutOfStock'
          AND availability NOT LIKE '%SoldOut'
          AND availability NOT LIKE '%Discontinued'))"""


def _load_live_catalogue() -> list[dict[str, Any]]:
    return _live_catalogue_items()


_POSTGRES_ITEM_SLOT = "(tags_json::jsonb ->> 'slot')"
_POSTGRES_SEARCH_TEXT = "catalogue_search_text(title, brand, tags_json::jsonb)"


@contextmanager
def live_catalogue_batches(
    batch_size: int = 2000,
    *,
    slot: str | None = None,
    max_price_gbp: float | None = None,
    search: str | None = None,
):
    """Stream one catalogue snapshot, closing the transaction before model work."""
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    init_db()
    sql = f"SELECT {_LIVE_CATALOGUE_COLUMNS} FROM items WHERE {_LIVE_CATALOGUE_FILTER}"
    params: list[Any] = []
    with db_connection() as connection:
        postgres = isinstance(connection, _PostgresConnection)
        if slot is not None:
            slot_expr = _POSTGRES_ITEM_SLOT if postgres else "json_extract(tags_json, '$.slot')"
            sql += f" AND {slot_expr} = ?"
            params.append(slot)
        if max_price_gbp is not None:
            sql += " AND price_gbp <= ?"
            params.append(max_price_gbp)
        if search is not None:
            pattern = "%" + search.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
            if not postgres:
                connection.create_function(
                    "unicode_lower", 1, lambda text: text and text.lower(), deterministic=True
                )
            search_text = _POSTGRES_SEARCH_TEXT if postgres else """unicode_lower(
                title || ' ' || COALESCE(json_extract(tags_json, '$.category'), '')
                || ' ' || COALESCE((
                    SELECT group_concat(value, ' ')
                    FROM json_each(items.tags_json, '$.aesthetics')
                ), '') || ' ' || COALESCE(brand, ''))"""
            sql += f" AND {search_text} LIKE ? ESCAPE '!'"
            params.append(pattern)
        if postgres:
            cursor = connection.server_cursor()
        else:
            cursor = connection.cursor()
        try:
            if postgres:
                cursor.execute(connection._translate(sql, params), params or None)
            else:
                cursor.execute(sql, params)

            def batches():
                while rows := cursor.fetchmany(batch_size):
                    yield [_catalogue_row(row) for row in rows]

            yield batches()
        finally:
            cursor.close()


def _catalogue_row(row: Any) -> dict[str, Any]:
    """Catalogue item with `tags` parsed.

    `tags_json` is dropped: the raw string is only used when the row is written
    back, and keeping it next to the parsed dict doubles the per-item heap cost
    of the long-lived catalogue snapshots (up to 7,500 items per worker).
    """
    item = dict(row)
    item["tags"] = json.loads(item.pop("tags_json"))
    return item


def _live_catalogue_items(
    query: str | None = None, limit: int | None = None
) -> list[dict[str, Any]]:
    sql = f"SELECT {_LIVE_CATALOGUE_COLUMNS} FROM items WHERE {_LIVE_CATALOGUE_FILTER}"
    params = ()
    if query is not None:
        sql += " AND query=?"
        params = (query,)
    sql += " ORDER BY fetched_at DESC"
    if limit is not None:
        sql += " LIMIT ?"
        params = (*params, int(limit))
    with db_connection() as connection:
        rows = connection.execute(sql, params).fetchall()
    return [_catalogue_row(row) for row in rows]


def profile_live_items(profile_id: str) -> list[dict[str, Any]]:
    """This board's own live-search items, newest first, capped for deck use.

    Only `cache_swr` refreshes need the whole set; every request path that calls
    this (deck, swap) ranks a bounded window, so an unbounded per-request scan
    of a board's whole live history is pure waste.
    """
    init_db()
    return _live_catalogue_items(f"live:{profile_id}", limit=LIVE_ITEMS_FOR_DECK)


def _load_deck_catalogue() -> list[dict[str, Any]]:
    postgres = bool(os.getenv("QUENYA_DATABASE_URL"))
    if postgres:
        slot = "tags_json::jsonb ->> 'slot'"
        condition = "tags_json::jsonb -> 'condition'"
        secondhand = f"""{condition} = '"second-hand"'::jsonb OR (
            source='vinted' AND COALESCE({condition}, 'null'::jsonb)
            IN ('null'::jsonb, '""'::jsonb, 'false'::jsonb, '0'::jsonb,
                '[]'::jsonb, '{{}}'::jsonb))"""
        collation = '"C"'
    else:
        slot = "json_extract(tags_json, '$.slot')"
        condition = "json_extract(tags_json, '$.condition')"
        secondhand = f"""{condition} = 'second-hand' OR (source='vinted' AND (
            {condition} IS NULL
            OR (json_type(tags_json, '$.condition') = 'text' AND {condition} = '')
            OR (json_type(tags_json, '$.condition') IN ('false', 'integer', 'real')
                AND {condition} = 0)
            OR (json_type(tags_json, '$.condition') IN ('array', 'object')
                AND NOT EXISTS (SELECT 1 FROM json_each(tags_json, '$.condition')))))"""
        collation = "BINARY"
    order = f"fetched_at DESC, id COLLATE {collation} ASC"
    columns = ", ".join(f"i.{column.strip()}" for column in _LIVE_CATALOGUE_COLUMNS.split(","))
    with db_connection() as connection:
        rows = connection.execute(
            f"""WITH classified AS MATERIALIZED (
                SELECT id, fetched_at, CASE
                    WHEN {slot} IN ('bag', 'accessory') THEN 2
                    WHEN {secondhand} THEN 0 ELSE 1 END AS bucket
                FROM items WHERE {_LIVE_CATALOGUE_FILTER}
            ), secondhand AS (
                SELECT * FROM classified WHERE bucket=0 ORDER BY {order} LIMIT ?
            ), new AS (
                SELECT * FROM classified WHERE bucket=1 ORDER BY {order}
                LIMIT (SELECT ? - COUNT(*) FROM secondhand)
            ), extras AS (
                SELECT * FROM classified WHERE bucket=2 ORDER BY {order} LIMIT ?
            ), selected AS (
                SELECT * FROM secondhand UNION ALL SELECT * FROM new
                UNION ALL SELECT * FROM extras
            )
            SELECT {columns} FROM selected s JOIN items i ON i.id=s.id
            ORDER BY s.bucket, s.fetched_at DESC, s.id COLLATE {collation} ASC""",
            (DECK_SECONDHAND_LIMIT, DECK_CANDIDATE_LIMIT, DECK_ACCESSORY_LIMIT),
        ).fetchall()
    return [_catalogue_row(row) for row in rows]


class _CatalogueCache:
    def __init__(self, name: str):
        self.name = name
        self.lock = Lock()
        self.items: list[dict[str, Any]] | None = None
        self.expires_at = 0.0
        self.refreshing = False
        self.generation = 0

    def _refresh(self, load: Callable, generation: int) -> None:
        try:
            items = load()
        except Exception:
            logger.exception("Failed to refresh %s", self.name)
        else:
            with self.lock:
                if generation == self.generation:
                    self.items = items
                    self.expires_at = monotonic() + QUENYA_CATALOGUE_TTL_S
        finally:
            with self.lock:
                self.refreshing = False

    def invalidate(self) -> None:
        with self.lock:
            self.items = None
            self.expires_at = 0.0
            self.generation += 1

    def get(self, load: Callable, select: Callable | None = None) -> list[dict[str, Any]]:
        """Return a shallow copy of the matching rows.

        One `dict.copy()` per row is cheap and stops callers from mutating the
        long-lived snapshot; re-parsing tags or re-copying the whole catalogue
        per request is not.
        """
        init_db()
        with self.lock:
            if self.items is None:
                self.items = load()
                self.expires_at = monotonic() + QUENYA_CATALOGUE_TTL_S
            elif monotonic() >= self.expires_at and not self.refreshing:
                self.refreshing = True
                try:
                    Thread(
                        target=self._refresh,
                        args=(load, self.generation),
                        daemon=True,
                        name=f"{self.name.replace(' ', '-')}-refresh",
                    ).start()
                except Exception:
                    self.refreshing = False
                    logger.exception("Failed to start %s refresh", self.name)
            selected = select(self.items) if select is not None else self.items
            return [dict(item) for item in selected]


_LIVE_CATALOGUE = _CatalogueCache("live catalogue")
_DECK_CATALOGUE = _CatalogueCache("deck catalogue")


def invalidate_live_catalogue() -> None:
    _LIVE_CATALOGUE.invalidate()
    _DECK_CATALOGUE.invalidate()


def live_catalogue(
    *, select: Callable[[list[dict[str, Any]]], list[dict[str, Any]]] | None = None
) -> list[dict[str, Any]]:
    """Return shallow copies; selectors must not mutate the cached snapshot."""
    return _LIVE_CATALOGUE.get(_load_live_catalogue, select)


def deck_catalogue() -> list[dict[str, Any]]:
    return _DECK_CATALOGUE.get(_load_deck_catalogue)


def catalogue_brands(*, query: str | None = None, limit: int = 40) -> list[str]:
    """Distinct non-empty brands from the live tagged catalogue (typeahead)."""
    init_db()
    limit = max(1, min(int(limit), 100))
    needle = (query or "").strip().lower()
    params: list[Any] = []
    where = (
        f"{_LIVE_CATALOGUE_FILTER} AND brand IS NOT NULL AND TRIM(brand) != ''"
    )
    if needle:
        where += " AND LOWER(brand) LIKE ?"
        params.append(f"%{needle}%")
    params.append(limit)
    order = (
        "ORDER BY LOWER(brand) ASC"
        if os.getenv("QUENYA_DATABASE_URL")
        else "ORDER BY brand COLLATE NOCASE ASC"
    )
    sql = f"SELECT brand FROM (SELECT DISTINCT brand FROM items WHERE {where}) b {order} LIMIT ?"
    with db_connection() as connection:
        rows = connection.execute(sql, params).fetchall()
    brands: list[str] = []
    seen: set[str] = set()
    for row in rows:
        brand = " ".join(str(row["brand"]).split()).strip()
        key = brand.casefold()
        if not brand or key in seen:
            continue
        seen.add(key)
        brands.append(brand)
    return brands


def items_for_embedding(limit: int = 100000) -> list[dict[str, Any]]:
    init_db()
    with db_connection() as connection:
        rows = connection.execute(
            "SELECT * FROM items ORDER BY fetched_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(row) for row in rows]


def items_missing_embeddings(limit: int) -> list[dict[str, Any]]:
    init_db()
    postgres = bool(os.getenv("QUENYA_DATABASE_URL"))
    image_field = "e.img::text AS _emb_img" if postgres else "e.img AS _emb_img"
    text_field = "e.txt::text AS _emb_txt" if postgres else "e.txt AS _emb_txt"
    with db_connection() as connection:
        rows = connection.execute(
            f"""SELECT i.*, {image_field}, {text_field}
                FROM items AS i
                LEFT JOIN item_embeddings AS e
                  ON e.item_id=i.id AND e.model='clip32'
                WHERE e.item_id IS NULL OR e.img IS NULL OR e.txt IS NULL
                ORDER BY i.fetched_at DESC LIMIT ?""",
            (limit,),
        ).fetchall()
    items = [dict(row) for row in rows]
    for item in items:
        item["_emb_img"] = _vector_value(item["_emb_img"])
        item["_emb_txt"] = _vector_value(item["_emb_txt"])
    return items


def model_stats() -> list[dict[str, Any]]:
    """Aggregate llm_calls in SQL; only fetch recent request ids per task."""
    init_db()
    postgres = bool(os.getenv("QUENYA_DATABASE_URL"))
    with db_connection() as connection:
        if postgres:
            summary_rows = connection.execute(
                """SELECT task,
                          COUNT(*)::int AS calls,
                          SUM(CASE WHEN ok THEN 1 ELSE 0 END)::int AS ok,
                          SUM(CASE WHEN NOT ok THEN 1 ELSE 0 END)::int AS failed,
                          COALESCE(SUM(COALESCE(prompt_tokens, 0)
                                       + COALESCE(completion_tokens, 0)), 0)::int
                              AS total_tokens,
                          percentile_cont(0.5) WITHIN GROUP
                              (ORDER BY latency_ms) AS p50_latency_ms,
                          percentile_cont(0.95) WITHIN GROUP
                              (ORDER BY latency_ms) AS p95_latency_ms
                   FROM llm_calls
                   GROUP BY task
                   ORDER BY task"""
            ).fetchall()
            recent_rows = connection.execute(
                """SELECT task, request_id FROM (
                       SELECT task, request_id, created_at,
                              ROW_NUMBER() OVER (
                                  PARTITION BY task ORDER BY created_at DESC
                              ) AS rn
                       FROM llm_calls
                   ) ranked
                   WHERE rn <= 5
                   ORDER BY task, rn"""
            ).fetchall()
        else:
            summary_rows = connection.execute(
                """SELECT task,
                          COUNT(*) AS calls,
                          SUM(CASE WHEN ok THEN 1 ELSE 0 END) AS ok,
                          SUM(CASE WHEN NOT ok THEN 1 ELSE 0 END) AS failed,
                          COALESCE(SUM(COALESCE(prompt_tokens, 0)
                                       + COALESCE(completion_tokens, 0)), 0)
                              AS total_tokens
                   FROM llm_calls
                   GROUP BY task
                   ORDER BY task"""
            ).fetchall()
            # SQLite has no percentile_cont; sample latencies per task cheaply.
            latency_rows = connection.execute(
                "SELECT task, latency_ms FROM llm_calls ORDER BY task, created_at DESC"
            ).fetchall()
            recent_rows = connection.execute(
                """SELECT task, request_id FROM llm_calls
                   ORDER BY created_at DESC"""
            ).fetchall()

    recent_by_task: dict[str, list[str]] = {}
    for row in recent_rows:
        bucket = recent_by_task.setdefault(row["task"], [])
        if len(bucket) < 5:
            bucket.append(row["request_id"])

    if postgres:
        return [
            {
                "task": row["task"],
                "calls": int(row["calls"]),
                "ok": int(row["ok"] or 0),
                "failed": int(row["failed"] or 0),
                "p50_latency_ms": int(round(row["p50_latency_ms"] or 0)),
                "p95_latency_ms": int(round(row["p95_latency_ms"] or 0)),
                "total_tokens": int(row["total_tokens"] or 0),
                "calls_toward_training": int(row["ok"] or 0),
                "first_training_at": 25,
                "last_request_ids": recent_by_task.get(row["task"], []),
            }
            for row in summary_rows
        ]

    latencies_by_task: dict[str, list[int]] = {}
    for row in latency_rows:
        latencies_by_task.setdefault(row["task"], []).append(int(row["latency_ms"]))

    return [
        {
            "task": row["task"],
            "calls": int(row["calls"]),
            "ok": int(row["ok"] or 0),
            "failed": int(row["failed"] or 0),
            "p50_latency_ms": _percentile(
                sorted(latencies_by_task.get(row["task"], [])), 0.5
            ),
            "p95_latency_ms": _percentile(
                sorted(latencies_by_task.get(row["task"], [])), 0.95
            ),
            "total_tokens": int(row["total_tokens"] or 0),
            "calls_toward_training": int(row["ok"] or 0),
            "first_training_at": 25,
            "last_request_ids": recent_by_task.get(row["task"], []),
        }
        for row in summary_rows
    ]


def _percentile(values: list[int], quantile: float) -> int:
    if not values:
        return 0
    if quantile == 0.5:
        return round(statistics.median(values))
    return values[min(len(values) - 1, max(0, math.ceil(len(values) * quantile) - 1))]


def create_profile(
    profile_id: str,
    brief: dict[str, Any],
    *,
    kind: str = "user",
    active: bool = True,
    label: str = "Your style",
    context: str = "other",
    owner_id: str | None = None,
    ranker_arm: str | None = None,
) -> None:
    init_db()
    if ranker_arm is None:
        from app.embedding_ranker import fallback_arm

        ranker_arm = fallback_arm(profile_id)
    with db_connection() as connection:
        if kind == "user" and active:
            connection.execute(
                "UPDATE profiles SET active=0 WHERE kind='user' AND active=1 "
                + ("AND owner_id=?" if owner_id is not None else ""),
                (owner_id,) if owner_id is not None else (),
            )
        connection.execute(
            """INSERT INTO profiles
               (id, brief_json, created_at, kind, active, owner_id, ranker_arm)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                profile_id,
                json.dumps(brief, ensure_ascii=False, separators=(",", ":")),
                now_iso(),
                kind,
                int(active),
                owner_id,
                ranker_arm,
            ),
        )
        connection.execute(
            "UPDATE profiles SET label=?, context=?, updated_at=? WHERE id=?",
            (label, context, now_iso(), profile_id),
        )
    _maybe_embed_brief(profile_id, brief)


def update_profile_brief(profile_id: str, brief: dict[str, Any]) -> None:
    with db_connection() as connection:
        connection.execute(
            "UPDATE profiles SET brief_json=?, updated_at=? WHERE id=?",
            (json.dumps(brief, ensure_ascii=False, separators=(",", ":")), now_iso(), profile_id),
        )
    _maybe_embed_brief(profile_id, brief)


def _vector_string(vector) -> str | None:
    if vector is None:
        return None
    import numpy as np

    values = np.asarray(vector, dtype=np.float32).reshape(-1)
    return "[" + ",".join(format(float(value), ".8g") for value in values) + "]"


def _vector_value(value):
    if value is None:
        return None
    import numpy as np

    if isinstance(value, memoryview):
        value = value.tobytes()
    if isinstance(value, bytes):
        return np.frombuffer(value, dtype=np.float32).copy()
    if isinstance(value, str):
        value = json.loads(value)
    return np.asarray(value, dtype=np.float32)


def store_item_embedding(
    item_id: str, model: str, img, txt, mix, connection=None
) -> None:
    if connection is None:
        init_db()
    if connection is not None:
        import sqlite3

        if isinstance(connection, _PostgresConnection):
            sql = """INSERT INTO item_embeddings(item_id, model, img, txt, mix, updated_at)
                     VALUES (?, ?, ?::vector, ?::vector, ?::vector, ?)
                     ON CONFLICT(item_id) DO UPDATE SET model=excluded.model,
                     img=excluded.img, txt=excluded.txt, mix=excluded.mix,
                     updated_at=excluded.updated_at"""
            values = (
                item_id, model, _vector_string(img), _vector_string(txt),
                _vector_string(mix), now_iso(),
            )
            connection.execute(sql, values)
        elif isinstance(connection, sqlite3.Connection):
            import numpy as np

            def blob(value):
                return None if value is None else np.asarray(value, dtype=np.float32).tobytes()

            connection.execute(
                """INSERT INTO item_embeddings(item_id, model, img, txt, mix, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(item_id) DO UPDATE SET model=excluded.model,
                   img=excluded.img, txt=excluded.txt, mix=excluded.mix,
                   updated_at=excluded.updated_at""",
                (item_id, model, blob(img), blob(txt), blob(mix), now_iso()),
            )
        else:
            sql = """INSERT INTO quenya.item_embeddings
                     (item_id, model, img, txt, mix, updated_at)
                     VALUES (%s, %s, %s::extensions.vector, %s::extensions.vector,
                             %s::extensions.vector, %s)
                     ON CONFLICT(item_id) DO UPDATE SET model=excluded.model,
                     img=excluded.img, txt=excluded.txt, mix=excluded.mix,
                     updated_at=excluded.updated_at"""
            connection.execute(
                sql,
                (
                    item_id, model, _vector_string(img), _vector_string(txt),
                    _vector_string(mix), now_iso(),
                ),
            )
        return
    if os.getenv("QUENYA_DATABASE_URL"):
        sql = """INSERT INTO item_embeddings(item_id, model, img, txt, mix, updated_at)
                 VALUES (?, ?, ?::vector, ?::vector, ?::vector, ?)
                 ON CONFLICT(item_id) DO UPDATE SET model=excluded.model,
                 img=excluded.img, txt=excluded.txt, mix=excluded.mix,
                 updated_at=excluded.updated_at"""
        values = (
            item_id, model, _vector_string(img), _vector_string(txt),
            _vector_string(mix), now_iso(),
        )
    else:
        import numpy as np

        def blob(value):
            return None if value is None else np.asarray(value, dtype=np.float32).tobytes()

        sql = """INSERT INTO item_embeddings(item_id, model, img, txt, mix, updated_at)
                 VALUES (?, ?, ?, ?, ?, ?)
                 ON CONFLICT(item_id) DO UPDATE SET model=excluded.model,
                 img=excluded.img, txt=excluded.txt, mix=excluded.mix,
                 updated_at=excluded.updated_at"""
        values = (item_id, model, blob(img), blob(txt), blob(mix), now_iso())
    with db_connection() as connection:
        connection.execute(sql, values)


def item_embedding_map() -> dict[str, dict[str, Any]]:
    init_db()
    postgres = bool(os.getenv("QUENYA_DATABASE_URL"))
    fields = "img::text, txt::text, mix::text" if postgres else "img, txt, mix"
    with db_connection() as connection:
        rows = connection.execute(
            f"SELECT item_id, {fields} FROM item_embeddings WHERE model='clip32'"
        ).fetchall()
    return {
        row["item_id"]: {
            key: _vector_value(row[key])
            for key in ("img", "txt", "mix")
        }
        for row in rows
    }


def item_mix_vectors(item_ids: list[str]) -> dict[str, dict[str, Any]]:
    init_db()
    item_ids = list(dict.fromkeys(item_ids))
    if not item_ids:
        return {}

    vectors = {}
    missing_ids = []
    now = monotonic()
    with _ITEM_MIX_VECTOR_CACHE_LOCK:
        for item_id in item_ids:
            cached = _ITEM_MIX_VECTOR_CACHE.get(item_id)
            if cached is None:
                missing_ids.append(item_id)
                continue
            vector, expires_at = cached
            if (
                vector is _ITEM_MIX_VECTOR_MISSING
                and expires_at is not None
                and now >= expires_at
            ):
                del _ITEM_MIX_VECTOR_CACHE[item_id]
                missing_ids.append(item_id)
                continue
            _ITEM_MIX_VECTOR_CACHE.move_to_end(item_id)
            if vector is not _ITEM_MIX_VECTOR_MISSING:
                vectors[item_id] = {"mix": vector}

    if not missing_ids:
        return vectors

    postgres = bool(os.getenv("QUENYA_DATABASE_URL"))
    with db_connection() as connection:
        if postgres:
            rows = connection.execute(
                """SELECT item_id, mix::text AS mix FROM item_embeddings
                   WHERE model='clip32' AND item_id = ANY(?) AND mix IS NOT NULL""",
                (missing_ids,),
            ).fetchall()
        else:
            rows = connection.execute(
                """SELECT item_id, mix FROM item_embeddings
                   WHERE model='clip32'
                   AND item_id IN (SELECT value FROM json_each(?))
                   AND mix IS NOT NULL""",
                (json.dumps(missing_ids, separators=(",", ":")),),
            ).fetchall()
    fetched = {
        row["item_id"]: _vector_value(row["mix"])
        for row in rows
    }

    now = monotonic()
    with _ITEM_MIX_VECTOR_CACHE_LOCK:
        for item_id in missing_ids:
            vector = fetched.get(item_id)
            if vector is None:
                vector = _ITEM_MIX_VECTOR_MISSING
            expires_at = (
                now + _ITEM_MIX_VECTOR_MISSING_TTL_S
                if vector is _ITEM_MIX_VECTOR_MISSING
                else None
            )
            _ITEM_MIX_VECTOR_CACHE[item_id] = (vector, expires_at)
            _ITEM_MIX_VECTOR_CACHE.move_to_end(item_id)
            if vector is not _ITEM_MIX_VECTOR_MISSING:
                vectors[item_id] = {"mix": vector}
        while len(_ITEM_MIX_VECTOR_CACHE) > _ITEM_MIX_VECTOR_CACHE_MAX_ENTRIES:
            _ITEM_MIX_VECTOR_CACHE.popitem(last=False)
    return vectors


def nearest_item_mix(
    query, eligible_ids: list[str], k: int = 400, *,
    vectors: dict[str, dict[str, Any]] | None = None,
) -> list[tuple[str, Any]]:
    init_db()
    eligible_ids = list(dict.fromkeys(eligible_ids))
    if not eligible_ids or k < 1:
        return []
    if os.getenv("QUENYA_DATABASE_URL"):
        with db_connection() as connection:
            rows = connection.execute(
                """SELECT item_id, mix::text AS mix FROM item_embeddings
                   WHERE model='clip32' AND item_id = ANY(?) AND mix IS NOT NULL
                   ORDER BY mix <#> ?::vector LIMIT ?""",
                (eligible_ids, _vector_string(query), k),
            ).fetchall()
        return [(row["item_id"], _vector_value(row["mix"])) for row in rows]

    import numpy as np

    vectors = vectors if vectors is not None else item_mix_vectors(eligible_ids)
    if not vectors:
        return []
    ids = [
        item_id
        for item_id in eligible_ids
        if (vectors.get(item_id) or {}).get("mix") is not None
    ]
    if not ids:
        return []
    matrix = np.asarray(
        [vectors[item_id]["mix"] for item_id in ids], dtype=np.float32
    )
    similarities = matrix @ np.asarray(query, dtype=np.float32)
    indexes = np.argsort(-similarities, kind="stable")[:k]
    return [(ids[index], matrix[index]) for index in indexes]


def random_item_mix_vectors(limit: int = 3000):
    """Sample mix vectors without a full-table ORDER BY random() on Postgres."""
    init_db()
    with db_connection() as connection:
        if os.getenv("QUENYA_DATABASE_URL"):
            # Rotate a stable window hourly so the sample refreshes without
            # sorting the whole embedding table by random().
            total = connection.execute(
                "SELECT COUNT(*) FROM item_embeddings "
                "WHERE model='clip32' AND mix IS NOT NULL"
            ).fetchone()[0]
            if not total:
                return []
            hour = int(wall_time() // 3600)
            start = (hour * 7919) % max(1, int(total))
            rows = connection.execute(
                """SELECT mix::text AS mix FROM item_embeddings
                   WHERE model='clip32' AND mix IS NOT NULL
                   ORDER BY item_id
                   OFFSET ? LIMIT ?""",
                (start, limit),
            ).fetchall()
            if len(rows) < limit and start > 0:
                extra = connection.execute(
                    """SELECT mix::text AS mix FROM item_embeddings
                       WHERE model='clip32' AND mix IS NOT NULL
                       ORDER BY item_id
                       LIMIT ?""",
                    (limit - len(rows),),
                ).fetchall()
                rows = list(rows) + list(extra)
        else:
            rows = connection.execute(
                "SELECT mix FROM item_embeddings WHERE model='clip32' "
                "AND mix IS NOT NULL ORDER BY RANDOM() LIMIT ?",
                (limit,),
            ).fetchall()
    return [_vector_value(row["mix"]) for row in rows if row["mix"] is not None]


def store_profile_embedding(profile_id: str, model: str, brief, brief_hash: str) -> None:
    init_db()
    if os.getenv("QUENYA_DATABASE_URL"):
        sql = """INSERT INTO profile_embeddings(profile_id, model, brief, brief_hash, updated_at)
                 VALUES (?, ?, ?::vector, ?, ?) ON CONFLICT(profile_id) DO UPDATE SET
                 model=excluded.model, brief=excluded.brief,
                 brief_hash=excluded.brief_hash, updated_at=excluded.updated_at"""
        values = (profile_id, model, _vector_string(brief), brief_hash, now_iso())
    else:
        import numpy as np

        value = None if brief is None else np.asarray(brief, dtype=np.float32).tobytes()
        sql = """INSERT INTO profile_embeddings(profile_id, model, brief, brief_hash, updated_at)
                 VALUES (?, ?, ?, ?, ?) ON CONFLICT(profile_id) DO UPDATE SET
                 model=excluded.model, brief=excluded.brief,
                 brief_hash=excluded.brief_hash, updated_at=excluded.updated_at"""
        values = (profile_id, model, value, brief_hash, now_iso())
    with db_connection() as connection:
        connection.execute(sql, values)


def profile_embedding(profile_id: str):
    init_db()
    field = "brief::text AS brief" if os.getenv("QUENYA_DATABASE_URL") else "brief"
    with db_connection() as connection:
        row = connection.execute(
            f"SELECT {field} FROM profile_embeddings WHERE profile_id=? AND model='clip32'",
            (profile_id,),
        ).fetchone()
    return _vector_value(row["brief"]) if row else None


def get_or_assign_ranker_arm(profile_id: str, fallback: str) -> str:
    init_db()
    with db_connection() as connection:
        row = connection.execute(
            "SELECT ranker_arm FROM profiles WHERE id=?", (profile_id,)
        ).fetchone()
        arm = (row["ranker_arm"] if row else None) or fallback
        if row and not row["ranker_arm"]:
            connection.execute(
                "UPDATE profiles SET ranker_arm=? WHERE id=?", (arm, profile_id)
            )
    return arm


def next_deck_request(profile_id: str) -> int:
    init_db()
    with db_connection() as connection:
        connection.execute(
            "UPDATE profiles SET deck_request_count=deck_request_count+1 WHERE id=?",
            (profile_id,),
        )
        row = connection.execute(
            "SELECT deck_request_count FROM profiles WHERE id=?", (profile_id,)
        ).fetchone()
    return int(row["deck_request_count"]) if row else 0


def profile_swipes(profile_id: str) -> list[dict[str, Any]]:
    init_db()
    with db_connection() as connection:
        rows = connection.execute(
            "SELECT item_id, liked FROM swipes WHERE profile_id=? ORDER BY created_at, id",
            (profile_id,),
        ).fetchall()
    return [{"item_id": row["item_id"], "liked": bool(row["liked"])} for row in rows]


def profile_swipe_items(
    profile_id: str,
) -> list[tuple[dict[str, Any], bool]]:
    init_db()
    with db_connection() as connection:
        rows = connection.execute(
            """SELECT i.*, s.liked FROM swipes AS s
               JOIN items AS i ON i.id=s.item_id
               WHERE s.profile_id=? ORDER BY s.created_at, s.id""",
            (profile_id,),
        ).fetchall()
    latest = {}
    for row in rows:
        item = dict(row)
        liked = bool(item.pop("liked"))
        latest[item["id"]] = (item, liked)
    return list(latest.values())


def recent_deck_item_ids(profile_id: str, limit: int = 5) -> list[str]:
    init_db()
    with db_connection() as connection:
        rows = connection.execute(
            """SELECT item_id FROM deck_events WHERE profile_id=?
               ORDER BY created_at DESC, position DESC LIMIT ?""",
            (profile_id, limit),
        ).fetchall()
    return [row["item_id"] for row in reversed(rows)]


def record_deck_events(events: list[dict[str, Any]]) -> None:
    if not events:
        return
    init_db()
    fields = (
        "id", "profile_id", "item_id", "arm", "policy",
        "position", "score", "created_at",
    )
    with db_connection() as connection:
        # One executable round trip for the whole deck instead of one per card.
        connection.executemany(
            """INSERT INTO deck_events
               (id, profile_id, item_id, arm, policy, position, score, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [tuple(event[key] for key in fields) for event in events],
        )


def set_profile_label(profile_id: str, label: str) -> None:
    with db_connection() as connection:
        connection.execute(
            "UPDATE profiles SET label=?, updated_at=? WHERE id=?",
            (label, now_iso(), profile_id),
        )


def activate_profile(
    profile_id: str, *, kind: str = "user", owner_id: str | None = None
) -> dict[str, Any] | None:
    init_db()
    with db_connection() as connection:
        query = "SELECT id FROM profiles WHERE id=? AND kind=?"
        params: list[Any] = [profile_id, kind]
        if kind == "user" and owner_id is not None:
            query += " AND owner_id=?"
            params.append(owner_id)
        row = connection.execute(query, params).fetchone()
        if not row:
            return None
        if kind == "user" and owner_id is not None:
            connection.execute(
                "UPDATE profiles SET active=0 WHERE kind=? AND owner_id=?",
                (kind, owner_id),
            )
        else:
            connection.execute("UPDATE profiles SET active=0 WHERE kind=?", (kind,))
        connection.execute(
            "UPDATE profiles SET active=1, updated_at=? WHERE id=?",
            (now_iso(), profile_id),
        )
    return get_profile(profile_id, kind=kind)


def profile_count(kind: str = "user", owner_id: str | None = None) -> int:
    init_db()
    query = "SELECT COUNT(*) FROM profiles WHERE kind=?"
    params: list[Any] = [kind]
    if kind == "user" and owner_id is not None:
        query += " AND owner_id=?"
        params.append(owner_id)
    with db_connection() as connection:
        return connection.execute(query, params).fetchone()[0]


def profile_board_summaries(
    kind: str = "user", owner_id: str | None = None
) -> list[dict[str, Any]]:
    init_db()
    owner_filter = " AND owner_id=?" if kind == "user" and owner_id is not None else ""
    params: list[Any] = [kind]
    if owner_filter:
        params.append(owner_id)
    with db_connection() as connection:
        rows = connection.execute(
            f"""WITH selected_profiles AS (
                SELECT id, label, context, active, brief_json, created_at, updated_at
                FROM profiles WHERE kind=?{owner_filter}
            ), versions AS (
                SELECT profile_id, MAX(version) AS version FROM taste_versions
                WHERE profile_id IN (SELECT id FROM selected_profiles)
                GROUP BY profile_id
            ), swipe_counts AS (
                SELECT profile_id, COUNT(*) AS total FROM swipes
                WHERE profile_id IN (SELECT id FROM selected_profiles)
                GROUP BY profile_id
            ), outfit_counts AS (
                SELECT profile_id, COUNT(*) AS total FROM outfits
                WHERE profile_id IN (SELECT id FROM selected_profiles)
                GROUP BY profile_id
            ), upload_counts AS (
                SELECT profile_id, COUNT(*) AS total FROM uploads
                WHERE profile_id IN (SELECT id FROM selected_profiles)
                GROUP BY profile_id
            )
            SELECT p.id, p.label, p.context, p.active, p.brief_json,
                   COALESCE(v.version, 0) AS version,
                   COALESCE(s.total, 0) AS swipes,
                   COALESCE(o.total, 0) AS outfits,
                   COALESCE(u.total, 0) AS uploads
            FROM selected_profiles p
            LEFT JOIN versions v ON v.profile_id=p.id
            LEFT JOIN swipe_counts s ON s.profile_id=p.id
            LEFT JOIN outfit_counts o ON o.profile_id=p.id
            LEFT JOIN upload_counts u ON u.profile_id=p.id
            ORDER BY COALESCE(p.updated_at, p.created_at) DESC, p.created_at DESC""",
            params,
        ).fetchall()
    return [
        {
            "id": row["id"],
            "label": row["label"],
            "context": row["context"],
            "active": bool(row["active"]),
            "brief": json.loads(row["brief_json"]),
            "version": row["version"],
            "counts": {key: row[key] for key in ("swipes", "outfits", "uploads")},
        }
        for row in rows
    ]


def profile_boards(kind: str = "user", owner_id: str | None = None) -> list[dict[str, Any]]:
    init_db()
    with db_connection() as connection:
        query = """SELECT * FROM profiles WHERE kind=?"""
        params: list[Any] = [kind]
        if kind == "user" and owner_id is not None:
            query += " AND owner_id=?"
            params.append(owner_id)
        query += " ORDER BY COALESCE(updated_at, created_at) DESC, created_at DESC"
        rows = connection.execute(query, params).fetchall()
        # One query for every board's newest taste instead of one per board;
        # profile_json is the only column the caller needs.
        taste_rows = connection.execute(
            """SELECT profile_id, version, profile_json,
                      ROW_NUMBER() OVER (
                          PARTITION BY profile_id ORDER BY version DESC
                      ) AS rank
               FROM taste_versions"""
        ).fetchall()
    latest_by_board = {}
    for row in taste_rows:
        if row["rank"] != 1:
            continue
        latest_by_board[row["profile_id"]] = (
            row["version"],
            json.loads(row["profile_json"]),
        )
    boards = []
    for row in rows:
        board = dict(row)
        board["brief"] = json.loads(board.pop("brief_json"))
        version, taste = latest_by_board.get(board["id"], (0, None))
        board["version"] = version
        board["taste"] = taste
        boards.append(board)
    return boards


def create_route(
    profile_kind: str,
    input_kind: str,
    input_text: str,
    output: dict[str, Any],
    request_id: str | None,
    chosen_board_id: str | None,
    owner_id: str | None = None,
) -> str:
    route_id = uuid.uuid4().hex
    with db_connection() as connection:
        connection.execute(
            """INSERT INTO routes
               (id, profile_kind, input_kind, input_text, output_json, request_id,
                chosen_board_id, created_at, owner_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                route_id, profile_kind, input_kind, input_text,
                json.dumps(output, ensure_ascii=False), request_id,
                chosen_board_id, now_iso(), owner_id,
            ),
        )
    return route_id


def get_route(
    route_id: str, *, kind: str = "user", owner_id: str | None = None
) -> dict[str, Any] | None:
    init_db()
    with db_connection() as connection:
        query = "SELECT * FROM routes WHERE id=? AND profile_kind=?"
        params: list[Any] = [route_id, kind]
        if owner_id is not None:
            query += " AND owner_id=?"
            params.append(owner_id)
        row = connection.execute(query, params).fetchone()
    if not row:
        return None
    result = dict(row)
    result["output"] = json.loads(result.pop("output_json"))
    if result.get("corrected_to_json"):
        result["corrected_to"] = json.loads(result["corrected_to_json"])
    return result


def corrected_routes(
    kind: str = "user", limit: int = 8, owner_id: str | None = None
) -> list[dict[str, Any]]:
    init_db()
    with db_connection() as connection:
        query = """SELECT input_text, corrected_to_json FROM routes
                   WHERE profile_kind=? AND corrected=1"""
        params: list[Any] = [kind]
        if owner_id is not None:
            query += " AND owner_id=?"
            params.append(owner_id)
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        rows = connection.execute(
            query,
            params,
        ).fetchall()
    return [
        {
            "input_text": row["input_text"],
            "corrected_to": json.loads(row["corrected_to_json"] or "{}"),
        }
        for row in rows
    ]


def correct_route(
    route_id: str,
    correction: dict[str, Any],
    *,
    kind: str = "user",
    owner_id: str | None = None,
) -> None:
    with db_connection() as connection:
        query = (
            "UPDATE routes SET corrected=1, corrected_to_json=?, chosen_board_id=? "
            "WHERE id=? AND profile_kind=?"
        )
        params: list[Any] = [
            json.dumps(correction, ensure_ascii=False),
            correction.get("board_id"),
            route_id,
            kind,
        ]
        if owner_id is not None:
            query += " AND owner_id=?"
            params.append(owner_id)
        connection.execute(
            query,
            params,
        )


def assign_upload(upload_id: str, profile_id: str, owner_id: str | None = None) -> None:
    with db_connection() as connection:
        query = "UPDATE uploads SET profile_id=? WHERE id=?"
        params: list[Any] = [profile_id, upload_id]
        if owner_id is not None:
            query += " AND owner_id=?"
            params.append(owner_id)
        connection.execute(query, params)


def get_upload(upload_id: str, owner_id: str | None = None) -> dict[str, Any] | None:
    init_db()
    with db_connection() as connection:
        query = "SELECT * FROM uploads WHERE id=?"
        params: list[Any] = [upload_id]
        if owner_id is not None:
            query += " AND owner_id=?"
            params.append(owner_id)
        row = connection.execute(query, params).fetchone()
    if not row:
        return None
    result = dict(row)
    result["read"] = json.loads(result.pop("read_json") or "{}")
    return result


def route_for_upload(
    upload_id: str, kind: str = "user", owner_id: str | None = None
) -> dict[str, Any] | None:
    init_db()
    owner_filter = "" if owner_id is None else " AND owner_id=?"
    owner_params: tuple[Any, ...] = () if owner_id is None else (owner_id,)
    with db_connection() as connection:
        postgres = isinstance(connection, _PostgresConnection)
        output_filter = (
            "output_json::jsonb ->> 'upload_id' = ?" if postgres
            else "json_extract(output_json, '$.upload_id') = ?"
        )
        # Match in SQL: these tables keep every photo the user has ever filed,
        # and parsing each output_json to find one is unbounded work.
        row = connection.execute(
            f"""SELECT * FROM routes
                WHERE profile_kind=? AND input_kind='photo'
                  AND {output_filter}{owner_filter}
                ORDER BY created_at DESC LIMIT 1""",
            (kind, upload_id, *owner_params),
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["output"] = json.loads(result["output_json"])
    return result


def remove_pending_brief_correction(profile_id: str, route_id: str) -> None:
    with db_connection() as connection:
        connection.execute(
            """DELETE FROM corrections WHERE profile_id=? AND kind='brief'
               AND target_id=? AND consumed_version IS NULL""",
            (profile_id, route_id),
        )


def merge_profile_data(source_id: str, target_id: str) -> None:
    with db_connection() as connection:
        for table in ("swipes", "outfits", "corrections", "uploads"):
            connection.execute(
                f"UPDATE {table} SET profile_id=? WHERE profile_id=?",
                (target_id, source_id),
            )
        connection.execute("DELETE FROM taste_versions WHERE profile_id=?", (source_id,))
        connection.execute("DELETE FROM profiles WHERE id=?", (source_id,))


def get_profile(profile_id: str, *, kind: str | None = None) -> dict[str, Any] | None:
    init_db()
    query = "SELECT * FROM profiles WHERE id=?"
    params: list[Any] = [profile_id]
    if kind:
        query += " AND kind=?"
        params.append(kind)
    with db_connection() as connection:
        row = connection.execute(query, params).fetchone()
    if not row:
        return None
    result = dict(row)
    result["brief"] = json.loads(result.pop("brief_json"))
    return result


def active_profile(kind: str = "user", owner_id: str | None = None) -> dict[str, Any] | None:
    init_db()
    with db_connection() as connection:
        query = "SELECT * FROM profiles WHERE kind=? AND active=1"
        params: list[Any] = [kind]
        if kind == "user" and owner_id is not None:
            query += " AND owner_id=?"
            params.append(owner_id)
        query += " ORDER BY created_at DESC LIMIT 1"
        row = connection.execute(query, params).fetchone()
    if not row:
        return None
    result = dict(row)
    result["brief"] = json.loads(result.pop("brief_json"))
    return result


def latest_taste(profile_id: str) -> dict[str, Any] | None:
    init_db()
    with db_connection() as connection:
        row = connection.execute(
            """SELECT * FROM taste_versions WHERE profile_id=?
               ORDER BY version DESC LIMIT 1""",
            (profile_id,),
        ).fetchone()
    if not row:
        return None
    result = dict(row)
    result["profile"] = json.loads(result.pop("profile_json"))
    result["signals"] = json.loads(result.pop("signals_json"))
    return result


def get_taste_history(profile_id: str) -> list[dict[str, Any]]:
    init_db()
    with db_connection() as connection:
        rows = connection.execute(
            """SELECT * FROM taste_versions WHERE profile_id=?
               ORDER BY version DESC""",
            (profile_id,),
        ).fetchall()
    history = []
    for row in rows:
        item = dict(row)
        item["profile"] = json.loads(item.pop("profile_json"))
        item["signals"] = json.loads(item.pop("signals_json"))
        history.append(item)
    return history


def tag_evidence(profile_id: str) -> dict[str, dict[str, int]]:
    init_db()
    with db_connection() as connection:
        rows = connection.execute(
            """SELECT s.liked, i.tags_json FROM swipes s
               LEFT JOIN items i ON i.id=s.item_id
               WHERE s.profile_id=?""",
            (profile_id,),
        ).fetchall()

    evidence: dict[str, dict[str, int]] = {}
    for row in rows:
        kind = "kept" if row["liked"] else "passed"
        for token in tokens({"tags_json": row["tags_json"]}):
            counts = evidence.setdefault(token, {"kept": 0, "passed": 0})
            counts[kind] += 1
    return evidence


def save_fetch_job(job_id: str, profile_id: str, state: dict[str, Any]) -> None:
    init_db()
    with db_connection() as connection:
        connection.execute(
            """INSERT INTO fetch_jobs (id, profile_id, state_json, updated_at)
               VALUES (?, ?, ?, ?)""",
            (job_id, profile_id, json.dumps(state, ensure_ascii=False), now_iso()),
        )


def update_fetch_job(job_id: str, state: dict[str, Any]) -> None:
    init_db()
    with db_connection() as connection:
        connection.execute(
            "UPDATE fetch_jobs SET state_json=?, updated_at=? WHERE id=?",
            (json.dumps(state, ensure_ascii=False), now_iso(), job_id),
        )


def get_fetch_job(job_id_or_profile_id: str, owner_id: str | None = None) -> dict[str, Any] | None:
    init_db()
    with db_connection() as connection:
        query = (
            "SELECT f.state_json FROM fetch_jobs f "
            "LEFT JOIN profiles p ON p.id=f.profile_id WHERE f.id=?"
        )
        params: list[Any] = [job_id_or_profile_id]
        if owner_id is not None:
            query += " AND p.owner_id=?"
            params.append(owner_id)
        row = connection.execute(query, params).fetchone()
        if row:
            return json.loads(row["state_json"])
        query = (
            "SELECT f.state_json FROM fetch_jobs f "
            "LEFT JOIN profiles p ON p.id=f.profile_id WHERE f.profile_id=?"
        )
        params = [job_id_or_profile_id]
        if owner_id is not None:
            query += " AND p.owner_id=?"
            params.append(owner_id)
        rows = connection.execute(query, params).fetchall()
    jobs = [json.loads(row["state_json"]) for row in rows]
    return max(jobs, key=lambda job: job.get("started_at", ""), default=None)


def fetch_jobs(profile_id: str, kind: str | None = None) -> list[dict[str, Any]]:
    init_db()
    with db_connection() as connection:
        rows = connection.execute(
            "SELECT state_json FROM fetch_jobs WHERE profile_id=? ORDER BY updated_at DESC",
            (profile_id,),
        ).fetchall()
    jobs = [json.loads(row["state_json"]) for row in rows]
    if kind is not None:
        jobs = [job for job in jobs if job.get("kind") == kind]
    return jobs


def unconsumed_swipe_count(profile_id: str) -> int:
    """How many swipes the next taste update will consume.

    Same rows as `unconsumed_signals(...)["swipes"]` (the join drops swipes on deleted
    items), counted in the database instead of fetched with their tags.
    """
    init_db()
    with db_connection() as connection:
        row = connection.execute(
            """SELECT COUNT(*) AS n FROM swipes s JOIN items i ON i.id=s.item_id
               WHERE s.profile_id=? AND s.consumed_version IS NULL""",
            (profile_id,),
        ).fetchone()
    return int(row["n"]) if row else 0


def unconsumed_signals(profile_id: str) -> dict[str, list[dict[str, Any]]]:
    init_db()
    with db_connection() as connection:
        swipe_rows = connection.execute(
            """SELECT s.*, i.title, i.price_gbp, i.tags_json
               FROM swipes s JOIN items i ON i.id=s.item_id
               WHERE s.profile_id=? AND s.consumed_version IS NULL
               ORDER BY s.created_at""",
            (profile_id,),
        ).fetchall()
        outfit_rows = connection.execute(
            """SELECT * FROM outfits WHERE profile_id=? AND verdict IS NOT NULL
               AND consumed_version IS NULL ORDER BY created_at""",
            (profile_id,),
        ).fetchall()
        correction_rows = connection.execute(
            """SELECT c.*, i.title FROM corrections c LEFT JOIN items i
               ON c.kind='tag' AND i.id=c.target_id
               WHERE c.profile_id=? AND c.kind IN ('tag', 'brief')
               AND c.consumed_version IS NULL ORDER BY c.created_at""",
            (profile_id,),
        ).fetchall()
        upload_rows = connection.execute(
            """SELECT * FROM uploads WHERE profile_id=? AND read_json IS NOT NULL
               AND consumed_version IS NULL ORDER BY created_at""",
            (profile_id,),
        ).fetchall()
    swipes = []
    for row in swipe_rows:
        item = dict(row)
        item["liked"] = bool(item["liked"])
        item["tags"] = json.loads(item.pop("tags_json") or "{}")
        swipes.append(item)
    return {
        "swipes": swipes,
        "outfits": [dict(row) for row in outfit_rows],
        "corrections": [dict(row) for row in correction_rows],
        "uploads": [
            {**dict(row), "read": json.loads(row["read_json"] or "{}")}
            for row in upload_rows
        ],
    }


def unconsumed_outfit_rejections(
    profile_id: str, limit: int = 5
) -> list[dict[str, Any]]:
    """Return the newest explicit outfit rejections for the next outfit request."""
    init_db()
    with db_connection() as connection:
        rows = connection.execute(
            """SELECT title, reason FROM outfits
               WHERE profile_id=? AND verdict='reject' AND consumed_version IS NULL
                 AND reason IS NOT NULL AND TRIM(reason) != ''
               ORDER BY created_at DESC,id DESC LIMIT ?""",
            (profile_id, max(0, int(limit))),
        ).fetchall()
    return [dict(row) for row in rows]


def explicit_history_lines(profile_id: str) -> list[str]:
    init_db()
    with db_connection() as connection:
        outfit_rows = connection.execute(
            """SELECT * FROM outfits WHERE profile_id=? AND verdict IS NOT NULL
               ORDER BY created_at""",
            (profile_id,),
        ).fetchall()
        correction_rows = connection.execute(
            """SELECT c.*, i.title FROM corrections c LEFT JOIN items i
               ON c.kind='tag' AND i.id=c.target_id
               WHERE c.profile_id=? AND c.kind IN ('tag', 'brief')
               ORDER BY c.created_at""",
            (profile_id,),
        ).fetchall()
        upload_rows = connection.execute(
            """SELECT * FROM uploads WHERE profile_id=? AND read_json IS NOT NULL
               ORDER BY created_at""",
            (profile_id,),
        ).fetchall()

    pieces_by_id = get_items_with_tags(
        [
            item_id
            for outfit in outfit_rows
            for item_id in json.loads(outfit["piece_ids_json"])
        ]
    )
    lines = []
    for outfit in outfit_rows:
        piece_ids = json.loads(outfit["piece_ids_json"])
        pieces = [pieces_by_id.get(item_id) for item_id in piece_ids]
        categories = [
            (item.get("tags") or {}).get("category", item["title"])
            for item in pieces
            if item
        ]
        action = "liked" if outfit["verdict"] == "like" else "rejected"
        line = f'- outfit {action} "{outfit["title"]}": {" + ".join(categories)}'
        if outfit["reason"]:
            line += f' | reason: "{outfit["reason"]}"'
        lines.append(line)
    for correction in correction_rows:
        if correction["kind"] == "brief":
            lines.append(f'- brief: "{correction["note"]}"')
        else:
            correction = dict(correction)
            title = correction.get("title") or correction["target_id"]
            lines.append(
                f'- tag correction on "{title}": "{correction["note"]}"'
            )
    for upload in upload_rows:
        read = json.loads(upload["read_json"] or "{}")
        lines.append(
            f'- inspiration photo: {read.get("one_line", "")} | '
            f'{", ".join(read.get("aesthetics", []))} | '
            f'palette {", ".join(read.get("palette", []))}'
        )
    return lines


def save_taste_version(
    profile_id: str,
    version: int,
    profile: dict[str, Any],
    signals: dict[str, Any],
    request_id: str | None,
) -> None:
    consumed = signals.get("consumed_ids", {})
    version_id = uuid.uuid4().hex
    with db_connection() as connection:
        connection.execute(
            """INSERT INTO taste_versions
               (id, profile_id, version, profile_json, signals_json, request_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                version_id,
                profile_id,
                version,
                json.dumps(profile, ensure_ascii=False),
                json.dumps(signals, ensure_ascii=False),
                request_id,
                now_iso(),
            ),
        )
        connection.execute(
            "UPDATE profiles SET updated_at=? WHERE id=?",
            (now_iso(), profile_id),
        )
        for table in ("swipes", "outfits", "corrections", "uploads"):
            ids = consumed.get(table, [])
            if ids:
                placeholders = ",".join("?" for _ in ids)
                connection.execute(
                    f"UPDATE {table} SET consumed_version=? WHERE id IN ({placeholders})",
                    [version, *ids],
                )


def insert_swipe(profile_id: str, item_id: str, liked: bool) -> None:
    with db_connection() as connection:
        write_swipe(connection, profile_id, item_id, liked)


def write_swipe(connection, profile_id, item_id, liked):
    connection.execute(
        """INSERT INTO swipes (id, profile_id, item_id, liked, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        (uuid.uuid4().hex, profile_id, item_id, int(liked), now_iso()),
    )
    connection.execute(
        "UPDATE profiles SET updated_at=? WHERE id=?", (now_iso(), profile_id)
    )


def swipe_history(profile_id: str) -> dict[str, Any]:
    init_db()
    with db_connection() as connection:
        rows = connection.execute(
            """SELECT s.liked, i.tags_json FROM swipes s
               LEFT JOIN items i ON i.id=s.item_id
               WHERE s.profile_id=?""",
            (profile_id,),
        ).fetchall()

    kept = sum(bool(row["liked"]) for row in rows)
    counts = {
        "aesthetics": Counter(),
        "categories": Counter(),
        "colours": Counter(),
    }
    for row in rows:
        if not row["liked"]:
            continue
        tags = tags_for({"tags_json": row["tags_json"]})
        category = tags.get("category")
        if (
            isinstance(category, str)
            and category.strip()
            and category.strip().lower() != "unknown"
        ):
            counts["categories"][category.strip()] += 1
        for key in ("aesthetics", "colours"):
            values = tags.get(key) or []
            if isinstance(values, str):
                values = [values]
            if not isinstance(values, (list, tuple, set)):
                continue
            names = {
                value.strip()
                for value in values
                if isinstance(value, str)
                and value.strip()
                and value.strip().lower() != "unknown"
            }
            counts[key].update(names)

    return {
        "kept": kept,
        "passed": len(rows) - kept,
        **{
            key: sorted(counter.items(), key=lambda entry: (-entry[1], entry[0]))
            for key, counter in counts.items()
        },
    }


def save_outfit(
    profile_id: str,
    taste_version: int,
    outfit: dict[str, Any],
    piece_ids: list[str],
    total_gbp: float,
    request_id: str | None,
    outfit_id: str | None = None,
) -> str:
    outfit_id = outfit_id or uuid.uuid4().hex
    with db_connection() as connection:
        connection.execute(
            """INSERT INTO outfits
               (id, profile_id, taste_version, title, mood, piece_ids_json,
                why, total_gbp, request_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                outfit_id,
                profile_id,
                taste_version,
                outfit["title"],
                outfit["mood"],
                json.dumps(piece_ids),
                outfit["why"],
                total_gbp,
                request_id,
                now_iso(),
            ),
        )
        connection.execute(
            "UPDATE profiles SET updated_at=? WHERE id=?", (now_iso(), profile_id)
        )
    return outfit_id


def get_outfit(outfit_id: str) -> dict[str, Any] | None:
    init_db()
    with db_connection() as connection:
        row = connection.execute("SELECT * FROM outfits WHERE id=?", (outfit_id,)).fetchone()
    if not row:
        return None
    result = dict(row)
    result["piece_ids"] = json.loads(result.pop("piece_ids_json"))
    return result


def update_outfit_pieces(outfit_id: str, piece_ids: list[str], total_gbp: float) -> None:
    with db_connection() as connection:
        connection.execute(
            "UPDATE outfits SET piece_ids_json=?, total_gbp=? WHERE id=?",
            (json.dumps(piece_ids), total_gbp, outfit_id),
        )


def set_outfit_verdict(outfit_id: str, verdict: str, reason: str | None) -> None:
    with db_connection() as connection:
        connection.execute(
            """UPDATE outfits SET bookmarked=CASE
                 WHEN ?='like' THEN 1
                 WHEN bookmarked IS NULL AND verdict='like' THEN 1
                 ELSE bookmarked END,
               verdict=?, reason=?, consumed_version=NULL WHERE id=?""",
            (verdict, verdict, reason, outfit_id),
        )


def add_correction(
    profile_id: str,
    kind: str,
    target_id: str,
    before: Any,
    after: Any,
    note: str,
    request_id: str | None,
) -> str:
    correction_id = uuid.uuid4().hex
    with db_connection() as connection:
        connection.execute(
            """INSERT INTO corrections
               (id, profile_id, kind, target_id, before_json, after_json, note,
                request_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                correction_id,
                profile_id,
                kind,
                target_id,
                json.dumps(before, ensure_ascii=False),
                json.dumps(after, ensure_ascii=False) if after is not None else None,
                note,
                request_id,
                now_iso(),
            ),
        )
        connection.execute(
            "UPDATE profiles SET updated_at=? WHERE id=?", (now_iso(), profile_id)
        )
    return correction_id


def add_upload(
    profile_id: str | None, image_path: str, read: dict[str, Any],
    request_id: str | None, owner_id: str | None = None,
) -> str:
    upload_id = uuid.uuid4().hex
    with db_connection() as connection:
        connection.execute(
            """INSERT INTO uploads (id, profile_id, image_path, read_json,
            request_id, created_at, owner_id) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                upload_id,
                profile_id,
                image_path,
                json.dumps(read, ensure_ascii=False),
                request_id,
                now_iso(), owner_id,
            ),
        )
        if profile_id:
            connection.execute(
                "UPDATE profiles SET updated_at=? WHERE id=?",
                (now_iso(), profile_id),
            )
    return upload_id


def signal_counts(profile_id: str) -> dict[str, int]:
    init_db()
    with db_connection() as connection:
        swipes, kept, passed = connection.execute(
            """SELECT COUNT(*),
               SUM(CASE WHEN liked=1 THEN 1 ELSE 0 END),
               SUM(CASE WHEN liked=0 THEN 1 ELSE 0 END)
               FROM swipes
               WHERE profile_id=?""",
            (profile_id,),
        ).fetchone()
        corrections = connection.execute(
            "SELECT COUNT(*) FROM corrections WHERE profile_id=?",
            (profile_id,),
        ).fetchone()[0]
        uploads = connection.execute(
            "SELECT COUNT(*) FROM uploads WHERE profile_id=?",
            (profile_id,),
        ).fetchone()[0]
    return {
        "swipes": int(swipes or 0),
        "kept": int(kept or 0),
        "passed": int(passed or 0),
        "corrections": int(corrections or 0),
        "uploads": int(uploads or 0),
    }


def get_item_with_tags(item_id: str) -> dict[str, Any] | None:
    item = get_item(item_id)
    if item and item.get("tags_json"):
        item["tags"] = json.loads(item["tags_json"])
    return item


def get_items_with_tags(item_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Batch-fetch items by id; returns a map (missing ids omitted)."""
    if not item_ids:
        return {}
    init_db()
    found: dict[str, dict[str, Any]] = {}
    with db_connection() as connection:
        for start in range(0, len(item_ids), 200):
            batch = item_ids[start : start + 200]
            placeholders = ",".join("?" for _ in batch)
            rows = connection.execute(
                f"SELECT * FROM items WHERE id IN ({placeholders})",
                batch,
            ).fetchall()
            for row in rows:
                item = dict(row)
                if item.get("tags_json"):
                    item["tags"] = json.loads(item["tags_json"])
                found[item["id"]] = item
    return found


def update_outfit_verdict(
    outfit_id: str, verdict: str, reason: str | None
) -> dict[str, Any] | None:
    with db_connection() as connection:
        row = connection.execute(
            "SELECT profile_id FROM outfits WHERE id=?", (outfit_id,)
        ).fetchone()
        connection.execute(
            """UPDATE outfits SET bookmarked=CASE
                 WHEN ?='like' THEN 1
                 WHEN bookmarked IS NULL AND verdict='like' THEN 1
                 ELSE bookmarked END,
               verdict=?, reason=?, consumed_version=NULL WHERE id=?""",
            (verdict, verdict, reason, outfit_id),
        )
        row = connection.execute("SELECT * FROM outfits WHERE id=?", (outfit_id,)).fetchone()
        if row:
            connection.execute(
                "UPDATE profiles SET updated_at=? WHERE id=?",
                (now_iso(), row["profile_id"]),
            )
    if not row:
        return None
    result = dict(row)
    result["piece_ids"] = json.loads(result.pop("piece_ids_json"))
    return result
