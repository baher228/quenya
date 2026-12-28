# Quenya iOS screen review

Ratings out of ten reflect my judgement of hierarchy, readability, clarity of the next action, accessibility and recovery from mistakes. A dash means there was no comparable baseline capture. Outfit examples vary between runs.

| Screen or state | Before | After | Assessment |
|---|---:|---:|---|
| Welcome | 8 | 8 | The collage already carries the brand. The opening line now explains swiping and outfit building. |
| Private beta | – | 8 | Invite access stays reachable even if provider discovery stalls. Existing members retain a sign-in route when configured. |
| Sign in | 7 | 8 | Close used to occupy a row of its own. It now shares the title line and leaves the three providers together. |
| Invitation | 6 | 8 | The sheet clipped a fragment of the wordmark. The form now has a quiet backdrop, a clear header and a paste hint. |
| Style picker | 6 | 8 | The old account exit competed with style selection. Sign out lives in Profile. The current style has a checkmark and switching locks duplicate taps. |
| Create a style | 6 | 8 | Four segmented rows made every decision look equally important. Shoes now use a switch. Submission stays in reach and an empty piece selection gets guidance. |
| Edit a brief | 6 | 8 | The offscreen submit action and duplicate new-style link were distracting. Save now sits above the tabs. Photo preparation has a busy state and failure message. |
| Inspiration photo | 5 | 8 | The previous sheet promised a later decision without a way back. Cancel is explicit and each destination carries its own ID. |
| Swipe before setup | – | 7 | The empty state explains how to get recommendations and gives a single route into Brief. |
| Swipe | 7 | 8 | The photograph is strong but the gesture was invisible. A first-use cue explains direction and disappears after a decision. Reduce Motion skips the tilt and spring. |
| Listing | 6 | 8 | The correction form competed with the shop link. The full image has more space and the form expands on request. |
| Outfits before setup | – | 8 | A build without a style could silently do nothing. This state sends the user to Brief and hides unavailable history. |
| Outfits before building | – | 8 | The active style now anchors two clear actions. Build immediately or refine the selection in Swipe. |
| Building an outfit | 8 | 8 | Kept the animated garments and restrained caption. A still capture only shows one point in the cycle. |
| Look | 7 | 8 | The shop label implied a live purchase. The primary action now says review test order. The explanation expands on demand. |
| Flat lay | 7 | 8 | The images stay separate and tappable. The order and explanation controls match Look. Garment scale still varies with the source image. |
| Items | 7 | 8 | Kept the aligned product grid and individual swaps. Large text uses a single column. Very long names still need the listing for full detail. |
| Outfit feedback | 5 | 8 | The original sheet cut off the custom response. One heading and a taller sheet expose every reason and the send action at standard text size. |
| Outfit history | – | 7 | The price and bookmark are scannable. The older-outfits control has a larger target. Similar looks still lack a visible date. |
| Test checkout | – | 8 | The summary now uses garment cutouts, explicit size uncertainty and a stronger total. Confirmation still requires all sizes and prices to match. |
| Test orders | – | 7 | An empty list now offers a route back. Populated cards shorten long IDs and keep the full reference available. Only the empty list was captured. |
| Saved pieces | 7 | 8 | Unexplained checkmarks now have an Owned key. Refresh keeps existing results visible until a replacement page succeeds. |
| Owned pieces | – | 7 | The same grid and full-width ownership action apply here. The collection still depends on pieces saved in Quenya. |
| Bookmarked outfits | – | 7 | The empty state gives a direct route to Outfits. A populated collection still needs testing with long titles. |
| Taste before setup | – | 8 | Edit and the style switch used to be visible with no style. The empty state now explains how preferences are learned and routes to Brief. |
| Taste | 6 | 9 | An avoided trait could be shown as a preference. Signed scores now put it under Less of. The style switch is visible and the original wash is intact. |
| Profile | 6 | 8 | Two identical upload targets hid their purpose. Front and side are labelled above the photos. Measurements have stronger contrast. |
| Edit fit | – | 8 | Invalid numeric text could silently clear a value. The field now keeps invalid input, explains the problem and blocks saving until corrected. |

## Verification boundary

Reviewed customer-facing views in the local demo on iPhone Air and iPhone 17e simulators, including selected enlarged-text layouts. The gallery shows representative states from the review. It excludes developer settings and system-owned sheets. Before public release, verify live account sign-in and deletion, photo permissions and uploads, failed network requests, VoiceOver navigation, AI previews and the full order lifecycle on physical devices. Checkout remains simulated.

The full iOS test suite passed with 67 tests. The unsigned Release build compiled for a generic iOS device. These checks cover code and build integrity. The visual scores are independent design judgements.
