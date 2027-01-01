import SwiftUI
import UIKit

struct ThemePalette {
    let canvas, card, inset, line, border: UInt32
    let ink, softInk, muted, accent, action, warning: UInt32
}

enum AppTheme: String, CaseIterable {
    case parchment, parchmentBordeaux, espresso, bordeaux, gallery, juniper, blueprint, afterHours

    var title: String {
        switch self {
        case .parchmentBordeaux: "Parchment · Bordeaux"
        case .afterHours: "After hours"
        default: rawValue.capitalized
        }
    }

    var palette: ThemePalette {
        switch self {
        case .bordeaux:
            ThemePalette(
                canvas: 0xFFFAF2, card: 0xFFFFFF, inset: 0xF3E6DB,
                line: 0xE5D4C8, border: 0x946E76,
                ink: 0x341824, softInk: 0x493136, muted: 0x72505A,
                accent: 0x683B38, action: 0x51252A, warning: 0xAD3823
            )
        case .gallery:
            ThemePalette(
                canvas: 0xFFFFFF, card: 0xF2F3F6, inset: 0xE6E9EF,
                line: 0xD1D5DF, border: 0x797E8A,
                ink: 0x11141A, softInk: 0x323640, muted: 0x515865,
                accent: 0x1948BB, action: 0x1C4FCE, warning: 0xAE293F
            )
        case .juniper:
            ThemePalette(
                canvas: 0xE7EFEA, card: 0xFAFDF8, inset: 0xD4E4D9,
                line: 0xBFCFC5, border: 0x638074,
                ink: 0x102F28, softInk: 0x27493E, muted: 0x446056,
                accent: 0x794227, action: 0x17604C, warning: 0xA63830
            )
        case .blueprint:
            ThemePalette(
                canvas: 0xE4ECF8, card: 0xF8FAFF, inset: 0xCFDDF1,
                line: 0xB8C6DD, border: 0x5B7396,
                ink: 0x16284E, softInk: 0x2F446A, muted: 0x455A78,
                accent: 0x813621, action: 0x2E478E, warning: 0xA22C37
            )
        case .parchment, .parchmentBordeaux:
            ThemePalette(
                canvas: 0xFCF3E6, card: 0xFFF9F0, inset: 0xF4E8D7,
                line: 0xDDCDBB, border: 0xBDA992,
                ink: 0x271C18, softInk: 0x463630, muted: 0x705D50,
                accent: 0x74462A,
                action: self == .parchment ? 0x245840 : AppTheme.bordeaux.palette.action,
                warning: 0x993925
            )
        case .espresso:
            ThemePalette(
                canvas: 0xFCF4EB, card: 0xFFFAF5, inset: 0xF7EBDF,
                line: 0xDACEBF, border: 0x907D70,
                ink: 0x120E0B, softInk: 0x342A24, muted: 0x635346,
                accent: 0x583C31, action: 0x30211E, warning: 0x98392C
            )
        case .afterHours:
            ThemePalette(
                canvas: 0x19181D, card: 0x292931, inset: 0x36363F,
                line: 0x464550, border: 0x85858E,
                ink: 0xF7F3EB, softInk: 0xE5E1DD, muted: 0xC2BFC8,
                accent: 0xF3B788, action: 0xEAC58E, warning: 0xF39499
            )
        }
    }
}

@MainActor
@Observable
final class ThemeSettings {
    static let shared = ThemeSettings()
    static let key = "appearance.theme"
    private let defaults: UserDefaults
    var selection: AppTheme {
        didSet { defaults.set(selection.rawValue, forKey: Self.key) }
    }

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        selection = defaults.string(forKey: Self.key).flatMap(AppTheme.init(rawValue:)) ?? .parchmentBordeaux
    }
}

// Resolve during view rendering so changes update open screens without resetting their state.
@MainActor
enum QuenyaTheme {
    private static var palette: ThemePalette { ThemeSettings.shared.selection.palette }
    static var colorScheme: ColorScheme { ThemeSettings.shared.selection == .afterHours ? .dark : .light }
    static var canvas: Color { Color(hex: palette.canvas) }
    static var card: Color { Color(hex: palette.card) }
    static var inset: Color { Color(hex: palette.inset) }
    static var line: Color { Color(hex: palette.line) }
    static var border: Color { Color(hex: palette.border) }
    static var ink: Color { Color(hex: palette.ink) }
    static var softInk: Color { Color(hex: palette.softInk) }
    static var muted: Color { Color(hex: palette.muted) }
    static var accent: Color { Color(hex: palette.accent) }
    static var action: Color { Color(hex: palette.action) }
    static var keep: Color { Color(hex: colorScheme == .dark ? 0x83CBA0 : 0x245840) }
    static var warning: Color { Color(hex: palette.warning) }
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
            let name = Text(item.productName).font(.subheadline).foregroundStyle(QuenyaTheme.softInk)
            if typeSize.isAccessibilitySize { name.lineLimit(nil) }
            else { name.lineLimit(2, reservesSpace: true) }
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
            .foregroundStyle(QuenyaTheme.accent)
            .accessibilityLabel(item.sizeWarning ?? item.sizeLabel)
    }
}

extension View {
    func quenyaPage() -> some View {
        frame(maxWidth: .infinity, alignment: .topLeading)
    }

    func quenyaSheet() -> some View {
        background(QuenyaTheme.canvas.ignoresSafeArea())
            .presentationBackground(QuenyaTheme.canvas)
            .preferredColorScheme(QuenyaTheme.colorScheme)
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
            .fill(QuenyaTheme.line)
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
                    .foregroundStyle(QuenyaTheme.muted)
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
            .foregroundStyle(QuenyaTheme.accent)
    }
}

struct H1: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.custom("Baskerville", size: 42, relativeTo: .largeTitle))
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
                .foregroundStyle(QuenyaTheme.muted)
            Spacer(minLength: 8)
            if let detail {
                Text(detail)
                    .font(.footnote)
                    .foregroundStyle(QuenyaTheme.softInk)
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
    var fullWidth = false
    var action: () -> Void
    @State private var tapCount = 0

    private var foreground: Color {
        if disabled && !busy { return QuenyaTheme.muted }
        return primary ? QuenyaTheme.canvas : QuenyaTheme.ink
    }

    var body: some View {
        Button {
            tapCount += 1
            action()
        } label: {
            ZStack {
                Text(title)
                    .font(fullWidth ? .headline : .subheadline.weight(.semibold))
                    .multilineTextAlignment(.center)
                    .foregroundStyle(foreground)
                    .opacity(busy ? 0 : 1)
                if busy {
                    ProgressView().controlSize(.small).tint(foreground)
                }
            }
                .frame(maxWidth: fullWidth ? .infinity : nil, minHeight: fullWidth ? 50 : 44)
                .padding(.horizontal, 20)
                .background(primary && (!disabled || busy) ? QuenyaTheme.action : QuenyaTheme.inset, in: Capsule())
                .overlay(Capsule().stroke(primary && !disabled ? Color.clear : QuenyaTheme.line, lineWidth: 1))
        }
        .buttonStyle(.plain)
        .disabled(disabled || busy)
        .accessibilityLabel(title)
        .accessibilityValue(busy ? "Loading" : "")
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
                    .foregroundStyle(selected ? QuenyaTheme.canvas : outlined ? QuenyaTheme.action : QuenyaTheme.softInk)
                    .opacity(busy ? 0 : 1)
                if busy {
                    ProgressView().controlSize(.small)
                        .tint(selected ? QuenyaTheme.canvas : outlined ? QuenyaTheme.action : QuenyaTheme.softInk)
                }
            }
                .padding(.horizontal, 14)
                .frame(minHeight: 44)
                .background(selected ? QuenyaTheme.ink : (outlined ? Color.clear : QuenyaTheme.inset), in: Capsule())
                .overlay(Capsule().stroke(outlined ? QuenyaTheme.action.opacity(0.35) : .clear, lineWidth: 1))
        }
        .buttonStyle(.plain)
        .disabled(disabled || busy)
        .opacity(disabled && !busy ? 0.5 : 1)
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityLabel(title)
        .accessibilityValue(busy ? "Loading" : "")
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
                Text(message).font(.subheadline).foregroundStyle(QuenyaTheme.ink)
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
        .background(QuenyaTheme.warning.opacity(0.14), in: RoundedRectangle(cornerRadius: 16))
    }
}

struct LoadingLabel: View {
    let title: String
    var dark = false

    var body: some View {
        HStack(spacing: 10) {
            ProgressView().tint(QuenyaTheme.action)
            Text(title).font(.subheadline).foregroundStyle(QuenyaTheme.softInk)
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
