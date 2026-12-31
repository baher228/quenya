import io
import json
import os
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest
from botocore.exceptions import ClientError
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from app import aws_media, aws_runtime, embed, images, main
from scripts import aws_copy_media

DISPLAY = "a" * 40 + ".jpg"
UPLOAD = "b" * 32


def test_aws_store(monkeypatch):
    monkeypatch.setenv("QUENYA_IMAGE_STORE", "s3")
    monkeypatch.setenv("QUENYA_PERSIST_RETAIL_IMAGES", "1")
    assert (
        embed._image_source({"source": "vinted", "image_path": DISPLAY, "image_url": "source"})
        == "source"
    )
    monkeypatch.setenv("QUENYA_S3_BUCKET", "test")
    s3 = Mock()
    monkeypatch.setattr(aws_media, "client", lambda: s3)
    s3.generate_presigned_url.return_value = "https://test.invalid/signed"
    path = images.save_upload(UPLOAD, b"photo")
    assert s3.put_object.call_args.kwargs["Key"] == path == f"uploads/{UPLOAD}.jpg"
    assert s3.put_object.call_args.kwargs["CacheControl"] == "private, no-store"
    s3.get_object.return_value = {"Body": io.BytesIO(b"photo")}
    assert images.read_upload(path) == b"photo"
    with pytest.raises(ValueError):
        aws_media.display_url(path)
    images.upload_display_object(DISPLAY, b"item", "image/jpeg")
    assert s3.put_object.call_args.kwargs["Key"] == "display/" + DISPLAY
    assert embed._image_source({"image_path": DISPLAY}) == "https://test.invalid/signed"
    response = main.get_image(DISPLAY)
    assert response.status_code == 302 and "no-store" in response.headers["cache-control"]
    assert s3.generate_presigned_url.call_args.kwargs["ExpiresIn"] == 300
    images.delete_display_object(DISPLAY)
    s3.delete_object.assert_called_once_with(Bucket="test", Key="display/" + DISPLAY)


def test_copy_refuses_drift(monkeypatch):
    monkeypatch.setattr(images, "download_display_object", lambda _: b"source")
    write = Mock()
    monkeypatch.setattr(aws_media, "write", write)
    missing = ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
    monkeypatch.setattr(
        aws_media, "read", Mock(side_effect=[b"changed", missing, missing, b"source"])
    )
    with pytest.raises(ValueError, match="mismatch"):
        aws_copy_media.transfer((DISPLAY, False), copy=True)
    with pytest.raises(ClientError):
        aws_copy_media.transfer((DISPLAY, False), copy=False)
    write.assert_not_called()
    assert aws_copy_media.transfer((DISPLAY, False), copy=True) == 6
    write.assert_called_once_with(DISPLAY, b"source", False, exclusive=True)


def test_copy_policy(monkeypatch):
    db = MagicMock()
    cursor = db.cursor.return_value.__enter__.return_value
    cursor.__iter__.side_effect = [
        iter([("vinted", DISPLAY), ("retail", DISPLAY)]),
        iter([("uploads/key.jpg",)]),
    ]
    monkeypatch.setenv("QUENYA_PERSIST_RETAIL_IMAGES", "1")
    assert list(aws_copy_media.references(db)) == [(DISPLAY, False), ("uploads/key.jpg", True)]


def test_origin():
    api = FastAPI()

    @api.get("/api/test")
    def endpoint(request: Request):
        return [request.headers.get("x-quenya-origin"), request.headers.get("x-real-ip")]

    client = TestClient(aws_runtime.protected(api, b"trusted"))
    assert client.get("/api/test").status_code == 403
    assert client.get("/api/ready").status_code == 404
    result = client.get(
        "/api/test",
        headers={
            "x-quenya-origin": "trusted",
            "x-quenya-client": "127.0.0.2",
            "x-real-ip": "spoof",
        },
    )
    assert result.json() == [None, "127.0.0.2"]


def test_production_search_proxy(monkeypatch, tmp_path):
    settings = {
        "DB_PASSWORD": "example",
        "ORIGIN_TOKEN": "s" * 32,
        "RDS_CA_PEM": "test-cert",
        "QUENYA_VINTED_PROXY_URL": "https://quenya-api.vercel.app/",
    }
    monkeypatch.setenv("QUENYA_SETTINGS", json.dumps(settings))
    monkeypatch.setenv("RDS_HOST", "test.invalid")
    monkeypatch.setenv("RDS_DATABASE", "quenya_live")
    monkeypatch.setenv("QUENYA_DATABASE_URL", "")
    monkeypatch.setenv("QUENYA_VINTED_PROXY_URL", "")
    monkeypatch.delenv("QUENYA_VINTED_PROXY_URL")
    monkeypatch.setattr(aws_runtime.tempfile, "tempdir", str(tmp_path))
    aws_runtime.configure("worker")
    assert os.environ["QUENYA_VINTED_PROXY_URL"] == "https://app.quenya.co.uk"


def test_settings(monkeypatch, tmp_path):
    monkeypatch.setenv(
        "QUENYA_SETTINGS",
        json.dumps({"DB_PASSWORD": "x y'@", "ORIGIN_TOKEN": "s" * 32, "RDS_CA_PEM": "test-cert"}),
    )
    monkeypatch.setenv("RDS_HOST", "test.invalid")
    monkeypatch.setenv("RDS_DATABASE", "quenya_rehearsal")
    monkeypatch.setenv("QUENYA_DATABASE_URL", "")
    monkeypatch.setattr(aws_runtime.tempfile, "tempdir", str(tmp_path))
    assert aws_runtime.configure("api") == b"s" * 32
    info = conninfo_to_dict(os.environ["QUENYA_DATABASE_URL"])
    assert info["password"] == "x y'@" and info["user"] == "quenya_app"
    assert info["sslmode"] == "verify-full" and Path(info["sslrootcert"]).read_text() == "test-cert"


def test_timer_parity():
    root = Path(__file__).resolve().parents[2] / "deploy" / "vps"
    for source in aws_runtime.SOURCES:
        service = (root / f"quenya-ingest-{source}.service").read_text()
        assert " ".join(aws_runtime.commands(source)[0][2:]) in service
    for cmd in aws_runtime.commands("retention"):
        assert " ".join(cmd) in (root / "quenya-vinted-retention.service").read_text()


def test_upload_cleanup_excludes_catalogue_retention():
    assert aws_runtime.commands("upload_deletions") == []
    assert aws_runtime.LOCKS["upload_deletions"] == aws_runtime.LOCKS["retention"]


def test_lock_conflict(monkeypatch):
    db = MagicMock()
    db.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = (False,)
    monkeypatch.setenv("QUENYA_DATABASE_URL", "unused")
    monkeypatch.setattr(aws_runtime.psycopg, "connect", db)
    run = Mock()
    monkeypatch.setattr(aws_runtime.subprocess, "run", run)
    aws_runtime.scheduled("lv")
    run.assert_not_called()


@pytest.mark.parametrize(
    "code,error",
    [
        ("NoSuchKey", FileNotFoundError),
        ("404", FileNotFoundError),
        ("AccessDenied", ClientError),
    ],
)
def test_s3_display_fallback(monkeypatch, code, error):
    monkeypatch.setenv("QUENYA_IMAGE_STORE", "s3")
    read = Mock(side_effect=ClientError({"Error": {"Code": code}}, "GetObject"))
    monkeypatch.setattr(aws_media, "read", read)
    with pytest.raises(error):
        images.download_display_object(DISPLAY)


def test_upload_cleanup_uses_normalized_store(monkeypatch):
    db = MagicMock()
    conn = db.return_value.__enter__.return_value
    conn.execute.return_value.fetchone.return_value = (True,)
    monkeypatch.setenv("QUENYA_DATABASE_URL", "unused")
    monkeypatch.setenv("QUENYA_IMAGE_STORE", " S3 ")
    monkeypatch.setattr(aws_runtime.psycopg, "connect", db)
    drain = Mock()
    monkeypatch.setattr(aws_runtime, "drain_deletions", drain)
    aws_runtime.scheduled("upload_deletions")
    drain.assert_called_once_with(conn)
