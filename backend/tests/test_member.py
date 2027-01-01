import io
import uuid

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import accounts, db, main, member


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "members.db")
    monkeypatch.delenv("QUENYA_OPEN_SIGNUP", raising=False)
    monkeypatch.delenv("QUENYA_COGNITO_DOMAIN", raising=False)
    db.init_db()
    return TestClient(main.app)


def session():
    user, invite = accounts.create_user("Member")
    return user, {"Authorization": "Bearer " + accounts.redeem_invite(invite)}


def test_fit_and_photos_are_private(client):
    user, a = session()
    _, b = session()
    path = "/api/account/fit"
    assert client.get(path).status_code == 401
    assert client.get(path, headers=a).json()["profile_saved"] is False
    assert client.put(path, headers=a, json={"height": 300}).status_code == 422
    assert client.put(path, headers=a, json={"height": 181, "tops": "M"}).is_success
    assert client.get(path, headers=a).json()["profile_saved"] is True
    assert client.get(path, headers=b).json()["profile_saved"] is False
    assert client.get(path, headers=b).json()["details"]["height"] is None
    assert client.get(path, headers=a).json()["details"]["height"] == 181
    url = "/api/account/photos/front"
    jpeg = {**a, "Content-Type": "image/jpeg"}
    assert client.put(url, headers=jpeg, content=b"broken").status_code == 422
    assert client.put(url, headers=jpeg, content=b"x" * (member.MAX_BYTES + 1)).status_code == 413
    buf = io.BytesIO()
    Image.new("RGB", (200, 200)).save(buf, "JPEG", exif=b"Exif\0\0secret")
    assert client.put(url, headers=jpeg, content=buf.getvalue()).is_success
    assert client.get(url, headers=b).status_code == 404
    assert client.delete(url, headers=b).is_success
    result = client.get(url, headers=a)
    assert result.is_success and b"secret" not in result.content
    assert "no-store" in result.headers["cache-control"]
    assert client.delete(url, headers=a).is_success
    assert client.get(url, headers=a).status_code == 404
    accounts.revoke_user(user["id"])
    with db.db_connection() as conn:
        assert conn.execute("SELECT * FROM member_fit").fetchone() is None


def test_registration_policy_and_linking(client, monkeypatch):
    payload = {"code": "once", "verifier": "v" * 43}
    exchange = "/api/auth/exchange"
    assert client.post(exchange, json=payload).status_code == 503
    cfg = {"pool": "test", "open_signup": False}
    subject = str(uuid.uuid4())
    monkeypatch.setattr(member, "identity", lambda *_: (cfg, subject))
    assert client.post(exchange, json=payload).status_code == 403
    a, headers = session()
    assert client.post("/api/account/connect", headers=headers, json=payload).is_success
    conflict = client.post("/api/account/connect", headers=session()[1], json=payload)
    assert conflict.status_code == 409
    assert client.post(exchange, json=payload).json()["user"]["id"] == a["id"]
    accounts.revoke_user(a["id"])
    cfg["open_signup"] = True
    assert client.post(exchange, json=payload).status_code == 403
    subject = str(uuid.uuid4())
    login = {**payload, "sign_in_only": True}
    assert client.post(exchange, json=login).status_code == 403
    new = client.post(exchange, json=payload).json()
    assert client.post(exchange, json=login).json()["user"]["id"] == new["user"]["id"]
    assert new["user"]["role"] == "tester"
    assert accounts.user_for_session(new["token"])["id"] == new["user"]["id"]
    assert client.post(exchange, json=payload).json()["user"] == new["user"]


def test_exchange_and_delete_with_mocked_providers(client, monkeypatch):
    from urllib.parse import parse_qs

    import boto3
    import httpx

    domain = "quenya.auth.eu-west-2.amazoncognito.com"
    for key, value in {"DOMAIN": domain, "CLIENT_ID": "app", "POOL_ID": "eu-west-2_Test",
                       "CLIENT_SECRET": "never-expose"}.items():
        monkeypatch.setenv("QUENYA_COGNITO_" + key, value)
    monkeypatch.setenv("QUENYA_OPEN_SIGNUP", "1")
    assert "never-expose" not in client.get("/api/auth/options").text
    sub = str(uuid.uuid4())
    payload = {"code": "once", "verifier": "x" * 43}

    def provider(request):
        assert request.url.host == domain
        if request.url.path == "/oauth2/token":
            assert request.headers["Authorization"].startswith("Basic ")
            data = parse_qs(request.content.decode())
            assert data["code_verifier"] == [payload["verifier"]]
            assert data["redirect_uri"] == [member.CALLBACK]
            if data["code"] != ["once"]:
                return httpx.Response(400)
            return httpx.Response(200, json={"access_token": "secret"})
        assert request.url.path == "/oauth2/userInfo"
        assert request.headers["Authorization"] == "Bearer secret"
        return httpx.Response(200, json={"sub": sub})

    original = httpx.Client
    transport = httpx.MockTransport(provider)
    monkeypatch.setattr(httpx, "Client", lambda **kw: original(transport=transport, **kw))
    path = "/api/auth/exchange"
    assert client.post(path, json={**payload, "code": "expired"}).status_code == 400
    result = client.post(path, json=payload).json()
    headers = {"Authorization": "Bearer " + result["token"]}
    assert client.get("/api/me", headers=headers).json()["id"] == result["user"]["id"]

    class Pool:
        deleted = False

        def list_users(self, UserPoolId, Filter):
            assert Filter == f'sub = "{sub}"'
            return {"Users": [{"Username": "Google_member"}]}

        def admin_delete_user(self, UserPoolId, Username):
            assert Username == "Google_member"
            self.deleted = True

    pool = Pool()
    monkeypatch.setattr(boto3, "client", lambda *args, **kwargs: pool)
    assert client.post("/api/account/delete", headers=headers).is_success
    assert pool.deleted
    assert client.get("/api/me", headers=headers).status_code == 401
    with db.db_connection() as conn:
        assert conn.execute("SELECT * FROM member_identities").fetchone() is None


def test_account_delete_completes_when_cognito_lookup_is_empty(client, monkeypatch):
    import boto3

    user, headers = session()
    subject = str(uuid.uuid4())
    with db.db_connection() as conn:
        conn.execute(
            "INSERT INTO member_identities (owner_id,pool,subject) VALUES (?,?,?)",
            (user["id"], "eu-west-2_Test", subject),
        )

    class Pool:
        def list_users(self, UserPoolId, Filter):
            assert UserPoolId == "eu-west-2_Test"
            assert Filter == f'sub = "{subject}"'
            return {"Users": []}

        def admin_delete_user(self, **_kwargs):
            raise AssertionError("No Cognito user was available to delete")

    monkeypatch.setattr(boto3, "client", lambda *args, **kwargs: Pool())
    response = client.post("/api/account/delete", headers=headers)

    assert response.status_code == 200
    assert client.get("/api/me", headers=headers).status_code == 401
    with db.db_connection() as conn:
        assert conn.execute(
            "SELECT 1 FROM member_identities WHERE owner_id=?", (user["id"],)
        ).fetchone() is None


def test_connect_retires_invite_and_parallel_sessions(client, monkeypatch):
    _, invite = accounts.create_user("Invited")
    old = accounts.redeem_invite(invite)
    current = accounts.redeem_invite(invite)
    subject = str(uuid.uuid4())
    monkeypatch.setattr(member, "identity", lambda *_: ({"pool": "test"}, subject))
    response = client.post("/api/account/connect", headers={"Authorization": "Bearer " + current},
                           json={"code": "once", "verifier": "v" * 43})
    assert response.is_success
    assert accounts.user_for_session(current)
    assert not accounts.user_for_session(old)
    with pytest.raises(ValueError):
        accounts.redeem_invite(invite)


def test_member_requests_excluded_from_sentry():
    from app.observability import before_send

    for path in ("/api/auth/exchange", "/api/account/fit", "/api/account/photos/front"):
        event = {"request": {"url": "https://example.org" + path, "data": "sensitive"}}
        assert before_send(event, {}) is None


def test_wardrobe_is_private_and_keeps_ownership_separate(client):
    user, a = session()
    _, b = session()
    url = "/api/account/wardrobe"
    assert client.get(url + "?section=saved").status_code == 401
    with db.db_connection() as conn:
        for profile in ("one", "two"):
            conn.execute("INSERT INTO profiles (id,brief_json,created_at,owner_id) "
                         "VALUES (?, '{}', ?, ?)", (profile, db.now_iso(), user["id"]))
        for item in ("kept", "passed", "orphan"):
            conn.execute("INSERT INTO items (id,source,source_url,title,image_url,fetched_at) "
                         "VALUES (?, 'retail', ?, 'Jacket', '', ?)", (item, item, db.now_iso()))
        conn.execute(
            "INSERT INTO wardrobe_owned (owner_id,item_id,created_at) VALUES (?,?,?)",
            (user["id"], "orphan", db.now_iso()),
        )
        db.write_swipe(conn, "one", "kept", True)
        db.write_swipe(conn, "two", "kept", True)
        db.write_swipe(conn, "two", "passed", False)
        for verdict in ("like", "reject"):
            conn.execute(
                """INSERT INTO outfits (id,profile_id,taste_version,title,mood,piece_ids_json,
                   why,total_gbp,verdict,created_at) VALUES (?, 'one', 1, 'Sunday', 'Easy',
                   '["kept"]', 'Relaxed', 45, ?, ?)""", (verdict, verdict, db.now_iso())
            )

    def fetch(section, headers=a):
        return client.get(url, params={"section": section}, headers=headers).json()

    assert [i["id"] for i in fetch("saved")["items"]] == ["kept"]
    db.delete_items(["orphan"])
    assert not fetch("owned")["items"]
    assert fetch("owned")["owned_ids"] == ["orphan"]
    assert client.put(
        url, headers=a, json={"item_id": "orphan", "owned": False}
    ).is_success
    assert not fetch("owned")["owned_ids"]
    assert [o["id"] for o in fetch("outfits")["outfits"]] == ["like"]
    # A legacy like survives feedback. Explicit unsave never erases feedback.
    db.update_outfit_verdict("like", "reject", "Too generic")
    assert fetch("outfits")["outfits"][0]["bookmarked"] is True
    bookmark = "/api/outfits/like/bookmark?board_id=one&saved="
    assert client.put(bookmark + "false", headers=b).status_code in (403, 404)
    for saved in (False, False, True):
        result = client.put(bookmark + str(saved).lower(), headers=a)
        assert result.json() == {"bookmarked": saved}
        assert bool(fetch("outfits")["outfits"]) == saved
        assert db.get_outfit("like")["reason"] == "Too generic"
    payload = {"item_id": "kept", "owned": True}
    assert client.put(url, headers=b, json=payload).status_code == 404
    for _ in range(2):
        assert client.put(url, headers=a, json=payload).is_success
    assert fetch("saved")["owned_ids"] == ["kept"]
    assert [i["id"] for i in fetch("owned")["items"]] == ["kept"]
    assert not fetch("saved", b)["items"]
    assert not fetch("owned", b)["items"]
    assert not fetch("outfits", b)["outfits"]
    url_saved = "/api/account/saved-piece"
    restore = {"item_id": "passed", "restore_pass_from": "two"}
    assert client.put(url_saved, headers=b, json=restore).status_code == 404
    assert client.put(url_saved, headers=a, json=restore).is_success
    assert client.put(url_saved, headers=a, json={"item_id": "kept"}).is_success
    assert [i["id"] for i in fetch("saved")["items"]] == ["passed"]
    assert [i["id"] for i in fetch("owned")["items"]] == ["kept"]
    assert client.put(url, headers=a, json={**payload, "owned": False}).is_success
    assert not fetch("owned")["items"]
    assert fetch("saved")["items"]


def test_listing_suggestions_are_moderated(client):
    owner, tester = session()
    _, invite = accounts.create_user("Reviewer", "admin")
    admin = {"Authorization": "Bearer " + accounts.redeem_invite(invite)}
    with db.db_connection() as conn:
        conn.execute(
            "INSERT INTO items (id,source,source_url,title,image_url,fetched_at) "
            "VALUES ('j', 'retail', 'https://example.org/j', 'Jacket', '', ?)",
            (db.now_iso(),),
        )
    inbox = "/api/admin/listing-suggestions"
    submit = "/api/account/listing-suggestions"
    assert client.get(inbox, headers=tester).status_code == 403
    assert (
        client.post(
            "/api/items/j/correct-tags",
            headers=tester,
            json={"note": "Blue"},
        ).status_code
        == 403
    )
    assert client.post(submit, headers=tester, json={"item_id":"j","note":" "}).status_code == 422
    for note in ["Navy", "Indigo"]:
        assert client.post(submit, headers=tester, json={"item_id":"j","note":note}).is_success
        row, = client.get(inbox, headers=admin).json()
        assert row["note"] == note and "owner_id" not in row
        assert db.get_item("j")["tags_json"] is None
        if note == "Navy":
            old_id = row["id"]
    assert client.post(f"{inbox}/{old_id}/close", headers=admin).is_success
    assert client.get(inbox, headers=admin).json() == [row]
    close = f"{inbox}/{row['id']}/close"
    assert client.post(close, headers=tester).status_code == 403
    assert client.post(close, headers=admin).is_success
    assert client.get(inbox, headers=admin).json() == []
