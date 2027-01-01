import Foundation
import Observation

enum AuthPhase: Equatable {
    case loading
    case signedOut(String?)
    case failed(String)
    case signedIn
}

enum AppTab: String, CaseIterable, Codable, Identifiable {
    case brief, swipe, outfits, wardrobe, taste

    init(from decoder: Decoder) throws {
        let raw = try decoder.singleValueContainer().decode(String.self)
        self = ["find", "profile"].contains(raw) ? .wardrobe : AppTab(rawValue: raw) ?? .brief
    }

    var id: String { rawValue }
    var title: String { rawValue.capitalized }
    var symbol: String {
        switch self {
        case .brief: "list.clipboard"
        case .swipe: "rectangle.portrait.on.rectangle.portrait.angled"
        case .outfits: "hanger"
        case .wardrobe: "tshirt"
        case .taste: "slider.horizontal.3"
        }
    }
}

enum BriefMode: Equatable {
    case new
    case edit
}

private struct OutfitActionKey: Hashable {
    let styleID: String
    let count: Int
    let lockedIDs: [String]
    let excludedIDs: [String]
}

struct ToastMessage: Identifiable {
    let id = UUID()
    let title: String
    let lines: [String]
}

private struct VerdictAttempt {
    let like: Bool
    let reason: String?
    let styleId: String
}

enum PresentedSheet: Identifiable {
    case profile
    case item(Item)
    case reject(Outfit, boardId: String)
    case photo(UploadResult)

    var id: String {
        switch self {
        case .profile: "profile"
        case .item(let item): "item-\(item.id)"
        case .reject(let outfit, _): "reject-\(outfit.id)"
        case .photo(let upload): "photo-\(upload.uploadId)"
        }
    }
}

@Observable
@MainActor
final class AppState {
    private(set) var api: APIClient
    private let tokenStore: TokenStore
    @ObservationIgnored private var pendingSwipes: [String: [UUID: Task<Void, Never>]] = [:]
    @ObservationIgnored private var pendingOutfitActionIDs: [OutfitActionKey: String] = [:]
    private var launchID = UUID()
    private var boardsRefreshID = UUID()
    private var tasteRefreshID = UUID()
    private var outfitBuildID = UUID()
    private var deckLoadID = UUID()
    @ObservationIgnored private var deckRequest: (styleId: String, userId: String, task: Task<Void, Never>)?
    private static let deckPageSize = 32
    private static let deckRefillThreshold = 18
    private var outfitGenerations: [String: UUID] = [:]
    private var outfitTasks: [String: [UUID: Task<Void, Error>]] = [:]
    private var outfitTaskBusyKeys: [String: [UUID: String]] = [:]
    let cache: StyleCache
    let busy = BusyTracker()

    var authPhase: AuthPhase = .loading
    var user: User?
    var fitProfile: FitProfile?
    var loginEnabled = false

    var needsProfileSetup: Bool {
        user?.role == "tester" && boards.isEmpty && fitProfile?.hasSavedProfile != true
    }

    func completeProfile(_ details: FitDetails) async {
        guard needsProfileSetup, fitProfile != nil, let owner = user?.id else { return }
        await busy.run("setup." + owner) {
            let result = try await self.api.saveFit(details)
            guard self.user?.id == owner, self.needsProfileSetup else { return }
            self.selectedTab = .brief
            self.updateFitDetails(result)
        }
    }

    private var newBrief: Brief {
        var brief = Brief.default
        brief.text = ""
        brief.sizes = sizesWithFitDefaults(brief.sizes)
        return brief
    }

    private func sizesWithFitDefaults(_ sizes: Sizes) -> Sizes {
        guard let fit = fitProfile?.details else { return sizes }
        var result = sizes
        let defaults = Brief.default.sizes
        if result.tops == defaults.tops || result.tops.isEmpty { result.tops = fit.tops }
        if result.waist == defaults.waist || result.waist.isEmpty { result.waist = fit.waist }
        if result.shoes == defaults.shoes || result.shoes.isEmpty { result.shoes = fit.shoes }
        return result
    }

    func refreshFit() async {
        guard let id = user?.id else { return }
        await busy.run("fit." + id) { try await self.loadFit() }
    }

    func loadFit() async throws {
        guard let id = user?.id else { return }
        let result = try await api.fit()
        guard user?.id == id, !Task.isCancelled else { return }
        fitProfile = result
        if briefMode == .new { currentBrief.sizes = sizesWithFitDefaults(currentBrief.sizes) }
    }

    func updateFitDetails(_ details: FitDetails) {
        fitProfile?.details = details
        fitProfile?.profileSaved = true
        if briefMode == .new { currentBrief.sizes = sizesWithFitDefaults(currentBrief.sizes) }
    }
    var boards: [Board] = []
    var taste: TasteState?
    private(set) var switchingStyle: Board?
    private(set) var refreshingTaste = false
    var failedStyle: Board?
    var outfits: [Outfit] {
        get {
            guard let styleId = activeBoard?.id else { return [] }
            return cache.snapshot(for: styleId).outfits
        }
        set {
            guard let styleId = activeBoard?.id else { return }
            cache.update(styleId) { $0.outfits = newValue }
        }
    }
    var locked: [String: [String]] {
        get {
            guard let styleId = activeBoard?.id else { return [:] }
            return cache.snapshot(for: styleId).locked
        }
        set {
            guard let styleId = activeBoard?.id else { return }
            cache.update(styleId) { $0.locked = newValue }
        }
    }
    var swapSeen: [String: [String]] {
        get {
            guard let styleId = activeBoard?.id else { return [:] }
            return cache.snapshot(for: styleId).swapSeen
        }
        set {
            guard let styleId = activeBoard?.id else { return }
            cache.update(styleId) { $0.swapSeen = newValue }
        }
    }
    var deck: [Item] {
        get {
            guard let styleId = activeBoard?.id else { return [] }
            return cache.snapshot(for: styleId).deck
        }
        set {
            guard let styleId = activeBoard?.id else { return }
            cache.update(styleId) { $0.deck = newValue }
        }
    }
    var allowances: BetaAllowances?
    var canBuild: Bool { allowances?.outfits.remaining != 0 }
    var buildTitle: String {
        allowances?.outfits.remaining == 1 ? "Build last outfit" : "Build outfit"
    }
    var swipeLimitReached: Bool { allowances?.swipes.remaining == 0 }
    @ObservationIgnored private var allowanceRequest = UUID()

    func refreshAllowances() async {
        guard let owner = user?.id else { return }
        let request = UUID()
        allowanceRequest = request
        guard let next = try? await api.allowances(), user?.id == owner,
              allowanceRequest == request else { return }
        let wasEmpty = swipeLimitReached
        allowances = next
        if wasEmpty && !swipeLimitReached { await ensureDeck() }
    }

    var swipedCount: Int {
        guard let styleId = activeBoard?.id else { return 0 }
        return cache.snapshot(for: styleId).swiped
    }
    var swipesSinceUpdate: Int {
        taste?.counts["swipes_since_update"] ?? 0
    }
    var toast: ToastMessage?
    var updating = false
    var tasteUpdateError: String?
    private var lastVerdictAttempts: [String: VerdictAttempt] = [:]
    var picking = true
    var deckLoading = false
    var deckError: String?
    var selectedTab: AppTab = .brief {
        didSet {
            guard user != nil, activeBoard != nil else { return }
            saveSessionSnapshot()
        }
    }
    var briefMode: BriefMode = .new
    var currentBrief: Brief = {
        var value = Brief.default
        value.text = ""
        return value
    }()
    var creatingBrief = false
    var briefError: String?
    var deckKey = 0
    var presentedSheet: PresentedSheet?
    var outfitError: String?
    var outfitLoading = false

    var canRetryBuild: Bool {
        guard let styleID = activeBoard?.id else { return false }
        let key = OutfitActionKey(styleID: styleID, count: 1, lockedIDs: [], excludedIDs: [])
        return pendingOutfitActionIDs[key] != nil
    }

    var activeBoard: Board? { boards.first(where: \.active) }
    var currentVersion: Int? { taste?.current?.version }
    var canCreateStyle: Bool { user?.maxStyles.map { boards.count < $0 } ?? true }
    var hasProfile: Bool { taste?.current != nil }
    var isDebug: Bool {
        #if DEBUG
        !AppConfig.isDemo
        #else
        false
        #endif
    }

    init(
        tokenStore: TokenStore = KeychainTokenStore(),
        apiClient: APIClient? = nil,
        cache: StyleCache? = nil
    ) {
        self.tokenStore = tokenStore
        self.cache = cache ?? StyleCache()
        api = apiClient ?? APIClient(baseURL: AppConfig.baseURL, tokenStore: tokenStore)
        installUnauthorizedHandler()
    }

    func launch() async {
        let requestID = UUID()
        launchID = requestID
        guard tokenStore.token() != nil else {
            authPhase = .signedOut(nil)
            return
        }

        let cachedSession = cache.loadSession()
        if let cachedSession {
            user = cachedSession.user
            boards = cachedSession.boards
            taste = cachedSession.taste
            cache.activate(userId: cachedSession.userId)
            syncBriefWithActiveBoard()
            if let styleId = activeBoard?.id {
                let snapshot = cache.snapshot(for: styleId)
                picking = false
                startDeckFetch(for: styleId)
                selectedTab = cachedSession.lastTab ?? (
                    !snapshot.deck.isEmpty || !snapshot.outfits.isEmpty ? .swipe : .brief
                )
            } else {
                selectedTab = .brief
            }
            authPhase = .signedIn
        }

        do {
            let refreshedUser = try await api.me()
            guard !Task.isCancelled, launchID == requestID else { return }
            if let cachedSession, cachedSession.userId != refreshedUser.id {
                await cache.flush()
                cache.clear()
                resetPerUserState()
                cache.activate(userId: refreshedUser.id)
            } else {
                cache.activate(userId: refreshedUser.id)
            }
            user = refreshedUser
            let boardsRefreshed = await refreshBoards()
            guard !Task.isCancelled, launchID == requestID, user?.id == refreshedUser.id else { return }
            guard boardsRefreshed || cachedSession?.userId == refreshedUser.id else {
                authPhase = .failed("Couldn’t load your styles. Please try again.")
                return
            }
            // A cached session can already be editing a second style during refresh.
            if authPhase != .signedIn || briefMode == .edit || cachedSession?.boards.isEmpty == true {
                syncBriefWithActiveBoard()
            }
            authPhase = .signedIn
            if let styleId = activeBoard?.id { startDeckFetch(for: styleId) }
            let tasteRefreshed = await refreshTaste()
            guard !Task.isCancelled, launchID == requestID else { return }
            if boardsRefreshed && tasteRefreshed { saveSessionSnapshot() }
        } catch is CancellationError {
            return
        } catch let error as APIError where error.status == 401 {
            guard !Task.isCancelled, launchID == requestID else { return }
            await cache.flush()
            cache.clear()
            resetPerUserState()
            authPhase = .signedOut(nil)
        } catch {
            guard !Task.isCancelled, launchID == requestID else { return }
            if cachedSession == nil {
                authPhase = .failed(error.localizedDescription)
            }
        }
    }

    func retryLaunch() async {
        authPhase = .loading
        await launch()
    }

    func redeemInvite(_ input: String) async {
        guard authPhase != .signedIn, tokenStore.token() == nil else { return }
        guard let token = InviteLink.token(from: input) else {
            authPhase = .signedOut("Paste a valid invite link or token.")
            return
        }
        await authenticate {
            do { return try await self.api.invite(token) }
            catch let error as APIError where [401, 403, 410].contains(error.status) {
                throw APIError(status: error.status, message: "This invite couldn’t be verified. Check the code or request a new invite.", requestIds: [])
            }
        }
    }

    func authenticate(_ login: @escaping () async throws -> AuthResult) async {
        guard authPhase != .signedIn, tokenStore.token() == nil, !busy.isBusy("auth.invite") else { return }
        let completed = await busy.run("auth.invite") {
            let result = try await login()
            self.tokenStore.save(result.token)
            guard self.tokenStore.token() == result.token else {
                throw APIError(status: 0, message: "Couldn’t save your sign-in securely.", requestIds: [])
            }
            let redeemedUser = try await self.api.me()
            if self.cache.userId != nil && self.cache.userId != redeemedUser.id {
                await self.cache.flush()
                self.cache.clear()
            }
            self.user = redeemedUser
            self.cache.activate(userId: redeemedUser.id)
            guard await self.refreshBoards(), self.user?.id == redeemedUser.id else {
                throw APIError(status: 0, message: "Couldn’t load your styles. Please try again.", requestIds: [])
            }
            self.syncBriefWithActiveBoard()
            self.authPhase = .signedIn
            if let styleId = self.activeBoard?.id {
                self.picking = false
                self.startDeckFetch(for: styleId)
            }
            let tasteRefreshed = await self.refreshTaste()
            if tasteRefreshed { self.saveSessionSnapshot() }
        }
        if !completed {
            // An invite can be single-use. Keep a redeemed session on a transient /me failure.
            if tokenStore.token() != nil {
                authPhase = .failed(busy.error("auth.invite") ?? "Try connecting again.")
                return
            }
            tokenStore.clear()
            await cache.flush()
            cache.clear()
            resetPerUserState()
            authPhase = .signedOut(busy.error("auth.invite"))
        }
    }

    func signOut() async {
        guard !busy.isBusy("auth.signout") else { return }
        await cache.flush()
        await busy.run("auth.signout") {
            _ = try await self.api.logout()
        }
        tokenStore.clear()
        cache.clear()
        resetPerUserState()
        authPhase = .signedOut(nil)
    }

    func deleteAccount() async {
        guard !busy.isBusy("auth.delete") else { return }
        await cache.flush()
        let deleted = await busy.run("auth.delete") {
            _ = try await self.api.deleteAccount()
        }
        guard deleted else { return }
        tokenStore.clear()
        cache.clear()
        resetPerUserState()
        authPhase = .signedOut(nil)
    }

    func changeBaseURL(_ value: String?) async {
        if let value, let url = AppConfig.validURL(value) {
            UserDefaults.standard.set(url.absoluteString, forKey: AppConfig.userDefaultsKey)
        } else {
            UserDefaults.standard.removeObject(forKey: AppConfig.userDefaultsKey)
        }
        tokenStore.clear()
        await cache.flush()
        cache.clear()
        resetPerUserState()
        configureAPI()
        authPhase = .signedOut(nil)
    }

    @discardableResult
    func refreshBoards() async -> Bool {
        let requestID = UUID()
        boardsRefreshID = requestID
        do {
            let result = try await api.boards()
            guard !Task.isCancelled, boardsRefreshID == requestID else { return false }
            boards = result
            saveSessionSnapshot()
            return true
        } catch is CancellationError {
            return false
        } catch {
            return false
        }
    }

    @discardableResult
    func refreshTaste(styleId: String? = nil) async -> Bool {
        let requestStyleId = styleId ?? activeBoard?.id
        let requestID = UUID()
        tasteRefreshID = requestID
        refreshingTaste = true
        defer { if tasteRefreshID == requestID { refreshingTaste = false } }
        do {
            let result = try await api.taste(boardId: requestStyleId)
            guard !Task.isCancelled,
                  tasteRefreshID == requestID,
                  activeBoard?.id == requestStyleId else { return false }
            taste = result
            saveSessionSnapshot()
            return true
        } catch is CancellationError {
            return false
        } catch {
            guard !Task.isCancelled,
                  tasteRefreshID == requestID,
                  activeBoard?.id == requestStyleId else { return false }
            if taste == nil {
                taste = TasteState(current: nil, history: [], counts: [:], core: nil)
            }
            return false
        }
    }

    func setTab(_ tab: AppTab) {
        if tab == .swipe, activeBoard != nil { picking = false }
        selectedTab = tab
        // A tab round trip must keep the SwiftUI editor (including selected photos) alive.
        if tab == .brief, activeBoard == nil, briefMode == .edit {
            syncBriefWithActiveBoard()
        }
    }

    func startNewStyle() {
        guard canCreateStyle else { return }
        briefError = nil
        briefMode = .new
        currentBrief = newBrief
        selectedTab = .brief
    }

    func activate(_ board: Board) async -> Bool {
        guard !creatingBrief, switchingStyle == nil,
              let target = boards.first(where: { $0.id == board.id }) else { return false }
        failedStyle = nil
        for key in busy.errors.keys where key.hasPrefix("style.activate.") { busy.clearError(key) }
        guard activeBoard?.id != target.id else {
            if selectedTab == .brief && briefMode == .new { currentBrief = target.brief.merged() }
            return true
        }

        let key = "style.activate.\(target.id)"
        switchingStyle = target
        defer { switchingStyle = nil }
        let requestUser = user?.id
        var selected = target
        let activated = await busy.run(key) {
            if !target.active {
                selected = try await self.api.activate(target.id).board
                guard selected.id == target.id else {
                    throw APIError(status: 0, message: "Couldn’t switch styles.", requestIds: [])
                }
            }
        }
        guard user?.id == requestUser, boards.contains(where: { $0.id == target.id }) else { return false }
        guard activated else {
            if busy.error(key) != nil { failedStyle = target }
            return false
        }
        // Ignore any older list response and never save the previous style's taste under this one.
        boardsRefreshID = UUID()
        boards = boards.map { current in
            var updated = current.id == selected.id ? selected : current
            updated.active = current.id == selected.id
            return updated
        }
        taste = nil
        tasteUpdateError = nil
        toast = nil
        if briefMode == .edit || selectedTab == .brief {
            currentBrief = selected.brief.merged()
            briefError = nil
        }
        boardChanged(refreshList: false)
        saveSessionSnapshot()
        return true
    }

    func activateFromStrip(_ board: Board) async -> Bool {
        let wasOnBrief = selectedTab == .brief
        guard await activate(board) else { return false }
        if wasOnBrief {
            selectedTab = .brief
            briefError = nil
            briefMode = .edit
        }
        return true
    }

    func editBrief(for board: Board, discardingNewDraft: Bool = false) async -> Bool {
        guard briefMode != .new || discardingNewDraft else { return false }
        guard await activate(board) else { return false }
        currentBrief = activeBoard?.brief.merged() ?? board.brief.merged()
        briefMode = .edit
        briefError = nil
        selectedTab = .brief
        return true
    }

    @discardableResult
    func renameStyle(_ board: Board, to label: String) async -> Bool {
        let cleanedLabel = label.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleanedLabel.isEmpty, cleanedLabel.unicodeScalars.count <= 80,
              let requestUser = cache.userId, user?.id == requestUser,
              boards.contains(where: { $0.id == board.id }) else { return false }
        if boards.first(where: { $0.id == board.id })?.label == cleanedLabel { return true }

        let key = "style.rename.\(board.id)"
        return await busy.run(key) {
            let response = try await self.api.rename(id: board.id, label: cleanedLabel)
            guard response.board.id == board.id else {
                throw APIError(status: 0, message: "Couldn’t confirm the renamed style.", requestIds: [])
            }
            guard self.cache.userId == requestUser,
                  let index = self.boards.firstIndex(where: { $0.id == board.id }) else {
                throw CancellationError()
            }
            self.boardsRefreshID = UUID()
            self.boards[index].label = response.board.label
            self.saveSessionSnapshot()
        }
    }

    func selectBoardForSwipe(_ board: Board) async {
        if await activate(board) { picking = false }
    }

    func submitBrief(_ brief: Brief, photos: [Data]) async {
        guard !busy.isBusy("brief.submit"), !busy.active.contains(where: { $0.hasPrefix("style.activate.") }) else { return }
        let requestUser = cache.userId
        creatingBrief = true
        briefError = nil
        currentBrief = brief
        let completed = await busy.run("brief.submit") {
            let result: ProfileResult
            if self.briefMode == .edit {
                guard let board = self.activeBoard else {
                    throw APIError(status: 0, message: "Select a style before updating.", requestIds: [])
                }
                result = try await self.api.updateBrief(boardId: board.id, brief: brief)
                self.cancelDeckFetch()
                self.cache.invalidate(board.id)
                self.refreshAfterTasteUpdate(result.taste)
            } else {
                result = try await self.api.createProfile(brief, newBoard: true)
            }
            guard self.cache.userId == requestUser else { return }
            // Start with the authoritative response even if one of the follow-up reads fails.
            self.boardsRefreshID = UUID()
            self.boards = self.boards.filter { $0.id != result.board.id }.map {
                var board = $0
                board.active = false
                return board
            } + [result.board]
            self.taste = TasteState(current: result.taste, history: [], counts: [:], core: nil)
            self.syncBriefWithActiveBoard()
            self.saveSessionSnapshot()
            if photos.isEmpty { self.startDeckFetch(for: result.profileId) }
            _ = await self.refreshBoards()
            guard self.activeBoard?.id == result.profileId else { return }
            _ = await self.refreshTaste(styleId: result.profileId)
            guard self.activeBoard?.id == result.profileId else { return }
            for photo in photos {
                do { try await self.upload(photo, boardId: result.profileId) }
                catch { self.showToast("Couldn't read a photo", lines: [error.localizedDescription]) }
            }
            self.saveSessionSnapshot()
            if let styleId = self.activeBoard?.id { self.startDeckFetch(for: styleId) }
            self.deckKey += 1
            self.picking = false
            self.selectedTab = .swipe
        }
        if !completed { briefError = busy.error("brief.submit") }
        creatingBrief = false
    }

    func preloadSwipeImages() async {
        guard let styleId = activeBoard?.id, let owner = cache.userId else { return }
        let cards = Array(deck.prefix(8))
        // Prioritize the initial cards. Slower downloads farther ahead shouldn't
        // delay saving the previews needed on the next launch.
        for offset in stride(from: 0, to: cards.count, by: 3) {
            let batch = Array(cards.dropFirst(offset).prefix(3))
            let previews = await ImageCache.shared.prefetch(batch, baseURL: AppConfig.baseURL)
            guard !Task.isCancelled, cache.userId == owner, activeBoard?.id == styleId else { return }
            guard !previews.isEmpty else { continue }
            cache.update(styleId) { snapshot in
                for index in snapshot.deck.indices {
                    let item = snapshot.deck[index]
                    if item.source.lowercased() != "vinted", item.imagePreview == nil,
                       let path = item.imagePath, let preview = previews[path] {
                        snapshot.deck[index].imagePreview = preview
                    }
                }
            }
        }
    }

    func ensureDeck() async {
        guard let styleId = activeBoard?.id else { return }
        let waitingForFirstCard = cache.snapshot(for: styleId).deck.isEmpty
        let fetch = startDeckFetch(for: styleId)
        if waitingForFirstCard {
            await fetch?.value
        }
    }

    func reloadDeck() async {
        guard let styleId = activeBoard?.id else { return }
        await startDeckFetch(for: styleId, force: true)?.value
    }

    @discardableResult
    private func startDeckFetch(for styleId: String, force: Bool = false) -> Task<Void, Never>? {
        guard let userId = cache.userId, activeBoard?.id == styleId else { return nil }
        if let deckRequest {
            if deckRequest.styleId == styleId && deckRequest.userId == userId { return deckRequest.task }
            cancelDeckFetch()
        }
        let snapshot = cache.snapshot(for: styleId)
        if let left = allowances?.swipes.remaining, left <= snapshot.deck.count && !force { return nil }
        guard !swipeLimitReached else { return nil }
        guard force || snapshot.deck.count <= Self.deckRefillThreshold else { return nil }
        let excluded = snapshot.deck.map(\.id) + Array(snapshot.sentSwipeIds.suffix(24))
        let requestID = UUID()
        deckLoadID = requestID
        deckLoading = true
        deckError = nil
        let task = Task { [weak self] in
            guard let self else { return }
            await self.fetchDeck(for: styleId, userId: userId, requestID: requestID, excluded: excluded)
        }
        deckRequest = (styleId, userId, task)
        return task
    }

    private func fetchDeck(for styleId: String, userId: String, requestID: UUID, excluded: [String]) async {
        defer {
            if deckLoadID == requestID {
                deckRequest = nil
                deckLoading = false
            }
        }

        do {
            guard !Task.isCancelled, cache.userId == userId else { return }
            let available = (allowances?.swipes.remaining ?? 100) - cache.snapshot(for: styleId).deck.count
            guard available > 0 else { return }
            let result = try await api.deck(n: min(Self.deckPageSize, available), boardId: styleId, excludeIds: excluded)
            guard !Task.isCancelled,
                  deckLoadID == requestID,
                  cache.userId == userId,
                  activeBoard?.id == styleId else { return }
            cache.update(styleId) { snapshot in
                var seen = Set(snapshot.deck.map(\.id)).union(snapshot.sentSwipeIds)
                snapshot.deck.append(contentsOf: result.filter { seen.insert($0.id).inserted })
                snapshot.deckFetchedAt = Date()
            }
        } catch is CancellationError {
            return
        }
        catch {
            guard !Task.isCancelled,
                  deckLoadID == requestID,
                  cache.userId == userId,
                  activeBoard?.id == styleId else { return }
            if cache.snapshot(for: styleId).deck.isEmpty {
                deckError = error.localizedDescription
            }
        }
    }

    func refreshDeckQuietly(maxAge: TimeInterval?) async {
        guard let styleId = activeBoard?.id else { return }
        if let maxAge,
           let fetchedAt = cache.snapshot(for: styleId).deckFetchedAt,
           Date().timeIntervalSince(fetchedAt) < maxAge {
            return
        }
        await startDeckFetch(for: styleId)?.value
    }

    func commitSwipe(_ item: Item, liked: Bool) {
        guard !swipeLimitReached, let styleId = activeBoard?.id, let userId = cache.userId,
              cache.snapshot(for: styleId).deck.contains(where: { $0.id == item.id }) else { return }
        allowanceRequest = UUID()
        if let left = allowances?.swipes.remaining { allowances?.swipes.remaining = max(0, left - 1) }
        recordSwipe(item, styleId: styleId)
        startDeckFetch(for: styleId)
        let id = UUID()
        pendingSwipes[styleId, default: [:]][id] = Task {
            await self.saveSwipe(item, liked: liked, styleId: styleId, userId: userId)
            self.pendingSwipes[styleId]?[id] = nil
        }
    }

    func swipe(_ item: Item, liked: Bool) async {
        guard let styleId = activeBoard?.id, let userId = cache.userId else { return }
        if !cache.snapshot(for: styleId).sentSwipeIds.contains(item.id) {
            recordSwipe(item, styleId: styleId)
        }
        await saveSwipe(item, liked: liked, styleId: styleId, userId: userId)
    }

    private func saveSwipe(_ item: Item, liked: Bool, styleId: String, userId: String) async {
        guard cache.userId == userId else { return }
        do {
            let result = try await api.swipe(
                itemId: item.id,
                liked: liked,
                boardId: styleId
            )
            guard cache.userId == userId else { return }
            if activeBoard?.id == styleId, var updatedTaste = taste {
                updatedTaste.counts["swipes_since_update"] = result.swipesSinceUpdate
                taste = updatedTaste
            }
            if let returned = result.swipes, let local = allowances?.swipes,
               local.resetsAt != returned.resetsAt || returned.remaining < local.remaining {
                allowances?.swipes = returned
            }
            if result.updateDue && !updating { await runUpdate(styleId: styleId) }
        } catch {
            guard cache.userId == userId else { return }
            cache.update(styleId) { snapshot in
                snapshot.sentSwipeIds.removeAll { $0 == item.id }
                if !snapshot.deck.contains(where: { $0.id == item.id }) {
                    snapshot.deck.insert(item, at: 0)
                }
                snapshot.swiped = max(0, snapshot.swiped - 1)
            }
            await refreshAllowances()
            showToast("Swipe not saved", lines: [error.localizedDescription])
        }
    }

    func recordSwipe(_ item: Item) {
        guard let styleId = activeBoard?.id else { return }
        recordSwipe(item, styleId: styleId)
    }

    private func recordSwipe(_ item: Item, styleId: String) {
        cache.update(styleId) { snapshot in
            snapshot.deck.removeAll { $0.id == item.id }
            snapshot.sentSwipeIds.append(item.id)
            if snapshot.sentSwipeIds.count > 500 {
                snapshot.sentSwipeIds.removeFirst(snapshot.sentSwipeIds.count - 500)
            }
            snapshot.swiped += 1
        }
    }

    func deckDone() async {
        guard let styleId = activeBoard?.id else { return }
        await finishSwipes(styleId)
        guard activeBoard?.id == styleId else { return }
        if allowances == nil {
            await refreshAllowances()
        }
        if allowances == nil {
            async let legacyRefresh: Void = runUpdate(styleId: styleId)
            await buildOutfits()
            await legacyRefresh
            return
        }
        await buildOutfits()
    }

    func dismissTasteUpdateError() { tasteUpdateError = nil }

    func runUpdate(styleId: String? = nil) async {
        guard !updating, !busy.isBusy("taste.update") else { return }
        let requestStyleId = styleId ?? activeBoard?.id
        let requestUserId = cache.userId
        updating = true
        tasteUpdateError = nil
        let completed = await busy.run("taste.update") {
            do {
                let result = try await self.api.updateTaste(boardId: requestStyleId)
                guard self.cache.userId == requestUserId, self.activeBoard?.id == requestStyleId else { return }
                self.refreshAfterTasteUpdate(result, styleId: requestStyleId)
            }
            catch let error as APIError where error.status == 409 { }
            catch { throw error }
        }
        if !completed, cache.userId == requestUserId, activeBoard?.id == requestStyleId {
            tasteUpdateError = "Couldn't update your taste just now. Your swipes are saved, so try again in a minute."
        }
        updating = false
    }

    private func refreshAfterTasteUpdate(_ version: TasteVersion?, styleId: String? = nil) {
        guard version != nil else { return }
        let requestStyleId = styleId ?? activeBoard?.id
        Task {
            async let tasteTask = refreshTaste(styleId: requestStyleId)
            async let boardsTask = refreshBoards()
            _ = await (tasteTask, boardsTask)
        }
    }

    func showToast(_ title: String, lines: [String] = []) {
        toast = ToastMessage(title: title, lines: lines)
        dismissToastLater(id: toast?.id)
    }

    func dismissToastLater(id: UUID?) {
        guard let id else { return }
        Task {
            try? await Task.sleep(for: .seconds(3.5))
            if toast?.id == id { toast = nil }
        }
    }

    func finishSwipes(_ styleId: String) async {
        while let task = pendingSwipes[styleId]?.values.first {
            await task.value
        }
    }

    func refreshSavedOutfits() async {
        guard let boardId = activeBoard?.id, !outfitLoading else { return }
        let previous = outfits.prefix(1)
        for outfit in previous {
            guard !Task.isCancelled, activeBoard?.id == boardId else { return }
            do {
                let fresh = try await api.outfit(id: outfit.id, boardId: boardId)
                guard !Task.isCancelled, activeBoard?.id == boardId,
                      outfits.contains(outfit) else { continue }
                replace(outfit, with: fresh, styleId: boardId)
            } catch is CancellationError { return }
            catch {
                guard activeBoard?.id == boardId, outfits.contains(outfit) else { continue }
                stockWarnings[outfit.id] = error.localizedDescription
                continue
            }
            stockWarnings[outfit.id] = nil
        }
    }

    var stockWarnings: [String: String] = [:]

    func buildOutfits() async {
        guard let styleId = activeBoard?.id else { return }
        let actionKey = OutfitActionKey(styleID: styleId, count: 1, lockedIDs: [], excludedIDs: [])
        guard canBuild || pendingOutfitActionIDs[actionKey] != nil else {
            setTab(.outfits)
            return
        }
        await finishSwipes(styleId)
        guard activeBoard?.id == styleId, !busy.isBusy("outfits.build") else { return }
        let actionID = outfitActionID(for: actionKey)
        let requestID = UUID()
        outfitBuildID = requestID
        selectedTab = .outfits
        outfitLoading = true
        outfitError = nil
        defer {
            if outfitBuildID == requestID { outfitLoading = false }
        }
        let completed = await busy.run("outfits.build") {
            try await self.runOutfitGeneration(styleId: styleId, busyKey: "outfits.build") { generation in
                let response: OutfitsResponse
                do {
                    response = try await self.api.outfits(
                        count: 1,
                        boardId: styleId,
                        actionId: actionID
                    )
                } catch {
                    if (error as? APIError)?.terminalOutfitJobFailure == true {
                        self.completeOutfitAction(actionKey)
                    }
                    throw error
                }
                guard !Task.isCancelled,
                      self.outfitBuildID == requestID,
                      self.isCurrentOutfitGeneration(styleId: styleId, generation: generation) else { return }
                self.completeOutfitAction(actionKey)
                guard let next = response.outfits.first else {
                    throw APIError(status: 409, message: "No new outfit available. Try another swipe.", requestIds: [])
                }
                self.cache.update(styleId) { $0.outfits = [next] }
            }
        }
        await refreshAllowances()
        guard outfitBuildID == requestID else { return }
        if !completed && (canBuild || canRetryBuild) {
            outfitError = busy.error("outfits.build")
        }
    }

    func runOutfitGeneration(
        styleId: String,
        busyKey: String? = nil,
        operation: @escaping @MainActor (UUID) async throws -> Void
    ) async throws {
        let generation = UUID()
        outfitGenerations[styleId] = generation
        let task = Task { try await operation(generation) }
        outfitTasks[styleId, default: [:]][generation] = task
        if let busyKey { outfitTaskBusyKeys[styleId, default: [:]][generation] = busyKey }
        defer {
            outfitTasks[styleId]?[generation] = nil
            if outfitTasks[styleId]?.isEmpty == true { outfitTasks[styleId] = nil }
            outfitTaskBusyKeys[styleId]?[generation] = nil
            if outfitTaskBusyKeys[styleId]?.isEmpty == true { outfitTaskBusyKeys[styleId] = nil }
        }
        try await task.value
    }

    func isCurrentOutfitGeneration(styleId: String, generation: UUID) -> Bool {
        outfitGenerations[styleId] == generation
    }

    func canRetryRebuild(_ outfit: Outfit) -> Bool {
        guard let styleID = activeBoard?.id else { return false }
        let request = rebuildRequest(for: outfit, styleID: styleID)
        let key = OutfitActionKey(
            styleID: styleID,
            count: 1,
            lockedIDs: request.lockedIDs,
            excludedIDs: request.excludedIDs
        )
        return pendingOutfitActionIDs[key] != nil
    }

    private func rebuildRequest(
        for outfit: Outfit,
        styleID: String
    ) -> (lockedIDs: [String], excludedIDs: [String]) {
        let snapshot = cache.snapshot(for: styleID)
        let lockedIDs = snapshot.locked[outfit.id] ?? []
        let otherPieces = snapshot.outfits
            .filter { $0.id != outfit.id }
            .flatMap { $0.pieces.map(\.id) }
        let excludedIDs = outfit.pieces.map(\.id).filter { !lockedIDs.contains($0) } + otherPieces
        return (lockedIDs, excludedIDs)
    }

    private func outfitActionID(for key: OutfitActionKey) -> String {
        if let actionID = pendingOutfitActionIDs[key] { return actionID }
        let actionID = UUID().uuidString
        pendingOutfitActionIDs[key] = actionID
        return actionID
    }

    private func completeOutfitAction(_ key: OutfitActionKey) {
        pendingOutfitActionIDs.removeValue(forKey: key)
    }

    @discardableResult
    func swapOutfit(_ outfit: Outfit, item: Item, styleId: String) async -> Bool {
        let key = "outfit.\(outfit.id).swap.\(item.id)"
        return await busy.run(key) {
            let current = self.cache.snapshot(for: styleId)
            let next = try await self.api.swap(
                outfitId: outfit.id,
                itemId: item.id,
                excludeIds: Array((current.swapSeen[outfit.id] ?? []).suffix(300)),
                boardId: styleId
            )
            self.cache.update(styleId) { snapshot in
                var locks = snapshot.locked[outfit.id] ?? []
                if locks.contains(item.id) { locks.removeAll { $0 == item.id } }
                snapshot.locked[next.id] = locks
                var seen = Set<String>()
                snapshot.swapSeen[next.id] = ((snapshot.swapSeen[outfit.id] ?? []) + outfit.pieces.map(\.id))
                    .filter { seen.insert($0).inserted }
                if let index = snapshot.outfits.firstIndex(where: { $0.id == outfit.id }) {
                    snapshot.outfits[index] = next
                }
            }
        }
    }

    @discardableResult
    func rebuildOutfit(_ outfit: Outfit, styleId: String) async -> Bool {
        let key = "outfit.\(outfit.id).rebuild"
        let request = rebuildRequest(for: outfit, styleID: styleId)
        let actionKey = OutfitActionKey(
            styleID: styleId,
            count: 1,
            lockedIDs: request.lockedIDs,
            excludedIDs: request.excludedIDs
        )
        guard canBuild || pendingOutfitActionIDs[actionKey] != nil else { return false }
        let actionID = outfitActionID(for: actionKey)
        let buildID = UUID()
        outfitBuildID = buildID
        outfitLoading = true
        defer { if outfitBuildID == buildID { outfitLoading = false } }
        let completed = await busy.run(key) {
            try await self.runOutfitGeneration(styleId: styleId, busyKey: key) { generation in
                let response: OutfitsResponse
                do {
                    response = try await self.api.outfits(
                        count: 1,
                        lockedIds: request.lockedIDs,
                        excludeIds: request.excludedIDs,
                        boardId: styleId,
                        actionId: actionID
                    )
                } catch {
                    if (error as? APIError)?.terminalOutfitJobFailure == true {
                        self.completeOutfitAction(actionKey)
                    }
                    throw error
                }
                guard !Task.isCancelled,
                      self.isCurrentOutfitGeneration(styleId: styleId, generation: generation) else { return }
                self.completeOutfitAction(actionKey)
                guard let next = response.outfits.first else {
                    throw APIError(status: 409, message: "No outfit fits those locks and your budget. Unlock a piece and retry.", requestIds: [])
                }
                self.cache.update(styleId) { snapshot in
                    snapshot.locked[next.id] = request.lockedIDs
                    if let index = snapshot.outfits.firstIndex(where: { $0.id == outfit.id }) {
                        snapshot.outfits[index] = next
                    }
                }
            }
        }
        await refreshAllowances()
        return completed
    }

    func replace(_ old: Outfit, with next: Outfit, styleId: String) {
        cache.update(styleId) { snapshot in
            guard let index = snapshot.outfits.firstIndex(where: { $0.id == old.id }) else { return }
            snapshot.outfits[index] = next
        }
    }

    func setBookmark(_ outfit: Outfit, saved: Bool, styleId: String) async {
        let owner = user?.id
        let key = "bookmark.\(outfit.id)"
        await busy.run(key) {
            try await self.api.bookmark(outfit.id, board: styleId, saved: saved)
            guard owner == self.user?.id else { return }
            var updated = outfit
            updated.bookmarked = saved
            self.replace(outfit, with: updated, styleId: styleId)
            self.showToast(saved ? "Saved to Wardrobe" : "Removed from saved outfits")
        }
    }

    @discardableResult
    func verdict(_ outfit: Outfit, like: Bool, reason: String? = nil, styleId: String? = nil) async -> Bool {
        guard let styleId = styleId ?? activeBoard?.id else { return false }
        let key = "verdict.\(outfit.id)"
        guard !busy.isBusy(key) else { return false }
        lastVerdictAttempts[outfit.id] = VerdictAttempt(like: like, reason: reason, styleId: styleId)
        return await busy.run(key) {
            let result = try await self.api.verdict(
                outfitId: outfit.id,
                verdict: like ? "like" : "reject",
                reason: reason,
                boardId: styleId
            )
            var updated = result.outfit
            if updated.pieces.isEmpty || Set(updated.pieces.map(\.id)) == Set(outfit.pieces.map(\.id)) {
                updated.pieces = outfit.pieces
                updated.totalGbp = outfit.totalGbp
            }
            updated.verdict = like ? "like" : "reject"
            if !like { updated.reason = reason }
            self.replace(outfit, with: updated, styleId: styleId)
            if self.activeBoard?.id == styleId { self.refreshAfterTasteUpdate(result.taste) }
        }
    }

    @discardableResult
    func retryVerdict(_ outfit: Outfit) async -> Bool {
        guard let attempt = lastVerdictAttempts[outfit.id] else { return false }
        return await verdict(outfit, like: attempt.like, reason: attempt.reason, styleId: attempt.styleId)
    }

    func upload(_ jpeg: Data, boardId: String? = nil) async throws {
        var result = try await api.upload(jpegData: jpeg)
        if result.pending {
            if let boardId {
                await assignPhoto(result, boardId: boardId)
            } else {
                result.localPreview = jpeg
                presentedSheet = .photo(result)
            }
        } else {
            refreshAfterTasteUpdate(result.taste)
        }
    }

    @discardableResult
    func assignPhoto(_ upload: UploadResult, boardId: String?, label: String? = nil) async -> Bool {
        return await busy.run("photo.assign") {
            let result = try await self.api.assignUpload(uploadId: upload.uploadId, boardId: boardId, label: label)
            if self.activeBoard?.id != result.board.id { self.boardChanged() }
            else { await self.refreshBoards() }
            self.refreshAfterTasteUpdate(result.taste)
            self.presentedSheet = nil
        }
    }

    func correctTags(item: Item, note: String) async throws -> TagCorrectionResult {
        let result = try await api.correctTags(itemId: item.id, note: note)
        refreshAfterTasteUpdate(result.taste)
        return result
    }

    func boardChanged(refreshList: Bool = true) {
        cancelDeckFetch()
        outfitBuildID = UUID()
        for (styleId, tasks) in outfitTasks {
            for (generation, task) in tasks {
                task.cancel()
                if let key = outfitTaskBusyKeys[styleId]?[generation] { busy.cancel(key) }
            }
        }
        outfitTasks.removeAll()
        outfitTaskBusyKeys.removeAll()
        for styleId in Array(outfitGenerations.keys) {
            outfitGenerations[styleId] = UUID()
        }
        deckLoading = false
        deckError = nil
        outfitError = nil
        outfitLoading = false
        deckKey += 1
        if selectedTab == .swipe, let styleId = activeBoard?.id { startDeckFetch(for: styleId) }
        let target = activeBoard?.id
        refreshingTaste = true
        Task {
            if refreshList { _ = await refreshBoards() }
            guard refreshList || activeBoard?.id == target else { return }
            _ = await refreshTaste()
        }
    }

    func sceneBecameActive() async {
        guard authPhase == .signedIn else { return }
        if let styleId = activeBoard?.id { startDeckFetch(for: styleId) }
    }

    func flushCache() async {
        await cache.flush()
    }

    func currentBaseURLText() -> String {
        AppConfig.baseURL.absoluteString
    }

    private func configureAPI() {
        api = APIClient(baseURL: AppConfig.baseURL, tokenStore: tokenStore)
        installUnauthorizedHandler()
    }

    private func syncBriefWithActiveBoard() {
        if let board = activeBoard {
            briefMode = .edit
            currentBrief = board.brief.merged()
        } else {
            briefMode = .new
            currentBrief = newBrief
        }
    }

    private func saveSessionSnapshot() {
        guard let user else { return }
        cache.saveSession(
            SessionSnapshot(
                userId: user.id,
                user: user,
                boards: boards,
                taste: taste,
                lastTab: selectedTab
            )
        )
    }

    private func resetPerUserState() {
        for tasks in pendingSwipes.values { for task in tasks.values { task.cancel() } }
        pendingSwipes.removeAll()
        pendingOutfitActionIDs.removeAll()
        stockWarnings.removeAll()
        boardsRefreshID = UUID()
        tasteRefreshID = UUID()
        refreshingTaste = false
        failedStyle = nil
        cancelDeckFetch()
        allowances = nil
        user = nil
        fitProfile = nil
        loginEnabled = false
        boards = []
        taste = nil
        picking = true
        selectedTab = .brief
        briefMode = .new
        currentBrief = .default
        currentBrief.text = ""
        deckLoading = false
        deckError = nil
        outfitLoading = false
        outfitError = nil
        toast = nil
        presentedSheet = nil
        outfitBuildID = UUID()
        deckKey += 1
    }

    private func installUnauthorizedHandler() {
        api.onUnauthorized = { [weak self] in
            Task { @MainActor in
                guard let self else { return }
                await self.cache.flush()
                self.cache.clear()
                self.resetPerUserState()
                self.authPhase = .signedOut(nil)
            }
        }
    }

    private func cancelDeckFetch() {
        deckLoadID = UUID()
        deckRequest?.task.cancel()
        deckRequest = nil
        deckLoading = false
    }
}
