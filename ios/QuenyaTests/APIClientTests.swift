import UIKit
import XCTest
@testable import Quenya

final class APIClientTests: XCTestCase {
    func testShoppingPreferencesSurviveBriefRoundTrip() throws {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        var brief = try decoder.decode(Brief.self, from: Data("{}".utf8))
        XCTAssertTrue(brief.shoppingPreferences.isEmpty)
        brief.season = "summer"
        brief.outerwear = "none"
        brief.bottoms = "shorts"
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        let saved = try decoder.decode(Brief.self, from: encoder.encode(brief)).merged()
        XCTAssertEqual(saved.shoppingPreferences, ["Summer", "No outerwear", "Shorts"])
    }

    func testOrderHistorySearchMatchesDisplayedHashedReference() {
        XCTAssertTrue(
            matchesOrderSearch(
                "#ABCD1234",
                orderID: "TEST-ABCD1234",
                titles: []
            )
        )
        XCTAssertTrue(
            matchesOrderSearch(
                "Jacket",
                orderID: "TEST-ABCD1234",
                titles: ["Leather Jacket"]
            )
        )
        XCTAssertFalse(
            matchesOrderSearch(
                "#OTHER123",
                orderID: "TEST-ABCD1234",
                titles: ["Leather Jacket"]
            )
        )
    }

    func testTastePreferenceDirections() {
        let result = tastePreferences(likes: ["cotton": 0.7, "logos": 0.1, "linen": 0],
                                      avoids: ["logos": -0.8, "stripes": 0.4])
        XCTAssertEqual(result.map { $0.0 }, ["cotton", "stripes", "logos"])
        XCTAssertEqual(result.map { $0.1 }, [0.7, -0.4, -0.8])
    }

    func testCalendarAllowances() async throws {
        let slot = #"{"remaining":1,"limit":3,"resets_at":"2026-03-29T23:00:00+00:00"}"#
        StubURLProtocol.setResponse(json: "{\"swipes\":\(slot),\"outfits\":\(slot),\"previews\":\(slot)}")
        let usage = try await client.allowances()
        XCTAssertEqual(usage.outfits.remaining, 1)
        XCTAssertNotNil(usage.outfits.date)
    }

    private let baseURL = URL(string: "https://api.example.test")!
    private var store: InMemoryTokenStore!
    private var client: APIClient!
    private var session: URLSession!

    private let realItem = """
    {
      "id":"arcteryx.com:sidewinder-jacket-men-s-black-aquaculture-ac-size-s",
      "source":"arcteryx.com",
      "source_url":"https://arcteryx.com/gb/en/shop/mens/sidewinder-jacket-0804",
      "title":"Sidewinder Jacket Men's, Black / Aquaculture AC, Size S",
      "brand":"Sidewinder",
      "price_gbp":750.0,
      "size":null,
      "description":null,
      "image_url":"/img/6fcfec76d4c10954de398a5bb6be22e4c7a789c9.jpg",
      "image_path":"/home/ubuntu/repos/quenya/backend/data/img/6fcfec76d4c10954de398a5bb6be22e4c7a789c9.jpg",
      "gender_hint":"m",
      "condition_hint":"new",
      "availability":"https://schema.org/InStock",
      "query":"live:9c69f3e5f27049c89a0ad3ae67f221d3",
      "fetched_at":"2026-10-24T11:48:31.383922+00:00",
      "tags_request_id":"mreq_01a16dbddad37c9086414611f4aa4b92",
      "tagged_at":"2026-10-24T11:48:42.760180+00:00",
      "tag_error":null,
      "tags":{
        "slot":"outerwear",
        "category":"technical shell jacket",
        "colours":["black","aquaculture blue"],
        "materials":[],
        "fit":"regular",
        "era":"contemporary",
        "aesthetics":["technical outerwear","gorpcore","outdoor performance","minimal"],
        "formality":1,
        "niche":1.0,
        "gender":"menswear",
        "logo_heavy":false,
        "condition":"new",
        "one_line":"Technical men’s black shell jacket with aquaculture blue zip and logo details."
      },
      "image":"/img/6fcfec76d4c10954de398a5bb6be22e4c7a789c9.jpg",
      "origin":"live",
      "condition":"new"
    }
    """

    override func setUp() {
        super.setUp()
        store = InMemoryTokenStore("test-token")
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [StubURLProtocol.self]
        session = URLSession(configuration: configuration)
        client = APIClient(baseURL: baseURL, tokenStore: store, session: session)
    }

    override func tearDown() {
        session.invalidateAndCancel()
        super.tearDown()
    }

    func testBearerOnJSONGetPostAndMultipartUpload() async throws {
        StubURLProtocol.setResponse(json: #"{"id":"u1","name":"Tester","role":"tester"}"#)
        _ = try await client.me()
        XCTAssertEqual(StubURLProtocol.lastRequest?.value(forHTTPHeaderField: "Authorization"), "Bearer test-token")
        XCTAssertEqual(StubURLProtocol.lastRequest?.value(forHTTPHeaderField: "Content-Type"), "application/json")

        StubURLProtocol.setResponse(json: #"{"token":"next","user":{"id":"u1","name":"Tester","role":"tester"}}"#)
        _ = try await client.invite("invite-token")
        XCTAssertEqual(StubURLProtocol.lastRequest?.httpMethod, "POST")
        XCTAssertEqual(StubURLProtocol.lastRequest?.value(forHTTPHeaderField: "Authorization"), "Bearer test-token")
        XCTAssertEqual(StubURLProtocol.lastRequest?.value(forHTTPHeaderField: "Content-Type"), "application/json")

        StubURLProtocol.setResponse(json: """
        {"upload_id":"up1","read":{"one_line":"A jacket","aesthetics":[],"palette":[]},"pending":false,
         "route":{"id":"r1","routed":"other","context":"other","label":"Photo ideas","confidence":0.2,"reason":"New"},
         "taste":null}
        """)
        _ = try await client.upload(jpegData: Data([0xff, 0xd8, 0xff]))
        let contentType = StubURLProtocol.lastRequest?.value(forHTTPHeaderField: "Content-Type") ?? ""
        XCTAssertTrue(contentType.hasPrefix("multipart/form-data; boundary="))
        XCTAssertEqual(StubURLProtocol.lastRequest?.value(forHTTPHeaderField: "Authorization"), "Bearer test-token")
        XCTAssertTrue(String(decoding: StubURLProtocol.lastBody ?? Data(), as: UTF8.self)
            .contains(#"name="file"; filename="photo.jpg""#))
    }

    #if !PERFORMANCE_BASELINE
    @MainActor
    func testJSONResponseDecodingDoesNotRunOnMainThread() async throws {
        StubURLProtocol.setResponse(json: #"{"id":"u1","name":"Tester","role":"tester"}"#)

        _ = try await client.me()

        XCTAssertEqual(client.lastDecodeWasMainThread, false)
    }
    #endif

    func testCheckoutUsesAuthenticatedOutfitRequest() async throws {
        StubURLProtocol.setResponse(json: """
        {"order_ref":"order-1","simulated":true,"lines":[
          {"title":"Jacket","source":"vinted","source_url":"https://example.test/jacket","price_gbp":25.0}
        ],"total_gbp":25.0}
        """)

        let result = try await client.checkout(
            outfitId: "outfit-1",
            boardId: "board-a",
            repeatOf: "TEST-previous"
        )
        let request = StubURLProtocol.lastRequest
        XCTAssertEqual(request?.url?.path, "/api/checkout")
        XCTAssertEqual(request?.httpMethod, "POST")
        XCTAssertEqual(request?.value(forHTTPHeaderField: "Authorization"), "Bearer test-token")
        let body = try XCTUnwrap(StubURLProtocol.lastBody)
        let json = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: String])
        XCTAssertEqual(
            json,
            ["outfit_id": "outfit-1", "board_id": "board-a", "repeat_of": "TEST-previous"]
        )
        XCTAssertEqual(result.orderRef, "order-1")
        XCTAssertEqual(result.lines.first?.sourceUrl, "https://example.test/jacket")
    }

    func testEmptyTokenOmitsAuthorization() async throws {
        store.clear()
        StubURLProtocol.setResponse(json: #"{"id":"u1","name":"Tester","role":"tester"}"#)
        _ = try await client.me()
        XCTAssertNil(StubURLProtocol.lastRequest?.value(forHTTPHeaderField: "Authorization"))
    }

    func testRejectedInviteDoesNotResetSignedOutNavigation() async throws {
        store.clear()
        var reset = false
        client.onUnauthorized = { reset = true }
        StubURLProtocol.setResponse(status: 401, json: #"{"detail":"Invalid invite"}"#)
        do {
            _ = try await client.invite("bad")
            XCTFail("Expected rejected invite")
        } catch let error as APIError {
            XCTAssertEqual(error.status, 401)
        }
        XCTAssertFalse(reset)
    }

    func testBookmarkMutationHasExplicitScope() async throws {
        StubURLProtocol.setResponse(json: #"{"bookmarked":false}"#)
        try await client.bookmark("one", board: "styleA", saved: false)
        XCTAssertEqual(StubURLProtocol.lastRequest?.httpMethod, "PUT")
        XCTAssertEqual(StubURLProtocol.lastRequest?.url?.path, "/api/outfits/one/bookmark")
        XCTAssertEqual(StubURLProtocol.lastRequest?.url?.query, "board_id=styleA&saved=false")
    }

    func testUnauthorizedClearsTokenAndCallsHandler() async throws {
        var called = false
        client.onUnauthorized = { called = true }
        StubURLProtocol.setResponse(status: 401, json: #"{"detail":"Not authenticated"}"#)
        do {
            _ = try await client.me()
            XCTFail("Expected a 401")
        } catch let error as APIError {
            XCTAssertEqual(error.status, 401)
        }
        XCTAssertNil(store.token())
        XCTAssertTrue(called)
    }

    func testErrorMessagesAndRequestIds() async throws {
        StubURLProtocol.setResponse(status: 403, json: #"{"detail":"Tester accounts have one style"}"#)
        do {
            _ = try await client.invite("x")
            XCTFail("Expected a 403")
        } catch let error as APIError {
            XCTAssertEqual(error.message, "Tester accounts have one style")
            XCTAssertTrue(error.requestIds.isEmpty)
        }

        StubURLProtocol.setResponse(status: 502, json: #"{"detail":{"error":"x","request_ids":["r1"]}}"#)
        do {
            _ = try await client.invite("x")
            XCTFail("Expected a 502")
        } catch let error as APIError {
            XCTAssertEqual(error.message, "x")
            XCTAssertEqual(error.requestIds, ["r1"])
        }
    }

    func testCancelledTransportThrowsCancellationError() async {
        StubURLProtocol.setFailure(URLError(.cancelled))
        do {
            _ = try await client.me()
            XCTFail("Expected cancellation")
        } catch is CancellationError {
        } catch {
            XCTFail("Expected CancellationError, got \(error)")
        }
    }

    func testDeckArrayAndWrappedDecodingAndNullableTags() async throws {
        StubURLProtocol.setResponse(json: "[\(realItem)]")
        let array = try await client.deck()
        XCTAssertEqual(array.first?.id, "arcteryx.com:sidewinder-jacket-men-s-black-aquaculture-ac-size-s")

        StubURLProtocol.setResponse(json: #"{"items":[{"id":"bare","title":"Bare","tags":null,"image":"/img/a.jpg"}]}"#)
        let wrapped = try await client.deck()
        XCTAssertNil(wrapped.first?.tags)
        XCTAssertEqual(client.resolve(wrapped.first?.imagePath)?.absoluteString, "https://api.example.test/img/a.jpg")
    }

    func testDeckAndTasteIncludeBoardIdInQuery() async throws {
        StubURLProtocol.setResponse(json: "[]")
        _ = try await client.deck(boardId: "board-b")
        var components = URLComponents(
            url: try XCTUnwrap(StubURLProtocol.lastRequest?.url),
            resolvingAgainstBaseURL: false
        )
        XCTAssertEqual(
            components?.queryItems?.first(where: { $0.name == "board_id" })?.value,
            "board-b"
        )

        StubURLProtocol.setResponse(json: """
        {"current":null,"history":[],"counts":{},"core":null}
        """)
        _ = try await client.taste(boardId: "board-b")
        components = URLComponents(
            url: try XCTUnwrap(StubURLProtocol.lastRequest?.url),
            resolvingAgainstBaseURL: false
        )
        XCTAssertEqual(
            components?.queryItems?.first(where: { $0.name == "board_id" })?.value,
            "board-b"
        )
    }

    func testSwipeAndTasteUpdateIncludeBoardIdInBody() async throws {
        StubURLProtocol.setResponse(json: #"{"swipes_since_update":1,"update_due":false}"#)
        _ = try await client.swipe(itemId: "item-1", liked: true, boardId: "board-b")
        var body = try XCTUnwrap(StubURLProtocol.lastBody)
        var payload = try XCTUnwrap(
            JSONSerialization.jsonObject(with: body) as? [String: Any]
        )
        XCTAssertEqual(payload["item_id"] as? String, "item-1")
        XCTAssertEqual(payload["liked"] as? Bool, true)
        XCTAssertEqual(payload["board_id"] as? String, "board-b")

        StubURLProtocol.setResponse(
            status: 502,
            json: #"{"detail":"Taste update failed"}"#
        )
        do {
            _ = try await client.updateTaste(boardId: "board-b")
            XCTFail("Expected a 502")
        } catch let error as APIError {
            XCTAssertEqual(error.status, 502)
        }
        body = try XCTUnwrap(StubURLProtocol.lastBody)
        payload = try XCTUnwrap(
            JSONSerialization.jsonObject(with: body) as? [String: Any]
        )
        XCTAssertEqual(payload["board_id"] as? String, "board-b")
    }

    func testSearchDecodesArrayAndWrappedLiveResults() async throws {
        StubURLProtocol.setResponse(json: "[\(realItem)]")
        let saved = try await client.search(q: "brown shoes & more")
        XCTAssertEqual(saved.count, 1)
        let components = URLComponents(url: StubURLProtocol.lastRequest!.url!, resolvingAgainstBaseURL: false)
        XCTAssertEqual(components?.queryItems?.first(where: { $0.name == "q" })?.value, "brown shoes & more")

        StubURLProtocol.setResponse(json: #"{"items":[{"id":"live","title":"Fresh"}]}"#)
        let live = try await client.searchLive(q: "loafer")
        XCTAssertEqual(live.first?.id, "live")
    }

    func testTasteHistoryChangesFallbackToProfileChanges() async throws {
        StubURLProtocol.setResponse(json: """
        {"current":null,"history":[{"version":1,"changes":null,
         "profile":{"summary":"A style","changes":["From the brief"]},"created_at":"now"}],
         "counts":{},"core":null}
        """)
        let result = try await client.taste()
        XCTAssertEqual(result.history.first?.changes, ["From the brief"])
    }

    func testHistoryAndPreviewUseCurrentBoardAndSelection() async throws {
        StubURLProtocol.setResponse(json: """
        {"outfits":[{"id":"o1","title":"Field","mood":"Easy","why":"Layers",
        "pieces":[{"id":"p","title":"Tee","price_gbp":12,"source":"retail","source_url":"https://shop.test"}],
        "total_gbp":12,"preview_available":true}],"next_offset":40}
        """)
        let page = try await client.outfitHistory(boardId: "board", offset: 20)
        XCTAssertEqual(page.nextOffset, 40)
        XCTAssertEqual(StubURLProtocol.lastRequest?.url?.query, "board_id=board&offset=20")
        let look = try XCTUnwrap(page.outfits.first)
        XCTAssertEqual(look.previewAvailable, true)
        StubURLProtocol.setResponse(json: "image", headers: ["Content-Type": "image/jpeg"])
        let bytes = try await client.modelPreview(outfit: look, boardId: "board")
        XCTAssertEqual(bytes, Data("image".utf8))
        XCTAssertEqual(StubURLProtocol.lastRequest?.url?.path, "/api/outfits/o1/preview")
        XCTAssertEqual(StubURLProtocol.lastRequest?.url?.query, "board_id=board")
        XCTAssertEqual(StubURLProtocol.lastBody, Data(#"["p"]"#.utf8))
    }

    func testSwapDecodesBareAndWrappedOutfits() async throws {
        let outfit = #"{"id":"o1","title":"Field","mood":"Easy","why":"Balanced","pieces":[],"total_gbp":0}"#
        StubURLProtocol.setResponse(json: outfit)
        let bare = try await client.swap(outfitId: "o", itemId: "i")
        XCTAssertEqual(bare.id, "o1")
        StubURLProtocol.setResponse(json: #"{"outfit":\#(outfit)}"#)
        let wrapped = try await client.swap(outfitId: "o", itemId: "i")
        XCTAssertEqual(wrapped.id, "o1")
    }

    func testPartialBriefDefaultsAndNullableMaxStyles() async throws {
        StubURLProtocol.setResponse(json: """
        [{"id":"b1","label":"One","context":"city","active":true,
          "brief":{"text":"Partial","sizes":{"tops":"S"}},
          "version":1,"counts":{"swipes":0,"outfits":0,"uploads":0}}]
        """)
        let board = try await client.boards().first!
        XCTAssertEqual(board.brief.text, "Partial")
        XCTAssertEqual(board.brief.lookingFor, Brief.default.lookingFor)
        XCTAssertEqual(board.brief.sizes.tops, "S")
        XCTAssertEqual(board.brief.sizes.waist, Brief.default.sizes.waist)

        StubURLProtocol.setResponse(json: #"{"id":"u1","name":"Tester","role":"tester","max_styles":1}"#)
        let tester = try await client.me()
        XCTAssertEqual(tester.maxStyles, 1)
        StubURLProtocol.setResponse(json: #"{"id":"u1","name":"Admin","role":"admin","max_styles":null}"#)
        let admin = try await client.me()
        XCTAssertNil(admin.maxStyles)
    }

    func testResolveRelativeAndAbsoluteURLs() {
        XCTAssertEqual(client.resolve("/img/x.jpg")?.absoluteString, "https://api.example.test/img/x.jpg")
        XCTAssertEqual(client.resolve("https://cdn.example.test/x.jpg")?.absoluteString, "https://cdn.example.test/x.jpg")
        XCTAssertNil(client.resolve("not-a-url"))
    }

    func testGBPUsesUKGroupingAndKeepsDecimalPrecision() {
        XCTAssertEqual(gbp(1250), "£1,250")
        XCTAssertEqual(gbp(39.5), "£39.50")
    }

    func testBrandQueryAndBudgetOnlyEditPreserveSelections() async throws {
        StubURLProtocol.setResponse(json: #"{"brands":["A & B"]}"#)
        let matches = try await client.brands(query: "A & B")
        XCTAssertEqual(matches, ["A & B"])
        let url = try XCTUnwrap(StubURLProtocol.lastRequest?.url)
        XCTAssertEqual(URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first?.value, "A & B")
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        var brief = try decoder.decode(Brief.self, from: Data(#"{"preferred_brands":["A & B"]}"#.utf8)).merged()
        XCTAssertEqual(brief.budgetGbp, 300)
        brief.budgetGbp = 240
        XCTAssertEqual(try decoder.decode(Brief.self, from: JSONEncoder().encode(brief)).preferredBrands, matches)
        brief.preferredBrands = []
        XCTAssertEqual(brief.merged().preferredBrands, [])
    }

    func testCheckoutBlocksUnknownSizeAndReusesAttemptOnRetry() async throws {
        let piece = Item(id: "x", title: "Coat", size: "M")
        XCTAssertEqual(piece.sizeWarning, "Size M unconfirmed")
        let outfit = Outfit(id: "o", title: "Walk", mood: "", why: "", pieces: [piece], totalGbp: 49.95)
        StubURLProtocol.setResponse(json: """
          {"order_ref":"DEMO-PREVIEW","simulated":true,"total_gbp":49.95,"lines":[
          {"item_id":"x","title":"Coat","source":"Retail","source_url":"https://example.test",
           "size":"M","size_confirmed":false,"price_gbp":49.95}]}
          """)
        var quote = try await client.checkout(outfitId: "o", boardId: "b")
        XCTAssertNil(quote.approvedLines(for: outfit))
        quote.lines[0].sizeConfirmed = true
        let lines = try XCTUnwrap(quote.approvedLines(for: outfit))
        XCTAssertEqual(lines.first?.pricePence, 4995)
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        let attempt = Checkout.attemptId(userId: "u", boardId: "b", outfitId: "o", lines: lines, defaults: defaults)
        XCTAssertEqual(attempt, Checkout.attemptId(userId: "u", boardId: "b", outfitId: "o", lines: lines, defaults: defaults))
        let repeatID = Checkout.attemptId(userId: "u", boardId: "b", outfitId: "o", lines: lines, repeatOf: "old", defaults: defaults)
        XCTAssertNotEqual(attempt, repeatID)
        XCTAssertEqual(repeatID, Checkout.attemptId(userId: "u", boardId: "b", outfitId: "o", lines: lines, repeatOf: "old", defaults: defaults))
        let orderJSON = """
          {"id":"TEST-1","simulated":true,"created_at":"2026-12-01","version":3,"total_pence":4995,
           "history":[{"at":"2026-12-01","message":"Replacement"}],"lines":[
           {"item_id":"x","title":"Coat","source":"Retail","size":"M","status":"offered",
            "price_pence":4995,"replacement":{"title":"Jacket","size":"M","price_pence":4800}}]}
          """
        StubURLProtocol.setResponse(json: orderJSON)
        let result = try await client.confirmTestOrder(outfitId: "o", boardId: "b", confirmationId: attempt, lines: lines)
        XCTAssertEqual(result.lines.first?.replacement?.pricePence, 4800)
        XCTAssertEqual(result.totalIfAccepted(try XCTUnwrap(result.lines.first)), 4800)
        let request = try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(StubURLProtocol.lastBody)) as? [String: Any])
        XCTAssertEqual(request["confirmation_id"] as? String, attempt)
        XCTAssertNil(request["repeat_of"])
        _ = try await client.confirmTestOrder(outfitId: "o", boardId: "b", confirmationId: repeatID, lines: lines, repeatOf: "old")
        let repeated = try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(StubURLProtocol.lastBody)) as? [String: Any])
        XCTAssertEqual(repeated["repeat_of"] as? String, "old")
        _ = try await client.orderAction(order: result, lineId: "x", action: "accept")
        XCTAssertEqual(StubURLProtocol.lastRequest?.url?.path, "/api/test-orders/TEST-1/actions")
        let decision = try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(StubURLProtocol.lastBody)) as? [String: Any])
        XCTAssertEqual(decision["version"] as? Int, 3)
        XCTAssertEqual(decision["line_id"] as? String, "x")
        StubURLProtocol.setResponse(json: "{\"orders\":[\(orderJSON)]}")
        let orders = try await client.orders()
        XCTAssertEqual(orders.first?.id, result.id)
        quote.lines[0].priceGbp = 80
        XCTAssertNil(quote.approvedLines(for: outfit))
    }

    func testInviteLinkParsing() {
        XCTAssertNil(InviteLink.token(from: "https://app.quenya.co.uk/open"))
        XCTAssertNil(InviteLink.token(from: "quenya://invite?token="))
        XCTAssertEqual(InviteLink.token(from: "https://app.quenya.co.uk/?invite=abc"), "abc")
        XCTAssertEqual(InviteLink.token(from: "quenya://invite?token=def"), "def")
        XCTAssertEqual(InviteLink.token(from: "  bare-token  "), "bare-token")
    }
}

final class ShoppingPresentationTests: XCTestCase {
    func testProductCaptionKeepsCollaborationsAndSizeUncertainty() {
        var item = Item(id: "1", title: "Aries x Sorel Horizon", brand: "Aries", size: "9")
        XCTAssertEqual(item.productName, "Aries x Sorel Horizon")
        XCTAssertEqual(item.sizeLabel, "Check 9")
        item.title = "ARIES Graphic tee"
        item.sizeConfirmed = true
        XCTAssertEqual(item.productName, "Graphic tee")
        XCTAssertEqual(item.sizeLabel, "Size 9")
        item.size = nil
        XCTAssertEqual(item.sizeLabel, "Check size")
        item.brand = "  "
        XCTAssertEqual(item.displayBrand, "Unbranded")
    }

    func testPaletteTextContrast() {
        func luminance(_ rgb: UInt32) -> Double {
            func channel(_ shift: Int) -> Double {
                let value = Double((rgb >> shift) & 255) / 255
                return value <= 0.04045 ? value / 12.92 : pow((value + 0.055) / 1.055, 2.4)
            }
            return 0.2126 * channel(16) + 0.7152 * channel(8) + 0.0722 * channel(0)
        }
        for theme in AppTheme.allCases {
            let p = theme.palette
            for surface in [p.canvas, p.card, p.inset] {
                for text in [p.ink, p.softInk, p.muted, p.accent, p.action, p.warning] {
                    let a = luminance(surface) + 0.05
                    let b = luminance(text) + 0.05
                    XCTAssertGreaterThanOrEqual(max(a, b) / min(a, b), 4.5, theme.title)
                }
            }
        }
    }
}

final class GarmentCutoutTests: XCTestCase {
    func testOriginalPhotoFillsOnlySwipeCards() {
        let photo = GarmentRender(original: UIImage(), cutout: nil)
        XCTAssertTrue(photo.fillsCard(onSwipe: true))
        XCTAssertFalse(photo.fillsCard(onSwipe: false))
    }

    func testStudioAndTransparentBackgroundsKeepDetailAtBothCardSizes() async {
        let processor = GarmentCutouts()
        for transparent in [false, true] {
            let url = URL(string: "https://example.test/item-\(transparent)")!
            for side in [100, 200] {
                let format = UIGraphicsImageRendererFormat()
                format.scale = 1
                let size = CGSize(width: side, height: side)
                let image = UIGraphicsImageRenderer(size: size, format: format).image { context in
                    let canvas = CGRect(origin: .zero, size: size)
                    if !transparent {
                        UIColor.white.setFill()
                        context.fill(canvas)
                    }
                    UIColor.black.setFill()
                    context.fill(canvas.insetBy(dx: size.width / 5, dy: size.height / 10))
                    UIColor.white.setFill()
                    context.fill(canvas.insetBy(dx: size.width * 0.4, dy: size.height * 0.4))
                }
                let render = await processor.extract(image, url: url)
                XCTAssertFalse(render.fillsCard(onSwipe: true))
                let cutout = render.image
                XCTAssertEqual(cutout.cgImage?.width, side * 3 / 5)
                XCTAssertEqual(cutout.cgImage?.height, side * 4 / 5)
                let pixel = cutout.cgImage?.cropping(to: CGRect(x: side * 3 / 10, y: side * 2 / 5, width: 1, height: 1))
                if let bytes = pixel?.dataProvider?.data {
                    XCTAssertEqual(CFDataGetBytePtr(bytes)[3], 255)
                } else {
                    XCTFail("Interior detail missing")
                }
            }
        }
    }
}

final class MemberLoginTests: XCTestCase {
    func testCallbackAndPKCE() throws {
        let flow = AuthorizationFlow()
        let url = try XCTUnwrap(flow.url(domain: "example.com", client: "app", provider: "Google"))
        XCTAssertFalse(url.absoluteString.contains(flow.verifier))
        XCTAssertTrue(url.absoluteString.contains("code_challenge_method=S256"))
        let valid = "quenya://auth/callback?code=single&state=" + flow.state
        XCTAssertEqual(try flow.result(XCTUnwrap(URL(string: valid))).code, "single")
        for invalid in [valid + "&code=again", valid + "&state=other", valid + "&error=access_denied",
                        valid.replacingOccurrences(of: "auth/", with: "other/"),
                        valid.replacingOccurrences(of: flow.state, with: "another")] {
            let url = try XCTUnwrap(URL(string: invalid))
            XCTAssertThrowsError(try flow.result(url))
        }
    }

    func testMainDestinations() {
        XCTAssertEqual(AppTab.allCases.map(\.title), ["Brief", "Swipe", "Outfits", "Wardrobe", "Taste"])
        XCTAssertEqual(AppTab.wardrobe.symbol, "tshirt")
        XCTAssertEqual(AppTab.outfits.symbol, "hanger")
    }

    func testEarlierFourthTabsRestoreWardrobe() throws {
        XCTAssertEqual(try JSONDecoder().decode(AppTab.self, from: Data(#""profile""#.utf8)), .wardrobe)
        XCTAssertEqual(try JSONDecoder().decode(AppTab.self, from: Data(#""find""#.utf8)), .wardrobe)
    }
}
