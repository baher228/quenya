from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import allowances, db, jobs, main, phase2_api
from tests.test_jobs import _user_and_profile


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "usage.db")
    monkeypatch.setenv("QUENYA_JOB_RUNNER", "worker")
    monkeypatch.setenv("QUENYA_BETA_LIMITS", "1")
    monkeypatch.setattr(db, "_maybe_embed_brief", lambda *_: None)
    db.init_db()


def test_london_reset_on_clock_change():
    sunday = datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
    assert allowances.window("outfits", sunday) == ("2026-03-23", "2026-03-29T23:00:00+00:00")
    assert allowances.window("swipes", sunday)[1] == "2026-03-29T23:00:00+00:00"
    assert allowances.window("previews", sunday.replace(hour=23))[0] == "2026-03-30"


def test_atomic_build_and_job_recovery():
    def try_build(i):
        try:
            return allowances.build("a", str(i), {}, str(i))[0]
        except HTTPException as error:
            assert error.status_code == 429

    with ThreadPoolExecutor(6) as pool:
        ids = list(filter(None, pool.map(try_build, range(6))))
    assert len(ids) == 3
    assert allowances.status("b")["outfits"]["remaining"] == 3
    jobs.fail(ids[0], 502, "bad")
    jobs.complete(ids[1], {"outfits": []})
    jobs.complete(ids[2], {"outfits": [{"id": "good"}]})
    assert allowances.status("a")["outfits"]["remaining"] == 2


def test_preview_cache_and_failure():
    with pytest.raises(ValueError):
        allowances.preview("a", ["x"], lambda: int("invalid"))
    assert allowances.preview("a", ["x", "y"], lambda: b"first") == b"first"
    assert allowances.preview("a", ["y", "x"], lambda: b"second") == b"first"
    with pytest.raises(HTTPException) as error:
        allowances.preview("a", ["z"], lambda: b"other")
    assert error.value.status_code == 429


def test_shared_quota_api(monkeypatch):
    owner, token = _user_and_profile("Beta")
    client = TestClient(main.app, headers={"Authorization": f"Bearer {token}"})
    assert client.get("/api/allowances").json()["swipes"]["remaining"] == 40
    assert phase2_api._schedule_outfit_prefetch({}) is None
    route = "/api/outfits/jobs"
    assert client.post(route, json={"count": 2}).status_code == 422
    payload = {"action_id": "one"}
    first = client.post(route, json=payload).json()
    assert first["job_id"] == client.post(route, json=payload).json()["job_id"]
    for _ in range(2):
        assert client.post(route, json={}).status_code == 202
    for endpoint in [route, "/api/outfits"]:
        response = client.post(endpoint, json={})
        assert response.status_code == 429
        assert response.json()["detail"]["kind"] == "outfits"


def test_summary_counts_completions_not_reservations():
    user, token = _user_and_profile("Quota")
    owner = user["id"]
    client = TestClient(main.app, headers={"Authorization": f"Bearer {token}"})
    assert client.get("/api/admin/allowances").status_code == 403
    job, _ = allowances.build(owner, "a", {}, "test")
    assert allowances.summary()["outfits"]["used"] == 0
    jobs.complete(job, {"outfits": [{"id": "look"}]})
    assert allowances.summary()["outfits"]["used"] == 1
    allowances.preview(owner, ["x"], lambda: b"data")
    assert allowances.summary()["previews"]["at_limit"] == 1


def test_undelivered_outfit_releases_its_weekly_slot(monkeypatch):
    user, token = _user_and_profile("Undelivered outfit")
    owner = user["id"]
    job_id, _ = allowances.build(owner, "board", {}, "undelivered")
    jobs.complete(job_id, {"outfits": [{"id": "stale-outfit"}]})

    def unavailable(_outfit_id):
        raise HTTPException(409, "A piece disappeared.")

    monkeypatch.setattr(phase2_api, "_refresh_look", unavailable)
    client = TestClient(
        main.app, headers={"Authorization": f"Bearer {token}"}
    )
    response = client.get(f"/api/outfits/jobs/{job_id}")

    assert response.status_code == 409
    assert allowances.status(owner)["outfits"]["remaining"] == 3
    assert client.get(f"/api/outfits/jobs/{job_id}").status_code == 409
    assert allowances.status(owner)["outfits"]["remaining"] == 3


def test_unconsumed_outfit_rejections_returns_recent_pending_reasons():
    user, _token = _user_and_profile("Outfit feedback")
    profile_id = f"profile-{user['id']}"

    def save(title, reason):
        outfit_id = db.save_outfit(
            profile_id,
            1,
            {"title": title, "mood": "Everyday", "why": "A test outfit"},
            [],
            0,
            None,
        )
        db.update_outfit_verdict(outfit_id, "reject", reason)
        return outfit_id

    consumed_id = save("Consumed", "Too formal")
    older_pending_id = save("Older pending", "Too plain")
    newest_id = save("Newest", "Too sporty")
    liked_id = save("Liked", "Not a rejection")
    db.update_outfit_verdict(liked_id, "like", None)

    with db.db_connection() as connection:
        connection.execute(
            "UPDATE outfits SET consumed_version=1, created_at=? WHERE id=?",
            ("2026-12-25T12:00:00+00:00", consumed_id),
        )
        connection.execute(
            "UPDATE outfits SET created_at=? WHERE id=?",
            ("2026-12-26T12:00:00+00:00", older_pending_id),
        )
        connection.execute(
            "UPDATE outfits SET created_at=? WHERE id=?",
            ("2026-12-27T12:00:00+00:00", newest_id),
        )

    assert db.unconsumed_outfit_rejections(profile_id) == [
        {"title": "Newest", "reason": "Too sporty"},
        {"title": "Older pending", "reason": "Too plain"},
    ]


def test_new_rejection_reopens_feedback_after_taste_consumed_saved_outfit():
    user, _token = _user_and_profile("Updated outfit feedback")
    profile_id = f"profile-{user['id']}"
    outfit_id = db.save_outfit(
        profile_id,
        1,
        {"title": "Saved look", "mood": "Everyday", "why": "A test outfit"},
        [],
        0,
        None,
    )
    db.update_outfit_verdict(outfit_id, "like", None)
    with db.db_connection() as connection:
        connection.execute(
            "UPDATE outfits SET consumed_version=1 WHERE id=?", (outfit_id,)
        )

    db.update_outfit_verdict(outfit_id, "reject", "Too formal")

    assert db.unconsumed_outfit_rejections(profile_id) == [
        {"title": "Saved look", "reason": "Too formal"}
    ]
