"""Variant-aware stock decisions shared by styling and test checkout."""

import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

import httpx
from fastapi import HTTPException

from app.rank import tags_for
from app.sources import SOLD, stock_key

AVAILABLE = {"available", "instock", "limitedavailability"}


def pence(price):
    try:
        amount = Decimal(str(price))
        if amount.is_finite() and Decimal("0.01") <= amount <= 1_000_000:
            pennies = amount * 100
            if pennies == int(pennies):
                return int(pennies)
    except InvalidOperation:
        pass
    raise HTTPException(409, "A price could not be verified. Refresh the outfit.")


def _normal(size):
    return re.sub(r"^(UK|W)(?=\d)", "", "".join(str(size or "").upper().split()))


def _variant(row, wanted):
    # Catalogue imports may contain a per-size offer list. Never infer that all
    # variants are available from a product-level InStock flag.
    raw = row.get("raw_json")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    if not isinstance(raw, dict):
        return None
    variants = raw.get("size_offers")
    if not isinstance(variants, list) or not wanted:
        return None
    matches = [
        v for v in variants if isinstance(v, dict) and _normal(v.get("size")) == _normal(wanted)
    ]
    return matches[0] if len(matches) == 1 else None


def check_item(item: dict, brief: dict) -> dict:
    row = dict(item)
    slot = tags_for(row).get("slot")
    key = {"shoes": "shoes", "bottom": "waist"}.get(slot, "tops")
    wanted = (brief.get("sizes") or {}).get(key)
    if stock_key(row.get("availability")) in SOLD:
        raise HTTPException(409, f"{row['title']} is no longer available. Choose another piece.")
    offer = _variant(row, wanted)
    if offer:
        row["size"] = offer["size"]
        row["availability"] = offer.get("availability")
        if offer.get("price_gbp") is not None:
            row["price_gbp"] = offer["price_gbp"]
    stock = stock_key(row.get("availability"))
    size = str(row.get("size") or "").strip()
    one_size = _normal(size) in {"OS", "ONESIZE", "ONE-SIZE"}
    if stock in SOLD:
        raise HTTPException(409, f"{row['title']} is sold out in {size}. Choose another piece.")
    if size and wanted and not one_size and _normal(size) != _normal(wanted):
        # A single second-hand garment can be intentionally oversized. Display
        # the actual seller size, never substitute the customer's preferred size.
        if row.get("source") != "vinted" and row.get("condition_hint") != "second-hand":
            size = ""
    try:
        checked = datetime.fromisoformat(str(row.get("fetched_at")))
        age = datetime.now(UTC) - checked
        recent = timedelta(0) <= age <= timedelta(minutes=15)
    except (ValueError, TypeError):
        recent = False
    row["size_confirmed"] = bool(
        size
        and _normal(size) not in {"UNKNOWN", "N/A", "NONE", "-"}
        and stock in AVAILABLE
        and recent
    )
    row["size"] = size or str(wanted or "")
    row["price_gbp"] = pence(row.get("price_gbp")) / 100
    return row


def verify_items(items: list[dict], brief: dict) -> list[dict]:
    if os.getenv("QUENYA_STOCK_HOSTS"):
        with ThreadPoolExecutor(max_workers=4) as workers:
            items = list(workers.map(refresh_listing, items))
    checked = [check_item(item, brief) for item in items]
    budget = brief.get("budget_gbp")
    if budget and sum(pence(x["price_gbp"]) for x in checked) > pence(budget):
        raise HTTPException(409, "This outfit exceeds your current budget. Swap a piece.")
    return checked


def refresh_listing(item: dict) -> dict:
    """Read explicit Product offers only on operator-approved hosts, without redirects."""
    from urllib.parse import urlsplit

    from app.sources.catalog import _json_values, _offers

    hosts = {s.strip().lower() for s in os.getenv("QUENYA_STOCK_HOSTS", "").split(",") if s}
    if not hosts:
        return item
    if stock_key(item.get("availability")) in SOLD:
        return item
    unknown = dict(item, availability=None, raw_json=None)
    try:
        url = item.get("source_url") or ""
        target = urlsplit(url)
        if target.hostname not in hosts:
            return item
        if (
            target.scheme != "https"
            or target.username is not None
            or target.port not in (None, 443)
            or "\\" in url
        ):
            return unknown
        with httpx.stream("GET", url, timeout=3, follow_redirects=False) as response:
            if response.status_code in {404, 410}:
                return dict(item, availability="SoldOut")
            if response.status_code != 200:
                return unknown
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > 2_000_000:
                    return unknown
        products = []
        for value in _json_values(data.decode(errors="replace")):
            if isinstance(value, dict):
                value = value.get("@graph", [value])
            if isinstance(value, list):
                products.extend(
                    x
                    for x in value
                    if isinstance(x, dict) and x.get("@type") in ("Product", "ProductGroup")
                )
        if len(products) != 1:
            return unknown
        root = products[0]
        if root.get("url"):
            listed = urlsplit(str(root["url"]))
            if listed.hostname not in (None, target.hostname) or listed.path != target.path:
                return unknown
            if target.query and listed.query != target.query:
                return unknown
        elif target.query:
            return unknown
        offers = []
        variants = root.get("hasVariant") or [root]
        for variant in variants if isinstance(variants, list) else [variants]:
            if not isinstance(variant, dict):
                continue
            for offer in _offers(variant.get("offers")):
                if stock_key(offer.get("availability")) in SOLD:
                    price = None
                elif offer.get("priceCurrency") == "GBP" and offer.get("price"):
                    price = pence(offer["price"]) / 100
                else:
                    return unknown
                offers.append(
                    {
                        "size": offer.get("size") or variant.get("size"),
                        "availability": offer.get("availability"),
                        "price_gbp": price,
                        "colour": variant.get("color") or root.get("color"),
                    }
                )
        if not offers or len({str(x["colour"]) for x in offers}) > 1:
            return unknown
        raw = item.get("raw_json")
        if isinstance(raw, str):
            raw = json.loads(raw)
        if isinstance(raw, dict):
            colour = raw.get("colour") or raw.get("color")
            if colour and str(offers[0]["colour"]).casefold() != str(colour).casefold():
                return unknown
        if all(stock_key(x["availability"]) in SOLD for x in offers):
            return dict(item, availability="SoldOut")
        now = datetime.now(UTC).isoformat()
        if len(offers) == 1:
            offer = offers[0]
            return dict(
                unknown,
                size=offer["size"],
                availability=offer["availability"],
                price_gbp=offer["price_gbp"],
                fetched_at=now,
            )
        return dict(unknown, size=None, raw_json={"size_offers": offers}, fetched_at=now)
    except (httpx.HTTPError, ValueError, TypeError, RecursionError, HTTPException):
        return unknown
