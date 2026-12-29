// Compile with the app's actual API client, model and token store. No production URL.
import Foundation

@main
struct BetaJourney {
    struct Failure: Error { let reason: String }
    static func require(_ ok: Bool, _ reason: String) throws {
        if !ok { throw Failure(reason: reason) }
    }

    static func main() async throws {
        let local = URL(string: "http://127.0.0.1:8472")!
        let store = InMemoryTokenStore()
        let api = APIClient(baseURL: local, tokenStore: store)
        let token = String(decoding: FileHandle.standardInput.readDataToEndOfFile(), as: UTF8.self)
        let auth = try await api.invite(token)
        store.save(auth.token)
        let initial = try await api.fit()
        try require(initial.profileSaved == false, "Fresh invite needs profile setup")
        let details = FitDetails(name: "Alex", tops: "M", waist: "32", shoes: "9")
        try require(try await api.saveFit(details) == details, "Profile save")
        let returning = try await APIClient(baseURL: local, tokenStore: store).fit()
        try require(returning.profileSaved == true && returning.details == details, "Profile on return")
        let matches = try await api.brands(query: "Studio")
        try require(matches.contains("Studio"), "First-time brand search")
        var brief = Brief.default
        brief.preferredBrands = ["Studio"]
        let first = try await api.createProfile(brief)
        let board = first.profileId
        brief.budgetGbp = 240
        let edit = try await api.updateBrief(boardId: board, brief: brief)
        try require(edit.brief.preferredBrands == ["Studio"] && edit.brief.budgetGbp == 240, "Edit")
        _ = try await api.createProfile(Brief(text: "Coastal layers"))
        _ = try await api.activate(board)
        let cards = try await api.deck(boardId: board)
        guard let card = cards.first else { throw Failure(reason: "Empty deck") }
        _ = try await api.swipe(itemId: card.id, liked: true, boardId: board)
        let result = try await api.outfits(count: 1, boardId: board)
        guard let original = result.outfits.first, let last = original.pieces.last else {
            throw Failure(reason: "No outfits")
        }
        let swapped = try await api.swap(outfitId: original.id, itemId: last.id, boardId: board)
        try require(!swapped.pieces.contains { $0.id == last.id }, "Swap")
        let outfit = try await api.outfit(id: original.id, boardId: board)
        _ = try await api.verdict(outfitId: outfit.id, verdict: "like", boardId: board)
        let quote = try await api.checkout(outfitId: outfit.id, boardId: board)
        try require(try await api.orders().isEmpty, "Preview created an order")
        guard let lines = quote.approvedLines(for: outfit) else { throw Failure(reason: "Quote") }
        let attempt = UUID().uuidString
        func submit() async throws -> TestOrder {
            try await api.confirmTestOrder(outfitId: outfit.id, boardId: board,
                                           confirmationId: attempt, lines: lines)
        }
        let order = try await submit()
        try require(try await submit().id == order.id, "Repeated submission")
        let resumed = APIClient(baseURL: local, tokenStore: store)
        func waitFor(_ status: String, line: Int = 0) async throws -> TestOrder {
            for _ in 0..<90 {
                let orders = try await resumed.orders()
                try require(orders.count == 1, "Duplicate orders")
                if let current = orders.first, current.lines.indices.contains(line), current.lines[line].status == status { return current }
                try await Task.sleep(nanoseconds: 500_000_000)
            }
            throw Failure(reason: "No update for \(status)")
        }
        let delivered = try await waitFor("delivered")
        let piece = delivered.lines[0]
        _ = try await resumed.orderAction(order: delivered, lineId: piece.id, action: "return")
        let refunded = try await waitFor("refunded")
        try require(refunded.totalPence == order.totalPence - piece.pricePence, "Incorrect refund")
        try require(refunded.history.count >= 7 && refunded.lines.count == 3, "Missing lines or events")
        let offered = try await waitFor("offered", line: 1)
        let revised = offered.totalIfAccepted(offered.lines[1])
        try require(offered.totalPence == refunded.totalPence, "Unapproved price change")
        let accepted = try await resumed.orderAction(order: offered, lineId: offered.lines[1].id, action: "accept")
        try require(accepted.totalPence == revised && accepted.lines[1].pricePence == 5995, "Replacement amount")
        let unavailable = try await waitFor("unavailable", line: 2)
        _ = try await resumed.orderAction(order: unavailable, lineId: unavailable.lines[2].id, action: "refund")
        let complete = try await waitFor("delivered", line: 1)
        try require(complete.lines[2].status == "refunded" && complete.totalPence == 5995, "Refund adjustment")
        try require(complete.lines[0].parcel != nil && complete.lines[1].parcel != nil &&
                    complete.lines[0].parcel != complete.lines[1].parcel, "Missing separate parcels")
        try require(complete.history.count == 15, "Incomplete history")
        _ = try await resumed.logout()
        print("Swift client passed signup, two styles, swipe, outfit, swap, retry, two parcels, return, replacement and refunds.")
    }
}
