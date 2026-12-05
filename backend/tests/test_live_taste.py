"""Live per-swipe taste evidence: the maths, and that the flag leaves decks alone when off."""

import pytest

from app import live_taste
from app.live_taste import MAX_LIFT, live_score, tag_lifts
from app.rank import rank_items, score_item

BRIEF = {"budget_gbp": 500}


def _item(item_id, aesthetics, colour="black"):
    return {
        "id": item_id,
        "source": "retail",
        "title": item_id,
        "price_gbp": 30,
        "image_url": f"https://cdn.example/{item_id}.jpg",
        "tags": {"slot": "top", "category": "t-shirt", "aesthetics": aesthetics,
                 "colours": [colour], "gender": "unisex"},
    }


def test_no_swipes_means_no_lifts():
    assert tag_lifts([]) == {}
    assert live_score(_item("a", ["techwear"]), {}) == 0.0


def test_kept_tags_rise_and_passed_tags_fall():
    swiped = [(_item(f"t{i}", ["techwear"]), True) for i in range(6)]
    swiped += [(_item(f"p{i}", ["preppy"]), False) for i in range(6)]
    lifts = tag_lifts(swiped)
    assert lifts["techwear"] > 0 > lifts["preppy"]
    # Black is on every card, kept half the time: no signal.
    assert lifts["black"] == pytest.approx(0.0, abs=1e-9)
    assert all(abs(value) <= MAX_LIFT for value in lifts.values())
    assert live_score(_item("x", ["techwear"]), lifts) > live_score(_item("y", ["preppy"]), lifts)


def test_prior_damps_a_single_swipe():
    many = tag_lifts([(_item(f"t{i}", ["techwear"]), True) for i in range(8)]
                     + [(_item(f"o{i}", ["minimal"]), False) for i in range(8)])
    one = tag_lifts([(_item("t", ["techwear"]), True)]
                    + [(_item(f"o{i}", ["minimal"]), False) for i in range(8)])
    assert 0 < one["techwear"] < many["techwear"]


def test_half_life_follows_a_change_of_mind():
    old = [(_item(f"a{i}", ["grunge"]), True) for i in range(20)]
    old += [(_item(f"b{i}", ["preppy"]), False) for i in range(20)]
    new = [(_item(f"c{i}", ["grunge"]), False) for i in range(5)]
    new += [(_item(f"d{i}", ["preppy"]), True) for i in range(5)]
    assert tag_lifts(old + new)["preppy"] < 0
    assert tag_lifts(old + new, half_life=3)["preppy"] > 0


def test_rank_items_is_unchanged_without_lifts():
    items = [_item(f"i{n}", [aesthetic]) for n, aesthetic in
             enumerate(["techwear", "preppy", "grunge", "minimal"] * 3)]
    taste = {"likes": {"grunge": 1.0}, "avoids": {}}
    scores_plain: dict[str, float] = {}
    plain = rank_items(items, BRIEF, taste, taste_scores=scores_plain)
    scores_off: dict[str, float] = {}
    off = rank_items(items, BRIEF, taste, taste_scores=scores_off, live_lifts={}, live_weight=2.0)
    assert len(plain) == len(items)
    assert [item["id"] for item in off] == [item["id"] for item in plain]
    assert scores_off == scores_plain == {item["id"]: score_item(item, taste) for item in plain}


def test_live_lifts_reorder_and_feed_taste_scores():
    items = [_item("tech", ["techwear"]), _item("prep", ["preppy"])]
    taste = {"likes": {}, "avoids": {}}
    lifts = {"techwear": 1.0, "preppy": -1.0}
    scores: dict[str, float] = {}
    ranked = rank_items(items, BRIEF, taste, taste_scores=scores, live_lifts=lifts, live_weight=2.0)
    assert [item["id"] for item in ranked] == ["tech", "prep"]
    assert scores["tech"] - score_item(items[0], taste) == pytest.approx(2.0 * live_score(
        items[0], lifts))


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, (False, 2.0, None)),
        ({"QUENYA_LIVE_TASTE": "1"}, (True, 2.0, None)),
        ({"QUENYA_LIVE_TASTE": "on", "QUENYA_LIVE_TASTE_WEIGHT": "1.5",
          "QUENYA_LIVE_TASTE_HALF_LIFE": "20"}, (True, 1.5, 20.0)),
        ({"QUENYA_LIVE_TASTE": "1", "QUENYA_LIVE_TASTE_WEIGHT": "0"}, (False, 0.0, None)),
        ({"QUENYA_LIVE_TASTE": "1", "QUENYA_LIVE_TASTE_WEIGHT": "x"}, (True, 2.0, None)),
    ],
)
def test_settings_from_environment(monkeypatch, env, expected):
    for name in ("QUENYA_LIVE_TASTE", "QUENYA_LIVE_TASTE_WEIGHT", "QUENYA_LIVE_TASTE_HALF_LIFE"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert live_taste.settings() == expected


def test_sim_live_policies_run():
    from app import sim_eval

    world = sim_eval.make_world(0, 400)
    user = sim_eval.make_user(world, 1)
    for name in ("tags + live tags", "embed + live tags"):
        result = sim_eval.simulate(world, user, sim_eval.POLICIES[name])
        assert result
