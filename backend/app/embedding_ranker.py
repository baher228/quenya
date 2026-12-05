import hashlib
import logging
import os
from threading import Lock, Thread
from time import monotonic
from typing import Any

import numpy as np

from app.rank import DISLIKE_LOOKALIKE_COS, LIKE_LOOKALIKE_COS, score_item

BLEND_K = 8.0
PRODUCTION_WEIGHT = 0.5
_CATALOGUE_SAMPLE_TTL_S = 3600
_catalogue_cache_lock = Lock()
_catalogue_refresh_in_flight = False
_catalogue_cache: tuple[float, np.ndarray] | None = None
logger = logging.getLogger(__name__)


def _unit_mix(value: Any) -> np.ndarray | None:
    if value is None:
        return None
    try:
        vector = np.asarray(value, dtype=np.float32).reshape(-1)
    except (TypeError, ValueError):
        return None
    if not vector.size or not np.isfinite(vector).all():
        return None
    norm = float(np.linalg.norm(vector))
    return vector / norm if norm > 0 else None


def fallback_arm(profile_id: str, mode: str | None = None) -> str:
    mode = (mode or os.getenv("QUENYA_RANKER", "ab")).lower()
    if mode in {"tags", "embed"}:
        return mode
    digest = hashlib.sha1(profile_id.encode("utf-8")).digest()
    return "embed" if digest[-1] & 1 else "tags"


def zstats(sample: np.ndarray, query: np.ndarray | None) -> tuple[float, float]:
    if query is None or len(sample) == 0:
        return 0.0, 1.0
    values = sample @ query
    deviation = float(values.std())
    return float(values.mean()), deviation if deviation > 1e-9 else 1.0


def blend_score(
    vector: np.ndarray,
    brief: np.ndarray | None,
    history: np.ndarray | None,
    swipe_count: int,
    taste: dict | None,
    item: dict,
    catalogue: np.ndarray,
) -> float:
    brief_mean, brief_std = zstats(catalogue, brief)
    history_mean, history_std = zstats(catalogue, history)
    brief_z = (float(vector @ brief) - brief_mean) / brief_std if brief is not None else 0.0
    history_z = (
        (float(vector @ history) - history_mean) / history_std
        if history is not None and swipe_count
        else 0.0
    )
    weight = BLEND_K / (BLEND_K + swipe_count)
    return (
        weight * brief_z
        + (1.0 - weight) * history_z
        + PRODUCTION_WEIGHT * score_item(item, taste) / 2.0
    )


def _history_query(swipes: list[dict], embeddings: dict[str, dict]) -> np.ndarray | None:
    liked, passed = [], []
    for swipe in swipes:
        entry = embeddings.get(swipe["item_id"])
        vector = entry.get("mix") if entry else None
        if vector is not None:
            (liked if swipe["liked"] else passed).append(vector)
    if not liked and not passed:
        return None
    dimension = len(liked[0] if liked else passed[0])
    query = np.zeros(dimension, dtype=np.float32)
    if liked:
        query += np.mean(liked, axis=0)
    if passed:
        query -= 0.5 * np.mean(passed, axis=0)
    return query


def history_query(swipes: list[dict], embeddings: dict[str, dict]) -> np.ndarray | None:
    return _history_query(swipes, embeddings)


def _load_catalogue_sample() -> np.ndarray:
    from app import db

    vectors = db.random_item_mix_vectors(3000)
    return np.asarray(vectors, dtype=np.float32)


def _refresh_catalogue_sample() -> None:
    global _catalogue_cache, _catalogue_refresh_in_flight
    try:
        sample = _load_catalogue_sample()
    except Exception:
        logger.exception("Failed to refresh embedding catalogue sample")
    else:
        with _catalogue_cache_lock:
            _catalogue_cache = (monotonic(), sample)
    finally:
        with _catalogue_cache_lock:
            _catalogue_refresh_in_flight = False


def _start_catalogue_refresh_locked() -> None:
    global _catalogue_refresh_in_flight
    _catalogue_refresh_in_flight = True
    try:
        Thread(
            target=_refresh_catalogue_sample,
            daemon=True,
            name="catalogue-sample-refresh",
        ).start()
    except Exception:
        _catalogue_refresh_in_flight = False
        logger.exception("Failed to start embedding catalogue sample refresh")


def catalogue_sample() -> np.ndarray:
    global _catalogue_cache
    with _catalogue_cache_lock:
        if _catalogue_cache is None:
            sample = _load_catalogue_sample()
            _catalogue_cache = (monotonic(), sample)
            return sample

        cached_at, sample = _catalogue_cache
        if (
            monotonic() - cached_at >= _CATALOGUE_SAMPLE_TTL_S
            and not _catalogue_refresh_in_flight
        ):
            _start_catalogue_refresh_locked()
        return sample


def rank_candidates(
    ranked_tags: list[dict[str, Any]],
    profile_id: str,
    taste: dict | None,
    brief_vector: np.ndarray | None,
    swipes: list[dict],
    embeddings: dict[str, dict],
    sample: np.ndarray | None = None,
    nearest_ids: list[str] | None = None,
    tag_scores: dict[str, float] | None = None,
) -> tuple[list[dict], dict[str, float], np.ndarray | None]:
    sample = catalogue_sample() if sample is None else sample
    tag_scores = tag_scores or {}

    def tag_term(item: dict) -> float:
        score = tag_scores.get(item["id"])
        return PRODUCTION_WEIGHT * (score_item(item, taste) if score is None else score) / 2.0

    history = _history_query(swipes, embeddings)
    swipe_count = len(swipes)
    brief_mean, brief_std = zstats(sample, brief_vector)
    history_mean, history_std = zstats(sample, history)
    scores = {}
    for item in ranked_tags:
        entry = embeddings.get(item["id"])
        vector = entry.get("mix") if entry else None
        if vector is None:
            scores[item["id"]] = tag_term(item)
        else:
            brief_z = (
                (float(vector @ brief_vector) - brief_mean) / brief_std
                if brief_vector is not None else 0.0
            )
            history_z = (
                (float(vector @ history) - history_mean) / history_std
                if history is not None and swipe_count else 0.0
            )
            weight = BLEND_K / (BLEND_K + swipe_count)
            scores[item["id"]] = (
                weight * brief_z + (1.0 - weight) * history_z + tag_term(item)
            )
    item_by_id = {item["id"]: item for item in ranked_tags}
    if nearest_ids is None:
        vector_candidates = [
            item for item in ranked_tags
            if (embeddings.get(item["id"]) or {}).get("mix") is not None
        ]
        query = history if history is not None else brief_vector
        if query is not None:
            vector_candidates.sort(
                key=lambda item: float(
                    embeddings[item["id"]]["mix"] @ query
                ),
                reverse=True,
            )
    else:
        vector_candidates = [
            item_by_id[item_id]
            for item_id in nearest_ids
            if item_id in item_by_id
            and (embeddings.get(item_id) or {}).get("mix") is not None
        ]
    candidates = {item["id"]: item for item in ranked_tags[:100]}
    candidates.update({item["id"]: item for item in vector_candidates[:400]})
    has_mix_vectors = any(
        (embeddings.get(item_id) or {}).get("mix") is not None
        for item_id in candidates
    )
    candidate_vectors: dict[int, list[tuple[str, np.ndarray]]] = {}
    for item_id in candidates:
        vector = _unit_mix((embeddings.get(item_id) or {}).get("mix"))
        if vector is not None:
            candidate_vectors.setdefault(vector.size, []).append((item_id, vector))

    swiped_vectors: dict[bool, dict[int, list[np.ndarray]]] = {
        True: {},
        False: {},
    }
    for swipe in swipes:
        vector = _unit_mix(
            (embeddings.get(swipe["item_id"]) or {}).get("mix")
        )
        if vector is not None:
            swiped_vectors[bool(swipe["liked"])].setdefault(
                vector.size, []
            ).append(vector)

    excluded_ids = set()
    for liked, threshold in (
        (True, LIKE_LOOKALIKE_COS),
        (False, DISLIKE_LOOKALIKE_COS),
    ):
        for dimension, group in swiped_vectors[liked].items():
            group_candidates = candidate_vectors.get(dimension)
            if not group_candidates:
                continue
            similarities = (
                np.asarray([vector for _item_id, vector in group_candidates])
                @ np.asarray(group).T
            )
            excluded_ids.update(
                item_id
                for (item_id, _vector), row in zip(
                    group_candidates, similarities, strict=True
                )
                if np.any(row >= threshold)
            )
    for item_id in excluded_ids:
        candidates.pop(item_id, None)

    ordered = sorted(
        candidates.values(), key=lambda item: scores[item["id"]], reverse=True
    )
    if not has_mix_vectors and not any(
        (embeddings.get(item["id"]) or {}).get("mix") is not None
        for item in ordered
    ):
        ordered = ranked_tags
    return ordered, scores, history


def _choose_bootdiv_reference(
    candidates: list[dict],
    selected: list[dict],
    swipes: list[dict],
    embeddings: dict[str, dict],
    scores: dict[str, float],
    brief_vector: np.ndarray | None,
    taste: dict | None,
    sample: np.ndarray,
    recent_vectors: list[np.ndarray],
    rng: np.random.Generator,
) -> dict:
    liked, passed = [], []
    for swipe in swipes:
        entry = embeddings.get(swipe["item_id"])
        vector = entry.get("mix") if entry else None
        if vector is not None:
            (liked if swipe["liked"] else passed).append(vector)
    liked_weights = rng.poisson(1.0, len(liked))
    passed_weights = rng.poisson(1.0, len(passed))
    n_liked = max(int(liked_weights.sum()), 1)
    n_passed = max(int(passed_weights.sum()), 1)
    dimension = (
        len(brief_vector) if brief_vector is not None
        else len(sample[0]) if len(sample)
        else len(next(
            (entry["mix"] for entry in embeddings.values() if entry.get("mix") is not None),
            np.zeros(512, dtype=np.float32),
        ))
    )
    query = np.zeros(dimension, dtype=np.float32)
    if liked:
        query += np.sum(np.asarray(liked) * liked_weights[:, None], axis=0) / n_liked
    if passed:
        query -= 0.5 * np.sum(np.asarray(passed) * passed_weights[:, None], axis=0) / n_passed
    weight = BLEND_K / (BLEND_K + len(swipes)) * rng.gamma(4.0, 0.25)
    brief_mean, brief_std = zstats(sample, brief_vector)
    history_mean, history_std = zstats(sample, query)
    candidate_scores = []
    for item in candidates:
        vector = (embeddings.get(item["id"]) or {}).get("mix")
        if vector is None:
            raw = scores[item["id"]]
        else:
            brief_z = (
                (float(vector @ brief_vector) - brief_mean) / brief_std
                if brief_vector is not None else 0.0
            )
            history_z = (
                (float(vector @ query) - history_mean) / history_std
                if swipes else 0.0
            )
            raw = (
                weight * brief_z + (1.0 - weight) * history_z
                + PRODUCTION_WEIGHT * score_item(item, taste) / 2.0
            )
        candidate_scores.append(raw)
    values = np.asarray(candidate_scores, dtype=np.float32)
    diversity_vectors = (recent_vectors + [
        (embeddings.get(item["id"]) or {}).get("mix") for item in selected
    ])[-5:]
    if diversity_vectors:
        pool_vectors = [((embeddings.get(item["id"]) or {}).get("mix")) for item in candidates]
        penalties = np.zeros(len(candidates), dtype=np.float32)
        for recent in diversity_vectors:
            if recent is None:
                continue
            penalties = np.maximum(
                penalties,
                np.asarray([
                    float(vector @ recent) if vector is not None else 0.0
                    for vector in pool_vectors
                ], dtype=np.float32),
            )
        values -= penalties * float(values.std())

    candidate_vectors: dict[int, list[tuple[int, np.ndarray]]] = {}
    for index, item in enumerate(candidates):
        vector = _unit_mix((embeddings.get(item["id"]) or {}).get("mix"))
        if vector is not None:
            candidate_vectors.setdefault(vector.size, []).append((index, vector))
    selected_vectors: dict[int, list[np.ndarray]] = {}
    for item in selected:
        vector = _unit_mix((embeddings.get(item["id"]) or {}).get("mix"))
        if vector is not None:
            selected_vectors.setdefault(vector.size, []).append(vector)

    excluded = np.zeros(len(candidates), dtype=bool)
    for dimension, group in selected_vectors.items():
        group_candidates = candidate_vectors.get(dimension)
        if not group_candidates:
            continue
        similarities = (
            np.asarray([vector for _index, vector in group_candidates])
            @ np.asarray(group).T
        )
        excluded[
            [index for index, _vector in group_candidates]
        ] = np.any(similarities >= LIKE_LOOKALIKE_COS, axis=1)
    allowed = np.flatnonzero(~excluded)
    if excluded.any() and len(allowed):
        best = allowed[int(np.argmax(values[allowed]))]
    else:
        best = int(np.argmax(values))
    return candidates[best]


class BootdivContext:
    """Per-request state for `choose_bootdiv`, built once and reused for every pick.

    The deck selector picks 10-20 cards, and each pick used to rebuild the swipe vector
    lists, recompute the brief z-stats over the catalogue sample, and call `score_item`
    for every candidate in plain Python. Everything that doesn't depend on the pick's
    random draw is computed here once instead.
    """

    def __init__(
        self,
        swipes: list[dict],
        embeddings: dict[str, dict],
        brief_vector: np.ndarray | None,
        taste: dict | None,
        sample: np.ndarray,
        tag_scores: dict[str, float] | None = None,
    ) -> None:
        self.tag_scores = tag_scores or {}
        self.swipes = swipes
        self.embeddings = embeddings
        self.brief_vector = brief_vector
        self.taste = taste
        self.sample = sample
        liked, passed = [], []
        for swipe in swipes:
            entry = embeddings.get(swipe["item_id"])
            vector = entry.get("mix") if entry else None
            if vector is not None:
                (liked if swipe["liked"] else passed).append(vector)
        self.n_liked_vectors = len(liked)
        self.n_passed_vectors = len(passed)
        self.liked = np.asarray(liked) if liked else None
        self.passed = np.asarray(passed) if passed else None
        self.dimension = (
            len(brief_vector) if brief_vector is not None
            else len(sample[0]) if len(sample)
            else len(next(
                (entry["mix"] for entry in embeddings.values() if entry.get("mix") is not None),
                np.zeros(512, dtype=np.float32),
            ))
        )
        self.brief_stats = zstats(sample, brief_vector)
        self._rows: dict[str, tuple[np.ndarray | None, np.ndarray | None, float, float]] = {}

    def row(
        self, item_id: str, item: dict
    ) -> tuple[np.ndarray | None, np.ndarray | None, float, float]:
        """(raw mix vector, unit vector, brief dot product, tag score term) for one item."""
        cached = self._rows.get(item_id)
        if cached is None:
            vector = (self.embeddings.get(item_id) or {}).get("mix")
            brief_dot = (
                float(vector @ self.brief_vector)
                if vector is not None and self.brief_vector is not None else 0.0
            )
            score = self.tag_scores.get(item_id)
            if score is None:
                score = score_item(item, self.taste)
            tag_term = PRODUCTION_WEIGHT * score / 2.0
            cached = (vector, _unit_mix(vector), brief_dot, tag_term)
            self._rows[item_id] = cached
        return cached


def choose_bootdiv(
    candidates: list[dict],
    selected: list[dict],
    swipes: list[dict],
    embeddings: dict[str, dict],
    scores: dict[str, float],
    brief_vector: np.ndarray | None,
    taste: dict | None,
    sample: np.ndarray,
    recent_vectors: list[np.ndarray],
    rng: np.random.Generator,
    context: BootdivContext | None = None,
) -> dict:
    """Pick the next card: a bootstrap draw of the swipe history, a diversity penalty against
    the last five cards, and no near-duplicates of cards already picked.

    Same draws and same choice as `_choose_bootdiv_reference`, computed with array
    operations. Pass one `context` per request to reuse the per-item work across picks.
    """
    if context is None:
        context = BootdivContext(swipes, embeddings, brief_vector, taste, sample)
    rows = [context.row(item["id"], item) for item in candidates]
    vectors = [row[0] for row in rows]
    present = [index for index, vector in enumerate(vectors) if vector is not None]
    dimension = context.dimension
    if any(len(vectors[index]) != dimension for index in present):
        # Mixed embedding sizes (a model migration in flight): keep the exact old path.
        return _choose_bootdiv_reference(
            candidates, selected, swipes, embeddings, scores, brief_vector, taste,
            sample, recent_vectors, rng,
        )

    # Random draws in the same order as the reference implementation.
    liked_weights = rng.poisson(1.0, context.n_liked_vectors)
    passed_weights = rng.poisson(1.0, context.n_passed_vectors)
    n_liked = max(int(liked_weights.sum()), 1)
    n_passed = max(int(passed_weights.sum()), 1)
    query = np.zeros(dimension, dtype=np.float32)
    if context.liked is not None:
        query += np.sum(context.liked * liked_weights[:, None], axis=0) / n_liked
    if context.passed is not None:
        query -= 0.5 * np.sum(context.passed * passed_weights[:, None], axis=0) / n_passed
    weight = BLEND_K / (BLEND_K + len(swipes)) * rng.gamma(4.0, 0.25)
    brief_mean, brief_std = context.brief_stats
    history_mean, history_std = zstats(sample, query)

    values = np.asarray([scores[item["id"]] for item in candidates], dtype=np.float64)
    if present:
        matrix = np.stack([vectors[index] for index in present])
        brief_z = (
            (np.asarray([rows[index][2] for index in present]) - brief_mean) / brief_std
            if brief_vector is not None else np.zeros(len(present))
        )
        history_z = (
            ((matrix @ query).astype(np.float64) - history_mean) / history_std
            if swipes else np.zeros(len(present))
        )
        tag_terms = np.asarray([rows[index][3] for index in present])
        values[present] = weight * brief_z + (1.0 - weight) * history_z + tag_terms
    values = values.astype(np.float32)

    diversity_vectors = (recent_vectors + [
        (embeddings.get(item["id"]) or {}).get("mix") for item in selected
    ])[-5:]
    recent = [vector for vector in diversity_vectors if vector is not None]
    if diversity_vectors:
        penalties = np.zeros(len(candidates), dtype=np.float32)
        if recent and present:
            similarities = matrix @ np.asarray(recent).T
            penalties[present] = np.maximum(similarities.max(axis=1), 0.0)
        values -= penalties * float(values.std())

    unit_present = [index for index, row in enumerate(rows) if row[1] is not None]
    selected_units = [
        unit for item in selected
        if (unit := _unit_mix((embeddings.get(item["id"]) or {}).get("mix"))) is not None
        and unit.size == dimension
    ]
    excluded = np.zeros(len(candidates), dtype=bool)
    if selected_units and unit_present:
        units = np.stack([rows[index][1] for index in unit_present])
        excluded[unit_present] = np.any(
            units @ np.asarray(selected_units).T >= LIKE_LOOKALIKE_COS, axis=1
        )
    allowed = np.flatnonzero(~excluded)
    if excluded.any() and len(allowed):
        best = allowed[int(np.argmax(values[allowed]))]
    else:
        best = int(np.argmax(values))
    return candidates[best]
