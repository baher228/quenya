"""ECS-only entry point. Import app.config only after loading the task settings."""

import hmac
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

import psycopg
from psycopg.conninfo import make_conninfo

SOURCES = {
    "lv": ["--limit", "25"],
    "retail": ["--per-query", "5"],
    "vinted": ["--per-query", "20", "--sample", "40"],
}
LOCKS = {"lv": 1, "retail": 2, "vinted": 3, "retention": 4, "upload_deletions": 4}


def configure(role):
    settings = json.loads(os.environ.pop("QUENYA_SETTINGS"))
    if (
        os.environ["RDS_DATABASE"] == "quenya_live"
        and settings.get("QUENYA_VINTED_PROXY_URL", "").rstrip("/")
        == "https://quenya-api.vercel.app"
    ):
        settings["QUENYA_VINTED_PROXY_URL"] = "https://app.quenya.co.uk"
    password = settings.pop("DB_PASSWORD")
    token = settings.pop("ORIGIN_TOKEN")
    certificate = settings.pop("RDS_CA_PEM")
    if not password or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token):
        raise ValueError("Missing database password or invalid origin token")
    with tempfile.NamedTemporaryFile(mode="w", delete=False, suffix=".pem") as ca:
        ca.write(certificate)
    for key, value in settings.items():
        if key in os.environ or key in {"QUENYA_DATABASE_URL", "QUENYA_SKIP_DB_INIT"}:
            raise ValueError("Settings conflict with ECS configuration")
        if not key.startswith("QUENYA_") and key not in {
            "CURSOR_API_KEY",
            "TAVILY_API_KEY",
            "SUPABASE_URL",
            "SUPABASE_SECRET_KEY",
        }:
            raise ValueError("Unsupported application setting")
        os.environ[key] = value
    os.environ["QUENYA_DATABASE_URL"] = make_conninfo(
        host=os.environ["RDS_HOST"],
        dbname=os.environ["RDS_DATABASE"],
        user="quenya_app",
        password=password,
        sslmode="verify-full",
        sslrootcert=ca.name,
        connect_timeout=10,
        application_name="quenya-" + role,
    )
    return token.encode("ascii")


def protected(app, token):
    async def origin(scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            health = scope["path"] in {"/api/live", "/api/ready"} and scope["method"] == "GET"
            if not health and not hmac.compare_digest(headers.get(b"x-quenya-origin", b""), token):
                await send({"type": "http.response.start", "status": 403, "headers": []})
                await send({"type": "http.response.body", "body": b""})
                return
            headers.pop(b"x-quenya-origin", None)
            # Trusted middleware replaces this with the edge's observed client IP.
            client = headers.pop(b"x-quenya-client", None)
            if client:
                headers[b"x-forwarded-for"] = client
                headers[b"x-real-ip"] = client
            scope = {**scope, "headers": list(headers.items())}
        await app(scope, receive, send)

    return origin


def commands(role):
    if role == "upload_deletions":
        return []
    if role == "retention":
        return [
            ["app.vinted_retention", "--clear-raw-json", "--clear-previews", "--limit", "5000"],
            ["app.telemetry_retention", "--execute"],
        ]
    return [
        [
            "app.ingest",
            "--source",
            role,
            *SOURCES[role],
            "--tag",
            "--embed",
            "--tag-concurrency",
            "1",
            "--embed-batch-size",
            "8",
            "--embed-limit",
            "2000",
        ]
    ]


def drain_deletions(conn):
    from app import aws_media

    while True:
        with conn.transaction():
            rows = conn.execute(
                "SELECT path FROM media_ops.pending_delete LIMIT 25 FOR UPDATE SKIP LOCKED"
            ).fetchall()
            if not rows:
                return
            for (path,) in rows:
                if not conn.execute(
                    "SELECT 1 FROM quenya.uploads WHERE image_path=%s LIMIT 1", (path,)
                ).fetchone():
                    aws_media.delete(path, private=True)
                conn.execute("DELETE FROM media_ops.pending_delete WHERE path=%s", (path,))


def scheduled(role):
    # Session lock spans both retention commands, without an idle transaction.
    with psycopg.connect(os.environ["QUENYA_DATABASE_URL"], autocommit=True) as conn:
        if not conn.execute(
            "SELECT pg_try_advisory_lock(717211, %s::int)", (LOCKS[role],)
        ).fetchone()[0]:
            print("Previous run still active")
            return
        for args in commands(role):
            subprocess.run([sys.executable, "-m", *args], check=True)
        if role in {"retention", "upload_deletions"}:
            from app.images import s3_enabled

            if s3_enabled():
                drain_deletions(conn)
        print("QUENYA_COMPLETE_" + role)


def report_queue():
    from app import db

    while True:
        try:
            with db.db_connection() as conn:
                row = conn.execute(
                    "SELECT greatest(0, extract(epoch FROM now() - min(created_at)::timestamptz)) "
                    "AS age FROM jobs WHERE status='queued'"
                ).fetchone()
            print(json.dumps({"queue_age": float(row["age"] or 0)}), flush=True)
        except Exception:
            print("Queue measurement failed", flush=True)
        time.sleep(30)


def main(role):
    token = configure(role)
    if role == "api":
        import uvicorn

        from app.main import app

        uvicorn.run(
            protected(app, token),
            host="0.0.0.0",
            port=8000,
            proxy_headers=True,
            forwarded_allow_ips="*",
            access_log=False,
        )
    elif role == "worker":
        from app import worker

        threading.Thread(target=report_queue, daemon=True).start()
        raise SystemExit(worker.main([]))
    elif role == "migrate":
        os.execv(sys.executable, [sys.executable, "-m", "app." + role])
    else:
        scheduled(role)


if __name__ == "__main__":
    main(sys.argv[1])
