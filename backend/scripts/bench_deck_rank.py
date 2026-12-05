"""Time the in-process deck ranking pipeline on a synthetic catalogue.

Runs the same steps `GET /api/deck` runs after its database reads (tag ranking,
lookalike filtering, the embedding ranker and `make_deck` with the bootstrap
selector, then exploration scoring), with no database or network.

    python scripts/bench_deck_rank.py --items 5000 --swipes 60 --repeat 5
    python scripts/bench_deck_rank.py --profile   # cProfile the hottest functions
"""

from __future__ import annotations

import argparse
import cProfile
import hashlib
import inspect
import pstats
import random
import time
from typing import Any

import numpy as np

from app import embedding_ranker
from app.embedding_ranker import choose_bootdiv, history_query, rank_candidates
from app.rank import (
    LOOKALIKE_VECTOR_WINDOW,
    drop_lookalikes,
    make_deck,
    rank_items,
    score_item,
)

AESTHETICS = [
    "streetwear", "techwear", "gorpcore", "old money", "quiet luxury", "y2k", "grunge",
    "minimal", "workwear", "preppy", "skater", "opium", "trackie", "roadman", "vintage",
    "archive", "avant garde", "scandi", "coastal", "western", "punk", "classic", "sporty",
    "utility", "smart casual", "tailored", "boho", "normcore", "athleisure", "dark",
]
COLOURS = [
    "black", "white", "grey", "navy", "beige", "brown", "olive", "red", "blue", "green",
    "cream", "charcoal", "khaki", "burgundy", "pink",
]
MATERIALS = ["cotton", "wool", "denim", "leather", "nylon", "fleece", "linen", "cashmere", "suede"]
SLOTS = {
    "top": ["t-shirt", "shirt", "hoodie", "sweater", "polo"],
    "bottom": ["jeans", "trousers", "cargo pants", "shorts", "track pants"],
    "outerwear": ["jacket", "coat", "puffer", "shell jacket", "overshirt"],
    "shoes": ["sneakers", "boots", "loafers", "trainers"],
    "accessory": ["cap", "beanie", "belt", "scarf"],
}
FITS = ["regular", "slim", "oversized", "relaxed", "boxy"]
ERAS = ["unknown", "90s", "y2k", "70s", "modern", "80s"]
BRANDS = [f"brand{index}" for index in range(120)]
DIMENSION = 512


def _unit(rng: np.random.Generator) -> np.ndarray:
    vector = rng.standard_normal(DIMENSION).astype(np.float32)
    return vector / np.linalg.norm(vector)


def build_catalogue(count: int, seed: int) -> tuple[list[dict[str, Any]], dict[str, dict]]:
    pick = random.Random(seed)
    vectors = np.random.default_rng(seed)
    items, embeddings = [], {}
    slot_names = list(SLOTS)
    for index in range(count):
        slot = pick.choices(slot_names, weights=[4, 3, 2, 1, 1])[0]
        item_id = f"item{index:06d}"
        items.append({
            "id": item_id,
            "source": pick.choice(["vinted", "retail", "sport", "lv"]),
            "source_url": f"https://shop.example/{item_id}",
            "title": f"{pick.choice(COLOURS)} {pick.choice(SLOTS[slot])} {index}",
            "brand": pick.choice(BRANDS),
            "price_gbp": round(pick.uniform(8, 240), 2),
            "image_url": f"https://cdn.example/{item_id}.jpg",
            "availability": "in stock",
            "fetched_at": f"2026-12-{1 + index % 5:02d}T00:00:00",
            "tags": {
                "slot": slot,
                "category": pick.choice(SLOTS[slot]),
                "aesthetics": pick.sample(AESTHETICS, 3),
                "colours": pick.sample(COLOURS, 2),
                "materials": pick.sample(MATERIALS, 1),
                "fit": pick.choice(FITS),
                "era": pick.choice(ERAS),
                "niche": pick.randint(0, 3),
                "gender": pick.choice(["menswear", "unisex", "womenswear"]),
                "condition": pick.choice(["new", "used"]),
                "logo_heavy": pick.random() < 0.1,
            },
        })
        embeddings[item_id] = {"mix": _unit(vectors)}
    return items, embeddings


def build_board(items: list[dict[str, Any]], swipe_count: int, seed: int):
    pick = random.Random(seed + 1)
    brief = {"gender": "menswear", "budget_gbp": 400, "include_shoes": True}
    taste = {
        "likes": {f"aesthetics:{name}": round(pick.uniform(0.3, 1.0), 2)
                  for name in pick.sample(AESTHETICS, 10)}
        | {f"colour:{name}": 0.5 for name in pick.sample(COLOURS, 4)},
        "avoids": {name: round(pick.uniform(0.3, 1.0), 2) for name in pick.sample(AESTHETICS, 6)},
        "niche_level": 1,
        "rules": ["avoid big logos"],
    }
    swiped = pick.sample(items, swipe_count)
    swipes = [{"item_id": item["id"], "liked": pick.random() < 0.45} for item in swiped]
    swiped_items = [(item, swipe["liked"]) for item, swipe in zip(swiped, swipes, strict=True)]
    return brief, taste, swipes, swiped_items


def run_once(items, embeddings, brief, taste, swipes, swiped_items, *, n: int, seed: str):
    """The ranking part of `phase2_api.deck` on the embed arm."""
    excluded = {swipe["item_id"] for swipe in swipes}
    # Older code (before the shared-score change) has no `taste_scores` / `tag_scores` /
    # `context` parameters; the benchmark runs against both so the numbers compare directly.
    shared = "taste_scores" in inspect.signature(rank_items).parameters
    taste_scores: dict[str, float] = {}
    tag_ranked = rank_items(
        items, brief, taste, exclude_ids=excluded, swipe_count=len(swipes),
        **({"taste_scores": taste_scores} if shared else {}),
    )
    vector_ids = list(dict.fromkeys([
        *[item["id"] for item in tag_ranked[:LOOKALIKE_VECTOR_WINDOW]],
        *[item["id"] for item, _liked in swiped_items],
    ]))
    window = {item_id: embeddings[item_id] for item_id in vector_ids}
    tag_ranked = drop_lookalikes(
        tag_ranked, swiped_items,
        {item_id: entry["mix"] for item_id, entry in window.items()},
        vector_window=LOOKALIKE_VECTOR_WINDOW,
    )
    brief_vector = embeddings[items[0]["id"]]["mix"]
    query = history_query(swipes, window)
    if query is None:
        query = brief_vector
    ranked_ids = [item["id"] for item in tag_ranked]
    matrix = np.stack([embeddings[item_id]["mix"] for item_id in ranked_ids])
    nearest = np.argsort(-(matrix @ query))[:400]
    nearest_ids = [ranked_ids[index] for index in nearest]
    request_vectors = dict(window)
    request_vectors.update({item_id: embeddings[item_id] for item_id in nearest_ids})
    sample = np.stack([embeddings[item["id"]]["mix"] for item in items[:3000]])
    ranked, scores, _history = rank_candidates(
        tag_ranked, "board", taste, brief_vector, swipes, request_vectors, sample,
        nearest_ids=nearest_ids, **({"tag_scores": taste_scores} if shared else {}),
    )
    rng = np.random.default_rng(int(hashlib.sha1(seed.encode()).hexdigest()[:16], 16))
    extra = {}
    if shared:
        extra["context"] = embedding_ranker.BootdivContext(
            swipes, request_vectors, brief_vector, taste, sample, tag_scores=taste_scores
        )

    def selector(pool, selected):
        return choose_bootdiv(
            pool, selected, swipes, request_vectors, scores, brief_vector,
            taste, sample, [], rng, **extra,
        )

    deck = make_deck(ranked, n, brief, include_shoes=True, secondhand_share=0.5, selector=selector)
    # `deck()` logs a tag score for every card it serves.
    _ = [
        scores[item["id"]] if item["id"] in scores
        else taste_scores[item["id"]] if item["id"] in taste_scores
        else score_item(item, taste)
        for item in deck
    ]
    return deck


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--items", type=int, default=5000)
    parser.add_argument("--swipes", type=int, default=60)
    parser.add_argument("--n", type=int, default=20)
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--profile", action="store_true")
    args = parser.parse_args()

    items, embeddings = build_catalogue(args.items, args.seed)
    board = build_board(items, args.swipes, args.seed)
    run_once(items, embeddings, *board, n=args.n, seed="warm")  # warm caches, like a live worker

    if args.profile:
        profiler = cProfile.Profile()
        profiler.enable()
        run_once(items, embeddings, *board, n=args.n, seed="profile")
        profiler.disable()
        pstats.Stats(profiler).sort_stats("cumulative").print_stats(25)
        return

    timings = []
    deck_ids: list[str] = []
    for index in range(args.repeat):
        started = time.perf_counter()
        deck = run_once(items, embeddings, *board, n=args.n, seed=f"run{index}")
        timings.append((time.perf_counter() - started) * 1000)
        if index == 0:
            deck_ids = [item["id"] for item in deck]
    timings.sort()
    print(f"items={args.items} swipes={args.swipes} n={args.n}")
    median = timings[len(timings) // 2]
    print(f"median {median:.1f} ms  min {timings[0]:.1f} ms  max {timings[-1]:.1f} ms")
    print("first deck:", hashlib.sha1(",".join(deck_ids).encode()).hexdigest()[:12])


if __name__ == "__main__":
    main()
