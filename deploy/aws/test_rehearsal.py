"""Disposable loopback-only cluster. Never uses installed database services."""

import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import psycopg

from rehearsal import manifest, run, snapshot


class Rehearsal(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data = root / "cluster"
            password = root / "pw"
            password.write_text(secrets.token_hex(24))
            subprocess.run(
                [
                    "initdb",
                    "-D",
                    data,
                    "-U",
                    "tester",
                    "-A",
                    "scram-sha-256",
                    "--pwfile",
                    password,
                    "--no-locale",
                    "-E",
                    "UTF8",
                ],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            with (data / "postgresql.conf").open("a") as config:
                config.write("\nunix_socket_directories = ''\n")
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            services = root / "services.conf"
            services.write_text(
                "".join(
                    f"[quenya_{name}]\nhost=127.0.0.1\nport={port}\nuser=tester\n"
                    f"password={password.read_text()}\ndbname={database}\n"
                    for name, database in [
                        ("source", "postgres"),
                        ("target", "quenya_rehearsal"),
                        ("live_target", "quenya_live"),
                    ]
                )
            )
            ctl = ["pg_ctl", "-D", data, "-w"]
            try:
                subprocess.run(
                    ctl + ["-l", root / "log", "-o", f"-h 127.0.0.1 -p {port}", "start"],
                    check=True,
                )
            except subprocess.CalledProcessError:
                if (root / "log").exists():
                    print((root / "log").read_text(errors="replace"))
                raise
            try:
                with patch.dict(os.environ, PGSERVICEFILE=str(services)):
                    self.exercise(root / "backup")
            finally:
                subprocess.run(ctl + ["stop", "-m", "fast"], check=True)

    def exercise(self, folder):
        with psycopg.connect("service=quenya_source", autocommit=True) as db:
            db.execute("CREATE DATABASE quenya_rehearsal")
            db.execute("CREATE DATABASE quenya_live")
            db.execute("CREATE ROLE quenya_app")
            db.execute("""
                CREATE TABLE public.unrelated(id integer);
                CREATE SCHEMA quenya;
                CREATE TABLE quenya.items(id bigserial PRIMARY KEY, title text);
                INSERT INTO quenya.items VALUES (DEFAULT,'coat'), (DEFAULT,'shirt');
                CREATE TABLE quenya.uploads(image_path text);
                INSERT INTO quenya.uploads VALUES ('uploads/example.jpg');
                CREATE TABLE quenya.member_photos(photo bytea);
                INSERT INTO quenya.member_photos VALUES (decode('00ff', 'hex'));
            """)
        with psycopg.connect("service=quenya_source", autocommit=True) as db:
            db.execute("SET statement_timeout = '2min'")
            with db.transaction():
                manifest(db, snapshot(db))
                self.assertEqual(db.execute("SHOW statement_timeout").fetchone(), ("8min",))
            self.assertEqual(db.execute("SHOW statement_timeout").fetchone(), ("2min",))
        run("inventory", folder)
        run("export", folder)
        run("restore", folder)
        run("restore", folder, live=True)
        run("verify", folder, live=True)
        services = Path(os.environ["PGSERVICEFILE"])
        misconfigured = folder / "wrong.conf"
        misconfigured.write_text(services.read_text().replace("dbname=quenya_live", "dbname=quenya_rehearsal"))
        with patch.dict(os.environ, PGSERVICEFILE=str(misconfigured)):
            with self.assertRaisesRegex(ValueError, "Unexpected target database"):
                run("verify", folder, live=True)
        with psycopg.connect("service=quenya_live_target", autocommit=True) as db:
            db.execute("GRANT CREATE ON DATABASE quenya_live TO quenya_app")
            db.execute("GRANT USAGE ON SCHEMA quenya TO quenya_app")
            db.execute("ALTER TABLE quenya.uploads OWNER TO quenya_app")
            db.execute("SET ROLE quenya_app")
            sql = Path(__file__).with_name("deletions.sql").read_text()
            db.execute(sql[sql.index("BEGIN;") :])
            with db.transaction(force_rollback=True):
                db.execute("DELETE FROM quenya.uploads")
            assert not db.execute("SELECT * FROM media_ops.pending_delete").fetchall()
            db.execute("DELETE FROM quenya.uploads")
            assert db.execute(
                "SELECT path FROM media_ops.pending_delete"
            ).fetchone() == ("uploads/example.jpg",)
        with self.assertRaisesRegex(ValueError, "fresh"):
            run("restore", folder)
        with psycopg.connect("service=quenya_target", autocommit=True) as db:
            self.assertIsNone(
                db.execute("SELECT to_regclass('public.unrelated')").fetchone()[0]
            )
            db.execute("UPDATE quenya.items SET title='different' WHERE id=1")
            with self.assertRaisesRegex(ValueError, "items"):
                run("verify", folder)
            db.execute("UPDATE quenya.items SET title='coat' WHERE id=1")
            db.execute("SELECT nextval('quenya.items_id_seq')")
            with self.assertRaisesRegex(ValueError, "sequences"):
                run("verify", folder)


class ScrapeFiles(unittest.TestCase):
    def test_resume_files(self):
        from compare_scrapes import compare

        with tempfile.TemporaryDirectory() as temp:
            a, b = Path(temp) / "original", Path(temp) / "copy"
            for root in (a, b):
                root.mkdir()
                (root / "all.jsonl").write_text("{}")
                (root / "progress.json").write_text("{}")
            compare(a, b)
            (b / "progress.json").write_text("[]")
            with self.assertRaisesRegex(ValueError, "1 files"):
                compare(a, b)


class Packaging(unittest.TestCase):
    def test_context(self):
        import release

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            release.context(folder)
            self.assertTrue((folder / "backend/app/aws_runtime.py").is_file())
            self.assertTrue(
                (folder / "backend/app/data/bpe_simple_vocab_16e6.txt.gz").is_file()
            )
            self.assertTrue((folder / "backend/seeds/seed_queries.txt").is_file())
            self.assertFalse((folder / "backend/data").exists())
            self.assertFalse(list(folder.rglob(".env*")))

    def test_migration_exit_code(self):
        from unittest.mock import MagicMock
        import release

        session = MagicMock()
        client = session.client.return_value
        client.run_task.return_value = {"tasks": [{"taskArn": "test"}]}
        outputs = dict(
            ClusterName="test", MigrationArn="test", JobsGroup="test", TaskSubnets="a,b"
        )
        for code in [1, None, 0]:
            client.describe_tasks.return_value = {
                "tasks": [{"containers": [{"exitCode": code}]}]
            }
            if code != 0:
                with self.assertRaises(RuntimeError):
                    release.migrate(session, outputs)
            else:
                release.migrate(session, outputs)
