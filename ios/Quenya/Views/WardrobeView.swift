import SwiftUI

struct WardrobeView: View {
    @Environment(AppState.self) private var state
    @State private var section = WardrobeSection.saved
    @Environment(\.accessibilityReduceMotion) private var reduce

    var body: some View {
        VStack(spacing: 14) {
            HStack {
                Text("Wardrobe").font(.custom("Baskerville", size: 42, relativeTo: .largeTitle))
                    .accessibilityAddTraits(.isHeader).minimumScaleFactor(0.65).lineLimit(1)
                Spacer()
                ProfileButton()
            }
            Picker("Collection", selection: $section) {
                ForEach(WardrobeSection.allCases, id: \.self) { tab in
                    Text(tab.rawValue.capitalized).tag(tab)
                }
            }.pickerStyle(.segmented)
            TabView(selection: $section) {
                ForEach(WardrobeSection.allCases, id: \.self) { page in
                    WardrobeCollection(section: page, selection: $section)
                        .tag(page)
                }
            }
            .tabViewStyle(.page(indexDisplayMode: .never))
            .animation(reduce ? nil : .easeInOut(duration: 0.24), value: section)
        }
        #if DEBUG && targetEnvironment(simulator)
        .onAppear {
            guard AppConfig.isDemo else { return }
            switch UserDefaults.standard.string(forKey: "QuenyaScreen") {
            case "owned": section = .owned
            case "saved-outfits": section = .outfits
            default: break
            }
        }
        #endif
        .padding(.horizontal, 20).padding(.top, 10)
        .background(QuenyaTheme.canvas)
    }
}

private struct WardrobeCollection: View {
    @Environment(AppState.self) private var state
    @Environment(\.dynamicTypeSize) private var typeSize
    let section: WardrobeSection
    @Binding var selection: WardrobeSection
    @State private var items: [Item] = []
    @State private var looks: [Outfit] = []
    @State private var owned: Set<String> = []
    @State private var offset: Int? = 0
    @State private var request = UUID()
    @State private var loading = true
    @State private var error: String?
    @State private var editing: Item?
    @State private var changing = false
    @State private var changeError: String?

    private var unavailableOwnedIDs: [String] {
        guard section == .owned else { return [] }
        let visibleIDs = Set(items.map(\.id))
        return owned.filter { !visibleIDs.contains($0) }.sorted()
    }

    var body: some View {
        ScrollView {
            LazyVStack(spacing: 16) {
                if section == .outfits {
                    if !looks.isEmpty {
                        Text("Saved outfits · Find every generated look in Outfit history.")
                            .font(.subheadline).foregroundStyle(QuenyaTheme.softInk)
                    }
                    ForEach(looks) { look in
                        VStack(alignment: .leading, spacing: 10) {
                            Text(look.title).font(.custom("Baskerville", size: 25, relativeTo: .title2))
                            Text("\(look.pieces.count) \(look.pieces.count == 1 ? "piece" : "pieces") · \(gbp(look.totalGbp)) when saved")
                                .font(.subheadline).foregroundStyle(QuenyaTheme.muted)
                            HStack(spacing: 6) {
                                ForEach(look.pieces) { item in
                                    Button { state.presentedSheet = .item(item) } label: {
                                        GarmentImage(item: item, pixelBucket: 400)
                                            .frame(maxWidth: .infinity)
                                    }.accessibilityLabel(item.title)
                                }
                            }.frame(height: 105)
                            Divider()
                        }
                    }
                } else if !items.isEmpty || !unavailableOwnedIDs.isEmpty {
                    HStack {
                        Text(section == .owned ? "Pieces you own" : "Saved across styles")
                        Spacer()
                        if section == .saved && !owned.isEmpty {
                            Label("Owned", systemImage: "checkmark.circle.fill")
                        }
                    }
                    .font(.subheadline).foregroundStyle(QuenyaTheme.muted)
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 12),
                                             count: typeSize.isAccessibilitySize ? 2 : 3), spacing: 14) {
                        ForEach(items) { item in
                            Button { editing = item } label: {
                                RoundedRectangle(cornerRadius: 15).fill(QuenyaTheme.inset)
                                    .aspectRatio(0.81, contentMode: .fit)
                                    .overlay { GarmentImage(item: item, pixelBucket: 400).padding(9) }
                                    .overlay(alignment: .topTrailing) {
                                        if section == .saved && owned.contains(item.id) {
                                            Image(systemName: "checkmark.circle.fill")
                                                .foregroundStyle(QuenyaTheme.ink, QuenyaTheme.canvas).padding(5)
                                        }
                                    }
                            }
                            .buttonStyle(.plain)
                            .accessibilityLabel(item.title)
                            .accessibilityValue(owned.contains(item.id) ? "Owned" : "Saved")
                        }
                        if section == .owned {
                            ForEach(unavailableOwnedIDs.indices, id: \.self) { index in
                                let itemID = unavailableOwnedIDs[index]
                                VStack(alignment: .leading, spacing: 8) {
                                    Image(systemName: "shippingbox")
                                        .font(.title2)
                                        .foregroundStyle(QuenyaTheme.muted)
                                    Text("Listing no longer available")
                                        .font(.subheadline)
                                        .foregroundStyle(QuenyaTheme.muted)
                                    Text("Owned piece \(index + 1)")
                                        .font(.caption)
                                        .foregroundStyle(QuenyaTheme.muted)
                                    Button("Remove from Owned") {
                                        Task { await removeUnavailableOwned(itemID) }
                                    }
                                    .font(.footnote)
                                    .disabled(changing)
                                }
                                .frame(maxWidth: .infinity, minHeight: 120, alignment: .leading)
                                .padding(12)
                                .background(QuenyaTheme.inset, in: RoundedRectangle(cornerRadius: 15))
                                .accessibilityElement(children: .contain)
                                .accessibilityLabel("Unavailable owned piece \(index + 1)")
                            }
                        }
                    }
                }
                if loading {
                    ProgressView("Loading wardrobe").padding()
                } else if let error {
                    ErrorPanel(message: error) { Task { await fetch(reset: offset == 0) } }
                } else if items.isEmpty && looks.isEmpty && unavailableOwnedIDs.isEmpty {
                    empty
                } else if offset != nil {
                    Button("Show more") { Task { await fetch(reset: false) } }.frame(minHeight: 44)
                }
            }.padding(.vertical, 8)
        }
        .refreshable { await fetch(reset: true) }
        .task(id: selection) {
            guard selection == section else { return }
            await fetch(reset: true)
        }
        .sheet(item: $editing, onDismiss: { changeError = nil }) { item in
            VStack(spacing: 14) {
                ItemDetailSheet(item: item)
                if let changeError { Text(changeError).font(.footnote) }
                if section == .saved {
                    Button("Remove from Saved") {
                        Task {
                            guard !changing else { return }
                            changing = true
                            defer { changing = false }
                            do {
                                try await state.api.changeSavedPiece(item)
                                editing = nil
                                items.removeAll { $0.id == item.id }
                                if let offset { self.offset = max(0, offset - 1) }
                                state.showToast("Removed from Saved")
                            } catch { changeError = error.localizedDescription }
                        }
                    }.disabled(changing).frame(minHeight: 44)
                }
                PillButton(title: owned.contains(item.id) ? "Remove from Owned" : "I own this",
                           primary: true, busy: changing, fullWidth: true) {
                    Task { await toggleOwned(item) }
                }.padding(.horizontal, 20).padding(.bottom, 12)
            }
            .interactiveDismissDisabled(changing)
            .quenyaSheet()
        }
    }

    private var empty: some View {
        Group {
            if state.activeBoard == nil && section != .owned {
                FirstStylePrompt(message: "Your style guides the pieces and outfits you can save here.")
            } else {
                VStack(alignment: .leading, spacing: 14) {
                    switch section {
                    case .saved:
                        H3(text: "No saved pieces yet")
                        Text("Swipe right on a piece to save it here.")
                        PillButton(title: "Browse pieces", primary: true, fullWidth: true) { state.setTab(.swipe) }
                    case .owned:
                        H3(text: "Your own pieces")
                        Text("Open a saved piece and choose “I own this” to add it here.")
                        PillButton(title: "View saved pieces", primary: true, fullWidth: true) { selection = .saved }
                    case .outfits:
                        H3(text: "No saved outfits yet")
                        Text("Tap the bookmark on an outfit to save the whole look here.")
                        PillButton(title: "Go to Outfits", primary: true, fullWidth: true) { state.setTab(.outfits) }
                    }
                }
                .foregroundStyle(QuenyaTheme.muted)
                .padding(18)
                .background(QuenyaTheme.card, in: RoundedRectangle(cornerRadius: 20))
            }
        }
    }

    private func fetch(reset: Bool) async {
        let key = UUID()
        request = key
        let owner = state.user?.id
        let target = section
        if reset { offset = 0 }
        guard let pageOffset = offset else { return }
        loading = true
        error = nil
        defer { if request == key { loading = false } }
        do {
            if target == .saved, let board = state.activeBoard { await state.finishSwipes(board.id) }
            try Task.checkCancellation()
            guard state.user?.id == owner else { return }
            let page = try await state.api.wardrobe(target, offset: pageOffset)
            guard request == key, target == section, state.user?.id == owner else { return }
            if reset {
                items = []
                looks = []
                owned = []
            }
            let seen = Set(items.map(\.id))
            let previous = Set(looks.map(\.id))
            items += page.items.filter { !seen.contains($0.id) }
            looks += page.outfits.filter { !previous.contains($0.id) }
            owned.formUnion(page.ownedIds)
            offset = page.nextOffset
        } catch {
            if request == key && !Task.isCancelled { self.error = error.localizedDescription }
        }
    }

    private func toggleOwned(_ item: Item) async {
        guard !changing else { return }
        changing = true
        defer { changing = false }
        let adding = !owned.contains(item.id)
        do {
            try await state.api.setOwned(item, owned: adding)
            editing = nil
            state.showToast(adding ? "Added to Owned" : "Removed from Owned")
            if adding { owned.insert(item.id) }
            else {
                owned.remove(item.id)
                if section == .owned {
                    items.removeAll { $0.id == item.id }
                    if let offset { self.offset = max(0, offset - 1) }
                }
            }
        } catch { changeError = error.localizedDescription }
    }

    private func removeUnavailableOwned(_ itemID: String) async {
        guard !changing else { return }
        changing = true
        defer { changing = false }
        do {
            try await state.api.setOwned(itemId: itemID, owned: false)
            owned.remove(itemID)
            if let offset { self.offset = max(0, offset - 1) }
        } catch { changeError = error.localizedDescription }
    }
}
