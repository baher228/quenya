import SwiftUI

@main
struct QuenyaApp: App {
    @State private var appState = initialState()

    @MainActor
    private static func initialState() -> AppState {
        #if DEBUG && targetEnvironment(simulator)
        if AppConfig.isDemo {
            let store = InMemoryTokenStore()
            let client = APIClient(baseURL: URL(string: "http://127.0.0.1:8765")!, tokenStore: store)
            let directory = FileManager.default.temporaryDirectory.appendingPathComponent("QuenyaDemo")
            return AppState(tokenStore: store, apiClient: client, cache: StyleCache(directory: directory))
        }
        #endif
        return AppState()
    }

    @State private var completedInitialLaunch = false
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            RootTabs()
                .environment(appState)
                .tint(QuenyaTheme.action)
                .task {
                    #if DEBUG && targetEnvironment(simulator)
                    if AppConfig.isDemo {
                        if UserDefaults.standard.string(forKey: "QuenyaScreen") == "welcome" {
                            appState.authPhase = .signedOut(nil)
                            return
                        }
                        await appState.redeemInvite("demo")
                        await openDemoScreen(UserDefaults.standard.string(forKey: "QuenyaScreen") ?? "brief")
                    } else {
                        await appState.launch()
                    }
                    #else
                    await appState.launch()
                    #endif
                    completedInitialLaunch = true
                }
                .onChange(of: scenePhase) { _, phase in
                    switch phase {
                    case .active:
                        guard completedInitialLaunch else { return }
                        Task { await appState.sceneBecameActive() }
                    case .background:
                        Task { await appState.flushCache() }
                    default:
                        break
                    }
                }
                .onOpenURL { url in
                    #if DEBUG && targetEnvironment(simulator)
                    if AppConfig.isDemo { return }
                    #endif
                    guard url.host != "auth", ["quenya", "https"].contains(url.scheme?.lowercased() ?? "") else { return }
                    Task { await appState.redeemInvite(url.absoluteString) }
                }
        }
    }

    #if DEBUG && targetEnvironment(simulator)
    private func openDemoScreen(_ screen: String) async {
        guard appState.authPhase == .signedIn else { return }
        switch screen {
        case "profile", "fit", "theme":
            appState.setTab(.wardrobe)
            appState.presentedSheet = .profile
        case "photo":
            appState.setTab(.wardrobe)
            if let upload = try? await appState.api.upload(jpegData: Data()) {
                appState.presentedSheet = .photo(upload)
            }
        case "owned", "saved-outfits":
            appState.setTab(.wardrobe)
        case "empty":
            appState.outfits = []
            appState.setTab(.outfits)
        case "first-swipe", "first-outfit", "first-taste":
            appState.boards = []
            appState.taste = nil
            appState.setTab(screen == "first-taste" ? .taste : (screen == "first-swipe" ? .swipe : .outfits))
        case "registration":
            appState.boards = []
            appState.taste = nil
            appState.fitProfile = FitProfile(details: FitDetails(), photos: [], connected: false, profileSaved: false)
            appState.setTab(.brief)
        case "first-brief", "typing":
            appState.boards = []
            appState.taste = nil
            appState.setTab(.brief)
        case "new":
            appState.startNewStyle()
        case "picker":
            appState.setTab(.swipe)
            appState.picking = true
        case "swipe", "item", "keep":
            appState.picking = false
            appState.setTab(.swipe)
            await appState.ensureDeck()
            if screen == "item", let item = appState.deck.first {
                appState.presentedSheet = .item(item)
            }
        case "assembly", "assembly-result":
            appState.setTab(.outfits)
            appState.outfitLoading = true
            if screen == "assembly-result" {
                // Give the simulator fixture time to demonstrate several changes.
                try? await Task.sleep(for: .seconds(10))
                guard !Task.isCancelled, appState.outfitLoading else { return }
                await appState.buildOutfits()
                appState.outfitLoading = false
            }
        case "outfits", "notes", "reject", "history", "orders", "checkout":
            await appState.buildOutfits()
            if screen == "reject", let outfit = appState.outfits.first, let board = appState.activeBoard {
                appState.presentedSheet = .reject(outfit, boardId: board.id)
            }
        default:
            appState.setTab(AppTab(rawValue: screen) ?? .brief)
        }
    }
    #endif
}
