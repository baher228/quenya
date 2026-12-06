# Backend review: architecture, speed and storage

Baseline: `main` at `778002a` ("Merge pull request #145 … outfit-prefetch-queue").
Work landed on branch `swe-hardening` (8 commits, see "Shipped" below).

Scope: `backend/` only — 54 modules in `app/`, `/app/sources`, 63 test modules,
173 files / ~39k lines. The ML/ranking *algorithms* are explicitly out of
scope; this is classical software engineering: layering, connection and
lifecycle correctness, query counts, allocation, retention, and failure modes.

This document is the durable record of what I found and what I decided. It is
deliberately written so the next person can act on the unshipped items without
re-deriving them.

---

## 1. What the backend is

- **FastAPI** app, Python 3.12, no ORM. `app/main.py` composes 51 routes from
  four routers: `phase2_api.py` (28), `accounts.py` (9), `waitlist.py` (5),
  `vinted_proxy.py` (1), plus 8 in `main.py`.
- **Two data backends, one hand-written SQL dialect.** `app/db.py` (2.7k lines)
  speaks SQLite (`sqlite3`) locally and Postgres (`psycopg` 3 + `psycopg_pool`,
  schema `quenya`) in production. `_PostgresConnection` is a shim that rewrites
  `?` → `%s`, `INSERT OR IGNORE` → `ON CONFLICT DO NOTHING`, and issues
  `SET LOCAL search_path` per transaction.
- **Three deployment shapes**, which is the root of most of the complexity:
  1. Vercel serverless (`backend/api/index.py`, `maxDuration: 300`, region `dub1`),
  2. VPS `docker compose` — `quenya-api` (`uvicorn --workers 2`) + `quenya-worker`,
  3. local SQLite dev.
- **Jobs**: `jobs` table + inline runner (daemon threads / `BackgroundTasks`)
  or a durable worker (`python -m app.worker`) with lease + heartbeat.
- **Model calls** go through `app/llm.py`: either the `cursor-agent` CLI
  (subprocess, ~2s startup) or an OpenAI-compatible HTTP client.

The layering is sound for its size: routers → feature modules (`rank`,
`outfits`, `taste`, `styles`) → `db.py` → driver. `db.py` is the only module
that knows about dialects, which is the right seam even though it is too big.

---

## 2. Shipped on `swe-hardening`

Each item below is committed separately with its own tests. Full-suite result
after all changes: **1193 passed, 25 failed** — and the 25 are byte-identical to
the baseline failure set on Windows (§6).

### 2.1 Job lifecycle correctness (P0 bugs, not optimisation)

The job queue could silently lose and corrupt work:

- **Results could be clobbered.** `complete()`/`fail()` were `WHERE id=?`.
  A run that exceeded the 5-minute stale lease was re-queued, another worker
  picked it up, and the *original* run then overwrote the newer result on
  finish. `complete`/`fail`/`heartbeat` are now lease-fenced
  (`AND worker_id=? AND status='running'`); a lost lease logs and is ignored.
- **Every deploy cost a job.** On SIGTERM the worker waited for the in-flight
  job, then abandoned it in `running` until the stale timeout reaped it
  (~5 min). It now calls `jobs.release()`, which returns it to `queued` and
  refunds the attempt.
- **`_MAX_ATTEMPTS` was only enforced when a job *died*, never when it was
  claimed.** A crash-looping job was reclaimed forever. `claim_next` now has
  `AND attempts < max`.
- The stale window is now `QUENYA_JOB_STALE_S` (default unchanged at 300s).

New tests pin all of it, including the exact double-execution scenario.

### 2.2 Model-call resource safety

- `_write_cursor_images` did `httpx.get(...)` with **no size cap**, buffering a
  hotlinked product image into memory — up to 4 concurrent calls. It now
  streams with an 8 MB hard cap (`Content-Length` *and* a running byte count).
- After the timeout `SIGKILL`, the code called `proc.communicate()` with **no
  timeout**. A grandchild that escaped the process group and still held the
  pipe blocked forever *while holding a `_CALL_SEMAPHORE` slot*, so four such
  leaks deadlock the whole LLM layer. Now bounded at 5s, then abandoned.
- The cleanup `killpg` only runs when `proc.returncode is None`, so a recycled
  pid cannot be signalled.

### 2.3 Upload memory

`POST /api/uploads` read the entire body before looking at it. It now reads in
256 KB chunks with a 12 MB cap and returns **413** before touching the profile
(the route re-encodes everything to 512px anyway).

### 2.4 Request-path allocation (measured, not estimated)

- Catalogue snapshots kept the raw `tags_json` **string next to** the parsed
  `tags` dict — measured **+295 B/item**, ~2.2 MB per worker on a 7,500-item
  snapshot. The string is gone; `rank.tags_for()` already fell back to `tags`.
- `GET /api/deck` rebuilt a second `id → item` dict of the whole catalogue on
  **every** request, unconditionally, to merge a handful of live items.
  Measured peak for that section: **3.86 MB → 3.55 MB per deck call**; it now
  only builds the map when the board actually has live items.
- `profile_live_items` scanned a board's **entire** live-search history on
  every deck request with no `LIMIT`. Capped at 250 (newest first).

### 2.5 Query counts (N+1 removal)

- `profile_boards`: one `SELECT *` on `taste_versions` (including the two large
  JSON columns) per board. Now one window query — **9 → 1** pool checkouts for
  an 8-board account, with `profile_json` as the only fetched column.
- `explicit_history_lines`: one item lookup per outfit. Now one batched read.
- `route_for_upload`: loaded and `json.loads`-ed **every photo route the user
  had ever created** to find one. Now matched in SQL (`json_extract` /
  `->>`) with owner scoping in the query.
- `record_deck_events`: one `INSERT` per card (10–50 statements per deck).
  Now one `executemany`. `_PostgresConnection` had no `executemany`, so it was
  added with the same translation and an empty-batch guard — this cannot be
  covered by CI's Postgres job, which only runs two modules, so it has a unit
  test with a fake connection.

### 2.6 Unbounded growth

`llm_calls`, `deck_events` and `rate_limit_events` had **no retention path at
all**, and the VPS has no cron. `llm_calls` is also counted on *every* model
attempt for the daily cap (no index on bare `created_at` — a sequential scan
that grows forever). Added `app.telemetry_retention` (90/30/1 days, dry-run by
default, CLI), and the scheduled `vinted_retention` unit now runs it too —
the unit previously only ran `vinted_retention`, so a retention module with no
scheduler would have been dead code. Each table commits separately, so one
failure cannot roll back rows already retired, and a telemetry failure cannot
fail the catalogue retention that already committed.

### 2.7 Rate limiting was bypassable (security)

`check_and_hit` did `COUNT` then `INSERT` as two statements. Twenty concurrent
requests against `limit=5` admitted **20** events: every limited action (deck,
search, outfits, admin login, waitlist, invites) could be bypassed by
concurrency, and the effective limit was `limit + concurrency`. Admission is
now a single `INSERT ... SELECT WHERE (count) < limit`; SQLite reads the table
directly while Postgres reads it through its own transaction (it may not
reference the INSERT target in a write subquery), which serialises racers. The
regression test fails on the previous implementation.

### 2.8 Synchronous outfit wait

`POST /api/outfits` polled `jobs.get` every fixed 1s for up to 100s inside a
threadpool worker. It now starts at 0.25s and doubles to a 2s cap, so prefetched
jobs no longer pay an artificial 1s delay and a long wait costs a few reads
instead of ~100. No contract change: the 504 still carries `job_id`.

### 2.9 CI Postgres coverage

CI's `postgres` job now also runs the **full suite** with `QUENYA_TEST_PG_URL`,
as advisory (`continue-on-error`). It is not blocking yet: only four test
modules have a PG branch, and the autouse `fresh_postgres_schema` fixture drops
and recreates the schema for every test, so a module that holds a connection or
pool across tests can fail for isolation reasons rather than real bugs. Making
it blocking is the prerequisite for the remaining Postgres-only work in §3.

---

## 3. Found, verified, deliberately not shipped

Being explicit about *why* matters more than the list.

| Finding | Why not shipped now |
|---|---|
| **Pooled connections are returned idle-in-transaction.** `db_connection()` commits unconditionally and `putconn` does not reset, so Postgres connections hold `search_path` state and an open snapshot between requests. `migrate.py` has a whole `pg_stat_activity` blocker-hunting apparatus, which is this bug's symptom. | Postgres-only; the local server's password is unavailable and Docker is down, so I cannot run the PG suite. Needs a dirty-flag commit or `conn.reset()` **and** CI's `postgres` job extended to run the full suite, not two modules. Highest-value remaining fix. |
| **`_HybridRow(dict)` costs ~1.5–2.5 KB/row** (dict + tuple + instance dict), then callers `dict(row)` again. | Integer-index access (`row[0]`) is a *tested contract* (`test_postgres_adapter.py:80`). Changing the row type is a cross-cutting refactor with real blast radius; the honest saving is bounded by the snapshots, and §2.4 already took the cheap half. Do it with the PG suite runnable. |
| **`_CatalogueCache.get` holds a `threading.Lock` across a multi-second full-table load**, so a cold process serialises all deck traffic behind one scan. | Needs a generation `Event` design; behaviour is correct today, only slow on cold start. |
| **`pool max_size=8` is per process** → 2 API workers + 1 worker process + N lambda instances against one Supabase pooler. | Needs a platform-aware default (`min_size=0, max_size=2` on serverless). Unverifiable locally. |
| **`POST /api/outfits` polls with `sleep(1.0)` for up to 100s** while holding one of Starlette's 40 anyio worker threads; 40 concurrent calls stall every other sync route including the deck. | Changes the API contract (sync → 202 + `job_id`), which the iOS client and PWA both consume. Needs a client change, so it is your call. Top remaining *user-visible* win. |
| **Inline runner spawns daemon threads on Vercel** and the work is lost when the function freezes, leaving rows `running` forever. | The fix is deployment config (`QUENYA_JOB_RUNNER=worker` on Vercel), not code; verify against your Vercel env first. |
| **`mix` embedding is derivable from `img`+`txt`** — 2 KB/row = ~200 MB at 100k items, for zero information. | **Tried and reverted (2026-12-06): the premise is false.** There are two different formulas: `app/tagging.py` writes `unit(unit(img) + 0.5*unit(txt))` while `app/embed.py` writes `unit(img + txt)`. A generated/rebuilt column cannot match both, and `tests/test_embed_backfill.py` pins the second. To reclaim this space, unify the two formulas first, backfill, verify per-row, then drop the column. |
| **`accounting`: daily cap is check-then-act**; N concurrent calls all pass the cap check. | Small overshoot; needs a single-statement reservation. |
| **`GET /api/search`** re-ranks the accumulator on every batch (O(n²/batch)) and has no SQL `LIMIT`; `pg_trgm` GIN index already exists. | Needs a heap-based merge + SQL-side ordering; worth doing with an eval harness so ranking output is provably unchanged. |
| **`phase2_api.py` is 2.2k lines / 28 routes.** | A pure refactor with no behavioural gain for the user; do it *when* touching a route family, not as a big-bang split. |
| **Rate limiting is fail-open**; admin login is the one bucket that should fail closed. | Policy decision. (The *atomicity* bug is fixed — see §2.7.) |
| **`accounts.py` `_client_ip` trusts client-supplied `X-Real-IP`/`X-Forwarded-For`** before `request.client.host`, so the invite/admin-login rate-limit key is spoofable on the VPS. | Investigated: nginx overwrites `X-Real-IP` from `$remote_addr`, and `tests/test_admin_login.py` deliberately pins `X-Forwarded-For` as a broadened fallback. Removing it is a policy change (it made the suite fail), so only a clarifying docstring was added. On Vercel the header is forwarded verbatim, so cloud deployments may still need a proxy-aware allowlist. |

---

## 4. Decisions I made (and rejected)

- **SQLite-only verification.** You chose not to expose the local Postgres,
  so every change above is either dialect-neutral (each was run on SQLite) or
  has a unit test for its Postgres translation path. I did *not* touch
  Postgres-only code paths on the strength of a review I could not run.
- **Not a rewrite.** The dual-dialect `db.py` looks like an anti-pattern, but
  replacing it with an ORM (SQLAlchemy/Alembic) here would be a multi-week
  change that risks the product's core reads for no user-visible gain. The
  seam is right; the internals want maintenance, not replacement.
- **Kept `_MAX_ATTEMPTS`/stale defaults unchanged.** I briefly made the stale
  lease 15 minutes to stop double-execution, but an existing test encodes the
  5-minute contract and deployments may depend on it. Lease *fencing* fixes the
  correctness problem without changing timing, so the default stayed.
- **Folded telemetry retention into the existing scheduled job** rather than
  inventing a new job kind that nothing would schedule.
- **Reverted the `mix`-column removal** after one attempt: the redundancy is
  real, but the two writers disagree on the formula (§3), so the premise that
  it can be derived does not hold today.
- **Did not weaken `_client_ip`.** The obvious "spoofing fix" contradicts a
  documented, tested fallback; only the reasoning was written down.

---

## 5. Where the speed actually is (remaining, ranked)

1. **`POST /api/outfits` still holds a threadpool worker for up to 100s**
   (§2.8 lowered the cost of the wait but did not remove it). The real fix is
   202 + `job_id`; it needs a client change.
2. **Idle-in-transaction pooling + pool sizing** — fewer connections, no
   snapshot retention, no migration blockers.
3. **`db.py` request-scoped connection** — a warm deck is ~15 pool checkouts;
   passing one connection through the deck path makes it 1. Biggest *latency*
   win on a remote Postgres (each checkout is a network round trip).
4. **Precompile tag scoring / cache item tokens** (`docs/ranking-and-speed-plan.md`
   §A2) — pure CPU on the hot path, and it provably preserves ranking output.
5. **Unify the two embedding `mix` formulas, then drop the redundant
   column** — pure storage win, but only after the writers agree (§3).
6. **Extend CI's `postgres` job to the full suite** — unblocks 2, 3 and the
   trustworthy completion of every PG-only item above.

---

## 6. Reproducing verification

```bash
# from backend/
PYTHON_DOTENV_DISABLED=1 QUENYA_WARM_CACHES=0 PYTHONPATH=. \
  python -m pytest -q --no-header -p no:cacheprovider
python -m ruff check .
```

On Windows 25 tests fail **identically before and after** this branch: they
exec a POSIX shell script as the fake `cursor-agent` (`test_llm` cursor cases,
`test_listing_readers`, `test_replay_eval`), or drive `deploy/vps` bash
scripting (`test_deploy_scripts`), shell-quoting (`test_bulk_job`) or sport
domain rotation (`test_sport_*`). Always diff the `FAILED` set against a
stashed baseline rather than trusting the exit code.

Local deps beyond `backend[dev]`: `sentry-sdk ftfy vinted-scraper psycopg-pool
tavily-python scrapling`.
