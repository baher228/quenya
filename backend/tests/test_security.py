"""Security headers and API rate-limit helpers."""

from __future__ import annotations

import os
from threading import Thread
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import db, main, rate_limit, security
from app.security import enforce_user_rate_limit


@pytest.fixture
def security_client(monkeypatch):
    monkeypatch.setattr(main.db, "init_db", lambda: None)
    monkeypatch.setattr(main, "QUENYA_WARM_CACHES", False)
    monkeypatch.setattr(main.db, "total_counts", lambda: (0, 0))
    monkeypatch.setattr(main.jobs, "stats", lambda: {})
    monkeypatch.setattr(
        main.db,
        "schema_migration_status",
        lambda: {"version": "0005_cost_indexes", "latest": "0005_cost_indexes", "ok": True},
    )
    with TestClient(main.app, raise_server_exceptions=False) as client:
        yield client


def test_security_headers_on_health(security_client):
    response = security_client.get("/api/health")
    assert response.status_code == 200
    assert response.headers.get("x-content-type-options") == "nosniff"
    assert response.headers.get("x-frame-options") == "DENY"
    assert "camera=()" in response.headers.get("permissions-policy", "")


def test_enforce_user_rate_limit_trips(monkeypatch, tmp_path):
    monkeypatch.setattr(rate_limit.db, "DB_PATH", tmp_path / "rate.sqlite")
    rate_limit.db._INITIALIZED_DATABASES.clear()
    rate_limit.reset_bucket()
    monkeypatch.setenv("QUENYA_API_RATE_WINDOW_S", "60")
    for _ in range(3):
        enforce_user_rate_limit("user-1", "deck", limit=3)
    with pytest.raises(HTTPException) as exc:
        enforce_user_rate_limit("user-1", "deck", limit=3)
    assert exc.value.status_code == 429
    # Other users are unaffected.
    enforce_user_rate_limit("user-2", "deck", limit=3)


def test_rate_limit_admits_exactly_the_limit_under_concurrency(monkeypatch, tmp_path):
    """A COUNT-then-INSERT check lets racing callers all pass (overshoot)."""
    monkeypatch.setattr(rate_limit.db, "DB_PATH", tmp_path / "rate.sqlite")
    monkeypatch.setattr(rate_limit, "PRUNE_PROBABILITY", 0.0)
    rate_limit.db._INITIALIZED_DATABASES.clear()
    rate_limit.reset_bucket()
    now = "2026-01-01T00:00:00+00:00"
    admitted = []
    errors = []

    def attempt():
        try:
            limited = rate_limit.check_and_hit(
                "race", limit=5, window_seconds=60, now_iso=now
            )
            admitted.append(not limited)
        except Exception as exc:  # a busy database must not lose the invariant
            errors.append(exc)

    threads = [Thread(target=attempt) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not errors or all("locked" in str(exc).lower() for exc in errors), errors
    with rate_limit.db.db_connection() as connection:
        stored = connection.execute(
            "SELECT COUNT(*) AS total FROM rate_limit_events WHERE bucket='race'"
        ).fetchone()
    total = int(stored["total"])
    assert total <= 5, f"{total} events admitted for a limit of 5"
    assert sum(admitted) == total


def test_rate_limit_locks_postgres_bucket_before_admission(monkeypatch):
    events = []
    monkeypatch.setattr(rate_limit, "PRUNE_PROBABILITY", 0.0)
    monkeypatch.setattr(
        rate_limit,
        "_ensure_table",
        lambda _connection: events.append(("table", None)),
    )
    monkeypatch.setattr(
        rate_limit.db._PostgresConnection,
        "acquire_advisory_xact_lock",
        lambda _connection, key: events.append(("lock", key)),
    )

    def admit(_connection, bucket, _limit, _cutoff, _timestamp):
        events.append(("admit", bucket))
        return True

    monkeypatch.setattr(rate_limit, "_admit", admit)
    connection = rate_limit.db._PostgresConnection(object())

    assert not rate_limit.check_and_hit(
        "look:owner-1", limit=5, window_seconds=86400, connection=connection
    )
    assert [event[0] for event in events] == ["lock", "table", "admit"]
    assert events[2] == ("admit", "look:owner-1")


def test_postgres_rate_limit_admits_exactly_the_limit_under_concurrency(monkeypatch):
    if not os.getenv("QUENYA_TEST_PG_URL"):
        pytest.skip("Postgres concurrency check runs in the CI Postgres job")
    monkeypatch.setattr(rate_limit, "PRUNE_PROBABILITY", 0.0)
    bucket = f"race-pg:{uuid4().hex}"
    now = db.now_iso()
    admitted = []
    errors = []

    def attempt():
        try:
            limited = rate_limit.check_and_hit(
                bucket, limit=5, window_seconds=60, now_iso=now
            )
            admitted.append(not limited)
        except Exception as exc:
            errors.append(exc)

    threads = [Thread(target=attempt) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not errors, errors
    assert sum(admitted) == 5
    with db.db_connection() as connection:
        total = connection.execute(
            "SELECT COUNT(*) AS total FROM rate_limit_events WHERE bucket=?",
            (bucket,),
        ).fetchone()["total"]
    assert total == 5


def test_security_header_defaults_stable():
    assert security.SECURITY_HEADERS["X-Content-Type-Options"] == "nosniff"


def test_enforce_user_rate_limit_fails_open_on_db_error(monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("deadlock detected")

    monkeypatch.setattr(security.rate_limit, "check_and_hit", boom)

    enforce_user_rate_limit("owner-1", "deck", limit=1)


def test_rate_limit_count_ignores_expired_without_deleting(monkeypatch, tmp_path):
    monkeypatch.setattr(rate_limit.db, "DB_PATH", tmp_path / "rate.sqlite")
    monkeypatch.setattr(rate_limit, "PRUNE_PROBABILITY", 0.0)
    rate_limit.reset_bucket()

    rate_limit.hit("b", now_iso="2026-01-01T00:00:00+00:00", window_seconds=60)
    rate_limit.hit("b", now_iso="2026-01-01T00:05:00+00:00", window_seconds=60)

    assert not rate_limit.is_limited(
        "b", limit=2, window_seconds=60, now_iso="2026-01-01T00:05:30+00:00"
    )
    assert rate_limit.is_limited(
        "b", limit=1, window_seconds=60, now_iso="2026-01-01T00:05:30+00:00"
    )

    rate_limit.prune("b", window_seconds=60, now_iso="2026-01-01T00:05:30+00:00")
    assert not rate_limit.is_limited(
        "b", limit=2, window_seconds=3600, now_iso="2026-01-01T00:05:30+00:00"
    )
