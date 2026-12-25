# Quenya private beta

The website offers a sample styling session and a waitlist. The native app is for invited testers. Staff approve requests and manage **Test orders** at `/admin#orders`. The browser invite handoff lives at `/open`.

All orders are simulations. Delivery goes directly from the sample shops to London, UK. Delivery and service fees are both £0. There is no shop order, payment, reservation, shipping label, carrier call or actual refund. The public examples use existing cutouts and sample prices. They do not promise current availability.

## Staff overview

Sign in at `/admin` with a staff name and password. The overview compares the last seven calendar days of signups with the previous week. Tester activity excludes revoked accounts. Use **Pending requests** to review the waitlist or **Tester access** to search by name, email, handle or style.

Choose a test order queue to see orders containing matching pieces. One order can appear in multiple queues when pieces have different statuses. The counts describe simulated orders only. Open **Liked outfits** to curate the landing page.

## Reviewing an outfit

The app requests one outfit at a time. **New outfit** replaces the current selection only after generation succeeds. Tap the clock to browse the current style’s history. It uses completed outfit jobs, excludes unclaimed background results and rechecks stock on reopening. Swaps update the same look. A rebuild creates a new entry.

The bookmark saves the outfit as a like. **Look** layers listing images, **Flat lay** separates them and **Items** shows prices, sizes and swap controls. Tap an underlined size to inspect the listing. **Shop the look** opens a simulation review before confirmation.

### Optional AI model preview

Set the server-only secret `QUENYA_LOOK_API_KEY` to a billed OpenAI API key with image access and restart the API. Leave it unset for cutouts only. This is independent of Cursor. Only enable it for catalogue photos you can share with the provider. The preview sends the selected HTTPS listing image URLs to OpenAI’s image edits endpoint on explicit request. Vinted pieces disable preview. No customer photo or measurements are submitted.

**Preview on AI model** uses `gpt-image-2.6-flare` for a fictional adult model. It is an illustration, not a fit prediction. Each tester has five attempts per rolling 24 hours including failures. Each successful render may incur charges. Outputs stay in view memory only. Changing the pieces or leaving the outfit can discard a render.

## Rehearse on a Mac

Use Python 3.12, Node 22, Xcode with its command line tools and Chromium. From the repository root, prepare a local virtual environment and build both sites.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e 'backend[dev,scrape]' playwright
python -m playwright install chromium
(cd marketing && npm ci && npm run build)
(cd frontend && npm ci && npm run build)
python scripts/beta_rehearsal.py
```

The runner uses loopback ports 5413, 5414 and 8472, a new temporary SQLite database, nine fixture pieces and deterministic styling. It launches the built pages, starts the API, compiles the app's Swift networking and model files and uses a temporary password and invite. It reads the invite from the staff approval response. It does not send email. The temporary data is discarded on exit. Set `BROWSER_PATH` to use another Chromium executable or `BETA_OUTPUT_PATH` to save a dashboard screenshot.

The rehearsal exercises the Swift client, not SwiftUI taps. For visual review, use the [Xcode instructions](../ios/README.md) and **Quenya Demo** with the separate local fixture service. For regular app testing, use **Quenya** with a dedicated test API and the Debug launch argument `-QuenyaAPIBaseURL http://127.0.0.1:8000`. Verify the destination before redeeming the test invite. Without an override the regular app uses production. Do not use real customer or payment details.

## Curate the outfit edit

Open `/admin#looks` as staff. **Liked outfits** lists active testers’ saved looks with the most recently created first. Check the photos and permissions, enter a public title without personal details, then choose **Feature on website**. Reload the landing page and scroll to **The outfit edit**. Use **Remove from website** to withdraw a look. The latest 24 eligible selections precede the six built-in looks, with six shown at a time. Product images use the original shop URLs and can expire.

The landing page demo loops through the current pieces. Kept pieces stay in the tab until removed or refreshed. They do not change the public edit. The gallery endpoint returns only product names, brands, image URLs and staff captions. A changed set of pieces no longer matches the reviewed selection. Revoked testers and rejected outfits are excluded.

## Review the journey

1. Sign up with a test address. Approve it once as staff and redeem the link in the app. Verify a revoked link fails. Sign out and switch testers to check isolation.
2. Create two styles with different brands and budgets. Edit one and switch back. Compare the swipe deck, keep a garment and build a look. Lock it, change a different piece and reopen the look.
3. Confirm that an unavailable piece cannot be purchased. Unknown sizes can appear with a warning. Check again or swap before confirmation. A changed price must be reviewed. Opening and dismissing the preview creates no order.
4. Confirm once and retry the same request. Check one order in both clients. Reopen the app and reload the staff page. Verify the lines, current total and timeline agree.
5. Secure and dispatch a line. Mark another sold out, propose a replacement and review the revised total in the app. Only the tester can accept it or choose a refund. Dispatch a second parcel and verify the first parcel is unchanged.
6. Mark a parcel delivered. Request a return from the app, then record receipt and the simulated refund from the dashboard. Verify the approved prices of all non-refunded lines sum exactly to the current total in pence.

## Configuration and rollback

| Setting | Behaviour |
| --- | --- |
| `QUENYA_BETA_TWO_STYLES=1` | Allows two tester styles. The default limit is one. |
| `QUENYA_TEST_ORDERS=0` | Pauses the tester and staff test-order routes. Preview remains read-only. Default is enabled. |
| `QUENYA_STOCK_HOSTS` | Optional comma-separated exact hostnames for approved HTTPS product checks. No redirects. Leave empty for local fixtures. |

A proposal, swap, reopened outfit, checkout preview and confirmation use current catalogue rows. For hosts outside the list there is no fresh shop request. An explicit stock signal and a usable size checked within 15 minutes are required for confirmation. Approved pages require unambiguous product data. Unverified stock can still appear with a warning. No check reserves stock.

Run `python -m app.migrate` from `backend` twice on a disposable PostgreSQL database with pgvector. The second run should report up to date at `0009_gallery`. The PostgreSQL CI job uses a dedicated service. **Never point QUENYA_TEST_PG_URL at a shared database.** The test fixture drops the quenya schema between tests.

To pause, set the order switch to 0 and restart the API. Preserve the database and test-order history. For a full rollback restore the previous API, static builds and app build together. The order table is additive and can stay in place. Recheck `/api/ready`, staff authentication and invitation handoff. Resume only after testing the intended build again in isolation.

## Distribution checks

Hold invitations until isolated PostgreSQL migrations and tests pass, supported stock sources and image permissions have been reviewed, and the regular app has been tried on a physical device with a test inbox. Check VoiceOver, larger text, an interrupted connection, relaunch, session revocation and the full return journey with a fresh tester. Assess recommendation quality against a permitted current catalogue. Paid model access, live email and TestFlight distribution are separate from this local setup.
