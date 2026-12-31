"""Upload both Vite builds, publishing HTML only after every asset verifies."""

import base64
import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[2]
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css",
    ".js": "application/javascript",
    ".txt": "text/plain",
    ".png": "image/png",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}


def publish(session):
    account = session.client("sts").get_caller_identity()["Account"]
    bucket = f"quenya-sites-{account}-eu-west-2"
    client = session.client("s3", region_name="eu-west-2")
    files = {}
    for site in ("frontend", "marketing"):
        root = ROOT / site / "dist"
        for path in root.rglob("*"):
            if path.is_dir():
                continue
            if (
                not path.resolve().is_relative_to(root.resolve())
                or path.suffix not in TYPES
            ):
                raise ValueError(f"Unexpected asset {path}")
            files[site + "/" + path.relative_to(root).as_posix()] = path
    required = {
        "frontend/index.html",
        "marketing/index.html",
        "marketing/privacy/index.html",
    }
    if not required <= files.keys():
        raise ValueError(
            "Build both sites, including marketing prerender, before publishing"
        )

    def upload(key):
        path = files[key]
        data = path.read_bytes()
        digest = base64.b64encode(hashlib.sha256(data).digest()).decode()
        cache = "no-cache, max-age=0, must-revalidate"
        if "/assets/" in key:
            cache = "public, max-age=31536000, immutable"
        elif "/shots/" in key:
            cache = "public, max-age=604800"
        target = dict(Bucket=bucket, Key=key, ExpectedBucketOwner=account)
        written = client.put_object(
            **target,
            Body=data,
            ContentType=TYPES[path.suffix],
            CacheControl=cache,
            ChecksumSHA256=digest,
        )
        result = client.head_object(**target, ChecksumMode="ENABLED")
        if not written.get("VersionId") or result.get("ChecksumSHA256") != digest:
            raise RuntimeError(f"Verification failed for {key}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        for html in (False, True):
            list(pool.map(upload, (k for k in files if k.endswith(".html") == html)))
    print(f"Verified {len(files)} site objects")


if __name__ == "__main__":
    publish(boto3.Session(region_name="eu-west-2"))
