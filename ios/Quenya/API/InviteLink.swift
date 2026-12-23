import Foundation

enum InviteLink {
    static func token(from input: String) -> String? {
        let value = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !value.isEmpty else { return nil }
        if let components = URLComponents(string: value) {
            if components.scheme == "quenya" {
                guard components.host == "invite" else { return nil }
                return components.queryItems?.first(where: { $0.name == "token" && $0.value?.isEmpty == false })?.value
            }
            if let token = components.queryItems?.first(where: { $0.name == "invite" })?.value {
                return token.isEmpty ? nil : token
            }
        }
        if value.contains("://") || value.contains(where: { $0.isWhitespace }) { return nil }
        return value
    }
}
