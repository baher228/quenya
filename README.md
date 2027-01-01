# Quenya

[Public site](https://quenya.co.uk) · [iOS app](ios/README.md) · [Private beta](docs/private-beta.md) · [Staff dashboard](https://app.quenya.co.uk/admin) · [AWS deployment](deploy/aws/README.md)

Quenya builds outfits from second-hand Vinted listings and UK retailers. Start with a brief like *“Summer wedding, under £300, no black shoes”*, then swipe through individual pieces. Quenya learns what you keep, assembles a full look and lets you lock a favourite piece while you swap the rest.

Each board learns independently. Saving trainers on a streetwear board won't change the recommendations for your wedding outfit.

The catalogue held **143,000+ listings** in January 2027, including historical items retained for swipe history. The native iOS app is in private beta. Checkout is simulated.

## Production architecture

CloudFront serves the public site and web app from private S3 storage. Requests for data and images go to FastAPI in the AWS London region. The iOS app uses the same API at `https://app.quenya.co.uk/api`.

```mermaid
flowchart TB
    Web["Browser"] --> Edge["CloudFront"]
    iOS["SwiftUI app"] --> Edge
    Edge -->|Static files| Sites["S3 · web app and marketing site"]
    Edge -->|Uncached requests| ALB["Application Load Balancer"]
    ALB --> API["FastAPI · ECS Fargate"]
    API --> Media["S3 · private media"]
    API <--> DB[("RDS PostgreSQL · Multi-AZ")]
    Worker["Background worker · ECS Fargate"] <--> DB
    Schedule["EventBridge Scheduler"] --> Tasks["Fargate imports and cleanup"]
    Tasks --> DB
    Tasks --> Media
```

- **API.** The load balancer routes requests to healthy tasks. ECS scales between two and six API tasks based on CPU usage.
- **Background work.** The API records jobs in PostgreSQL. A separate [worker](backend/app/worker.py) claims jobs and renews its leases while processing taste updates and outfit generation.
- **Catalogue.** [Scheduled tasks](deploy/aws/runtime.js) import listings and process upload deletions. The database stores catalogue records, boards and swipe history. Private media and migration backups use separate S3 buckets.
- **Releases.** [GitHub Actions](.github/workflows/ci.yml) publishes both sites after checks pass on `main`. It verifies assets before uploading HTML. Backend releases use a separate ECR image digest and CloudFormation rollout.

## How it works

1. **Brief.** Each style (board) starts from a brief: what you want, budget per outfit, favourite brands, sizes, gender, niche level and whether to include shoes. Every style is independent and learns only from its own brief and swipes.
2. **Style decoder.** The style decoder maps slang and references to known styles ("dress like Central Cee" → trackie / roadman, "Carti fits" → opium) using a 56-entry glossary (`backend/app/data/style_glossary.json`). Only the matching styles' short notes go into later prompts, at most 3.
3. **Swipe deck.** Listings are ranked against the style's taste profile. A few exploration cards keep the deck from narrowing too early.
4. **Taste learning.** After every 8 swipes, the taste task updates the profile (likes, avoids, palette, rules). A like or avoid only sticks when your keep rate for that tag is clearly above or below your usual rate on that style, and old entries fade when your swipes contradict them.
5. **Outfits.** The AI stylist builds outfits from a ranked pool. You can lock pieces, swap one piece or reject an outfit with a reason. Review a test order in the app. Confirmation creates a simulated order that staff can process in the dashboard. No money or goods change hands.
6. **Find & uploads.** Search the catalogue or run a live search, and upload inspiration photos. The AI reads each photo and files it under the right style.

Sold or out-of-stock products are hidden from decks, outfits and Find. They're kept in the database, so swipe history stays intact.

## AI providers and product tagging

All model tasks use Cursor's `cursor-agent` CLI by default. Set `QUENYA_LLM_PROVIDER=openai` to use an OpenAI-compatible API instead; its base URL defaults to `https://api.openai.com/v1`. Cursor uses `QUENYA_CURSOR_MODEL` for every task and `QUENYA_CURSOR_FALLBACK_MODEL` for transient retries (default `composer-2.5-fast`; empty disables fallback), while OpenAI mode uses the per-task model constants in `backend/app/prompts.py`.

| Task | What it does |
|---|---|
| `tagger` | Tags every listing: slot, category, colours, aesthetics, formality, niche level |
| `taste` | Updates a style's taste profile from swipes and feedback |
| `stylist` | Builds outfits from the ranked pool |
| `reader` | Reads inspiration photos |
| `router` | Routes briefs and photos to the right style |
| `decoder` | Maps style slang to glossary styles |

The local product tagger (`QUENYA_TAGGER=local`, the default) transfers tags from nearby non-local GPT-tagged products in CLIP space. It also stores image, text and combined vectors for newly tagged live-search items. Set `QUENYA_TAGGER=llm` to tag products through the configured model provider. `QUENYA_LLM_DAILY_CAP` limits logged model attempts per UTC day and defaults to 300.

Cursor mode requires the `cursor-agent` executable and `CURSOR_API_KEY`. The development server below can simulate model responses without credentials.

## Repository layout

```
backend/            FastAPI app (Python 3.12)
  app/main.py       app entry, images, AI task stats
  app/phase2_api.py boards, deck, swipes, taste, outfits, search, uploads, checkout
  app/llm.py        Cursor CLI / OpenAI-compatible client (call_task)
  app/prompts.py    model task prompts
  app/taste.py      taste updates + evidence gate
  app/rank.py       deck ranking, exploration
  app/outfits.py    outfit pool + stylist content
  app/styles.py     style glossary + decoder
  app/sources/      Vinted, UK retail/sport readers, catalogue crawl
  app/db.py         SQLite locally, PostgreSQL on RDS in production
  app/jobs.py       Job queue and task handlers
  app/aws_runtime.py  AWS task entry point
  tests/            pytest suite
frontend/           Staff dashboard and invite handoff (/admin and /open)
marketing/          Public styling demo, waitlist and privacy notice
ios/                SwiftUI app for invited testers
deploy/aws/         CloudFormation templates, runtime and site publishing
scripts/            Local cross-client rehearsal
scraper/            UK laptop worker for category pages → Supabase (see scraper/README.md)
supabase/           SQL for the scraper's listings table
```

## Running locally

Use Python 3.12 and Node.js 22. Run each block from the repository root in a POSIX shell. Start long-running services in separate terminals.

### Local API without model keys

The [development server](ios/scripts/dev_backend.py) uses deterministic model responses and disables live catalogue fetching. A fresh checkout starts with an empty database. Run it only on a trusted network because it binds to all interfaces.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e 'backend[dev]'
mkdir -p backend/data
PYTHON_DOTENV_DISABLED=1 QUENYA_WARM_CACHES=0 \
  DB_PATH="$PWD/backend/data/dev.db" QUENYA_IMAGE_DIR="$PWD/backend/data/images" \
  .venv/bin/python ios/scripts/dev_backend.py
```

Check [local readiness](http://localhost:8000/api/ready). The schema check on `/api/health` applies to PostgreSQL. For account setup and invite flows, see the [private beta guide](docs/private-beta.md).

### API with model access

Stop the development server first. Configure the provider in a local `.env` using [.env.example](.env.example) as a reference. The `embed` extra installs Torch and OpenCLIP for local tagging.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e 'backend[dev,embed]'
# .env in the repo root:
#   CURSOR_API_KEY=...
#   TAVILY_API_KEY=...      # retail page extraction and live search
cd backend && ../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Without `QUENYA_DATABASE_URL`, the backend uses SQLite at `backend/data/quenya.db` and stores images on disk.

### Web clients

```bash
cd frontend && npm ci && npm run dev   # http://localhost:5173, proxies /api and /img to :8000 (override with QUENYA_API)
```

```bash
cd marketing && npm ci && npm run dev   # http://localhost:5174
```

### Seed a local catalogue

These commands contact external services. Use the full backend environment above and check that the database points to your local instance before running them.

```bash
cd backend
../.venv/bin/python -m app.ingest --source vinted --per-query 10
../.venv/bin/python -m app.ingest --source retail --per-query 5
../.venv/bin/python -m app.catalog_seed --per-category 15
../.venv/bin/python -m app.tag --limit 1000 --concurrency 4
```

## Configuration

| Variable | Purpose |
|---|---|
| `QUENYA_LLM_PROVIDER` | `cursor` (default) or `openai` |
| `CURSOR_API_KEY` | Cursor CLI key; required for Cursor on a real server |
| `QUENYA_CURSOR_MODEL` | Cursor model for all tasks; default `gemini-3.7-flash-high` |
| `QUENYA_CURSOR_FALLBACK_MODEL` | Cursor model for transient retries; default `composer-2.5-fast`; empty disables fallback |
| `QUENYA_CURSOR_BIN` | Optional path to `cursor-agent`; otherwise resolved from `PATH` or `~/.local/bin` |
| `QUENYA_CURSOR_TIMEOUT_S` | Cursor subprocess timeout; default 120 seconds |
| `QUENYA_LLM_API_KEY` | API key for the OpenAI-compatible fallback |
| `QUENYA_LLM_BASE_URL` | OpenAI-compatible endpoint; default `https://api.openai.com/v1` |
| `QUENYA_LLM_DAILY_CAP` | Maximum logged LLM attempts per UTC day; default 300 |
| `QUENYA_TAGGER` | `local` (default) or `llm` |
| `TAVILY_API_KEY` | Tavily Extract/Search for retail pages and live search |
| `QUENYA_VINTED_PROXY_KEY` | Shared key for Vinted proxy requests |
| `QUENYA_VINTED_PROXY_URL` | Vinted search proxy base URL (production uses https://app.quenya.co.uk) |
| `QUENYA_DATABASE_URL` | PostgreSQL URL for the `quenya` schema. AWS tasks build it at startup |
| `QUENYA_IMAGE_STORE=s3` + `QUENYA_S3_BUCKET` | Private media storage on AWS |
| `QUENYA_IMAGE_STORE=supabase` + `SUPABASE_URL`, `SUPABASE_SECRET_KEY` | Legacy storage option for the bucket `quenya-img` |
| `SUPABASE_DB_URL` | Used by the importer and the scraper worker |
| `QUENYA_SHARED_CORE=1` | Turns the archived cross-board "Across your boards" layer back on (off by default) |
| `DB_PATH` | SQLite path for local dev |

## Legacy Supabase imports

The following tools target the older Supabase workflow. For the London production database, follow the [AWS release and restore guide](deploy/aws/README.md).

```bash
cd backend
../.venv/bin/python -m app.pg_migrate --sqlite DB --images DIR --uploads DIR   # SQLite → Supabase
../.venv/bin/python -m app.supabase_import --from-file batch.jsonl [--per-shop N] [--exclude-source domain]  # JSONL → Supabase, tags each new item
```

Both are insert-only and safe to re-run. The importer skips rows marked out of stock, but `availability` in a scrape is only correct as of scrape time, so re-check stock live before importing.

## Tests and checks

Run these from the repository root after creating the virtual environment. Model calls use test doubles. To exercise PostgreSQL, set `QUENYA_TEST_PG_URL` to a disposable test database.

```bash
.venv/bin/pip install -e 'backend[dev,scrape]'
(cd backend && ../.venv/bin/ruff check . && ../.venv/bin/pytest)
(cd frontend && npm ci && npm run build)
(cd marketing && npm ci && npm run build)
(cd deploy/aws && npm ci --ignore-scripts && npm test)
```

## Known limits

- Live search depends on external marketplaces. Vinted can reject requests even when the saved catalogue is available.
- Vinted doesn't say when a listing sells, so sold Vinted items aren't re-checked after they're fetched.
- Some UK retailers block automated access; `scraper/` runs from a UK laptop to cover category pages.
- Checkout is simulated: it opens the real listings, but no payment is taken.
