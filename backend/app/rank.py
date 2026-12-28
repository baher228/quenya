import json
import random
import re
from functools import lru_cache
from typing import Any
from urllib.parse import urlsplit

import numpy as np

from app.accessories import accessory_cap, is_accessory_slot
from app.config import (
    QUENYA_PREFERRED_BRAND_BOOST,
    QUENYA_PREFERRED_BRAND_COLD_BOOST,
    QUENYA_PREFERRED_BRAND_COLD_SWIPES,
)
from app.gender_rules import text_gender
from app.images import ASOS_IMAGE_HOST, normalize_image_url
from app.sources import is_unavailable

DISLIKE_LOOKALIKE_COS = 0.90
LIKE_LOOKALIKE_COS = 0.95
COMMON_IMAGE_PRODUCT_THRESHOLD = 5
LOOKALIKE_VECTOR_WINDOW = 200
DECK_CANDIDATE_LIMIT = 5000
DECK_ACCESSORY_LIMIT = 500
DECK_SECONDHAND_LIMIT = 2000

_KEY_PREFIX = re.compile(
    r"^(?:style|styles|aesthetic|aesthetics|color|colour|colors|colours|"
    r"category|categories|material|materials|fit|era|brand|brands|slot|"
    r"pattern|patterns|condition|gender)"
    r"(?=[:_\-\s])[:_\-\s]+"
)


def product_key(item: dict[str, Any]) -> str:
    source_url = str(item.get("source_url") or "")
    if "://" in source_url:
        shop = (
            source_url.partition("://")[2]
            .partition("/")[0]
            .split("?", maxsplit=1)[0]
            .split("#", maxsplit=1)[0]
            .lower()
        )
    else:
        try:
            shop = urlsplit(source_url).netloc.lower()
        except ValueError:
            shop = ""
    if not shop:
        shop = str(item.get("source") or "").lower()
    shop = shop.removeprefix("www.")

    title = str(item.get("title") or "").strip().lower()
    before_variant, separator, _variant = title.rpartition(" - ")
    if separator and len(before_variant.split()) >= 2:
        title = before_variant
    title = re.sub(r"[^\w\s]|_", " ", title)
    return f"{shop}|{' '.join(title.split())}"


def image_key(item: dict[str, Any]) -> str | None:
    image_url = item.get("image_url")
    if not isinstance(image_url, str) or not image_url.strip():
        return None
    image_url = image_url.strip()
    try:
        if ASOS_IMAGE_HOST in image_url.lower():
            image_url = normalize_image_url(image_url)
    except ValueError:
        return image_url.split("?", maxsplit=1)[0].split("#", maxsplit=1)[0]
    return image_url.split("?", maxsplit=1)[0].split("#", maxsplit=1)[0]


def _unit_vector(value: Any) -> np.ndarray | None:
    try:
        vector = np.asarray(value, dtype=np.float32).reshape(-1)
    except (TypeError, ValueError):
        return None
    if not vector.size or not np.isfinite(vector).all():
        return None
    norm = float(np.linalg.norm(vector))
    return vector / norm if norm > 0 else None


def drop_lookalikes(
    ranked: list[dict[str, Any]],
    swiped_items: list[tuple[dict[str, Any], bool]],
    vectors: dict[str, Any],
    *,
    dislike_cos: float = DISLIKE_LOOKALIKE_COS,
    like_cos: float = LIKE_LOOKALIKE_COS,
    vector_window: int = LOOKALIKE_VECTOR_WINDOW,
) -> list[dict[str, Any]]:
    keyed_items = []
    image_products: dict[str, set[str]] = {}
    for item in ranked:
        product = product_key(item)
        image = image_key(item)
        keyed_items.append((item, product, image))
        if image:
            image_products.setdefault(image, set()).add(product)
    common_images = {
        image
        for image, products in image_products.items()
        if len(products) >= COMMON_IMAGE_PRODUCT_THRESHOLD
    }
    blocked_products = {product_key(item) for item, _liked in swiped_items}
    blocked_images = {
        key
        for item, _liked in swiped_items
        if (key := image_key(item)) is not None and key not in common_images
    }
    survivors = []
    seen_products = set()
    seen_images = set()
    for item, product, image in keyed_items:
        if product in blocked_products or (
            image and image not in common_images and image in blocked_images
        ):
            continue
        if product in seen_products or (
            image and image not in common_images and image in seen_images
        ):
            continue
        seen_products.add(product)
        if image and image not in common_images:
            seen_images.add(image)
        survivors.append(item)

    swiped_vectors: dict[tuple[bool, int], list[np.ndarray]] = {}
    for item, liked in swiped_items:
        value = vectors.get(item.get("id"))
        if value is None:
            continue
        vector = _unit_vector(value)
        if vector is not None:
            swiped_vectors.setdefault((liked, vector.size), []).append(vector)

    candidate_vectors: dict[int, list[tuple[int, np.ndarray]]] = {}
    vector_count = 0
    for index, item in enumerate(survivors):
        if vector_count >= max(0, vector_window):
            break
        value = vectors.get(item.get("id"))
        if value is None:
            continue
        vector = _unit_vector(value)
        if vector is None:
            continue
        vector_count += 1
        candidate_vectors.setdefault(vector.size, []).append((index, vector))

    removed = set()
    for (liked, size), swiped_group in swiped_vectors.items():
        candidates = candidate_vectors.get(size)
        if not candidates:
            continue
        candidate_matrix = np.stack([vector for _, vector in candidates])
        swiped_matrix = np.stack(swiped_group)
        similarities = candidate_matrix @ swiped_matrix.T
        thresholds = like_cos if liked else dislike_cos
        removed.update(
            candidates[index][0]
            for index in np.flatnonzero(similarities.max(axis=1) >= thresholds)
        )
    return [item for index, item in enumerate(survivors) if index not in removed]


@lru_cache(maxsize=65536)
def _norm_token(value: str) -> str:
    token = _KEY_PREFIX.sub("", value.strip().lower(), count=1)
    return " ".join(token.replace("_", " ").replace("-", " ").split())


def norm_token(value: Any) -> str:
    return _norm_token(str(value))


@lru_cache(maxsize=4096)
def _whole_word_pattern(value: str) -> re.Pattern:
    return re.compile(r"\b" + re.escape(value) + r"\b")


@lru_cache(maxsize=16384)
def _whole_word_match_normalized(left: str, right: str) -> bool:
    if not left or not right:
        return False
    return bool(_whole_word_pattern(left).search(right) or _whole_word_pattern(right).search(left))


def _whole_word_match(left: str, right: str) -> bool:
    left = norm_token(left)
    right = norm_token(right)
    if right < left:
        left, right = right, left
    return _whole_word_match_normalized(left, right)


def _match_normalized_words(left: str, right: str) -> bool:
    if right < left:
        left, right = right, left
    return _whole_word_match_normalized(left, right)


def tags_for(item: dict[str, Any]) -> dict[str, Any]:
    tags = item.get("tags")
    if isinstance(tags, dict):
        return tags
    raw = item.get("tags_json")
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return {}


def _tokens_from_tags(tags: dict[str, Any]) -> set[str]:
    values: list[Any] = []
    for key in ("aesthetics", "colours", "materials"):
        values.extend(tags.get(key) or [])
    values.extend((tags.get("category"), tags.get("fit"), tags.get("era")))
    return {
        str(value).strip().lower()
        for value in values
        if value and str(value).strip().lower() != "unknown"
    }


def tokens(item: dict[str, Any]) -> set[str]:
    return _tokens_from_tags(tags_for(item))


def _normalized_weights(
    weights: dict[str, float],
) -> tuple[tuple[str, str, Any], ...]:
    normalized = []
    for key, weight in weights.items():
        token = norm_token(key)
        normalized.append((token, norm_token(token), weight))
    return tuple(normalized)


@lru_cache(maxsize=1024)
def _compiled_weights(
    likes: tuple[tuple[Any, Any], ...], avoids: tuple[tuple[Any, Any], ...]
) -> tuple[
    tuple[tuple[str, str, Any], ...],
    tuple[tuple[str, str, Any], ...],
]:
    return _normalized_weights(dict(likes)), _normalized_weights(dict(avoids))


def _profile_weights(
    profile: dict[str, Any],
) -> tuple[
    tuple[tuple[str, str, Any], ...],
    tuple[tuple[str, str, Any], ...],
]:
    # A taste version is scored against thousands of items per request; normalise its
    # weights once per distinct version instead of once per item.
    likes = profile.get("likes") or {}
    avoids = profile.get("avoids") or {}
    try:
        return _compiled_weights(tuple(likes.items()), tuple(avoids.items()))
    except TypeError:  # unhashable weight values: fall back to the uncached path
        return _normalized_weights(likes), _normalized_weights(avoids)


@lru_cache(maxsize=32768)
def _match_score(
    item_tokens: tuple[frozenset[str], frozenset[str]],
    weights: tuple[tuple[str, str, Any], ...],
) -> float:
    normalized_tokens, whole_word_tokens = item_tokens
    total = 0.0
    for token, whole_word_token, weight in weights:
        if not token:
            continue
        if token in normalized_tokens:
            total += float(weight)
        elif any(
            _match_normalized_words(whole_word_token, value)
            for value in whole_word_tokens
        ):
            total += 0.5 * float(weight)
    return total


# Catalogue rows (and their tag dicts) are shared across requests by the catalogue cache,
# so their normalised tokens are cached by the identity of the tag dict. Each entry keeps a
# reference to its dict, so an id can't be reused by a different dict while it is cached.
_ITEM_TOKEN_CACHE_SIZE = 65536
_item_token_cache: dict[int, tuple[dict[str, Any], tuple[frozenset[str], frozenset[str]]]] = {}


def _normalized_item_tokens(
    tags: dict[str, Any],
) -> tuple[frozenset[str], frozenset[str]]:
    cached = _item_token_cache.get(id(tags))
    if cached is not None and cached[0] is tags:
        return cached[1]
    result = _compute_normalized_item_tokens(tags)
    if len(_item_token_cache) >= _ITEM_TOKEN_CACHE_SIZE:
        _item_token_cache.clear()
    _item_token_cache[id(tags)] = (tags, result)
    return result


def _compute_normalized_item_tokens(
    tags: dict[str, Any],
) -> tuple[frozenset[str], frozenset[str]]:
    normalized_tokens = frozenset(
        norm_token(token) for token in _tokens_from_tags(tags)
    )
    whole_word_tokens = frozenset(
        norm_token(token) for token in normalized_tokens
    )
    return normalized_tokens, whole_word_tokens


def _score_item(
    item: dict[str, Any],
    profile: dict[str, Any],
    tags: dict[str, Any],
    item_tokens: tuple[frozenset[str], frozenset[str]],
    weights: tuple[
        tuple[tuple[str, str, Any], ...],
        tuple[tuple[str, str, Any], ...],
    ],
) -> float:
    likes, avoids = weights
    score = _match_score(item_tokens, likes) - 1.5 * _match_score(item_tokens, avoids)

    score -= 0.6 * abs(float(tags.get("niche", 0)) - float(profile.get("niche_level", 0)))
    if tags.get("logo_heavy") and any("logo" in rule.lower() for rule in profile.get("rules", [])):
        score -= 0.8
    return score


def score_item(item: dict[str, Any], profile: dict[str, Any]) -> float:
    tags = tags_for(item)
    return _score_item(
        item,
        profile,
        tags,
        _normalized_item_tokens(tags),
        _profile_weights(profile),
    )


def item_price_ceiling(brief: dict[str, Any], profile: dict[str, Any]) -> float:
    return float(brief.get("budget_gbp") or profile.get("price_ceiling_gbp") or 0) * 0.6


def eligible(
    item: dict[str, Any],
    brief: dict[str, Any],
    profile: dict[str, Any],
    *,
    exclude_ids: set[str] | None = None,
) -> bool:
    if exclude_ids is not None and item["id"] in exclude_ids:
        return False
    availability = str(item.get("availability") or "").lower()
    if is_unavailable(availability) or any(
        marker in availability
        for marker in (
            "outofstock", "out of stock", "out-of-stock", "soldout", "sold out",
            "sold_out", "unavailable", "closed", "reserved", "discontinued",
        )
    ):
        return False
    tags = tags_for(item)
    gender = brief.get("gender", "both")
    if gender == "menswear" and tags.get("gender") not in {"menswear", "unisex"}:
        return False
    if gender == "womenswear" and tags.get("gender") not in {"womenswear", "unisex"}:
        return False
    if gender in {"menswear", "womenswear"}:
        text_gender_value = text_gender(
            item.get("title"), "", item.get("source_url")
        )
        if gender == "menswear" and text_gender_value == "womenswear":
            return False
        if gender == "womenswear" and text_gender_value == "menswear":
            return False
    condition = profile.get("condition_preference", brief.get("condition", "both"))
    if condition != "both" and tags.get("condition") != condition:
        return False
    price = item.get("price_gbp")
    if price is None or float(price) > item_price_ceiling(brief, profile):
        return False
    if brief.get("looking_for") == "pieces":
        requested = set(brief.get("pieces") or [])
        if requested and tags.get("slot") not in requested:
            return False
    return True


def secondhand_share(brief: dict[str, Any], profile: dict[str, Any]) -> float:
    condition = profile.get("condition_preference", brief.get("condition", "both"))
    if condition == "second-hand":
        return 1.0
    if condition == "new":
        return 0.0
    niche = float(profile.get("niche_level", brief.get("niche", 0.5)))
    per_piece = float(brief.get("budget_gbp") or 0) / (
        1 if brief.get("looking_for") == "pieces" else 4
    )
    share = 0.5 + 0.6 * (niche - 0.5)
    if per_piece and per_piece < 40:
        share += 0.15
    elif per_piece > 150:
        share -= 0.15
    return min(0.85, max(0.15, share))


def _is_secondhand(item: dict[str, Any]) -> bool:
    tags = tags_for(item)
    return tags.get("condition") == "second-hand" or (
        not tags.get("condition") and item.get("source") == "vinted"
    )


def preferred_brand_keys(brief: dict[str, Any] | None) -> frozenset[str]:
    if not brief:
        return frozenset()
    return frozenset(
        " ".join(str(brand).split()).strip().casefold()
        for brand in (brief.get("preferred_brands") or [])
        if str(brand).strip()
    )


def item_brand_key(item: dict[str, Any]) -> str:
    brand = item.get("brand")
    source = item.get("source")
    # `brand` and `source` are immutable strings on a catalogue row, so the
    # pair is a safe memo key even though `deck_catalogue()` hands out a fresh
    # shallow copy of each row per request. This is called several times per
    # item per deck (ranking, brand caps, exploration), and the casefold/join
    # work showed up as the top cost in a deck-request profile.
    cached = _item_brand_key_cache.get((brand, source))
    if cached is not None:
        return cached
    if brand and str(brand).strip():
        key = " ".join(str(brand).split()).strip().casefold()
    else:
        normalized_source = str(source or "").strip().casefold()
        if normalized_source and normalized_source not in {"vinted", "retail", "sport"}:
            key = normalized_source
        else:
            key = ""
    if len(_item_brand_key_cache) >= _ITEM_BRAND_KEY_CACHE_SIZE:
        _item_brand_key_cache.clear()
    _item_brand_key_cache[(brand, source)] = key
    return key


# Keyed on (brand, source); bounded and cleared wholesale, like the token cache.
_ITEM_BRAND_KEY_CACHE_SIZE = 65536
_item_brand_key_cache: dict[tuple[Any, Any], str] = {}


def preferred_brand_boost(
    item: dict[str, Any],
    brief: dict[str, Any] | None,
    *,
    swipe_count: int | None = None,
) -> float:
    keys = preferred_brand_keys(brief)
    if not keys:
        return 0.0
    brand_key = item_brand_key(item)
    if not brand_key or brand_key not in keys:
        return 0.0
    cold = (
        swipe_count is not None
        and swipe_count < QUENYA_PREFERRED_BRAND_COLD_SWIPES
    )
    boost = (
        QUENYA_PREFERRED_BRAND_COLD_BOOST if cold else QUENYA_PREFERRED_BRAND_BOOST
    )
    return max(0.0, float(boost))


def mean_tag_lift(tokens: frozenset[str], lifts: dict[str, float]) -> float:
    """Mean live-evidence lift over an item's tag tokens (see `app.live_taste`)."""
    if not tokens or not lifts:
        return 0.0
    return sum(lifts.get(token, 0.0) for token in tokens) / len(tokens)


def rank_items(
    items: list[dict[str, Any]],
    brief: dict[str, Any],
    profile: dict[str, Any],
    *,
    exclude_ids: set[str] | None = None,
    core_profile: dict[str, Any] | None = None,
    swipe_count: int | None = None,
    taste_scores: dict[str, float] | None = None,
    live_lifts: dict[str, float] | None = None,
    live_weight: float = 0.0,
) -> list[dict[str, Any]]:
    """Rank eligible items by taste-profile score.

    If `taste_scores` is given, it is filled with each ranked item's taste score, so later
    stages can reuse it instead of rescoring. That is the plain `score_item(item, profile)`
    value, plus the preferred brand boost and `live_weight` times the item's mean tag lift
    when `live_lifts` (from `app.live_taste.tag_lifts`) is given.
    """
    # Layer classification lives in outfits, whose pool builder uses this ranker.
    from app.outfits import matches_brief, season_score

    season = brief.get("season", "any")
    constrained = brief.get("outerwear") == "none" or brief.get("bottoms", "any") != "any"
    weights = _profile_weights(profile)
    core_weights = _profile_weights(core_profile) if core_profile else None
    preferred_keys = preferred_brand_keys(brief)
    ranked = []
    for item in items:
        tags = tags_for(item)
        if not tags or not eligible(item, brief, profile, exclude_ids=exclude_ids):
            continue
        if constrained and not matches_brief(item, brief):
            continue
        item_tokens = _normalized_item_tokens(tags)
        score = _score_item(item, profile, tags, item_tokens, weights)
        if season != "any":
            score += season_score(item, season)
        if live_lifts and live_weight:
            score += live_weight * mean_tag_lift(item_tokens[0], live_lifts)
        boost = preferred_brand_boost(item, brief, swipe_count=swipe_count) if preferred_keys else 0
        if taste_scores is not None:
            taste_scores[item["id"]] = score + boost
        if core_profile and core_weights:
            score += 0.3 * _score_item(item, core_profile, tags, item_tokens, core_weights)
        score += boost
        ranked.append((score, item))
    ranked.sort(
        key=lambda entry: (
            -entry[0],
            float(entry[1].get("price_gbp") or 0),
            entry[1].get("fetched_at") or "",
            entry[1]["id"],
        )
    )
    return [item for _, item in ranked]


def make_deck(
    ranked: list[dict[str, Any]],
    count: int,
    brief: dict[str, Any] | None = None,
    *,
    include_shoes: bool = True,
    secondhand_share: float = 0.5,
    selector=None,
) -> list[dict[str, Any]]:
    brief = brief or {}
    shoe_cap = max(1, count // 8) if include_shoes and count else 0
    accessory_limit = accessory_cap(count, brief)
    shoes = [item for item in ranked if tags_for(item).get("slot") == "shoes"]
    available_shoes = min(shoe_cap, len(shoes), count)
    remaining = [
        item for item in ranked
        if tags_for(item).get("slot") != "shoes"
        and (accessory_limit > 0 or not is_accessory_slot(tags_for(item).get("slot")))
    ]
    pieces = brief.get("pieces") or []
    pieces_mode = brief.get("looking_for") == "pieces" and bool(pieces)
    if pieces_mode:
        rotation_key_by_id = {
            item["id"]: tags_for(item).get("slot") for item in remaining
        }
        slots = list(dict.fromkeys(slot for slot in pieces if slot != "shoes"))
        if not slots:
            slots = list(dict.fromkeys(
                str(rotation_key_by_id[item["id"]])
                for item in remaining
                if rotation_key_by_id[item["id"]] not in (None, "shoes")
            ))
    else:
        from app.outfits import layer_role

        def _deck_kind(item: dict[str, Any]) -> str:
            role = layer_role(item)
            return role or str(tags_for(item).get("slot"))

        rotation_key_by_id = {
            item["id"]: _deck_kind(item) for item in remaining
        }
        slots = list(dict.fromkeys(
            rotation_key_by_id[item["id"]]
            for item in remaining
            if tags_for(item).get("slot") not in (None, "shoes")
        ))
    deck: list[dict[str, Any]] = []
    seen_aesthetics: set[str] = set()
    next_slot = 0
    non_shoe_goal = max(0, count - available_shoes)
    # Per-item facts used by the selection loop below. They are fixed for a
    # given item, so they are computed once instead of being re-derived for
    # every card that gets picked (this loop used to rescan the whole pool and
    # re-parse tags on each iteration, which was the hot spot of a deck call).
    secondhand_by_id = {item["id"]: _is_secondhand(item) for item in ranked}
    aesthetics_by_id = {
        item["id"]: {str(value).lower() for value in tags_for(item).get("aesthetics", [])}
        for item in ranked
    }
    brand_counts: dict[str, int] = {}
    brand_key_by_id = {item["id"]: item_brand_key(item) for item in ranked}
    secondhand_in_deck = 0
    while len(deck) < non_shoe_goal and remaining:
        candidates = [
            item for item in remaining
            if rotation_key_by_id[item["id"]] == slots[next_slot % len(slots)]
        ] if slots else list(remaining)
        next_slot += 1
        if not candidates:
            if slots and next_slot >= len(slots) * (len(deck) + len(slots) + 1):
                slots = [
                    slot for slot in slots
                    if any(
                        rotation_key_by_id[item["id"]] == slot
                        for item in remaining
                    )
                ]
                next_slot = 0
                if not slots:
                    slots = []
            continue
        position = len(deck)
        secondhand_pool = [
            item for item in candidates if secondhand_by_id[item["id"]]
        ]
        new_pool = [item for item in candidates if not secondhand_by_id[item["id"]]]
        target_secondhand = secondhand_share * (len(deck) + 1)
        preferred = (
            secondhand_pool
            if secondhand_in_deck < target_secondhand
            else new_pool
        )
        alternative = new_pool if preferred is secondhand_pool else secondhand_pool
        choice_pool = preferred or alternative
        choice_pool = choice_pool or candidates
        if position % 3 == 2:
            distinct = [
                item for item in choice_pool
                if aesthetics_by_id[item["id"]] - seen_aesthetics
            ]
            if distinct:
                choice_pool = distinct
        # Soft brand diversity so preferred-brand boost cannot monopolize the deck.
        brand_cap = max(1, int(0.45 * (len(deck) + 1)))
        brand_diverse = [
            item
            for item in choice_pool
            if not brand_key_by_id[item["id"]]
            or brand_counts.get(brand_key_by_id[item["id"]], 0) < brand_cap
        ]
        if brand_diverse:
            choice_pool = brand_diverse
        chosen = selector(choice_pool, deck) if selector else choice_pool[0]
        remaining.remove(chosen)
        deck.append(chosen)
        if secondhand_by_id[chosen["id"]]:
            secondhand_in_deck += 1
        chosen_brand = brand_key_by_id[chosen["id"]]
        if chosen_brand:
            brand_counts[chosen_brand] = brand_counts.get(chosen_brand, 0) + 1
        if (
            is_accessory_slot(tags_for(chosen).get("slot"))
            and sum(is_accessory_slot(tags_for(item).get("slot")) for item in deck)
            >= accessory_limit
        ):
            remaining = [
                item for item in remaining
                if not is_accessory_slot(tags_for(item).get("slot"))
            ]
            slots = [slot for slot in slots if not is_accessory_slot(slot)]
        seen_aesthetics.update(aesthetics_by_id[chosen["id"]])
    if len(deck) < non_shoe_goal:
        while remaining and len(deck) < non_shoe_goal:
            chosen = selector(remaining, deck) if selector else remaining[0]
            remaining.remove(chosen)
            deck.append(chosen)
    shoe_count = max(0, min(shoe_cap, count - len(deck)))
    if selector:
        remaining_shoes = list(shoes)
        for _ in range(shoe_count):
            if not remaining_shoes:
                break
            chosen = selector(remaining_shoes, deck)
            remaining_shoes.remove(chosen)
            deck.append(chosen)
    else:
        deck.extend(shoes[:shoe_count])
    return deck[:count]


def add_exploration(
    deck: list[dict[str, Any]],
    ranked: list[dict[str, Any]],
    count: int,
    profile: dict[str, Any],
    *,
    swipes: int,
    seed: str,
    brief: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    non_shoe_indices = [
        index
        for index, item in enumerate(deck)
        if tags_for(item).get("slot") != "shoes"
    ]
    rate = max(0.15, 0.35 - 0.005 * swipes)
    explore_count = min(round(rate * count), len(non_shoe_indices))
    deck_ids = {item["id"] for item in deck}
    accessory_limit = accessory_cap(count, brief)
    candidates = []
    candidate_ids = set(deck_ids)
    for item in ranked[2 * count :]:
        if item["id"] in candidate_ids or tags_for(item).get("slot") == "shoes":
            continue
        candidates.append(item)
        candidate_ids.add(item["id"])
    explore_count = min(explore_count, len(candidates))
    if explore_count == 0:
        return [{**item, "explore": False} for item in deck]

    pool = list(candidates)
    rng = random.Random(seed)
    explore_items = []
    removed = set()
    accessory_count = sum(
        is_accessory_slot(tags_for(item).get("slot")) for item in deck
    )
    # Scores and slot classes are fixed per item. Computing them once, rather
    # than re-scoring the whole pool for every card that gets swapped in,
    # removes most of the work here without changing the RNG draw order.
    is_accessory_by_id = {
        item["id"]: is_accessory_slot(tags_for(item).get("slot"))
        for item in candidates
    }
    explore_weight_by_id = {
        item["id"]: 1.0 / (1.0 + max(0.0, -score_item(item, profile)))
        for item in candidates
    }
    removal_indexes = list(reversed(non_shoe_indices[-explore_count:]))
    for removed_index in removal_indexes:
        removed_item = deck[removed_index]
        remaining_accessories = accessory_count - int(
            is_accessory_slot(tags_for(removed_item).get("slot"))
        )
        choice_pool = [
            item for item in pool
            if not is_accessory_by_id[item["id"]]
            or remaining_accessories < accessory_limit
        ]
        if not choice_pool:
            break
        weights = [explore_weight_by_id[item["id"]] for item in choice_pool]
        selected = rng.choices(range(len(choice_pool)), weights=weights, k=1)[0]
        chosen = choice_pool[selected]
        pool.remove(chosen)
        explore_items.append(chosen)
        removed.add(removed_index)
        accessory_count = remaining_accessories + int(
            is_accessory_by_id[chosen["id"]]
        )
    if not explore_items:
        return [{**item, "explore": False} for item in deck]
    remaining = [item for index, item in enumerate(deck) if index not in removed]
    explore_count = len(explore_items)

    length = len(remaining)
    shoe_boundary = next(
        (
            index
            for index, item in enumerate(remaining)
            if tags_for(item).get("slot") == "shoes"
        ),
        length,
    )
    result = [{**item, "explore": False} for item in remaining]
    for index, item in enumerate(explore_items):
        position = round((index + 1) * length / (explore_count + 1))
        position = min(position + index, shoe_boundary + index)
        result.insert(position, {**item, "explore": True})
    return result
