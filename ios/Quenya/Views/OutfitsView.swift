import SwiftUI

struct OutfitsView: View {
    @Environment(AppState.self) private var state
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var preparingPhotos = false
    @State private var selectedItem: Item?
    @State private var checkoutSelection: CheckoutSelection?
    @State private var tapCount = 0
    @State private var showingHistory = false
    @State private var showingOrders = false
    @Environment(\.scenePhase) private var scenePhase

    private var showingAssembly: Bool {
        state.outfitLoading || (preparingPhotos && state.outfitError == nil && !state.outfits.isEmpty)
    }

    var body: some View {
        VStack(spacing: 0) {
            if state.outfits.isEmpty && !showingAssembly {
                HStack {
                    sectionTitle
                    Spacer()
                    if state.activeBoard != nil { historyButton }
                    ordersButton
                    ProfileButton()
                }
                .padding(.horizontal, 18)
                .padding(.vertical, 8)
                Divider()
            }
            outfitList
        }
        .safeAreaPadding(.top, 8)
        .background(QuenyaTheme.webPhone)
        .overlay {
            GeometryReader { geometry in
                let inset = geometry.safeAreaInsets.top
                QuenyaTheme.webPhone
                    .frame(height: inset)
                    .offset(y: -inset)
            }
            .allowsHitTesting(false)
            .accessibilityHidden(true)
        }
    }

    private var sectionTitle: some View {
        Text("Outfits")
            .font(.custom("Baskerville", size: 42, relativeTo: .largeTitle))
            .accessibilityAddTraits(.isHeader)
    }

    @ViewBuilder private var allowanceLabel: some View {
        if let q = state.allowances?.outfits, q.remaining > 0 {
            Text("\(q.remaining) of \(q.limit) outfits left this week")
                .font(.footnote.monospacedDigit()).foregroundStyle(QuenyaTheme.webMuted)
        }
    }

    private var historyButton: some View {
        Button { showingHistory = true } label: {
            Image(systemName: "clock.arrow.circlepath").frame(width: 44, height: 44)
        }
        .accessibilityLabel("Outfit history")
        .disabled(state.outfitLoading)
    }

    private var ordersButton: some View {
        Button { showingOrders = true } label: {
            Image(systemName: "shippingbox").frame(width: 44, height: 44)
        }
        .accessibilityLabel("Test orders")
    }

    private var outfitList: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                if state.canRetryBuild {
                    ErrorPanel(
                        message: state.outfitError ?? "Check the pending outfit request again."
                    ) { Task { await state.buildOutfits() } }
                } else if !state.canBuild, let quota = state.allowances?.outfits {
                    Text("New outfits on \(quota.resetLabel). Your saved outfits and swaps are still available.")
                        .font(.subheadline).foregroundStyle(QuenyaTheme.webMuted)
                } else if let error = state.outfitError {
                    ErrorPanel(message: error) { Task { await state.buildOutfits() } }
                } else if state.outfits.isEmpty {
                    if let board = state.activeBoard {
                        VStack(alignment: .leading, spacing: 14) {
                            H3(text: board.label)
                            Text("Build an outfit from your brief. Keep pieces in Swipe to guide the selection.")
                                .font(.body).foregroundStyle(QuenyaTheme.webMuted)
                            allowanceLabel
                            PillButton(title: state.buildTitle, primary: true, fullWidth: true) {
                                Task { await state.buildOutfits() }
                            }
                            Button("Browse pieces") { state.setTab(.swipe) }
                                .frame(maxWidth: .infinity, minHeight: 44)
                        }
                        .padding(18)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(QuenyaTheme.webSurface, in: RoundedRectangle(cornerRadius: 20))
                    } else {
                        FirstStylePrompt(message: "Tell us what you like and how much you want to spend.")
                    }
                }

                if !state.outfitLoading, let outfit = state.outfits.first {
                    outfitCard(outfit)
                        .id(outfit.id)
                        .onPreferenceChange(ResolvedGarments.self) { resolved in
                            guard preparingPhotos, !state.outfitLoading,
                                  outfit.pieces.allSatisfy({ resolved.contains($0.id) }) else { return }
                            preparingPhotos = false
                        }
                }
            }
            .quenyaPage()
            .padding(.horizontal, 12)
            .padding(.top, 8)
            .padding(.bottom, 24)
        }
        .opacity(showingAssembly ? 0 : 1)
        .allowsHitTesting(!showingAssembly)
        .accessibilityHidden(showingAssembly)
        .overlay {
            if showingAssembly {
                ScrollView {
                    ZStack {
                        Color.clear.containerRelativeFrame(.vertical)
                        OutfitAssembly().padding(.horizontal, 18)
                    }
                }
                .transition(.asymmetric(insertion: .identity,
                    removal: .scale(scale: 0.94).combined(with: .opacity)))
            }
        }
        .animation(reduceMotion || showingAssembly || state.outfitError != nil
                   ? nil : .easeOut(duration: 0.28), value: showingAssembly)
        .background(QuenyaTheme.webPhone)
        .onChange(of: state.outfitLoading, initial: true) { _, loading in
            if loading { preparingPhotos = true }
        }
        .onChange(of: state.activeBoard?.id) { _, _ in preparingPhotos = state.outfitLoading }
        .task(id: state.outfitLoading) {
            guard !state.outfitLoading, preparingPhotos else { return }
            // A slow retailer must never block access to the outfit or its controls.
            if showingAssembly { try? await Task.sleep(for: .seconds(2)) }
            if !Task.isCancelled { preparingPhotos = false }
        }
        .task(id: state.activeBoard?.id) { await state.refreshSavedOutfits() }
        .refreshable {
            await state.refreshAllowances()
            await state.refreshSavedOutfits()
        }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active, state.selectedTab == .outfits { Task { await state.refreshSavedOutfits() } }
        }
        #if DEBUG && targetEnvironment(simulator)
        .task(id: state.outfits.first?.id) {
            guard AppConfig.isDemo, let outfit = state.outfits.first, let board = state.activeBoard else { return }
            switch UserDefaults.standard.string(forKey: "QuenyaScreen") {
            case "history": showingHistory = true
            case "orders": showingOrders = true
            case "checkout": checkoutSelection = CheckoutSelection(outfit: outfit, boardId: board.id)
            default: break
            }
        }
        #endif
        .sheet(isPresented: $showingHistory) {
            if let board = state.activeBoard {
                OutfitHistory(boardId: board.id).id(board.id)
            }
        }
        .sheet(isPresented: $showingOrders) { OrderHistoryView() }
        .sheet(item: $selectedItem) { ItemDetailSheet(item: $0) }
        .sheet(item: $checkoutSelection) { selection in
            CheckoutSheetView(outfit: selection.outfit, boardId: selection.boardId)
        }
    }

    @ViewBuilder
    private func outfitCard(_ outfit: Outfit) -> some View {
        let keep = state.locked[outfit.id] ?? []
        let busy = outfitActionBusy(outfit)
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .top, spacing: 0) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(outfit.title)
                        .font(.custom("Baskerville", size: 30, relativeTo: .title))
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                    HStack(spacing: 5) {
                        Text(outfit.pieces.count == 1 ? "1 item ·" : "\(outfit.pieces.count) items ·")
                        Text(gbp(outfit.totalGbp)).bold()
                    }.font(.subheadline)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                Button {
                    guard let board = state.activeBoard else { return }
                    Task { await state.verdict(outfit, like: true, styleId: board.id) }
                } label: {
                    Image(systemName: outfit.verdict == "like" ? "bookmark.fill" : "bookmark")
                        .frame(width: 44, height: 44)
                }
                .accessibilityLabel(outfit.verdict == "like" ? "Saved outfit" : "Save outfit")
                .disabled(busy || outfit.verdict == "like")
                ShareLink(item: shareText(outfit)) {
                    Image(systemName: "square.and.arrow.up").frame(width: 44, height: 44)
                }.accessibilityLabel("Share outfit")
                ProfileButton()
            }
            .foregroundStyle(QuenyaTheme.ink)
            OutfitLayout(outfit: outfit, locked: keep, open: { selectedItem = $0 }) { item in
                guard let board = state.activeBoard else { return }
                Task { await state.swapOutfit(outfit, item: item, styleId: board.id) }
            }
            .id(outfit.pieces.map(\.id))
            .disabled(busy)
            .opacity(busy ? 0.6 : 1)
            Button {
                guard let boardId = state.activeBoard?.id else { return }
                checkoutSelection = CheckoutSelection(outfit: outfit, boardId: boardId)
            } label: {
                HStack {
                    Text("Review test order · \(gbp(outfit.totalGbp))")
                    Image(systemName: "arrow.right").accessibilityHidden(true)
                }
                .font(.headline)
                .padding(.horizontal, 20)
                .padding(.vertical, 6)
                .foregroundStyle(QuenyaTheme.webPhone)
                .frame(maxWidth: .infinity, minHeight: 48)
                .background(QuenyaTheme.ink, in: Capsule())
            }
            .buttonStyle(.plain)
            .accessibilityHint("Review a simulated order")
            .disabled(busy || state.stockWarnings[outfit.id] != nil)
            .opacity(state.stockWarnings[outfit.id] == nil ? 1 : 0.45)
            allowanceLabel
            HStack {
                Button {
                    Task { await state.buildOutfits() }
                } label: {
                    Label(state.allowances?.outfits.remaining == 1 ? state.buildTitle : "New outfit", systemImage: "plus").font(.subheadline.weight(.medium))
                        .padding(.horizontal, 16).frame(minHeight: 44)
                        .overlay(Capsule().stroke(QuenyaTheme.webLine2))
                }
                .disabled(busy || (!state.canBuild && !state.canRetryRebuild(outfit)))
                Spacer()
                historyButton.disabled(busy)
                Menu {
                    pieceMenu("Lock", outfit: outfit, locked: keep)
                    pieceMenu("Swap", outfit: outfit, locked: keep)
                    Button("Test orders") { showingOrders = true }
                    ForEach(state.boards) { board in
                        Button(board.label) { Task { _ = await state.activateFromStrip(board) } }
                    }
                    if state.canCreateStyle { Button("New style") { state.startNewStyle() } }
                } label: {
                    Image(systemName: "ellipsis").frame(width: 44, height: 44)
                }
                .accessibilityLabel("Lock, swap, test orders and styles")
            }
            if let warning = state.stockWarnings[outfit.id] {
                ErrorPanel(message: warning, retry: { Task { await state.refreshSavedOutfits() } })
                ForEach(outfit.pieces.filter { keep.contains($0.id) }) { item in
                    Button("Unlock and replace \(item.title)") {
                        guard let boardId = state.activeBoard?.id else { return }
                        Task {
                            if await state.swapOutfit(outfit, item: item, styleId: boardId) {
                                await state.refreshSavedOutfits()
                            }
                        }
                    }.frame(minHeight: 44)
                }
            }
            if outfitActionBusy(outfit) { ProgressView() }
            if let message = state.busy.error(rebuildKey(outfit)) {
                ErrorPanel(message: message) {
                    guard let styleId = state.activeBoard?.id else { return }
                    Task { await state.rebuildOutfit(outfit, styleId: styleId) }
                }
            } else if let failedItem = outfit.pieces.first(where: { state.busy.error(swapKey(outfit, $0)) != nil }),
                      let message = state.busy.error(swapKey(outfit, failedItem)) {
                ErrorPanel(message: message) {
                    guard let styleId = state.activeBoard?.id else { return }
                    Task { await state.swapOutfit(outfit, item: failedItem, styleId: styleId) }
                }
            }
            if let message = state.busy.error("verdict.\(outfit.id)"),
               !rejectSheetIsPresented(for: outfit) {
                ErrorPanel(message: message) { Task { await state.retryVerdict(outfit) } }
            }
            if !outfit.why.isEmpty {
                Divider().padding(.top, 8)
                DisclosureGroup("Why it works") {
                    Text(outfit.why).font(.body).foregroundStyle(QuenyaTheme.webMuted)
                        .frame(maxWidth: .infinity, alignment: .leading).padding(.vertical, 8)
                }
                .frame(minHeight: 44)
            }
            HStack(spacing: 7) {
                if outfit.verdict == "reject" {
                    verdictLabel("Not for me · \(outfit.reason ?? "Rejected")", color: QuenyaTheme.webMuted)
                } else {
                    compactButton("Not for me", disabled: outfitActionBusy(outfit)) {
                        guard let boardId = state.activeBoard?.id else { return }
                        state.presentedSheet = .reject(outfit, boardId: boardId)
                    }
                }
                compactButton(
                    keep.isEmpty ? "Rebuild" : "Rebuild around locks",
                    disabled: outfitActionBusy(outfit)
                        || (!state.canBuild && !state.canRetryRebuild(outfit)),
                    busy: state.busy.isBusy(rebuildKey(outfit))
                ) {
                    guard let styleId = state.activeBoard?.id else { return }
                    Task { await state.rebuildOutfit(outfit, styleId: styleId) }
                }
            }
            if outfit.verdict == "reject" {
                Text("We’ll use your feedback on the next outfit.")
                    .font(.system(size: 12))
                    .foregroundStyle(QuenyaTheme.webMuted)
            }
        }
        .padding(.horizontal, 6)
        .padding(.bottom, 24)
    }

    private func pieceMenu(_ title: String, outfit: Outfit, locked: [String]) -> some View {
        Menu {
            ForEach(outfit.pieces) { item in
                Button {
                    if title == "Lock" {
                        toggleLock(outfit, item.id)
                    } else if let styleId = state.activeBoard?.id {
                        Task { await state.swapOutfit(outfit, item: item, styleId: styleId) }
                    }
                } label: {
                    Label(item.title, systemImage: locked.contains(item.id) ? "lock.fill" : "circle")
                }
                .disabled(title == "Swap" && locked.contains(item.id))
            }
        } label: {
            Text(title).font(.custom("Baskerville", size: 18))
                .padding(.horizontal, 15).frame(minHeight: 44)
                .overlay(Capsule().stroke(QuenyaTheme.webLine2))
        }
        .disabled(outfitActionBusy(outfit))
    }

    private func compactButton(
        _ title: String,
        primary: Bool = false,
        disabled: Bool = false,
        busy: Bool = false,
        action: @escaping () -> Void
    ) -> some View {
        Button {
            tapCount += 1
            action()
        } label: {
            ZStack {
                Text(title)
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(primary ? QuenyaTheme.webPhone : QuenyaTheme.webText)
                    .lineLimit(1)
                    .minimumScaleFactor(0.75)
                    .opacity(busy ? 0 : 1)
                if busy {
                    ProgressView().controlSize(.mini)
                        .tint(primary ? QuenyaTheme.webPhone : QuenyaTheme.webText)
                }
            }
            .frame(maxWidth: .infinity, minHeight: 44)
            .padding(.horizontal, 6)
            .background(primary ? QuenyaTheme.webText : QuenyaTheme.webSurface2, in: Capsule())
            .overlay(Capsule().stroke(primary ? Color.clear : QuenyaTheme.webLine, lineWidth: 1))
        }
        .buttonStyle(.plain)
        .disabled(disabled || busy)
        .opacity(disabled && !busy ? 0.5 : 1)
        .accessibilityLabel(title)
        .accessibilityValue(busy ? "Loading" : "")
        .sensoryFeedback(.impact(weight: .light), trigger: tapCount)
    }

    private func verdictLabel(_ title: String, color: Color, outlined: Bool = false) -> some View {
        Text(title)
            .font(.system(size: 11, weight: .semibold))
            .foregroundStyle(color)
            .lineLimit(1)
            .minimumScaleFactor(0.65)
            .frame(maxWidth: .infinity, minHeight: 44)
            .padding(.horizontal, 6)
            .overlay(Capsule().stroke(outlined ? QuenyaTheme.webText : QuenyaTheme.webLine, lineWidth: 1))
    }

    private func toggleLock(_ outfit: Outfit, _ itemId: String) {
        var ids = state.locked[outfit.id] ?? []
        if ids.contains(itemId) { ids.removeAll { $0 == itemId } }
        else { ids.append(itemId) }
        state.locked[outfit.id] = ids
    }

    private func outfitActionBusy(_ outfit: Outfit) -> Bool {
        state.busy.isBusy("outfits.build")
            || state.busy.isBusy("verdict.\(outfit.id)")
            || state.busy.isBusy(rebuildKey(outfit))
            || outfit.pieces.contains { state.busy.isBusy(swapKey(outfit, $0)) }
    }

    private func rejectSheetIsPresented(for outfit: Outfit) -> Bool {
        guard case let .some(.reject(rejectedOutfit, boardId: _)) = state.presentedSheet else { return false }
        return rejectedOutfit.id == outfit.id
    }

    private func rebuildKey(_ outfit: Outfit) -> String {
        "outfit.\(outfit.id).rebuild"
    }

    private func swapKey(_ outfit: Outfit, _ item: Item) -> String {
        "outfit.\(outfit.id).swap.\(item.id)"
    }

    private func shareText(_ outfit: Outfit) -> String {
        var lines = [outfit.title, outfit.mood, "Total \(gbp(outfit.totalGbp))"]
        lines += outfit.pieces.map { "\($0.title) (\($0.source)) \(gbp($0.priceGbp)) \($0.sourceUrl)" }
        return lines.joined(separator: "\n")
    }
}


private struct CheckoutSelection: Identifiable {
    let outfit: Outfit
    let boardId: String
    var id: String { outfit.id }
}

private struct CheckoutSheetView: View {
    @Environment(AppState.self) private var state
    @Environment(\.dismiss) private var dismiss
    let outfit: Outfit
    let boardId: String
    @State private var preview: Checkout?
    @State private var order: TestOrder?
    @State private var issue: String?
    @State private var busy = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    Text(order == nil ? outfit.title : "Test order confirmed")
                        .font(.custom("Baskerville", size: 34))
                    Text("Simulation only. No payment, purchases or deliveries.")
                        .font(.subheadline.weight(.medium)).foregroundStyle(QuenyaTheme.rust)
                    if let order {
                        OrderCard(order: order) { self.order = $0 }
                    } else {
                        if let preview {
                            ForEach(preview.lines) { line in
                                HStack(spacing: 12) {
                                    if let piece = outfit.pieces.first(where: { $0.id == line.itemId }) {
                                        GarmentImage(item: piece, pixelBucket: 400, inOutfit: true)
                                            .frame(width: 60, height: 78).clipShape(RoundedRectangle(cornerRadius: 8))
                                    }
                                    VStack(alignment: .leading, spacing: 4) {
                                        Text(line.title).font(.subheadline.weight(.medium))
                                        Text(line.source).font(.caption).foregroundStyle(QuenyaTheme.muted)
                                        if let approved = line.confirmation {
                                            Text("Size \(approved.size)").font(.footnote)
                                        } else {
                                            Text(line.size.map { "Size \($0) unconfirmed" } ?? "Size unconfirmed").font(.footnote).foregroundStyle(QuenyaTheme.rust)
                                        }
                                    }
                                    Spacer()
                                    Text(gbp(line.priceGbp)).monospacedDigit()
                                }
                                Divider()
                            }
                            Text("Sample delivery · London, UK").font(.headline)
                            Text("Each shop sends its pieces directly. They may arrive in separate parcels.")
                                .font(.footnote).foregroundStyle(QuenyaTheme.muted)
                            LabeledContent("Delivery") { Text("£0") }
                            LabeledContent("Service fee") { Text("£0") }
                            Divider()
                            LabeledContent("Total") { Text(gbp(preview.totalGbp)).monospacedDigit() }
                                .font(.title3.bold()).foregroundStyle(QuenyaTheme.ink)
                            if let lines = preview.approvedLines(for: outfit) {
                                if preview.totalGbp != outfit.totalGbp {
                                    Text("The price has changed since you saved this look. Check the new total before confirming.")
                                }
                                PillButton(title: "Confirm test order", primary: true, busy: busy, fullWidth: true) {
                                    Task { await confirm(lines) }
                                }
                            } else {
                                Text("Every piece needs a confirmed size and price. Recheck the look or swap the affected piece.")
                                Button("Check again") { Task { await load() } }.disabled(busy)
                            }
                        } else if issue == nil {
                            LoadingLabel(title: "Checking sizes and prices")
                        }
                        if let issue { ErrorPanel(message: issue, retry: { Task { await load() } }) }
                    }
                }
                .padding(20).quenyaPage()
            }
            .background(QuenyaTheme.cream)
            .navigationTitle("Test checkout").navigationBarTitleDisplayMode(.inline)
            .toolbar { Button("Done") { dismiss() }.disabled(busy) }
            .interactiveDismissDisabled(busy)
            .task { await load() }
        }
    }

    private func load() async {
        guard !busy, order == nil else { return }
        preview = nil
        issue = nil
        busy = true
        defer { busy = false }
        do {
            preview = try await state.api.checkout(outfitId: outfit.id, boardId: boardId)
        } catch { if !Task.isCancelled { issue = error.localizedDescription } }
    }

    private func confirm(_ lines: [ApprovedPiece]) async {
        guard !busy, let user = state.user, order == nil else { return }
        busy = true
        issue = nil
        defer { busy = false }
        let attempt = Checkout.attemptId(userId: user.id, boardId: boardId, outfitId: outfit.id, lines: lines)
        do {
            order = try await state.api.confirmTestOrder(outfitId: outfit.id, boardId: boardId,
                                                        confirmationId: attempt, lines: lines)
        } catch {
            if (error as? APIError)?.status == 409 { preview = nil }
            issue = error.localizedDescription
        }
    }
}

private struct OrderHistoryView: View {
    @Environment(AppState.self) private var state
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scenePhase
    @State private var orders: [TestOrder] = []
    @State private var issue: String?
    @State private var loading = false

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 20) {
                    Label("Simulation only. No payments or deliveries.", systemImage: "info.circle")
                        .font(.footnote).foregroundStyle(QuenyaTheme.webMuted)
                    if let issue { ErrorPanel(message: issue, retry: { Task { await load() } }) }
                    if loading { LoadingLabel(title: "Checking your orders") }
                    else if issue == nil && orders.isEmpty {
                        VStack(spacing: 14) {
                            Image(systemName: "shippingbox").font(.largeTitle)
                            H3(text: "No test orders yet")
                            Text("Review an outfit and confirm a test order to track it here.")
                                .font(.body).foregroundStyle(QuenyaTheme.webMuted)
                            PillButton(title: "Back to outfits", primary: true) { dismiss() }
                        }
                        .multilineTextAlignment(.center)
                        .frame(maxWidth: .infinity).padding(.top, 64)
                    }
                    ForEach(orders) { order in
                        OrderCard(order: order) { updated in
                            if let index = orders.firstIndex(where: { $0.id == updated.id }) {
                                orders[index] = updated
                            }
                        }
                        Divider()
                    }
                }.padding(20).quenyaPage()
            }
            .background(QuenyaTheme.cream)
            .navigationTitle("Test orders").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { Button("Done") { dismiss() } }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Refresh", systemImage: "arrow.clockwise") { Task { await load() } }.disabled(loading)
                }
            }
            .task { await load() }
            .refreshable { await load() }
            .onChange(of: scenePhase) { _, phase in if phase == .active { Task { await load() } } }
        }
    }

    private func load() async {
        guard !loading else { return }
        loading = true
        defer { loading = false }
        do {
            let latest = try await state.api.orders()
            orders = latest.map { incoming in
                orders.first { $0.id == incoming.id && $0.version > incoming.version } ?? incoming
            }
            issue = nil
        } catch { if !Task.isCancelled { issue = error.localizedDescription } }
    }
}

private struct OrderCard: View {
    @Environment(AppState.self) private var state
    let order: TestOrder
    let update: (TestOrder) -> Void
    @State private var busy = false
    @State private var issue: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Order #\(order.id.suffix(8))").font(.headline)
                .contextMenu {
                    Button("Copy order ID", systemImage: "doc.on.doc") { UIPasteboard.general.string = order.id }
                }
            Text(String(order.createdAt.prefix(10))).font(.caption).foregroundStyle(QuenyaTheme.muted)
            ForEach(order.lines) { line in
                Divider()
                LabeledContent(line.title, value: gbp(Double(line.pricePence) / 100))
                    .font(.custom("Baskerville", size: 19))
                Text("\(line.source) · Size \(line.size) · \(pretty(line.status))").font(.subheadline)
                if let parcel = line.parcel { Text("Parcel \(parcel)").font(.footnote) }
                if line.status == "offered", let alternative = line.replacement {
                    Text("Replacement offered").font(.headline)
                    Text("\(alternative.title) · Size \(alternative.size) · \(gbp(Double(alternative.pricePence) / 100))")
                    if let revised = order.totalIfAccepted(line) {
                        LabeledContent("Total if accepted", value: gbp(Double(revised) / 100))
                        decision("Accept replacement", "accept", line)
                    }
                }
                if ["offered", "unavailable"].contains(line.status) {
                    decision("Refund this piece", "refund", line)
                } else if line.status == "delivered" {
                    decision("Request a return", "return", line)
                }
            }
            if busy { ProgressView() }
            if let issue { Text(issue).foregroundStyle(QuenyaTheme.rust) }
            LabeledContent("Order total", value: gbp(Double(order.totalPence) / 100)).font(.headline)
            DisclosureGroup("Order history") {
                Text(order.id).textSelection(.enabled).font(.caption.monospaced())
                ForEach(Array(order.history.enumerated()), id: \.offset) { _, event in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(event.message)
                        Text(String(event.at.prefix(16)).replacingOccurrences(of: "T", with: " "))
                            .foregroundStyle(QuenyaTheme.muted)
                    }.font(.footnote).frame(maxWidth: .infinity, alignment: .leading).padding(.vertical, 6)
                }
            }
        }
    }

    private func decision(_ title: String, _ action: String, _ line: TestOrder.Line) -> some View {
        PillButton(title: title, disabled: busy || !order.simulated) {
            Task {
                guard !busy else { return }
                busy = true
                issue = nil
                defer { busy = false }
                do {
                    update(try await state.api.orderAction(order: order, lineId: line.id, action: action))
                } catch {
                    issue = error.localizedDescription
                    if let latest = try? await state.api.orders().first(where: { $0.id == order.id }) {
                        update(latest)
                    }
                }
            }
        }
    }
}

struct SafariTarget: Identifiable {
    let id = UUID()
    let url: URL
}

/// A complete look between changes, without implying a percentage of work done.
private struct OutfitAssembly: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.scenePhase) private var phase
    @State private var choices = [0, 0, 0]
    @State private var assembled = false

    private var playing: Bool { !reduceMotion && phase == .active }

    private enum Layer: Int, CaseIterable {
        case top, trousers, footwear

        var duration: Double {
            switch self {
            case .top: 0.54
            case .trousers: 0.46
            case .footwear: 0.36
            }
        }

        var travel: CGFloat {
            switch self {
            case .top: 132
            case .trousers: 110
            case .footwear: 96
            }
        }

        var height: CGFloat {
            switch self {
            case .top: 124
            case .trousers: 122
            case .footwear: 28
            }
        }

        var pieces: [Piece] {
            switch self {
            case .top: OutfitAssembly.tops
            case .trousers: OutfitAssembly.bottoms
            case .footwear: OutfitAssembly.shoes
            }
        }
    }

    var body: some View {
        VStack(spacing: 24) {
            VStack(spacing: 8) {
                ForEach(Layer.allCases, id: \.self) { layer in
                    garment(layer)
                }
            }
            .accessibilityHidden(true)
            .onAppear { assembled = true }
            .task(id: playing) {
                guard playing else { return }
                do { try await explore() } catch { /* The loader left the screen. */ }
            }
            Text("Putting your look together")
                .font(.custom("Baskerville", size: 21, relativeTo: .title3))
                .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 44)
    }

    // Pair two changes, then give the third a beat of its own. Sleep between
    // transitions so there is no display timer running during the holds.
    @MainActor private func explore() async throws {
        try await Task.sleep(for: .milliseconds(1450))
        var previous: Layer?
        while !Task.isCancelled {
            var order = Layer.allCases.shuffled()
            if order.first == previous { order.swapAt(0, 1) }
            let pairStart = Int.random(in: 0...1)
            for (position, layer) in order.enumerated() {
                try Task.checkCancellation()
                let count = layer.pieces.count
                let index = layer.rawValue
                let next = (choices[index] + Int.random(in: 1..<count)) % count
                withAnimation(.timingCurve(0.46, 0, 0.21, 1.13, duration: layer.duration)) {
                    choices[index] = next
                }
                previous = layer
                let hold = position == pairStart ? 0.14...0.29 : 1.06...1.72
                try await Task.sleep(for: .seconds(layer.duration + Double.random(in: hold)))
            }
        }
    }

    private func garment(_ layer: Layer) -> some View {
        let piece = layer.pieces[choices[layer.rawValue]]
        let ready = assembled || reduceMotion
        let still = Glide(distance: layer.travel, progress: 0)
        return ZStack {
            Canvas { context, _ in
                let ink = QuenyaTheme.webText
                context.fill(piece.body, with: .color(ink.opacity(piece.tone)))
                context.fill(piece.inset, with: .color(ink.opacity(0.48)))
                context.stroke(piece.seams, with: .color(QuenyaTheme.webPhone.opacity(0.32)),
                               style: StrokeStyle(lineWidth: 0.9, lineCap: .round, lineJoin: .round))
            }
            .frame(width: 120, height: layer.height)
            .offset(y: layer == .top ? 124 - piece.hem : 0)
            .id(piece.name)
            .transition(.asymmetric(
                insertion: .modifier(active: Glide(distance: layer.travel, progress: 1), identity: still),
                removal: .modifier(active: Glide(distance: layer.travel, progress: -1), identity: still)
            ))
        }
        .opacity(ready ? 1 : 0)
        .offset(x: ready ? 0 : (layer == .top ? -48 : layer == .trousers ? 42 : 0),
                y: ready || layer != .footwear ? 0 : 18)
        .animation(reduceMotion ? nil : .smooth(duration: layer.duration, extraBounce: 0.08)
            .delay(Double(layer.rawValue) * 0.13), value: assembled)
    }

    /// Signed distance from centre. Soften only in transit and leave the
    /// final few points opaque for the slight return past the resting point.
    private struct Glide: AnimatableModifier {
        let distance: CGFloat
        var progress: CGFloat
        var animatableData: CGFloat {
            get { progress }
            set { progress = newValue }
        }

        func body(content: Content) -> some View {
            let t = min(1, abs(progress))
            let motion = 4 * t * (1 - t)
            return content
                .scaleEffect(1 - 0.08 * t)
                .rotationEffect(.degrees(1.7 * motion * (progress < 0 ? -1 : 1)))
                .blur(radius: 0.75 * motion)
                .opacity(1 - pow(t, 3))
                .offset(x: progress * distance, y: -4 * motion)
        }
    }

    // Paths use SwiftUI's compact path notation on a common 120-point wide grid.
    private struct Piece {
        let name: String
        let body, seams, inset: Path
        let tone: Double
        let hem: CGFloat

        init(_ name: String, _ outline: String, _ stitching: String, inset: String? = nil, tone: Double = 0.82, hem: CGFloat = 124) {
            self.name = name
            self.tone = tone
            self.hem = hem
            body = Path(outline)!
            seams = Path(stitching)!
            self.inset = inset.map { Path($0)! } ?? Path()
        }
    }

    private static let tops = [
        Piece("Chore jacket",
              "47 4 m 51 20 53 39 q 54 76 51 105 q 35 106 22 104 q 23 79 24 53 q 20 79 16 100 q 8 100 1 96 q 6 57 12 32 q 14 21 22 18 q 34 13 40 10 q h 73 4 m 69 20 67 39 q 66 76 69 105 q 85 106 98 104 q 97 79 96 53 q 100 79 104 100 q 112 100 119 96 q 114 57 108 32 q 106 21 98 18 q 86 13 80 10 q h",
              "40 10 m 37 20 37 29 q 48 21 l 52 30 l 80 10 m 83 20 83 29 q 72 21 l 68 30 l 29 86 m 41 70 l 91 86 m 79 70 l 24 53 m 25 39 22 28 q 96 53 m 95 39 98 28 q 3 89 m 17 93 l 117 89 m 103 93 l 74 43 m 88 43 l 74 46 m 88 46 l",
              inset: "47 4 m 60 14 73 4 q 69 20 67 39 q 66 76 68 99 q 60 101 52 99 q 54 76 53 39 q 51 20 47 4 q h", tone: 0.87, hem: 106),
        Piece("Saddle shoulder knit",
              "47 3 m 60 7 73 3 q 75 12 l 86 17 98 21 q 106 24 108 36 q 113 55 117 82 q 118 89 114 94 q 115 101 l 101 104 l 99 96 l 96 90 94 62 q 94 91 91 95 q 91 103 l 60 106 29 103 q 29 95 l 26 91 26 62 q 24 90 21 96 q 19 104 l 5 101 l 6 94 l 2 89 3 82 q 7 55 12 36 q 14 24 22 21 q 34 17 45 12 q h",
              "45 12 m 60 21 75 12 q 42 14 m 29 20 24 33 q 78 14 m 91 20 96 33 q 29 95 m 60 98 91 95 q 6 94 m 20 97 l 114 94 m 100 97 l", tone: 0.68, hem: 105),
        Piece("Walking coat",
              "47 2 m 50 23 60 47 q 59 88 54 122 q 35 124 17 121 q 24 81 25 48 q 21 71 16 95 q 8 95 1 91 q 6 54 13 27 q 15 19 24 16 q 38 11 41 8 q h 73 2 m 70 23 60 47 q 61 88 66 122 q 85 124 103 121 q 96 81 95 48 q 99 71 104 95 q 112 95 119 91 q 114 54 107 27 q 105 19 96 16 q 82 11 79 8 q h",
              "41 8 m 36 24 l 44 23 l 39 29 l 60 51 l 79 8 m 84 24 l 76 23 l 81 29 l 60 51 l 30 87 m 42 74 l 90 87 m 78 74 l 25 48 m 25 32 22 24 q 95 48 m 95 32 98 24 q 55 63 m 54 64 l 54 80 m 53 81 l",
              inset: "47 2 m 60 8 73 2 q 70 23 60 47 q 50 23 47 2 q h", tone: 0.78),
        Piece("Zip blouson",
              "45 4 m 60 10 75 4 q 78 12 l 88 16 98 19 q 106 22 109 36 q 115 60 118 83 q 118 89 114 92 q 115 99 l 101 102 l 99 94 l 96 90 94 61 q 97 86 90 91 q 90 99 l 60 102 30 99 q 30 91 l 23 86 26 61 q 24 90 21 94 q 19 102 l 5 99 l 6 92 l 2 89 2 83 q 5 60 11 36 q 14 22 22 19 q 32 16 42 12 q h",
              "42 12 m 60 25 78 12 q 60 19 m 60 100 l 30 91 m 60 94 90 91 q 33 65 m 45 80 l 87 65 m 75 80 l 6 92 m 21 95 l 99 95 m 114 92 l 26 61 m 28 38 22 25 q 94 61 m 92 38 98 25 q", tone: 0.9, hem: 101)
    ]

    private static let bottoms = [
        Piece("Pleated trousers",
              "32 1 m 88 1 l 94 16 94 44 q 96 118 l 65 120 l 60 39 l 55 120 l 24 118 l 26 44 l 26 16 32 1 q h",
              "30 8 m 90 8 l 43 9 m 39 118 l 77 9 m 81 118 l 60 8 m 60 30 l 64 25 l 64 9 l 47 9 m 45 27 l 73 9 m 75 27 l", tone: 0.75),
        Piece("Washed denim",
              "32 1 m 88 1 l 96 30 89 116 q 66 117 l 60 42 l 54 117 l 31 116 l 24 30 32 1 q h",
              "31 8 m 89 8 l 45 8 m 44 21 29 23 q 75 8 m 76 21 91 23 q 60 8 m 60 30 l 65 27 l 65 9 l 31 108 m 55 109 l 65 109 m 89 108 l", tone: 0.86),
        Piece("Bootcut denim",
              "33 1 m 87 1 l 91 23 89 64 q 90 91 99 118 q 82 121 66 120 q 60 42 l 54 120 l 38 121 21 118 q 30 91 31 64 q 29 23 33 1 q h",
              "32 8 m 88 8 l 47 8 m 46 21 31 22 q 73 8 m 74 21 89 22 q 60 8 m 60 30 l 23 113 m 54 115 l 66 115 m 97 113 l")
    ]

    private static let shoes = [
        Piece("Trail runner",
              "4 20 m 5 15 15 15 q 25 13 33 5 q 37 2 40 8 q 45 11 51 6 q 55 9 56 21 q 55 26 l 41 26 l 35 24 l 27 27 l 10 27 l 4 26 4 20 q h 65 22 m 65 11 70 8 q 77 12 81 6 q 84 4 87 7 q 97 15 107 16 q 116 16 116 23 q 115 27 105 27 q 94 27 l 86 25 l 80 27 l 66 27 l h",
              "5 20 m 14 24 33 20 q 54 20 l 66 21 m 86 20 101 23 q 115 22 l 17 15 m 24 21 l 23 12 m 30 19 l 29 10 m 36 16 l 48 9 m 42 19 l 97 14 m 90 20 l 91 11 m 84 18 l 72 10 m 77 20 l", tone: 0.89),
        Piece("Chelsea boot",
              "8 21 m 9 17 21 15 q 31 12 30 2 q 41 4 51 1 q 50 12 54 21 q 54 27 l 41 27 l 40 24 l 29 28 11 26 q 6 25 8 21 q h 66 21 m 69 12 68 2 q 78 5 89 2 q 89 13 100 16 q 114 18 111 24 q 108 28 87 26 q 80 24 l 79 27 l 66 27 l h",
              "35 4 m 36 16 44 15 q 46 3 l 74 4 m 75 16 83 15 q 85 4 l 9 22 m 24 24 38 21 q 53 21 l 67 21 m 82 21 97 23 q 111 22 l"),
        Piece("Penny loafer",
              "12 20 m 13 16 24 16 q 30 16 35 11 q 43 17 50 11 q 54 15 53 26 q 43 26 l 42 23 l 28 27 14 25 q 10 24 12 20 q h 66 25 m 65 16 69 10 q 78 15 83 10 q 95 14 99 21 q 101 27 90 27 q 78 27 66 25 q h",
              "12 22 m 27 24 42 21 q 53 21 l 29 15 m 35 21 l 32 13 m 38 20 l 71 13 m 78 22 92 20 q 80 20 m 87 12 l 83 21 m 90 14 l", tone: 0.91)
    ]
}

private struct OutfitLayout: View {
    let outfit: Outfit
    @Environment(AppState.self) private var state
    let locked: [String]
    let open: (Item) -> Void

    private var arranged: [Item] {
        let order = ["outerwear", "knitwear", "top", "shoes", "bottom", "bag", "accessory"]
        return outfit.pieces.sorted {
            (order.firstIndex(of: $0.tags?.slot ?? "") ?? order.count) <
            (order.firstIndex(of: $1.tags?.slot ?? "") ?? order.count)
        }
    }

    let swap: (Item) -> Void
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var preview: UIImage?
    @State private var rendering = false
    @State private var previewError: String?

    private func generatePreview(boardId: String) async {
        guard !rendering else { return }
        rendering = true
        previewError = nil
        defer { rendering = false; Task { await state.refreshAllowances() } }
        do {
            let data = try await state.api.modelPreview(outfit: outfit, boardId: boardId)
            guard let image = UIImage(data: data) else {
                previewError = "Couldn’t open the model preview."
                return
            }
            preview = image
        } catch {
            previewError = error.localizedDescription
        }
    }

    private enum Mode: String, CaseIterable {
        case look = "Look", flat = "Flat lay", items = "Items"
    }

    @State private var mode: Mode = {
        #if DEBUG && targetEnvironment(simulator)
        if AppConfig.isDemo, let value = UserDefaults.standard.string(forKey: "QuenyaOutfitView"),
           let mode = Mode(rawValue: value) { return mode }
        #endif
        return .look
    }()

    var body: some View {
        let pieces = arranged
        VStack(spacing: 12) {
            HStack(spacing: 0) {
                ForEach(Mode.allCases, id: \.self) { tab in
                    Button { mode = tab } label: {
                        Text(tab.rawValue)
                            .font(.subheadline.weight(mode == tab ? .semibold : .regular))
                            .padding(.horizontal, 6)
                            .frame(minHeight: 44)
                            .overlay(alignment: .bottom) {
                                if mode == tab { Rectangle().frame(height: 2) }
                            }
                            .frame(maxWidth: .infinity)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(mode == tab ? .isSelected : [])
                }
            }
            .background(alignment: .bottom) { Divider() }

            switch mode {
            case .items:
                itemGrid(pieces)
            case .flat:
                flatLay(pieces)
            case .look:
                if let preview {
                    Image(uiImage: preview).resizable().scaledToFit()
                        .frame(maxHeight: 460)
                        .accessibilityLabel("AI model wearing the outfit")
                    Text("AI preview · Details and fit may vary").font(.caption)
                } else {
                    layeredLook(pieces)
                    if outfit.previewAvailable == true, let board = state.activeBoard {
                        if rendering {
                            ProgressView("Styling the model…")
                        } else {
                            let cached = state.allowances?.cachedPreviews?.contains {
                                Set($0) == Set(outfit.pieces.map(\.id))
                            } == true
                            if !cached, let q = state.allowances?.previews {
                                Text(q.remaining == 0 ? "New preview on \(q.resetLabel)" :
                                    "\(q.remaining) of \(q.limit) model previews left this week")
                                    .font(.footnote).foregroundStyle(QuenyaTheme.webMuted)
                            }
                            if cached || state.allowances?.previews.remaining != 0 {
                                Button(cached ? "View model preview" : "Preview on AI model") {
                                    Task { await generatePreview(boardId: board.id) }
                                }
                                .font(.subheadline.weight(.medium))
                                .frame(minHeight: 44)
                            }
                        }
                        if let previewError { Text(previewError).font(.caption) }
                    }
                }
            }
        }
        .foregroundStyle(QuenyaTheme.ink)
    }

    private func garment(_ item: Item) -> some View {
        Button { open(item) } label: {
            GarmentImage(item: item, inOutfit: true)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel([item.title, gbp(item.priceGbp), item.sizeWarning].compactMap { $0 }.joined(separator: ", "))
    }

    // Keep the full listing photos intact. Offset layers so the base is visible
    // even when a jacket is photographed zipped up.
    private func layeredLook(_ pieces: [Item]) -> some View {
        let tops = pieces.filter { ["outerwear", "top", "knitwear"].contains($0.tags?.slot ?? "") }
        let leg = pieces.first { $0.tags?.slot == "bottom" }
        let shoes = pieces.first { $0.tags?.slot == "shoes" }
        let extras = pieces.filter { !tops.contains($0) && $0 != leg && $0 != shoes }
        return VStack(spacing: 8) {
            if let leg, !tops.isEmpty {
                Color.clear.aspectRatio(0.84, contentMode: .fit)
                    .overlay {
                        GeometryReader { geo in
                            let w = geo.size.width
                            let h = geo.size.height
                            garment(leg)
                                .frame(width: w * 0.59, height: h * 0.56)
                                .position(x: w * 0.5, y: h * 0.63)
                            ForEach(Array(tops.enumerated()), id: \.element.id) { index, piece in
                                let shift = CGFloat(index) - CGFloat(tops.count - 1) / 2
                                garment(piece)
                                    .frame(width: w * 0.64, height: h * (index == 0 ? 0.46 : 0.37))
                                    .rotationEffect(.degrees(Double(shift) * 8))
                                    .position(x: w * (0.5 + shift * 0.25), y: h * (index == 0 ? 0.24 : 0.26))
                            }
                            if let shoes {
                                garment(shoes)
                                    .frame(width: w * 0.39, height: h * 0.15)
                                    .position(x: w * 0.49, y: h * 0.91)
                            }
                        }
                    }
                if !extras.isEmpty { flatLay(extras) }
            } else {
                if let lead = pieces.first { garment(lead).frame(height: 260) }
                if pieces.count > 1 { flatLay(Array(pieces.dropFirst())) }
            }
        }
    }

    private func flatLay(_ pieces: [Item]) -> some View {
        LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 10) {
            ForEach(Array(pieces.enumerated()), id: \.element.id) { index, item in
                Color.clear.aspectRatio(0.86, contentMode: .fit)
                    .overlay {
                        garment(item)
                            .padding(item.tags?.slot == "shoes" ? 19 : 4)
                            .rotationEffect(.degrees(index.isMultiple(of: 2) ? -6 : 5))
                    }
            }
        }
    }

    private func itemGrid(_ pieces: [Item]) -> some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: typeSize.isAccessibilitySize ? 280 : 136),
                                     spacing: 16, alignment: .topLeading)], spacing: 20) {
            ForEach(pieces) { item in
                VStack(alignment: .leading, spacing: 3) {
                    Color.clear
                        // Reserve room for two captions, the tabs and the shopping controls.
                        // When type grows or space runs out the page still scrolls.
                        .containerRelativeFrame(.vertical) { height, _ in
                            min(210, max(134, (height - 442) / 2))
                        }
                        .overlay {
                            garment(item)
                                .padding(.top, item.tags?.slot == "bottom" ? 0 : 10)
                                .padding(.horizontal, item.tags?.slot == "shoes" ? 15 : 0)
                        }
                        .overlay(alignment: .topTrailing) {
                            let pinned = locked.contains(item.id)
                            Button { swap(item) } label: {
                                Image(systemName: pinned ? "lock.fill" : "arrow.left.arrow.right")
                                    .font(.subheadline)
                                    .padding(5)
                                    .background(QuenyaTheme.cream.opacity(0.92), in: Circle())
                                    .frame(width: 44, height: 44, alignment: .topTrailing)
                                    .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .disabled(pinned)
                            .accessibilityLabel((pinned ? "Locked " : "Swap ") + item.title)
                        }
                    Button { open(item) } label: {
                        ProductCaption(item: item)
                    }
                    .buttonStyle(.plain)
                    .accessibilityHint("View listing and size details")
                }
            }
        }
    }
}

private struct OutfitHistory: View {
    let boardId: String
    @Environment(AppState.self) private var state
    @Environment(\.dismiss) private var dismiss
    @State private var looks: [Outfit] = []
    @State private var offset: Int? = 0
    @State private var loading = false
    @State private var error: String?

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(spacing: 14) {
                    ForEach(looks) { look in
                        Button {
                            guard boardId == state.activeBoard?.id else { return }
                            state.outfits = [look]
                            state.outfitError = nil
                            state.stockWarnings[look.id] = "Checking availability…"
                            dismiss()
                            Task { await state.refreshSavedOutfits() }
                        } label: {
                            VStack(alignment: .leading, spacing: 8) {
                                HStack {
                                    Text(look.title).font(.custom("Baskerville", size: 23, relativeTo: .title3))
                                    Spacer()
                                    if look.verdict == "like" { Image(systemName: "bookmark.fill") }
                                    Text(gbp(look.totalGbp)).font(.subheadline.bold()).monospacedDigit()
                                    Image(systemName: "chevron.right").font(.footnote)
                                        .foregroundStyle(QuenyaTheme.webMuted).accessibilityHidden(true)
                                }
                                HStack {
                                    ForEach(look.pieces) { item in
                                        GarmentImage(item: item).frame(maxWidth: .infinity)
                                    }
                                }.frame(height: 88)
                                Divider()
                            }.contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityHint("Open outfit and refresh availability")
                    }
                    if loading {
                        ProgressView()
                    } else if let error {
                        ErrorPanel(message: error) { Task { await load() } }
                    } else if offset != nil {
                        Button("Show older outfits") { Task { await load() } }.frame(minHeight: 44)
                    } else if looks.isEmpty {
                        Text("Outfits you generate for this style will appear here.")
                    }
                }
                .padding(18)
            }
            .background(QuenyaTheme.webPhone)
            .navigationTitle("Outfit history")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { Button("Done") { dismiss() } }
            .task { await load() }
        }
    }

    private func load() async {
        guard !loading, let offset else { return }
        loading = true
        error = nil
        defer { loading = false }
        do {
            let page = try await state.api.outfitHistory(boardId: boardId, offset: offset)
            for look in page.outfits where !looks.contains(where: { $0.id == look.id }) {
                looks.append(look)
            }
            self.offset = page.nextOffset
        } catch {
            self.error = error.localizedDescription
        }
    }
}
