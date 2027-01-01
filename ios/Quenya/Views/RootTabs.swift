import SwiftUI

struct RootTabs: View {
    @Environment(AppState.self) private var state

    private var chromeBackground: Color { QuenyaTheme.canvas }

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
                    ProgressView().tint(QuenyaTheme.action)
                    Text("Checking your session…").foregroundStyle(QuenyaTheme.muted)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(QuenyaTheme.canvas.ignoresSafeArea())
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
                .background(QuenyaTheme.canvas.ignoresSafeArea())
            case .signedIn:
                Group {
                    if state.needsProfileSetup {
                        if let profile = state.fitProfile {
                            ProfileSetupView(draft: profile.details)
                        } else if let error = state.busy.error("fit." + (state.user?.id ?? "")) {
                            ErrorPanel(message: error) { Task { await state.refreshFit() } }
                                .padding(24)
                        } else {
                            ProgressView("Checking your profile…")
                        }
                    } else {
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
                .id(state.user?.id)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .task {
                    #if DEBUG && targetEnvironment(simulator)
                    if AppConfig.isDemo && UserDefaults.standard.string(forKey: "QuenyaScreen") == "registration" { return }
                    #endif
                    await state.refreshFit()
                }
                .task {
                    let owner = state.user?.id
                    let options = try? await state.api.signInOptions()
                    if !Task.isCancelled, state.user?.id == owner { state.loginEnabled = options?.clientId != nil }
                }
            }
        }
        .background(chromeBackground.ignoresSafeArea())
        .preferredColorScheme(QuenyaTheme.colorScheme)
        .sheet(item: Binding(
            get: { state.presentedSheet },
            set: { state.presentedSheet = $0 }
        )) { sheet in
            switch sheet {
            case .profile:
                NavigationStack {
                    ProfileView().id(state.user?.id)
                        .navigationBarTitleDisplayMode(.inline)
                        .toolbar {
                            ToolbarItem(placement: .cancellationAction) {
                                Button("Close", systemImage: "xmark") { state.presentedSheet = nil }
                            }
                        }
                }.quenyaSheet()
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
        TabView(selection: selection) {
            BriefView()
                .id(state.briefMode == .edit ? state.activeBoard?.id : nil)
                .destination(.brief)
            swipeContent.destination(.swipe)
            OutfitsView().destination(.outfits)
            WardrobeView().id(state.user?.id).destination(.wardrobe)
            TasteView().destination(.taste)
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
    }

    @ViewBuilder
    private var swipeContent: some View {
        if state.picking {
            StylePickerView()
        } else if state.hasProfile || state.activeBoard != nil {
            DeckView()
                .id(state.deckKey)
        } else {
            ScrollView {
                VStack(spacing: 16) {
                    HStack { H1(text: "Swipe"); Spacer(); ProfileButton() }
                    Button {
                        if state.currentBrief.text.isEmpty {
                            state.currentBrief.text = "Brown work jacket, soft trousers, graphic tee and trail trainers"
                        }
                        state.setTab(.brief)
                    } label: {
                        VStack {
                            SampleLook().frame(height: 240)
                            Text(state.currentBrief.text.isEmpty ? "Use this as my starting point" : "Continue my brief")
                                .font(.subheadline.weight(.medium)).frame(minHeight: 44)
                        }
                    }.buttonStyle(.plain)
                    FirstStylePrompt(message: "Describe what you like to see pieces picked for you.")
                }
                .padding(18)
            }
            .background(QuenyaTheme.canvas)
        }
    }
}

struct FirstStylePrompt: View {
    @Environment(AppState.self) private var state
    let message: String

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            H3(text: "Start with a style")
            Text(message).foregroundStyle(QuenyaTheme.muted)
            PillButton(title: "Write a brief", primary: true, fullWidth: true) { state.setTab(.brief) }
        }
        .padding(18)
        .background(QuenyaTheme.card, in: RoundedRectangle(cornerRadius: 20))
    }
}

private struct StyleSwitchStatus: View {
    let name: String
    @State private var visible = false

    var body: some View {
        ZStack {
            QuenyaTheme.canvas.opacity(0.92).ignoresSafeArea()
            VStack(spacing: 14) {
                ProgressView().tint(QuenyaTheme.ink)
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
