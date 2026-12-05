# Quenya round 2: faster requests and a smarter feed

This follows `docs/feed-performance-plan.md`. That plan covers infrastructure: buffering, the swipe outbox, per-style card queues, Redis and scaling. This one covers **the code that runs inside a request** and **the ranking algorithm itself**.

The aim:
- every request returns quickly;
- the deck changes on **every swipe**, not every 10;
- the wait for outfits and taste updates disappears from the user's path.

Baseline: `main` at `611cca0`. File and line references are to that commit.

## Part A: speed fixes that don't change results

All of these must leave rankings unchanged. `test_rank_equivalence.py` stays green and gets extended.

### A1. Compute each card score once, with numpy, in the embedding ranker (S, high impact)

`choose_bootdiv` (`embedding_ranker.py:264`) runs **once for each card it picks**, so 10–20 times per deck request. Every run:
- rebuilds the liked and passed vector lists from all swipes;
- recomputes the brief and history z-stats against the 3,000-row catalogue sample, two 3000×512 matrix products;
- calls `score_item()` in plain Python for each of about 500 candidates, which means token normalisation plus word-boundary regexes;
- builds the diversity penalties as a Python list comprehension.

`score_item` for the same item is also recomputed in `rank_items`, `rank_candidates`, `add_exploration` and the `deck_events` write.

Fix:
- **Once per request:** stack candidate vectors into a matrix `V` (m×512, float32) and liked/passed matrices `L` and `P`. Compute `tag = score_item(...)` for each candidate. Cache the brief z-stats.
- **Once per pick:** bootstrap weights → `q` (one weighted sum of rows) → `V @ q` in one matrix product → z-score → `+ tag`. Diversity becomes `max(V @ R.T, axis=1)` over the last 5 picks.
- Expected: deck CPU on the embed arm drops by about 10–50×. The output is identical because the RNG draw order is preserved.

### A2. Precompile tag scoring (S, high impact)

`_match_score` (`rank.py:260`) loops over profile weights × item tokens and runs a regex match for the half-weight fuzzy hits. It does that for every catalogue item (up to `DECK_CANDIDATE_LIMIT = 5000`) on every request.

Fix:
- Normalise item tokens **once, when the catalogue is loaded**, and store them on the cached row.
- For each `(profile, taste version)`, build a dict `token → weight` covering exact hits and the precomputed half-weight whole-word hits against the catalogue vocabulary, which has only a few thousand distinct tokens. Scoring an item then becomes `sum(lookup.get(t, 0) for t in tokens)`.
- Cache the compiled matcher by `(profile_id, taste_version)`.

### A3. Take taste updates off the request path (S)

`POST /api/taste/update` calls the model (`cursor-agent` is a **new CLI subprocess on every call**) inside the HTTP request. That blocks one of only about 40 threadpool threads for the 5–60 s the model takes. The client then waits on it before the profile refreshes.

Fix:
- Enqueue a `taste_update` job, de-duplicated per board, return 202 at once, and push the new version back on the next `/api/deck` or `/api/taste` response.
- Use the HTTP provider for anything latency-sensitive. Keep `cursor-agent` only for batch tagging, or keep a warm worker process.
- After B1 the deck no longer waits on this job anyway.

### A4. Speculative outfits (M, high perceived impact)

Today "Build outfits" scans the whole live catalogue (`generate_outfits`, `phase2_api.py:1372`), builds a pool, calls the stylist model, and the client polls every 1.5 s. The user waits for all of that.

Fix:
- When a board has ≥8 new swipes since the last outfits and the user is still swiping, enqueue a **low-priority outfit job**. Cache its result keyed by `(board, taste_version, swipe high-water mark)`. Pressing the button usually just returns the cached result.
- Replace polling with **server-sent events** (or a 25 s long-poll), and stream each outfit as it is validated, so the first one shows in a fraction of the time.
- Build the outfit pool from the same candidate retrieval as the deck (B5), not a full catalogue scan, and cache it per `(board, taste_version)`.
- Prefetch outfit images the moment a result arrives, using the PWA prefetcher from #144.

### A5. One request at startup (S)

Today the PWA loads in a chain: `api.me()`, then `api.boards()`, then `api.taste()`, then `api.deck()`, each waiting for the one before.

Fix: add `GET /api/bootstrap`, which returns the user, boards, the active board's taste and its first deck page in one response. That removes three round trips, about 300–600 ms on mobile, from every cold open.

### A6. Smaller items

- `Card` (`Deck.tsx`) re-renders all three cards on every swipe. Wrap it in `React.memo` and pass a stable `onDecide` (read the top item from a ref) so only the new card renders.
- `swipe` returns counts from `unconsumed_signals()`, which runs 4 queries including a join. Replace it with one `count(*)`. This is already listed in round 1, but it's cheap enough to land first.
- `deck()` reads the swipe table 3 times. Read it once and derive `swiped`, `swipes` and `swiped_items` from that one read.

## Part B: algorithm improvements

Every change here goes through the replay evaluator that already exists. `replay_eval.py` reports AUC, precision@5 and lift@5 with a cluster bootstrap and p-values against a baseline policy, and `sim_eval.py` runs simulated users. **Rule: a policy ships only if it beats the current arm on replay AUC and p@5 with p<0.05, and doesn't drop the keep rate in the live A/B arm.** The arm assignment (`get_or_assign_ranker_arm`) and `deck_events` logging are already in place for the live test.

### B1. Learn from every swipe (the biggest quality change)

Today the tag arm's scores only change when the model writes a new taste version, which happens every 10 swipes. Within those 10 swipes the deck can't react. The embed arm recomputes `mean(liked) − 0.5·mean(passed)` from scratch on every request, at O(swipes) cost, with no notion of recency.

Fix: keep a small **online user state** per board and update it in O(1) on each swipe.
- **Embedding preference:** `u ← γ·u + w·v_item`, with `w = +1` for keep, `−0.5` for pass, `+1.5` for a detail-open followed by a keep, and `γ ≈ 0.97`, so recent swipes count more. This is exponential recency decay, as feed rankers use.
- **Tag preference:** a Beta–Bernoulli posterior per tag (kept and passed counts with a prior at the board's base rate). The evidence z-scores in `taste.py` (`_evidence_z`, `SUPPORT_Z = 1.5`) already compute this data. Use it **live** for the numeric weights instead of waiting for the model.
- The model's taste task still runs every 10 swipes, now in the background (A3). It writes the readable profile, the rules and palette, and new labels. It no longer controls the numbers the deck uses minute to minute.
- With the card queue from round 1, a swipe batch triggers a cheap **re-rank of the queued cards** with the updated state, so the next refill already reflects the last few swipes.

### B2. Several interests per style instead of one average

One average vector blurs mixed taste. Keeping both "techwear shells" and "tailored wool coats" averages to a point that matches neither. Pinterest solved the same problem with medoid clustering (PinnerSage).

Fix:
- Cluster each board's kept items into k ≤ 4 medoids, weighted by recency, and recompute every 10 swipes.
- Retrieve candidates near **each** medoid, and give each interest a share of deck slots in proportion to its weight. Keep one slot for the brief vector, so the stated intent is never lost.

### B3. One model for scoring and exploration

Today exploration is two separate mechanisms:
- the tag arm uses a fixed schedule, `rate = max(0.15, 0.35 − 0.005·swipes)`, with random weighted picks;
- the embed arm uses a Poisson bootstrap.

Fix:
- Fit a **per-board Bayesian logistic regression**. Features: the item vector reduced to 64 dimensions with PCA, matches against the top tags, price relative to budget, the secondhand flag, and brand preference. Its prior mean comes from the brief and the shared core profile.
- Update it online per swipe; a few hundred observations is enough for that size.
- Score with **Thompson sampling** (one draw from the posterior per deck build), so exploration shrinks automatically as the model gets confident instead of following a hand-tuned curve. This replaces both the explore schedule and the bootstrap. It is small enough to run in microseconds per candidate with numpy.

### B4. Diversity with MMR in one matrix operation

Fix: pick the deck greedily with maximal marginal relevance, `λ·score − (1−λ)·max cos(item, already picked)`, computed on the candidate matrix. The current lookalike rules (`LIKE_LOOKALIKE_COS = 0.95`, `DISLIKE_LOOKALIKE_COS = 0.90`) stay as hard filters. Tune λ by replay on the diversity-versus-keep-rate trade-off.

### B5. Two-stage retrieval from several sources

Fix: run the candidate sources in parallel, merge and de-duplicate them, rank once, then re-rank with the business rules.
1. **ANN by interest medoid** (pgvector HNSW on `mix`, round 1 phase 4): the top 300 per medoid.
2. **Tag inverted index**: items matching the board's top live tag weights.
3. **Co-likes** ("kept X, also kept Y"): a nightly job that builds item-to-item neighbours from all users' swipes, with a minimum support of about 3 co-likes and a popularity discount so best-sellers don't dominate. This is the one collaborative signal the system lacks today, and it is what makes feeds feel like they "get" you.
4. **Fresh listings**: items fetched in the last 24 hours that match the brief, with a small boost so new stock surfaces. Vinted items sell fast.
5. **Live Vinted results** for the board (already in place, `profile_live_items`).
6. **Brief and shared-profile prior** for cold start, under 5 swipes.

The re-rank keeps today's rules: secondhand share, shoes, the accessory cap and size fit.

### B6. Implicit signals from the client

Add these optional fields to each swipe in the batch:
- `dwell_ms`: time the card was on top;
- `opened`: whether the detail sheet was opened;
- `image_failed`.

Use them as follows:
- An open counts as a strong positive.
- A pass in under 400 ms counts as a strong negative. A slow pass counts as a weak one.
- Items whose image fails for several users get demoted globally. Broken cards are the least smooth thing a feed can show.

### B7. Quality priors and keeping cards available

- **Global item prior:** a smoothed keep rate per item across all users, `(keeps + α·p) / (shows + α)`. Use it as a feature, and drop items that are clearly unpopular after enough impressions.
- **Sold-item pressure:** availability checks (`refresh_items`) should look first at items **already sitting in queues**, so sold Vinted cards are removed before anyone sees them, not after.

## Part C: suggested order

| # | PR | Type | Effort | Gate |
|---|----|------|--------|------|
| 1 | A1 + A2 + A6: vectorised bootdiv, compiled tag matcher, cached scores, one swipe read, memoised `Card` | speed, same results | S–M | rank-equivalence tests; deck p95 before and after |
| 2 | A3: taste update as a job, HTTP provider for live tasks | speed | S | no request >2 s on the deck/swipe path |
| 3 | A5: `/api/bootstrap` | speed | S | cold time-to-first-card |
| 4 | B1: online user state (decayed vector + Beta tag weights) | algorithm | M | replay AUC/p@5 better than both arms |
| 5 | A4: speculative, streamed outfits | perceived speed | M | median "Build outfits" wait under 1 s |
| 6 | B6: implicit signals in the swipe batch (needs the round-1 outbox) | algorithm | S | replay with the new features |
| 7 | B2 + B4: multi-interest retrieval + MMR | algorithm | M | replay + live A/B keep rate |
| 8 | B3: Bayesian logistic + Thompson sampling | algorithm | M–L | replay + live A/B; replaces both arms if it wins |
| 9 | B5 + B7: co-likes, fresh-stock and popularity priors | algorithm | M | live A/B on keep rate and session length |

Items 1–3 can each land within a day and have no product risk. Item 4 is the change users will notice most: the deck starts reacting to every swipe.
