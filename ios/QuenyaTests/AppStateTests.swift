import XCTest
@testable import Quenya

@MainActor
final class AppStateTests: XCTestCase {
    func testThemeDefaultsAndRestoresOnThisDevice() throws {
        let name = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        let settings = ThemeSettings(defaults: defaults)
        XCTAssertEqual(settings.selection, .parchmentBordeaux)
        for choice in AppTheme.allCases {
            settings.selection = choice
            XCTAssertEqual(ThemeSettings(defaults: defaults).selection, choice)
        }
        defaults.set("retired", forKey: ThemeSettings.key)
        XCTAssertEqual(ThemeSettings(defaults: defaults).selection, .parchmentBordeaux)
    }

    func testSetupRetriesAndOnlyUsesEnteredSizesInFirstBrief() async {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        state.user = User(id: "first", name: "Tester", role: "tester", maxStyles: 2)
        state.authPhase = .signedIn
        state.fitProfile = FitProfile(details: FitDetails(), photos: [], connected: true, profileSaved: false)
        state.selectedTab = .swipe
        let details = FitDetails(name: "Alex", tops: "XS", shoes: "7.5")
        StubURLProtocol.setResponse(status: 503, json: #"{"detail":"Offline"}"#)
        await state.completeProfile(details)
        XCTAssertTrue(state.needsProfileSetup)
        XCTAssertNotNil(state.busy.error("setup.first"))
        StubURLProtocol.setResponse(json: #"{"name":"Alex","tops":"XS","waist":"","shoes":"7.5"}"#)
        await state.completeProfile(details)
        XCTAssertEqual(StubURLProtocol.lastRequest?.httpMethod, "PUT")
        XCTAssertEqual(state.fitProfile?.details, details)
        XCTAssertEqual(state.currentBrief.sizes, Sizes(tops: "XS", waist: "", shoes: "7.5"))
        XCTAssertEqual(state.selectedTab, .brief)
        XCTAssertFalse(state.needsProfileSetup)
    }

    func testReturningMembersBypassSetup() {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        state.user = User(id: "member", name: "Tester", role: "tester", maxStyles: 2)
        state.boards = [makeBoard("old", active: true)]
        XCTAssertFalse(state.needsProfileSetup)
        state.boards = []
        state.fitProfile = FitProfile(details: FitDetails(), photos: [], connected: true, profileSaved: true)
        XCTAssertFalse(state.needsProfileSetup)
        state.fitProfile = FitProfile(details: FitDetails(name: "Alex"), photos: [], connected: false)
        XCTAssertFalse(state.needsProfileSetup)
        XCTAssertTrue(FitDetails.validSize("7.5"))
        XCTAssertFalse(FitDetails.validSize("too long for a size"))
    }

    func testNewStyleSurvivesTabRoundTripUntilExplicitSelection() async {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let board = makeBoard("existing", active: true)
        state.boards = [board]
        state.startNewStyle()
        state.currentBrief.text = "Loose linen shirts"
        state.setTab(.swipe)
        await state.selectBoardForSwipe(board)
        state.setTab(.brief)
        XCTAssertEqual(state.briefMode, .new)
        XCTAssertEqual(state.currentBrief.text, "Loose linen shirts")
        let selected = await state.activateFromStrip(board)
        XCTAssertTrue(selected)
        XCTAssertEqual(state.briefMode, .edit)
        XCTAssertEqual(state.currentBrief, board.brief.merged())
    }

    func testEditBriefShortcutRequiresConfirmationBeforeLeavingNewDraft() async {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let board = makeBoard("existing", active: true)
        state.boards = [board]
        state.startNewStyle()
        state.currentBrief.text = "A draft brief"
        state.setTab(.outfits)

        let blocked = await state.editBrief(for: board)

        XCTAssertFalse(blocked)
        XCTAssertEqual(state.selectedTab, .outfits)
        XCTAssertEqual(state.briefMode, .new)
        XCTAssertEqual(state.currentBrief.text, "A draft brief")

        let opened = await state.editBrief(for: board, discardingNewDraft: true)

        XCTAssertTrue(opened)
        XCTAssertEqual(state.selectedTab, .brief)
        XCTAssertEqual(state.briefMode, .edit)
        XCTAssertEqual(state.currentBrief, board.brief.merged())
    }

    func testFitDefaultsAndFailedDeletion() async {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        state.user = User(id: "u", name: "Tester", role: "tester", maxStyles: 2)
        state.authPhase = .signedIn
        state.currentBrief.sizes.tops = "L"
        StubURLProtocol.setResponse(json: #"{"details":{"name":"Alex","tops":"XS","waist":"28","shoes":"7.5"},"photos":["front"],"connected":true}"#)
        await state.refreshFit()
        XCTAssertEqual(state.currentBrief.sizes.tops, "L")
        XCTAssertEqual(state.currentBrief.sizes.waist, "28")
        XCTAssertEqual(state.currentBrief.sizes.shoes, "7.5")
        state.startNewStyle()
        XCTAssertEqual(state.currentBrief.sizes.tops, "XS")
        XCTAssertEqual(state.currentBrief.sizes.waist, "28")
        XCTAssertEqual(state.currentBrief.sizes.shoes, "7.5")
        StubURLProtocol.setResponse(status: 503, json: #"{"detail":"Retry"}"#)
        await state.deleteAccount()
        XCTAssertEqual(state.authPhase, .signedIn)
        XCTAssertEqual(state.fitProfile?.photos, [.front])
        StubURLProtocol.setResponse(json: #"{"ok":true}"#)
        await state.deleteAccount()
        XCTAssertNil(state.fitProfile)
        XCTAssertNil(state.api.tokenStore.token())
    }

    func testSavingFitBeforeFirstStyleFillsUntouchedSizes() {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        state.fitProfile = FitProfile(details: FitDetails(), photos: [], connected: false)
        state.startNewStyle()
        state.currentBrief.sizes.tops = "L"

        state.updateFitDetails(FitDetails(tops: "XS", waist: "28", shoes: "7.5"))

        XCTAssertEqual(state.currentBrief.sizes.tops, "L")
        XCTAssertEqual(state.currentBrief.sizes.waist, "28")
        XCTAssertEqual(state.currentBrief.sizes.shoes, "7.5")
    }

    func testStyleAllowanceAndExistingSessionSurviveInvalidInvite() async {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        state.user = User(id: "u", name: "Tester", role: "tester", maxStyles: 2)
        state.authPhase = .signedIn
        state.boards = [makeBoard("a", active: true)]
        XCTAssertTrue(state.canCreateStyle)
        state.boards.append(makeBoard("b", active: false))
        XCTAssertFalse(state.canCreateStyle)
        await state.redeemInvite("https://app.quenya.co.uk/open")
        XCTAssertEqual(state.authPhase, .signedIn)
        XCTAssertEqual(state.activeBoard?.id, "a")
        state.user?.maxStyles = nil
        XCTAssertTrue(state.canCreateStyle)
    }

    func testRenameStyleTrimsNameAndPreservesSelectedBoard() async throws {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let user = User(id: "tester", name: "Tester", role: "tester", maxStyles: 2)
        let activeBoard = makeBoard("board-a", active: true)
        let otherBoard = makeBoard("board-b", active: false)
        state.user = user
        state.authPhase = .signedIn
        state.cache.activate(userId: user.id)
        state.boards = [activeBoard, otherBoard]

        StubURLProtocol.setResponse(json: "{}")
        let rejectedBlankName = await state.renameStyle(activeBoard, to: "   ")
        XCTAssertFalse(rejectedBlankName)
        XCTAssertNil(StubURLProtocol.lastRequest)

        var renamedBoard = activeBoard
        renamedBoard.label = "Weekend edit"
        StubURLProtocol.setResponse(json: "{\"board\":\(try json(renamedBoard))}")

        let renamed = await state.renameStyle(activeBoard, to: "  Weekend edit  ")

        XCTAssertTrue(renamed)
        XCTAssertEqual(StubURLProtocol.lastRequest?.url?.path, "/api/boards/board-a")
        XCTAssertEqual(StubURLProtocol.lastRequest?.httpMethod, "PATCH")
        let body = try XCTUnwrap(StubURLProtocol.lastBody)
        let payload = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: String])
        XCTAssertEqual(payload["label"], "Weekend edit")
        XCTAssertEqual(state.boards.first?.label, "Weekend edit")
        XCTAssertEqual(state.activeBoard?.id, activeBoard.id)
        XCTAssertEqual(state.boards.last, otherBoard)
    }

    func testEditingStyleSendsUpdatedBriefToItsBoard() async throws {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let user = User(id: "tester", name: "Tester", role: "tester", maxStyles: 2)
        let board = makeBoard("board-a", active: true)
        state.user = user
        state.authPhase = .signedIn
        state.cache.activate(userId: user.id)
        state.boards = [board]
        state.briefMode = .edit
        state.selectedTab = .brief
        state.currentBrief = board.brief

        var updatedBrief = board.brief
        updatedBrief.text = "Saved winter workwear"
        updatedBrief.season = "winter"
        updatedBrief.outerwear = "required"
        var updatedBoard = board
        updatedBoard.brief = updatedBrief
        updatedBoard.version = 2
        let response = """
        {"profile_id":"board-a","brief":\(try json(updatedBrief)),"taste":{"version":2,"profile":{}},
         "version":2,"request_id":"taste-2","board":\(try json(updatedBoard)),"route":null}
        """
        let updatePath = "/api/boards/board-a/brief"
        StubURLProtocol.setResponse(json: response)
        StubURLProtocol.holdRequests(path: updatePath)

        let save = Task { await state.submitBrief(updatedBrief, photos: []) }
        await waitForPending(path: updatePath, count: 1)

        let request = try XCTUnwrap(StubURLProtocol.firstPendingRequest(path: updatePath))
        XCTAssertEqual(request.httpMethod, "PUT")
        let body = try XCTUnwrap(StubURLProtocol.lastPendingBody(path: updatePath))
        let payload = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: Any])
        let sentBrief = try XCTUnwrap(payload["brief"] as? [String: Any])
        XCTAssertEqual(sentBrief["text"] as? String, "Saved winter workwear")
        XCTAssertEqual(sentBrief["season"] as? String, "winter")

        StubURLProtocol.completeNext(path: updatePath, status: 200, json: response)
        await save.value

        XCTAssertNil(state.briefError)
        XCTAssertEqual(state.activeBoard?.brief.text, "Saved winter workwear")
    }

    func testRedeemedTokenSurvivesTemporaryAccountFailure() async {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        state.api.tokenStore.clear()
        StubURLProtocol.setResponse(json: #"{"token":"saved","user":{"id":"u","name":"Tester","role":"tester"}}"#)
        StubURLProtocol.holdRequests(path: "/api/me")
        let login = Task { await state.redeemInvite("invite") }
        await waitForPending(path: "/api/me", count: 1)
        StubURLProtocol.completeNext(path: "/api/me", status: 503, json: #"{"detail":"Offline"}"#)
        await login.value
        XCTAssertEqual(state.api.tokenStore.token(), "saved")
        guard case .failed = state.authPhase else { return XCTFail("Expected a retryable failure") }
    }

    func testBoardLoadFailureDoesNotPresentAnEmptyBriefAfterLogin() async {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        state.api.tokenStore.clear()
        StubURLProtocol.setResponse(json: #"{"token":"saved","user":{"id":"u","name":"Tester","role":"tester"}}"#)
        StubURLProtocol.holdRequests(path: "/api/me")
        StubURLProtocol.holdRequests(path: "/api/boards")
        let login = Task { await state.redeemInvite("invite") }
        await waitForPending(path: "/api/me", count: 1)
        StubURLProtocol.completeNext(path: "/api/me", status: 200, json: #"{"id":"u","name":"Tester","role":"tester"}"#)
        await waitForPending(path: "/api/boards", count: 1)
        XCTAssertNotEqual(state.authPhase, .signedIn)
        StubURLProtocol.completeNext(path: "/api/boards", status: 503, json: #"{"detail":"Offline"}"#)
        await login.value
        XCTAssertEqual(state.api.tokenStore.token(), "saved")
        guard case .failed = state.authPhase else { return XCTFail("Expected retry, not a new style") }
    }

    func testTesterStyleLimitSurfacesInBriefError() async {
        let store = InMemoryTokenStore("test-token")
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StubURLProtocol.self]
        let session = URLSession(configuration: configuration)
        defer { session.invalidateAndCancel() }

        let client = APIClient(
            baseURL: URL(string: "https://api.example.test")!,
            tokenStore: store,
            session: session
        )
        let state = AppState(tokenStore: store, apiClient: client)
        StubURLProtocol.setResponse(
            status: 403,
            json: #"{"detail":"Tester accounts have one style"}"#
        )
        var brief = Brief.default
        brief.text = "One tester style"

        await state.submitBrief(brief, photos: [])

        XCTAssertEqual(state.briefError, "Tester accounts have one style")
        XCTAssertEqual(StubURLProtocol.lastRequest?.url?.path, "/api/profile")
    }

    func testTasteUpdateErrorIsFriendlyAndDismissible() async throws {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let rawDetail = "cursor-agent returned invalid outer JSON"
        StubURLProtocol.setResponse(
            status: 502,
            json: #"{"detail":"cursor-agent returned invalid outer JSON"}"#
        )

        await state.runUpdate()

        XCTAssertEqual(StubURLProtocol.lastRequest?.url?.path, "/api/taste/update")
        let displayedError = try XCTUnwrap(state.tasteUpdateError)
        XCTAssertEqual(
            displayedError,
            "Couldn't update your taste just now. Your swipes are saved, so try again in a minute."
        )
        XCTAssertFalse(displayedError.contains("cursor-agent"))
        XCTAssertEqual(state.busy.error("taste.update"), rawDetail)

        state.dismissTasteUpdateError()

        XCTAssertNil(state.tasteUpdateError)
    }

    func testFailedVerdictClearsBusyAndExposesInlineError() async {
        let store = InMemoryTokenStore("test-token")
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StubURLProtocol.self]
        let session = URLSession(configuration: configuration)
        defer { session.invalidateAndCancel() }

        let client = APIClient(
            baseURL: URL(string: "https://api.example.test")!,
            tokenStore: store,
            session: session
        )
        let state = AppState(tokenStore: store, apiClient: client)
        state.cache.activate(userId: "verdict-\(UUID().uuidString)")
        state.boards = [makeBoard("board-a", active: true)]
        let outfit = Outfit(
            id: "outfit-1",
            title: "Test outfit",
            mood: "Everyday",
            why: "",
            pieces: [],
            totalGbp: 0
        )
        let key = "verdict.\(outfit.id)"
        StubURLProtocol.setResponse(status: 500, json: #"{"detail":"Service unavailable"}"#)

        let saved = await state.verdict(outfit, like: false, reason: "Not my style")

        XCTAssertFalse(saved)
        XCTAssertFalse(state.busy.isBusy(key))
        XCTAssertNotNil(state.busy.error(key))
        XCTAssertEqual(StubURLProtocol.lastRequest?.url?.path, "/api/outfits/outfit-1/verdict")
    }

    func testSwipeRequestKeepsCapturedBoardAfterBoardSwitch() async throws {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let boardA = makeBoard("board-a", active: true)
        let boardB = makeBoard("board-b", active: false)
        state.cache.activate(userId: "swipe-\(UUID().uuidString)")
        state.boards = [boardA, boardB]
        StubURLProtocol.setResponse(
            json: #"{"swipes_since_update":1,"update_due":false}"#
        )
        StubURLProtocol.holdRequests(path: "/api/swipe")

        let swipeTask = Task {
            await state.swipe(Item(id: "item-1", title: "Jacket"), liked: true)
        }
        await waitForPending(path: "/api/swipe", count: 1)
        XCTAssertEqual(try boardIdInPendingRequest(path: "/api/swipe"), boardA.id)

        state.boards = [
            makeBoard(boardA.id, active: false),
            makeBoard(boardB.id, active: true),
        ]
        StubURLProtocol.completeNext(
            path: "/api/swipe",
            status: 200,
            json: #"{"swipes_since_update":1,"update_due":false}"#
        )
        await swipeTask.value
    }

    func testTasteUpdateRequestKeepsCapturedBoardAfterBoardSwitch() async throws {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let boardA = makeBoard("board-a", active: true)
        let boardB = makeBoard("board-b", active: false)
        state.boards = [boardA, boardB]
        StubURLProtocol.setResponse(
            status: 502,
            json: #"{"detail":"Taste update failed"}"#
        )
        StubURLProtocol.holdRequests(path: "/api/taste/update")

        let updateTask = Task { await state.runUpdate() }
        await waitForPending(path: "/api/taste/update", count: 1)
        XCTAssertEqual(try boardIdInPendingRequest(path: "/api/taste/update"), boardA.id)

        state.boards = [
            makeBoard(boardA.id, active: false),
            makeBoard(boardB.id, active: true),
        ]
        StubURLProtocol.completeNext(
            path: "/api/taste/update",
            status: 502,
            json: #"{"detail":"Taste update failed"}"#
        )
        await updateTask.value
    }

    func testRetryFailedRejectRepeatsVerdictAndReason() async throws {
        let store = InMemoryTokenStore("test-token")
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StubURLProtocol.self]
        let session = URLSession(configuration: configuration)
        defer { session.invalidateAndCancel() }

        let client = APIClient(
            baseURL: URL(string: "https://api.example.test")!,
            tokenStore: store,
            session: session
        )
        let state = AppState(tokenStore: store, apiClient: client)
        state.cache.activate(userId: "retry-\(UUID().uuidString)")
        state.boards = [makeBoard("board-a", active: true)]
        let outfit = Outfit(
            id: "outfit-1",
            title: "Test outfit",
            mood: "Everyday",
            why: "",
            pieces: [],
            totalGbp: 0
        )
        let reason = "Too costume-y"
        StubURLProtocol.setResponse(status: 500, json: #"{"detail":"Service unavailable"}"#)

        let firstAttempt = await state.verdict(outfit, like: false, reason: reason)
        XCTAssertFalse(firstAttempt)
        XCTAssertFalse(state.busy.isBusy("verdict.\(outfit.id)"))

        let retry = await state.retryVerdict(outfit)
        XCTAssertFalse(retry)
        let requestBody = try XCTUnwrap(StubURLProtocol.lastBody)
        let payload = try XCTUnwrap(JSONSerialization.jsonObject(with: requestBody) as? [String: Any])
        XCTAssertEqual(payload["verdict"] as? String, "reject")
        XCTAssertEqual(payload["reason"] as? String, reason)
        XCTAssertEqual(StubURLProtocol.lastRequest?.url?.path, "/api/outfits/outfit-1/verdict")
    }

    func testStyleSwitchTracksPendingTargetAndUsesServerBoard() async throws {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let a = makeBoard("a", active: true)
        let b = makeBoard("b", active: false)
        state.boards = [a, b]
        state.selectedTab = .taste
        state.taste = TasteState(current: nil, history: [], counts: ["swipes": 20], core: nil)
        let path = "/api/boards/b/activate"
        StubURLProtocol.setResponse(json: "{}")
        for route in [path, "/api/taste", "/api/boards"] { StubURLProtocol.holdRequests(path: route) }
        let switching = Task { await state.activateFromStrip(b) }
        await waitForPending(path: path, count: 1)
        XCTAssertEqual(state.switchingStyle?.id, "b")
        XCTAssertEqual(state.activeBoard?.id, "a")
        let duplicate = await state.activate(b)
        XCTAssertFalse(duplicate)
        var fresh = makeBoard("b", active: true)
        fresh.label = "Renamed"
        StubURLProtocol.completeNext(path: path, status: 200, json: try json(["board": fresh]))
        let result = await switching.value
        XCTAssertTrue(result)
        await waitForPending(path: "/api/taste", count: 1)
        XCTAssertEqual(state.activeBoard?.label, "Renamed")
        XCTAssertNil(state.switchingStyle)
        XCTAssertNil(state.taste)
        XCTAssertTrue(state.refreshingTaste)
        XCTAssertEqual(StubURLProtocol.pendingCount(path: "/api/boards"), 0)
        StubURLProtocol.completeNext(path: "/api/taste", status: 200, json: #"{"history":[],"counts":{}}"#)
        for _ in 0..<100 where state.refreshingTaste { try await Task.sleep(for: .milliseconds(10)) }
        XCTAssertFalse(state.refreshingTaste)
        XCTAssertEqual(state.taste?.counts, [:])
    }

    func testStyleSwitchFailureKeepsOriginalAndClearsOnReselection() async {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let a = makeBoard("a", active: true)
        let b = makeBoard("b", active: false)
        state.boards = [a, b]
        StubURLProtocol.setResponse(status: 404, json: #"{"detail":"Board not found"}"#)
        let success = await state.activate(b)
        XCTAssertFalse(success)
        XCTAssertNil(state.switchingStyle)
        XCTAssertEqual(state.failedStyle?.id, b.id)
        XCTAssertEqual(state.activeBoard, a)
        let reselected = await state.activate(a)
        XCTAssertTrue(reselected)
        XCTAssertNil(state.failedStyle)
        XCTAssertNil(state.busy.error("style.activate.b"))
    }

    func testActivatingBoardFromOutfitsKeepsTabAndShowsItsSnapshot() async {
        let (state, session) = makeState()
        let boardA = makeBoard("board-a", active: true)
        let boardB = makeBoard("board-b", active: true)
        let outfitA = makeOutfit(id: "outfit-a", title: "A")
        let outfitB = makeOutfit(id: "outfit-b", title: "B")
        state.cache.activate(userId: "test-\(UUID().uuidString)")
        state.cache.update(boardA.id) { $0.outfits = [outfitA] }
        state.cache.update(boardB.id) { $0.outfits = [outfitB] }
        state.boards = [boardA, boardB]
        state.selectedTab = .outfits

        let activated = await state.activateFromStrip(boardB)

        XCTAssertTrue(activated)
        XCTAssertEqual(state.selectedTab, .outfits)
        XCTAssertEqual(state.outfits, [outfitB])
    }

    func testSwapAfterBoardSwitchUpdatesCapturedBoardOnly() async throws {
        let (state, session) = makeState()
        let boardA = makeBoard("board-a", active: true)
        let boardB = makeBoard("board-b", active: true)
        let original = makeOutfit(id: "outfit-1", title: "Original", pieces: [Item(id: "old", title: "Old")])
        let swapped = makeOutfit(id: "outfit-1", title: "Swapped", pieces: [Item(id: "new", title: "New")])
        let item = try XCTUnwrap(original.pieces.first)
        state.cache.activate(userId: "test-\(UUID().uuidString)")
        state.cache.update(boardA.id) { $0.outfits = [original] }
        state.cache.update(boardB.id) { $0.outfits = [] }
        state.boards = [boardA, boardB]
        let path = "/api/outfits/outfit-1/swap"
        StubURLProtocol.setResponse(json: "{}")
        StubURLProtocol.holdRequests(path: path)

        let swapTask = Task { await state.swapOutfit(original, item: item, styleId: boardA.id) }
        await waitForPending(path: path, count: 1)
        XCTAssertEqual(try boardIdInPendingRequest(path: path), boardA.id)
        _ = await state.activateFromStrip(boardB)
        StubURLProtocol.completeNext(path: path, status: 200, json: try json(swapped))
        let swapSucceeded = await swapTask.value
        XCTAssertTrue(swapSucceeded)
        XCTAssertEqual(state.cache.snapshot(for: boardA.id).outfits, [swapped])
        XCTAssertEqual(state.cache.snapshot(for: boardB.id).outfits, [])
        XCTAssertEqual(state.outfits, [])
    }

    func testOlderRebuildResponseIsDropped() async throws {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let board = makeBoard("board-a", active: true)
        let first = makeOutfit(id: "outfit-1", title: "First")
        let second = makeOutfit(id: "outfit-2", title: "Second")
        let stale = makeOutfit(id: "outfit-1", title: "Stale result")
        let newest = makeOutfit(id: "outfit-2", title: "Newest result")
        state.cache.activate(userId: "test-\(UUID().uuidString)")
        state.cache.update(board.id) { $0.outfits = [first, second] }
        state.boards = [board]
        let jobs = "/api/outfits/jobs"
        let oldJob = "\(jobs)/old"
        let newJob = "\(jobs)/new"
        StubURLProtocol.setResponse(json: "{}")
        StubURLProtocol.holdRequests(path: jobs)
        StubURLProtocol.holdRequests(path: oldJob)
        StubURLProtocol.holdRequests(path: newJob)

        let firstTask = Task { await state.rebuildOutfit(first, styleId: board.id) }
        await waitForPending(path: jobs, count: 1)
        XCTAssertEqual(try boardIdInPendingRequest(path: jobs), board.id)
        let secondTask = Task { await state.rebuildOutfit(second, styleId: board.id) }
        await waitForPending(path: jobs, count: 2)
        XCTAssertEqual(try boardIdInPendingRequest(path: jobs), board.id)
        StubURLProtocol.completeLast(path: jobs, status: 202, json: #"{"job_id":"new"}"#)
        StubURLProtocol.completeNext(path: jobs, status: 202, json: #"{"job_id":"old"}"#)
        await waitForPending(path: newJob, count: 1)
        await waitForPending(path: oldJob, count: 1)
        try completeOutfitJob(path: newJob, outfit: newest)
        let secondSucceeded = await secondTask.value
        XCTAssertTrue(secondSucceeded)
        try completeOutfitJob(path: oldJob, outfit: stale)
        let firstSucceeded = await firstTask.value
        XCTAssertTrue(firstSucceeded)

        let results = state.cache.snapshot(for: board.id).outfits
        XCTAssertEqual(results.first(where: { $0.id == first.id })?.title, first.title)
        XCTAssertEqual(results.first(where: { $0.id == second.id })?.title, newest.title)
    }

    func testBuildFinishingAfterBoardSwitchDoesNotPopulateNewBoard() async throws {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let boardA = makeBoard("board-a", active: true)
        let boardB = makeBoard("board-b", active: true)
        let generated = makeOutfit(id: "generated", title: "Generated for A")
        state.cache.activate(userId: "test-\(UUID().uuidString)")
        state.cache.update(boardA.id) { $0.outfits = [] }
        state.cache.update(boardB.id) { $0.outfits = [] }
        state.boards = [boardA, boardB]
        let jobs = "/api/outfits/jobs"
        let job = "\(jobs)/build"
        StubURLProtocol.setResponse(json: "{}")
        StubURLProtocol.holdRequests(path: jobs)
        StubURLProtocol.holdRequests(path: job)

        let buildTask = Task { await state.buildOutfits() }
        await waitForPending(path: jobs, count: 1)
        XCTAssertEqual(try boardIdInPendingRequest(path: jobs), boardA.id)
        StubURLProtocol.completeNext(path: jobs, status: 202, json: #"{"job_id":"build"}"#)
        await waitForPending(path: job, count: 1)
        _ = await state.activateFromStrip(boardB)
        try completeOutfitJob(path: job, outfit: generated)
        await buildTask.value

        XCTAssertEqual(state.activeBoard?.id, boardB.id)
        XCTAssertEqual(state.outfits, [])
        XCTAssertEqual(state.cache.snapshot(for: boardA.id).outfits, [])
        XCTAssertFalse(state.busy.isBusy("outfits.build"))
    }

    func testBuildRetryReusesActionIDAfterServerAcceptsLostRequest() async throws {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let board = makeBoard("board-a", active: true)
        state.cache.activate(userId: "build-retry-\(UUID().uuidString)")
        state.boards = [board]
        let jobsPath = "/api/outfits/jobs"

        StubURLProtocol.setResponse(json: "{}")
        StubURLProtocol.holdRequests(path: jobsPath)
        let firstBuild = Task { await state.buildOutfits() }
        await waitForPending(path: jobsPath, count: 1)
        let firstBody = try XCTUnwrap(StubURLProtocol.lastPendingBody(path: jobsPath))
        let firstPayload = try XCTUnwrap(
            JSONSerialization.jsonObject(with: firstBody) as? [String: Any]
        )
        let firstActionID = try XCTUnwrap(firstPayload["action_id"] as? String)

        StubURLProtocol.completeNext(path: jobsPath, status: 202, json: #"{"job_id":"first"}"#)
        StubURLProtocol.setResponse(status: 500, json: #"{"detail":"Temporary failure"}"#)
        await firstBuild.value
        XCTAssertNotNil(state.outfitError)

        let quota = BetaAllowance(remaining: 0, limit: 3, resetsAt: "2026-12-28T00:00:00Z")
        state.allowances = BetaAllowances(
            swipes: quota,
            outfits: quota,
            previews: quota,
            cachedPreviews: nil
        )
        XCTAssertFalse(state.canBuild)
        XCTAssertTrue(state.canRetryBuild)

        StubURLProtocol.setResponse(status: 202, json: #"{"job_id":"retry"}"#)
        StubURLProtocol.holdRequests(path: jobsPath)
        let retry = Task { await state.buildOutfits() }
        await waitForPending(path: jobsPath, count: 1)
        let retryBody = try XCTUnwrap(StubURLProtocol.lastPendingBody(path: jobsPath))
        let retryPayload = try XCTUnwrap(
            JSONSerialization.jsonObject(with: retryBody) as? [String: Any]
        )
        XCTAssertEqual(retryPayload["action_id"] as? String, firstActionID)

        StubURLProtocol.completeNext(path: jobsPath, status: 202, json: #"{"job_id":"retry"}"#)
        let outfit = makeOutfit(id: "retried", title: "Recovered outfit")
        let result = try json(OutfitsResponse(outfits: [outfit]))
        StubURLProtocol.setResponse(
            status: 200,
            json: #"{"status":"done","result":\#(result)}"#
        )
        await retry.value

        XCTAssertEqual(state.outfits, [outfit])
        XCTAssertNil(state.outfitError)
        XCTAssertFalse(state.canRetryBuild)
    }

    func testTerminalOutfitJobFailureAllowsNewActionIDOnRetry() async throws {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let board = makeBoard("board-a", active: true)
        state.cache.activate(userId: "terminal-build-" + UUID().uuidString)
        state.boards = [board]
        let jobsPath = "/api/outfits/jobs"
        let firstJobPath = "/api/outfits/jobs/first"

        StubURLProtocol.setResponse(json: "{}")
        StubURLProtocol.holdRequests(path: jobsPath)
        StubURLProtocol.holdRequests(path: firstJobPath)
        let firstBuild = Task { await state.buildOutfits() }
        await waitForPending(path: jobsPath, count: 1)
        let firstBody = try XCTUnwrap(StubURLProtocol.lastPendingBody(path: jobsPath))
        let firstPayload = try XCTUnwrap(
            JSONSerialization.jsonObject(with: firstBody) as? [String: Any]
        )
        let firstActionID = try XCTUnwrap(firstPayload["action_id"] as? String)
        StubURLProtocol.completeNext(path: jobsPath, status: 202, json: #"{"job_id":"first"}"#)
        await waitForPending(path: firstJobPath, count: 1)
        StubURLProtocol.completeNext(
            path: firstJobPath,
            status: 200,
            json: #"{"status":"error","error":{"status_code":500,"detail":"Build failed"}}"#
        )
        await firstBuild.value

        XCTAssertFalse(state.canRetryBuild)
        XCTAssertNotNil(state.outfitError)

        let retryJobPath = "/api/outfits/jobs/retry"
        StubURLProtocol.setResponse(status: 202, json: #"{"job_id":"retry"}"#)
        StubURLProtocol.holdRequests(path: jobsPath)
        StubURLProtocol.holdRequests(path: retryJobPath)
        let retry = Task { await state.buildOutfits() }
        await waitForPending(path: jobsPath, count: 1)
        let retryBody = try XCTUnwrap(StubURLProtocol.lastPendingBody(path: jobsPath))
        let retryPayload = try XCTUnwrap(
            JSONSerialization.jsonObject(with: retryBody) as? [String: Any]
        )
        XCTAssertNotEqual(retryPayload["action_id"] as? String, firstActionID)
        StubURLProtocol.completeNext(path: jobsPath, status: 202, json: #"{"job_id":"retry"}"#)
        await waitForPending(path: retryJobPath, count: 1)
        let outfit = makeOutfit(id: "retry-success", title: "Retry succeeded")
        let result = try json(OutfitsResponse(outfits: [outfit]))
        StubURLProtocol.completeNext(
            path: retryJobPath,
            status: 200,
            json: #"{"status":"done","result":\#(result)}"#
        )
        await retry.value

        XCTAssertEqual(state.outfits, [outfit])
        XCTAssertFalse(state.canRetryBuild)
    }

    func testDeckBuildStartsWhileTasteUpdateIsPending() async {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let board = makeBoard("board-a", active: true)
        state.cache.activate(userId: "deck-build-\(UUID().uuidString)")
        state.boards = [board]
        let tastePath = "/api/taste/update"
        let jobsPath = "/api/outfits/jobs"
        StubURLProtocol.setResponse(json: "{}")
        StubURLProtocol.holdRequests(path: tastePath)
        StubURLProtocol.holdRequests(path: jobsPath)

        let build = Task { await state.deckDone() }
        await waitForPending(path: tastePath, count: 1)
        await waitForPending(path: jobsPath, count: 1)
        XCTAssertEqual(state.selectedTab, .outfits)
        XCTAssertTrue(state.outfitLoading)
        StubURLProtocol.completeNext(path: tastePath, status: 409, json: "{}")
        StubURLProtocol.completeNext(path: jobsPath, status: 409, json: "{}")
        await build.value
    }

    func testRebuildRequestKeepsCapturedBoardAfterSwitch() async throws {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let boardA = makeBoard("board-a", active: true)
        let boardB = makeBoard("board-b", active: true)
        let outfit = makeOutfit(id: "outfit-a", title: "A")
        state.cache.activate(userId: "test-\(UUID().uuidString)")
        state.cache.update(boardA.id) { $0.outfits = [outfit] }
        state.cache.update(boardB.id) { $0.outfits = [] }
        state.boards = [boardA, boardB]
        let jobs = "/api/outfits/jobs"
        StubURLProtocol.setResponse(json: "{}")
        StubURLProtocol.holdRequests(path: jobs)

        let rebuildTask = Task {
            await state.rebuildOutfit(outfit, styleId: boardA.id)
        }
        await waitForPending(path: jobs, count: 1)
        XCTAssertEqual(try boardIdInPendingRequest(path: jobs), boardA.id)

        _ = await state.activateFromStrip(boardB)
        StubURLProtocol.completeNext(path: jobs, status: 409, json: "{}")
        await rebuildTask.value

        XCTAssertEqual(state.activeBoard?.id, boardB.id)
        XCTAssertEqual(state.outfits, [])
    }

    func testVerdictRequestKeepsCapturedBoardAfterSwitch() async throws {
        let (state, session) = makeState()
        defer { session.invalidateAndCancel() }
        let boardA = makeBoard("board-a", active: true)
        let boardB = makeBoard("board-b", active: true)
        let outfit = makeOutfit(id: "outfit-a", title: "A")
        state.cache.activate(userId: "test-\(UUID().uuidString)")
        state.cache.update(boardA.id) { $0.outfits = [outfit] }
        state.cache.update(boardB.id) { $0.outfits = [] }
        state.boards = [boardA, boardB]
        let path = "/api/outfits/\(outfit.id)/verdict"
        StubURLProtocol.setResponse(json: "{}")
        StubURLProtocol.holdRequests(path: path)

        let verdictTask = Task {
            await state.verdict(outfit, like: true, styleId: boardA.id)
        }
        await waitForPending(path: path, count: 1)
        XCTAssertEqual(try boardIdInPendingRequest(path: path), boardA.id)

        _ = await state.activateFromStrip(boardB)
        let responseOutfit = makeOutfit(id: outfit.id, title: "Loved")
        StubURLProtocol.completeNext(
            path: path,
            status: 200,
            json: #"{"outfit":\#(try json(responseOutfit)),"taste":null}"#
        )

        let verdictSucceeded = await verdictTask.value
        XCTAssertTrue(verdictSucceeded)
        XCTAssertEqual(state.cache.snapshot(for: boardA.id).outfits.first?.title, "Loved")
        XCTAssertEqual(state.cache.snapshot(for: boardB.id).outfits, [])
    }

    private func makeState() -> (AppState, URLSession) {
        let store = InMemoryTokenStore("test-token")
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StubURLProtocol.self]
        let session = URLSession(configuration: configuration)
        let client = APIClient(
            baseURL: URL(string: "https://api.example.test")!,
            tokenStore: store,
            session: session
        )
        return (AppState(tokenStore: store, apiClient: client), session)
    }

    private func makeBoard(_ id: String, active: Bool) -> Board {
        Board(
            id: id,
            label: id,
            context: "",
            active: active,
            brief: .default,
            version: nil,
            counts: BoardCounts(swipes: 0, outfits: 0, uploads: 0)
        )
    }

    private func makeOutfit(id: String, title: String, pieces: [Item] = []) -> Outfit {
        Outfit(id: id, title: title, mood: "Everyday", why: "", pieces: pieces, totalGbp: 0)
    }

    private func json<T: Encodable>(_ value: T) throws -> String {
        String(decoding: try JSONEncoder().encode(value), as: UTF8.self)
    }

    private func waitForPending(path: String, count: Int) async {
        for _ in 0..<400 {
            if StubURLProtocol.pendingCount(path: path) >= count { return }
            try? await Task.sleep(for: .milliseconds(10))
        }
        XCTFail("Timed out waiting for \(count) \(path) requests")
    }

    private func completeOutfitJob(path: String, outfit: Outfit) throws {
        let result = try json(OutfitsResponse(outfits: [outfit]))
        StubURLProtocol.completeNext(path: path, status: 200, json: #"{"status":"done","result":\#(result)}"#)
    }

    private func boardIdInPendingRequest(path: String) throws -> String? {
        let body = try XCTUnwrap(StubURLProtocol.lastPendingBody(path: path))
        let payload = try XCTUnwrap(
            JSONSerialization.jsonObject(with: body) as? [String: Any]
        )
        return payload["board_id"] as? String
    }
}
