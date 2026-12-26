# Quenya · Free beta limits

**Free beta — 40 swipes per day and 3 new outfits per week per account.** No subscription, checkout prompt, paid refill or research requirement. This replaces the subscription proposal for the private beta. All figures below are planning assumptions.

## What someone gets

| Action | Rule |
|---|---|
| Keep or pass | Count one accepted decision on a fresh card. Reset at midnight in Europe/London. |
| Build or regenerate | One successfully delivered new outfit costs one of three. Reset Monday at 00:00 Europe/London. All three are available immediately, including on signup. |
| Swap one piece | Free. Use ranked replacements within the existing outfit, without invoking the stylist. |
| Review or save | History, saves, flat lays, item details, edits and reopening the current outfit are free. |
| No result | No charge for failed jobs, retries, duplicates, exhausted stock or an unusable outfit. Offer a free repair when a listing disappears. |
| Look image | Independent of outfit count. Keep it optional, cache authorised results by account and item selection, and retain a separate provider spending safeguard. No charge for viewing it again. |

Share limits across styles and devices. No rollover. Account recovery, reinstalling or deleting a style must not reset usage. Keep ordinary anti-abuse limits on search, image generation, style creation and swaps.

**Why 40 / 3?** Forty swipes gives room for two sessions of 20. It fits the existing deck page size. Three outfits allow someone to try a first recommendation, explore another direction and come back for a different occasion. A single weekly result would make one poor recommendation dominate a tester’s week. These are starting hypotheses to validate. The private beta also includes one new AI Look per account per week, subject to eligibility and provider capacity.

## Make the limit feel predictable

- Keep Swipe uncluttered. Show “10 swipes left today” at 10 remaining, then a quiet countdown for the last five. At zero, keep the current deck position, stop refilling and offer “Build an outfit” if available or “View saved pieces”. Never generate or change tabs automatically.
- Show “2 of 3 outfits left this week” next to Build. Before the last build label the action “Build last outfit this week”. At zero, show the exact next reset in device-local time and offer Swap and History. Swipe remains usable when the outfit limit is reached.
- A new week unlocks three builds without generating anything. Preserve partial swipe sessions, style preferences and previous outfits. No upsell.

## Control cost behind the scenes

The current backend marks Taste due after 10 unconsumed swipes. The app requests an update, and successful updates can schedule outfit prefetches. Brief changes and verdicts can also trigger prefetches. A weekly button cap alone would miss this work.

1. Disable speculative stylist calls in the beta. Prepare ranked candidates cheaply. Run the stylist only for an explicit, reserved build. Do not let a Taste update or a verdict silently generate a replacement.
2. Update local ranking after each decision. Aim for one paid Taste refresh after 20 new signals and at most two routine refreshes per account per day. If a user builds sooner, include recent decisions directly. Keep explicit edits effective immediately.
3. Track all paid sends, including retries, shared work and image rendering. Cap retries, isolate shared jobs and alert on forecast spend. Protect explicit builds first. If a provider is unavailable, return a retryable state without spending the member’s allowance.
4. Keep the current image safety checks and meter preview costs separately. At an illustrative $0.05 per successful preview, every 1,000 previews add $50. The existing five-preview daily ceiling alone would allow $750/month at 100 daily users if all five were used every day. Set a provider-wide image budget before opening access. Serve the flat lay if exhausted.

## Cost sensitivity after the proposed AWS move

30-day month, six active days per monthly user, 12 Taste calls per member, 60 shared calls/day and 15% retry overhead. Use the London Bedrock assumptions in the [budget calculator](aws-budget.html) and [infrastructure plan](aws-migration.md). These are estimates before credits. The current Cursor bill has not been measured.

| Monthly / daily users | Builds per member per month | Model calls per day, average | Bedrock per month | AWS base + Bedrock |
|---|---:|---:|---:|---:|
| 500 / 100 | 4 | 376 | $21 | $509 |
| 500 / 100 | 13 | 549 | $62 | $549 |
| 5,000 / 1,000 | 4 | 3,136 | $209 | $801 |
| 5,000 / 1,000 | 13 | 4,861 | $612 | $1,205 |

Thirteen is an approximate monthly equivalent of three weekly builds, not a hard monthly maximum. Actual demand can bunch up on Monday. Base infrastructure is $487.42 or $592.54 respectively. Excludes image generation, search vendors, legacy hosting, payroll and taxes. Budget per month in USD = 1.15 × [members × (12 × 0.00042 + builds × 0.007797) + 1,800 × 0.00021]. Compare with $114 in model spend at 500 members if each triggers 24 Taste and 24 stylist calls. Avoiding unused generation is the priority.

**Launch gate.** The repository default of 300 model calls/day is below the first scenario. Confirm the live cap, observe peak demand and price calls by task before expanding. For the assumed six active days and four monthly builds, 300 calls can support about 75 daily users on average, without peak headroom. Start smaller or adjust the cap alongside spend safeguards. A global outage or budget block must never be presented as a personal quota being exhausted.

## Deployment and verification

- The default is enforcement. Deploy migration `0010_beta_usage` before API and worker rollout. Start both with the same settings in [the environment template](../deploy/vps/quenya.env.example). Test with invited accounts before expanding. The local SwiftUI demo server uses fixtures and does not enforce backend limits.
- GET /api/allowances returns the signed-in account’s remaining amounts and reset timestamps. HTTP 429 with detail.code = allowance_exhausted identifies a personal limit. GET /api/admin/allowances is staff-only and groups completed actions by active tester. Admin overview shows totals, distinct testers and counts at the cap.
- Only successful image results are cached. The daily telemetry cleanup defaults to 14 days. Reopening matching pieces during that window reuses the private image. The provider guard defaults to 100 uncached preview attempts across the service per rolling day, in addition to five attempts per account. These are attempt caps, not guaranteed dollar limits.
- Run the `assembly` demo screen to inspect the animation. Reduce Motion renders a stationary pattern. Normal builds show the animation for the actual wait.
- Keep the existing model spend guard in place. Measure peak demand before raising it. Turning off `QUENYA_BETA_LIMITS` restores legacy behaviour, including automatic outfit prefetch. It is not an observation mode.

## Engineering checklist

- Add server-owned usage buckets keyed by account, action and period start, with separate pending reservations and completed counts. The existing one-day rate-limit retention cannot enforce a weekly policy. Return remaining counts and UTC reset timestamps with account state and each mutation. Keep limits configurable.
- Use a unique action ID and atomic transaction for a swipe plus its counter. Deduplicate retries and repeated delivery of the same card. Do not charge for loading cards. Stop requesting more cards than the remaining budget and reconcile optimistic UI after a rejected swipe.
- Gate both outfit endpoints and all user-visible generation paths in one service. Restrict the beta to count = 1. Reserve when enqueueing, finalise only for a valid result saved to history, and release on terminal failure. Link to durable job IDs. Recover orphaned reservations without freeing running jobs. Charge the original week when a job spans the reset.
- Return an explicit quota reason, remaining count and reset time on rejection. Distinguish these from transient rate limits. Verify simultaneous requests from two devices, midnight, Monday, UK clock changes, failed jobs, old app versions and no double debit on retries.
- Review the first week in a small invite-only cohort. Use the admin dashboard for aggregate counts. Record how many reach each cap, attempts after the cap, week-two returns, outfit saves, stock failures, cost per saved outfit and failed requests. Do not treat paywall interest as a goal.

## Decision after two complete weeks

Compare active swipers and builders separately. Exclude stock failures, bots and retries. Aim for at least 100 distinct users of the relevant feature per variant before treating patterns as directional. Extend if the cohort is too small.

| Signal | Next experiment |
|---|---|
| Over 25% of swipers hit 40 and attempt another card on multiple days | Test 60 swipes, keeping three outfits. Compare unique keeps, next-week return and cost. |
| Over 20% of builders reach three, try again and have saved at least one look | Test four outfits against three with the same swipe limit. |
| People regenerate immediately, save little or hit stock errors | Fix relevance and availability before changing allowances. |
| Under 5% reach a limit | Leave it alone. Investigate onboarding and repeat use. |
| Spend grows faster than saved outfits | Inspect unused renders, retries and prefetch first. Trial two weekly builds only if needed. |

Change one allowance at a time. Keep an increase only if it improves useful outcomes within a pre-agreed spend ceiling. Separate simple curiosity from real demand by tracking saves and return visits.
