import SwiftUI

func matchesOrderSearch(_ query: String, orderID: String, titles: [String]) -> Bool {
    let term = query.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !term.isEmpty else { return true }
    let identifierQuery = term.hasPrefix("#") ? String(term.dropFirst()) : term
    return orderID.localizedCaseInsensitiveContains(identifierQuery)
        || String(orderID.suffix(8)).localizedCaseInsensitiveContains(identifierQuery)
        || titles.contains { $0.localizedCaseInsensitiveContains(term) }
}

struct CheckoutSelection: Identifiable {
    let outfit: Outfit
    let boardId: String
    var id: String { outfit.id }
}

struct CheckoutSheetView: View {
    @Environment(AppState.self) private var state
    @Environment(\.dismiss) private var dismiss
    let outfit: Outfit
    let boardId: String
    @State private var preview: Checkout?
    @State private var order: TestOrder?
    @State private var issue: String?
    @State private var busy = false
    @State private var repeatOf: String?
    @State private var previous = false
    @State private var swapCandidate: Item?

    private var current: Outfit {
        state.outfits.first(where: { $0.id == outfit.id }) ?? outfit
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    Text(order == nil ? current.title : previous ? "Already ordered" : "Test order confirmed")
                        .font(.custom("Baskerville", size: 34, relativeTo: .title))
                    Text("Simulation only. No payment, purchases or deliveries.")
                        .font(.subheadline.weight(.medium)).foregroundStyle(QuenyaTheme.accent)
                    if let order {
                        OrderCard(order: order) { self.order = $0 }
                        if previous {
                            PillButton(title: "Review a separate test order", fullWidth: true) {
                                repeatOf = order.id
                                self.order = nil
                                Task { await load() }
                            }
                        }
                    } else {
                        if let preview { review(preview) }
                        else if issue == nil { LoadingLabel(title: "Checking sizes and prices") }
                        if let issue { ErrorPanel(message: issue, retry: { Task { await load() } }) }
                    }
                }
                .padding(20).quenyaPage()
            }
            .background(QuenyaTheme.canvas)
            .foregroundStyle(QuenyaTheme.ink)
            .navigationTitle("Test checkout").navigationBarTitleDisplayMode(.inline)
            .toolbar { Button("Done") { dismiss() }.disabled(busy) }
            .interactiveDismissDisabled(busy)
            .task { await load() }
            .confirmationDialog("Replace this piece in your outfit?", isPresented: Binding(
                get: { swapCandidate != nil }, set: { if !$0 { swapCandidate = nil } }
            ), titleVisibility: .visible, presenting: swapCandidate) { piece in
                Button("Replace \(piece.productName)") { Task { await swap(piece) } }
                Button("Cancel", role: .cancel) {}
            } message: { _ in
                Text("We’ll update the outfit and check the new sizes and total before you confirm.")
            }
        }
    }

    @ViewBuilder private func review(_ quote: Checkout) -> some View {
        if repeatOf != nil {
            Text("This is a separate test order. Your earlier order will stay in History.")
                .font(.subheadline.weight(.medium))
        }
        ForEach(quote.lines) { line in
            let piece = current.pieces.first { $0.id == line.itemId }
            HStack(spacing: 12) {
                if let piece {
                    GarmentImage(item: piece, pixelBucket: 400)
                        .frame(width: 60, height: 78).clipShape(RoundedRectangle(cornerRadius: 8))
                        .accessibilityHidden(true)
                }
                VStack(alignment: .leading, spacing: 4) {
                    Text(line.title).font(.subheadline.weight(.medium))
                    Text(line.source).font(.caption).foregroundStyle(QuenyaTheme.muted)
                    if let approved = line.confirmation {
                        Text("Size \(approved.size)").font(.footnote)
                    } else {
                        Text(line.size.map { "Size \($0) unconfirmed" } ?? "Size unconfirmed")
                            .font(.footnote).foregroundStyle(QuenyaTheme.accent)
                        if let piece {
                            let locked = state.locked[outfit.id]?.contains(piece.id) == true
                            Button(locked ? "Unlock and swap" : "Swap piece") { swapCandidate = piece }
                                .frame(minHeight: 44).disabled(busy)
                                .accessibilityLabel("Swap \(line.title)")
                        }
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
        LabeledContent("Delivery") { Text("£0").foregroundStyle(QuenyaTheme.ink) }
        LabeledContent("Service fee") { Text("£0").foregroundStyle(QuenyaTheme.ink) }
        Divider()
        LabeledContent("Total") { Text(gbp(quote.totalGbp)).monospacedDigit().foregroundStyle(QuenyaTheme.ink) }
            .font(.title3.bold())
        if let lines = quote.approvedLines(for: current) {
            if quote.totalGbp != current.totalGbp {
                Text("The total changed from \(gbp(current.totalGbp)) to \(gbp(quote.totalGbp)). Review it before confirming.")
            }
            Text("Test order only · No payment or delivery").font(.footnote)
                .foregroundStyle(QuenyaTheme.softInk)
            PillButton(title: repeatOf == nil ? "Confirm test order" : "Confirm another test order",
                       primary: true, busy: busy, fullWidth: true) {
                Task { await confirm(lines) }
            }
        } else {
            Text("Every piece needs a confirmed size and price. Recheck the look or swap the affected piece.")
            Button("Check again") { Task { await load() } }.disabled(busy).frame(minHeight: 44)
        }
    }

    private func swap(_ item: Item) async {
        guard !busy, state.activeBoard?.id == boardId else { return }
        busy = true
        issue = nil
        let replaced = await state.swapOutfit(current, item: item, styleId: boardId)
        busy = false
        guard replaced else {
            issue = state.busy.error("outfit.\(outfit.id).swap.\(item.id)") ?? "Couldn’t replace this piece."
            return
        }
        repeatOf = nil
        await load()
    }

    private func load() async {
        guard !busy, order == nil else { return }
        preview = nil
        issue = nil
        busy = true
        defer { busy = false }
        do {
            let quote = try await state.api.checkout(
                outfitId: outfit.id,
                boardId: boardId,
                repeatOf: repeatOf
            )
            if let receipt = quote.existingOrder, receipt.id != repeatOf {
                previous = true
                order = receipt
            } else {
                repeatOf = quote.existingOrder?.id
                preview = quote
            }
        } catch { if !Task.isCancelled { issue = error.localizedDescription } }
    }

    private func confirm(_ lines: [ApprovedPiece]) async {
        guard !busy, let user = state.user, order == nil else { return }
        busy = true
        issue = nil
        defer { busy = false }
        let attempt = Checkout.attemptId(userId: user.id, boardId: boardId, outfitId: outfit.id,
                                         lines: lines, repeatOf: repeatOf)
        do {
            let receipt = try await state.api.confirmTestOrder(outfitId: outfit.id, boardId: boardId,
                confirmationId: attempt, lines: lines, repeatOf: repeatOf)
            previous = false
            order = receipt
        } catch {
            preview = nil
            issue = error.localizedDescription
        }
    }
}

struct OrderHistoryView: View {
    @Environment(AppState.self) private var state
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scenePhase
    @State private var search = ""
    @State private var visibleCount = 10
    @State private var orders: [TestOrder] = []
    private var matches: [TestOrder] {
        let term = search.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !term.isEmpty else { return orders }
        return orders.filter { order in
            matchesOrderSearch(term, orderID: order.id, titles: order.lines.map(\.title))
        }
    }
    @State private var issue: String?
    @State private var loading = false

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 20) {
                    Label("Simulation only. No payments or deliveries.", systemImage: "info.circle")
                        .font(.footnote).foregroundStyle(QuenyaTheme.muted)
                    if let issue { ErrorPanel(message: issue, retry: { Task { await load() } }) }
                    if loading { LoadingLabel(title: "Checking your orders") }
                    else if issue == nil && orders.isEmpty {
                        VStack(spacing: 14) {
                            Image(systemName: "shippingbox").font(.largeTitle)
                            H3(text: "No test orders yet")
                            Text("Review an outfit and confirm a test order to track it here.")
                                .font(.body).foregroundStyle(QuenyaTheme.muted)
                            if case .profile = state.presentedSheet {
                                PillButton(title: "Back to Profile", primary: true) { dismiss() }
                            } else {
                                PillButton(title: "Back to outfits", primary: true) { dismiss() }
                            }
                        }
                        .multilineTextAlignment(.center)
                        .frame(maxWidth: .infinity).padding(.top, 64)
                    }
                    if orders.count > 1 || !search.isEmpty {
                        TextField("Order ID or piece", text: $search)
                            .textFieldStyle(.roundedBorder).autocorrectionDisabled()
                            .onChange(of: search) { _, _ in visibleCount = 10 }
                        if matches.isEmpty { Text("No matching orders.") }
                    }
                    ForEach(matches.prefix(visibleCount)) { order in
                        OrderCard(order: order) { updated in
                            if let index = orders.firstIndex(where: { $0.id == updated.id }) {
                                orders[index] = updated
                            }
                        }
                        Divider()
                    }
                    if visibleCount < matches.count {
                        Button("Show more orders") { visibleCount += 10 }.frame(minHeight: 44)
                    }
                }.padding(20).quenyaPage()
            }
            .background(QuenyaTheme.canvas)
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

private func orderDate(_ value: String, includeTime: Bool = false) -> String {
    let fractional = Date.ISO8601FormatStyle(includingFractionalSeconds: true)
    guard let date = (try? fractional.parse(value)) ?? (try? Date.ISO8601FormatStyle().parse(value))
    else { return value }
    return date.formatted(date: .abbreviated, time: includeTime ? .shortened : .omitted)
}

private struct OrderCard: View {
    @Environment(AppState.self) private var state
    let order: TestOrder
    let update: (TestOrder) -> Void
    @State private var busy = false
    @State private var issue: String?
    @State private var pending: Decision?

    private struct Decision: Identifiable {
        let action: String
        let title: String
        let message: String
        let order: TestOrder
        let line: TestOrder.Line
        var id: String { action + line.id }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Order #\(order.id.suffix(8))").font(.headline)
                .contextMenu {
                    Button("Copy order ID", systemImage: "doc.on.doc") { UIPasteboard.general.string = order.id }
                }
            Text(orderDate(order.createdAt)).font(.caption).foregroundStyle(QuenyaTheme.muted)
            ForEach(order.lines) { line in
                Divider()
                lineDetails(line)
            }
            if busy { ProgressView() }
            if let issue { Text(issue).foregroundStyle(QuenyaTheme.accent) }
            LabeledContent("Order total") {
                Text(gbp(Double(order.totalPence) / 100)).foregroundStyle(QuenyaTheme.ink)
            }.font(.headline)
            DisclosureGroup("Order history") {
                ForEach(Array(order.history.enumerated()), id: \.offset) { _, event in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(event.message)
                        Text(orderDate(event.at, includeTime: true)).foregroundStyle(QuenyaTheme.muted)
                    }.font(.footnote).frame(maxWidth: .infinity, alignment: .leading).padding(.vertical, 6)
                }
            }
        }
        .foregroundStyle(QuenyaTheme.ink)
        .confirmationDialog(pending?.title ?? "", isPresented: Binding(
            get: { pending != nil }, set: { if !$0 { pending = nil } }
        ), titleVisibility: .visible, presenting: pending) { request in
            Button("Confirm") { Task { await apply(request) } }
            Button("Cancel", role: .cancel) {}
        } message: { request in Text(request.message) }
    }

    @ViewBuilder private func lineDetails(_ line: TestOrder.Line) -> some View {
        let price = gbp(Double(line.pricePence) / 100)
        let refunded = line.status == "refunded"
        LabeledContent(line.title) {
            Text(refunded ? "−\(price) credit" : price).foregroundStyle(QuenyaTheme.ink)
        }.font(.body.weight(.medium)).monospacedDigit()
        Text("\(line.source) · Size \(line.size) · \(pretty(line.status))").font(.subheadline)
        if let parcel = line.parcel { Text("Parcel \(parcel)").font(.footnote) }
        if line.status == "offered", let alternative = line.replacement {
            Text("Replacement offered").font(.headline)
            HStack {
                if let path = alternative.imageUrl, URL(string: path)?.scheme == "https" {
                    RemoteImage(path: path, contentMode: .fit).frame(width: 68, height: 84)
                }
                VStack(alignment: .leading, spacing: 6) {
                    Text("\(alternative.title) · Size \(alternative.size) · \(gbp(Double(alternative.pricePence) / 100))")
                    Text([alternative.source, alternative.condition].compactMap { $0 }.joined(separator: " · "))
                        .font(.subheadline).foregroundStyle(QuenyaTheme.muted)
                    if let path = alternative.sourceUrl, let url = URL(string: path), url.scheme == "https" {
                        Link("View listing", destination: url)
                    }
                }
            }
            if let revised = order.totalIfAccepted(line) {
                let total = gbp(Double(revised) / 100)
                LabeledContent("Total if accepted") { Text(total).foregroundStyle(QuenyaTheme.ink) }
                decision("Accept replacement", "accept", line,
                         "Replace \(line.title) with \(alternative.title)? Your new test order total will be \(total).")
            }
        }
        if ["offered", "unavailable"].contains(line.status) {
            decision("Refund this piece", "refund", line, "Remove \(line.title) and credit \(price) to this test order?")
        } else if line.status == "delivered" {
            decision("Request a return", "return", line, "Request a test return for \(line.title)? No parcel needs to be sent.")
        } else if line.status == "return_requested" {
            Text("Return requested · \(price) pending. Nothing to post. Your test refund follows after the team marks this piece received.")
                .font(.footnote).foregroundStyle(QuenyaTheme.muted)
        } else if line.status == "returned" {
            Text("Return received. The team will process your test refund.").font(.footnote)
        }
    }

    private func decision(_ title: String, _ action: String, _ line: TestOrder.Line, _ message: String) -> some View {
        PillButton(title: title, disabled: busy || !order.simulated) {
            pending = Decision(action: action, title: title, message: message, order: order, line: line)
        }
        .accessibilityHint(line.title)
    }

    private func apply(_ request: Decision) async {
        guard !busy else { return }
        busy = true
        issue = nil
        defer { busy = false }
        do {
            update(try await state.api.orderAction(order: request.order, lineId: request.line.id, action: request.action))
        } catch {
            issue = error.localizedDescription
            if let latest = try? await state.api.orders().first(where: { $0.id == order.id }) {
                update(latest)
            }
        }
    }
}
