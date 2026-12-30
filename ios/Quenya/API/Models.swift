import Foundation
import CryptoKit

struct SignInOptions: Decodable {
    let domain: String?
    let clientId: String?
    let openSignup: Bool?
}

struct LoginCode: Encodable {
    let code: String
    let verifier: String
    var signInOnly: Bool? = nil
}

struct FitDetails: Codable, Equatable {
    static func validSize(_ value: String) -> Bool {
        value.range(of: "^[A-Za-z0-9 /.-]{0,8}$", options: .regularExpression) != nil
    }

    var name = ""
    var height: Int?
    var chest: Int?
    var hips: Int?
    var inseam: Int?
    var tops = ""
    var waist = ""
    var shoes = ""
}

enum FitSlot: String, Codable, CaseIterable {
    case front, side
}

struct FitProfile: Decodable {
    var details: FitDetails
    var photos: [FitSlot]
    var connected: Bool
    var profileSaved: Bool? = nil

    var hasSavedProfile: Bool {
        // Support servers predating profile_saved without erasing an existing fit.
        profileSaved ?? (details != FitDetails() || !photos.isEmpty)
    }
}

struct Brief: Codable, Equatable {
    var text: String
    var lookingFor: String
    var pieces: [String]
    var includeShoes: Bool
    var season: String = "any"
    var outerwear: String = "auto"
    var bottoms: String = "any"
    var gender: String
    var condition: String
    var niche: Double
    var preferredBrands: [String]
    var budgetGbp: Double
    var sizes: Sizes

    static let `default` = Brief(
        text: "Autumn in London. Workwear but cleaner, Japanese labels, things that age well. No big logos.",
        lookingFor: "outfits",
        pieces: ["outerwear", "top", "knitwear", "bottom", "shoes"],
        includeShoes: true,
        gender: "menswear",
        condition: "both",
        niche: 0.7,
        budgetGbp: 300,
        sizes: Sizes(tops: "M", waist: "32", shoes: "9")
    )

    enum CodingKeys: String, CodingKey {
        case text, lookingFor, pieces, includeShoes, season, outerwear, bottoms, gender, condition, niche, budgetGbp, sizes, preferredBrands
    }

    init(
        text: String,
        lookingFor: String = "outfits",
        pieces: [String] = Brief.defaultPieces,
        includeShoes: Bool = true,
        gender: String = "menswear",
        condition: String = "both",
        niche: Double = 0.7,
        preferredBrands: [String] = [],
        budgetGbp: Double = 300,
        sizes: Sizes = Brief.defaultSizes
    ) {
        self.text = text
        self.lookingFor = lookingFor
        self.pieces = pieces
        self.includeShoes = includeShoes
        self.gender = gender
        self.condition = condition
        self.niche = niche
        self.preferredBrands = preferredBrands
        self.budgetGbp = budgetGbp
        self.sizes = sizes
    }

    private static let defaultPieces = ["outerwear", "top", "knitwear", "bottom", "shoes"]
    private static let defaultSizes = Sizes(tops: "M", waist: "32", shoes: "9")

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        text = try container.decodeIfPresent(String.self, forKey: .text) ?? Brief.default.text
        lookingFor = try container.decodeIfPresent(String.self, forKey: .lookingFor) ?? Brief.default.lookingFor
        pieces = try container.decodeIfPresent([String].self, forKey: .pieces) ?? Brief.default.pieces
        season = try container.decodeIfPresent(String.self, forKey: .season) ?? "any"
        outerwear = try container.decodeIfPresent(String.self, forKey: .outerwear) ?? "auto"
        bottoms = try container.decodeIfPresent(String.self, forKey: .bottoms) ?? "any"
        includeShoes = try container.decodeIfPresent(Bool.self, forKey: .includeShoes) ?? Brief.default.includeShoes
        gender = try container.decodeIfPresent(String.self, forKey: .gender) ?? Brief.default.gender
        condition = try container.decodeIfPresent(String.self, forKey: .condition) ?? Brief.default.condition
        niche = try container.decodeIfPresent(Double.self, forKey: .niche) ?? Brief.default.niche
        preferredBrands = try container.decodeIfPresent([String].self, forKey: .preferredBrands) ?? []
        budgetGbp = try container.decodeIfPresent(Double.self, forKey: .budgetGbp) ?? Brief.default.budgetGbp
        sizes = try container.decodeIfPresent(Sizes.self, forKey: .sizes) ?? Brief.default.sizes
    }

    var shoppingPreferences: [String] {
        var choices: [String] = []
        if season != "any" { choices.append(season.capitalized) }
        if outerwear == "required" { choices.append("Jacket or coat") }
        if outerwear == "none" { choices.append("No outerwear") }
        if bottoms == "trousers" { choices.append("Long trousers") }
        if bottoms == "shorts" { choices.append("Shorts") }
        return choices
    }

    func merged(over base: Brief = .default) -> Brief {
        var result = base
        result.text = text
        result.lookingFor = lookingFor
        result.pieces = pieces
        result.includeShoes = includeShoes
        result.season = season
        result.outerwear = outerwear
        result.bottoms = bottoms
        result.gender = gender
        result.condition = condition
        result.niche = niche
        result.preferredBrands = preferredBrands
        result.budgetGbp = budgetGbp
        result.sizes = sizes.merged(over: base.sizes)
        return result
    }
}

struct Sizes: Codable, Equatable {
    var tops: String
    var waist: String
    var shoes: String

    enum CodingKeys: String, CodingKey { case tops, waist, shoes }

    init(tops: String, waist: String, shoes: String) {
        self.tops = tops
        self.waist = waist
        self.shoes = shoes
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        tops = try container.decodeIfPresent(String.self, forKey: .tops) ?? Brief.default.sizes.tops
        waist = try container.decodeIfPresent(String.self, forKey: .waist) ?? Brief.default.sizes.waist
        shoes = try container.decodeIfPresent(String.self, forKey: .shoes) ?? Brief.default.sizes.shoes
    }

    func merged(over base: Sizes) -> Sizes {
        Sizes(tops: tops, waist: waist, shoes: shoes)
    }
}

struct ItemTags: Codable, Equatable {
    var slot: String
    var category: String
    var colours: [String]
    var materials: [String]
    var fit: String
    var era: String
    var aesthetics: [String]
    var formality: Int
    var niche: Double
    var gender: String
    var logoHeavy: Bool
    var condition: String
    var oneLine: String

    enum CodingKeys: String, CodingKey {
        case slot, category, colours, materials, fit, era, aesthetics, formality, niche, gender
        case logoHeavy, condition, oneLine
    }

    init(
        slot: String = "", category: String = "", colours: [String] = [],
        materials: [String] = [], fit: String = "", era: String = "unknown",
        aesthetics: [String] = [], formality: Int = 0, niche: Double = 0,
        gender: String = "", logoHeavy: Bool = false, condition: String = "",
        oneLine: String = ""
    ) {
        self.slot = slot
        self.category = category
        self.colours = colours
        self.materials = materials
        self.fit = fit
        self.era = era
        self.aesthetics = aesthetics
        self.formality = formality
        self.niche = niche
        self.gender = gender
        self.logoHeavy = logoHeavy
        self.condition = condition
        self.oneLine = oneLine
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        slot = try c.decodeIfPresent(String.self, forKey: .slot) ?? ""
        category = try c.decodeIfPresent(String.self, forKey: .category) ?? ""
        colours = try c.decodeIfPresent([String].self, forKey: .colours) ?? []
        materials = try c.decodeIfPresent([String].self, forKey: .materials) ?? []
        fit = try c.decodeIfPresent(String.self, forKey: .fit) ?? ""
        era = try c.decodeIfPresent(String.self, forKey: .era) ?? "unknown"
        aesthetics = try c.decodeIfPresent([String].self, forKey: .aesthetics) ?? []
        formality = try c.decodeIfPresent(Int.self, forKey: .formality) ?? 0
        niche = try c.decodeIfPresent(Double.self, forKey: .niche) ?? 0
        gender = try c.decodeIfPresent(String.self, forKey: .gender) ?? ""
        logoHeavy = try c.decodeIfPresent(Bool.self, forKey: .logoHeavy) ?? false
        condition = try c.decodeIfPresent(String.self, forKey: .condition) ?? ""
        oneLine = try c.decodeIfPresent(String.self, forKey: .oneLine) ?? ""
    }
}

struct Item: Codable, Identifiable, Equatable {
    var id: String
    var title: String
    var brand: String?
    var priceGbp: Double
    var size: String?
    var sizeConfirmed: Bool?
    var sizeWarning: String? {
        guard sizeConfirmed != true else { return nil }
        if let size, !size.isEmpty { return "Size \(size) unconfirmed" }
        return "Size unconfirmed"
    }
    var source: String
    var sourceUrl: String
    var condition: String?
    var image: String?
    var imageUrl: String?
    var imagePreview: String?
    var tags: ItemTags?
    var fetchedAt: String?
    var origin: String?

    enum CodingKeys: String, CodingKey {
        case id, title, brand, priceGbp, size, sizeConfirmed, source, sourceUrl
        case condition, image, imageUrl, imagePreview, tags, fetchedAt, origin
    }

    var imagePath: String? { image ?? imageUrl }

    init(
        id: String, title: String, brand: String? = nil, priceGbp: Double = 0,
        size: String? = nil, source: String = "", sourceUrl: String = "",
        condition: String? = nil, image: String? = nil, imageUrl: String? = nil,
        imagePreview: String? = nil, tags: ItemTags? = nil, fetchedAt: String? = nil,
        origin: String? = nil
    ) {
        self.id = id
        self.title = title
        self.brand = brand
        self.priceGbp = priceGbp
        self.size = size
        self.source = source
        self.sourceUrl = sourceUrl
        self.condition = condition
        self.image = image
        self.imageUrl = imageUrl
        self.imagePreview = imagePreview
        self.tags = tags
        self.fetchedAt = fetchedAt
        self.origin = origin
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        title = try c.decodeIfPresent(String.self, forKey: .title) ?? ""
        brand = try c.decodeIfPresent(String.self, forKey: .brand)
        priceGbp = try c.decodeIfPresent(Double.self, forKey: .priceGbp) ?? 0
        size = try c.decodeIfPresent(String.self, forKey: .size)
        sizeConfirmed = try c.decodeIfPresent(Bool.self, forKey: .sizeConfirmed)
        source = try c.decodeIfPresent(String.self, forKey: .source) ?? ""
        sourceUrl = try c.decodeIfPresent(String.self, forKey: .sourceUrl) ?? ""
        condition = try c.decodeIfPresent(String.self, forKey: .condition)
        image = try c.decodeIfPresent(String.self, forKey: .image)
        imageUrl = try c.decodeIfPresent(String.self, forKey: .imageUrl)
        imagePreview = try c.decodeIfPresent(String.self, forKey: .imagePreview)
        tags = try c.decodeIfPresent(ItemTags.self, forKey: .tags)
        fetchedAt = try c.decodeIfPresent(String.self, forKey: .fetchedAt)
        origin = try c.decodeIfPresent(String.self, forKey: .origin)

        // Cached decks may still contain the small Uniqlo colour-chip URL.
        if let path = imagePath, path.contains("/chip/"),
           var url = URLComponents(string: path), url.host == "image.uniqlo.com",
           url.path.range(of: #"^/UQ/ST3/WesternCommon/imagesgoods/([0-9]+)/chip/goods_[0-9]{2}_\1_chip\.jpg$"#,
                          options: .regularExpression) != nil {
            url.path = url.path.replacingOccurrences(of: "/chip/", with: "/item/")
                .replacingOccurrences(of: "_chip.jpg", with: "_3x4.jpg")
            url.query = nil
            image = url.string
            imageUrl = image
            imagePreview = nil
        }

        // Saved decks and older API responses can still point at a colour chip.
        if let path = imagePath, path.contains("/chip/"),
           var url = URLComponents(string: path), url.host == "image.uniqlo.com",
           url.path.range(of: #"^/UQ/ST3/WesternCommon/imagesgoods/([0-9]+)/chip/goods_[0-9]{2}_\1_chip\.jpg$"#,
                          options: .regularExpression) != nil {
            url.path = url.path.replacingOccurrences(of: "/chip/", with: "/item/")
                .replacingOccurrences(of: "_chip.jpg", with: "_3x4.jpg")
            url.query = nil
            image = url.string
            imageUrl = image
            imagePreview = nil
        }
    }
}

struct User: Codable, Equatable {
    var id: String
    var name: String
    var role: String
    var maxStyles: Int?
    var styleCount: Int

    enum CodingKeys: String, CodingKey { case id, name, role, maxStyles, styleCount }

    init(id: String, name: String, role: String, maxStyles: Int? = nil, styleCount: Int = 0) {
        self.id = id
        self.name = name
        self.role = role
        self.maxStyles = maxStyles
        self.styleCount = styleCount
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(String.self, forKey: .id)
        name = try container.decodeIfPresent(String.self, forKey: .name) ?? ""
        role = try container.decodeIfPresent(String.self, forKey: .role) ?? ""
        maxStyles = try container.decodeIfPresent(Int.self, forKey: .maxStyles)
        styleCount = try container.decodeIfPresent(Int.self, forKey: .styleCount) ?? 0
    }
}

struct BoardCounts: Codable, Equatable {
    var swipes: Int
    var outfits: Int
    var uploads: Int
}

struct Board: Codable, Identifiable, Equatable {
    var id: String
    var label: String
    var context: String
    var active: Bool
    var brief: Brief
    var version: Int?
    var counts: BoardCounts
}

struct TasteProfile: Codable, Equatable {
    var summary: String
    var likes: [String: Double]
    var avoids: [String: Double]
    var rules: [String]
    var palette: [String]
    var nicheLevel: Double
    var priceCeilingGbp: Double
    var conditionPreference: String
    var searchQueries: [String]
    var changes: [String]

    enum CodingKeys: String, CodingKey {
        case summary, likes, avoids, rules, palette, nicheLevel
        case priceCeilingGbp, conditionPreference, searchQueries, changes
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        summary = try c.decodeIfPresent(String.self, forKey: .summary) ?? ""
        likes = try c.decodeIfPresent([String: Double].self, forKey: .likes) ?? [:]
        avoids = try c.decodeIfPresent([String: Double].self, forKey: .avoids) ?? [:]
        rules = try c.decodeIfPresent([String].self, forKey: .rules) ?? []
        palette = try c.decodeIfPresent([String].self, forKey: .palette) ?? []
        nicheLevel = try c.decodeIfPresent(Double.self, forKey: .nicheLevel) ?? 0
        priceCeilingGbp = try c.decodeIfPresent(Double.self, forKey: .priceCeilingGbp) ?? 0
        conditionPreference = try c.decodeIfPresent(String.self, forKey: .conditionPreference) ?? "both"
        searchQueries = try c.decodeIfPresent([String].self, forKey: .searchQueries) ?? []
        changes = try c.decodeIfPresent([String].self, forKey: .changes) ?? []
    }
}

struct TasteVersion: Codable, Equatable {
    var version: Int
    var profile: TasteProfile
    var changes: [String]?
    var requestId: String?
    var latencyMs: Int?
}

struct TasteHistoryEntry: Codable, Identifiable, Equatable {
    var version: Int
    var changes: [String]?
    var profile: TasteProfile?
    var createdAt: String
    var requestId: String?
    var signalCounts: [String: Int]?
    var id: Int { version }

    enum CodingKeys: String, CodingKey {
        case version, changes, profile, createdAt, requestId, signalCounts
    }

    init(
        version: Int,
        changes: [String]?,
        profile: TasteProfile?,
        createdAt: String,
        requestId: String?,
        signalCounts: [String: Int]?
    ) {
        self.version = version
        self.changes = changes ?? profile?.changes ?? []
        self.profile = profile
        self.createdAt = createdAt
        self.requestId = requestId
        self.signalCounts = signalCounts
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        version = try container.decode(Int.self, forKey: .version)
        profile = try container.decodeIfPresent(TasteProfile.self, forKey: .profile)
        changes = try container.decodeIfPresent([String].self, forKey: .changes)
            ?? profile?.changes
            ?? []
        createdAt = try container.decodeIfPresent(String.self, forKey: .createdAt) ?? ""
        requestId = try container.decodeIfPresent(String.self, forKey: .requestId)
        signalCounts = try container.decodeIfPresent([String: Int].self, forKey: .signalCounts)
    }
}

struct TasteState: Codable, Equatable {
    var current: TasteVersion?
    var history: [TasteHistoryEntry]
    var counts: [String: Int]
    var core: CoreProfile?
}

struct CoreRule: Codable, Identifiable, Equatable {
    var rule: String
    var boards: [String]
    var id: String { rule }
}

struct CoreProfile: Codable, Equatable {
    var rules: [CoreRule]
    var likes: [String: Double]
    var avoids: [String: Double]
    var palette: [String]
    var sizes: [String: String]
}

struct OutfitHistoryPage: Decodable {
    let outfits: [Outfit]
    let nextOffset: Int?
}

struct Outfit: Codable, Identifiable, Equatable {
    var previewAvailable: Bool? = nil
    var id: String
    var title: String
    var mood: String
    var why: String
    var pieces: [Item]
    var totalGbp: Double
    var bookmarked: Bool? = nil
    var isSaved: Bool { bookmarked ?? (verdict == "like") }
    var verdict: String?
    var reason: String?
    var requestId: String?
    var tasteVersion: Int?
}

struct OutfitsResponse: Codable {
    var outfits: [Outfit]
    var dropped: Int?
    var requestIds: [String]?
}

struct Route: Codable, Identifiable, Equatable {
    var id: String
    var routed: String
    var context: String
    var label: String
    var confidence: Double
    var reason: String
    var requestId: String?
}

struct InspirationRead: Codable, Equatable {
    var oneLine: String
    var aesthetics: [String]
    var palette: [String]
}

struct UploadResult: Codable, Equatable {
    var localPreview: Data? = nil
    private enum CodingKeys: String, CodingKey { case uploadId, read, pending, route, taste }
    var uploadId: String
    var read: InspirationRead
    var pending: Bool
    var route: Route
    var taste: TasteVersion?
}

struct ProfileResult: Codable {
    var profileId: String
    var brief: Brief
    var taste: TasteVersion
    var version: Int
    var requestId: String?
    var board: Board
    var route: Route?
}

struct Checkout: Decodable {
    var existingOrder: TestOrder?
    var orderRef: String
    var simulated: Bool
    var lines: [CheckoutLine]
    var totalGbp: Double
}

struct CheckoutLine: Codable, Identifiable {
    var itemId: String?
    var size: String?
    var sizeConfirmed: Bool?
    var confirmation: ApprovedPiece? {
        guard let itemId, sizeConfirmed == true, let size, !size.isEmpty else { return nil }
        return ApprovedPiece(itemId: itemId, pricePence: Int((priceGbp * 100).rounded()), size: size)
    }
    var title: String
    var source: String
    var sourceUrl: String
    var priceGbp: Double
    var id: String { itemId ?? sourceUrl }
}

struct TaskStats: Codable, Identifiable {
    var task: String
    var calls: Int
    var ok: Int
    var failed: Int
    var p50LatencyMs: Int?
    var p95LatencyMs: Int?
    var totalTokens: Int?
    var lastRequestIds: [String]
    var id: String { task }
}

struct AuthResult: Codable {
    var token: String
    var user: User
}

struct TasteReply: Codable {
    var version: Int
    var profile: TasteProfile
    var changes: [String]?
    var requestId: String?
}

struct ApprovedPiece: Codable, Equatable {
    let itemId: String
    let pricePence: Int
    let size: String
}

struct TestOrder: Decodable, Identifiable {
    struct Line: Decodable, Identifiable {
        struct Replacement: Decodable {
            var source: String?
            var sourceUrl: String?
            var imageUrl: String?
            var condition: String?
            let title: String
            let size: String
            let pricePence: Int
        }
        var id: String { itemId }
        let itemId: String
        let title: String
        let size: String
        let source: String
        let status: String
        let pricePence: Int
        let parcel: String?
        let replacement: Replacement?
    }
    struct Event: Decodable {
        let at: String
        let message: String
    }
    let id: String
    let version: Int
    let createdAt: String
    let simulated: Bool
    let totalPence: Int
    let lines: [Line]
    let history: [Event]

    func totalIfAccepted(_ line: Line) -> Int? {
        guard line.status == "offered", let offer = line.replacement else { return nil }
        return totalPence - line.pricePence + offer.pricePence
    }
}

extension Checkout {
    func approvedLines(for outfit: Outfit) -> [ApprovedPiece]? {
        let approved = lines.compactMap(\.confirmation)
        guard simulated, !approved.isEmpty,
              approved.count == lines.count, approved.count == outfit.pieces.count,
              Set(approved.map(\.itemId)) == Set(outfit.pieces.map(\.id)),
              approved.reduce(0, { $0 + $1.pricePence }) == Int((totalGbp * 100).rounded()) else { return nil }
        return approved
    }

    /// Reuse the same request ID even if a dropped response is followed by a relaunch.
    static func attemptId(userId: String, boardId: String, outfitId: String, lines: [ApprovedPiece],
                          repeatOf: String? = nil, defaults: UserDefaults = .standard) -> String {
        // Keep retries stable. A deliberate repeat starts a new attempt tied to the last receipt.
        let snapshot = (try? JSONEncoder().encode(lines.map(\.itemId).sorted())) ?? Data()
        var scope = [userId, boardId, outfitId, snapshot.base64EncodedString()].joined(separator: "\n")
        if let repeatOf { scope += "\nrepeat:" + repeatOf }
        let key = "test-order." + Data(SHA256.hash(data: Data(scope.utf8))).base64EncodedString()
        if let existing = defaults.string(forKey: key) { return existing }
        let id = UUID().uuidString
        defaults.set(id, forKey: key)
        return id
    }
}
