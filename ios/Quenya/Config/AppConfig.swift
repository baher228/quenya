import Foundation

enum AppConfig {
    #if DEBUG && targetEnvironment(simulator)
    static let isDemo = ProcessInfo.processInfo.arguments.contains("-QuenyaDemo")
    #else
    static let isDemo = false
    #endif

    static let userDefaultsKey = "QuenyaAPIBaseURL"
    static let productionURL = URL(string: "https://app.quenya.co.uk")!

    static var baseURL: URL {
        #if DEBUG
        if let value = UserDefaults.standard.string(forKey: userDefaultsKey),
           let url = validURL(value) {
            return url
        }
        #endif
        if let value = Bundle.main.object(forInfoDictionaryKey: "QuenyaAPIBaseURL") as? String,
           let url = validURL(value) {
            return url
        }
        return productionURL
    }

    static func validURL(_ value: String) -> URL? {
        guard let components = URLComponents(string: value.trimmingCharacters(in: .whitespacesAndNewlines)),
              let scheme = components.scheme?.lowercased(),
              ["http", "https"].contains(scheme),
              components.host != nil else { return nil }
        return components.url
    }
}
