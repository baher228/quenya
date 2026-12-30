"""Copy only referenced objects to the fresh AWS bucket. Never modify the source."""

import argparse
import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from itertools import islice

import psycopg
from botocore.exceptions import ClientError

from app import aws_media, images, media_policy


def references(conn):
    with conn.cursor(name="display_inventory") as cursor:
        cursor.execute("""SELECT DISTINCT source, image_path FROM quenya.items
                       WHERE image_path IS NOT NULL AND image_path <> ''""")
        for source, path in cursor:
            if source and media_policy.persist_listing_images(source):
                yield path, False
    with conn.cursor(name="private_inventory") as cursor:
        cursor.execute("SELECT DISTINCT image_path FROM quenya.uploads")
        for (path,) in cursor:
            yield path, True


def transfer(item, *, copy):
    path, private = item
    key = aws_media.key(path, private)
    if private:
        if path != key:
            raise ValueError("Resolve noncanonical upload paths before migration")
        data = images.download_storage_object(path)
    else:
        data = images.download_display_object(key.removeprefix("display/"))
    if not data:
        raise ValueError("Empty source object")
    try:
        restored = aws_media.read(path, private)
    except ClientError as exc:
        if not copy or exc.response["Error"]["Code"] not in {"NoSuchKey", "404"}:
            raise
        aws_media.write(path, data, private, exclusive=True)
        restored = aws_media.read(path, private)
    if hashlib.sha256(data).digest() != hashlib.sha256(restored).digest():
        raise ValueError("Content mismatch, target left intact")
    return len(data)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--copy", action="store_true", help="Default is verify only")
    parser.add_argument("--production", action="store_true")
    args = parser.parse_args()
    if images.s3_enabled() or not images.display_storage_enabled():
        parser.error("Configure the existing Supabase or R2 source")
    service = "quenya_live_target" if args.production else "quenya_target"
    expected = "quenya_live" if args.production else "quenya_rehearsal"
    size = count = 0
    with psycopg.connect(service=service) as conn, ThreadPoolExecutor(max_workers=4) as pool:
        if (
            conn.info.dbname != expected
            or conn.info.get_parameters().get("sslmode") != "verify-full"
        ):
            raise ValueError("Check the target database and TLS settings")
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET LOCAL row_security = off")
        entries = references(conn)
        while batch := list(islice(entries, 32)):
            results = pool.map(lambda item: transfer(item, copy=args.copy), batch)
            size += sum(results)
            count += len(batch)
    print(
        f"Verified {count} objects, {size} bytes. Retail persistence: "
        f"{os.getenv('QUENYA_PERSIST_RETAIL_IMAGES', '0')}"
    )


if __name__ == "__main__":
    main()
