from datetime import UTC, datetime, timedelta

import pytest

from app import db, telemetry_retention


def _iso(days_ago: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days_ago)).isoformat()


def _seed(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "retention.sqlite")
    db.init_db()
    with db.db_connection() as connection:
        for index, created in enumerate((_iso(120), _iso(60), _iso(1))):
            connection.execute(
                """INSERT INTO llm_calls
                   (task, model_requested, latency_ms, ok, prompt_version, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (f"tagger-{index}", "m", 10, 1, "v1", created),
            )
        for index, created in enumerate((_iso(40), _iso(2))):
            connection.execute(
                """INSERT INTO deck_events
                   (id, profile_id, item_id, arm, policy, position, score, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (f"event-{index}", "board", "item", "tags", "tags", 1, 0.5, created),
            )
        for index, created in enumerate((_iso(2), _iso(0))):
            connection.execute(
                "INSERT INTO rate_limit_events (bucket, created_at) VALUES (?, ?)",
                (f"bucket-{index}", created),
            )


def _count(table: str) -> int:
    with db.db_connection() as connection:
        return connection.execute(f"SELECT COUNT(*) AS total FROM {table}").fetchone()[
            "total"
        ]


def test_dry_run_reports_without_deleting(monkeypatch, tmp_path):
    _seed(monkeypatch, tmp_path)

    report = telemetry_retention.run_retention()

    assert report["dry_run"] is True
    # 120 days old is past the 90-day window; 60 and 1 day old are not.
    assert report["tables"]["llm_calls"]["matched"] == 1
    assert report["tables"]["deck_events"]["matched"] == 1
    assert report["tables"]["rate_limit_events"]["matched"] == 1
    assert report["total_deleted"] == 0
    assert _count("llm_calls") == 3


def test_execute_deletes_only_rows_past_each_window(monkeypatch, tmp_path):
    _seed(monkeypatch, tmp_path)

    report = telemetry_retention.run_retention(dry_run=False)

    assert report["tables"]["llm_calls"]["retention_days"] == 90
    assert report["tables"]["llm_calls"]["matched"] == 1
    assert report["tables"]["llm_calls"]["deleted"] == 1
    assert _count("llm_calls") == 2
    assert _count("deck_events") == 1
    assert _count("rate_limit_events") == 1
    assert report["total_deleted"] == 3


def test_table_and_days_overrides_are_honoured(monkeypatch, tmp_path):
    _seed(monkeypatch, tmp_path)

    report = telemetry_retention.run_retention(days=3, tables=["llm_calls"])

    assert list(report["tables"]) == ["llm_calls"]
    assert report["tables"]["llm_calls"]["retention_days"] == 3
    # 120 and 60 days old predate a 3-day window; the 1-day-old row does not.
    assert report["tables"]["llm_calls"]["matched"] == 2


def test_unknown_table_is_rejected(monkeypatch, tmp_path):
    _seed(monkeypatch, tmp_path)

    with pytest.raises(ValueError, match="Unknown retention tables: items"):
        telemetry_retention.run_retention(tables=["items"])


def test_cli_defaults_to_a_dry_run(monkeypatch, tmp_path, capsys):
    _seed(monkeypatch, tmp_path)

    assert telemetry_retention.main([]) == 0
    printed = capsys.readouterr().out

    assert '"dry_run": true' in printed
    assert _count("llm_calls") == 3
