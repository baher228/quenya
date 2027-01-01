import SwiftUI

// Older profiles store signed scores, newer ones may store magnitudes.
func tastePreferences(likes: [String: Double], avoids: [String: Double]) -> [(String, Double)] {
    let entries = likes.merging(avoids.mapValues { -abs($0) }) { _, avoid in avoid }
    return uniqueTasteEntries(entries.filter { $0.value != 0 }.sorted {
        $0.value == $1.value ? $0.key < $1.key : $0.value > $1.value
    })
}

struct TasteView: View {
    @Environment(AppState.self) private var state

    private var profile: TasteProfile? { state.taste?.current?.profile }

    private var bars: [(String, Double)] {
        guard let profile else { return [] }
        return tastePreferences(likes: profile.likes, avoids: profile.avoids)
    }

    private var shownBars: [(String, Double)] {
        bars.count > 10 ? Array(bars.prefix(7)) + Array(bars.suffix(3)) : bars
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 15) {
                HStack {
                    Text("Taste")
                        .font(.custom("Baskerville", size: 42, relativeTo: .largeTitle))
                        .accessibilityAddTraits(.isHeader)
                    Spacer()
                    if state.activeBoard != nil {
                        Button(state.briefMode == .new ? "Draft" : "Edit") { state.setTab(.brief) }
                            .font(.subheadline.weight(.medium))
                            .padding(.horizontal, 18).frame(minHeight: 44)
                            .overlay(Capsule().stroke(QuenyaTheme.border))
                            .accessibilityHint(state.briefMode == .new ? "Resume your new style" : "Edit your style brief")
                    }
                    ProfileButton()
                }
                if state.activeBoard != nil { styleHeader }
                else {
                    FirstStylePrompt(message: "Your brief and swipes shape the colours, cuts and brands you’ll see here.")
                }
                if state.updating {
                    HStack(spacing: 8) {
                        ProgressView().controlSize(.small).tint(QuenyaTheme.action)
                        Text("Updating your taste…")
                            .font(.footnote)
                            .foregroundStyle(QuenyaTheme.muted)
                    }
                }
                if let error = state.tasteUpdateError {
                    ErrorPanel(
                        message: error,
                        retry: { Task { await state.runUpdate() } },
                        dismiss: { state.dismissTasteUpdateError() }
                    )
                }
                if state.refreshingTaste && profile == nil { LoadingLabel(title: "Loading your profile") }
                else if state.taste == nil, state.activeBoard != nil {
                    ErrorPanel(message: "Couldn’t load this style.") { Task { _ = await state.refreshTaste() } }
                }
                if let profile, state.activeBoard != nil {
                    if !profile.palette.isEmpty {
                        HStack(spacing: 0) {
                            ForEach(Array(profile.palette.enumerated()), id: \.offset) { _, name in
                                FabricSample(name: name)
                            }
                        }
                        .frame(height: 110)
                        Text(profile.palette.map { pretty($0) }.joined(separator: ", "))
                            .font(.footnote)
                            .foregroundStyle(QuenyaTheme.muted)
                    }
                    VStack(spacing: 0) {
                        if let fit = shownBars.first(where: { $0.0.lowercased().contains("fit") && $0.1 > 0 }) {
                            detail("Fit", pretty(fit.0))
                        }
                        detail("Condition", profile.conditionPreference == "both" ? "New & secondhand" : pretty(profile.conditionPreference))
                        if let brief = state.activeBoard?.brief {
                            if !brief.shoppingPreferences.isEmpty {
                                detail("Shopping for", brief.shoppingPreferences.joined(separator: " · "))
                            }
                            if !brief.preferredBrands.isEmpty {
                                detail("Brands", brief.preferredBrands.joined(separator: ", "))
                            }
                            detail("Budget", "Up to " + gbp(brief.budgetGbp))
                        }
                    }
                    .padding(.bottom, 18)

                    if let core = state.taste?.core,
                       !core.rules.isEmpty || !core.likes.isEmpty || !core.avoids.isEmpty || !core.palette.isEmpty {
                        panel("Across your styles") {
                            if !core.rules.isEmpty {
                                ForEach(core.rules) { rule in
                                    Text("\(gbpText(rule.rule)) · \(rule.boards.joined(separator: ", "))")
                                        .font(.footnote).foregroundStyle(QuenyaTheme.softInk)
                                }
                            }
                            FlowLayout(spacing: 7) {
                                ForEach(tastePreferences(likes: core.likes, avoids: core.avoids).prefix(8), id: \.0) { key, value in
                                    Text("\(value > 0 ? "+" : "−") \(pretty(key))").font(.footnote)
                                }
                                ForEach(core.palette, id: \.self) { colour in
                                    Text(colour).font(.footnote)
                                }
                            }
                        }
                    }

                    if !shownBars.isEmpty {
                        panel("Style preferences") {
                            ForEach([true, false], id: \.self) { positive in
                                let names = shownBars.filter { positive ? $0.1 > 0 : $0.1 < 0 }
                                if !names.isEmpty {
                                    VStack(alignment: .leading, spacing: 4) {
                                        Text(positive ? "More of" : "Less of")
                                            .font(.footnote.weight(.medium)).foregroundStyle(QuenyaTheme.muted)
                                        Text(names.map { pretty($0.0) }.joined(separator: ", "))
                                            .font(.subheadline).foregroundStyle(QuenyaTheme.ink)
                                    }
                                }
                            }
                        }
                    }
                    if !profile.rules.isEmpty {
                        panel("Styling notes") {
                            ForEach(profile.rules, id: \.self) { rule in
                                Text(gbpText(rule)).font(.subheadline).foregroundStyle(QuenyaTheme.softInk)
                            }
                        }
                    }
                } else if state.activeBoard != nil && state.taste != nil && !state.refreshingTaste {
                    Text("For example, you might prefer relaxed cuts and muted colours. Swipe to discover your own preferences.")
                        .font(.system(size: 14)).foregroundStyle(QuenyaTheme.muted)
                }

                if let history = state.taste?.history, !history.isEmpty {
                    panel("How your style has changed") {
                        ForEach(history.reversed()) { entry in
                            VStack(alignment: .leading, spacing: 7) {
                                Text("Update \(entry.version)").font(.subheadline.weight(.medium))
                                let changes = entry.changes ?? entry.profile?.changes ?? []
                                if changes.isEmpty {
                                    Text(entry.id == history.first?.id ? "First read of your brief." : "No changes to your preferences.")
                                        .font(.footnote).foregroundStyle(QuenyaTheme.muted)
                                } else {
                                    ForEach(Array(changes.enumerated()), id: \.offset) { _, change in
                                        Text(gbpText(change))
                                            .font(.footnote).foregroundStyle(QuenyaTheme.softInk)
                                    }
                                }
                            }
                            if entry.id != history.first?.id {
                                Divider().overlay(QuenyaTheme.line)
                            }
                        }
                    }
                }
            }
            .quenyaPage()
            .padding(18)
        }
        .background(QuenyaTheme.canvas)
        .refreshable { await refresh() }
        .task { if state.activeBoard != nil && state.taste == nil && !state.refreshingTaste { await refresh() } }
    }

    private var styleHeader: some View {
        VStack(alignment: .leading, spacing: 6) {
            Menu {
                ForEach(state.boards) { board in
                    Button(board.label) { Task { _ = await state.activateFromStrip(board) } }
                }
                if state.canCreateStyle { Button("New style") { state.startNewStyle() } }
            } label: {
                HStack(spacing: 10) {
                    Text(state.activeBoard?.label ?? "Your style")
                        .font(.custom("Baskerville", size: 46, relativeTo: .largeTitle))
                        .tracking(-1.8)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    Image(systemName: "chevron.down").font(.footnote.bold())
                        .foregroundStyle(QuenyaTheme.action).accessibilityHidden(true)
                }
            }
            .buttonStyle(.plain)
            .accessibilityHint("Choose a style")

            if let profile {
                Text("Learned from your brief and feedback. Edit your brief to change your requirements.")
                    .font(.footnote).foregroundStyle(QuenyaTheme.softInk)
                Text(gbpText(profile.summary))
                    .font(.custom("Baskerville", size: 23, relativeTo: .title2))
                    .tracking(-0.55)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .foregroundStyle(QuenyaTheme.ink)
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
            Text(name).foregroundStyle(QuenyaTheme.muted)
            Spacer()
            Text(value)
                .font(.body.weight(.medium))
                .multilineTextAlignment(.trailing)
        }
        .font(.subheadline)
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
        .background(QuenyaTheme.inset, in: RoundedRectangle(cornerRadius: 17))
    }

    private func refresh() async {
        guard state.activeBoard != nil else { return }
        await state.refreshTaste()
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
