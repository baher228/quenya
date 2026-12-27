"""Opt-in editorial renders. Only catalogue references leave the server."""
import base64
import binascii
import os
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException, Response

from app import allowances, images, rate_limit


def available(pieces: list[dict]) -> bool:
    if not os.getenv("QUENYA_LOOK_API_KEY") or not 1 <= len(pieces) <= 8:
        return False
    for piece in pieces:
        # Vinted tagging permission doesn't imply permission to create derivatives.
        if str(piece.get("source")).strip().lower() == "vinted":
            return False
        try:
            url = urlsplit(piece.get("image_url") or "")
            if url.scheme != "https" or not url.hostname or url.username is not None:
                return False
        except ValueError:
            return False
    return True


def render(owner: str, pieces: list[dict]) -> Response:
    if not available(pieces):
        raise HTTPException(409, "Model preview unavailable for these pieces.")
    def generate():
        return _generate(owner, pieces)

    if allowances.enabled():
        data = allowances.preview(owner, [p["id"] for p in pieces], generate)
    else:
        data = generate()
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


def _generate(owner, pieces):
    if rate_limit.check_and_hit(f"look:{owner}", limit=5, window_seconds=86400):
        raise HTTPException(429, "Daily preview limit reached. Try again tomorrow.")
    if allowances.enabled() and rate_limit.check_and_hit(
        "look:global:beta", limit=int(os.getenv("QUENYA_BETA_PREVIEW_DAILY_CAP", "100")),
        window_seconds=86400,
    ):
        raise HTTPException(503, "Previews are busy. Your allowance is unchanged.")
    image_references = []
    for item in pieces:
        image_url = item.get("image_url") or ""
        image_references.append(
            {"image_url": images.uniqlo_product_photo(image_url) or image_url}
        )
    try:
        result = httpx.post(
            "https://api.openai.com/v1/images/edits",
            headers={"Authorization": "Bearer " + os.environ["QUENYA_LOOK_API_KEY"]},
            timeout=95,
            json={
                "model": "gpt-image-2.6-flare",
                "images": image_references,
                "size": "1024x1536",
                "quality": "medium",
                "output_format": "jpeg",
                "prompt": (
                    "Create a single full-length fashion photograph of a fictional adult "
                    "model wearing all the referenced products together. Preserve cuts, "
                    "colours, prints, proportions and layering. Do not copy people from "
                    "references. Front three-quarter pose, natural daylight, subtle contact "
                    "shadow, plain warm ivory studio background #FCF2E3. Show head and "
                    "shoes fully. No captions, borders, additional accessories or collage."
                ),
            },
        )
        result.raise_for_status()
        data = base64.b64decode(result.json()["data"][0]["b64_json"], validate=True)
        if not data.startswith(b"\xff\xd8\xff"):
            raise ValueError("Expected JPEG")
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError, binascii.Error):
        raise HTTPException(502, "Preview unavailable. Your outfit is unchanged.") from None
    return data
