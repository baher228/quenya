import json
import re
from collections.abc import Iterable
from functools import lru_cache
from typing import Any, Literal

from app.rank import rank_items, tags_for
from app.sizes import size_note

_LAYER_SLOTS = {"top", "knitwear", "outerwear"}
_LAYER_ROLE_QUOTAS = {"base": 10, "mid": 8, "outer": 6}
_NON_OUTFIT_BASE = re.compile(
    r"\b(?:sports? bra|bra|bralette|bikini|swim\w*|wetsuit|yulex|rash ?guard|"
    r"pyjamas?|pajamas?|loungewear|lounge (?:top|set|pant|trouser)s?|"
    r"nightie|nightdress|briefs|boxers?|underwear)\b",
    re.I,
)
_OUTER_LAYER = re.compile(
    r"\b(?:(?:insulated|puffer|padded|down|quilted|fleece|synthetic)\s+vests?|"
    r"overcoats?|topcoats?|peacoats?|coats?|jackets?|parkas?|puffers?|"
    r"bombers?|harringtons?|windcheaters?|(?:soft|hard)[\s-]?shells?|"
    r"anoraks?|blazers?|gilets?|"
    r"windbreakers?|raincoats?|shackets?|trenches|trench|cagoules?|"
    r"ponchos?|mac|suits?)\b",
    re.I,
)
_OUTERWEAR_INSULATION = re.compile(
    r"\b(?:fleeces?|puffers?|down|padded|quilted|insulated|primaloft|"
    r"gilets?|vests?|body\s?warmers?|liners?|soft[\s-]?shells?)\b",
    re.I,
)
_OUTERWEAR_SHELL = re.compile(
    r"\b(?:hard[\s-]?shells?|shells?|rain\w*|waterproof|gore[\s-]?tex|"
    r"windbreakers?|windcheaters?|anoraks?|cagoules?|ponchos?)\b",
    re.I,
)
_MID_LAYER = re.compile(
    r"\b(?:hoodies?|hoody|hoods?|sweatshirts?|sweat|"
    r"(?:(?:knit(?:ted)?|sweater|mesh\s+knit|cable(?:\s+knit)?)\s+vests?)|"
    r"jumpers?|sweaters?|cardigans?|"
    r"fleeces?|quarter[\s-]+zip|half[\s-]+zip|1/4\s+zip|zip[- ]neck|"
    r"pullovers?|overshirts?|waistcoats?|track\s+top|knit\s+sweatshirts?)\b",
    re.I,
)
_BASE_LAYER = re.compile(
    r"\b(?:t[- ]?shirts?|tees?|tanks?|vests?|polos?|shirts?|blouses?|tops?|"
    r"camisoles?|camis?|bodysuits?|bras?|henleys?|long[\s-]+sleeve|crops?)\b",
    re.I,
)
_VEST_WORD = re.compile(r"\bvests?\b", re.I)
_WARM_SHORTS = re.compile(r"\b(?:shorts|bermudas?|jorts|cut[- ]offs?)\b", re.I)
_LONG_BOTTOM = re.compile(
    r"\b(?:trousers?|jeans|pants|chinos?|joggers?|sweatpants|trackpants|"
    r"leggings|slacks|cords|cargos|dungarees|carpenters)\b", re.I,
)
_NOT_LONG = re.compile(r"\b(?:capris?|cropped|culottes|skorts?|skirts?|three[- ]quarter)\b", re.I)
_SHORTS_BRIEF = re.compile(r"\bshorts?\b", re.I)
# How many shorts may enter the stylist pool; the rest of the bottom quota is
# filled with non-shorts. Skipped when the brief asks for shorts.
_SHORTS_POOL_LIMIT = 2
_WARM_TOP = re.compile(
    r"\b(?:tanks?(?:\s+tops?)?|vests?\s+tops?|camisoles?|camis?|strappy)\b",
    re.I,
)
_WARM_SHOES = re.compile(
    r"\b(?:sandals?|slides?|flip[\s-]?flops?|espadrilles?)\b", re.I
)
_COLD_OUTER = re.compile(
    r"\b(?:coats?|overcoats?|parkas?|puffers?|padded|quilted|shearlings?|"
    r"peacoats?|duffles?|trenches?|sheepskin)\b|"
    r"(?<!button[- ])\bdown\s+(?:jacket|coat|parka|vest)\b",
    re.I,
)
_COLD_ACCESSORY = re.compile(
    r"\b(?:scarf|scarves|scarfs?|gloves?|mittens?|beanie|beanies|"
    r"balaclavas?|earmuffs?)\b",
    re.I,
)
_BASE_TEE = re.compile(r"\b(?:t[\s-]?shirts?|tees?)\b", re.I)
_BASE_POLO = re.compile(r"\bpolos?\b", re.I)
_BASE_SHIRT = re.compile(r"\bshirts?\b", re.I)

_CANONICAL_ROLE_ORDER = {"outer": 0, "mid": 1, "base": 2}
_CANONICAL_SLOT_ORDER = {
    "dress": 3,
    "bottom": 4,
    "shoes": 5,
    "bag": 6,
    "accessory": 7,
}

SLOT_QUOTAS = {
    "outerwear": 6,
    "top": 8,
    "knitwear": 6,
    "bottom": 8,
    "dress": 6,
    "shoes": 8,
    "bag": 4,
    "accessory": 4,
}


@lru_cache(maxsize=65536)
def _layer_role_for_text(
    slot: str,
    category: str,
    title: str,
) -> Literal["base", "mid", "outer"] | None:
    if slot not in _LAYER_SLOTS:
        return None
    if _OUTER_LAYER.search(title):
        return "outer"
    if _MID_LAYER.search(title):
        return "mid"
    if _OUTER_LAYER.search(category):
        return "outer"
    if _MID_LAYER.search(category):
        return "mid"
    category_base = category if slot == "top" else _VEST_WORD.sub("", category)
    title_base = title if slot == "top" else _VEST_WORD.sub("", title)
    if _BASE_LAYER.search(category_base):
        return "outer" if slot == "outerwear" else "base"
    if _BASE_LAYER.search(title_base):
        return "outer" if slot == "outerwear" else "base"
    return {"outerwear": "outer", "knitwear": "mid", "top": "base"}[slot]


def layer_role(item: dict[str, Any]) -> Literal["base", "mid", "outer"] | None:
    tags = tags_for(item)
    slot = str(tags.get("slot") or "").strip().lower()
    category = str(tags.get("category") or "").strip().lower()
    title = str(item.get("title") or "").strip().lower()
    return _layer_role_for_text(slot, category, title)


@lru_cache(maxsize=65536)
def _outerwear_kind_for_text(
    category: str, title: str
) -> Literal["shell", "insulation", "coat"]:
    text = f"{category} {title}"
    if _OUTERWEAR_INSULATION.search(text):
        return "insulation"
    if _OUTERWEAR_SHELL.search(text):
        return "shell"
    return "coat"


def outerwear_kind(item: dict[str, Any]) -> Literal["shell", "insulation", "coat"]:
    tags = tags_for(item)
    category = str(tags.get("category") or "").strip().lower()
    title = str(item.get("title") or "").strip().lower()
    return _outerwear_kind_for_text(category, title)


def _item_texts(item: dict[str, Any]) -> list[str]:
    values = (tags_for(item).get("category"), item.get("title"))
    return [str(value) for value in values if value]


@lru_cache(maxsize=65536)
def _outfit_eligible_texts(texts: tuple[str, ...]) -> bool:
    return not any(_NON_OUTFIT_BASE.search(text) for text in texts)


def is_outfit_eligible(item: dict[str, Any]) -> bool:
    return _outfit_eligible_texts(tuple(_item_texts(item)))


def warmth(item: dict[str, Any]) -> Literal["warm", "cold"] | None:
    tags = tags_for(item)
    slot = str(tags.get("slot") or "").strip().lower()
    texts = _item_texts(item)
    if slot == "bottom" and any(_WARM_SHORTS.search(text) for text in texts):
        return "warm"
    if (
        slot == "top"
        and layer_role(item) == "base"
        and any(_WARM_TOP.search(text) for text in texts)
    ):
        return "warm"
    if slot == "shoes" and any(_WARM_SHOES.search(text) for text in texts):
        return "warm"
    if (
        slot in _LAYER_SLOTS
        and (slot == "outerwear" or layer_role(item) == "outer")
        and any(_COLD_OUTER.search(text) for text in texts)
    ):
        return "cold"
    if slot == "accessory" and any(
        _COLD_ACCESSORY.search(text) for text in texts
    ):
        return "cold"
    return None


def matches_brief(item: dict[str, Any], brief: dict[str, Any]) -> bool:
    """Explicit silhouette choices override seasonal suggestions."""
    if brief.get("outerwear") == "none" and (
        tags_for(item).get("slot") == "outerwear" or layer_role(item) == "outer"
    ):
        return False
    bottoms = brief.get("bottoms", "any")
    if bottoms == "any":
        return True
    slot = tags_for(item).get("slot")
    if bottoms == "shorts" and warmth(item) == "cold":
        return False
    if slot != "bottom":
        return slot != "dress" or brief.get("looking_for") == "pieces"
    text = " ".join(_item_texts(item))
    if _WARM_SHORTS.search(text):
        return bottoms == "shorts"
    return bottoms == "trousers" and bool(_LONG_BOTTOM.search(text)) and not _NOT_LONG.search(text)


_SEASON_WEIGHTS = {
    "summer": {"warm": 0.55, "cold": -1.5},
    "winter": {"warm": -1.5, "cold": 0.55},
    "spring": {"warm": 0.1, "cold": -0.4},
    "autumn": {"warm": -0.4, "cold": 0.1},
}


def season_score(item: dict[str, Any], season: str) -> float:
    climate = warmth(item)
    if climate:
        return _SEASON_WEIGHTS[season][climate]
    role = layer_role(item)
    if role in {"outer", "mid"}:
        return -0.35 if season == "summer" else 0.3
    return 0.0


def shopping_notes(brief: dict[str, Any]) -> list[str]:
    notes = []
    season = brief.get("season", "any")
    if season != "any":
        notes.append(f"Dress for {season}. Prefer seasonally appropriate fabrics and layers")
    if brief.get("outerwear") == "required":
        notes.append("Every outfit must include an outer layer (jacket or coat)")
    elif brief.get("outerwear") == "none":
        notes.append("No jackets or coats")
    if brief.get("bottoms") in {"shorts", "trousers"}:
        name = "shorts" if brief["bottoms"] == "shorts" else "full-length trousers"
        notes.append(f"Every outfit must include {name}, not a dress")
    return notes


def missing_requirements(pieces: list[dict[str, Any]], brief: dict[str, Any]) -> list[str]:
    missing = []
    if brief.get("outerwear") == "required" and not any(layer_role(p) == "outer" for p in pieces):
        missing.append("a jacket or coat")
    if brief.get("bottoms") in {"shorts", "trousers"} and not any(
        tags_for(p).get("slot") == "bottom" and matches_brief(p, brief) for p in pieces
    ):
        missing.append("shorts" if brief["bottoms"] == "shorts" else "long trousers")
    return missing


def base_layer_subtype(item: dict[str, Any]) -> Literal["tee", "shirt", "polo", "other"]:
    texts = (item.get("title"), tags_for(item).get("category"))
    for value in texts:
        text = str(value or "").strip().lower()
        if _BASE_TEE.search(text):
            return "tee"
        if _BASE_POLO.search(text):
            return "polo"
        if _BASE_SHIRT.search(text):
            return "shirt"
    return "other"


def order_outfit_pieces(pieces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def order(item: dict[str, Any]) -> int:
        role = layer_role(item)
        if role is not None:
            return _CANONICAL_ROLE_ORDER[role]
        slot = str(tags_for(item).get("slot") or "").strip().lower()
        return _CANONICAL_SLOT_ORDER.get(slot, 8)

    return sorted(pieces, key=order)


def _liked_first(
    items: list[dict[str, Any]], liked_ids: set[str] | None, quota: int
) -> list[dict[str, Any]]:
    """Reserve up to a third of a slot's quota for pieces the shopper swiped right."""
    if not liked_ids:
        return items
    liked = [item for item in items if item["id"] in liked_ids][: max(1, quota // 3)]
    chosen = {item["id"] for item in liked}
    return [*liked, *(item for item in items if item["id"] not in chosen)]


def build_pool_batches(
    batches: Iterable[list[dict[str, Any]]],
    brief: dict[str, Any],
    profile: dict[str, Any],
    locked_ids: list[str],
    exclude_ids: list[str],
    *,
    core_profile: dict[str, Any] | None = None,
    liked_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    pool = []
    for batch in batches:
        # Each quota retains its best items; discarded candidates cannot win later.
        pool = build_pool(
            [*pool, *batch], brief, profile, locked_ids, exclude_ids,
            core_profile=core_profile, liked_ids=liked_ids,
        )
    return pool


def build_pool(
    items: list[dict[str, Any]],
    brief: dict[str, Any],
    profile: dict[str, Any],
    locked_ids: list[str],
    exclude_ids: list[str],
    *,
    core_profile: dict[str, Any] | None = None,
    liked_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    ranked = [
        item
        for item in rank_items(
            items,
            brief,
            profile,
            exclude_ids=set(exclude_ids),
            core_profile=core_profile,
        )
        if is_outfit_eligible(item)
    ]
    if brief.get("looking_for") == "pieces":
        ranked_ids = {item["id"] for item in ranked}
        outfit_ranked = rank_items(
            items,
            {**brief, "looking_for": "outfits"},
            profile,
            exclude_ids=set(exclude_ids),
            core_profile=core_profile,
        )
        for item in outfit_ranked:
            if item["id"] not in ranked_ids and is_outfit_eligible(item):
                ranked.append(item)
                ranked_ids.add(item["id"])
    by_slot: dict[str, list[dict[str, Any]]] = {}
    by_role: dict[str, list[dict[str, Any]]] = {}
    for item in ranked:
        slot = str(tags_for(item).get("slot"))
        if slot in _LAYER_SLOTS:
            role = layer_role(item)
            if role:
                by_role.setdefault(role, []).append(item)
        else:
            by_slot.setdefault(slot, []).append(item)
    pool: dict[str, dict[str, Any]] = {}
    for slot, quota in SLOT_QUOTAS.items():
        if slot in _LAYER_SLOTS:
            continue
        if slot == "shoes" and brief.get("include_shoes") is False:
            continue
        if slot == "dress" and brief.get("gender") == "menswear":
            continue
        slot_items = by_slot.get(slot, [])
        if (
            slot == "bottom" and brief.get("bottoms") != "shorts"
            and brief.get("season") != "summer"
            and not _SHORTS_BRIEF.search(str(brief.get("text") or ""))
        ):
            selected: list[dict[str, Any]] = []
            skipped_shorts: list[dict[str, Any]] = []
            shorts_seen = 0
            for item in slot_items:
                if warmth(item) == "warm":
                    if shorts_seen < _SHORTS_POOL_LIMIT:
                        shorts_seen += 1
                        selected.append(item)
                    else:
                        skipped_shorts.append(item)
                else:
                    selected.append(item)
            selected.extend(skipped_shorts)
            slot_items = selected
        slot_items = _liked_first(slot_items, liked_ids, quota)
        for item in slot_items[:quota]:
            pool[item["id"]] = item
    for role, quota in _LAYER_ROLE_QUOTAS.items():
        role_items = by_role.get(role, [])
        if role == "base":
            selected = [
                item
                for item in role_items
                if base_layer_subtype(item) == "tee"
            ][:5]
            selected_ids = {item["id"] for item in selected}
            selected.extend(
                item
                for item in role_items
                if item["id"] not in selected_ids
            )
            role_items = selected
        role_items = _liked_first(role_items, liked_ids, quota)
        for item in role_items[:quota]:
            pool[item["id"]] = item
    for item_id in locked_ids:
        item = next((item for item in items if item["id"] == item_id), None)
        if item and tags_for(item) and is_outfit_eligible(item) and matches_brief(item, brief):
            pool[item_id] = item
    return list(pool.values())


def stylist_user_content(
    profile: dict[str, Any],
    count: int,
    locked_ids: list[str],
    pool: list[dict[str, Any]],
    *,
    core_rules: list[str] | None = None,
    history: dict[str, Any] | None = None,
    include_shoes: bool = True,
    style_notes: list[str] | None = None,
    liked_ids: set[str] | None = None,
    sizes: dict[str, Any] | None = None,
    preferred_ids: set[str] | None = None,
) -> str:
    liked_ids = liked_ids or set()

    def size_part(item: dict[str, Any]) -> str:
        note = size_note(item, sizes or {})
        return f" | size {note}" if note else ""

    lines = [
        f"{item['id']} | {tags_for(item).get('slot')} | "
        f"{layer_role(item) or '-'} | {warmth(item) or '-'} | "
        f"£{float(item['price_gbp']):.0f} | {tags_for(item).get('category')} | "
        f"{', '.join(tags_for(item).get('colours', []))} | "
        f"{', '.join(tags_for(item).get('aesthetics', []))} | "
        f"niche {float(tags_for(item).get('niche', 0)):.1f} | "
        f"{tags_for(item).get('fit')} | {item['source']}"
        + (" | preferred brand" if item["id"] in (preferred_ids or ()) else "")
        + size_part(item)
        + (" | liked" if item["id"] in liked_ids else "")
        for item in pool
    ]
    request = (
        "Request: clothes only, no shoes."
        if not include_shoes
        else f"Request: build {count} outfits. Locked piece ids: {json.dumps(locked_ids)}."
    )
    if preferred_ids:
        request += " Prefer pieces marked preferred brand when compatible with fit and budget."
    profile_for_stylist = {
        key: value for key, value in profile.items() if key != "changes"
    }
    content = (
        f"Profile:\n{json.dumps(profile_for_stylist, ensure_ascii=False, separators=(',', ':'))}"
    )
    if history is not None:
        history_line = (
            "Overall history for this style (all swipes): "
            f"kept {history.get('kept', 0)}, passed {history.get('passed', 0)}."
        )
        most_kept = []
        for key in ("aesthetics", "categories", "colours"):
            entries = history.get(key) or []
            if entries:
                values = ", ".join(f"{name} {count}" for name, count in entries[:5])
                most_kept.append(f"{key} {values}")
        if most_kept:
            history_line += " Most kept: " + "; ".join(most_kept)
        content += "\n" + history_line
    if style_notes:
        content += "\nStyle notes: " + "; ".join(style_notes)
    content += f"\n\n{request}\n\nPool:\n" + "\n".join(lines)
    if core_rules:
        content += (
            "\nShared rules across the shopper's boards: "
            + "; ".join(core_rules)
        )
    return content


def outfit_errors(
    pieces: list[dict[str, Any]], include_shoes: bool
) -> list[str]:
    errors = []
    slots = [tags_for(piece).get("slot") for piece in pieces]
    dress_count = slots.count("dress")
    bottom_count = slots.count("bottom")
    if dress_count > 1:
        errors.append("more than one dress")
    layer_counts = {
        role: sum(layer_role(piece) == role for piece in pieces)
        for role in ("base", "mid")
    }
    jacket_or_coat_pieces = [
        piece
        for piece in pieces
        if str(tags_for(piece).get("slot") or "").strip().lower()
        == "outerwear"
        or layer_role(piece) == "outer"
    ]
    if len(jacket_or_coat_pieces) > 2:
        errors.append("more than two jackets or coats")
    elif len(jacket_or_coat_pieces) == 2 and frozenset(
        outerwear_kind(piece) for piece in jacket_or_coat_pieces
    ) not in {
        frozenset(("shell", "insulation")),
        frozenset(("shell", "coat")),
        frozenset(("insulation", "coat")),
    }:
        errors.append("two jackets or coats")
    if dress_count:
        if layer_counts["base"]:
            errors.append("a dress outfit cannot include a base layer")
        if bottom_count:
            errors.append("a dress outfit cannot include a bottom")
    else:
        if layer_counts["base"] != 1:
            errors.append("needs exactly one base layer")
        if bottom_count != 1:
            errors.append("needs exactly one bottom")
    if layer_counts["mid"] > 1:
        errors.append(
            "two mid layers"
            if layer_counts["mid"] == 2
            else "more than two mid layers"
        )
    clothing_count = sum(
        slot not in {"shoes", "bag", "accessory"} for slot in slots
    )
    if clothing_count > 4:
        errors.append("more than 4 clothing pieces")
    shoe_count = slots.count("shoes")
    if include_shoes and shoe_count != 1:
        errors.append("needs exactly one pair of shoes")
    elif not include_shoes and shoe_count:
        errors.append("shoes are not allowed")
    bag_count = slots.count("bag")
    accessory_count = slots.count("accessory")
    if bag_count > 1:
        errors.append("more than one bag")
    if accessory_count > 2:
        errors.append("more than two accessories")
    if bag_count + accessory_count > 2:
        errors.append("more than 2 bag/accessory pieces")
    if any(warmth(piece) == "warm" for piece in pieces) and any(
        warmth(piece) == "cold" for piece in pieces
    ):
        errors.append(
            "warm-weather piece with cold-weather piece "
            "(e.g. shorts with a heavy coat)"
        )
    return errors


def validate_outfits(
    outfits: list[dict[str, Any]],
    pool: list[dict[str, Any]],
    count: int,
    locked_ids: list[str],
    price_ceiling: float,
    *,
    include_shoes: bool = True,
    brief: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    by_id = {item["id"]: item for item in pool}
    valid: list[dict[str, Any]] = []
    errors: list[str] = []
    used: set[str] = set()
    if len(outfits) != count:
        errors.append(f"expected {count} outfits, got {len(outfits)}")
    for index, outfit in enumerate(outfits):
        piece_ids = outfit["piece_ids"]
        pieces = [by_id.get(item_id) for item_id in piece_ids]
        reasons = []
        if index >= count:
            reasons.append("unexpected extra outfit")
        if len(piece_ids) != len(set(piece_ids)) or any(piece is None for piece in pieces):
            reasons.append("contains duplicate ids or ids outside the pool")
        if not set(locked_ids).issubset(piece_ids):
            reasons.append("does not include all locked ids")
        existing = [piece for piece in pieces if piece]
        reasons.extend(outfit_errors(existing, include_shoes))
        if brief:
            reasons.extend(f"needs {name}" for name in missing_requirements(existing, brief))
            if any(not matches_brief(piece, brief) for piece in existing):
                reasons.append("conflicts with the requested outerwear or bottoms")
        total = sum(float(piece["price_gbp"] or 0) for piece in existing)
        if total > price_ceiling:
            reasons.append("exceeds the price ceiling")
        reused = (set(piece_ids) - set(locked_ids)) & used
        if reused:
            reasons.append(f"reuses non-locked ids: {sorted(reused)}")
        if reasons:
            errors.append(f"outfit {index + 1}: {', '.join(reasons)}")
            continue
        used.update(set(piece_ids) - set(locked_ids))
        valid.append(
            {
                **outfit,
                "piece_ids": piece_ids,
                "pieces": existing,
                "total_gbp": round(total, 2),
            }
        )
    return valid, errors
