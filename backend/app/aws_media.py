"""Private S3 objects. Only catalogue hashes can produce a signed URL."""

import os
import re
from functools import lru_cache
from pathlib import PurePosixPath


@lru_cache(maxsize=1)
def client():
    import boto3
    from botocore.config import Config

    return boto3.client("s3", region_name="eu-west-2", config=Config(signature_version="s3v4"))


def key(path, private=False):
    filename = PurePosixPath(path).name
    if private:
        if not re.fullmatch(r"[0-9a-f]{32}\.jpg", filename):
            raise ValueError("Invalid upload key")
        return "uploads/" + filename
    if not re.fullmatch(r"[0-9a-f]{40}\.jpg", filename):
        raise ValueError("Invalid display key")
    return "display/" + filename


def location(path, private=False):
    return {"Bucket": os.environ["QUENYA_S3_BUCKET"], "Key": key(path, private)}


def read(path, private=False):
    return client().get_object(**location(path, private))["Body"].read()


def write(path, content, private=False, exclusive=False):
    client().put_object(
        **location(path, private),
        Body=content,
        ContentType="image/jpeg",
        CacheControl="private, no-store" if private else "public, max-age=86400",
        ChecksumAlgorithm="SHA256",
        **({"IfNoneMatch": "*"} if exclusive else {}),
    )


def delete(path, private=False):
    client().delete_object(**location(path, private))


def display_url(path):
    return client().generate_presigned_url("get_object", Params=location(path), ExpiresIn=300)
