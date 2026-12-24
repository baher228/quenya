import SwiftUI

struct TasteView: View {
    @Environment(AppState.self) private var state
    @State private var loading = false
    @State private var confirmingDelete = false

    private var profile: TasteProfile? { state.taste?.current?.profile }

    private var bars: [(String, Double)] {
        guard let profile else { return [] }
        return (Array(profile.likes) + Array(profile.avoids.mapValues { -$0 }))
            .sorted { $0.value > $1.value }
    }

    private var shownBars: [(String, Double)] {
        bars.count > 10 ? Array(bars.prefix(7)) + Array(bars.suffix(3)) : bars
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 15) {
                HStack {
                    Text("Taste").font(.custom("Baskerville", size: 42))
                    Spacer()
                    Button("Edit") { state.setTab(.brief) }
                        .font(.custom("Baskerville", size: 19))
                        .padding(.horizontal, 18).frame(minHeight: 44)
                        .overlay(Capsule().stroke(QuenyaTheme.webLine2))
                        .accessibilityHint("Edit your style brief")
                }
                styleHeader
                if state.updating {
                    HStack(spacing: 8) {
                        ProgressView().controlSize(.small).tint(QuenyaTheme.sage)
                        Text("Updating your taste…")
                            .font(.system(size: 12))
                            .foregroundStyle(QuenyaTheme.webMuted)
                    }
                }
                if let error = state.tasteUpdateError {
                    ErrorPanel(
                        message: error,
                        retry: { Task { await state.runUpdate() } },
                        dismiss: { state.dismissTasteUpdateError() }
                    )
                }
                if loading { LoadingLabel(title: "Loading your profile") }
                else if profile == nil, state.activeBoard != nil {
                    ErrorPanel(message: "Couldn’t load this style.") { Task { _ = await state.refreshTaste() } }
                } else if profile == nil {
                    PillButton(title: "Write your first brief", primary: true) { state.setTab(.brief) }
                }
                if let profile {
                    if !profile.palette.isEmpty {
                        HStack(spacing: 0) {
                            ForEach(Array(profile.palette.enumerated()), id: \.offset) { _, name in
                                FabricSample(name: name)
                            }
                        }
                        .frame(height: 122)
                        .padding(.vertical, 8)
                    }
                    VStack(spacing: 0) {
                        if let fit = shownBars.first(where: { $0.0.lowercased().contains("fit") && $0.1 > 0 }) {
                            detail("Fit", pretty(fit.0))
                        }
                        detail("Shopping", profile.conditionPreference == "both" ? "New & secondhand" : pretty(profile.conditionPreference))
                        if let brief = state.activeBoard?.brief {
                            if !brief.preferredBrands.isEmpty {
                                detail("Brands", brief.preferredBrands.joined(separator: ", "))
                            }
                            detail("Budget", "Up to " + gbp(brief.budgetGbp))
                        }
                    }
                    .padding(.bottom, 18)

                    if let core = state.taste?.core,
                       !core.rules.isEmpty || !core.likes.isEmpty || !core.avoids.isEmpty || !core.palette.isEmpty {
                        panel("Across your boards") {
                            if !core.rules.isEmpty {
                                ForEach(core.rules) { rule in
                                    Text("\(gbpText(rule.rule)) · \(rule.boards.joined(separator: ", "))")
                                        .font(.system(size: 12)).foregroundStyle(QuenyaTheme.softInk)
                                }
                            }
                            FlowLayout(spacing: 7) {
                                ForEach(uniqueTasteEntries(Array(core.likes) + core.avoids.mapValues { -$0 }, limit: 8), id: \.0) { key, value in
                                    ChoicePill(title: "\(value > 0 ? "+" : "−") \(pretty(key))", selected: false) {}
                                }
                                ForEach(core.palette, id: \.self) { colour in
                                    ChoicePill(title: colour, selected: false) {}
                                }
                            }
                        }
                    }

                    panel("This board") {
                        ForEach(Array(shownBars.enumerated()), id: \.offset) { _, entry in
                            TasteBar(name: pretty(entry.0), value: entry.1)
                        }
                    }

                    panel("Rules & palette") {
                        ForEach(profile.rules, id: \.self) { rule in
                            Text(gbpText(rule)).font(.system(size: 13)).foregroundStyle(QuenyaTheme.softInk)
                        }
                        FlowLayout(spacing: 7) {
                            ForEach(profile.palette, id: \.self) { colour in
                                ChoicePill(title: colour, selected: false) {}
                            }
                        }
                    }
                } else if state.taste != nil {
                    Text("No profile yet. Start with a brief.")
                        .font(.system(size: 14)).foregroundStyle(QuenyaTheme.muted)
                }

                if let history = state.taste?.history, !history.isEmpty {
                    panel("Model updates") {
                        ForEach(history.reversed()) { entry in
                            VStack(alignment: .leading, spacing: 7) {
                                HStack {
                                    Text("v\(entry.version)").font(.system(size: 14, weight: .semibold))
                                    Spacer()
                                    Text(entry.requestId ?? "")
                                        .font(.system(size: 10, design: .monospaced))
                                        .foregroundStyle(QuenyaTheme.muted)
                                }
                                let changes = entry.changes ?? entry.profile?.changes ?? []
                                if changes.isEmpty {
                                    Text("First read of your brief.")
                                        .font(.system(size: 12)).foregroundStyle(QuenyaTheme.muted)
                                } else {
                                    ForEach(Array(changes.enumerated()), id: \.offset) { _, change in
                                        Text(gbpText(change))
                                            .font(.system(size: 12)).foregroundStyle(QuenyaTheme.softInk)
                                    }
                                }
                            }
                            if entry.id != history.first?.id {
                                Divider().overlay(QuenyaTheme.line)
                            }
                        }
                    }
                }
                Button(role: .destructive) {
                    confirmingDelete = true
                } label: {
                    Text(state.busy.isBusy("auth.delete") ? "Deleting account…" : "Delete account")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
                .disabled(state.busy.isBusy("auth.delete"))
                .accessibilityLabel(state.busy.isBusy("auth.delete") ? "Loading" : "Delete account")
            }
            .quenyaPage()
            .padding(18)
        }
        .background(QuenyaTheme.cream)
        .refreshable { await refresh() }
        .task { if state.taste == nil { await refresh() } }
        .confirmationDialog(
            "Delete your Quenya account and all boards, swipes, outfits and taste data? This cannot be undone.",
            isPresented: $confirmingDelete,
            titleVisibility: .visible
        ) {
            Button("Delete account", role: .destructive) {
                Task { await state.deleteAccount() }
            }
            Button("Cancel", role: .cancel) {}
        }
    }

    private var styleHeader: some View {
        VStack(alignment: .leading, spacing: 6) {
            Menu {
                ForEach(state.boards) { board in
                    Button(board.label) { Task { _ = await state.activateFromStrip(board) } }
                }
                if state.canCreateStyle { Button("New style") { state.startNewStyle() } }
            } label: {
                Text(state.activeBoard?.label ?? "Your style")
                    .font(.custom("Baskerville", size: 46, relativeTo: .largeTitle))
                    .tracking(-1.8)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .buttonStyle(.plain)
            .accessibilityHint("Choose a style")

            if let profile {
                Text(gbpText(profile.summary))
                    .font(.custom("Baskerville", size: 23, relativeTo: .title2))
                    .tracking(-0.55)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .foregroundStyle(.black)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 23)
        .padding(.top, 74)
        .padding(.bottom, 20)
        .background(alignment: .top) {
            Image("TasteWash")
                .resizable()
                .frame(height: 188)
                .offset(y: -36)
                .allowsHitTesting(false)
                .accessibilityHidden(true)
        }
        .padding(.horizontal, -18)
    }

    private func detail(_ name: String, _ value: String) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Text(name)
            Spacer()
            Text(value)
                .font(.custom(value.contains("£") ? "TimesNewRomanPSMT" : "Baskerville", size: 21))
                .multilineTextAlignment(.trailing)
        }
        .font(.custom("Baskerville", size: 21))
        .padding(.vertical, 10)
        .overlay(alignment: .bottom) { Divider() }
    }

    private func panel<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            FieldLabel(text: title)
            content()
        }
        .padding(15)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(QuenyaTheme.surface, in: RoundedRectangle(cornerRadius: 17))
    }

    private func refresh() async {
        loading = true
        await state.refreshTaste()
        guard !Task.isCancelled else { return }
        loading = false
    }
}

private struct TasteBar: View {
    let name: String
    let value: Double

    var body: some View {
        HStack(spacing: 8) {
            Text(name).font(.system(size: 12)).frame(width: 100, alignment: .leading).lineLimit(1)
            GeometryReader { geometry in
                ZStack(alignment: value < 0 ? .trailing : .leading) {
                    Rectangle().fill(QuenyaTheme.cream)
                    Rectangle()
                        .fill(value < 0 ? QuenyaTheme.rust : QuenyaTheme.ink)
                        .frame(width: geometry.size.width * min(1, abs(value)))
                }
            }
            .frame(height: 6)
            Text("\(value > 0 ? "+" : "−")\(abs(value), specifier: "%.1f")")
                .font(.system(size: 10, design: .monospaced))
                .frame(width: 36, alignment: .trailing)
        }
        .foregroundStyle(QuenyaTheme.softInk)
    }
}

private struct FabricSample: View {
    let name: String
    private static let colours: [String: UInt32] = [
        "cream": 0xEBD9BA, "navy": 0x252735, "olive": 0x6F653C, "black": 0x24201E,
        "brown": 0x75472E, "tan": 0xBD926C, "white": 0xFFFDF7, "grey": 0x878582,
        "red": 0xA23827, "blue": 0x45688B, "green": 0x405D42, "beige": 0xCCB898,
        "pink": 0xDAA7A6, "charcoal": 0x373639, "khaki": 0x99865C, "oat": 0xE1C8A2
    ]

    var body: some View {
        Canvas { context, size in
            for i in stride(from: -size.height, to: size.width, by: 2) {
                var thread = Path()
                thread.move(to: CGPoint(x: i, y: 0))
                thread.addLine(to: CGPoint(x: i + size.height, y: size.height))
                context.stroke(thread, with: .color(.white.opacity(0.18)), lineWidth: 0.7)
            }
            for y in stride(from: 0, to: size.height, by: 3) {
                context.fill(Path(CGRect(x: 0, y: y, width: size.width, height: 0.7)),
                             with: .color(.black.opacity(0.12)))
            }
        }
        .background(Color(hex: Self.colours[name.lowercased()] ?? 0xB8A995))
        .clipped()
        .accessibilityLabel(name)
    }
}
