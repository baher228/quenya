import base64
import io
import sqlite3
from contextlib import contextmanager

import httpx
from PIL import Image

from app import backfill_previews, db, images, look_preview, phase2_api, tagging
from app.backfill_previews import backfill


def _image_bytes(size: tuple[int, int] = (640, 480)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, "navy").save(buffer, format="PNG")
    return buffer.getvalue()


def _record(item_id: str, image_url: str) -> dict:
    return {
        "id": item_id,
        "source": "retail",
        "source_url": f"https://shop.example/{item_id}",
        "title": "Navy jacket",
        "price_gbp": 80,
        "image_url": image_url,
        "raw_json": {},
    }


def test_preview_data_url_is_a_small_24px_jpeg():
    preview = images.preview_data_url(_image_bytes((600, 300)))
    assert preview.startswith("data:image/jpeg;base64,")
    decoded = base64.b64decode(preview.partition(",")[2])
    with Image.open(io.BytesIO(decoded)) as image:
        assert max(image.size) <= 24
        assert image.format == "JPEG"
    assert len(preview) < 1500


def test_uniqlo_swatch_uses_matching_product_and_discards_old_preview(monkeypatch):
    base = "https://image.uniqlo.com/UQ/ST3/WesternCommon/imagesgoods/483819"
    chip = f"{base}/chip/goods_01_483819_chip.jpg?width=100"
    photo = f"{base}/item/goods_01_483819_3x4.jpg"
    row = {**_record("uniqlo.com:483819", chip), "image_preview": "old swatch"}
    for persist in ("0", "1"):
        monkeypatch.setenv("QUENYA_PERSIST_RETAIL_IMAGES", persist)
        item = phase2_api._public_item(row)
        assert item["image"] == item["image_url"] == photo
        assert item["image_preview"] is None
    assert images.uniqlo_product_photo(photo) is None
    assert images.uniqlo_product_photo(chip.replace("image.uniqlo.com", "example.org")) is None
    assert images.uniqlo_product_photo(chip.replace("01_483819", "01_999999")) is None


def test_model_preview_uses_full_uniqlo_photo_for_legacy_chips(monkeypatch, tmp_path):
    # Keep real allowance checks, but never reuse a local preview or reservation.
    monkeypatch.delenv("QUENYA_DATABASE_URL", raising=False)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "look.sqlite")
    db.init_db()
    monkeypatch.setenv("QUENYA_LOOK_API_KEY", "fixture")
    monkeypatch.setattr(look_preview.rate_limit, "check_and_hit", lambda *args, **kwargs: False)
    base = "https://image.uniqlo.com/UQ/ST3/WesternCommon/imagesgoods/483819"
    chip = f"{base}/chip/goods_01_483819_chip.jpg"
    photo = f"{base}/item/goods_01_483819_3x4.jpg"
    request = {}

    def post(_target, *, json, **_kwargs):
        request.update(json)
        return httpx.Response(
            200,
            request=httpx.Request("POST", "https://api.openai.com/v1/images/edits"),
            json={"data": [{"b64_json": "/9j/"}]},
        )

    monkeypatch.setattr(look_preview.httpx, "post", post)
    look_preview.render(
        "owner", [{"id": "uniqlo.com:483819", "source": "retail", "image_url": chip}]
    )

    assert request["images"] == [{"image_url": photo}]


def test_public_item_includes_preview_without_raw_json():
    preview = "data:image/jpeg;base64,preview"
    public = phase2_api._public_item(
        {"id": "item", "image_url": None, "image_preview": preview, "raw_json": "private"}
    )
    assert public["image_preview"] == preview
    assert "raw_json" not in public


def test_sqlite_migration_adds_preview_to_existing_items_table(
    monkeypatch, tmp_path
):
    monkeypatch.delenv("QUENYA_DATABASE_URL", raising=False)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "old.sqlite")
    db._INITIALIZED_DATABASES.clear()
    with sqlite3.connect(db.DB_PATH) as connection:
        connection.executescript(db.SCHEMA.replace("    image_preview TEXT,\n", ""))

    db.init_db()
    with db.db_connection() as connection:
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(items)")
        }
    assert "image_preview" in columns
    db._INITIALIZED_DATABASES.clear()


def test_tagging_ingest_persists_preview_without_redownloading(
    monkeypatch, tmp_path
):
    monkeypatch.delenv("QUENYA_DATABASE_URL", raising=False)
    monkeypatch.setenv("QUENYA_PERSIST_RETAIL_IMAGES", "1")
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "ingest.sqlite")
    monkeypatch.setattr(images, "IMAGE_DIR", tmp_path / "images")
    monkeypatch.setattr(images, "display_storage_enabled", lambda: False)
    db._INITIALIZED_DATABASES.clear()
    db.init_db()
    record = _record("ingested", "https://images.example/item.jpg")
    cached_path = images.image_path(record["image_url"])
    cached_path.parent.mkdir(parents=True, exist_ok=True)
    cached_path.write_bytes(_image_bytes())
    db.insert_items([record])

    tagging.user_content(record)
    db.save_tags(
        record["id"], {"slot": "outerwear"}, None,
        image_preview=record["image_preview"],
    )
    db.save_tags(record["id"], {"slot": "outerwear"}, None, image_preview=None)

    preview = db.get_item(record["id"])["image_preview"]
    assert preview.startswith("data:image/jpeg;base64,")
    assert db.live_catalogue()[0]["image_preview"] == preview
    db._INITIALIZED_DATABASES.clear()


def test_backfill_dry_run_and_real_run_skip_failures(monkeypatch, tmp_path):
    monkeypatch.delenv("QUENYA_DATABASE_URL", raising=False)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "backfill.sqlite")
    db._INITIALIZED_DATABASES.clear()
    db.init_db()
    records = [
        _record("a-item", "https://images.example/a.jpg"),
        _record("b-item", "https://images.example/b.jpg"),
        _record("c-item", "https://images.example/c.jpg"),
    ]
    db.insert_items(records)
    content = _image_bytes()

    def download(path: str) -> bytes:
        assert active_connections == 0
        if path == f"{images.image_key(records[1]['image_url'])}.jpg":
            raise OSError("missing image")
        return content

    monkeypatch.setattr(images, "display_storage_enabled", lambda: True)
    monkeypatch.setattr(images, "download_display_object", download)
    original_db_connection = db.db_connection
    active_connections = 0
    connection_statements = []

    @contextmanager
    def tracked_db_connection():
        nonlocal active_connections
        with original_db_connection() as connection:
            active_connections += 1
            statements = []

            class TrackedConnection:
                def execute(self, query, params=()):
                    statements.append(query.lstrip().split(maxsplit=1)[0].upper())
                    return connection.execute(query, params)

            try:
                yield TrackedConnection()
            finally:
                active_connections -= 1
                connection_statements.append(statements)

    sleep_calls = []
    with monkeypatch.context() as patcher:
        patcher.setattr(db, "db_connection", tracked_db_connection)
        dry_run = backfill(dry_run=True, batch_size=1)

    assert dry_run == {"scanned": 3, "built": 2, "failed": 1, "updated": 0}
    assert all(db.get_item(record["id"])["image_preview"] is None for record in records)
    with monkeypatch.context() as patcher:
        patcher.setattr(db, "db_connection", tracked_db_connection)
        patcher.setattr(backfill_previews.time, "sleep", sleep_calls.append)
        result = backfill(batch_size=2, limit=3, sleep_seconds=0.25)

    assert sleep_calls == [0.25]
    assert active_connections == 0
    assert connection_statements == [
        ["SELECT"], ["SELECT"], ["SELECT"], ["SELECT"],
        ["SELECT"], ["UPDATE"], ["SELECT"], ["UPDATE"],
    ]

    assert result == {"scanned": 3, "built": 2, "failed": 1, "updated": 2}
    assert db.get_item("a-item")["image_preview"].startswith("data:image/jpeg;base64,")
    assert db.get_item("b-item")["image_preview"] is None
    assert db.get_item("c-item")["image_preview"].startswith("data:image/jpeg;base64,")
    db._INITIALIZED_DATABASES.clear()


def test_thumbnail_image_url_only_for_verified_centra_hosts():
    centra = "https://media.cos.com/assets/00/ab/cd/abcdef_xxl-1.jpg"
    assert images.thumbnail_image_url(centra) == (
        "https://media.cos.com/assets/00/ab/cd/abcdef_xs-1.jpg"
    )
    # Already card-sized input still resolves to the same thumbnail.
    assert images.thumbnail_image_url(centra.replace("_xxl-1", "_xl-1")) == (
        "https://media.cos.com/assets/00/ab/cd/abcdef_xs-1.jpg"
    )
    # Unknown hosts and hosts without a size variant return None, never a guess.
    assert images.thumbnail_image_url(
        "https://media.example.test/assets/00/ab/cd/abcdef_xxl-1.jpg"
    ) is None
    assert images.thumbnail_image_url("https://images1.vinted.net/t/05_003dd/f800/x.webp") is None
    assert images.thumbnail_image_url("") is None


def test_hotlinked_backfill_blurs_the_cdn_thumbnail(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "hotlinked.sqlite")
    db._INITIALIZED_DATABASES.clear()
    monkeypatch.setattr(images, "display_storage_enabled", lambda: False)
    monkeypatch.setattr(images, "IMAGE_DIR", tmp_path / "img")
    requested = []

    def fake_download(url, **_kwargs):
        requested.append(url)
        return _image_bytes((100, 150))

    monkeypatch.setattr(images, "download_image_candidate", fake_download)
    record = _record("cos-item", "https://media.cos.com/assets/00/ab/cd/abcdef_xxl-1.jpg")
    db.insert_items([record])

    # Without --hotlinked a hotlinked row has nothing local to read, so it is skipped.
    skipped = backfill(batch_size=10)
    assert skipped == {"scanned": 1, "built": 0, "failed": 1, "updated": 0}
    assert requested == []

    result = backfill(batch_size=10, hotlinked=True)

    assert requested == ["https://media.cos.com/assets/00/ab/cd/abcdef_xs-1.jpg"]
    assert result == {"scanned": 1, "built": 1, "failed": 0, "updated": 1}
    stored = db.get_item("cos-item")["image_preview"]
    assert stored.startswith("data:image/jpeg;base64,")
    assert len(stored) < 1500


def test_hotlinked_backfill_leaves_hosts_without_a_thumbnail_alone(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "no-thumbnail.sqlite")
    db._INITIALIZED_DATABASES.clear()
    monkeypatch.setattr(images, "display_storage_enabled", lambda: False)
    monkeypatch.setattr(images, "IMAGE_DIR", tmp_path / "img")
    monkeypatch.setattr(
        images,
        "download_image_candidate",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("must not fetch")),
    )
    db.insert_items([_record("v", "https://images1.vinted.net/t/05_003dd/f800/x.webp")])

    result = backfill(batch_size=10, hotlinked=True)

    assert result == {"scanned": 1, "built": 0, "failed": 1, "updated": 0}
    assert db.get_item("v")["image_preview"] is None


def test_public_item_sends_the_hotlinked_preview_but_never_for_vinted():
    preview = "data:image/jpeg;base64,preview"
    retail = phase2_api._public_item(
        {
            "id": "retail:cos",
            "source": "retail",
            "image_url": "https://media.cos.com/assets/00/ab/cd/abcdef_xxl-1.jpg",
            "image_preview": preview,
            "tags": {"slot": "top"},
        }
    )
    assert retail["image_preview"] == preview
    assert retail["image"].endswith("_xl-1.jpg")

    vinted = phase2_api._public_item(
        {
            "id": "vinted:1",
            "source": "vinted",
            "image_url": "https://images1.vinted.net/t/hotlink.jpg",
            "image_preview": preview,
            "tags": {"slot": "top"},
        }
    )
    assert vinted["image_preview"] is None
