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
                .tint(QuenyaTheme.webText)
                .task {
                    #if DEBUG && targetEnvironment(simulator)
                    if AppConfig.isDemo {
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
                    guard completedInitialLaunch else { return }
                    switch phase {
                    case .active:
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
                    guard ["quenya", "https"].contains(url.scheme?.lowercased() ?? "") else { return }
                    Task { await appState.redeemInvite(url.absoluteString) }
                }
        }
    }

    #if DEBUG && targetEnvironment(simulator)
    private func openDemoScreen(_ screen: String) async {
        guard appState.authPhase == .signedIn else { return }
        // The invite can finish fetching taste before the active board is known.
        if !appState.hasProfile { _ = await appState.refreshTaste() }
        switch screen {
        case "photo":
            appState.setTab(.find)
            if let upload = try? await appState.api.upload(jpegData: Data()) {
                appState.presentedSheet = .photo(upload)
            }
        case "new":
            appState.startNewStyle()
        case "picker":
            appState.picking = true
            appState.setTab(.swipe)
        case "swipe", "item":
            appState.picking = false
            appState.setTab(.swipe)
            await appState.ensureDeck()
            if screen == "item", let item = appState.deck.first {
                appState.presentedSheet = .item(item)
            }
        case "outfits", "reject":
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
