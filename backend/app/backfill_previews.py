import argparse
import math
import time
from typing import Any

from app import db, images


def _display_image(image_url: str) -> bytes:
    if images.display_storage_enabled():
        return images.download_display_object(
            f"{images.image_key(image_url)}.jpg"
        )
    return images.image_path(image_url).read_bytes()


def _placeholder_image(image_url: str) -> bytes:
    """Bytes to blur for a hotlinked card: its CDN thumbnail if one exists."""
    thumbnail = images.thumbnail_image_url(image_url)
    if thumbnail is None:
        raise ValueError("No known thumbnail for this image host")
    return images.download_image_candidate(thumbnail)


def backfill(
    *,
    dry_run: bool = False,
    batch_size: int = 500,
    limit: int | None = None,
    sleep_seconds: float = 0,
    hotlinked: bool = False,
) -> dict[str, int]:
    """Build blurred placeholders for items that have none.

    By default this only reads copies the app has already stored (re-hosted
    images). With `hotlinked=True` it also downloads each hotlinked card's
    tiny CDN thumbnail (a few KB, where the retailer offers one), so cards
    that are served straight from the retailer get an instant placeholder too.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive")
    if sleep_seconds < 0 or not math.isfinite(sleep_seconds):
        raise ValueError("sleep_seconds must be finite and non-negative")
    db.init_db()
    scanned = built = failed = updated = 0
    last_id = None
    while limit is None or scanned < limit:
        batch_limit = (
            min(batch_size, limit - scanned) if limit is not None else batch_size
        )
        query = "SELECT id, image_url FROM items WHERE image_preview IS NULL"
        params: list[Any] = []
        if last_id is not None:
            query += " AND id > ?"
            params.append(last_id)
        query += " ORDER BY id LIMIT ?"
        params.append(batch_limit)
        with db.db_connection() as connection:
            rows = connection.execute(query, params).fetchall()
        if not rows:
            break
        if scanned and sleep_seconds:
            time.sleep(sleep_seconds)
        last_id = rows[-1]["id"]
        built_previews = []
        for row in rows:
            scanned += 1
            try:
                try:
                    content = _display_image(row["image_url"])
                except (OSError, RuntimeError, ValueError):
                    if not hotlinked:
                        raise
                    content = _placeholder_image(row["image_url"])
                preview = images.preview_data_url(content)
            except Exception:
                failed += 1
                continue
            built += 1
            if not dry_run:
                built_previews.append((row["id"], preview))
        if built_previews:
            with db.db_connection() as connection:
                for item_id, preview in built_previews:
                    cursor = connection.execute(
                        "UPDATE items SET image_preview=? "
                        "WHERE id=? AND image_preview IS NULL",
                        (preview, item_id),
                    )
                    updated += max(cursor.rowcount, 0)
    if updated:
        db.invalidate_live_catalogue()
    return {
        "scanned": scanned,
        "built": built,
        "failed": failed,
        "updated": updated,
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--sleep", type=float, default=0)
    parser.add_argument(
        "--hotlinked",
        action="store_true",
        help="Also fetch hotlinked cards' CDN thumbnails (a few KB each)",
    )
    args = parser.parse_args(argv)
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    if args.sleep < 0 or not math.isfinite(args.sleep):
        parser.error("--sleep must be finite and non-negative")
    counts = backfill(
        dry_run=args.dry_run,
        batch_size=args.batch_size,
        limit=args.limit,
        sleep_seconds=args.sleep,
        hotlinked=args.hotlinked,
    )
    print(
        f"Scanned {counts['scanned']}; built {counts['built']}; "
        f"failed {counts['failed']}; updated {counts['updated']}"
    )


if __name__ == "__main__":
    main()
