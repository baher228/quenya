# Quenya on AWS · UK private beta

**Decision** — Start in London (eu-west-2). Keep the app’s public addresses, move FastAPI and its background processes to ECS Fargate, and put Quenya’s data in private RDS PostgreSQL across two Availability Zones. Keep the current websites and model providers during the cutover. Target **$487/month gross AWS spend** with a $600 forecast alarm. Use the [interactive budget](aws-budget.html) to change capacity, credit eligibility and expiry.

This is a sizing hypothesis from the repository and public prices. No live traffic, account balance, expiry, database footprint or vendor invoices have been measured. Confirm these before enabling production. London is the first choice for a UK audience. Audit third-party data flows separately.

## First release decision

Launch the first wave at **100 daily active testers** only after the load and restore rehearsals below. Keep invitations as the fallback. Treat the move to AWS, opening registration and changing AI providers as three separate releases. Keep the existing production host available until the new service passes a full week of checks.

| Owner | Before switching traffic | Evidence required |
|---|---|---|
| Platform | Inventory the running deployment and build London staging with CDK. Check current [dependency alerts](https://github.com/baher228/quenya/security/dependabot) against the release image. | Record deployed versions, eliminate or mitigate critical runtime findings and document residual risk. |
| Backend | Run schema migrations through `0012_wardrobe`. Verify the API role owns the private tables or has narrow policies. Keep both app versions compatible. | Restore test, count and checksum report, negative cross-account tests and verified deletion. |
| iOS and identity | Keep the same Cognito pool and client if configured. Exercise password recovery, Apple, Google and old invite sessions on devices. | Returning users retain their exact user ID, saved pieces, styles and allowances. Leave unverified providers disabled. |
| Catalogue and AI | Benchmark one London batch and a replay of peak user jobs. Disable duplicate VPS timers before enabling new schedules. | Report successful sources, listing age, spend per usable item, job time and outfit save rate. |

## What the customer should notice

| Journey | Proposed acceptance target | Change |
|---|---|---|
| Open Swipe | First usable card p95 under 1.5 s on the agreed UK mobile test network, cold app with warm service | Save the next deck per style, return metadata before work starts, prefetch images locally |
| Keep or pass | Local feedback within 100 ms at p95, fewer than 1 in 100 sessions stall for a refill | Optimistic UI, idempotent swipe IDs and bounded retries. Reconcile rejected writes and support undo |
| Refill | p95 server time below 300 ms for a prepared deck | Refill before 10 cards remain. Serve valid candidates during reranking |
| Build an outfit | Acknowledge within 500 ms at p95. First outfit within 15 s at p95 on a populated catalogue | Prioritise explicit requests, return one look, save it to history, defer optional try-on |
| Wardrobe and previews | First wardrobe page under 500 ms server p95. Preview requests survive leaving the screen | Paginate owned, saved and bookmarked looks. Return the flat lay immediately and poll for optional renders |

Measure app timings separately from server timings. Track cold vs warm, device, network and source CDN. Gate changes on outfit saves, repeated pieces, unavailable items and size uncertainty too. A faster feed full of stale listings fails the release.

## End-to-end architecture

[Download both diagrams and the migration runbook](architecture.pdf)

### Current deployment model

![Current Quenya architecture, including the VPS worker, shop collector and external AI services](architecture-current.png)

The map follows the beta branch at [9c688a3](https://github.com/baher228/quenya/commit/9c688a3). Arrows show the main request and data paths. The app reads responses back over the same HTTPS connections. The four numbered steps show the interactive path. The other rows show media, jobs and catalogue ingestion.

Evidence comes from [iOS configuration](../ios/Quenya/Config/AppConfig.swift), [app routing](../frontend/vercel.json), [marketing routing](../marketing/vercel.json), [VPS deployment](../deploy/vps/README.md), [containers](../deploy/vps/docker-compose.yml), [shop collection](../scraper/README.md) and [gallery publication](../backend/app/gallery.py). Check deployed settings before copying any data. R2, model providers and persistence depend on environment settings. The UK scraper is a supported workflow with no confirmed production schedule.

### Proposed first AWS deployment

![AWS London with separate API, background worker, scraper tasks, private storage and Multi-AZ PostgreSQL](architecture-aws.png)

Use an [Application Load Balancer for ECS](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/alb.html), [EventBridge Scheduler for batch tasks](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/tasks-scheduled-eventbridge-scheduler.html) and [RDS with a single standby](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.MultiAZSingleStandby.html). The Vercel web origins and third-party AI providers stay in place during the first migration. The API authorises private uploads and reads. Keep all private images outside public site assets.

### Accounts, Wardrobe and photo storage

- **Sign-in.** Follow the [registration runbook](member-registration.md). The current code supports optional Cognito managed login with an authorization code and PKCE. The API exchanges the code, identifies the account by pool and subject, and issues a Quenya session. Keep the client secret on the server. Changing pool IDs breaks those mappings without an explicit migration. Keep `QUENYA_OPEN_SIGNUP=0` through cutover. Resolve upstream Apple grant revocation before production Apple signup. Verify regional setup, email delivery and [Cognito charges](https://aws.amazon.com/cognito/pricing/) against actual monthly active users. The base scenario assumes unused eligible free-tier capacity for direct and social sign-ins. Budget separately for excess usage, messaging and paid features.
- **Data ownership.** Copy users, sessions, member identities, fit profiles, private JPEGs, styles, swipes, wardrobe ownership, liked outfits, usage windows, jobs, test orders and staff approvals together. Saved pieces derive from liked swipes, Owned is explicit and bookmarked outfits come from liked verdicts. Keep stable item IDs across imports. Reject any cross-account result. Test all three collections with multiple styles and verify that image responses remain private and uncached.
- **Media.** Initially restore `member_photos.photo` and `beta_usage.image` as database bytes. They are outside a normal object-store copy. Keep user photos out of model requests. Migrate these bytes separately only if warranted by backup size or latency. Copy to a private encrypted prefix, verify checksums, record an owner-scoped key, then switch reads behind a flag. Authenticate before returning any short-lived link. Handle deletion during backfill and expire obsolete versions and backup copies on schedule. Retain the database fallback only for a bounded rollback period.
- **Limits.** Preserve London calendar windows and [beta allowances](../backend/app/allowances.py). Defaults are 40 swipes and two taste updates per day, three outfits and one preview per week per member. [Preview generation](../backend/app/look_preview.py) additionally caps attempts at five per user and 100 globally per rolling day by default during beta. Verify overrides and restore reservations before starting workers. A durable preview job needs its own lease and idempotency key so a retry after the existing five-minute reservation cannot double charge.
- **Later AI experiment.** Compare Bedrock text models on anonymised briefs offline. Record JSON validity, budget adherence, p95 latency, acceptance and cost per saved look. Run a separate image trial on permitted catalogue references. Reject inconsistent garments, blocked media or unsafe outputs. Roll out one provider at a time behind a flag with a quick fallback. No personal try-on is enabled by this move.

### From a swipe to the landing page

The diagram below describes the target contract. The API participant includes routing through Vercel and the load balancer. Outfit jobs already exist. Moving the optional image preview into a job and preparing decks ahead of time are proposed changes.

```mermaid
sequenceDiagram
    participant Phone as iOS
    participant API as FastAPI
    participant DB as RDS
    participant Worker as ECS worker
    participant AI as AI provider
    participant Web as Admin and website
    Phone->>API: Open a style
    API->>DB: Read prepared deck and exclude seen items
    API-->>Phone: Cards and permitted image URLs
    Note over Phone: Prefetch and cut out garments locally
    Phone->>API: Keep or pass with unique action ID
    API->>DB: Persist swipe and queue refill when low
    API-->>Phone: Acknowledge swipe
    Phone->>API: Request one outfit
    API->>DB: Claim matching result or create a job
    API-->>Phone: Job ID
    Worker->>DB: Lease job and read style, budget, brands and sizes
    Worker->>AI: Request styling if needed
    AI-->>Worker: Candidate selection
    Note over Worker: Verify stock and flag unconfirmed sizes
    Worker->>DB: Save outfit and history
    Phone->>API: Read authorised job result
    API-->>Phone: Outfit and flat lay
    opt User requests a model preview
        Phone->>API: Request preview
        API->>DB: Check quota and enqueue once
        API-->>Phone: Job ID, continue browsing
        Worker->>AI: Submit permitted garment references
        AI-->>Worker: Preview image
        Worker->>DB: Record private S3 key and status
        Phone->>API: Check preview status
        API-->>Phone: Short-lived authorised image URL
    end
    Phone->>API: Like outfit
    API->>DB: Save verdict for staff review
    Web->>API: Staff selects an outfit for publication
    API->>DB: Save approved selection and caption
    Web->>API: Public site requests featured outfits
    API-->>Web: Approved product details only
```

**Checkout stays simulated.** The app submits a test order to the API. Staff manage fulfilment in the dashboard. Production payment processing and retailer purchases are outside this migration.

## Where work runs

1. **ECS Fargate + ECR.** Start with two 1 vCPU / 4 GiB Linux x86 API tasks across zones, one Uvicorn process each, and one warm 1 / 4 worker. Test peak RSS before increasing concurrency. Split API, worker and importer builds to keep Torch, model weights and the Cursor CLI off paths that do not need them. Pin versions and verify checksums. Replace the VPS shared cache with versioned model artifacts and bounded per-task scratch space. Warm before readiness. Benchmark ARM compatibility later.
2. **Application Load Balancer + ACM + VPC.** Terminate HTTPS, use /api/ready for target health and a separate liveness check. Preserve app.quenya.co.uk, /api, /img, /open, /admin, waitlist and featured outfits. Validate invite links, proxy headers, cookies, rate limiting and CORS. If Vercel proxies requests, protect the origin against direct bypass with a rotated origin header injected server-side. Never cache authenticated responses.
3. **Network choice.** For the costed beta, use public task addresses for outbound dependencies, API ingress exclusively from the ALB security group and no worker ingress. Use private isolated DB subnets and grant 5432 only to authorised task groups. Use an S3 gateway endpoint. Verify retailer access from London before cutover. If fixed egress or private compute is required, reprice private subnets with redundant NAT and data processing. [Fargate networking](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/fargate-task-networking.html)
4. **RDS PostgreSQL Multi-AZ with one standby.** Start with db.t4g.large, 100 GB gp3 only if restore and index builds leave at least 30% free. Match the source major version where supported. Validate vector(512), pg_trgm, extension schema, search path, grants and query plans against the [RDS extension list](https://docs.aws.amazon.com/AmazonRDS/latest/PostgreSQLReleaseNotes/postgresql-extensions.html). Use verified TLS, encryption, deletion protection, 14-day automated backups and a restore drill. The standby provides failover, not extra read capacity. Target recovery within 60 minutes and at most 5 minutes of lost writes for a logical restore. Measure both.
5. **EventBridge Scheduler → ECS RunTask.** Port existing 2-hour, 3-hour and daily timers from deploy/vps, including retention. Enforce a per-source lock and bounded concurrency. Alert on failed task exits and stale last-success timestamps as well as scheduler delivery failures. Retry safely with jitter. Use Spot only for restartable imports after interruption testing.
6. **S3** with Block Public Access, encryption, short-lived signed reads and lifecycle rules per data class. Implement an S3 adapter in backend/app/images.py and replace provider-specific URL handling in embed.py. Transfer permitted objects by key and checksum. Keep user photos private, support deletion and strip unnecessary metadata. Keep Vinted on its source CDN and retail persistence off by default. Keep iOS cutouts on device.
7. **Web hosting.** Leave both Vite deployments on Vercel until backend stability is proven. If moving them reduces the total bill or simplifies operations, use private S3 origins with CloudFront origin access control. Cache hashed assets long-term, revalidate HTML and preserve SPA deep links. Test both vercel.json rewrite sets. Keep auth, API and admin data outside the static cache. [CloudFront rates](https://aws.amazon.com/cloudfront/pricing/)
8. **Operations.** Reproducible infrastructure via AWS CDK in TypeScript. Separate production and disposable staging accounts, verify credit sharing first. IAM Identity Center with MFA, GitHub Actions OIDC, separate task and execution roles, Secrets Manager and least-privilege access. CloudWatch for structured logs, alarms and deploy markers, retain Sentry initially. Redact photos, tokens, prompts and personal data. Set log retention and sample successful requests.

## Fix the bottlenecks before buying capacity

- **Feed.** backend/app/phase2_api.py calls deck_catalogue and ranks the full pool on refill. Profile with real catalogue cardinality. Filter indexed eligibility first, then rerank a bounded pool with some exploration. Materialise 40–60 candidate IDs per tester and board in Postgres. Version by style, budget, brands and taste. Exclude recent swipes and revalidate stock, size and price on serve and outfit proposal. Preserve discreet warnings for unconfirmed sizes. Compare relevance with the current ranker in shadow mode.
- **Queue.** Set QUENYA_JOB_RUNNER=worker and move remaining taste, prefetch and live background threads out of API processes. Keep existing Postgres leases, heartbeats and deduplication. Prioritise interactive jobs over speculative prefetch. Cap each provider’s concurrency and retries. Preserve job records used for outfit history. The VPS worker has a 180 s grace period. Fargate allows up to [120 seconds](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task_definition_parameters.html). On termination stop claiming, checkpoint, let unfinished leases recover and test duplicate delivery. Reconcile ambiguous paid calls before retry.
- **AI.** look_preview.py currently waits up to 95 seconds on a provider. Introduce a versioned 202 job API with idempotency and authenticated status retrieval before routing through new proxies. Keep old clients compatible during rollout and test timeouts. Generate only on request, reuse identical authorised results, retain the weekly account quota and the separate daily abuse limits, then add a hard currency budget. Preserve Cursor/OpenAI and Tavily initially. Benchmark Bedrock later on the same briefs, schema validity, latency, outfit acceptance and cost per saved outfit. Verify regional model access, data handling and credit eligibility before switching.
- **Limits.** backend/app/db.py allows up to eight connections per process. Budget all replicas, imports and rolling deploy overlap below 70% of actual max_connections. Reuse connections and release them before external calls. Add RDS Proxy only if connection churn remains material.

## Shop workers · collect once for everyone

The existing VPS runs app.ingest for Louis Vuitton every two hours, Vinted every three hours and retail daily. Keep those tasks and their tagging and embedding time in the imports line until overlap is measured. The separate scraper/scrape.py category collector needs its own task definition and budget. Do not multiply scrape volume by user count.

**Coverage.** scraper/shops.toml has 203 entries, 164 enabled across 163 hosts. 160 entries are marked any and four are UK-only. These are configuration counts, not verified live integrations. The default apparel filter only selects 96 of the 160. Build an explicit manifest per category using the selection rules in scraper/scrape.py. Avoid repeating a Shopify feed for tees and accessories where a single authorised fetch can supply both. Count each additional required category pass in the calculator. Probe a small sample on London infrastructure before rollout. Keep blocked sources disabled or use an approved feed.

**Proposed path**

1. Run EventBridge Scheduler every six hours. A short ECS collector claims due batches in Postgres using expiring leases. Spread daily work across four windows. Start with one task per window, four different hosts concurrently and a second task only if backlog threatens freshness. No idle scraper fleet. For a small set of urgent sources schedule targeted checks separately.
2. Run the existing CLI with explicit shop keys and category, four workers, one sequential stream per host across all tasks. Preserve request caps, five-second pacing plus jitter and stop-on-challenge. Respect stricter source limits, honour Retry-After, back off and disable repeatedly failing sources. Keep access credentials isolated from the user API.
3. Write permitted JSONL to a private S3 staging prefix with short retention and a manifest recording run ID, shop, category, checksum and completeness. Port the file importer to read manifests into RDS. Persist progress outside Fargate scratch storage. Upsert by stable source ID, normalise currency, deduplicate URLs and enqueue tagging or embeddings only for changed content. Preserve original media restrictions. Never mark a whole shop sold out after a partial run.
4. Start with one pass per day per enabled any entry and three additional rounds for the top 20 by saves, stock turnover and qualified results per dollar. Recheck availability at outfit proposal. Reduce frequency for low-yield shops and remove redundant retail queries after comparing coverage. Show last success, blocked status, new and changed items, stale fraction, cost per 1,000 usable items and queue delay per shop in staff monitoring. Alert after two missed windows.
5. Compare timings, RSS and output against a clean baseline before enabling Spot or smaller tasks. Keep CPU-heavy enrichment separate from network-bound collection. Target 30% spare import time. Record actual billed task seconds including startup and partially filled batches. Add SQS only if lease contention, retry volume or burst isolation warrants it.

**Cost example.** 160 + 20 × 3 = 220 passes/day. Assuming 6 minutes per pass, 4 concurrent hosts and 20% overhead, 220 × 6 × 30 × 1.2 ÷ 60 ÷ 4 = 198 task hours. At 0.5 vCPU / 2 GB plus one task IP, $0.0385/hour gives $7.62/month. Growth uses nine extra rounds for 340 passes/day and 306 hours. These estimates assume full batching. An always-on task at the same size costs $28.11/month. Additional imports, model calls, storage and any licensed feeds are separate. Measure each separately before increasing frequency. [Fargate sizes and billing](https://aws.amazon.com/fargate/pricing/)

## How many users can we serve?

**First cohort target of 100 daily active users (DAU)**, conditional on a load test and the model-call budget. This is a capacity scenario, not a forecast of signups. At two three-minute visits, 40 swipes and 20 other requests per person each day, that is 4,000 swipes and 6,000 API requests daily. iOS requests 20 cards at a time and refills at 10 remaining. Include profile, job polling, wardrobe and outfit requests in the other 20. Count CDN traffic separately.

Assume 20% of activity occurs in the busiest hour and test a 3× burst within that hour. At 100 DAU this implies roughly six simultaneous users and 1 request/s. At 1,000 DAU test 60 simultaneous users and 10 requests/s. At 5,000 DAU test 300 simultaneous and 50 requests/s. These ratios change sharply with launch events.

| Constraint | Illustrative inputs | Conditional ceiling |
|---|---|---:|
| Two API tasks | 20 sustainable requests/s each × 60% target ÷ 0.01 peak requests/s per DAU | 2,400 DAU |
| One warm worker | One slot × 60% target × 3,600 ÷ (10 busy seconds per DAU × 0.6 peak factor) | 360 DAU |
| Shared model budget | (300 daily calls − 60 background calls) ÷ 2 calls per DAU | 120 DAU |

**Use the lowest limit.** At 100 DAU the illustrative load is 260 calls/day, leaving 40 before the shared cap. A 15% retry overhead raises that to 299. Freeze expansion if background jobs consume the margin. Only the configured defaults are known. Neither throughput nor job duration nor calls per person have been benchmarked. backend/app/llm.py counts daily llm_calls across the database. Confirm the deployed QUENYA_LLM_DAILY_CAP and count retries, tagging, style updates and prefetch. The default is a guardrail, not a guaranteed atomic quota. At four calls per person the ceiling halves to 60. Background work alone could exhaust it. Separate interactive and enrichment allowances, deduplicate, batch tagging and use cheap local ranking between taste updates. Track paid previews separately.

**Path to 1,000 DAU.** Under these assumptions test two API tasks and three simultaneous job slots (1,080 DAU worker ceiling), with at least 2,060 calls/day plus safety margin or reduced call frequency. First test three I/O-bound threads on one worker with memory and provider limits. If three separate warm tasks are needed, add $105.12/month including IPs. At an illustrative $0.01 per metered call, 2,060 calls/day would add $618 per 30 days outside the AWS estimate. Do not raise limits without a spend cap. Record real pricing and paid previews in the calculator. Avoid sizing from registered users.

**Validation before expanding invites.** In staging replay mixed sessions with real catalogue cardinality, realistic delays, cached and cold decks, plus peak imports. Start at 25 DAU equivalent, then 100, 250, 500 and 1,000. Run each step for 30 minutes, measure worker busy seconds, p95 queue delay, slow queries, provider throttling, calls per person and successful outcomes. Use stubbed paid providers for volume and a small authorised sample for timing. Confirm daily quotas separately. Replace calculator assumptions with measured inputs and stop at the first failed journey target. Keep at least 10% headroom on the limiting quota before inviting another cohort.

## Monthly model · USD before tax

| Component | Lean | Recommended | Growth test |
|---|---:|---:|---:|
| API + warm workers | 146.73 | 146.73 | 293.46 |
| Shop scrapers including IPs | 7.62 | 7.62 | 11.78 |
| Scheduled imports | 10.22 | 10.22 | 27.25 |
| RDS compute + gp3 | 119.15 | 238.30 | 338.19 |
| ALB | 20.85 | 20.85 | 25.45 |
| Other minimum public IPv4 | 18.70 | 18.70 | 30.40 |
| Variable allowance | 45.00 | 45.00 | 120.00 |
| **Gross monthly estimate** | **368.27** | **487.42** | **846.54** |

Lean uses Single-AZ and accepts longer database outages. Growth models four APIs, two workers, 240 import hours, db.m7g.large Multi-AZ and 200 GB. It is a stress budget, not a traffic forecast.

London on-demand rates from saved December 2026 AWS price files. Recheck before purchase. 730 hours per month. Totals use unrounded values.

- [ECS](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonECS/current/eu-west-2/index.json) Linux x86 $0.04656/vCPU-hour + $0.00511/GB-hour. Imports use 2 / 4 for 90 aggregate task hours including starts. [Fargate billing](https://aws.amazon.com/fargate/pricing/)
- [RDS](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonRDS/current/eu-west-2/index.json) t4g.large $0.145/h single or $0.29/h Multi-AZ, m7g.large Multi-AZ $0.3904/h. gp3 $0.133 or $0.266/GB-month respectively for single or Multi-AZ.
- [ALB](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSELB/current/eu-west-2/index.json) $0.02646/h + $0.0084/LCU-hour at 0.25 average LCU or 1 for growth. [IPv4](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonVPC/current/eu-west-2/index.json) $0.005/address-hour, two ALB addresses plus running tasks.
- Allowance is a placeholder for S3, logs, metrics, secrets, ECR, transfer, additional backup storage and scheduling. Measure cross-zone bytes, excess CPU credits, staging, rollout overlap and temporary migration costs separately. Excludes NAT, taxes, paid support, external AI/search, proxies, Vercel and legacy hosting. Add vendor charges using actual billable calls × contracted rates plus subscriptions. A $0.05 increase across 10,000 previews adds $500.

**Preview sensitivity.** With the same 100 testers active every day, a weekly allowance fully used averages about 429 previews per 30 days. At an illustrative $0.05 per generated image that is about $21.43 outside infrastructure. Count unique weekly users rather than DAU when people rotate. The calculator separates image costs, text inference and other vendors. Its Bedrock comparison is an independent scenario.

**Credit policy.** Check Billing → Credits for remaining balance, eligible products, expiry and sharing. With $10,000 fully eligible and no expiry constraint, $487.42/month implies 20.5 months, or 16.4 months against an $8,000 planning envelope. A 12-month target allows $667/month and an 18-month target $444/month. The reserve is an internal planning margin. AWS applies credits automatically under its [credit rules](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/useconsolidatedbilling-credits.html).

Set AWS Budgets on gross cost excluding credits with actual alerts at $400, $500 and $600, plus forecast at $600. Track net payable separately. Activate anomaly alerts and calendar reminders 90/60/30 days before expiry. Budgets are alerts. Enforce application-level limits on previews and imports. Report cost per 1,000 swipes, saved outfit and active tester, including vendor spend. Avoid commitments until utilisation is stable for at least a month.

## Rollout and release gates

| Stage | Work and exit gate |
|---|---|
| 0 · Baseline | Capture a week of peak RPS, concurrent testers, DB size, top queries, task RSS, queue age, import duration, provider latency, transfer and invoices. Confirm AWS credit terms and London service quotas. |
| 1 · Prepare | Ship tracing, bounded feed, async preview and graceful worker drain behind flags on the current host. Replay anonymised workloads and compare quality. Keep the current API contract. |
| 2 · Rehearse | Build isolated AWS staging. Restore only the Quenya schema from the shared source, recreate extensions and dependencies, migrate allowed objects, verify sequences, row counts, media and vector search. Run read-only shadow traffic without writes or paid calls. |
| 3 · Prove | Test at twice observed peak for 30 minutes and a short 5× burst during imports. Require under 0.5% server errors, journey targets above, zero cross-user leaks and no duplicate jobs or orders. Kill a worker, fail over RDS, restore a backup and simulate unavailable providers. Test admin approvals, invites, history, deletion, waitlist and simulated checkout end to end. |
| 4 · Switch | Rehearse a timed maintenance window. Pause writers, timers and job claims, drain jobs, take final consistent export and apply it to a clean target. Reconcile counts, sequence heads and checksums. If downtime exceeds the agreed window, postpone and evaluate change replication. Keep one database writer throughout. |
| 5 · Verify | Point the prior backend at the new database via a tested secure private path if available, otherwise keep a previous compatible image ready on ECS. Smoke test before unlocking writes. Switch the origin, enable exactly one worker fleet and scheduler set. Watch errors, latency, spend and job age for 48 hours. |
| 6 · Retire | After a week of stable operation and a second restore test, remove redundant VPS processes and old Quenya-only data per retention policy. Protect other projects sharing the source. Reassess website migration and actual costs. |

**Abort** on reconciliation mismatch, auth or media failures, duplicate side effects, 5xx above 1% for five minutes or sustained p95 regression over 20%. Before new writes, restore old routing and resume the source. After new writes, roll back application versions against RDS using backward-compatible migrations. Never reopen a stale source. A database reversal requires a new write freeze and verified reverse sync.

## Scale by measured pressure

- Start API at 2–6 tasks. Target 60% CPU, watch memory above 75% and calibrate requests per target by load test. Scale in slowly. Check database and provider saturation first.
- Start workers at 1–4. Add capacity if oldest interactive job waits over 5 s for two minutes and provider quota permits. If imports starve users, split worker pools. Add SQS with a transactional outbox and dead-letter queue only if Postgres contention warrants it. Keep history in Postgres.
- Check query plans and indexes before resizing. Move to m7g.large if CPU credits repeatedly drain or surplus charges approach the roughly $73/month compute difference. Alert before free storage drops below 25%.
- Defer Redis, OpenSearch, Aurora, Kubernetes, GPU hosting and multi-region deployments. Reconsider only with a measured bottleneck or recovery requirement. Revisit the model after the first week, then monthly.
