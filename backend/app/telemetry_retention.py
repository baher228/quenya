"""Delete aged telemetry rows that nothing reads after a short window.

`llm_calls`, `deck_events` and `rate_limit_events` grow with traffic and have
no other cleanup path. On the VPS there is no cron, so these tables grow for as
long as the product runs; on Postgres that eventually also costs the daily-cap
check and `model_stats` a sequential scan. The beta allowance ledger also
contains private preview images.

Run from `backend/`: `python -m app.telemetry_retention [--days N] [--execute]`.
Dry run is the default.
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from app import db

logger = logging.getLogger(__name__)

# Table -> (timestamp column, default retention in days).
RETENTION: dict[str, tuple[str, int]] = {
    "llm_calls": ("created_at", 90),
    "deck_events": ("created_at", 30),
    "rate_limit_events": ("created_at", 1),
    "beta_usage": ("created_at", 14),
}


def run_retention(
    *,
    days: int | None = None,
    dry_run: bool = True,
    tables: list[str] | None = None,
) -> dict[str, Any]:
    """Count (and unless `dry_run`, delete) rows older than the cutoff."""
    selected = tables or list(RETENTION)
    unknown = [table for table in selected if table not in RETENTION]
    if unknown:
        raise ValueError(f"Unknown retention tables: {', '.join(unknown)}")
    report: dict[str, Any] = {"dry_run": dry_run, "tables": {}}
    for table in selected:
        column, default_days = RETENTION[table]
        retention_days = default_days if days is None else days
        if table == "beta_usage":
            retention_days = max(8, retention_days)
        cutoff = (datetime.now(UTC) - timedelta(days=retention_days)).isoformat()
        # One transaction per table: a failure on a later table must not roll
        # back the rows already retired here (this runs unattended over Postgres,
        # where statements are transactional, unlike a bare sqlite3 default).
        with db.db_connection() as connection:
            matched = connection.execute(
                f"SELECT COUNT(*) AS total FROM {table} WHERE {column} < ?",
                (cutoff,),
            ).fetchone()["total"]
            deleted = 0
            if not dry_run and matched:
                result = connection.execute(
                    f"DELETE FROM {table} WHERE {column} < ?",
                    (cutoff,),
                )
                deleted = result.rowcount
        report["tables"][table] = {
            "retention_days": retention_days,
            "cutoff": cutoff,
            "matched": matched,
            "deleted": deleted,
            "would_delete": matched if dry_run else deleted,
        }
    report["total_deleted"] = sum(
        entry["deleted"] for entry in report["tables"].values()
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Delete aged llm_calls/deck_events/rate_limit_events rows"
    )
    parser.add_argument(
        "--days",
        type=int,
        default=None,
        help="Override every table's default retention window",
    )
    parser.add_argument(
        "--tables",
        default=None,
        help=f"Comma-separated subset of: {', '.join(RETENTION)}",
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Delete rows (default is a dry run)",
    )
    args = parser.parse_args(argv)
    if args.days is not None and args.days < 1:
        parser.error("--days must be >= 1")
    tables = (
        [table.strip() for table in args.tables.split(",") if table.strip()]
        if args.tables
        else None
    )
    result = run_retention(days=args.days, dry_run=not args.execute, tables=tables)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
