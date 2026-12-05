"""The vectorised `choose_bootdiv` must pick exactly what the original per-item loop picked."""

import random

import numpy as np
import pytest

from app import embedding_ranker
from app.embedding_ranker import BootdivContext, _choose_bootdiv_reference, choose_bootdiv

AESTHETICS = ["streetwear", "techwear", "minimal", "workwear", "preppy", "y2k", "vintage"]


def _scenario(seed: int, *, dimension: int = 32):
    pick = random.Random(seed)
    vectors = np.random.default_rng(seed)
    items, embeddings = [], {}
    for index in range(pick.randint(5, 60)):
        item_id = f"i{index}"
        items.append({
            "id": item_id,
            "price_gbp": 20,
            "tags": {"aesthetics": pick.sample(AESTHETICS, 2), "niche": pick.randint(0, 3)},
        })
        if pick.random() < 0.85:  # some items have no embedding yet
            embeddings[item_id] = {"mix": vectors.standard_normal(dimension).astype(np.float32)}
    swipes = [
        {"item_id": item["id"], "liked": pick.random() < 0.5}
        for item in pick.sample(items, pick.randint(0, min(len(items), 25)))
    ]
    selected = pick.sample(items, pick.randint(0, 4))
    # Near-duplicates of a selected card, so the lookalike rule has work to do.
    for index, item in enumerate(selected[:2]):
        if item["id"] in embeddings:
            twin = {"id": f"twin{index}", "price_gbp": 20, "tags": item["tags"]}
            items.append(twin)
            embeddings[twin["id"]] = {"mix": embeddings[item["id"]]["mix"] * 1.0001}
    candidates = [item for item in items if item not in selected]
    taste = {"likes": {pick.choice(AESTHETICS): 1.0}, "avoids": {pick.choice(AESTHETICS): 0.5}}
    scores = {item["id"]: pick.uniform(-1, 1) for item in items}
    brief = vectors.standard_normal(dimension).astype(np.float32) if pick.random() < 0.8 else None
    sample = vectors.standard_normal((pick.choice([0, 50]), dimension)).astype(np.float32)
    recent = [
        vectors.standard_normal(dimension).astype(np.float32)
        for _ in range(pick.randint(0, 3))
    ]
    return candidates, selected, swipes, embeddings, scores, brief, taste, sample, recent


@pytest.mark.parametrize("seed", range(200))
def test_vectorised_bootdiv_matches_the_reference(seed):
    args = _scenario(seed)
    expected = _choose_bootdiv_reference(*args, np.random.default_rng(seed))
    actual = choose_bootdiv(*args, np.random.default_rng(seed))
    assert actual["id"] == expected["id"]


def test_shared_context_gives_the_same_deck_as_fresh_calls():
    candidates, _selected, swipes, embeddings, scores, brief, taste, sample, recent = _scenario(3)
    context = BootdivContext(swipes, embeddings, brief, taste, sample)
    fresh_rng, shared_rng = np.random.default_rng(9), np.random.default_rng(9)
    fresh_pool, shared_pool = list(candidates), list(candidates)
    fresh_deck, shared_deck = [], []
    for _ in range(min(10, len(candidates))):
        fresh = _choose_bootdiv_reference(
            fresh_pool, fresh_deck, swipes, embeddings, scores, brief, taste, sample, recent,
            fresh_rng,
        )
        shared = choose_bootdiv(
            shared_pool, shared_deck, swipes, embeddings, scores, brief, taste, sample, recent,
            shared_rng, context=context,
        )
        fresh_pool.remove(fresh)
        fresh_deck.append(fresh)
        shared_pool.remove(shared)
        shared_deck.append(shared)
    assert [item["id"] for item in shared_deck] == [item["id"] for item in fresh_deck]


def test_context_scores_each_item_once(monkeypatch):
    calls = []
    monkeypatch.setattr(
        embedding_ranker, "score_item",
        lambda item, _taste: calls.append(item["id"]) or 0.0,
    )
    candidates, _selected, swipes, embeddings, scores, brief, taste, sample, recent = _scenario(5)
    context = BootdivContext(swipes, embeddings, brief, taste, sample)
    rng = np.random.default_rng(1)
    for _ in range(3):
        choose_bootdiv(
            candidates, [], swipes, embeddings, scores, brief, taste, sample, recent, rng,
            context=context,
        )
    assert sorted(calls) == sorted(item["id"] for item in candidates)


def test_mixed_vector_sizes_fall_back_to_the_reference():
    candidates, selected, swipes, embeddings, scores, brief, taste, sample, recent = _scenario(7)
    odd = next(item for item in candidates if item["id"] in embeddings)
    embeddings[odd["id"]] = {"mix": np.ones(8, dtype=np.float32)}
    swipes = [swipe for swipe in swipes if swipe["item_id"] != odd["id"]]
    args = (candidates, selected, swipes, embeddings, scores, None, taste,
            np.zeros((0, 32), dtype=np.float32), [])
    with pytest.raises(ValueError):
        # The original code can't score mixed sizes against one query either...
        _choose_bootdiv_reference(*args, np.random.default_rng(1))
    with pytest.raises(ValueError):
        # ...and the fast path defers to it rather than inventing a different answer.
        choose_bootdiv(*args, np.random.default_rng(1))


def test_rank_items_reports_the_same_taste_scores_as_score_item():
    from app.rank import rank_items, score_item

    candidates, *_rest = _scenario(11)
    taste = {"likes": {"techwear": 1.0, "colour:black": 0.5}, "avoids": {"y2k": 0.8},
             "niche_level": 1, "rules": ["no logos"]}
    brief = {"budget_gbp": 500}
    taste_scores: dict[str, float] = {}
    ranked = rank_items(candidates, brief, taste, taste_scores=taste_scores)
    assert ranked
    assert set(taste_scores) == {item["id"] for item in ranked}
    for item in ranked:
        assert taste_scores[item["id"]] == score_item(item, taste)
