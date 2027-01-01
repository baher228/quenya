"""Loopback-only SwiftUI fixtures. Run with python3 scripts/ui_demo.py."""
import json
import os
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

marketing = Path(__file__).resolve().parents[2] / "marketing"
catalog = json.loads((marketing / "src/pieces.json").read_text())
images = {}
items = []
for group in catalog.values():
    for piece in group["items"]:
        path = piece["src"]
        images[path] = marketing / "public" / path.lstrip("/")
        url = "http://127.0.0.1:8765" + path
        items.append(dict(id=path.split("/")[-1].split(".")[0], title=piece["title"],
                          brand=piece["brand"], price_gbp=piece["price"], size="M", size_confirmed=True,
                          image=url, source=piece["shop"], source_url=url,
                          condition=piece["condition"],
                          tags=dict(category=piece["category"], one_line=piece["title"])))

images["/demo-jacket.png"] = Path(__file__).with_name("demo-jacket.png")
hero_url = "http://127.0.0.1:8765/demo-jacket.png"
items.insert(0, dict(id="demo-jacket", title="Navy chore jacket", brand="Universal Works",
                     price_gbp=68, size="M", size_confirmed=True, condition="Very good", source="Secondhand",
                     source_url=hero_url, image=hero_url))
look = []
for key, title, slot in [
    ("gorp-92", "Braze jacket", "outerwear"),
    ("graphic-142", "Stock T-shirt", "top"),
    ("techno-55", "Low trainers", "shoes"),
    ("quiet-8", "Cedar trousers", "bottom"),
]:
    product = next(i for i in items if i["id"] == key)
    look.append(dict(product, title=title, size_confirmed=False, size={"bottom":"32", "shoes":"9"}.get(slot, "M"), tags=dict(product.get("tags", {}), slot=slot)))

user = dict(id="local-editorial", name="Demo", role="tester", max_styles=8, style_count=2)
boards = []
taste = dict(version=2, profile=dict(
    summary="Relaxed tailoring, washed denim and soft layers for London.",
    likes={"relaxed fit": 0.9, "cotton": 0.7}, avoids={"large logos": -0.8},
    rules=["Keep the silhouette loose."], palette=["cream", "tan", "olive", "brown", "black"],
    price_ceiling_gbp=750, condition_preference="both", changes=["More texture."]))
route = dict(id="photo", routed="new", label="Weekend", context="Casual",
             confidence=0.8, reason="Relaxed shapes and warm tones.")


def add_board(label, brief):
    board = dict(id=str(len(boards)+1), label=label, brief=brief, context="Everyday",
                 version=2, counts=dict(swipes=12, outfits=0, uploads=1), active=False)
    boards.append(board)
    return board


def activate(board):
    for other in boards:
        other["active"] = other is board
    return board


activate(add_board("London", dict(text=catalog["quiet"]["brief"], budget_gbp=750, preferred_brands=["Universal Works"])))
add_board("Outdoors", dict(text=catalog["gorp"]["brief"]))
outfits = {}
jobs = {}
orders = {}
items[3]["size_confirmed"] = False


def previous_order(outfit):
    ids = {p["id"] for p in outfit["pieces"]}
    return next((receipt for receipt in reversed(orders.values())
                 if receipt["outfit_id"] == outfit["id"]
                 and {line["item_id"] for line in receipt["lines"]} == ids), None)


def test_order(body):
    key = body["confirmation_id"]
    if key not in orders:
        outfit = outfits[body["outfit_id"]]
        previous = previous_order(outfit)
        if previous and previous["id"] != body.get("repeat_of"):
            return previous
        if not all(i.get("size_confirmed") for i in outfit["pieces"]):
            raise ValueError("Size not confirmed")
        now = datetime.now(timezone.utc).isoformat()
        lines = [dict(item_id=item["id"], title=item["title"], size=item["size"],
                      source=item["source"], status="pending",
                      price_pence=round(item["price_gbp"] * 100))
                 for item in outfit["pieces"]]
        orders[key] = dict(outfit_id=outfit["id"], id="DEMO-" + str(len(orders)+1), version=1, simulated=True,
                           created_at=now, lines=lines, total_pence=sum(i["price_pence"] for i in lines),
                           history=[dict(at=now, message="Test order confirmed.")])
    return orders[key]


fit = dict(name="Alex", height=181, chest=96, hips=99, inseam=81, tops="M", waist="32", shoes="9")
portraits = {}
keeps = ["gorp-92", "quiet-12", "techno-55", "quiet-8", "techno-61", "graphic-142",
         "gorp-98", "quiet-13", "techno-51", "graphic-126", "gorp-90", "quiet-19"]
owned = set(keeps[2:6])


def demo_looks(brief, locked, excluded):
    """Try the editorial sets first, then lighter sets within the same brief."""
    products = {i["id"]: i for i in items + look}
    tops = ["graphic-142", "graphic-141", "techno-48", "people-113", "people-121"]
    jackets = ["gorp-92", "gorp-105", "demo-jacket", None]
    if brief.get("outerwear") == "none":
        jackets = [None]
    elif brief.get("outerwear") == "required":
        jackets.remove(None)
    # The fixture only has one pair each of trousers and trainers.
    replaceable = set(tops + jackets)
    for jacket in jackets:
        for top in tops:
            slots = [("outerwear", jacket), ("top", top),
                     ("shoes", "techno-55" if brief.get("include_shoes", True) else None),
                     ("bottom", "quiet-8")]
            ids = {key for _, key in slots if key}
            if not locked <= ids or ids & excluded & replaceable:
                continue
            pieces = [dict(products[key], tags=dict(products[key].get("tags", {}), slot=slot))
                      for slot, key in slots if key]
            if round(sum(i["price_gbp"] for i in pieces), 2) <= brief.get("budget_gbp", 300):
                yield pieces


def response(path, query, body):
    if path == "/api/account/saved-piece":
        key = body["item_id"]
        if body.get("restore_pass_from"):
            if key not in keeps:
                keeps.insert(0, key)
        elif key in keeps:
            keeps.remove(key)
        return dict(ok=True)
    if path == "/api/account/wardrobe":
        if body:
            (owned.add if body["owned"] else owned.discard)(body["item_id"])
            return dict(ok=True)
        section = query["section"][0]
        pieces = {i["id"]: i for i in items}
        return dict(items=[] if section == "outfits" else
                    [pieces[i] for i in (keeps if section == "saved" else sorted(owned))],
                    outfits=[o for o in outfits.values() if o.get("bookmarked", o.get("verdict") == "like")]
                    if section == "outfits" else [], owned_ids=list(owned), next_offset=None)
    if path == "/api/account/fit":
        if body:
            fit.update(body)
            return fit
        return dict(details=fit, photos=list(portraits), connected=True)
    board_id = body.get("board_id") or query.get("board_id", [None])[0]
    board = next(b for b in boards if (b["id"] == board_id if board_id else b["active"]))
    if path == "/api/allowances":
        now = datetime.now(ZoneInfo("Europe/London"))
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        def quota(limit, days):
            return dict(remaining=limit, limit=limit, resets_at=(midnight + timedelta(days=days)).isoformat())
        return dict(swipes=quota(40, 1), outfits=quota(3, 7-now.weekday()), previews=quota(1, 7-now.weekday()))
    if path == "/api/brands":
        term = query.get("q", [""])[0].casefold()
        return dict(brands=sorted({i["brand"] for i in items if term in i["brand"].casefold()})[:8])
    if path == "/api/test-orders":
        if body:
            return test_order(body)
        return dict(orders=list(reversed(orders.values())))
    if path == "/api/me":
        return user
    if path == "/api/boards":
        return boards
    if path.startswith("/api/boards/"):
        board = next(b for b in boards if b["id"] == path.split("/")[3])
        if path.endswith("/activate"):
            activate(board)
        elif "label" in body:
            board["label"] = body["label"]
        if not path.endswith("/brief"):
            return dict(board=board)
    if path == "/api/profile" or path.endswith("/brief"):
        if body.get("new_board"):
            board = activate(add_board(body["brief"].get("text", "").strip()[:32] or "New style", body["brief"]))
        board["brief"] = body["brief"]
        return dict(board=board, brief=board["brief"], profile_id=board["id"], taste=taste, version=2)
    if path == "/api/taste":
        taste["profile"]["price_ceiling_gbp"] = board["brief"].get("budget_gbp", 300)
        return dict(current=taste, history=[dict(taste, created_at="2026-01-01T12:00:00Z")],
                    counts=board["counts"])
    if path == "/api/taste/update":
        return taste
    if path == "/api/core":
        return dict(rules=[], likes={}, avoids={}, palette=["navy"], sizes={"tops":"M"})
    if path == "/api/model/stats":
        return []
    if path == "/api/deck":
        brands = board["brief"].get("preferred_brands", [])
        budget = board["brief"].get("budget_gbp", 300)
        eligible = [i for i in items if i["id"] not in query.get("exclude_ids", []) and i["price_gbp"] <= budget]
        return sorted(eligible, key=lambda i: i["brand"] not in brands)[:20]
    if path == "/api/swipe":
        if body["liked"] and body["item_id"] not in keeps:
            keeps.insert(0, body["item_id"])
        board["counts"]["swipes"] += 1
        return dict(swipes_since_update=board["counts"]["swipes"] % 10, update_due=False)
    if path == "/api/search":
        term = query["q"][0].lower()
        return [i for i in items if term in (i["title"]+" "+i["brand"]).lower()]
    if path == "/api/search/live":
        return items[:8]
    if path == "/api/outfits/history":
        return dict(outfits=[o for o in reversed(outfits.values())
                             if o["board_id"] == query["board_id"][0]], next_offset=None)
    if path == "/api/outfits/jobs":
        job = str(len(jobs)+1)
        results = []
        choices = list(demo_looks(board["brief"], set(body.get("locked_ids", [])),
                                  set(body.get("exclude_ids", []))))
        titles = ["Sunday walk", "Soft layers", "Late lunch"]
        prior = sum(o["board_id"] == board["id"] for o in outfits.values())
        for offset in range(min(body["count"], len(choices), len(titles))):
            index = (prior + offset) % min(len(choices), len(titles))
            title = titles[index]
            pieces = [dict(p, size_confirmed=(index != 1 or p["tags"]["slot"] != "top"))
                      for p in choices[index]]
            if os.getenv("QUENYA_DEMO_UNCONFIRMED") == "1":
                for piece in pieces:
                    piece["size_confirmed"] = piece["tags"]["slot"] != "top"
            outfit = dict(id=job+"-"+str(index), title=title, board_id=board["id"], mood="Relaxed",
                          why="Soft textures balance clean lines.", pieces=pieces,
                          total_gbp=sum(i["price_gbp"] for i in pieces))
            outfits[outfit["id"]] = outfit
            results.append(outfit)
        jobs[job] = results
        return dict(job_id=job)
    if path.startswith("/api/outfits/jobs/"):
        return dict(status="done", result=dict(outfits=jobs[path.split("/")[-1]]))
    if path.startswith("/api/outfits/"):
        outfit = outfits[path.split("/")[3]]
        if path == "/api/outfits/" + outfit["id"]:
            return outfit
        if path.endswith("/bookmark"):
            if outfit["board_id"] != board["id"]:
                raise KeyError("board")
            outfit["bookmarked"] = query["saved"][0] == "true"
            return dict(bookmarked=outfit["bookmarked"])
        if path.endswith("/swap"):
            old = next(i for i in outfit["pieces"] if i["id"] == body["item_id"])
            slot = old["tags"]["slot"]
            candidates = {"outerwear": ["gorp-105", "quiet-16"], "knitwear": ["techno-61"],
                          "top": ["graphic-141", "techno-48"], "bottom": [], "shoes": []}
            remaining = board["brief"].get("budget_gbp", 300) - outfit["total_gbp"] + old["price_gbp"]
            possible = next((i for i in items if i["id"] in candidates.get(slot, ())
                             and i["id"] != old["id"] and i["id"] not in body.get("exclude_ids", [])
                             and i["price_gbp"] <= remaining + 0.001), None)
            if not possible:
                raise LookupError("No more samples for this slot within the current budget.")
            replacement = dict(possible, tags={"slot": slot}, size_confirmed=True)
            outfit["pieces"] = [replacement if i["id"] == body["item_id"] else i
                                for i in outfit["pieces"]]
            outfit["total_gbp"] = sum(i["price_gbp"] for i in outfit["pieces"])
        else:
            if body["verdict"] == "like":
                outfit["bookmarked"] = True
            outfit["verdict"] = body["verdict"]
            outfit["reason"] = body.get("reason")
        return dict(outfit=outfit)
    if path == "/api/checkout":
        outfit = outfits[body["outfit_id"]]
        return dict(order_ref="DEMO", existing_order=previous_order(outfit), simulated=True, lines=[dict(i, item_id=i["id"]) for i in outfit["pieces"]], total_gbp=outfit["total_gbp"])
    if path == "/api/uploads":
        return dict(upload_id="demo", pending=True, route=route,
                    read=dict(one_line="Soft layers", aesthetics=["casual"], palette=["cream"]))
    if path.endswith(("/assign", "/correct")):
        if body.get("label"):
            board = add_board(body["label"], dict(text="Soft layers"))
        elif body.get("board_id"):
            board = next(b for b in boards if b["id"] == body["board_id"])
        return dict(board=activate(board), route=route, taste=taste)
    if path == "/api/account/listing-suggestions":
        return dict(ok=True)
    if path.endswith("/correct-tags"):
        return dict(request_id="demo")
    if path in ("/api/auth/logout", "/api/account/delete", "/api/reset"):
        return dict(ok=True)
    raise KeyError(path)


class Handler(BaseHTTPRequestHandler):
    def handle_request(self):
        url = urlsplit(self.path)
        length = int(self.headers.get("Content-Length", 0))
        data = self.rfile.read(length)
        try:
            body = json.loads(data) if self.headers.get_content_type() == "application/json" and data else {}
            if url.path in images:
                return self.reply(200, images[url.path].read_bytes(), "image/png" if url.path.endswith(".png") else "image/webp")
            if url.path == "/api/auth/options":
                return self.reply(200, b'{"domain":"demo.invalid","client_id":"demo","open_signup":true}')
            if url.path == "/api/auth/invite":
                if body.get("token") != "demo":
                    return self.reply(403, b'{"detail":"Use demo for local previews."}')
                result = dict(token="local-demo", user=user)
            elif self.headers.get("Authorization") != "Bearer local-demo":
                return self.reply(401, b'{"detail":"Use the demo invite."}')
            elif url.path.startswith("/api/account/photos/"):
                slot = url.path.split("/")[-1]
                if self.command == "GET":
                    return self.reply(200, portraits[slot], "image/jpeg")
                if self.command == "PUT":
                    portraits[slot] = data
                else:
                    portraits.pop(slot, None)
                result = dict(ok=True)
            else:
                result = response(url.path, parse_qs(url.query), body)
            self.reply(200, json.dumps(result).encode())
        except (KeyError, ValueError, StopIteration, FileNotFoundError):
            self.reply(404, b'{"detail":"Missing demo fixture."}')

        except LookupError as exc:
            self.reply(409, json.dumps({"detail": str(exc)}).encode())

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = handle_request

    def reply(self, status, data, mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
