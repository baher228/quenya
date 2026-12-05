"""Live taste evidence from a board's swipes, recomputed on every deck request.

The written taste profile (likes, avoids, rules) changes only when the model's taste task
runs, every 10 swipes, in the background. Between those updates the tag ranking would
otherwise ignore what the user just did. This module turns the swipes themselves into a
per-tag score adjustment:

    for each tag t on the items swiped:
        p_t   = (kept_t + m * base) / (shown_t + m)        # shrunk towards the board's rate
        lift_t = logit(p_t) - logit(base)

`base` is the board's overall keep rate, so a tag only moves the score when the user keeps
it clearly more (or less) often than they keep things in general. `m` (prior strength)
stops one or two swipes from swinging a tag. With `half_life`, older swipes count less, so
the deck follows a change of mind.

An item's live score is the mean lift of its tags. It is cheap: one pass over the swipes,
then a dict lookup per tag.
"""

from __future__ import annotations

import math
import os
from collections.abc import Iterable
from typing import Any

from app.rank import _normalized_item_tokens, mean_tag_lift, tags_for

DEFAULT_PRIOR_STRENGTH = 4.0
MAX_LIFT = 2.0
_EPSILON = 1e-3


def settings() -> tuple[bool, float, float | None]:
    """(enabled, weight, half_life) from the environment. Off unless QUENYA_LIVE_TASTE=1.

    QUENYA_LIVE_TASTE_WEIGHT (default 2.0) scales the mean tag lift added to an item's taste
    score; QUENYA_LIVE_TASTE_HALF_LIFE (swipes, default 0 = no decay) ages old swipes out.
    """
    enabled = os.getenv("QUENYA_LIVE_TASTE", "0").strip().lower() in {"1", "true", "on", "yes"}
    try:
        weight = float(os.getenv("QUENYA_LIVE_TASTE_WEIGHT", "2.0"))
    except ValueError:
        weight = 2.0
    try:
        half_life = float(os.getenv("QUENYA_LIVE_TASTE_HALF_LIFE", "0"))
    except ValueError:
        half_life = 0.0
    return enabled and weight > 0, weight, (half_life if half_life > 0 else None)


def _logit(probability: float) -> float:
    probability = min(max(probability, _EPSILON), 1.0 - _EPSILON)
    return math.log(probability / (1.0 - probability))


def item_tags(item: dict[str, Any]) -> frozenset[str]:
    """The normalised tag tokens the tag ranker matches on (aesthetics, colours, ...)."""
    tags = tags_for(item)
    return _normalized_item_tokens(tags)[0] if tags else frozenset()


def tag_lifts(
    swiped_items: Iterable[tuple[dict[str, Any], bool]],
    *,
    prior_strength: float = DEFAULT_PRIOR_STRENGTH,
    half_life: float | None = None,
) -> dict[str, float]:
    """Log-odds lift of each tag's keep rate over the board's keep rate.

    `swiped_items` is oldest first, as `db.profile_swipe_items` returns it.
    """
    swiped = list(swiped_items)
    if not swiped:
        return {}
    count = len(swiped)
    kept_by_tag: dict[str, float] = {}
    shown_by_tag: dict[str, float] = {}
    kept_total = shown_total = 0.0
    for position, (item, liked) in enumerate(swiped):
        weight = 0.5 ** ((count - 1 - position) / half_life) if half_life else 1.0
        kept = weight if liked else 0.0
        kept_total += kept
        shown_total += weight
        for tag in item_tags(item):
            kept_by_tag[tag] = kept_by_tag.get(tag, 0.0) + kept
            shown_by_tag[tag] = shown_by_tag.get(tag, 0.0) + weight
    base = kept_total / shown_total
    base_logit = _logit(base)
    lifts = {}
    for tag, shown in shown_by_tag.items():
        posterior = (kept_by_tag[tag] + prior_strength * base) / (shown + prior_strength)
        lift = _logit(posterior) - base_logit
        lifts[tag] = max(-MAX_LIFT, min(MAX_LIFT, lift))
    return lifts


def live_score(item: dict[str, Any], lifts: dict[str, float]) -> float:
    """Mean lift over the item's tags (0 for tags never swiped, or no evidence at all)."""
    return mean_tag_lift(item_tags(item), lifts) if lifts else 0.0
