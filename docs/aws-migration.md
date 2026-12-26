# Quenya on AWS · UK private beta

**Decision** — Start in London (eu-west-2). Keep the app’s public addresses, move FastAPI and its background processes to ECS Fargate, and put Quenya’s data in private RDS PostgreSQL across two Availability Zones. Keep the current websites and model providers during the cutover. Target **$480/month gross AWS spend** with a $600 forecast alarm. Use the [interactive budget](aws-budget.html) to change capacity, credit eligibility and expiry.

This is a sizing hypothesis from the repository and public prices. No live traffic, account balance, expiry, database footprint or vendor invoices have been measured. Confirm these before enabling production. London is the first choice for a UK audience. Audit third-party data flows separately.

## What the customer should notice

| Journey | Proposed acceptance target | Change |
|---|---|---|
| Open Swipe | First usable card p95 under 1.5 s on the agreed UK mobile test network, cold app with warm service | Save the next deck per style, return metadata before work starts, prefetch images locally |
| Keep or pass | Local feedback within 100 ms at p95, fewer than 1 in 100 sessions stall for a refill | Optimistic UI, idempotent swipe IDs and bounded retries. Reconcile rejected writes and support undo |
| Refill | p95 server time below 300 ms for a prepared deck | Refill before 10 cards remain. Serve valid candidates during reranking |
| Build an outfit | Acknowledge within 500 ms at p95. First outfit within 15 s at p95 on a populated catalogue | Prioritise explicit requests, return one look, save it to history, defer optional try-on |
| Find and try-on | First local matches within 500 ms server p95. Leaving a preview never loses the job | Stream or poll for enrichment, show queued, running, failed and retry states. Show flat lay immediately |

Measure app timings separately from server timings. Track cold vs warm, device, network and source CDN. Gate changes on outfit saves, repeated pieces, unavailable items and size uncertainty too. A faster feed full of stale listings fails the release.

## Where work runs

    iOS / admin / landing → existing HTTPS routes → London ALB → 2 FastAPI tasks
                                                               ↕
                                                    private RDS PostgreSQL
                                                               ↕
    scheduled imports → short ECS tasks             warm ECS worker → AI / search
    permitted photos → private S3                   Vinted photos → source CDN directly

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
- **AI.** look_preview.py currently waits up to 95 seconds on a provider. Introduce a versioned 202 job API with idempotency and authenticated status retrieval before routing through new proxies. Keep old clients compatible during rollout and test timeouts. Generate only on request, reuse identical authorised results, keep the five-per-tester daily ceiling and add a global spend cap. Preserve Cursor/OpenAI and Tavily initially. Benchmark Bedrock later on the same briefs, schema validity, latency, outfit acceptance and cost per saved outfit. Verify regional model access, data handling and credit eligibility before switching.
- **Limits.** backend/app/db.py allows up to eight connections per process. Budget all replicas, imports and rolling deploy overlap below 70% of actual max_connections. Reuse connections and release them before external calls. Add RDS Proxy only if connection churn remains material.

## Monthly model · USD before tax

| Component | Lean | Recommended | Growth test |
|---|---:|---:|---:|
| API + warm workers | 146.73 | 146.73 | 293.46 |
| Scheduled imports | 10.22 | 10.22 | 27.25 |
| RDS compute + gp3 | 119.15 | 238.30 | 338.19 |
| ALB | 20.85 | 20.85 | 25.45 |
| Minimum public IPv4 | 18.70 | 18.70 | 30.40 |
| Variable allowance | 45.00 | 45.00 | 120.00 |
| **Gross monthly estimate** | **360.65** | **479.80** | **834.75** |

Lean uses Single-AZ and accepts longer database outages. Growth models four APIs, two workers, 240 import hours, db.m7g.large Multi-AZ and 200 GB. It is a stress budget, not a traffic forecast.

London on-demand prices from December 2026 AWS price files. Recheck before purchase. 730 hours per month. Totals use unrounded values.

- [ECS](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonECS/current/eu-west-2/index.json) Linux x86 $0.04656/vCPU-hour + $0.00511/GB-hour. Imports use 2 / 4 for 90 aggregate task hours including starts. [Fargate billing](https://aws.amazon.com/fargate/pricing/)
- [RDS](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonRDS/current/eu-west-2/index.json) t4g.large $0.145/h single or $0.29/h Multi-AZ, m7g.large Multi-AZ $0.3904/h. gp3 $0.133 or $0.266/GB-month respectively for single or Multi-AZ.
- [ALB](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSELB/current/eu-west-2/index.json) $0.02646/h + $0.0084/LCU-hour at 0.25 average LCU or 1 for growth. [IPv4](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonVPC/current/eu-west-2/index.json) $0.005/address-hour, two ALB addresses plus running tasks.
- Allowance is a placeholder for S3, logs, metrics, secrets, ECR, transfer, additional backup storage and scheduling. Measure cross-zone bytes, excess CPU credits, staging, rollout overlap and temporary migration costs separately. Excludes NAT, taxes, paid support, external AI/search, proxies, Vercel and legacy hosting. Add vendor charges using actual billable calls × contracted rates plus subscriptions. A $0.05 increase across 10,000 previews adds $500.

**Credit policy.** Check Billing → Credits for remaining balance, eligible products, expiry and sharing. With $10,000 fully eligible and no expiry constraint, $479.80/month implies 20.8 months, or 16.7 months against an $8,000 planning envelope. A 12-month target allows $667/month and an 18-month target $444/month. The reserve is an internal planning margin. AWS applies credits automatically under its [credit rules](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/useconsolidatedbilling-credits.html).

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
