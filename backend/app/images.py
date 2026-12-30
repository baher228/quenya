import base64
import hashlib
import io
import os
import re
from functools import lru_cache
from pathlib import Path
from threading import get_ident
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

import httpx
from PIL import Image, ImageOps

from app import aws_media
from app.config import (
    BACKEND_ROOT,
    QUENYA_IMAGE_MAX_SIDE,
    QUENYA_IMAGE_QUALITY,
    QUENYA_IMAGE_STORE,
    QUENYA_R2_ACCESS_KEY_ID,
    QUENYA_R2_ACCOUNT_ID,
    QUENYA_R2_BUCKET,
    QUENYA_R2_PUBLIC_URL,
    QUENYA_R2_SECRET_ACCESS_KEY,
    SPORT_IMAGE_UA,
)
from app.media_policy import IDENTIFYING_IMAGE_UA

IMAGE_DIR = BACKEND_ROOT / "data" / "img"
UPLOAD_DIR = BACKEND_ROOT / "data" / "uploads"
STORAGE_IMAGE_DIR = Path("/tmp/quenya-img")
STORAGE_BUCKET = "quenya-img"
BROWSER_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
)
ASOS_IMAGE_HOST = "images.asos-media.com"
ASOS_IMAGE_QUERY = "$n_640w$&wid=640&fit=constrain"
ASOS_IMAGE_UA = "curl/8.5.0"
SPORT_IMAGE_DOMAINS = (
    "gymshark.com",
    "nike.com",
    "underarmour.co.uk",
    "lululemon.co.uk",
    "decathlon.co.uk",
    "sportsdirect.com",
    "cotswoldoutdoor.com",
    "arcteryx.com",
    "montane.com",
    "rab.equipment",
    "ellis-brigham.com",
    "patagonia.com",
)


def uniqlo_product_photo(url: str) -> str | None:
    """Map a 100px Uniqlo colour chip to the same product and colour."""
    if "/chip/" not in url:
        return None
    parts = urlsplit(url)
    if parts.hostname != "image.uniqlo.com":
        return None
    match = re.fullmatch(
        r"/UQ/ST3/WesternCommon/imagesgoods/([0-9]+)/chip/goods_([0-9]{2})_\1_chip\.jpg",
        parts.path,
    )
    if not match:
        return None
    product, colour = match.groups()
    return (
        f"https://image.uniqlo.com/UQ/ST3/WesternCommon/imagesgoods/{product}"
        f"/item/goods_{colour}_{product}_3x4.jpg"
    )


def normalize_image_url(url: str) -> str:
    parts = urlsplit(url)
    if (parts.hostname or "").lower() != ASOS_IMAGE_HOST:
        return url
    return urlunsplit((parts.scheme, parts.netloc, parts.path, ASOS_IMAGE_QUERY, ""))


def encode_display_jpeg(content: bytes) -> bytes:
    with Image.open(io.BytesIO(content)) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
        image.thumbnail(
            (QUENYA_IMAGE_MAX_SIDE, QUENYA_IMAGE_MAX_SIDE),
            Image.Resampling.LANCZOS,
        )
        output = io.BytesIO()
        image.save(
            output,
            format="JPEG",
            quality=QUENYA_IMAGE_QUALITY,
            optimize=True,
            progressive=True,
        )
    return output.getvalue()


def preview_data_url(content: bytes) -> str:
    with Image.open(io.BytesIO(content)) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
        image.thumbnail((24, 24), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=45, optimize=True)
    encoded = base64.b64encode(output.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def card_image_url(url: str) -> str:
    """Smallest-good CDN variant for a hotlinked card image.

    Applies only to what the phone is sent for a swipe card. It never touches
    the URL the backend downloads for re-hosting or tagging (`upscale_image_url`
    is the opposite direction, for full-resolution copies).

    Centra-hosted shops (COS, Arket, &Other Stories) name variants by size in
    the filename. The listing payloads give `_xxl`, which measured 2000x3000 px
    and ~1.1 MB for one COS image; the same photo as `_xl` is 1600x2400 and
    ~0.6 MB. A phone card is at most ~430 CSS px wide (about 1300 device px at
    3x), so `_xl` is visually identical and roughly halves the download. Only
    host/variant pairs that were verified to exist are rewritten; everything
    else is returned unchanged rather than risk a 404 image.
    """
    if not url:
        return url
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if not any(
        host == domain or host.endswith(f".{domain}")
        for domain in CENTRA_IMAGE_DOMAINS
    ):
        return url
    directory, _, filename = parts.path.rpartition("/")
    stem, dot, extension = filename.rpartition(".")
    if not dot:
        return url
    for oversized, sized in CENTRA_CARD_VARIANTS:
        if stem.endswith(oversized):
            return urlunsplit(
                (
                    parts.scheme,
                    parts.netloc,
                    f"{directory}/{stem[: -len(oversized)]}{sized}{dot}{extension}",
                    parts.query,
                    parts.fragment,
                )
            )
    return url


# Centra shops whose image CDN names size variants in the filename.
CENTRA_IMAGE_DOMAINS = (
    "cos.com",
    "arket.com",
    "stories.com",
)
# (suffix in the stored listing payload, smaller suffix to serve). `_xl` is
# 1600x2400 and exists for every verified host; `_m` (400x600) would look soft
# on a full-width card.
CENTRA_CARD_VARIANTS = (("_xxl-1", "_xl-1"),)
# The CDN's ~100x150 thumbnail (2-4 KB), used to build a blurred placeholder.
CENTRA_THUMBNAIL_VARIANT = "_xs-1"


def thumbnail_image_url(url: str) -> str | None:
    """Tiny CDN variant to build a blurred placeholder from, or None.

    Only hosts and variants verified on the live CDN. Returns None when the
    image has no known thumbnail, so callers never guess a URL that might 404.
    """
    if not url:
        return None
    card = card_image_url(url)
    parts = urlsplit(card)
    host = (parts.hostname or "").lower()
    if not any(
        host == domain or host.endswith(f".{domain}")
        for domain in CENTRA_IMAGE_DOMAINS
    ):
        return None
    directory, _, filename = parts.path.rpartition("/")
    stem, dot, extension = filename.rpartition(".")
    if not dot:
        return None
    for _oversized, sized in CENTRA_CARD_VARIANTS:
        if stem.endswith(sized):
            return urlunsplit(
                (
                    parts.scheme,
                    parts.netloc,
                    f"{directory}/{stem[: -len(sized)]}{CENTRA_THUMBNAIL_VARIANT}"
                    f"{dot}{extension}",
                    parts.query,
                    parts.fragment,
                )
            )
    return None


def upscale_image_url(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host == "assets.burberry.com":
        query = parse_qsl(parts.query, keep_blank_values=True)
        if any(key == "wid" and value == "640" for key, value in query) and any(
            key == "hei" and value == "852" for key, value in query
        ):
            query = [
                (
                    key,
                    "1600"
                    if key == "wid" and value == "640"
                    else "2133"
                    if key == "hei" and value == "852"
                    else value,
                )
                for key, value in query
            ]
            return urlunsplit(
                (
                    parts.scheme,
                    parts.netloc,
                    parts.path,
                    urlencode(query, doseq=True),
                    parts.fragment,
                )
            )
    if host == "img.ssensemedia.com" and "h_960,w_960" in parts.path:
        return urlunsplit(
            (
                parts.scheme,
                parts.netloc,
                parts.path.replace("h_960,w_960", "h_1600,w_1600"),
                parts.query,
                parts.fragment,
            )
        )
    return url


def _image_headers(url: str, referer: str | None = None) -> dict[str, str]:
    host = (urlsplit(url).hostname or "").lower()
    is_asos_image = host == ASOS_IMAGE_HOST
    is_sport_image = any(
        host == domain or host.endswith(f".{domain}")
        for domain in SPORT_IMAGE_DOMAINS
    )
    is_vinted_cdn = "vinted." in host or host.endswith(".vinted.net")
    # Prefer an honest identifying UA; keep narrow exceptions for shops that
    # block non-browser agents on their CDNs.
    if is_asos_image:
        user_agent = ASOS_IMAGE_UA
    elif is_sport_image:
        user_agent = SPORT_IMAGE_UA
    elif is_vinted_cdn:
        user_agent = IDENTIFYING_IMAGE_UA
    else:
        user_agent = IDENTIFYING_IMAGE_UA
    headers = {"User-Agent": user_agent}
    if referer:
        headers["Referer"] = referer
    return headers


_shared_http_client: httpx.Client | None = None


def _http_client() -> httpx.Client:
    """Shared client so ingest/tagging reuse TCP connections to CDNs."""
    global _shared_http_client
    if _shared_http_client is None:
        _shared_http_client = httpx.Client(
            timeout=httpx.Timeout(12.0, connect=5.0),
            follow_redirects=True,
            limits=httpx.Limits(
                max_connections=16,
                max_keepalive_connections=8,
                keepalive_expiry=30.0,
            ),
        )
    return _shared_http_client


def download_image_candidate(
    url: str,
    *,
    referer: str | None = None,
    minimum_bytes: int = 0,
) -> bytes:
    normalized_url = normalize_image_url(url)
    headers = _image_headers(normalized_url, referer)
    is_asos_image = (urlsplit(normalized_url).hostname or "").lower() == ASOS_IMAGE_HOST
    for attempt in range(2 if is_asos_image else 1):
        try:
            response = _http_client().get(normalized_url, headers=headers)
            response.raise_for_status()
            content = response.content
            if len(content) < minimum_bytes:
                raise ValueError("Image download is smaller than expected")
            with Image.open(io.BytesIO(content)) as image:
                image.verify()
            return content
        except httpx.TimeoutException:
            if attempt == 1 or not is_asos_image:
                raise
        except (httpx.HTTPError, OSError, ValueError):
            raise
    raise ValueError("No image URL was available")


def download_display_image(
    url: str,
    *,
    referer: str | None = None,
    minimum_bytes: int = 0,
) -> bytes:
    normalized_url = normalize_image_url(url)
    upscaled_url = upscale_image_url(normalized_url)
    candidates = [upscaled_url]
    if upscaled_url != normalized_url:
        candidates.append(normalized_url)
    last_error: Exception | None = None
    for candidate in candidates:
        try:
            return download_image_candidate(
                candidate,
                referer=referer,
                minimum_bytes=minimum_bytes,
            )
        except (httpx.HTTPError, OSError, ValueError) as exc:
            last_error = exc
    if last_error is not None:
        raise last_error
    raise ValueError("No image URL was available")


def storage_enabled() -> bool:
    return image_store() == "supabase" and supabase_storage_enabled()


def image_store() -> str:
    selected = os.getenv("QUENYA_IMAGE_STORE", QUENYA_IMAGE_STORE).strip().lower()
    selected = selected or "supabase"
    if selected not in {"supabase", "r2", "s3"}:
        raise ValueError("QUENYA_IMAGE_STORE must be 'supabase', 'r2' or 's3'")
    return selected


def supabase_storage_enabled() -> bool:
    return bool(os.getenv("SUPABASE_URL") and os.getenv("SUPABASE_SECRET_KEY"))


def display_storage_enabled() -> bool:
    return image_store() in {"r2", "s3"} or storage_enabled()


def s3_enabled() -> bool:
    return image_store() == "s3"


def r2_enabled() -> bool:
    return image_store() == "r2"


def _image_dir() -> Path:
    return STORAGE_IMAGE_DIR if display_storage_enabled() else IMAGE_DIR


def _storage_credentials() -> tuple[str, str]:
    base_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    secret = os.getenv("SUPABASE_SECRET_KEY", "")
    if not base_url or not secret:
        raise RuntimeError("SUPABASE_URL and SUPABASE_SECRET_KEY are required")
    return base_url, secret


def storage_object_url(path: str) -> str:
    base_url, _secret = _storage_credentials()
    return (
        f"{base_url}/storage/v1/object/{STORAGE_BUCKET}/"
        f"{quote(path, safe='/')}"
    )


def storage_public_url(path: str) -> str:
    base_url, _secret = _storage_credentials()
    return (
        f"{base_url}/storage/v1/object/public/{STORAGE_BUCKET}/"
        f"{quote(path, safe='/')}"
    )


def _r2_credentials() -> tuple[str, str, str]:
    account_id = os.getenv("QUENYA_R2_ACCOUNT_ID", QUENYA_R2_ACCOUNT_ID)
    access_key = os.getenv("QUENYA_R2_ACCESS_KEY_ID", QUENYA_R2_ACCESS_KEY_ID)
    secret_key = os.getenv(
        "QUENYA_R2_SECRET_ACCESS_KEY", QUENYA_R2_SECRET_ACCESS_KEY
    )
    if not account_id or not access_key or not secret_key:
        raise RuntimeError(
            "QUENYA_R2_ACCOUNT_ID, QUENYA_R2_ACCESS_KEY_ID and "
            "QUENYA_R2_SECRET_ACCESS_KEY are required"
        )
    return account_id, access_key, secret_key


def _r2_bucket() -> str:
    return os.getenv("QUENYA_R2_BUCKET", QUENYA_R2_BUCKET) or "quenya"


@lru_cache(maxsize=2)
def _cached_r2_client(account_id: str, access_key: str, secret_key: str):
    import boto3

    return boto3.client(
        "s3",
        endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="auto",
    )


def _r2_client():
    return _cached_r2_client(*_r2_credentials())


def upload_r2_object(path: str, content: bytes, content_type: str = "image/jpeg") -> None:
    try:
        _r2_client().put_object(
            Bucket=_r2_bucket(),
            Key=path,
            Body=content,
            ContentType=content_type,
            CacheControl="public, max-age=2592000",
        )
    except Exception as exc:
        raise RuntimeError(f"R2 upload failed ({type(exc).__name__})") from None


def download_r2_object(path: str) -> bytes:
    try:
        response = _r2_client().get_object(Bucket=_r2_bucket(), Key=path)
        return response["Body"].read()
    except Exception as exc:
        raise RuntimeError(f"R2 download failed ({type(exc).__name__})") from None


def r2_public_url(path: str) -> str:
    public_url = os.getenv("QUENYA_R2_PUBLIC_URL", QUENYA_R2_PUBLIC_URL).rstrip("/")
    if not public_url:
        raise RuntimeError("QUENYA_R2_PUBLIC_URL is required for R2 image redirects")
    return f"{public_url}/{quote(path, safe='/')}"


def download_display_object(path: str) -> bytes:
    if s3_enabled():
        from botocore.exceptions import ClientError

        try:
            return aws_media.read(path)
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in {"NoSuchKey", "404"}:
                raise
            raise FileNotFoundError(path) from exc
    if r2_enabled():
        return download_r2_object(path)
    return download_storage_object(path)


def upload_display_object(path: str, content: bytes, content_type: str) -> None:
    if s3_enabled():
        return aws_media.write(path, content)
    if r2_enabled():
        upload_r2_object(path, content, content_type)
    elif storage_enabled():
        upload_storage_object(path, content, content_type)


def persist_display_image(url: str, content: bytes) -> str:
    key = f"{image_key(url)}.jpg"
    if display_storage_enabled():
        upload_display_object(key, content, "image/jpeg")
        return key
    return str(image_path(url))


def delete_display_object(path: str) -> None:
    """Best-effort delete of a previously uploaded display object."""
    if s3_enabled():
        return aws_media.delete(path)
    if r2_enabled():
        try:
            _r2_client().delete_object(Bucket=_r2_bucket(), Key=path)
        except Exception as exc:
            raise RuntimeError(
                f"R2 delete failed ({type(exc).__name__})"
            ) from None
        return
    if storage_enabled():
        _base_url, secret = _storage_credentials()
        response = httpx.delete(
            storage_object_url(path),
            headers=_storage_headers(secret),
            timeout=15,
        )
        if response.status_code not in {200, 404}:
            response.raise_for_status()


def fetch_image_bytes(
    url: str,
    *,
    persist: bool = False,
    referer: str | None = None,
) -> bytes:
    """Download and re-encode a listing image.

    When persist is False (default for Vinted / optional retail), bytes stay
    in memory only — nothing is written to disk or object storage.
    """
    content = encode_display_jpeg(
        download_display_image(url, referer=referer)
    )
    if persist:
        destination = image_path(url)
        _write_image(destination, content)
        if display_storage_enabled():
            upload_display_object(
                f"{image_key(url)}.jpg", content, "image/jpeg"
            )
    return content


def _storage_headers(secret: str, *, content_type: str | None = None) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {secret}",
        "apikey": secret,
    }
    if content_type:
        headers["Content-Type"] = content_type
        headers["x-upsert"] = "true"
    return headers


def download_storage_object(path: str) -> bytes:
    _base_url, secret = _storage_credentials()
    response = httpx.get(
        storage_object_url(path),
        headers=_storage_headers(secret),
        follow_redirects=True,
        timeout=15,
    )
    response.raise_for_status()
    return response.content


def upload_storage_object(path: str, content: bytes, content_type: str) -> None:
    _base_url, secret = _storage_credentials()
    response = httpx.post(
        storage_object_url(path),
        content=content,
        headers=_storage_headers(secret, content_type=content_type),
        timeout=15,
    )
    response.raise_for_status()


def save_upload(key: str, content: bytes) -> str:
    if s3_enabled():
        storage_path = f"uploads/{key}.jpg"
        aws_media.write(storage_path, content, private=True)
        return storage_path
    if supabase_storage_enabled():
        storage_path = f"uploads/{key}.jpg"
        upload_storage_object(storage_path, content, "image/jpeg")
        return storage_path
    path = UPLOAD_DIR / f"{key}.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return str(path)


def read_upload(path: str) -> bytes:
    if s3_enabled():
        return aws_media.read(path, private=True)
    if supabase_storage_enabled():
        if path.startswith("uploads/"):
            return download_storage_object(path)
        local_path = Path(path)
        if not local_path.is_file():
            return download_storage_object(f"uploads/{local_path.name}")
    return Path(path).read_bytes()


def image_key(url: str) -> str:
    return hashlib.sha1(normalize_image_url(url).encode("utf-8")).hexdigest()


def image_path(url: str) -> Path:
    return _image_dir() / f"{image_key(url)}.jpg"


def cached_image_path(key: str) -> Path:
    if len(key) != 40 or any(char not in "0123456789abcdef" for char in key):
        raise ValueError("Invalid image cache key")
    return _image_dir() / f"{key}.jpg"


def _write_image(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.stem}.{get_ident()}.tmp")
    temporary.write_bytes(content)
    temporary.replace(path)


def image_data_url(url: str, *, persist: bool = True) -> str:
    """Return a data URL for tagging/LLM use.

    persist=True keeps the legacy cache+upload behaviour for sources that are
    allowed to re-host images. persist=False fetches into memory only.
    """
    normalized_url = normalize_image_url(url)
    if not persist:
        content = fetch_image_bytes(normalized_url, persist=False)
        encoded = base64.b64encode(content).decode("ascii")
        return f"data:image/jpeg;base64,{encoded}"

    destination = image_path(normalized_url)
    if not destination.exists():
        content = None
        if display_storage_enabled():
            try:
                content = download_display_object(
                    f"{image_key(normalized_url)}.jpg"
                )
            except Exception:
                pass
            if content is not None:
                _write_image(destination, content)
        if content is None:
            content = fetch_image_bytes(normalized_url, persist=True)
    encoded = base64.b64encode(destination.read_bytes()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def _fetch_image(normalized_url: str) -> bytes:
    return fetch_image_bytes(normalized_url, persist=False)
