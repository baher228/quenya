import SwiftUI
import UIKit

struct DeckView: View {
    @Environment(AppState.self) private var state
    @Environment(\.displayScale) private var displayScale
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @AppStorage("didLearnSwipe") private var didLearnSwipe = false
    @State private var selectedItem: Item?
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Button { state.picking = true } label: {
                    HStack(spacing: 8) {
                        Text(state.activeBoard?.label ?? "Choose style")
                            .font(.custom("Baskerville", size: 28, relativeTo: .title2))
                            .lineLimit(1)
                        Image(systemName: "chevron.down")
                            .font(.caption.bold())
                            .foregroundStyle(QuenyaTheme.action)
                    }
                    .frame(minHeight: 44)
                }
                .buttonStyle(.plain)
                .accessibilityHint("Change style")
                Spacer()
                if state.swipedCount > 0 && !state.deck.isEmpty && state.canBuild && !state.swipeLimitReached {
                    Button { Task { await state.deckDone() } } label: {
                        ViewThatFits(in: .horizontal) {
                            Label(state.buildTitle, systemImage: "hanger").fixedSize()
                            Image(systemName: "hanger")
                        }
                            .font(.footnote.weight(.medium))
                            .padding(.horizontal, 13).frame(minHeight: 44)
                            .overlay(Capsule().stroke(QuenyaTheme.border))
                    }
                    .accessibilityLabel(state.buildTitle)
                }
                if !state.canBuild && !state.swipeLimitReached {
                    Button("View outfits") { state.setTab(.outfits) }
                        .font(.subheadline.weight(.medium)).frame(minHeight: 44)
                }
                ProfileButton()
            }
            .padding(.bottom, 10)

            if !didLearnSwipe && state.swipedCount == 0 && !state.deck.isEmpty && state.canBuild {
                Text("Swipe once to build here, or open Outfits to start from your brief.")
                    .font(.footnote).foregroundStyle(QuenyaTheme.softInk).padding(.bottom, 8)
            }
            if let count = state.allowances?.swipes.remaining, (1...10).contains(count) {
                Text(count == 1 ? "1 swipe left today" : "\(count) swipes left today")
                    .font(.footnote.monospacedDigit()).foregroundStyle(QuenyaTheme.muted)
                    .padding(.bottom, 6)
            }
            if let error = state.tasteUpdateError {
                ErrorPanel(
                    message: error,
                    retry: { Task { await state.runUpdate() } },
                    dismiss: { state.dismissTasteUpdateError() }
                )
                    .padding(.bottom, 8)
            }

            GeometryReader { geometry in
                let bucket = ImageCache.pixelBucket(for: geometry.size, scale: displayScale)
                let ahead = state.deck.dropFirst(3).prefix(3).compactMap(\.imagePath)
                ZStack {
                    if let quota = state.allowances?.swipes, quota.remaining == 0 {
                        VStack(spacing: 18) {
                            Text("That’s today’s edit.")
                                .font(.custom("Baskerville", size: 34, relativeTo: .title))
                            Text("More pieces on \(quota.resetLabel).")
                                .font(.subheadline).foregroundStyle(QuenyaTheme.muted)
                            if state.canBuild {
                                PillButton(title: state.buildTitle, primary: true, dark: true) {
                                    Task { await state.deckDone() }
                                }
                            }
                            Button("View outfits") { state.setTab(.outfits) }.frame(minHeight: 44)
                        }
                        .multilineTextAlignment(.center)
                    } else if state.deck.isEmpty && state.deckLoading {
                        LoadingLabel(title: "Picking pieces for you", dark: true)
                    } else if state.deck.isEmpty, let error = state.deckError {
                        ErrorPanel(message: error) { Task { await state.reloadDeck() } }
                            .padding(.horizontal, 12)
                    } else if state.deck.isEmpty {
                        VStack(spacing: 14) {
                            if (state.taste?.counts["swipes_since_update"] ?? 0) > 0 {
                                Text("You’ve reached the last piece.")
                                    .font(.system(size: 20, weight: .semibold))
                                    .foregroundStyle(QuenyaTheme.ink)
                                Text(state.canBuild ? "Build an outfit from your picks or browse more pieces." : "View your outfits or browse more pieces.")
                                    .font(.system(size: 14))
                                    .foregroundStyle(QuenyaTheme.muted)
                                    .multilineTextAlignment(.center)
                                PillButton(title: state.canBuild ? state.buildTitle : "View outfits", primary: true, dark: true) {
                                    Task { await state.deckDone() }
                                }
                                PillButton(title: "Browse more", dark: true) { Task { await state.reloadDeck() } }
                            } else {
                                Text("No matches yet.")
                                    .font(.system(size: 20, weight: .semibold))
                                    .foregroundStyle(QuenyaTheme.ink)
                                Text("Try again in a moment or broaden your brief.")
                                    .font(.system(size: 14))
                                    .foregroundStyle(QuenyaTheme.muted)
                                    .multilineTextAlignment(.center)
                                PillButton(title: "Try again", primary: true, dark: true) {
                                    Task { await state.reloadDeck() }
                                }
                            }
                        }
                        .padding(24)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                    } else {
                        ForEach(Array(state.deck.prefix(3).enumerated().reversed()), id: \.element.id) { depth, item in
                            SwipeCard(
                                item: item,
                                depth: depth,
                                pixelBucket: bucket,
                                onOpen: { selectedItem = item }
                            ) { liked in
                                commit(item, liked: liked)
                            }
                            .scaleEffect(depth == 0 ? 1 : (depth == 1 ? 0.97 : 0.94))
                            .offset(x: CGFloat(depth) * 12 - 6)
                            .shadow(color: Color.black.opacity(0.12), radius: 5, y: 4)
                            .zIndex(Double(3 - depth))
                        }
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .task(id: PrefetchKey(paths: ahead, bucket: bucket)) {
                    await ImageCache.shared.prefetch(ahead, pixelBucket: bucket)
                }
            }
            .frame(minHeight: 190)
            if let item = state.deck.first, !state.swipeLimitReached {
                HStack {
                    Button("← Pass") { commit(item, liked: false) }.frame(minHeight: 44)
                    Spacer()
                    if !didLearnSwipe {
                        Text("Tap for details").font(.caption).foregroundStyle(QuenyaTheme.softInk)
                    }
                    Spacer()
                    Button("Keep →") { commit(item, liked: true) }
                        .foregroundStyle(QuenyaTheme.keep).frame(minHeight: 44)
                }
                .font(.subheadline.weight(.medium))
                .padding(.top, 6)
                .zIndex(-1) // A dragged card can extend beyond the deck’s bounds.
            }
        }
        .padding(.horizontal, 18)
        .padding(.top, 8)
        .padding(.bottom, 12)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(QuenyaTheme.canvas)
        .task(id: state.activeBoard?.id) { await state.ensureDeck() }
        .sheet(item: $selectedItem) { ItemDetailSheet(item: $0) }
    }

    private func commit(_ item: Item, liked: Bool) {
        guard state.deck.first?.id == item.id else { return }
        UIImpactFeedbackGenerator(style: .medium).impactOccurred()
        withAnimation(reduceMotion ? nil : .spring(response: 0.35, dampingFraction: 0.7)) {
            didLearnSwipe = true
            state.commitSwipe(item, liked: liked)
        }
    }
}

private struct PrefetchKey: Equatable {
    let paths: [String]
    let bucket: Int
}

private struct SwipeCard: View {
    let item: Item
    let depth: Int
    let pixelBucket: Int
    let onOpen: () -> Void
    let onDecide: (Bool) -> Void
    @State private var dragX: CGFloat = 0
    @State private var dragY: CGFloat = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var committed = false

    private var opacity: Double { min(1, Double(abs(dragX) / 90)) }

    var body: some View {
        GeometryReader { geometry in
            ZStack(alignment: .bottomLeading) {
                VStack(spacing: 0) {
                    QuenyaTheme.inset
                        .overlay {
                            GarmentImage(item: item, pixelBucket: pixelBucket,
                                         swipeInset: geometry.size.width * (item.tags?.slot == "shoes" ? 0.12 : 0.075))
                        }
                        .clipped()
                    VStack(alignment: .leading, spacing: 5) {
                        HStack(alignment: .firstTextBaseline) {
                            Text(item.displayBrand).font(.headline).lineLimit(1)
                            Spacer(minLength: 8)
                            Text(gbp(item.priceGbp)).font(.headline).monospacedDigit().fixedSize()
                        }
                        Text(item.productName).font(.body).lineLimit(2)
                        HStack(spacing: 8) {
                            Text(item.sizeLabel).foregroundStyle(QuenyaTheme.accent)
                                .underline(item.sizeWarning != nil)
                                .accessibilityLabel(item.sizeWarning ?? item.sizeLabel)
                            Text(provenance).lineLimit(1).foregroundStyle(QuenyaTheme.muted)
                        }.font(.footnote)
                    }
                    .layoutPriority(1)
                    .dynamicTypeSize(...DynamicTypeSize.xxLarge)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .foregroundStyle(QuenyaTheme.ink)
                    .padding(16)
                    .background(QuenyaTheme.card)
                }
                VStack {
                    HStack {
                        stamp("KEEP", color: QuenyaTheme.keep, leading: true)
                        Spacer()
                        stamp("PASS", color: QuenyaTheme.warning, leading: false)
                    }
                    Spacer()
                }
                .padding(16)
            }
            .frame(width: geometry.size.width, height: geometry.size.height)
            .clipShape(RoundedRectangle(cornerRadius: 18))
            .overlay(RoundedRectangle(cornerRadius: 18).stroke(QuenyaTheme.line, lineWidth: 1))
            .overlay {
                let keep = dragX > 0 ? min(1, Double(dragX / 90)) : 0
                let pass = dragX < 0 ? min(1, Double(-dragX / 90)) : 0
                ZStack {
                    RoundedRectangle(cornerRadius: 18)
                        .fill(LinearGradient(
                            colors: [
                                QuenyaTheme.warning.opacity(pass * 0.32),
                                .clear,
                                .clear,
                                QuenyaTheme.keep.opacity(keep * 0.32)
                            ],
                            startPoint: .leading,
                            endPoint: .trailing
                        ))
                    RoundedRectangle(cornerRadius: 18)
                        .stroke(QuenyaTheme.keep.opacity(keep), lineWidth: 2)
                    RoundedRectangle(cornerRadius: 18)
                        .stroke(QuenyaTheme.warning.opacity(pass), lineWidth: 2)
                }
                    .allowsHitTesting(false)
            }
            .contentShape(RoundedRectangle(cornerRadius: 18))
            #if DEBUG && targetEnvironment(simulator)
            .onAppear {
                if depth == 0 && AppConfig.isDemo && UserDefaults.standard.string(forKey: "QuenyaScreen") == "keep" {
                    dragX = 90
                }
            }
            #endif
            .offset(x: dragX, y: dragY)
            .rotationEffect(.degrees(reduceMotion ? 0 : Double(dragX / 22)))
            .gesture(
                DragGesture(minimumDistance: 8)
                    .onChanged { value in
                        guard depth == 0, !committed else { return }
                        dragX = value.translation.width
                        dragY = value.translation.height * 0.12
                    }
                    .onEnded { value in
                        guard depth == 0, !committed else { return }
                        let dx = value.translation.width
                        if abs(dx) > 90 || abs(value.predictedEndTranslation.width) > 250 {
                            let direction = dx == 0
                                ? (value.predictedEndTranslation.width.sign == .minus ? -1 : 1)
                                : (dx > 0 ? 1 : -1)
                            flyOut(liked: direction > 0, width: geometry.size.width)
                        } else {
                            withAnimation(reduceMotion ? nil : .spring(response: 0.35, dampingFraction: 0.7)) {
                                dragX = 0
                                dragY = 0
                            }
                        }
                    }
            )
            .accessibilityElement(children: .combine)
            .accessibilityHidden(depth != 0)
            .accessibilityAddTraits(.isButton)
            .accessibilityHint("Double tap for details. Swipe up or down for Keep and Pass actions.")
            .accessibilityAction { onOpen() }
            .accessibilityAction(named: "Pass") { flyOut(liked: false, width: geometry.size.width) }
            .accessibilityAction(named: "Keep") { flyOut(liked: true, width: geometry.size.width) }
            .onTapGesture {
                if depth == 0 && !committed && abs(dragX) < 5 { onOpen() }
            }
        }
    }

    private var provenance: String {
        let source = item.source == "vinted" ? "Vinted" : item.source == "retail" ? "Retail" : item.source
        return [item.tags?.condition.isEmpty == false ? item.tags?.condition : item.condition, source]
            .compactMap { $0 }
            .filter { !$0.isEmpty }
            .joined(separator: " · ")
    }

    @ViewBuilder
    private func stamp(_ title: String, color: Color, leading: Bool) -> some View {
        if opacity > 0.02 {
            Text(title)
                .font(.system(size: 12, weight: .heavy))
                .tracking(1.2)
                .foregroundStyle(QuenyaTheme.canvas)
                .padding(.horizontal, 10)
                .padding(.vertical, 5)
                .background(color, in: Capsule())
                .opacity(Double(dragX > 0 ? (leading ? opacity : 0) : (leading ? 0 : opacity)))
                .scaleEffect(0.85 + opacity * 0.25)
                .rotationEffect(.degrees(leading ? -8 : 8))
        }
    }

    private func flyOut(liked: Bool, width: CGFloat) {
        guard !committed else { return }
        committed = true
        if reduceMotion {
            onDecide(liked)
            return
        }
        withAnimation(.easeOut(duration: 0.24)) {
            dragX = (liked ? 1 : -1) * width * 1.5
            dragY = -24
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.24) {
            onDecide(liked)
        }
    }
}
