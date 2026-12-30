"""Rehearse a Quenya-only PostgreSQL move. Credentials live in libpq services."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
from time import monotonic

import psycopg
from psycopg import sql


def relations(db, kind):
    return [
        r[0]
        for r in db.execute(
            """SELECT relname FROM pg_class WHERE relnamespace='quenya'::regnamespace
           AND relkind = %s ORDER BY relname""",
            (kind,),
        )
    ]


def snapshot(db):
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
    db.execute("SET LOCAL row_security = off")
    db.execute("SET LOCAL timezone = 'UTC'")
    db.execute("SET LOCAL datestyle = 'ISO, YMD'")
    db.execute("SET LOCAL bytea_output = 'hex'")
    db.execute("SET LOCAL extra_float_digits = 3")
    db.execute("SET LOCAL search_path = pg_catalog, quenya, extensions")
    if relations(db, "p") or relations(db, "f") or relations(db, "m"):
        raise ValueError("Review partitioned, foreign or materialized relations first")
    tables = relations(db, "r")
    if "items" not in tables:
        raise ValueError("Missing Quenya catalogue")
    return tables


def manifest(db, tables):
    db.execute("SET LOCAL statement_timeout = '8min'")
    result = {}
    for name in tables:
        # Sort fixed-width row hashes, never the photo payloads. COPY streams
        # one hex digest per row, including duplicates, independent of row order.
        query = sql.SQL("""COPY (SELECT encode(sha256(convert_to(
            row_to_json(t)::text, 'UTF8')), 'hex') COLLATE "C" AS h FROM ONLY {} t
            ORDER BY h) TO STDOUT""").format(sql.Identifier("quenya", name))
        digest = hashlib.sha256()
        count = 0
        with db.cursor().copy(query) as stream:
            for block in stream:
                digest.update(block)
                count += bytes(block).count(b"\n")
        result[name] = [count, digest.hexdigest()]
    sequences = {}
    for name in relations(db, "S"):
        sequences[name] = list(
            db.execute(
                sql.SQL("SELECT last_value, is_called FROM {}").format(
                    sql.Identifier("quenya", name)
                )
            ).fetchone()
        )
    return {"tables": result, "sequences": sequences}


def archive_hash(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def run(action, folder, *, live=False):
    started = monotonic()
    dump = folder / "quenya.dump"
    report = folder / "quenya.manifest.json"
    service = "quenya_source" if action in ("inventory", "export") else "quenya_target"
    conn = "service=" + service
    if live and action not in {"restore", "verify"}:
        raise ValueError("Live target only applies to restore or verify")
    if live:
        conn = "service=quenya_live_target"
    with psycopg.connect(conn) as db:
        if db.info.host not in ("127.0.0.1", "::1") and (
            db.info.get_parameters().get("sslmode") != "verify-full"
            or not db.pgconn.ssl_in_use
        ):
            raise ValueError("Require verified TLS for remote services")
        if action in {"restore", "verify"} and db.info.dbname != (
            "quenya_live" if live else "quenya_rehearsal"
        ):
            raise ValueError("Unexpected target database")
        if action == "restore":
            if db.execute("SELECT to_regnamespace('quenya') IS NOT NULL").fetchone()[0]:
                raise ValueError("Requires a fresh target database")
            db.rollback()
            expected = json.loads(report.read_text())
            if archive_hash(dump) != expected["archive"]:
                raise ValueError("Archive checksum mismatch")
            restore_started = monotonic()
            subprocess.run(
                [
                    "pg_restore",
                    "--exit-on-error",
                    "--single-transaction",
                    "--no-owner",
                    "--no-acl",
                    "--dbname",
                    conn,
                    str(dump),
                ],
                check=True,
            )
            print(f"pg_restore completed in {monotonic() - restore_started:.1f}s", flush=True)
        tables = snapshot(db)
        if action == "inventory":
            print("Postgres", db.info.server_version)
            print(
                db.execute("""SELECT extname, nspname, extversion FROM pg_extension
              JOIN pg_namespace ON extnamespace=pg_namespace.oid
              WHERE extname IN ('vector','pg_trgm')""").fetchall()
            )
            for (
                row
            ) in db.execute("""SELECT relname, n_live_tup, pg_total_relation_size(relid)
                    FROM pg_stat_user_tables WHERE schemaname='quenya' ORDER BY 3 DESC"""):
                print(*row)
            return
        if action == "export":
            folder.mkdir(mode=0o700)
            token = db.execute("SELECT pg_export_snapshot()").fetchone()[0]
            dump_started = monotonic()
            subprocess.run(
                [
                    "pg_dump",
                    "--dbname",
                    conn,
                    "--snapshot",
                    token,
                    "--schema=quenya",
                    "--format=custom",
                    "--no-acl",
                    "--no-owner",
                    "--file",
                    str(dump),
                ],
                check=True,
            )
            print(f"pg_dump completed in {monotonic() - dump_started:.1f}s", flush=True)
            data = manifest(db, tables)
            data["archive"] = archive_hash(dump)
            report.write_text(json.dumps(data, indent=2))
        else:
            expected = json.loads(report.read_text())
            data = manifest(db, tables)
            for key, actual in data.items():
                changed = sorted(
                    n
                    for n in actual.keys() | expected[key].keys()
                    if actual.get(n) != expected[key].get(n)
                )
                if changed:
                    raise ValueError(f"Mismatch in {key}: {changed}")
        print(action, len(tables), "tables,", data["tables"]["items"][0], "items")
    print(f"{action} including reconciliation took {monotonic() - started:.1f}s")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["inventory", "export", "restore", "verify"])
    parser.add_argument("folder", type=Path, nargs="?")
    parser.add_argument("--fresh-production-target", action="store_true")
    args = parser.parse_args()
    if not args.folder and args.action != "inventory":
        parser.error("Specify an encrypted workspace directory outside the checkout")
    if os.name == "posix":
        os.umask(0o077)
    run(args.action, args.folder or Path.cwd(), live=args.fresh_production_target)
