import SwiftUI
import UIKit

enum AppPalette: String, CaseIterable {
    case parchment = "Parchment"
    case spruce = "Spruce"
    case porcelain = "Porcelain"

    struct Colours {
        let paper, card, inset, rule, border, ink, body, muted, accent, selection: UInt32
    }

    var colours: Colours {
        switch self {
        case .parchment:
            Colours(paper: 0xFCF3E6, card: 0xFFF9F0, inset: 0xF4E8D7, rule: 0xDDCDBB,
                    border: 0xBDA992, ink: 0x271C18, body: 0x463630, muted: 0x705D50,
                    accent: 0x74462A, selection: 0xF7DEB9)
        case .spruce:
            Colours(paper: 0xF1F4EC, card: 0xFBFCF6, inset: 0xE4EBE0, rule: 0xCBD3C6,
                    border: 0x98AB9C, ink: 0x12382F, body: 0x29463E, muted: 0x50655A,
                    accent: 0x245840, selection: 0xC4DFBE)
        case .porcelain:
            Colours(paper: 0xF5F6FB, card: 0xFFFFFF, inset: 0xE9ECF5, rule: 0xCFD4E3,
                    border: 0x9CA7BF, ink: 0x17294F, body: 0x35425C, muted: 0x515F7B,
                    accent: 0x294EAA, selection: 0xCFDCFF)
        }
    }
}

@MainActor @Observable
final class AppAppearance {
    static let shared = AppAppearance()
    var palette = AppPalette(rawValue: UserDefaults.standard.string(forKey: "QuenyaPalette") ?? "") ?? .parchment {
        didSet { UserDefaults.standard.set(palette.rawValue, forKey: "QuenyaPalette") }
    }
}

@MainActor
enum QuenyaTheme {
    private static var colours: AppPalette.Colours { AppAppearance.shared.palette.colours }
    static var cream: Color { Color(hex: colours.paper) }
    static var surface: Color { Color(hex: colours.inset) }
    static var line: Color { Color(hex: colours.rule) }
    static var ink: Color { Color(hex: colours.ink) }
    static var softInk: Color { Color(hex: colours.body) }
    static var muted: Color { Color(hex: colours.muted) }
    static var rust: Color { Color(hex: colours.accent) }
    static let rustSoft = Color(hex: 0x993925)
    static let sage = Color(hex: 0x245840)
    static let coral = rustSoft
    static var webPhone: Color { cream }
    static var webSurface: Color { Color(hex: colours.card) }
    static var webSurface2: Color { surface }
    static var webLine: Color { line }
    static var webLine2: Color { Color(hex: colours.border) }
    static var webText: Color { ink }
    static var webSoft: Color { softInk }
    static var webMuted: Color { muted }
    static var webDim: Color { muted }
    static var webSegmentSelected: Color { Color(hex: colours.selection) }
    static var webSegmentMuted: Color { muted }
}

extension Color {
    init(hex: UInt32) {
        self.init(
            red: Double((hex >> 16) & 0xff) / 255,
            green: Double((hex >> 8) & 0xff) / 255,
            blue: Double(hex & 0xff) / 255
        )
    }
}

extension Item {
    var displayBrand: String {
        let label = brand?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        return label.isEmpty ? "Unbranded" : label
    }

    var productName: String {
        let text = title.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let prefix = text.range(of: displayBrand + " ", options: [.anchored, .caseInsensitive]) else {
            return text
        }
        let rest = text[prefix.upperBound...].trimmingCharacters(in: .whitespaces)
        guard let first = rest.first, first.isLetter || first.isNumber,
              !rest.lowercased().hasPrefix("x ") else { return text }
        return rest
    }

    var sizeLabel: String {
        let value = size?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        guard !value.isEmpty else { return "Check size" }
        return sizeConfirmed == true ? "Size " + value : "Check " + value
    }
}

struct ProductCaption: View {
    let item: Item
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(item.displayBrand).font(.subheadline.weight(.semibold))
            Text(item.productName).font(.subheadline).foregroundStyle(QuenyaTheme.softInk)
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 9) { priceAndSize }.fixedSize(horizontal: true, vertical: false)
                VStack(alignment: .leading, spacing: 3) { priceAndSize }
            }
        }
        .lineLimit(typeSize.isAccessibilitySize ? nil : 1)
        .multilineTextAlignment(.leading)
        .foregroundStyle(QuenyaTheme.ink)
        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
        .contentShape(Rectangle())
    }

    @ViewBuilder private var priceAndSize: some View {
        Text(gbp(item.priceGbp)).font(.body.weight(.semibold)).monospacedDigit()
        Text(item.sizeLabel).font(.footnote).underline(item.sizeWarning != nil)
            .foregroundStyle(QuenyaTheme.rust)
            .accessibilityLabel(item.sizeWarning ?? item.sizeLabel)
    }
}

extension View {
    func quenyaPage() -> some View {
        frame(maxWidth: .infinity, alignment: .topLeading)
    }

    func quenyaSheet() -> some View {
        background(QuenyaTheme.webPhone.ignoresSafeArea())
            .presentationBackground(QuenyaTheme.webPhone)
            .preferredColorScheme(.light)
    }

    func skeletonPulse(enabled: Bool = true) -> some View {
        modifier(SkeletonPulse(enabled: enabled))
    }

    func dismissKeyboardOnTap() -> some View {
        simultaneousGesture(
            TapGesture().onEnded { dismissKeyboard() }
        )
    }

    func keyboardDoneToolbar() -> some View {
        toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("Done") { dismissKeyboard() }
            }
        }
    }

    private func dismissKeyboard() {
        UIApplication.shared.sendAction(
            #selector(UIResponder.resignFirstResponder),
            to: nil,
            from: nil,
            for: nil
        )
    }
}

struct SkeletonBlock: View {
    var cornerRadius: CGFloat = 8

    var body: some View {
        RoundedRectangle(cornerRadius: cornerRadius)
            .fill(QuenyaTheme.webLine)
    }
}

private struct SkeletonPulse: ViewModifier {
    var enabled: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var dimmed = false

    func body(content: Content) -> some View {
        content
            .opacity(reduceMotion ? 1 : (dimmed ? 0.55 : 1))
            .onAppear { animateIfAllowed() }
            .onChange(of: reduceMotion) { _, _ in animateIfAllowed() }
            .onChange(of: enabled) { _, _ in animateIfAllowed() }
    }

    private func animateIfAllowed() {
        guard !reduceMotion, enabled else {
            dimmed = false
            return
        }
        withAnimation(.easeInOut(duration: 1.1).repeatForever(autoreverses: true)) {
            dimmed = true
        }
    }
}

struct SlowHint: View {
    var text = "Still working, the stylist is picking pieces…"
    @State private var visible = false

    var body: some View {
        Group {
            if visible {
                Text(text)
                    .font(.system(size: 12))
                    .foregroundStyle(QuenyaTheme.webMuted)
                    .transition(.opacity)
            }
        }
        .task {
            guard !visible else { return }
            try? await Task.sleep(for: .seconds(8))
            guard !Task.isCancelled else { return }
            withAnimation(.easeIn(duration: 0.35)) { visible = true }
        }
    }
}

struct Eyebrow: View {
    let text: String

    var body: some View {
        Text(text.uppercased())
            .font(.system(size: 12, weight: .medium))
            .tracking(1.4)
            .foregroundStyle(QuenyaTheme.rust)
    }
}

struct H1: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.custom("Baskerville", size: 36, relativeTo: .largeTitle))
            .foregroundStyle(QuenyaTheme.ink)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }
}

struct H3: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.custom("Baskerville", size: 25, relativeTo: .title2))
            .foregroundStyle(QuenyaTheme.ink)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }
}

struct FieldLabel: View {
    let text: String
    var detail: String? = nil

    var body: some View {
        HStack {
            Text(text)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(QuenyaTheme.webMuted)
            Spacer(minLength: 8)
            if let detail {
                Text(detail)
                    .font(.system(size: 12))
                    .foregroundStyle(QuenyaTheme.webSoft)
            }
        }
    }
}

struct PillButton: View {
    let title: String
    var primary = false
    var disabled = false
    var dark = false
    var busy = false
    var action: () -> Void
    @State private var tapCount = 0

    private var foreground: Color {
        if disabled && !busy { return QuenyaTheme.muted }
        return primary ? QuenyaTheme.webPhone : QuenyaTheme.webText
    }

    var body: some View {
        Button {
            tapCount += 1
            action()
        } label: {
            ZStack {
                Text(title)
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(foreground)
                    .opacity(busy ? 0 : 1)
                if busy {
                    ProgressView().controlSize(.small).tint(foreground)
                }
            }
                .frame(minHeight: 44)
                .padding(.horizontal, 20)
                .background(primary && (!disabled || busy) ? QuenyaTheme.webText : QuenyaTheme.webSurface2, in: Capsule())
                .overlay(Capsule().stroke(primary && !disabled ? Color.clear : QuenyaTheme.webLine, lineWidth: 1))
        }
        .buttonStyle(.plain)
        .disabled(disabled || busy)
        .accessibilityLabel(busy ? "Loading" : title)
        .sensoryFeedback(.impact(weight: .light), trigger: tapCount)
    }
}

struct ChoicePill: View {
    let title: String
    var selected = false
    var dark = false
    var outlined = false
    var busy = false
    var disabled = false
    var action: () -> Void
    @State private var tapCount = 0

    var body: some View {
        Button {
            tapCount += 1
            action()
        } label: {
            ZStack {
                Text(title)
                    .font(.footnote.weight(.medium))
                    .foregroundStyle(selected ? QuenyaTheme.webPhone : outlined ? QuenyaTheme.sage : QuenyaTheme.webSoft)
                    .opacity(busy ? 0 : 1)
                if busy {
                    ProgressView().controlSize(.small)
                        .tint(selected ? QuenyaTheme.webPhone : outlined ? QuenyaTheme.sage : QuenyaTheme.webSoft)
                }
            }
                .padding(.horizontal, 14)
                .frame(minHeight: 44)
                .background(selected ? QuenyaTheme.webText : (outlined ? Color.clear : QuenyaTheme.webSurface2), in: Capsule())
                .overlay(Capsule().stroke(outlined ? QuenyaTheme.sage.opacity(0.35) : .clear, lineWidth: 1))
        }
        .buttonStyle(.plain)
        .disabled(disabled || busy)
        .opacity(disabled && !busy ? 0.5 : 1)
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityLabel(busy ? "Loading" : title)
        .sensoryFeedback(.impact(weight: .light), trigger: tapCount)
    }
}

struct ErrorPanel: View {
    let message: String
    var requestIds: [String] = []
    var retry: (() -> Void)? = nil
    var dismiss: (() -> Void)? = nil

    init(message: String, requestIds: [String] = [], retry: (() -> Void)? = nil, dismiss: (() -> Void)? = nil) {
        self.message = message
        self.requestIds = requestIds
        self.retry = retry
        self.dismiss = dismiss
    }

    init(message: String, _ retry: @escaping () -> Void) {
        self.init(message: message, retry: retry)
    }

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            VStack(alignment: .leading, spacing: 10) {
                Text(message).font(.system(size: 14)).foregroundStyle(QuenyaTheme.webText)
                if !requestIds.isEmpty {
                    Text("AI request \(requestIds.joined(separator: ", "))")
                        .font(.system(size: 11, design: .monospaced))
                        .foregroundStyle(QuenyaTheme.muted)
                }
                if let retry { PillButton(title: "Try again", action: retry) }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if let dismiss {
                Button(action: dismiss) {
                    Image(systemName: "xmark")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(QuenyaTheme.muted)
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .accessibilityLabel("Dismiss")
                .buttonStyle(.plain)
                .padding(.top, -12)
                .padding(.trailing, -12)
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(QuenyaTheme.coral.opacity(0.14), in: RoundedRectangle(cornerRadius: 16))
    }
}

struct LoadingLabel: View {
    let title: String
    var dark = false

    var body: some View {
        HStack(spacing: 10) {
            ProgressView().tint(QuenyaTheme.sage)
            Text(title).font(.system(size: 14)).foregroundStyle(QuenyaTheme.webSoft)
        }
        .padding(.vertical, 18)
    }
}

func gbp(_ amount: Double) -> String {
    let formatter = NumberFormatter()
    formatter.locale = Locale(identifier: "en_GB")
    formatter.numberStyle = .currency
    formatter.currencyCode = "GBP"
    formatter.currencySymbol = "£"
    formatter.usesGroupingSeparator = true
    formatter.minimumFractionDigits = amount.rounded() == amount ? 0 : 2
    formatter.maximumFractionDigits = 2
    return formatter.string(from: NSNumber(value: amount)) ?? "£\(amount)"
}

func pretty(_ key: String) -> String {
    let stripped = key.replacingOccurrences(
        of: #"^(colou?rs?|aesthetics?|styles?|categor(?:y|ies)|materials?|patterns?|fits?|eras?|brands?|slots?)[:_]"#,
        with: "",
        options: .regularExpression
    ).replacingOccurrences(of: "_", with: " ")
    if stripped == stripped.lowercased() {
        return stripped.capitalized
    }
    return stripped
}

func uniqueTasteEntries(_ entries: [(String, Double)], limit: Int? = nil) -> [(String, Double)] {
    var seen = Set<String>()
    let values = entries.filter { key, value in
        let sign = value > 0 ? "+" : "−"
        return seen.insert("\(sign):\(pretty(key).lowercased())").inserted
    }
    return limit.map { Array(values.prefix($0)) } ?? values
}

func gbpText(_ value: String) -> String {
    value.replacingOccurrences(
        of: #"(\d[\d,]*(?:\.\d+)?)\s*GBP"#,
        with: "£$1",
        options: .regularExpression
    )
}
