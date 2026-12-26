import SwiftUI

struct RootTabs: View {
    @Environment(AppState.self) private var state

    @State private var keyboardVisible = false

    private var chromeBackground: Color { QuenyaTheme.webPhone }
    private var showsCustomBar: Bool { !keyboardVisible }

    private var selection: Binding<AppTab> {
        Binding(
            get: { state.selectedTab },
            set: { state.setTab($0) }
        )
    }

    var body: some View {
        Group {
            switch state.authPhase {
            case .loading:
                VStack(spacing: 12) {
                    ProgressView().tint(QuenyaTheme.sage)
                    Text("Checking invite…").foregroundStyle(QuenyaTheme.muted)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(QuenyaTheme.cream.ignoresSafeArea())
            case .signedOut:
                InviteView()
            case .failed(let message):
                VStack(alignment: .leading, spacing: 16) {
                    H3(text: "Couldn't reach Quenya.")
                    ErrorPanel(message: message) { Task { await state.retryLaunch() } }
                    if state.isDebug { DebugSettingsView() }
                }
                .padding(24)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                .background(QuenyaTheme.cream.ignoresSafeArea())
            case .signedIn:
                signedInContent
                    .disabled(state.switchingStyle != nil)
                    .overlay {
                        if let target = state.switchingStyle,
                           state.selectedTab == .taste || state.selectedTab == .outfits {
                            StyleSwitchStatus(name: target.label)
                        }
                    }
                    .alert("Couldn’t switch styles", isPresented: Binding(
                        get: { state.failedStyle != nil && (state.selectedTab == .taste || state.selectedTab == .outfits) },
                        set: { if !$0 { state.failedStyle = nil } }
                    ), presenting: state.failedStyle) { board in
                        Button("Retry") { Task { _ = await state.activateFromStrip(board) } }
                        Button("Cancel", role: .cancel) {}
                    } message: { board in
                        Text(state.busy.error("style.activate.\(board.id)") ?? "Please try again.")
                    }
            }
        }
        .background(chromeBackground.ignoresSafeArea())
        .preferredColorScheme(.light)
        .sheet(item: Binding(
            get: { state.presentedSheet },
            set: { state.presentedSheet = $0 }
        )) { sheet in
            switch sheet {
            case .item(let item):
                ItemDetailSheet(item: item)
            case .reject(let outfit, let boardId):
                RejectSheet(boardId: boardId, outfit: outfit)
            case .photo(let upload):
                PhotoRouteSheet(upload: upload)
            }
        }
    }

    private var signedInContent: some View {
        VStack(spacing: 0) {
            if state.selectedTab == .brief || state.selectedTab == .find {
                BoardStrip()
                    .background(chromeBackground)
            }

            TabView(selection: selection) {
                BriefView().tag(AppTab.brief)
                    .toolbar(.hidden, for: .tabBar)
                swipeContent.tag(AppTab.swipe)
                    .toolbar(.hidden, for: .tabBar)
                OutfitsView().tag(AppTab.outfits)
                    .toolbar(.hidden, for: .tabBar)
                FindView().tag(AppTab.find)
                    .toolbar(.hidden, for: .tabBar)
                TasteView().tag(AppTab.taste)
                    .toolbar(.hidden, for: .tabBar)
            }
            .overlay(alignment: .bottom) {
                if let toast = state.toast {
                    ToastView(toast: toast) {
                        state.toast = nil
                        state.setTab(.taste)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.bottom, 12)
                }
            }

            if showsCustomBar {
                CustomTabBar(selection: state.selectedTab) { state.setTab($0) }
            }
        }
        .background(chromeBackground)
        // Keep the next cards ready even when another tab is visible.
        .task(id: [state.user?.id, state.activeBoard?.id] + state.deck.prefix(8).map(\.imagePath)) {
            await state.preloadSwipeImages()
        }
        .task(id: state.user?.id) { await state.refreshAllowances() }
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.didBecomeActiveNotification)) { _ in
            Task { await state.refreshAllowances() }
        }
        .task(id: state.allowances?.swipes.resetsAt) {
            guard let reset = state.allowances?.swipes.date else { return }
            try? await Task.sleep(for: .seconds(max(1, reset.timeIntervalSinceNow + 1)))
            if !Task.isCancelled { await state.refreshAllowances() }
        }
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillShowNotification)) { _ in
            keyboardVisible = true
        }
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillHideNotification)) { _ in
            keyboardVisible = false
        }
    }

    @ViewBuilder
    private var swipeContent: some View {
        if state.picking {
            StylePickerView()
        } else if state.hasProfile || state.activeBoard != nil {
            DeckView()
                .id(state.deckKey)
        } else {
            VStack(alignment: .leading, spacing: 14) {
                H3(text: "Start with a brief.")
                Text("Say what you're after first. Swipes and outfits come from it.")
                    .foregroundStyle(QuenyaTheme.muted)
                PillButton(title: "Write a brief", primary: true) { state.setTab(.brief) }
            }
            .padding(22)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .background(QuenyaTheme.cream)
        }
    }
}

private struct StyleSwitchStatus: View {
    let name: String
    @State private var visible = false

    var body: some View {
        ZStack {
            QuenyaTheme.webPhone.opacity(0.92).ignoresSafeArea()
            VStack(spacing: 14) {
                ProgressView().tint(QuenyaTheme.webText)
                Text("Switching to \(name)")
                    .font(.custom("Baskerville", size: 23, relativeTo: .title3))
                    .multilineTextAlignment(.center)
            }
            .padding(24)
            .accessibilityElement(children: .combine)
        }
        .opacity(visible ? 1 : 0)
        .task {
            // Avoid a flash on fast connections.
            do { try await Task.sleep(for: .milliseconds(160)) } catch { return }
            withAnimation(.easeOut(duration: 0.14)) { visible = true }
        }
    }
}
