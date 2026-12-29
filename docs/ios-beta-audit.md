# Quenya · iOS beta review

31 screens and states · 7.7/10 average · Hold public release

Simulator captures from iPhone Air and iPhone 17e, including large text on selected screens. Scores weigh visual hierarchy, clarity, accessibility and recovery. They are design judgements. The test catalogue rotates across captures.

## Release decision

Continue internal testing. Before public launch, resolve these gates in order.

1. **Account access.** The configured live API returned HTTP 200 for readiness and an empty object for authentication options. The app will offer invitations only. Confirm this is intentional for the beta. Configure the provider environment and test Apple, Google, email, cancellation, sign-out, deletion and re-entry on physical devices before advertising them.
2. **Distribution.** Verify a signed archive and a TestFlight installation, review the App Store privacy disclosure for account, fit, photo and usage data, then test VoiceOver, large text, photo denial, deletion, backgrounding and unreliable connections. The packaged manifest covers the app’s private defaults access. [Apple required reasons](https://developer.apple.com/documentation/bundleresources/app-privacy-configuration/nsprivacyaccessedapitypes/nsprivacyaccessedapitypereasons)
3. **Service readiness.** Run CI against this exact revision, including PostgreSQL and the deployment image. Recheck migrations, restore a backup in staging, exercise a slow worker, verify per-user isolation and test the live catalogue, size accuracy and image-provider failures. GitHub reported 88 default-branch alerts including 10 critical before this local update. Verify dependency resolution for the deployed Python image and optional embeddings. Recheck alerts after merge.
4. **Checkout.** Keep the simulation label and payment disabled throughout the private beta. Real purchasing, stock reservation, fulfilment, refunds and reconciliation have no live verification here.

## Evidence

- Xcode ran 73 tests. The unsigned iOS Release build succeeded and the bundled privacy manifest passed plist validation. Sign-in, fit and photo transfer types now live with the API client. New tests cover draft retention and recovery when styles fail to load after invitation redemption.
- The backend recorded 1,274 passes, 3 skips, 1 unexpected pass and 8 warnings. The scraper recorded 143 passes. The initial preview test hit an existing reservation. A temporary database now isolates it while retaining real allowance checks.
- Both web applications built. The administrator suite passed 33 tests. Clean installs and full npm audits reported zero vulnerabilities for both lockfiles after the Vite and Vitest updates. The Pillow floor now matches the tested 13.0.0 runtime.
- The local browser and Swift API journey passed twice, including after the toolchain upgrades. It covered repeat signup, staff approval, two styles, swipe, outfit build and swap, checkout retry, two parcels, return, replacement, refunds, publication and withdrawal. The final simulated order total remained £59.95 after reload.
- The exercise used a temporary SQLite database, fake styling responses and test commerce. Simulator screens were opened individually. The Swift client drove service calls directly. There was no continuous native tap-through, live payment or paid image generation. OS-owned screens, developer tools, populated order tracking and some errors remain outside the visual sample.

## Design rationale and next experiment

Adjust’s H1 2026 analysis reports stronger install-day shopping activity across regions. [Adjust mobile app trends](https://www.adjust.com/blog/app-trends-2026-update/) Amplitude found an association between early activation and later retention. [Amplitude time to value](https://amplitude.com/blog/time-to-value-drives-user-retention) For Quenya, measure the fraction of redeemed invites that reach a first keep in the same session. Also track time to first piece, first outfit saved and seven-day return. Compare the current Brief with one that collapses optional preferences. Guard against more size mismatches or early passes. Use aggregate events and exclude raw brief text and photos.

The field label, example and visible corrections follow [Apple’s data-entry guidance](https://developer.apple.com/design/human-interface-guidelines/entering-data). Visible size warnings follow [Baymard’s product-page research](https://baymard.com/research-articles/current-state-ecommerce-product-page-ux). [Whering’s outfit collections](https://whering.co.uk/faq/styling-and-outfits) informed the saved-look review. The next useful Wardrobe improvement is to reopen a complete look directly and recheck its stock.

## Screen ratings

| Screen or state | /10 | Assessment |
|---|---:|---|
| Welcome · open signup | 8 | Strong fashion photography and a clear first action. The line about swiping explains the mechanics but misses the advantage of combining new and secondhand pieces. |
| Invite only · live configuration | 7 | The entry now explains why an invite is required. No access request route in the app. This capture simulates the empty provider configuration observed on the live API. |
| Private beta · connected accounts | 8 | Returning members have a distinct route. The sign-in link depends on the server returning a configured client. |
| Sign in or register | 7 | Readable provider choices. The sheet has generous space under email. Switching to a browser and back is the highest-risk interaction still awaiting a device check. |
| Redeem invitation | 7 | The code field is obvious. The instruction repeats the placeholder and the disabled action has very low contrast. Failed style loading now offers a retry after redemption. |
| Choose a style | 7 | Names and current selection are clear. Identical context and swipe counts in the fixture make the secondary line unhelpful. |
| First brief | 8 | The labelled field and example communicate exactly where to start. Eight optional settings can look mandatory. Measure first swipe completion before adding more inputs. |
| Keyboard open | 8 | Done, the focused outline and primary button remain visible. The keyboard leaves room for only two complete preference rows on the smaller device. |
| Second style | 8 | A tab round trip used to discard this editor. It now stays open until the user selects a different brief. This is in-session protection only. |
| Edit brief | 8 | Clear input and grouped controls. Long values now align left at large text sizes. Budget and brands need scrolling on shorter screens. |
| Route an inspiration photo | 7 | The inferred style and two actions are useful. The sheet would benefit from a small reminder of which photo is being assigned. |
| Swipe before setup | 7 | The primary action takes you straight to Brief. A large empty area conveys little about the eventual recommendations. |
| Swipe deck | 9 | Best product-first screen. Price and condition are quick to scan. The lower gesture hint is small. Test it with first-time users and real seller photos. |
| Listing details | 8 | Brand, price and size are easy to locate. The demo opens a photo. Retail links, redirects and unavailable products require separate live checks. |
| Outfits before setup | 7 | Clear route back to the brief. The package icon is premature before the first outfit exists. |
| Ready to build | 8 | The main action works without requiring a swipe. The secondary route explains how to influence selection. Demo data omits the live allowance. |
| Building an outfit | 8 | Quiet silhouette keeps attention on the task. A still capture cannot establish motion quality or whether a long wait feels acceptable. |
| Look | 8 | The outfit dominates and checkout is explicitly a test. Some layers overlap. The model preview was unavailable for this fixture. |
| Flat lay | 8 | Easy to inspect each garment. The arrangement offers little extra value over Items for a four-piece outfit. |
| Items | 8 | Long names now have two lines and prices line up. Extra space under short names is the trade-off. Size checks remain beside the price. |
| Feedback | 7 | Reasons are specific, but a preset sends immediately while a custom answer needs a second tap. Watch for accidental submissions. |
| Outfit history | 8 | Chevrons now identify tappable rows. Totals are easier to scan. Repeated outfits in the demo are hard to distinguish without dates. |
| Test checkout | 7 | The simulation warning is clear. Unconfirmed sizes are visible but the total and confirmation require scrolling. Keep live purchases disabled. |
| Order tracking | 7 | The empty state offers a return path. The filled order journey was exercised through the Swift API and admin browser. This image only shows the empty state. |
| Saved pieces | 8 | Consistent gallery and ownership key. Similar dark garments are difficult to compare without opening each one. |
| Owned pieces | 7 | The gallery is tidy but the path for adding another piece is hard to discover. It starts in Saved. |
| Saved outfits | 8 | Replaced the faint empty-state button with a clear next action and explained bookmarking. Populated rows now give count and total. Full-look reopening still relies on History. |
| Taste before setup | 7 | Straightforward empty state. The description is clearer than the repeated generic heading. |
| Taste | 9 | The original rainbow and fabric palette are the most distinctive brand elements. The edit shortcut identifies an unfinished new draft. Further insights still sit below the fold. |
| Profile | 8 | Sizes and uploads now stack at accessibility sizes. Optional photos and current limitations are stated. Verify access controls and deletion on a device before wider use. |
| Edit fit | 8 | Native units and grouped fields work well. Save failures now appear above the keyboard in an alert. Large text requires more scrolling. |
