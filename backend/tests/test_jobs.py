from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event, Thread
from time import sleep

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import accounts, db, jobs, main, phase2_api


@pytest.fixture
def isolated_jobs_db(monkeypatch, tmp_path):
    threads = []

    def track_thread(*args, **kwargs):
        thread = Thread(*args, **kwargs)
        threads.append(thread)
        return thread

    monkeypatch.setattr(phase2_api, "Thread", track_thread)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "jobs.sqlite")
    monkeypatch.setenv("QUENYA_JOB_RUNNER", "worker")
    monkeypatch.setattr(db, "_maybe_embed_brief", lambda *_args: None)
    db._INITIALIZED_DATABASES.clear()
    yield
    for thread in threads:
        thread.join(timeout=10)
        assert not thread.is_alive(), thread.name
    db._INITIALIZED_DATABASES.clear()


def _user_and_profile(name: str) -> tuple[dict, str]:
    user, invite = accounts.create_user(name)
    token = accounts.redeem_invite(invite)
    db.create_profile(
        f"profile-{user['id']}",
        {
            "text": "Relaxed workwear",
            "gender": "womenswear",
            "looking_for": "outfits",
            "pieces": [],
        },
        owner_id=user["id"],
    )
    return user, token


def test_sqlite_queue_lifecycle_claims_and_requeues_stale_jobs(isolated_jobs_db):
    job_id = jobs.enqueue("outfits", "owner", "profile", {"count": 2})

    claimed = jobs.claim_next(["outfits"], "worker-1")

    assert claimed is not None
    assert claimed["id"] == job_id
    assert claimed["status"] == "running"
    assert claimed["attempts"] == 1
    assert claimed["payload"] == {"count": 2}
    assert jobs.claim_next(["outfits"], "worker-2") is None
    assert jobs.heartbeat(job_id)

    stale_at = (datetime.now(UTC) - timedelta(minutes=6)).isoformat()
    with db.db_connection() as connection:
        connection.execute(
            "UPDATE jobs SET heartbeat_at=? WHERE id=?",
            (stale_at, job_id),
        )
    assert jobs.requeue_stale() == 1
    assert jobs.get(job_id, "owner")["status"] == "queued"

    claimed_again = jobs.claim_next(["outfits"], "worker-2")
    assert claimed_again["attempts"] == 2
    with db.db_connection() as connection:
        connection.execute(
            "UPDATE jobs SET heartbeat_at=? WHERE id=?",
            (stale_at, job_id),
        )
    assert jobs.requeue_stale() == 1
    assert jobs.get(job_id, "owner")["error"] == {
        "status_code": 504,
        "detail": "Outfit job timed out",
    }


def test_requeued_job_ignores_the_previous_worker_result(isolated_jobs_db):
    job_id = jobs.enqueue("outfits", "owner", "profile", {"count": 2})
    first_run = jobs.claim_next(["outfits"], "worker-1")

    stale_at = (datetime.now(UTC) - timedelta(minutes=6)).isoformat()
    with db.db_connection() as connection:
        connection.execute(
            "UPDATE jobs SET heartbeat_at=? WHERE id=?",
            (stale_at, job_id),
        )
    assert jobs.requeue_stale() == 1
    second_run = jobs.claim_next(["outfits"], "worker-2")
    assert second_run["worker_id"] == "worker-2"

    # The abandoned first run finishes late: it must not write over worker-2.
    assert jobs.complete(first_run, {"outfits": ["stale"]}) is False
    assert jobs.fail(first_run, 500, "stale failure") is False
    assert jobs.get(job_id, "owner")["status"] == "running"
    assert jobs.complete(second_run, {"outfits": ["fresh"]}) is True
    assert jobs.get(job_id, "owner")["result"] == {"outfits": ["fresh"]}


def test_released_job_returns_to_the_queue_without_using_an_attempt(
    isolated_jobs_db,
):
    job_id = jobs.enqueue("outfits", "owner", "profile", {"count": 2})
    claimed = jobs.claim_next(["outfits"], "worker-1")
    assert claimed["attempts"] == 1

    assert jobs.release(claimed) is True
    released = jobs.get(job_id, "owner")
    assert released["status"] == "queued"
    assert released["attempts"] == 0
    assert released["worker_id"] is None
    assert jobs.release(claimed) is False
    assert jobs.claim_next(["outfits"], "worker-2")["attempts"] == 1


def test_claim_next_skips_jobs_that_used_up_their_attempts(isolated_jobs_db):
    job_id = jobs.enqueue("outfits", "owner", "profile", {"count": 2})
    with db.db_connection() as connection:
        connection.execute(
            "UPDATE jobs SET attempts=? WHERE id=?",
            (jobs._MAX_ATTEMPTS, job_id),
        )

    assert jobs.claim_next(["outfits"], "worker-1") is None


def test_sqlite_concurrent_claims_do_not_duplicate_jobs(isolated_jobs_db):
    job_ids = {
        jobs.enqueue("outfits", "owner", "profile", {"count": 1})
        for _ in range(8)
    }
    claimed = []

    def claim():
        while job := jobs.claim_next(["outfits"], "worker"):
            claimed.append(job["id"])

    threads = [Thread(target=claim) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(claimed) == len(job_ids)
    assert set(claimed) == job_ids


def test_sqlite_specific_job_can_only_be_claimed_by_one_runner(isolated_jobs_db):
    job_id = jobs.enqueue("outfits", "owner", "profile", {"count": 2})
    barrier = Barrier(2)
    claimed = []

    def claim_job(worker_id: str) -> None:
        barrier.wait()
        claimed.append(jobs.claim(job_id, worker_id))

    runners = [
        Thread(target=claim_job, args=(worker_id,))
        for worker_id in ("inline-runner", "worker-process")
    ]
    for runner in runners:
        runner.start()
    for runner in runners:
        runner.join()

    assert sum(job is not None for job in claimed) == 1


def test_outfit_prefetch_is_private_and_claimed_once(isolated_jobs_db):
    max_age = timedelta(minutes=20)
    payload = {"board_id": "profile-a", "count": 3}
    first_id, created = jobs.enqueue_outfit_prefetch(
        "owner-a", "profile-a", payload, "state-a", max_age=max_age
    )
    reused_id, created_again = jobs.enqueue_outfit_prefetch(
        "owner-a", "profile-a", payload, "state-a", max_age=max_age
    )
    other_owner_id, other_created = jobs.enqueue_outfit_prefetch(
        "owner-b", "profile-a", payload, "state-b", max_age=max_age
    )

    assert created is True
    assert reused_id == first_id
    assert created_again is False
    assert other_created is True
    assert other_owner_id != first_id
    assert jobs.get(first_id, "owner-b") is None
    assert jobs.claim_outfit_prefetch(
        "owner-a", "profile-a", "state-a", max_age=max_age
    ) == first_id
    assert jobs.claim_outfit_prefetch(
        "owner-a", "profile-a", "state-a", max_age=max_age
    ) is None
    assert jobs.claim_outfit_prefetch(
        "owner-b", "profile-a", "state-b", max_age=max_age
    ) == other_owner_id


def test_done_outfit_prefetch_requires_matching_result_key(isolated_jobs_db):
    job_id, _created = jobs.enqueue_outfit_prefetch(
        "owner", "profile", {"board_id": "profile", "count": 3}, "state-a",
        max_age=timedelta(minutes=20),
    )
    jobs.complete(job_id, {"_prefetch_key": "state-b", "outfits": []})

    assert jobs.claim_outfit_prefetch(
        "owner", "profile", "state-a", max_age=timedelta(minutes=20)
    ) is None
    assert jobs.get(job_id, "owner")["status"] == "stale"


def test_done_outfit_prefetch_is_staled_when_a_piece_is_sold(isolated_jobs_db):
    item_id = "sold-listing"
    assert db.insert_items([{
        "id": item_id,
        "source": "retail",
        "source_url": "https://example.test/sold-listing",
        "title": "Jacket",
        "price_gbp": 40,
        "image_url": "https://example.test/sold-listing.jpg",
    }]) == 1
    job_id, _created = jobs.enqueue_outfit_prefetch(
        "owner", "profile", {"board_id": "profile", "count": 3}, "state",
        max_age=timedelta(minutes=20),
    )
    jobs.claim(job_id, "prefetch-runner")
    jobs.complete(job_id, {
        "_prefetch_key": "state",
        "outfits": [{"pieces": [{"id": item_id}]}],
    })
    with db.db_connection() as connection:
        connection.execute(
            "UPDATE items SET availability='SoldOut' WHERE id=?",
            (item_id,),
        )

    assert jobs.claim_outfit_prefetch(
        "owner", "profile", "state", max_age=timedelta(minutes=20)
    ) is None
    assert jobs.get(job_id, "owner")["status"] == "stale"


def test_outfit_prefetch_key_tracks_private_style_state(monkeypatch):
    active = {
        "id": "profile-a",
        "brief": {"text": "Relaxed workwear", "budget_gbp": 200},
    }
    current = {"version": 2, "profile": {"likes": {"workwear": 0.8}}}
    swipes = [({"id": "item-1"}, True)]
    monkeypatch.setattr(phase2_api, "_owner_id", lambda: "owner-a")

    original = phase2_api._outfit_prefetch_key(active, current, swipes)
    changed_brief = phase2_api._outfit_prefetch_key(
        active | {"brief": {"text": "Minimal tailoring", "budget_gbp": 200}},
        current,
        swipes,
    )
    changed_taste = phase2_api._outfit_prefetch_key(
        active, current | {"version": 3}, swipes
    )
    changed_swipes = phase2_api._outfit_prefetch_key(
        active, current, [({"id": "item-1"}, False)]
    )
    monkeypatch.setattr(phase2_api, "_owner_id", lambda: "owner-b")
    changed_owner = phase2_api._outfit_prefetch_key(active, current, swipes)

    assert len({original, changed_brief, changed_taste, changed_swipes, changed_owner}) == 5


def test_outfit_endpoint_claims_only_the_matching_prefetch(
    isolated_jobs_db, monkeypatch
):
    monkeypatch.setenv("QUENYA_BETA_LIMITS", "0")
    owner, token = _user_and_profile("Prefetch")
    profile_id = f"profile-{owner['id']}"
    available_item_id = f"available-listing-{owner['id']}"
    assert db.insert_items([{
        "id": available_item_id,
        "source": "retail",
        "source_url": f"https://example.test/{available_item_id}",
        "title": "Jacket",
        "price_gbp": 40,
        "image_url": f"https://example.test/{available_item_id}.jpg",
    }]) == 1
    monkeypatch.setattr(
        phase2_api, "_current_outfit_prefetch_key", lambda _active: "state-a"
    )
    monkeypatch.setattr(phase2_api, "_schedule_outfit_prefetch", lambda _active: None)
    job_id, _created = jobs.enqueue_outfit_prefetch(
        owner["id"],
        profile_id,
        {"board_id": profile_id, "count": 3},
        "state-a",
        max_age=timedelta(minutes=20),
    )
    jobs.complete(job_id, {
        "_prefetch_key": "state-a",
        "outfits": [{"pieces": [{"id": available_item_id}]}],
    })
    completed = jobs.get(job_id, owner["id"])
    assert completed["status"] == "done"
    with db.db_connection() as connection:
        rows = connection.execute(
            "SELECT id, availability FROM items WHERE id=?",
            (available_item_id,),
        ).fetchall()
        assert len(rows) == 1
        assert jobs._prefetch_result_is_available(connection, completed["result"])

    with TestClient(main.app) as client:
        response = client.post(
            "/api/outfits/jobs",
            headers={"Authorization": f"Bearer {token}"},
            json={"board_id": profile_id},
        )

    assert response.status_code == 202, response.text
    assert response.json()["job_id"] == job_id
    assert jobs.get(job_id, owner["id"])["payload"]["_prefetch"]["claimed"] is True


def test_prefetch_starts_immediately_outside_worker_queue(
    isolated_jobs_db, monkeypatch
):
    monkeypatch.setenv("QUENYA_BETA_LIMITS", "0")
    owner, _token = _user_and_profile("Immediate prefetch")
    profile_id = f"profile-{owner['id']}"
    db.save_taste_version(profile_id, 1, {"price_ceiling_gbp": 200}, {}, "taste")
    started = []

    class CapturedThread:
        def __init__(self, *, target, args, **_kwargs):
            self.target = target
            self.args = args

        def start(self):
            started.append((self.target, self.args))

    monkeypatch.setattr(phase2_api, "_owner_id", lambda: owner["id"])
    monkeypatch.setattr(phase2_api, "_core", lambda: {"rules": []})
    monkeypatch.setattr(phase2_api, "SHARED_CORE_ENABLED", False)
    monkeypatch.setattr(phase2_api, "Thread", CapturedThread)
    monkeypatch.setenv("QUENYA_JOB_RUNNER", "worker")
    active = {
        "id": profile_id,
        "brief": {"text": "Relaxed workwear", "looking_for": "outfits"},
    }

    first_id = phase2_api._schedule_outfit_prefetch(active)
    second_id = phase2_api._schedule_outfit_prefetch(active)

    assert first_id == second_id
    assert jobs.get(first_id, owner["id"])["status"] == "queued"
    assert started == [(phase2_api._run_inline_job, (first_id,))]
    with db.db_connection() as connection:
        rate_limit_hits = connection.execute(
            "SELECT COUNT(*) FROM rate_limit_events WHERE bucket=?",
            (f"api:outfit_prefetch:{owner['id']}",),
        ).fetchone()[0]
    assert rate_limit_hits == 1


def test_prefetch_quota_does_not_consume_outfit_request_quota(
    isolated_jobs_db, monkeypatch
):
    monkeypatch.setenv("QUENYA_BETA_LIMITS", "0")
    owner, _token = _user_and_profile("Separate prefetch quota")
    profile_id = f"profile-{owner['id']}"
    db.save_taste_version(profile_id, 1, {"likes": {}}, {}, "taste")

    class CapturedThread:
        def __init__(self, **_kwargs):
            pass

        def start(self):
            pass

    monkeypatch.setattr(phase2_api, "_owner_id", lambda: owner["id"])
    monkeypatch.setattr(phase2_api, "_core", lambda: {"rules": []})
    monkeypatch.setattr(phase2_api, "SHARED_CORE_ENABLED", False)
    monkeypatch.setattr(phase2_api, "Thread", CapturedThread)
    monkeypatch.setattr(phase2_api, "outfits_rate_limit", lambda: 2)
    active = {
        "id": profile_id,
        "brief": {"text": "Relaxed workwear", "looking_for": "outfits"},
    }

    phase2_api.enforce_user_rate_limit(owner["id"], "outfits", limit=2)
    assert phase2_api._schedule_outfit_prefetch(active) is not None
    phase2_api.enforce_user_rate_limit(owner["id"], "outfits", limit=2)
    with pytest.raises(HTTPException) as exc:
        phase2_api.enforce_user_rate_limit(owner["id"], "outfits", limit=2)

    assert exc.value.status_code == 429


def test_prefetch_is_not_queued_when_rate_limited(isolated_jobs_db, monkeypatch):
    monkeypatch.setenv("QUENYA_BETA_LIMITS", "0")
    owner, _token = _user_and_profile("Rate-limited prefetch")
    profile_id = f"profile-{owner['id']}"
    db.save_taste_version(profile_id, 1, {"likes": {}}, {}, "taste")

    def rate_limited(owner_id, action, *, limit, connection=None):
        assert owner_id == owner["id"]
        assert action == "outfit_prefetch"
        assert limit == phase2_api.outfits_rate_limit()
        assert connection is not None
        raise HTTPException(429, "Too many requests, try again later")

    monkeypatch.setattr(phase2_api, "_owner_id", lambda: owner["id"])
    monkeypatch.setattr(phase2_api, "_core", lambda: {"rules": []})
    monkeypatch.setattr(phase2_api, "SHARED_CORE_ENABLED", False)
    monkeypatch.setattr(phase2_api, "enforce_user_rate_limit", rate_limited)
    active = {
        "id": profile_id,
        "brief": {"text": "Relaxed workwear", "looking_for": "outfits"},
    }

    assert phase2_api._schedule_outfit_prefetch(active) is None
    with db.db_connection() as connection:
        row = connection.execute(
            "SELECT COUNT(*) FROM jobs WHERE profile_id=? AND kind='outfits'",
            (profile_id,),
        ).fetchone()

    assert row[0] == 0


def test_unclaimed_stale_prefetch_is_discarded_and_refreshed(
    isolated_jobs_db, monkeypatch
):
    owner, _token = _user_and_profile("Stale prefetch")
    profile_id = f"profile-{owner['id']}"
    job_id, _created = jobs.enqueue_outfit_prefetch(
        owner["id"],
        profile_id,
        {"board_id": profile_id, "count": 3},
        "old-state",
        max_age=timedelta(minutes=20),
    )
    claimed = jobs.claim(job_id, "test-worker")

    def stale_generation(*_args, **_kwargs):
        raise HTTPException(409, "Outfit prefetch is stale")

    scheduled = []
    monkeypatch.setattr(phase2_api, "generate_outfits", stale_generation)
    monkeypatch.setattr(
        phase2_api, "_schedule_outfit_prefetch", lambda active: scheduled.append(active)
    )
    monkeypatch.setenv("QUENYA_JOB_RUNNER", "worker")

    jobs.run_job(claimed)

    refreshed = jobs.get(job_id, owner["id"])
    assert refreshed["status"] == "stale"
    assert refreshed["payload"]["_prefetch"]["claimed"] is False
    assert len(scheduled) == 1
    assert scheduled[0]["id"] == profile_id


def test_claimed_stale_prefetch_requeues_for_the_waiting_user(
    isolated_jobs_db, monkeypatch
):
    owner, _token = _user_and_profile("Claimed stale prefetch")
    profile_id = f"profile-{owner['id']}"
    job_id, _created = jobs.enqueue_outfit_prefetch(
        owner["id"],
        profile_id,
        {"board_id": profile_id, "count": 3},
        "old-state",
        max_age=timedelta(minutes=20),
    )
    claimed = jobs.claim(job_id, "test-worker")
    assert jobs.claim_outfit_prefetch(
        owner["id"], profile_id, "old-state", max_age=timedelta(minutes=20)
    ) == job_id

    def stale_generation(*_args, **_kwargs):
        raise HTTPException(409, "Outfit prefetch is stale")

    monkeypatch.setattr(phase2_api, "generate_outfits", stale_generation)
    monkeypatch.setenv("QUENYA_JOB_RUNNER", "worker")

    jobs.run_job(claimed)

    refreshed = jobs.get(job_id, owner["id"])
    assert refreshed["status"] == "queued"
    assert "_prefetch" not in refreshed["payload"]
    assert refreshed["attempts"] == 0


def test_stats_reports_queue_depth_and_oldest_wait(isolated_jobs_db):
    queued_id = jobs.enqueue("outfits", "owner", "profile", {"count": 1})
    running_id = jobs.enqueue("outfits", "owner", "profile", {"count": 1})
    stale_created_at = (datetime.now(UTC) - timedelta(seconds=4)).isoformat()
    with db.db_connection() as connection:
        connection.execute(
            "UPDATE jobs SET created_at=? WHERE id=?",
            (stale_created_at, queued_id),
        )
    assert jobs.claim(running_id, "worker") is not None

    result = jobs.stats()

    assert result["queued"] == 1
    assert result["running"] == 1
    assert result["oldest_queued_s"] >= 3


def test_postgres_claim_uses_skip_locked_update(monkeypatch):
    row = {
        "id": "job-1",
        "kind": "outfits",
        "owner_id": "owner",
        "profile_id": "profile",
        "status": "running",
        "payload_json": '{"count":1}',
        "result_json": None,
        "error_json": None,
        "attempts": 1,
        "worker_id": "worker",
        "created_at": datetime.now(UTC),
        "started_at": datetime.now(UTC),
        "heartbeat_at": datetime.now(UTC),
        "finished_at": None,
    }
    statements = []

    class Cursor:
        def fetchone(self):
            return row

    class Connection:
        def acquire_advisory_xact_lock(self, _key):
            pass

        def execute(self, statement, params=()):
            statements.append((statement, params))
            return Cursor()

    connection = Connection()

    @contextmanager
    def connection_context():
        yield connection

    monkeypatch.setattr(db, "init_db", lambda: None)
    monkeypatch.setattr(db, "db_connection", connection_context)

    claimed = jobs.claim_next(["outfits"], "worker")

    assert claimed["id"] == "job-1"
    assert claimed["payload"] == {"count": 1}
    statement, params = statements[0]
    assert statement.startswith("UPDATE jobs")
    assert "FOR UPDATE" in statement and "SKIP LOCKED" in statement
    assert "RETURNING *" in statement
    assert params == ("worker", ["outfits"], jobs._MAX_ATTEMPTS)


def test_job_reads_are_owner_scoped(isolated_jobs_db):
    owner, owner_token = _user_and_profile("Owner")
    _other, other_token = _user_and_profile("Other")

    with TestClient(main.app) as client:
        created = client.post(
            "/api/outfits/jobs",
            headers={"Authorization": f"Bearer {owner_token}"},
            json={"count": 1},
        )
        assert created.status_code == 202, created.text
        job_id = created.json()["job_id"]
        owner_read = client.get(
            f"/api/outfits/jobs/{job_id}",
            headers={"Authorization": f"Bearer {owner_token}"},
        )
        result = {"outfits": [], "taste_version": 1, "dropped": 0, "request_ids": []}
        jobs.complete(job_id, result)
        done_read = client.get(
            f"/api/outfits/jobs/{job_id}",
            headers={"Authorization": f"Bearer {owner_token}"},
        )
        error_id = jobs.enqueue(
            "outfits",
            owner["id"],
            f"profile-{owner['id']}",
            {"count": 1},
        )
        jobs.fail(error_id, 502, "Outfit generation failed")
        error_read = client.get(
            f"/api/outfits/jobs/{error_id}",
            headers={"Authorization": f"Bearer {owner_token}"},
        )
        other_read = client.get(
            f"/api/outfits/jobs/{job_id}",
            headers={"Authorization": f"Bearer {other_token}"},
        )

    assert owner_read.status_code == 200
    assert owner_read.json() == {"status": "queued"}
    assert done_read.json() == {"status": "done", "result": result}
    assert error_read.json() == {
        "status": "error",
        "error": {"status_code": 502, "detail": "Outfit generation failed"},
    }
    assert other_read.status_code == 404
    assert jobs.get(job_id, owner["id"]) is not None
    assert jobs.get(job_id, _other["id"]) is None


def test_job_status_requires_auth_and_blocks_browser_testers(isolated_jobs_db):
    owner, token = _user_and_profile("Browser")
    job_id = jobs.enqueue("outfits", owner["id"], f"profile-{owner['id']}", {})

    with TestClient(main.app) as client:
        unauthenticated = client.get(f"/api/outfits/jobs/{job_id}")
        browser = client.get(
            f"/api/outfits/jobs/{job_id}",
            headers={
                "Authorization": f"Bearer {token}",
                "User-Agent": "Mozilla/5.0",
            },
        )

    assert unauthenticated.status_code == 401
    assert browser.status_code == 403
    assert browser.json() == {"detail": accounts.APP_ONLY_DETAIL}


def test_worker_job_pins_active_board_before_it_runs(isolated_jobs_db, monkeypatch):
    owner, token = _user_and_profile("Pinned board")
    original_profile = f"profile-{owner['id']}"
    switched_profile = f"switched-{owner['id']}"
    brief = {
        "text": "Relaxed workwear",
        "gender": "womenswear",
        "looking_for": "outfits",
        "pieces": [],
    }
    db.create_profile(
        switched_profile,
        brief,
        active=False,
        owner_id=owner["id"],
    )
    db.activate_profile(original_profile, owner_id=owner["id"])

    with TestClient(main.app) as client:
        response = client.post(
            "/api/outfits/jobs",
            headers={"Authorization": f"Bearer {token}"},
            json={"count": 1},
        )

    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    queued = jobs.get(job_id, owner["id"])
    assert queued["profile_id"] == original_profile
    assert queued["payload"]["board_id"] == original_profile

    db.activate_profile(switched_profile, owner_id=owner["id"])
    saved_profile_ids = []
    monkeypatch.setattr(
        phase2_api.db,
        "save_outfit",
        lambda profile_id, *_args: saved_profile_ids.append(profile_id) or "outfit",
    )

    def generate(body):
        phase2_api.db.save_outfit(body.board_id, None, None, None, None, None)
        return {"outfits": []}

    monkeypatch.setattr(phase2_api, "generate_outfits", generate)

    claimed = jobs.claim(job_id, "worker")
    jobs.run_job(claimed)

    assert saved_profile_ids == [original_profile]


def test_inline_runner_and_legacy_endpoint_return_generation_result(
    isolated_jobs_db, monkeypatch
):
    owner, token = _user_and_profile("Inline")
    from app.schemas import Outfit, StylistOutput

    db.save_taste_version(
        f"profile-{owner['id']}",
        1,
        {"price_ceiling_gbp": 100},
        {},
        "taste-request",
    )
    item = {"id": "item-1", "source": "sample", "title": "Tee", "price_gbp": 30,
            "source_url": "https://shop.test/1", "image_url": "https://shop.test/1.jpg"}
    db.insert_items([item])
    contexts = []

    def fake_call_task(*_args):
        contexts.append(
            (
                accounts.context_user()["id"],
                accounts.in_request(),
            )
        )
        return (
            StylistOutput(
                outfits=[
                    Outfit(
                        title="Look",
                        mood="Calm",
                        piece_ids=["item-1"],
                        why="Balanced.",
                    )
                ]
            ),
            type("Meta", (), {"request_id": "stylist-request"})(),
        )

    monkeypatch.setattr(phase2_api.db, "live_catalogue_batches", lambda: nullcontext([[item]]))
    monkeypatch.setattr(phase2_api.db, "profile_swipe_items", lambda _profile: [])
    monkeypatch.setattr(phase2_api, "_fitting_sizes", lambda items, _brief: items)
    monkeypatch.setattr(phase2_api, "SHARED_CORE_ENABLED", False)
    monkeypatch.setattr(phase2_api, "_core", lambda: {"rules": []})
    monkeypatch.setattr(phase2_api, "build_pool_batches", lambda *_args, **_kwargs: [item])
    monkeypatch.setattr(phase2_api, "stylist_user_content", lambda *_args, **_kwargs: "prompt")
    monkeypatch.setattr(phase2_api, "style_notes", lambda _brief: [])
    monkeypatch.setattr(phase2_api.db, "swipe_history", lambda _profile: {})
    monkeypatch.setattr(phase2_api, "call_task", fake_call_task)
    monkeypatch.setattr(
        phase2_api,
        "validate_outfits",
        lambda *_args, **_kwargs: (
            [
                {
                    "title": "Look",
                    "mood": "Calm",
                    "why": "Balanced.",
                    "piece_ids": ["item-1"],
                    "total_gbp": 30,
                }
            ],
            [],
        ),
    )
    monkeypatch.setattr(phase2_api, "order_outfit_pieces", lambda pieces: pieces)
    save = db.save_outfit
    monkeypatch.setattr(db, "save_outfit", lambda *args: save(*args, outfit_id="outfit-1"))
    monkeypatch.setattr(phase2_api, "_schedule_outfit_prefetch", lambda _active: None)
    monkeypatch.setenv("QUENYA_JOB_RUNNER", "inline")
    monkeypatch.setenv("QUENYA_OUTFIT_SYNC_WAIT_S", "3")

    with TestClient(main.app) as client:
        response = client.post(
            "/api/outfits",
            headers={"Authorization": f"Bearer {token}"},
            json={"count": 1},
        )

    result = response.json()
    assert response.status_code == 200, response.text
    assert result["taste_version"] == 1
    assert result["outfits"][0]["id"] == "outfit-1"
    assert result["outfits"][0]["request_id"] == "stylist-request"
    assert contexts == [(owner["id"], True)]
    assert accounts.context_user() is None
    assert not accounts.in_request()


def test_legacy_endpoint_returns_job_id_when_sync_wait_expires(
    isolated_jobs_db, monkeypatch
):
    _owner, token = _user_and_profile("Timeout")
    monkeypatch.setenv("QUENYA_OUTFIT_SYNC_WAIT_S", "0")

    with TestClient(main.app) as client:
        response = client.post(
            "/api/outfits",
            headers={"Authorization": f"Bearer {token}"},
            json={"count": 1},
        )

    assert response.status_code == 504
    assert response.json()["error"] == "Outfits are still being made"
    assert response.json()["job_id"]


def test_outfit_sync_wait_backs_off_instead_of_polling_every_second(
    isolated_jobs_db, monkeypatch
):
    _owner, token = _user_and_profile("Backoff")
    monkeypatch.setenv("QUENYA_OUTFIT_SYNC_WAIT_S", "20")
    # Never finishes: every poll sees `queued`, so the loop must exit on the
    # deadline rather than hanging.
    monkeypatch.setattr(
        jobs,
        "get",
        lambda job_id, owner_id=None: {"id": job_id, "status": "queued"},
    )
    sleeps = []

    def fake_sleep(seconds):
        sleeps.append(seconds)
        clock[0] += seconds

    monkeypatch.setattr(phase2_api, "sleep", fake_sleep)
    clock = [0.0]
    monkeypatch.setattr(phase2_api, "monotonic", lambda: clock[0])

    with TestClient(main.app) as client:
        response = client.post(
            "/api/outfits",
            headers={"Authorization": f"Bearer {token}"},
            json={"count": 1},
        )

    assert response.status_code == 504
    # Fixed 1s delays would need one poll per second; doubling needs ~13 for 20s
    # and, more importantly for long waits, far fewer than that per second.
    assert len(sleeps) < 15
    assert len(sleeps) < sum(sleeps) / phase2_api._OUTFIT_POLL_MAX_S + 5
    assert sleeps[0] == phase2_api._OUTFIT_POLL_MIN_S
    # The last sleep is clamped to whatever remains before the deadline.
    assert all(
        sleep_value <= phase2_api._OUTFIT_POLL_MAX_S for sleep_value in sleeps
    )
    assert sum(sleeps) <= 20
    # The schedule doubles up to the cap and only the final sleep is clamped
    # down to whatever remains before the deadline.
    assert sleeps[:-1] == sorted(sleeps[:-1])
    assert sleeps[-2] == phase2_api._OUTFIT_POLL_MAX_S


def test_runner_maps_http_errors_and_resets_context(isolated_jobs_db, monkeypatch):
    owner, _token = _user_and_profile("Runner")
    job_id = jobs.enqueue("outfits", owner["id"], f"profile-{owner['id']}", {})
    job = jobs.get(job_id, owner["id"])
    user_context_token = accounts._user_context.set(None)
    request_context_token = accounts._in_request.set(False)
    captured = []
    monkeypatch.setattr(
        jobs.sentry_sdk,
        "capture_exception",
        lambda: captured.append(True),
    )

    def fail_generation(_body):
        assert accounts.context_user()["id"] == owner["id"]
        assert accounts.in_request()
        raise HTTPException(status_code=409, detail={"error": "No eligible items"})

    monkeypatch.setattr(phase2_api, "generate_outfits", fail_generation)
    try:
        jobs.run_job(job)
        stored = jobs.get(job_id, owner["id"])
        assert stored["status"] == "error"
        assert stored["error"] == {
            "status_code": 409,
            "detail": {"error": "No eligible items"},
        }
        assert accounts.context_user() is None
        assert not accounts.in_request()
        assert captured == []
    finally:
        accounts._in_request.reset(request_context_token)
        accounts._user_context.reset(user_context_token)


def test_revoked_owner_fails_job_without_setting_context(isolated_jobs_db):
    owner, _token = _user_and_profile("Revoked")
    job_id = jobs.enqueue("outfits", owner["id"], f"profile-{owner['id']}", {})
    job = jobs.get(job_id, owner["id"])
    accounts.revoke_user(owner["id"])

    jobs.run_job(job)

    stored = jobs.get(job_id, owner["id"])
    assert stored["status"] == "error"
    assert stored["error"] == {
        "status_code": 401,
        "detail": "Sign in with your invite link",
    }
    assert accounts.context_user() is None


def test_runner_maps_unexpected_errors(isolated_jobs_db, monkeypatch, caplog):
    owner, _token = _user_and_profile("Unexpected")
    job_id = jobs.enqueue("outfits", owner["id"], f"profile-{owner['id']}", {})
    job = jobs.get(job_id, owner["id"])

    def fail_generation(_body):
        raise RuntimeError("sensitive internal details")

    monkeypatch.setattr(phase2_api, "generate_outfits", fail_generation)
    captured = []
    monkeypatch.setattr(
        jobs.sentry_sdk,
        "capture_exception",
        lambda: captured.append(True),
    )

    jobs.run_job(job)

    stored = jobs.get(job_id, owner["id"])
    assert stored["status"] == "error"
    assert stored["error"] == {
        "status_code": 500,
        "detail": "Outfit generation failed",
    }
    assert "sensitive internal details" in caplog.text
    assert captured == [True]


def _fake_taste_result(contexts, *, fail_with=None):
    def run(profile):
        contexts.append((profile["id"], (accounts.context_user() or {}).get("id")))
        if fail_with is not None:
            raise fail_with
        return {
            "version": 2,
            "profile": {"likes": {"workwear": 1.0}},
            "changes": ["+ workwear"],
            "request_id": "taste-request",
            "latency_ms": 5,
        }

    return run


def test_legacy_taste_update_runs_as_a_job_and_returns_the_new_version(
    isolated_jobs_db, monkeypatch
):
    owner, token = _user_and_profile("Taste")
    contexts = []
    monkeypatch.setattr(phase2_api, "_taste_update_result", _fake_taste_result(contexts))
    monkeypatch.setenv("QUENYA_JOB_RUNNER", "inline")

    with TestClient(main.app) as client:
        response = client.post(
            "/api/taste/update",
            headers={"Authorization": f"Bearer {token}"},
            json={"board_id": f"profile-{owner['id']}"},
        )

    assert response.status_code == 200, response.text
    assert response.json()["version"] == 2
    assert response.json()["request_id"] == "taste-request"
    # The job ran as the signed-in owner, on the requested board.
    assert contexts == [(f"profile-{owner['id']}", owner["id"])]


def test_legacy_taste_update_keeps_the_job_error_status(isolated_jobs_db, monkeypatch):
    owner, token = _user_and_profile("No signals")
    monkeypatch.setattr(
        phase2_api,
        "_taste_update_result",
        _fake_taste_result([], fail_with=HTTPException(409, "No unconsumed taste signals")),
    )
    monkeypatch.setenv("QUENYA_JOB_RUNNER", "inline")

    with TestClient(main.app) as client:
        response = client.post(
            "/api/taste/update",
            headers={"Authorization": f"Bearer {token}"},
            json={"board_id": f"profile-{owner['id']}"},
        )

    assert response.status_code == 409
    assert "No unconsumed taste signals" in response.text


def _blocking_taste_result(release: Event, started: Event):
    def run(_profile):
        started.set()
        assert release.wait(10)
        return {"version": 2, "profile": {}, "changes": [], "request_id": None,
                "latency_ms": 1}

    return run


def test_taste_jobs_start_at_once_even_with_the_worker_runner(isolated_jobs_db, monkeypatch):
    owner, token = _user_and_profile("Prompt")
    release, started = Event(), Event()
    monkeypatch.setattr(
        phase2_api, "_taste_update_result", _blocking_taste_result(release, started)
    )

    with TestClient(main.app) as client:
        response = client.post(
            "/api/taste/jobs",
            headers={"Authorization": f"Bearer {token}"},
            json={"board_id": f"profile-{owner['id']}"},
        )
        assert response.status_code == 202, response.text
        assert started.wait(5), "the taste job should not wait for the worker"
        release.set()


def test_legacy_taste_update_times_out_and_leaves_the_job_running(
    isolated_jobs_db, monkeypatch
):
    owner, token = _user_and_profile("Slow")
    release, started = Event(), Event()
    monkeypatch.setattr(
        phase2_api, "_taste_update_result", _blocking_taste_result(release, started)
    )
    monkeypatch.setattr(phase2_api, "_TASTE_JOB_WAIT_S", 0.0)
    board = f"profile-{owner['id']}"

    try:
        with TestClient(main.app) as client:
            response = client.post(
                "/api/taste/update",
                headers={"Authorization": f"Bearer {token}"},
                json={"board_id": board},
            )
        assert response.status_code == 504
        assert started.wait(5)
        running = jobs.find_active("taste_update", board, max_age=timedelta(minutes=10))
        assert running is not None and running["status"] == "running"
    finally:
        release.set()


def test_taste_jobs_are_shared_per_board_and_owner_scoped(isolated_jobs_db, monkeypatch):
    owner, token = _user_and_profile("Shared")
    _other, other_token = _user_and_profile("Someone else")
    board = f"profile-{owner['id']}"
    headers = {"Authorization": f"Bearer {token}"}
    release, started = Event(), Event()
    monkeypatch.setattr(
        phase2_api, "_taste_update_result", _blocking_taste_result(release, started)
    )

    with TestClient(main.app) as client:
        first = client.post("/api/taste/jobs", headers=headers, json={"board_id": board})
        second = client.post("/api/taste/jobs", headers=headers, json={"board_id": board})
        assert first.status_code == 202, first.text
        job_id = first.json()["job_id"]
        assert second.json()["job_id"] == job_id
        assert started.wait(5)

        running = client.get(f"/api/taste/jobs/{job_id}", headers=headers)
        release.set()
        for _ in range(100):
            done = client.get(f"/api/taste/jobs/{job_id}", headers=headers)
            if done.json()["status"] == "done":
                break
            sleep(0.05)
        stranger = client.get(
            f"/api/taste/jobs/{job_id}",
            headers={"Authorization": f"Bearer {other_token}"},
        )
        # Once the job has finished, the next request starts a fresh one.
        third = client.post("/api/taste/jobs", headers=headers, json={"board_id": board})

    assert running.json() == {"status": "running"}
    assert done.json()["status"] == "done"
    assert done.json()["result"]["version"] == 2
    assert stranger.status_code == 404
    assert third.json()["job_id"] != job_id


def test_an_orphaned_taste_job_is_not_reused(isolated_jobs_db):
    owner, _token = _user_and_profile("Orphan")
    board = f"profile-{owner['id']}"
    job_id = jobs.enqueue("taste_update", owner["id"], board, {"board_id": board})
    old = (datetime.now(UTC) - timedelta(minutes=11)).isoformat()
    with db.db_connection() as connection:
        connection.execute("UPDATE jobs SET created_at=? WHERE id=?", (old, job_id))

    assert jobs.find_active("taste_update", board, max_age=timedelta(minutes=10)) is None
    assert jobs.find_active("taste_update", board, max_age=timedelta(minutes=20))["id"] == job_id
