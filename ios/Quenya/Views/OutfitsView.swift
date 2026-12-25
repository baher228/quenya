import SwiftUI

struct OutfitsView: View {
    @Environment(AppState.self) private var state
    @State private var selectedItem: Item?
    @State private var checkoutSelection: CheckoutSelection?
    @State private var tapCount = 0
    @State private var showingHistory = false
    @State private var showingOrders = false
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        VStack(spacing: 0) {
            if state.outfits.isEmpty {
                HStack {
                    sectionTitle
                    Spacer()
                    historyButton
                    ordersButton
                }
                .padding(.horizontal, 18)
                .padding(.vertical, 8)
                Divider()
            }
            outfitList
        }
        .background(QuenyaTheme.webPhone)
    }

    private var sectionTitle: some View {
        Text("Outfits")
            .font(.custom("Baskerville", size: 32, relativeTo: .title))
            .accessibilityAddTraits(.isHeader)
    }

    private var historyButton: some View {
        Button { showingHistory = true } label: {
            Image(systemName: "clock.arrow.circlepath").frame(width: 44, height: 44)
        }
        .accessibilityLabel("Outfit history")
        .disabled(state.outfitLoading)
    }

    private var ordersButton: some View {
        Button("Test orders") { showingOrders = true }
            .font(.custom("Baskerville", size: 17))
            .padding(.horizontal, 14).frame(minHeight: 44)
            .overlay(Capsule().stroke(QuenyaTheme.webLine2))
    }

    private var outfitList: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                if state.outfitLoading {
                    LoadingLabel(title: "Putting your outfit together", dark: true)
                    SlowHint()
                    if state.outfits.isEmpty { OutfitSkeletonCard() }
                } else if let error = state.outfitError {
                    ErrorPanel(message: error) { Task { await state.buildOutfits() } }
                } else if state.outfits.isEmpty {
                    VStack(alignment: .leading, spacing: 14) {
                        Text("No outfits yet. Swipe a few cards first, then build.")
                            .font(.system(size: 14))
                            .foregroundStyle(QuenyaTheme.webMuted)
                        PillButton(title: "Build outfit", primary: true, dark: true) {
                            Task { await state.buildOutfits() }
                        }
                    }
                    .padding(18)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(QuenyaTheme.webSurface, in: RoundedRectangle(cornerRadius: 20))
                }

                if let outfit = state.outfits.first {
                    outfitCard(outfit)
                        .id(outfit.id)
                }
            }
            .quenyaPage()
            .padding(.horizontal, 12)
            .padding(.top, 8)
            .padding(.bottom, 24)
        }
        .background(QuenyaTheme.webPhone)
        .task(id: state.activeBoard?.id) { await state.refreshSavedOutfits() }
        .refreshable { await state.refreshSavedOutfits() }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active, state.selectedTab == .outfits { Task { await state.refreshSavedOutfits() } }
        }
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
                    Text("Shop the look · \(gbp(outfit.totalGbp))")
                    Image(systemName: "arrow.up.right").accessibilityHidden(true)
                }
                .font(.headline)
                .foregroundStyle(QuenyaTheme.webPhone)
                .frame(maxWidth: .infinity, minHeight: 48)
                .background(QuenyaTheme.ink, in: Capsule())
            }
            .buttonStyle(.plain)
            .accessibilityHint("Review a simulated order")
            .disabled(busy || state.stockWarnings[outfit.id] != nil)
            .opacity(state.stockWarnings[outfit.id] == nil ? 1 : 0.45)
            HStack {
                Button {
                    Task { await state.buildOutfits() }
                } label: {
                    Label("New outfit", systemImage: "plus").font(.subheadline.weight(.medium))
                        .padding(.horizontal, 16).frame(minHeight: 44)
                        .overlay(Capsule().stroke(QuenyaTheme.webLine2))
                }
                .disabled(busy)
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
                .accessibilityLabel("Lock, swap, test orders and style boards")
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
            VStack(alignment: .leading, spacing: 5) {
                Text("WHY THIS").font(.system(size: 10, weight: .semibold)).tracking(1.2).foregroundStyle(QuenyaTheme.sage)
                Text(outfit.why).font(.system(size: 13)).foregroundStyle(QuenyaTheme.webSoft)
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
                    disabled: outfitActionBusy(outfit),
                    busy: state.busy.isBusy(rebuildKey(outfit))
                ) {
                    guard let styleId = state.activeBoard?.id else { return }
                    Task { await state.rebuildOutfit(outfit, styleId: styleId) }
                }
            }
            if outfit.verdict == "reject", let reason = outfit.reason {
                Text("Correction recorded: \(reason). Your taste was updated and the next outfits use it.")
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
                    .font(.system(size: 11, weight: .semibold))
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
        .accessibilityLabel(busy ? "Loading" : title)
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
                                        RemoteImage(path: piece.imagePath, preview: piece.imagePreview)
                                            .frame(width: 60, height: 78).clipShape(RoundedRectangle(cornerRadius: 8))
                                    }
                                    VStack(alignment: .leading, spacing: 4) {
                                        Text(line.title).font(.custom("Baskerville", size: 20))
                                        Text(line.source).font(.caption).foregroundStyle(QuenyaTheme.muted)
                                        if let approved = line.confirmation {
                                            Text("Size \(approved.size)").font(.footnote)
                                        } else {
                                            Text("Size \(line.size ?? "") unconfirmed").font(.footnote).foregroundStyle(QuenyaTheme.rust)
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
                            LabeledContent("Delivery", value: "£0")
                            LabeledContent("Service fee", value: "£0")
                            LabeledContent("Total", value: gbp(preview.totalGbp)).font(.title3)
                            if let lines = preview.approvedLines(for: outfit) {
                                if preview.totalGbp != outfit.totalGbp {
                                    Text("The price has changed since you saved this look. Check the new total before confirming.")
                                }
                                PillButton(title: "Confirm test order", primary: true, busy: busy) {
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
                    Text("Simulated orders only. No money or goods change hands.").font(.footnote)
                    if let issue { ErrorPanel(message: issue, retry: { Task { await load() } }) }
                    if loading { LoadingLabel(title: "Checking your orders") }
                    else if issue == nil && orders.isEmpty {
                        Text("No test orders yet").font(.custom("Baskerville", size: 28))
                        Text("Open an outfit to review and confirm a test order.")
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
            Text("Order \(order.id)").font(.headline).textSelection(.enabled)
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

private struct OutfitSkeletonCard: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 15) {
            GeometryReader { geometry in
                HStack(alignment: .top, spacing: 8) {
                    VStack(alignment: .leading, spacing: 4) {
                        block(width: geometry.size.width * 0.55, height: 18)
                        block(width: geometry.size.width * 0.35, height: 12)
                    }
                    Spacer(minLength: 0)
                    block(width: 48, height: 14)
                }
            }
            .frame(height: 34)

            piecesGrid(count: 4) { _, wide in
                VStack(alignment: .leading, spacing: 6) {
                    SkeletonBlock(cornerRadius: 16)
                        .aspectRatio(wide ? 4.0 / 3.0 : 3.0 / 4.0, contentMode: .fit)
                    SkeletonBlock(cornerRadius: 3)
                        .frame(width: 72, height: 6)
                }
            }
            .padding(.horizontal, -5)
        }
        .padding(15)
        .background(QuenyaTheme.webSurface, in: RoundedRectangle(cornerRadius: 22))
        .overlay(RoundedRectangle(cornerRadius: 22).stroke(QuenyaTheme.webLine, lineWidth: 1))
        .skeletonPulse()
        .accessibilityHidden(true)
    }

    private func block(width: CGFloat, height: CGFloat) -> some View {
        SkeletonBlock(cornerRadius: height / 2)
            .frame(width: width, height: height)
    }
}

@ViewBuilder
private func piecesGrid<Content: View>(
    count: Int,
    @ViewBuilder tile: @escaping (Int, Bool) -> Content
) -> some View {
    let columns = [
        GridItem(.flexible(), spacing: 12),
        GridItem(.flexible(), spacing: 12)
    ]
    if count > 0 && count.isMultiple(of: 2) == false {
        VStack(spacing: 8) {
            tile(0, true)
            if count > 1 {
                LazyVGrid(columns: columns, spacing: 18) {
                    ForEach(1..<count, id: \.self) { index in
                        tile(index, false)
                    }
                }
            }
        }
    } else {
        LazyVGrid(columns: columns, spacing: 18) {
            ForEach(0..<count, id: \.self) { index in
                tile(index, false)
            }
        }
    }
}

private func uniqueOrdered(_ values: [String]) -> [String] {
    var seen = Set<String>()
    return values.filter { seen.insert($0).inserted }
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
        defer { rendering = false }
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
                            Button("Preview on AI model") {
                                Task { await generatePreview(boardId: board.id) }
                            }
                            .font(.subheadline.weight(.medium))
                            .frame(minHeight: 44)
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
            GarmentImage(item: item)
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
                                .frame(width: w * 0.54, height: h * 0.52)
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
                                    .frame(width: w * 0.46, height: h * 0.17)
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
                            .padding(6)
                            .rotationEffect(.degrees(index.isMultiple(of: 2) ? -6 : 5))
                    }
            }
        }
    }

    private func itemGrid(_ pieces: [Item]) -> some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: typeSize.isAccessibilitySize ? 280 : 136),
                                     spacing: 18, alignment: .topLeading)], spacing: 16) {
            ForEach(pieces) { item in
                VStack(alignment: .leading, spacing: 3) {
                    Color.clear.aspectRatio(1.13, contentMode: .fit)
                        .overlay { garment(item).padding(.top, 10) }
                        .overlay(alignment: .topTrailing) {
                            let pinned = locked.contains(item.id)
                            Button { swap(item) } label: {
                                Image(systemName: pinned ? "lock.fill" : "arrow.left.arrow.right")
                                    .font(.subheadline)
                                    .frame(width: 44, height: 44, alignment: .topTrailing)
                                    .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .disabled(pinned)
                            .accessibilityLabel((pinned ? "Locked " : "Swap ") + item.title)
                        }
                    Button { open(item) } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(item.brand.flatMap { $0.isEmpty ? nil : $0 } ?? "Unbranded")
                                .fontWeight(.semibold)
                            Text(item.title)
                        }
                        .font(.subheadline)
                        .lineLimit(typeSize.isAccessibilitySize ? nil : 1)
                        .multilineTextAlignment(.leading)
                    }
                    .buttonStyle(.plain)
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 8) { priceAndSize(item) }.fixedSize(horizontal: true, vertical: false)
                        VStack(alignment: .leading) { priceAndSize(item) }
                    }
                }
            }
        }
    }

    @ViewBuilder
    private func priceAndSize(_ item: Item) -> some View {
        Text(gbp(item.priceGbp)).font(.body.bold())
        if let warning = item.sizeWarning {
            Button { open(item) } label: {
                Text("Check " + (item.size.flatMap { $0.isEmpty ? nil : $0 } ?? "size"))
                    .underline().font(.footnote)
            }
            .buttonStyle(.plain)
            .accessibilityLabel(warning + ". View details")
        } else if let size = item.size {
            Text("Size " + size).font(.footnote)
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
                                    Text(look.title).font(.custom("Baskerville", size: 23))
                                    Spacer()
                                    if look.verdict == "like" { Image(systemName: "bookmark.fill") }
                                    Text(gbp(look.totalGbp)).font(.subheadline.bold())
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
                    }
                    if loading {
                        ProgressView()
                    } else if let error {
                        ErrorPanel(message: error) { Task { await load() } }
                    } else if offset != nil {
                        Button("Show older outfits") { Task { await load() } }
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
