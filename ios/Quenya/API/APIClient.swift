import Foundation
#if DEBUG
import os

private let apiLogger = Logger(subsystem: "uk.co.quenya.app", category: "api")
#endif

struct APIError: Error, LocalizedError {
    let status: Int
    let message: String
    let requestIds: [String]
    let terminalOutfitJobFailure: Bool

    init(
        status: Int,
        message: String,
        requestIds: [String],
        terminalOutfitJobFailure: Bool = false
    ) {
        self.status = status
        self.message = message
        self.requestIds = requestIds
        self.terminalOutfitJobFailure = terminalOutfitJobFailure
    }

    var errorDescription: String? { message }
}

final class APIClient {
    let baseURL: URL
    let tokenStore: TokenStore
    let session: URLSession
    var onUnauthorized: (() -> Void)?
    private let encoder: JSONEncoder
    private let decoder: JSONDecoder
    #if DEBUG
    private(set) var lastDecodeWasMainThread: Bool?
    #endif

    init(baseURL: URL, tokenStore: TokenStore, session: URLSession = .shared) {
        self.baseURL = baseURL
        self.tokenStore = tokenStore
        self.session = session
        encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
    }

    func resolve(_ string: String?) -> URL? {
        guard let string, !string.isEmpty else { return nil }
        if let url = URL(string: string), let scheme = url.scheme?.lowercased(),
           ["http", "https"].contains(scheme), url.host != nil {
            return url
        }
        guard string.hasPrefix("/") else { return nil }
        return URL(string: string, relativeTo: baseURL)?.absoluteURL
    }

    func invite(_ token: String) async throws -> AuthResult {
        try await post("/api/auth/invite", body: InviteBody(token: token))
    }

    func signInOptions() async throws -> SignInOptions { try await get("/api/auth/options") }
    func exchange(_ code: LoginCode) async throws -> AuthResult {
        try await post("/api/auth/exchange", body: code)
    }
    func connect(_ code: LoginCode) async throws {
        let _: [String: Bool] = try await post("/api/account/connect", body: code)
    }
    func fit() async throws -> FitProfile { try await get("/api/account/fit") }
    func saveFit(_ details: FitDetails) async throws -> FitDetails {
        try await put("/api/account/fit", body: details)
    }
    func photo(_ slot: FitSlot) async throws -> Data {
        try await request(path: "/api/account/photos/" + slot.rawValue, method: "GET")
    }
    func changePhoto(_ slot: FitSlot, jpeg: Data?) async throws {
        var req = try makeRequest(path: "/api/account/photos/" + slot.rawValue,
                                  method: jpeg == nil ? "DELETE" : "PUT")
        req.setValue("image/jpeg", forHTTPHeaderField: "Content-Type")
        req.httpBody = jpeg
        _ = try await send(req, as: Data.self)
    }

    func me() async throws -> User { try await get("/api/me") }
    func logout() async throws -> [String: Bool] { try await postEmpty("/api/auth/logout") }
    func reset() async throws -> [String: Bool] { try await postEmpty("/api/reset") }
    func deleteAccount() async throws -> [String: Bool] { try await postEmpty("/api/account/delete") }

    func createProfile(_ brief: Brief, newBoard: Bool = true) async throws -> ProfileResult {
        try await post("/api/profile", body: CreateProfileBody(brief: brief, newBoard: newBoard))
    }

    func updateBrief(boardId: String, brief: Brief) async throws -> ProfileResult {
        try await put("/api/boards/\(escaped(boardId))/brief", body: BriefBody(brief: brief))
    }

    func allowances() async throws -> BetaAllowances { try await get("/api/allowances") }

    func boards() async throws -> [Board] { try await get("/api/boards") }
    func activate(_ id: String) async throws -> BoardEnvelope {
        try await postEmpty("/api/boards/\(escaped(id))/activate")
    }

    func deck(n: Int = 10, boardId: String? = nil, excludeIds: [String] = []) async throws -> [Item] {
        var query = URLComponents()
        query.path = "/api/deck"
        query.queryItems = [URLQueryItem(name: "n", value: String(n))]
        if let boardId { query.queryItems?.append(URLQueryItem(name: "board_id", value: boardId)) }
        query.queryItems?.append(contentsOf: excludeIds.prefix(64).map { URLQueryItem(name: "exclude_ids", value: $0) })
        let data = try await request(path: query.string ?? "/api/deck", method: "GET")
        if let items = try? decoder.decode([Item].self, from: data) { return items }
        return try decoder.decode(ItemList.self, from: data).items
    }

    func swipe(itemId: String, liked: Bool, boardId: String? = nil) async throws -> SwipeResult {
        try await post(
            "/api/swipe",
            body: SwipeBody(itemId: itemId, liked: liked, boardId: boardId)
        )
    }

    func updateTaste(boardId: String? = nil) async throws -> TasteVersion {
        guard let boardId else { return try await postEmpty("/api/taste/update") }
        return try await post(
            "/api/taste/update",
            body: TasteUpdateBody(boardId: boardId)
        )
    }

    func taste(boardId: String? = nil) async throws -> TasteState {
        let boardQuery = boardId.map { "?board_id=\(escaped($0))" } ?? ""
        return try await get("/api/taste\(boardQuery)")
    }

    func outfits(
        count: Int,
        lockedIds: [String] = [],
        excludeIds: [String] = [],
        boardId: String? = nil,
        actionId: String = UUID().uuidString
    ) async throws -> OutfitsResponse {
        let acceptedData = try await postData(
            "/api/outfits/jobs",
            body: OutfitRequestBody(
                actionId: actionId,
                count: count,
                lockedIds: lockedIds,
                excludeIds: excludeIds,
                boardId: boardId
            )
        )
        guard
            let accepted = try JSONSerialization.jsonObject(with: acceptedData) as? [String: Any],
            let jobId = accepted["job_id"] as? String
        else {
            throw APIError(status: 502, message: "Invalid outfit job response.", requestIds: [])
        }

        let deadline = Date().addingTimeInterval(5 * 60)
        while Date() < deadline {
            let delay = min(1.5, deadline.timeIntervalSinceNow)
            guard delay > 0 else { break }
            try await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
            guard Date() < deadline else { break }
            let statusData = try await request(
                path: "/api/outfits/jobs/\(escaped(jobId))",
                method: "GET"
            )
            guard let status = try JSONSerialization.jsonObject(with: statusData) as? [String: Any] else {
                throw APIError(status: 502, message: "Invalid outfit job response.", requestIds: [])
            }
            switch status["status"] as? String {
            case "done":
                guard let result = status["result"] else {
                    throw APIError(status: 502, message: "Invalid outfit job result.", requestIds: [])
                }
                let resultData = try JSONSerialization.data(
                    withJSONObject: result,
                    options: [.fragmentsAllowed]
                )
                return try decoder.decode(OutfitsResponse.self, from: resultData)
            case "error":
                let error = status["error"] as? [String: Any] ?? [:]
                let statusCode = error["status_code"] as? Int ?? 500
                let detail = error["detail"] ?? "Outfit generation failed"
                let errorData = try JSONSerialization.data(
                    withJSONObject: ["detail": detail],
                    options: [.fragmentsAllowed]
                )
                throw apiError(
                    data: errorData,
                    status: statusCode,
                    terminalOutfitJobFailure: true
                )
            default:
                continue
            }
        }
        throw APIError(
            status: 504,
            message: "Outfits are still being made",
            requestIds: []
        )
    }

    func swap(
        outfitId: String,
        itemId: String,
        excludeIds: [String] = [],
        boardId: String? = nil
    ) async throws -> Outfit {
        let data = try await postData(
            "/api/outfits/\(escaped(outfitId))/swap",
            body: SwapBody(
                itemId: itemId,
                excludeIds: Array(excludeIds.suffix(300)),
                boardId: boardId
            )
        )
        if let wrapped = try? decoder.decode(OutfitEnvelope.self, from: data) {
            return wrapped.outfit
        }
        return try decoder.decode(Outfit.self, from: data)
    }

    func bookmark(_ id: String, board: String, saved: Bool) async throws {
        var url = URLComponents()
        url.percentEncodedPath = "/api/outfits/\(escaped(id))/bookmark"
        url.queryItems = [URLQueryItem(name: "board_id", value: board),
                          URLQueryItem(name: "saved", value: String(saved))]
        let response: [String: Bool] = try await put(url.string ?? url.path, body: EmptyBody())
        guard response["bookmarked"] == saved else { throw URLError(.badServerResponse) }
    }

    func verdict(
        outfitId: String,
        verdict: String,
        reason: String? = nil,
        boardId: String? = nil
    ) async throws -> VerdictResult {
        try await post(
            "/api/outfits/\(escaped(outfitId))/verdict",
            body: VerdictBody(verdict: verdict, reason: reason, boardId: boardId)
        )
    }

    func suggestCorrection(itemId: String, note: String) async throws {
        struct Suggestion: Encodable { let itemId: String; let note: String }
        let _: [String: Bool] = try await post("/api/account/listing-suggestions",
                                               body: Suggestion(itemId: itemId, note: note))
    }

    func correctTags(itemId: String, note: String) async throws -> TagCorrectionResult {
        try await post("/api/items/\(escaped(itemId))/correct-tags", body: NoteBody(note: note))
    }

    func upload(jpegData: Data) async throws -> UploadResult {
        let boundary = "Quenya-\(UUID().uuidString)"
        var body = Data()
        body.appendUTF8("--\(boundary)\r\n")
        body.appendUTF8("Content-Disposition: form-data; name=\"file\"; filename=\"photo.jpg\"\r\n")
        body.appendUTF8("Content-Type: image/jpeg\r\n\r\n")
        body.append(jpegData)
        body.appendUTF8("\r\n--\(boundary)--\r\n")
        var request = URLRequest(url: baseURL.appending(path: "/api/uploads"))
        request.httpMethod = "POST"
        request.timeoutInterval = 120
        request.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        request.httpBody = body
        try addAuthorization(to: &request)
        return try await send(request, as: UploadResult.self)
    }

    func assignUpload(uploadId: String, boardId: String?, label: String? = nil) async throws -> AssignmentResult {
        try await post(
            "/api/uploads/\(escaped(uploadId))/assign",
            body: AssignUploadBody(boardId: boardId, label: label)
        )
    }

    func search(q: String) async throws -> [Item] {
        var components = URLComponents(url: baseURL.appending(path: "/api/search"), resolvingAgainstBaseURL: false)
        components?.queryItems = [URLQueryItem(name: "q", value: q), URLQueryItem(name: "limit", value: "20")]
        guard let url = components?.url else {
            throw APIError(status: 0, message: "Can't reach the Quenya API.", requestIds: [])
        }
        return try await decodeItemList(request(url: url, method: "GET"))
    }

    func searchLive(q: String) async throws -> [Item] {
        let data = try await postData("/api/search/live", body: SearchBody(q: q))
        if let wrapped = try? decoder.decode(ItemList.self, from: data) { return wrapped.items }
        return try decoder.decode([Item].self, from: data)
    }

    func outfitHistory(boardId: String, offset: Int) async throws -> OutfitHistoryPage {
        try await get("/api/outfits/history?board_id=\(escaped(boardId))&offset=\(offset)")
    }

    func modelPreview(outfit: Outfit, boardId: String) async throws -> Data {
        try await postData("/api/outfits/\(escaped(outfit.id))/preview?board_id=\(escaped(boardId))",
                           body: outfit.pieces.map(\.id))
    }

    func outfit(id: String, boardId: String) async throws -> Outfit {
        try await get("/api/outfits/\(escaped(id))?board_id=\(escaped(boardId))")
    }

    func brands(query: String) async throws -> [String] {
        struct Matches: Decodable { let brands: [String] }
        var url = URLComponents()
        url.path = "/api/brands"
        url.queryItems = [URLQueryItem(name: "q", value: query), URLQueryItem(name: "limit", value: "8")]
        let result: Matches = try await get(url.string ?? url.path)
        return result.brands
    }

    func orders() async throws -> [TestOrder] {
        struct Orders: Decodable { let orders: [TestOrder] }
        let result: Orders = try await get("/api/test-orders")
        return result.orders.filter(\.simulated)
    }

    func confirmTestOrder(outfitId: String, boardId: String, confirmationId: String,
                          lines: [ApprovedPiece], repeatOf: String? = nil) async throws -> TestOrder {
        struct Confirmation: Encodable {
            let outfitId: String
            let boardId: String
            let confirmationId: String
            let lines: [ApprovedPiece]
            let repeatOf: String?
        }
        return try await post("/api/test-orders", body: Confirmation(
            outfitId: outfitId, boardId: boardId, confirmationId: confirmationId, lines: lines, repeatOf: repeatOf
        ))
    }

    func orderAction(order: TestOrder, lineId: String, action: String) async throws -> TestOrder {
        struct Decision: Encodable {
            let version: Int
            let lineId: String
            let action: String
        }
        return try await post("/api/test-orders/\(escaped(order.id))/actions",
                              body: Decision(version: order.version, lineId: lineId, action: action))
    }

    func checkout(
        outfitId: String,
        boardId: String? = nil,
        repeatOf: String? = nil
    ) async throws -> Checkout {
        try await post(
            "/api/checkout",
            body: CheckoutBody(outfitId: outfitId, boardId: boardId, repeatOf: repeatOf)
        )
    }
    func stats() async throws -> [TaskStats] { try await get("/api/model/stats") }
    func core() async throws -> CoreProfile { try await get("/api/core") }
    func correctRoute(routeId: String, boardId: String?, label: String? = nil) async throws -> RouteCorrectionResult {
        try await post("/api/route/\(escaped(routeId))/correct", body: CorrectRouteBody(boardId: boardId, label: label))
    }
    func rename(id: String, label: String) async throws -> BoardEnvelope {
        try await patch("/api/boards/\(escaped(id))", body: RenameBody(label: label))
    }

    private func decodeItemList(_ data: Data) throws -> [Item] {
        if let items = try? decoder.decode([Item].self, from: data) { return items }
        return try decoder.decode(ItemList.self, from: data).items
    }

    private func get<T: Decodable>(_ path: String) async throws -> T {
        try await send(try makeRequest(path: path, method: "GET"), as: T.self)
    }

    private func post<T: Decodable, Body: Encodable>(_ path: String, body: Body) async throws -> T {
        try await send(try makeRequest(path: path, method: "POST", body: body), as: T.self)
    }

    private func postEmpty<T: Decodable>(_ path: String) async throws -> T {
        try await send(try makeRequest(path: path, method: "POST"), as: T.self)
    }

    private func put<T: Decodable, Body: Encodable>(_ path: String, body: Body) async throws -> T {
        try await send(try makeRequest(path: path, method: "PUT", body: body), as: T.self)
    }

    private func patch<T: Decodable, Body: Encodable>(_ path: String, body: Body) async throws -> T {
        try await send(try makeRequest(path: path, method: "PATCH", body: body), as: T.self)
    }

    private func postData<Body: Encodable>(_ path: String, body: Body) async throws -> Data {
        try await send(try makeRequest(path: path, method: "POST", body: body), as: Data.self)
    }

    private func request(path: String, method: String) async throws -> Data {
        try await send(try makeRequest(path: path, method: method), as: Data.self)
    }

    private func request(url: URL, method: String) async throws -> Data {
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.timeoutInterval = 120
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        try addAuthorization(to: &request)
        return try await send(request, as: Data.self)
    }

    private func makeRequest(path: String, method: String) throws -> URLRequest {
        try makeRequest(path: path, method: method, body: Optional<EmptyBody>.none)
    }

    private func makeRequest<Body: Encodable>(path: String, method: String, body: Body?) throws -> URLRequest {
        guard let url = URL(string: path, relativeTo: baseURL)?.absoluteURL else {
            throw APIError(status: 0, message: "Can't reach the Quenya API.", requestIds: [])
        }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.timeoutInterval = 120
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let body {
            request.httpBody = try encoder.encode(body)
        }
        try addAuthorization(to: &request)
        return request
    }

    private func addAuthorization(to request: inout URLRequest) throws {
        if let token = tokenStore.token() {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
    }

    private func send<T: Decodable>(_ request: URLRequest, as type: T.Type) async throws -> T {
        #if DEBUG
        let method = request.httpMethod ?? "GET"
        let path = request.url.map { $0.path + ($0.query.map { "?\($0)" } ?? "") } ?? ""
        apiLogger.debug("\(method, privacy: .public) \(path, privacy: .public)")
        #endif

        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            if error is CancellationError || (error as? URLError)?.code == .cancelled || Task.isCancelled {
                throw CancellationError()
            }
            let timedOut = (error as? URLError)?.code == .timedOut
            throw APIError(
                status: 0,
                message: timedOut ? "The request timed out." : "Can't reach the Quenya API.",
                requestIds: []
            )
        }
        guard let http = response as? HTTPURLResponse else {
            throw APIError(status: 0, message: "Can't reach the Quenya API.", requestIds: [])
        }
        guard (200..<300).contains(http.statusCode) else {
            if http.statusCode == 401, request.value(forHTTPHeaderField: "Authorization") != nil {
                tokenStore.clear()
                onUnauthorized?()
            }
            throw apiError(data: data, status: http.statusCode)
        }
        if type == Data.self, let value = data as? T { return value }
        #if DEBUG
        lastDecodeWasMainThread = Self.isMainThread()
        #endif
        return try decoder.decode(type, from: data)
    }

    #if DEBUG
    private static func isMainThread() -> Bool {
        Thread.isMainThread
    }
    #endif

    private func apiError(
        data: Data,
        status: Int,
        terminalOutfitJobFailure: Bool = false
    ) -> APIError {
        let root = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        let detail: Any?
        if let root, let value = root["detail"] {
            detail = value
        } else {
            detail = root.map { $0 as Any }
        }
        var message = "Request failed (\(status))"
        var requestIds: [String] = []
        if let text = detail as? String {
            message = text
        } else if let object = detail as? [String: Any] {
            message = object["error"] as? String ?? message
            requestIds = object["request_ids"] as? [String] ?? []
        }
        return APIError(
            status: status,
            message: message,
            requestIds: requestIds,
            terminalOutfitJobFailure: terminalOutfitJobFailure
        )
    }

    private func escaped(_ value: String) -> String {
        value.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed.subtracting(CharacterSet(charactersIn: "/"))) ?? value
    }
}

private struct EmptyBody: Encodable {}
private struct InviteBody: Encodable { var token: String }
private struct CreateProfileBody: Encodable { var brief: Brief; var newBoard: Bool }
private struct BriefBody: Encodable { var brief: Brief }
private struct SwipeBody: Encodable { var itemId: String; var liked: Bool; var boardId: String? }
private struct TasteUpdateBody: Encodable { var boardId: String }
private struct OutfitRequestBody: Encodable {
    var actionId: String
    var count: Int
    var lockedIds: [String]
    var excludeIds: [String]
    var boardId: String?
}
private struct SwapBody: Encodable { var itemId: String; var excludeIds: [String]; var boardId: String? }
private struct VerdictBody: Encodable { var verdict: String; var reason: String?; var boardId: String? }
private struct NoteBody: Encodable { var note: String }
private struct SearchBody: Encodable { var q: String }
private struct CheckoutBody: Encodable {
    var outfitId: String
    var boardId: String?
    var repeatOf: String?
}
private struct RenameBody: Encodable { var label: String }

private struct AssignUploadBody: Encodable {
    var boardId: String?
    var label: String?

    enum CodingKeys: String, CodingKey { case boardId, label }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(boardId, forKey: .boardId)
        try container.encodeIfPresent(label, forKey: .label)
    }
}

private struct CorrectRouteBody: Encodable {
    var boardId: String?
    var label: String?

    enum CodingKeys: String, CodingKey { case boardId, label }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(boardId, forKey: .boardId)
        try container.encodeIfPresent(label, forKey: .label)
    }
}

private struct ItemList: Decodable { var items: [Item] }
private struct OutfitEnvelope: Decodable { var outfit: Outfit }
struct BoardEnvelope: Decodable { var board: Board }
struct BetaAllowance: Decodable {
    var remaining: Int
    let limit: Int
    let resetsAt: String

    var date: Date? { ISO8601DateFormatter().date(from: resetsAt) }
    var resetLabel: String {
        date?.formatted(.dateTime.weekday(.wide).hour().minute()) ?? "the next reset"
    }
}

struct BetaAllowances: Decodable {
    var swipes: BetaAllowance
    var outfits: BetaAllowance
    var previews: BetaAllowance
    var cachedPreviews: [[String]]?
}

struct SwipeResult: Decodable {
    var swipesSinceUpdate: Int
    var updateDue: Bool
    var swipes: BetaAllowance?
}
struct VerdictResult: Decodable { var outfit: Outfit; var taste: TasteVersion? }
struct TagCorrectionResult: Decodable { var tags: ItemTags?; var requestId: String?; var taste: TasteVersion? }
struct AssignmentResult: Decodable { var board: Board; var taste: TasteVersion? }
struct RouteCorrectionResult: Decodable { var route: Route; var board: Board; var taste: TasteVersion? }

private extension Data {
    mutating func appendUTF8(_ string: String) {
        append(Data(string.utf8))
    }
}

enum WardrobeSection: String, CaseIterable {
    case outfits, saved, owned
}

struct WardrobePage: Decodable {
    let items: [Item]
    let ownedIds: [String]
    let outfits: [Outfit]
    let nextOffset: Int?
}

private struct OwnershipChange: Encodable {
    let itemId: String
    let owned: Bool
}

extension APIClient {
    func wardrobe(_ section: WardrobeSection, offset: Int) async throws -> WardrobePage {
        try await get("/api/account/wardrobe?section=\(section.rawValue)&offset=\(offset)")
    }

    func changeSavedPiece(_ item: Item, restorePassFrom: String? = nil) async throws {
        struct Change: Encodable { let itemId: String; let restorePassFrom: String? }
        let _: [String: Bool] = try await put("/api/account/saved-piece",
            body: Change(itemId: item.id, restorePassFrom: restorePassFrom))
    }

    func setOwned(_ item: Item, owned: Bool) async throws {
        try await setOwned(itemId: item.id, owned: owned)
    }

    func setOwned(itemId: String, owned: Bool) async throws {
        let _: [String: Bool] = try await put(
            "/api/account/wardrobe",
            body: OwnershipChange(itemId: itemId, owned: owned)
        )
    }
}
