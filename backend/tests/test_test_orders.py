import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app import accounts, db, inventory, main, orders


def _user(name, role="tester"):
    user, invite = accounts.create_user(name, role)
    return user, {"Authorization": "Bearer " + accounts.redeem_invite(invite)}


@pytest.fixture
def beta(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "orders.sqlite")
    monkeypatch.setenv("QUENYA_TEST_ORDERS", "1")
    monkeypatch.delenv("QUENYA_STOCK_HOSTS", raising=False)
    db._INITIALIZED_DATABASES.clear()
    db.init_db()
    user, tester = _user("Tester")
    _, staff = _user("Operator", "admin")
    _, other = _user("Other")
    db.create_profile(
        "style", {"budget_gbp": 180, "sizes": {"tops": "M", "shoes": "9"}}, owner_id=user["id"]
    )
    lines = []
    for key, price, size, slot in [("jacket", 120, "M", "outerwear"), ("shoes", 50, "9", "shoes")]:
        row = dict(
            id=key,
            title=key,
            source="fixture",
            price_gbp=price,
            size=size,
            source_url=f"https://shop.test/{key}",
            image_url=f"https://shop.test/{key}.jpg",
            availability="InStock",
            brand="Studio",
        )
        db.insert_items([row])
        db.save_tags(key, {"slot": slot}, None)
        lines.append({"item_id": key, "price_pence": price * 100, "size": size})
    outfit = db.save_outfit(
        "style", 1, dict(title="Look", mood="Calm", why="Test"), ["jacket", "shoes"], 170, None
    )
    confirm = dict(
        outfit_id=outfit, board_id="style", confirmation_id=str(uuid.uuid4()), lines=lines
    )
    with TestClient(main.app) as client:
        yield client, tester, staff, other, confirm
    db._INITIALIZED_DATABASES.clear()


BASE = "/api/test-orders"
QUEUE = "/api/admin/test-orders"


def _post(client, url, auth, body, expected=200):
    response = client.post(url, headers=auth, json=body)
    assert response.status_code == expected, response.text
    return response.json()


@pytest.mark.parametrize("replace", [False, True])
def test_staff_and_tester_rehearsal(beta, replace):
    c, user, staff, other, body = beta
    preview = _post(c, "/api/checkout", user, {"outfit_id": body["outfit_id"]})
    assert preview["total_gbp"] == 170 and preview["simulated"]
    assert c.get(QUEUE, headers=staff).json()["orders"] == []
    assert c.get(QUEUE, headers=user).status_code == 403
    _post(c, BASE, other, body, 404)
    order = _post(c, BASE, user, body)
    assert c.get(BASE, headers=other).json()["orders"] == []
    assert c.get(QUEUE, headers=staff).json()["orders"] == [order]
    path = "/" + order["id"] + "/actions"
    secure = dict(action="secure", line_id="jacket", version=1)
    _post(c, BASE + path, other, secure, 404)
    _post(c, BASE + path, user, secure, 403)
    _post(c, QUEUE + path, staff, dict(secure, action="dispatch"), 409)

    def act(who, action, line="jacket", **kwargs):
        nonlocal order
        route = QUEUE if who == staff else BASE
        order = _post(
            c,
            route + path,
            who,
            dict(action=action, version=order["version"], line_id=line, **kwargs),
        )
        assert order["simulated"] and len(order["history"]) == order["version"]

    act(staff, "secure")
    _post(c, QUEUE + path, staff, secure, 409)
    act(staff, "dispatch")
    act(staff, "unavailable", "shoes")
    act(staff, "offer", "shoes", replacement=dict(title="Derbies", size="9", price_pence=4999))
    assert order["total_pence"] == 17000
    if replace:
        act(user, "accept", "shoes")
        assert order["total_pence"] == 16999
        act(staff, "secure", "shoes")
        act(staff, "dispatch", "shoes")
        assert len({line["parcel"] for line in order["lines"]}) == 2
    else:
        act(user, "refund", "shoes")
        assert order["total_pence"] == 12000
    act(staff, "deliver")
    act(user, "return")
    act(staff, "receive")
    act(staff, "refund")
    assert order["total_pence"] == (4999 if replace else 0)
    assert _post(c, BASE, user, body) == order
    _post(c, QUEUE + path, staff, dict(secure, action="refund", version=order["version"]), 409)
    assert c.get(BASE, headers=user).json()["orders"] == [order]
    with db.db_connection() as conn:
        audit = json.loads(conn.execute("SELECT data FROM test_orders").fetchone()["data"])
    assert len({event["actor_id"] for event in audit["history"]}) == 2
    assert all("actor_id" not in event for event in order["history"])
    _post(c, "/api/account/delete", user, {})
    assert c.get(QUEUE, headers=staff).json()["orders"] == []


def test_parallel_confirmation_and_staff_writes(beta):
    c, user, staff, _, body = beta
    with ThreadPoolExecutor(2) as pool:
        orders_seen = list(pool.map(lambda _: _post(c, BASE, user, body), range(2)))
        assert orders_seen[0] == orders_seen[1]
        assert len(c.get(QUEUE, headers=staff).json()["orders"]) == 1
        path = QUEUE + "/" + orders_seen[0]["id"] + "/actions"

        def send(action):
            return c.post(
                path, headers=staff, json=dict(action=action, line_id="shoes", version=1)
            ).status_code

        assert sorted(pool.map(send, ["secure", "unavailable"])) == [200, 409]
    body["lines"][0]["size"] = "L"
    _post(c, BASE, user, body, 409)


@pytest.mark.parametrize(
    "change",
    [
        "price_gbp=129",
        "size=NULL",
        "availability='SoldOut'",
        "fetched_at='2001-01-01'",
        "availability=NULL",
        "missing",
    ],
)
def test_stale_quote_is_not_ordered(beta, change):
    c, user, staff, _, body = beta
    with db.db_connection() as conn:
        query = "DELETE FROM items" if change == "missing" else "UPDATE items SET " + change
        conn.execute(query + " WHERE id='jacket'")
    _post(c, BASE, user, body, 409)
    assert c.get(QUEUE, headers=staff).json()["orders"] == []


def test_enabled_and_first_style_brands(beta, monkeypatch):
    c, user, _, other, _ = beta
    assert c.get("/api/brands?q=Stu", headers=other).json()["brands"] == ["Studio"]
    assert c.get("/api/brands").status_code == 401
    monkeypatch.setenv("QUENYA_BETA_TWO_STYLES", "1")
    assert c.get("/api/me", headers=user).json()["max_styles"] == 2
    monkeypatch.setenv("QUENYA_TEST_ORDERS", "0")
    assert c.get(BASE, headers=user).status_code == 503


def test_stock_refresh_prioritises_newer_record(beta):
    c, user, _, _, body = beta
    row = db.get_item("shoes")
    now = datetime.now(UTC)
    assert db.insert_items([dict(row, availability="SoldOut", fetched_at=now.isoformat())]) == 0
    db.insert_items([dict(row, fetched_at=(now - timedelta(days=1)).isoformat())])
    path = "/api/outfits/" + body["outfit_id"]
    assert c.get(path, headers=user).status_code == 409
    _post(c, BASE, user, body, 409)


def test_variant_probe_and_timeout(beta, monkeypatch):
    c, user, _, _, body = beta
    monkeypatch.setenv("QUENYA_STOCK_HOSTS", "shop.test")

    @contextmanager
    def page(method, url, **kwargs):
        assert not kwargs["follow_redirects"]
        if url.endswith("shoes"):
            raise httpx.ReadTimeout("Busy")
        yield httpx.Response(
            200,
            text="""<script>{"@type":"ProductGroup","hasVariant":[
          {"size":"M","offers":{"availability":"SoldOut"}},
          {"size":"L","offers":{"availability":"InStock","price":125,"priceCurrency":"GBP"}}
        ]}</script>""",
        )

    monkeypatch.setattr(inventory.httpx, "stream", page)
    _post(c, BASE, user, body, 409)
    item = inventory.refresh_listing(db.get_item("shoes"))
    assert not inventory.check_item(item, {})["size_confirmed"]
    jacket = inventory.refresh_listing(db.get_item("jacket"))
    assert inventory.check_item(jacket, {"sizes": {"tops": "L"}})["price_gbp"] == 125
    with pytest.raises(orders.HTTPException, match="sold out"):
        inventory.check_item(jacket, {"sizes": {"tops": "M"}})


@pytest.mark.parametrize("amount", [0.001, 1.005, "NaN", "infinity", -1])
def test_invalid_prices_cannot_be_silently_rounded(amount):
    with pytest.raises(orders.HTTPException, match="price"):
        inventory.pence(amount)


def test_ambiguous_listing_and_failed_refresh_never_confirm(beta, monkeypatch):
    c, user, _, _, body = beta
    monkeypatch.setenv("QUENYA_STOCK_HOSTS", "shop.test")
    jacket = db.get_item("jacket")
    for url in ("https://shop.test:bad/jacket", "https://[broken", "https://x@shop.test/jacket"):
        result = inventory.refresh_listing(dict(jacket, source_url=url))
        assert not inventory.check_item(result, {})["size_confirmed"]

    @contextmanager
    def page(*args, **kwargs):
        yield httpx.Response(
            200,
            text="""<script>{"@type":"Product","size":"M","color":"Red",
            "offers":{"price":120,"priceCurrency":"GBP","availability":"InStock"}}
            </script>""",
        )

    monkeypatch.setattr(inventory.httpx, "stream", page)
    blue = dict(jacket, raw_json={"colour": "Blue"})
    assert not inventory.check_item(inventory.refresh_listing(blue), {})["size_confirmed"]
    with db.db_connection() as conn:
        conn.execute("UPDATE items SET availability='Sold' WHERE id='jacket'")
    _post(c, BASE, user, body, 409)


def test_lowering_budget_blocks_stale_order(beta):
    c, user, staff, _, body = beta
    db.update_profile_brief("style", {"budget_gbp": 160})
    _post(c, BASE, user, body, 409)
    assert c.get(QUEUE, headers=staff).json()["orders"] == []


def test_feature_requires_review_and_only_shares_pieces(beta):
    c, user, staff, _, body = beta
    path = "/api/admin/liked-outfits"
    public = "/api/featured-outfits"
    oid = body["outfit_id"]
    route = path + "/" + oid
    assert c.get(public).json()["looks"] == []
    db.set_outfit_verdict(oid, "like", None)
    assert c.get(path, headers=user).status_code == 403
    look = c.get(path, headers=staff).json()["looks"][0]
    assert look["name"] is None and len(look["pieces"]) == 2
    decision = dict(selection=look["selection"], caption="Sunday papers")
    _post(c, route, user, decision, 403)
    _post(c, route, staff, decision)
    assert c.get(public).json()["looks"] == [dict(name="Sunday papers", pieces=look["pieces"])]
    _post(c, route, staff, dict(decision, caption=None))
    assert not c.get(public).json()["looks"]
    _post(c, route, staff, decision)
    db.update_outfit_pieces(oid, ["shoes"], 50)
    assert not c.get(public).json()["looks"]
    _post(c, route, staff, decision, 409)
    db.set_outfit_verdict(oid, "reject", None)
    assert not c.get(path, headers=staff).json()["looks"]


def test_private_history_and_model_preview(beta, monkeypatch):
    from app import jobs, look_preview

    client, tester, _, other, order = beta
    owner = db.get_profile("style")["owner_id"]
    key = order["outfit_id"]
    for payload in ({"count": 1}, {"_prefetch": {"claimed": False}}):
        job = jobs.enqueue("outfits", owner, "style", payload)
        jobs.complete(jobs.claim(job, "worker"), {"outfits": [{"id": key}]})
    path = "/api/outfits/history?board_id=style"
    assert client.get(path, headers=other).status_code == 404
    history = client.get(path, headers=tester).json()
    assert [look["id"] for look in history["outfits"]] == [key]
    url = f"/api/outfits/{key}/preview?board_id=style"
    ids = ["jacket", "shoes"]
    monkeypatch.delenv("QUENYA_LOOK_API_KEY", raising=False)
    assert client.post(url, headers=tester, json=ids).status_code == 409
    monkeypatch.setenv("QUENYA_LOOK_API_KEY", "fixture")
    assert client.post(url, headers=other, json=ids).status_code == 404
    assert client.post(url, headers=tester, json=["jacket"]).status_code == 409
    assert not look_preview.available([{"source": "vinted", "image_url": "https://shop.test/x"}])

    def render(target, *, headers, timeout, json):
        assert target == "https://api.openai.com/v1/images/edits"
        assert json["images"] == [{"image_url": f"https://shop.test/{k}.jpg"} for k in ids]
        return httpx.Response(200, request=httpx.Request("POST", target),
                              json={"data": [{"b64_json": "/9j/"}]})

    monkeypatch.setattr(look_preview.httpx, "post", render)
    for _ in range(5):
        result = client.post(url, headers=tester, json=ids)
        assert result.status_code == 200
        assert result.headers["content-type"] == "image/jpeg"
    # Reopening the same Look never contacts the provider or spends another slot.
    monkeypatch.setattr(look_preview.httpx, "post", lambda *_a, **_kw: pytest.fail("cache miss"))
    assert client.post(url, headers=tester, json=ids).status_code == 200
    assert client.get("/api/allowances", headers=tester).json()["previews"]["remaining"] == 0


    with db.db_connection() as connection:
        connection.execute("DELETE FROM items WHERE id='jacket'")
    history = client.get(path, headers=tester).json()
    assert history["outfits"] == []


def test_two_devices_must_review_an_explicit_repeat(beta):
    client, tester, _, _, body = beta
    quote = {"outfit_id": body["outfit_id"], "board_id": body["board_id"]}
    assert _post(client, "/api/checkout", tester, quote)["existing_order"] is None
    requests = [body, dict(body, confirmation_id=str(uuid.uuid4()))]
    with ThreadPoolExecutor(2) as pool:
        responses = list(
            pool.map(
                lambda data: client.post(BASE, headers=tester, json=data),
                requests,
            )
        )
    assert sorted(r.status_code for r in responses) == [200, 409]
    receipt = next(r.json() for r in responses if r.status_code == 200)
    assert client.get(BASE, headers=tester).json()["orders"] == [receipt]

    with db.db_connection() as conn:
        conn.execute("UPDATE items SET price_gbp=119 WHERE id='jacket'")
    historical = _post(client, "/api/checkout", tester, quote)
    assert historical["existing_order"] == receipt and historical["total_gbp"] == 170
    revised = _post(client, "/api/checkout", tester, dict(quote, repeat_of=receipt["id"]))
    assert revised["existing_order"] == receipt and revised["total_gbp"] == 169
    repeat = dict(body, confirmation_id=str(uuid.uuid4()), repeat_of=receipt["id"])
    _post(client, BASE, tester, repeat, 409)
    repeat["lines"][0]["price_pence"] = 11900
    second = _post(client, BASE, tester, repeat)
    assert second["id"] != receipt["id"] and second["total_pence"] == 16900
    assert _post(client, BASE, tester, repeat) == second
    _post(client, BASE, tester, dict(repeat, confirmation_id=str(uuid.uuid4())), 409)
    assert _post(client, "/api/checkout", tester, quote)["existing_order"] == second


def test_existing_receipt_survives_stock_loss_but_new_repeat_does_not(beta):
    client, tester, _, _, body = beta
    quote = {"outfit_id": body["outfit_id"], "board_id": body["board_id"]}
    receipt = _post(client, BASE, tester, body)
    with db.db_connection() as conn:
        conn.execute("UPDATE items SET availability='SoldOut' WHERE id='jacket'")

    historical = _post(client, "/api/checkout", tester, quote)
    assert historical["existing_order"] == receipt

    separate = client.post(
        "/api/checkout",
        headers=tester,
        json=dict(quote, repeat_of=receipt["id"]),
    )
    assert separate.status_code == 409


def test_offer_details_and_receipt_after_acceptance(beta):
    c, tester, staff, _, body = beta
    order = _post(c, BASE, tester, body)
    path = "/" + order["id"] + "/actions"
    _post(c, QUEUE + path, staff, dict(action="unavailable", version=1, line_id="shoes"))
    offer = dict(title="Derbies", size="9", price_pence=4500, source="Studio", condition="New",
                 source_url="https://shop.test/derbies", image_url="https://shop.test/photo.jpg")
    action = dict(action="offer", version=2, line_id="shoes", replacement=offer)
    _post(c, QUEUE + path, staff, dict(action, replacement=dict(offer, image_url="file:///a")), 422)
    assert _post(c, QUEUE + path, staff, action)["lines"][1]["replacement"] == offer
    updated = _post(c, BASE + path, tester, dict(action="accept", version=3, line_id="shoes"))
    assert updated["lines"][1]["source"] == "Studio"
    assert updated["history"][-1]["message"] == "Accepted Derbies in place of shoes"
