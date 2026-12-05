# Quenya swipe feed: smoothness and scale plan

Goal: the next card is always there, with its photo already decoded, and the API stays fast as the number of users grows. The approach is the one big feeds (Instagram, TikTok) use: **rank ahead of time, serve from a queue, prefetch on the client, and write in batches.**

Baseline: `main` at `611cca0`.

## 1. Where it stands today

### Clients

| | PWA (`frontend/src/Deck.tsx`) | iOS (`ios/Quenya/State/AppState.swift`) |
|---|---|---|
| Page size | 10 cards | 20 cards |
| Refill | **Only when the deck is empty** (`load()` runs on an empty deck or a button press) | When ≤10 cards are left, with `exclude_ids` |
| Image prefetch | None. Only the top 3 cards are in the DOM, and they use `loading="lazy"` | Yes, `ImageCache.prefetch` for the cards ahead, downsampled, with in-flight de-duplication |
| Swipe send | One `POST /api/swipe` per swipe, rolled back on error | Same, plus a deck refill kicked off on each swipe |
| Local cache | `localStorage` JSON, rewritten on every swipe | `StyleCache` snapshot |
| Offline | No service worker | n/a |

So on the PWA, a user who swipes 10 cards hits a spinner every time while `/api/deck` ranks the whole catalogue. That stall is the biggest smoothness problem.

### `GET /api/deck` (`backend/app/phase2_api.py:1151`) does all of this on every request

- Loads the **whole tagged catalogue** into process memory (`db.deck_catalogue()`, a per-process cache with a 5-minute TTL). Every uvicorn worker and every cold Vercel instance holds and reloads its own copy.
- Ranks the full catalogue in Python (`rank_items`), runs lookalike filtering, size filtering and, on the `embed` arm, nearest-neighbour search plus `choose_bootdiv`.
- About 10 DB round trips: it reads swipes 3 times (`swipe_rows`, `profile_swipes`, `profile_swipe_items`), runs `UPDATE profiles … deck_request_count` (a row-lock hotspot per board), runs a rate-limit write, and does N single-row `INSERT INTO deck_events` (`db.py:1795`, one statement per card).
- Starts a new `Thread` for `refresh_items` on every call. That is unbounded under load, and it is unreliable on Vercel, where the function freezes after the response.

### `POST /api/swipe`

It inserts 1 row, then `unconsumed_signals()` runs **4 queries, including a join to `items`**, just to return a count.

### Deployment

The VPS runs `uvicorn --workers 2` with 1.5 CPU. The endpoints are sync `def`, so they share Starlette's threadpool of about 40 threads. Vercel `dub1` runs the same app with in-process caches. Postgres is a Supabase project **shared with other apps**.

### Constraints to keep

- Vinted photos are never re-hosted. We hotlink their CDN (`media_policy`).
- Ranking behaviour must stay equivalent (`test_rank_equivalence.py`). The A/B arms and `deck_events` logging must keep working.
- Migrations stay additive (`deploy.sh` runs migrate, then swaps).

## 2. Target architecture

```
 client                          API (stateless, N replicas)           background
┌───────────────────┐  GET /deck ┌────────────────────────┐        ┌──────────────────────┐
│ card buffer (≥15) │──────────▶ │ pop K ids from         │◀──────│ deck builder worker  │
│ image prefetch +5 │            │ deck_queue:{board}     │ refill │ (current rank code,  │
│ decode() ahead    │            │ hydrate from item cache│ job    │  unchanged)          │
│ swipe outbox (IDB)│  POST      │                        │        └──────────▲───────────┘
│ flush 2s / 5 swipes│ /swipes ─▶│ batch insert, INCR     │── taste_due ────────┘
└───────────────────┘   batch    │ counter, ack           │        catalogue refresh, availability
                                 └──────────┬─────────────┘
                                   Redis: queues, seen-set, counters, rate limits, item cache
                                   Postgres: source of truth (swipes, deck_events, items)
```

Five ideas, borrowed from feed systems:

1. **Precomputed feed.** Ranking leaves the request path. A worker keeps a ranked queue of about 60 item ids per board. `/api/deck` only pops ids and hydrates them, so its cost is O(K) instead of O(catalogue).
2. **Low-water-mark refill.** When a queue drops below about 25 ids, or the taste version changes, or the catalogue refreshes, a `deck_refill` job is enqueued, with a per-board de-duplication key. The client does the same thing locally.
3. **Two-stage ranking.** Candidate generation through pgvector HNSW on `mix` plus tag prefilters (top about 1,500), then the existing Python ranker on that set only. This replaces "rank everything".
4. **Write-behind.** Swipes and impressions go into an outbox and are flushed in batches. Counters live in Redis. Postgres gets batched `INSERT … ON CONFLICT DO NOTHING`.
5. **Media ahead of need.** Prefetch and decode images for the next several cards, use a tiny blurhash placeholder, preconnect to image hosts, and let a service worker cache images.

## 3. Phased plan

Each phase ships on its own and has a measurable exit criterion. Do them in order: phase 1 alone removes most of the stalls users see.

### Phase 0: measure first (S)

- Client timings, sent to an `/api/metrics` beacon or Sentry: **time to first card**, **empty-deck stalls per session**, **top card shown before its image loaded (%)**, swipe-to-ack latency.
- Server: per-route p50/p95 from `request_timing.py`, DB query count per request, catalogue cache hit or miss.
- A load-test script (k6 or Locust) in `deploy/loadtest/`: N virtual users who create a board, then loop deck, 10 swipes, deck. Record the baseline at 50, 200 and 1,000 virtual users against staging.
- **Exit:** baseline numbers written into this doc.

### Phase 1: client buffering, prefetch and swipe outbox (S–M, PWA first)

PWA (`Deck.tsx`, `ItemImage.tsx`, `cache.ts`, `api.ts`):
- Request `n=20`. **Refill when ≤8 cards are left**, not when the deck is empty. Allow one in-flight request at a time, pass `exclude_ids` (deck ids plus the last 24 swiped), drop duplicates with the existing `appendUnique`. This is a port of the iOS logic.
- **Image pipeline:** for cards[0..5], create `new Image()`, set `src`, then `await img.decode()`, and keep those objects in an LRU of about 30. Give the top card `loading="eager"` and `fetchpriority="high"`, and cards 2–5 `fetchpriority="low"`. Add `<link rel="preconnect">` for the Vinted and retail CDN hosts. Render 3 DOM cards and keep the next 2 pre-decoded off-DOM.
- **Swipe outbox:** append each swipe to an IndexedDB outbox with a client `swipe_id` (UUID). Flush every 5 swipes or every 2 s, and on `visibilitychange`/`pagehide` through `navigator.sendBeacon`. Retry with backoff. The UI never waits for, or rolls back on, a swipe request unless the server returns a permanent error such as an unknown item.
- Move the deck cache from `localStorage` to IndexedDB, so the main thread doesn't run a synchronous JSON rewrite on every swipe. Write it after an idle debounce (`requestIdleCallback`).
- Animation: run the fling as a `transform`/`opacity` transition only, with `will-change: transform` on the top card and pointer events batched with `requestAnimationFrame`. Do not call React `setState` during a drag; it already avoids this, so keep it that way.
- **Service worker** (Workbox, or a small hand-written one): app shell precache, cache-first for the static bundle, stale-while-revalidate for `/img/*` and retail image hosts, with about 200 entries and LRU eviction. The rule is still "cache in the user's browser only"; this does not re-host Vinted.

iOS: already has buffer and prefetch. Add the same outbox and batch flush. Raise the prefetch window to 5 and decode off the main thread, which `downsample` already does.

Backend support for this phase:
- `POST /api/swipes` (batch, ≤50) with `swipe_id` idempotency: `UNIQUE(profile_id, item_id)` and `ON CONFLICT DO NOTHING`. Keep `/api/swipe` as a wrapper.
- Replace the swipe response's `unconsumed_signals()` with `SELECT count(*) … consumed_version IS NULL` (one indexed query) or a counter column.
- **Exit:** zero empty-deck stalls in a 100-swipe session on 4G throttling, and ≥95% of top cards have their image decoded before they become top.

### Phase 2: make `/api/deck` cheap (M)

Without changing ranking output:
- Read swipes once per request and derive `swiped`, `swipes` and `swiped_items` from that one read.
- `record_deck_events`: one multi-row `INSERT` (`executemany` / `COPY`), or push to the outbox queue and let the worker write it.
- `deck_request_count`: use `UPDATE … RETURNING` (one round trip). Or derive the RNG seed from `(swipe_count, server timestamp bucket)` and drop the row lock altogether.
- Replace the `Thread` per request with a single bounded executor (`ThreadPoolExecutor(max_workers=2)` plus a queue bounded at about 100 that drops on overflow), or, better, enqueue an `availability_refresh` job for the worker. Vercel cannot run either reliably, so on Vercel it **must** be a job.
- Make the endpoints `async def` where they only await I/O, or raise the threadpool limit explicitly (`anyio` capacity) to match the pool size.
- **Exit:** DB round trips per deck ≤4, and p95 halved against the phase-0 baseline.

### Phase 3: precomputed per-board deck queue (M–L, the core "feed" change)

- Add Redis (Upstash on Vercel, or a container next to the API on the VPS). Keys:
  - `dq:{board}`: list of ranked item ids plus `explore` flags, about 60 long, built by the worker.
  - `seen:{board}`: set of swiped and served ids, or a Bloom filter once it passes about 5k.
  - `item:{id}`: hash of public item JSON (the `_public_item` shape), TTL 1 h. It is invalidated by availability refresh and by tag updates.
  - Counters for `swipes_since_update` and rate-limit buckets. This moves `rate_limit_events` writes off Postgres.
- Add a `deck_refill` job kind in `jobs.py`. It runs the **existing** `deck()` ranking body, pulled out into `build_deck(board, n=60)`, and writes the ids to `dq`. Triggers:
  - Queue length below 25 when it is popped.
  - A taste version change (`taste.py` after an update).
  - A brief edit.
  - The `refresh` event of the catalogue cache (low priority, boards active in the last 24 h only).
  - A de-duplication key per board, so 100 pops cause 1 job.
- `GET /api/deck` becomes: pop K from `dq`, filter out `seen` and unavailable ids, hydrate from `item:*` (falling back to a `WHERE id = ANY(?)` query), push the impressions to the outbox, return. If the queue is empty (cold board), run `build_deck` inline once, as today, so behaviour never gets worse.
- Freshness after a taste update: when an update lands, the worker rebuilds the queue and **keeps the first 5 ids** that the client may already hold, so the deck doesn't jump.
- The A/B arm, `policy` and `score` are stored with each queued id, so `deck_events` stays correct when it is written at serve time.
- **Exit:** `/api/deck` p95 <80 ms on a warm queue at 1,000 virtual users, with the API CPU flat as the catalogue grows.

### Phase 4: scale the ranking itself (M–L)

- **Candidate generation:** add an HNSW index on `item_embeddings.mix` (consider `halfvec`, already planned in `optimisation-plan.md` #12). The builder pulls the top 1,500 by the board's query vector, plus a tag-prefilter set and an exploration sample, and ranks only those. This removes the whole-catalogue copy in every process.
- Replace the per-process `_DECK_CATALOGUE` with a **shared, versioned catalogue snapshot**: a compact msgpack or Arrow blob in Redis or object storage with a `catalogue_version` key. Workers load it once per version. API replicas then no longer need it at all.
- Run the ranking workers as a separately scaled deployment, and autoscale on `jobs` queue depth.

### Phase 5: infrastructure for many users (M)

- **API:** stateless replicas behind nginx or a load balancer (VPS: `docker compose --scale quenya-api=N`, or move to a container platform). Run Gunicorn with uvicorn workers, sized to CPU. Keep Vercel only for lightweight routes, or retire it for `/api/deck`, because its per-instance caches and background threads don't fit this design.
- **Postgres:** use the Supabase transaction pooler (6543) everywhere. Cap pool size per replica so replicas × pool stays under the pooler limit. Add a read replica for `/api/search`, `/api/taste` and admin reads. Partition `deck_events` and `swipes` by month, or archive old rows. Because the Supabase project is shared, plan a dedicated project before real scale.
- **HTTP:** Brotli/gzip on JSON (nginx `gzip on` for `application/json`). HTTP/2. `ETag` and `Cache-Control: private, max-age=30` on `/api/boards`, `/api/taste` and `/api/core`. Public CDN caching for `/api/brands` and other user-independent reads.
- **Payload:** replace the base64 `image_preview` in deck JSON with a ~30-byte **blurhash**/thumbhash string, decoded on the client. Retail images (not Vinted) go through a resizing CDN with sized variants such as `?w=800&fm=avif`.
- **Abuse and cost:** Redis token-bucket rate limits per user and IP, and LLM-task concurrency caps per user (taste and outfit jobs) so one heavy user can't starve the worker.
- **Exit:** a load test at 5k concurrent virtual users with error rate <0.5%, p95 deck <150 ms and swipe-batch <60 ms, and Postgres CPU <60%.

## 4. Target numbers

| Metric | Target |
|---|---|
| Time to first card (warm app) | <300 ms from cache, <1.2 s cold |
| Empty-deck stalls | 0 per 100 swipes |
| Top card image ready when shown | ≥95% |
| Swipe frame budget | 60 fps; no main-thread task >16 ms during a drag |
| `GET /api/deck` p95 | <80 ms (queue warm) |
| Swipe batch p95 | <60 ms |
| DB round trips per deck | ≤2 |

## 5. Risks

- **Ranking drift:** `build_deck` must produce the same output as today for the same inputs. Extend `test_rank_equivalence.py` to cover the queued path.
- **Stale queue after a taste update:** handled by version-tagged queues (`dq:{board}:{taste_version}`) and the keep-first-5 rule.
- **Sold items in a queue:** filter on pop against an `unavailable` set that `availability.refresh_items` updates.
- **Outbox loss** (the user clears storage before a flush): at most 5 swipes or 2 s. Acceptable, and taste learning tolerates it.
- **Redis as a new dependency:** every Redis read has a Postgres fallback, and the API runs, slower, without Redis.

## 6. Suggested PR order

1. Phase 0 metrics and the load-test script.
2. PWA buffer, refill at 8, and image prefetch/decode. This is the biggest win, and it is client-only.
3. Swipe batch endpoint and outbox (PWA and iOS), plus the cheap swipe count.
4. Deck endpoint round-trip cleanup and the bounded availability refresh.
5. Redis, `deck_refill` jobs and the queue-backed `/api/deck`.
6. HNSW candidate generation and the shared catalogue snapshot.
7. Service worker, blurhash, compression, ETags and the infrastructure scaling.
