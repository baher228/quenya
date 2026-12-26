# Quenya for iOS

Native SwiftUI client for Quenya. The app targets iOS 17 and talks to the
production API by default.

## Generate, build and test

Install XcodeGen, then generate the committed Xcode project:

```sh
brew install xcodegen
cd ios
xcodegen generate
xcodebuild -project Quenya.xcodeproj -scheme Quenya \
  -destination 'platform=iOS Simulator,name=iPhone 17' build
xcodebuild -project Quenya.xcodeproj -scheme Quenya \
  -destination 'platform=iOS Simulator,name=iPhone 17' test
```

## TestFlight

Set the App Store Connect API credentials in your shell. Keep the `.p8`
private key outside this repository:

```sh
python3 -m venv "$HOME/ios-work/venv"  # if the venv does not exist
"$HOME/ios-work/venv/bin/pip" install PyJWT cryptography
export ASC_KEY_PATH="$HOME/.appstoreconnect/private_keys/AuthKey_<KEY_ID>.p8"
export ASC_KEY_ID="<KEY_ID>"
export ASC_ISSUER_ID="<ISSUER_ID>"
cd ios
./scripts/testflight.sh
```

`BUILD_NUMBER` is optional and defaults to a UTC timestamp. Signing keys,
passwords, certificates and provisioning profiles are stored outside this
repository in `~/ios-work/signing` by default. `QUENYA_SIGNING_DIR` can select
another location outside the repository.

## Local API

The local backend helper is a development-only fake. It replaces the LLM
entry points with deterministic schema-valid responses and selects the tag
ranker so it does not require model embeddings.

From the repository root, prepare a local database and catalogue:

```sh
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
PYTHON_DOTENV_DISABLED=1 DB_PATH=/tmp/q.sqlite \
  .venv/bin/python ../ios/scripts/seed_local_catalog.py
```

Create local invites and save the printed invite URLs outside the repository:

```sh
cd backend
QUENYA_APP_URL=http://localhost:8000 .venv/bin/python -m app.accounts bootstrap-admin --name Admin
QUENYA_APP_URL=http://localhost:8000 .venv/bin/python -m app.accounts invite --name T
```

Run the fake backend:

```sh
cd backend
PYTHON_DOTENV_DISABLED=1 DB_PATH=/tmp/q.sqlite QUENYA_WARM_CACHES=0 \
  .venv/bin/python ../ios/scripts/dev_backend.py
```

In Xcode, pass `-QuenyaAPIBaseURL http://localhost:8000` to the app launch
arguments. The same override can be used with `simctl`:

```sh
xcrun simctl launch booted uk.co.quenya.app \
  -QuenyaAPIBaseURL http://localhost:8000
```

The app's default URL is production. Always use the local override when
launching against a local or test backend.

## Appearance

Open **Taste** and tap the paint palette beside **Edit**. Parchment is the default. Spruce and Porcelain change the app colours across all styles on this device. This setting does not change clothing preferences or the colours in product photos.

To compare screenshots in the simulator, add a launch argument such as `-QuenyaPalette Spruce` alongside `-QuenyaScreen outfits -QuenyaOutfitView Items`. Remove the palette argument to use the saved setting on the next launch.

## Local SwiftUI demo

From the repository root run `python3 ios/scripts/ui_demo.py` and leave it
running. In Xcode choose **Quenya Demo**, select an iPhone simulator and press
Command-R. The Debug simulator build redeems `demo` against 127.0.0.1:8765.
After signing out, enter `demo` on the invite screen. The regular Quenya
scheme uses its usual API and credentials. Demo mode uses an in-memory token
and a separate temporary style cache. It is excluded from device and Release builds.

Under Edit Scheme → Run → Arguments, change `-QuenyaScreen brief` to select
a starting screen. Options are `brief`, `new`, `picker`, `swipe`, `item`,
`outfits`, `assembly` (loop the outfit loading animation), `assembly-result` (ten seconds of animation followed by a demo outfit), `reject`, `find`, `photo` and `taste`. For an outfit preview, use `-QuenyaScreen outfits` with `-QuenyaOutfitView Look`, `-QuenyaOutfitView "Flat lay"` or `-QuenyaOutfitView Items`. For checkout, scroll to
**Shop the look** in Outfits. Check sizes and totals, then choose **Confirm test order**.
Open **… → Test orders** for the saved order. See the [cross-client rehearsal](../docs/private-beta.md) for the staff workflow. Search for `jacket` to see local results.

The server uses the marketing catalogue. Recommendations, updates, photo
analysis, shopping links and account actions are simulated. Images link to
local files. Restart the server to reset its in-memory data. Sign out in the
demo before restarting to clear cached cards and outfits.
