import SwiftUI

struct OutfitsView: View {
    @Environment(AppState.self) private var state
    @State private var selectedItem: Item?
    @State private var safari: SafariTarget?
    @State private var checkoutSelection: CheckoutSelection?
    @State private var tapCount = 0
    @State private var showingOrders = false
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        VStack(spacing: 0) {
            ViewThatFits(in: .horizontal) {
                HStack {
                    sectionTitle.fixedSize()
                    Spacer()
                    ordersButton.fixedSize()
                }
                VStack(alignment: .leading) {
                    sectionTitle
                    ordersButton
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .padding(.horizontal, 18)
            .padding(.vertical, 8)
            Divider()
            outfitList
        }
        .background(QuenyaTheme.webPhone)
    }

    private var sectionTitle: some View {
        Text("Outfits")
            .font(.custom("Baskerville", size: 32, relativeTo: .title))
            .accessibilityAddTraits(.isHeader)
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
                    LoadingLabel(title: "Putting your looks together", dark: true)
                    SlowHint()
                    if state.outfits.isEmpty {
                        OutfitSkeletonCard()
                        OutfitSkeletonCard()
                    }
                    PillButton(
                        title: state.outfits.isEmpty ? "Build outfits" : "Build another set",
                        primary: state.outfits.isEmpty,
                        dark: true,
                        busy: state.busy.isBusy("outfits.build"),
                        action: {}
                    )
                    .frame(maxWidth: .infinity)
                } else if let error = state.outfitError {
                    ErrorPanel(message: error) { Task { await state.buildOutfits() } }
                } else if state.outfits.isEmpty {
                    VStack(alignment: .leading, spacing: 14) {
                        Text("No outfits yet. Swipe a few cards first, then build.")
                            .font(.system(size: 14))
                            .foregroundStyle(QuenyaTheme.webMuted)
                    PillButton(title: "Build outfits", primary: true, dark: true, busy: state.busy.isBusy("outfits.build")) {
                        Task { await state.buildOutfits() }
                    }
                    }
                    .padding(18)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(QuenyaTheme.webSurface, in: RoundedRectangle(cornerRadius: 20))
                }

                ForEach(state.outfits) { outfit in
                    outfitCard(outfit)
                }

                if !state.outfits.isEmpty && !state.outfitLoading {
                    PillButton(title: "Build another set", dark: true, busy: state.busy.isBusy("outfits.build")) {
                        Task { await state.buildOutfits() }
                    }
                    .frame(maxWidth: .infinity)
                    if state.busy.isBusy("outfits.build") { SlowHint() }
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
        .sheet(isPresented: $showingOrders) { OrderHistoryView() }
        .sheet(item: $selectedItem) { ItemDetailSheet(item: $0) }
        .sheet(item: $checkoutSelection) { selection in
            CheckoutSheetView(outfit: selection.outfit, boardId: selection.boardId)
        }
        .fullScreenCover(item: $safari) { target in SafariView(url: target.url) }
    }

    @ViewBuilder
    private func outfitCard(_ outfit: Outfit) -> some View {
        let keep = state.locked[outfit.id] ?? []
        VStack(alignment: .leading, spacing: 14) {
            HStack {
                Text(outfit.title)
                    .font(.custom("Baskerville", size: 27, relativeTo: .title2))
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                Spacer()
                Menu {
                    ForEach(state.boards) { board in
                        Button(board.label) { Task { _ = await state.activateFromStrip(board) } }
                    }
                    if state.canCreateStyle { Button("New style") { state.startNewStyle() } }
                } label: {
                    Image(systemName: "ellipsis").frame(width: 44, height: 44)
                }
                .accessibilityLabel("Change style board")
            }
            OutfitLayout(items: outfit.pieces, locked: keep) { selectedItem = $0 }
                .opacity(outfitActionBusy(outfit) ? 0.6 : 1)
            Divider()
            HStack {
                Text("Total " + gbp(outfit.totalGbp))
                    .font(.custom("TimesNewRomanPSMT", size: 29))
                    .minimumScaleFactor(0.7).lineLimit(1)
                Spacer()
                pieceMenu("Lock", outfit: outfit, locked: keep)
                pieceMenu("Swap", outfit: outfit, locked: keep)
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
            VStack(alignment: .leading, spacing: 3) {
                ForEach(outfit.pieces) { item in
                    Button {
                        if let url = URL(string: item.sourceUrl) { safari = SafariTarget(url: url) }
                    } label: {
                        HStack(alignment: .firstTextBaseline) {
                            Text(item.title).font(.system(size: 12)).lineLimit(1).underline(true, color: QuenyaTheme.webSoft)
                            Spacer(minLength: 6)
                            Text(item.source == "vinted" ? "Vinted" : item.source == "retail" ? "Retail" : item.source)
                                .font(.system(size: 10)).foregroundStyle(QuenyaTheme.webMuted)
                        }
                        .contentShape(Rectangle())
                        .foregroundStyle(QuenyaTheme.webText)
                    }
                    .buttonStyle(.plain)
                }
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
                if outfit.verdict == "like" {
                    verdictLabel("Saved", color: QuenyaTheme.webText, outlined: true)
                } else {
                    compactButton("Love it", primary: true, disabled: outfitActionBusy(outfit), busy: state.busy.isBusy("verdict.\(outfit.id)")) {
                        guard let styleId = state.activeBoard?.id else { return }
                        Task { await state.verdict(outfit, like: true, styleId: styleId) }
                    }
                }
            }
            Button {
                guard let boardId = state.activeBoard?.id else { return }
                checkoutSelection = CheckoutSelection(outfit: outfit, boardId: boardId)
            } label: {
                Text("Review test order · \(gbp(outfit.totalGbp))")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(QuenyaTheme.webText)
                    .frame(maxWidth: .infinity, minHeight: 48)
                    .background(QuenyaTheme.webSurface2, in: Capsule())
                    .overlay(Capsule().stroke(QuenyaTheme.webLine, lineWidth: 1))
            }
            .buttonStyle(.plain)
            .disabled(outfitActionBusy(outfit) || state.stockWarnings[outfit.id] != nil)
            ShareLink(item: shareText(outfit)) {
                Label("Share outfit", systemImage: "square.and.arrow.up")
                    .font(.system(size: 11, weight: .medium))
                    .foregroundStyle(QuenyaTheme.webText)
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .overlay(Capsule().stroke(QuenyaTheme.webLine, lineWidth: 1))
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
    let items: [Item]
    let locked: [String]
    let open: (Item) -> Void

    private var arranged: [Item] {
        let order = ["outerwear", "knitwear", "top", "shoes", "bottom", "bag", "accessory"]
        return items.sorted {
            (order.firstIndex(of: $0.tags?.slot ?? "") ?? order.count) <
            (order.firstIndex(of: $1.tags?.slot ?? "") ?? order.count)
        }
    }

    var body: some View {
        let pieces = arranged
        if pieces.count == 4, typeSize <= .xLarge,
           pieces[0].tags?.slot == "outerwear",
           ["knitwear", "top"].contains(pieces[1].tags?.slot ?? ""),
           pieces[2].tags?.slot == "shoes", pieces[3].tags?.slot == "bottom",
           pieces.allSatisfy({ $0.sizeWarning == nil }) {
            GeometryReader { geometry in
                let w = geometry.size.width
                let h = geometry.size.height
                ZStack(alignment: .topLeading) {
                    ForEach(0..<4, id: \.self) { index in
                        let rect = Self.frames[index]
                        let item = pieces[index]
                        Button { open(item) } label: {
                            GarmentImage(item: item)
                                .frame(width: w * rect.width, height: h * rect.height)
                                .rotationEffect(.degrees(index.isMultiple(of: 2) ? -5 : 5))
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(item.title + ", " + gbp(item.priceGbp))
                        .position(x: w * rect.midX, y: h * rect.midY)
                    }
                    ForEach(0..<4, id: \.self) { index in
                        let point = Self.labels[index]
                        let item = pieces[index]
                        Button { open(item) } label: {
                            caption(item)
                                .frame(width: w * 0.235, alignment: .leading)
                                .shadow(color: QuenyaTheme.cream, radius: 1)
                        }
                        .buttonStyle(.plain)
                        .position(x: w * point.x, y: h * point.y)
                        .accessibilityHidden(true)
                    }
                }
            }
            .aspectRatio(0.72, contentMode: .fit)
        } else {
            LazyVGrid(columns: [GridItem(
                .adaptive(minimum: typeSize.isAccessibilitySize ? 280 : 136, maximum: typeSize.isAccessibilitySize ? 420 : 240),
                spacing: 18, alignment: .topLeading
            )], spacing: 20) {
                ForEach(pieces) { item in
                    Button { open(item) } label: {
                        VStack(alignment: .leading, spacing: 6) {
                            // The image must not resize the row when its cutout finishes loading.
                            Color.clear
                                .aspectRatio(1.12, contentMode: .fit)
                                .overlay {
                                    GarmentImage(item: item)
                                        .padding(item.tags?.slot == "shoes" ? 12 : 3)
                                }
                                .overlay(alignment: .topTrailing) {
                                    if locked.contains(item.id) {
                                        Image(systemName: "lock.fill")
                                            .font(.caption)
                                            .padding(6)
                                            .background(QuenyaTheme.webSurface, in: Circle())
                                            .accessibilityLabel("Locked")
                                    }
                                }
                            caption(item, grid: true)
                        }.contentShape(Rectangle()).accessibilityElement(children: .combine)
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    @Environment(\.dynamicTypeSize) private var typeSize

    // Normalized frames for outer layer, knit, shoes and trousers.
    private static let frames = [
        CGRect(x: 0.01, y: 0.095, width: 0.50, height: 0.49),
        CGRect(x: 0.46, y: 0.15, width: 0.44, height: 0.33),
        CGRect(x: 0.04, y: 0.73, width: 0.40, height: 0.22),
        CGRect(x: 0.43, y: 0.48, width: 0.37, height: 0.51)
    ]
    private static let labels = [
        CGPoint(x: 0.50, y: 0.077), CGPoint(x: 0.88, y: 0.115),
        CGPoint(x: 0.19, y: 0.66), CGPoint(x: 0.88, y: 0.585)
    ]

    private func caption(_ item: Item, grid: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            if !grid && locked.contains(item.id) { Image(systemName: "lock.fill").font(.caption) }
            if grid && !typeSize.isAccessibilitySize {
                Text(item.title).lineLimit(2, reservesSpace: true)
            } else {
                Text(item.title).lineLimit(typeSize.isAccessibilitySize ? nil : 2)
            }
            Text(gbp(item.priceGbp)).font(.custom("TimesNewRomanPSMT", size: 21))
            if let warning = item.sizeWarning {
                Text(warning).font(.caption).foregroundStyle(QuenyaTheme.rust)
            }
        }
        .font(.custom("Baskerville", size: 17))
        .multilineTextAlignment(.leading)
    }
}
