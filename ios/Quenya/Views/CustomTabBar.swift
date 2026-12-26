import SwiftUI

struct CustomTabBar: View {
    let selection: AppTab
    let select: (AppTab) -> Void

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Namespace private var namespace

    var body: some View {
        mono
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
        .sensoryFeedback(.selection, trigger: selection)
    }

    private var mono: some View {
        HStack(spacing: 0) {
            ForEach(AppTab.allCases) { tab in
                let active = tab == selection
                Button { choose(tab) } label: {
                    VStack(spacing: 4) {
                        Image(systemName: tab.symbol)
                            .font(.system(size: 21, weight: .light))
                        Text(tab.title).font(.caption)
                    }
                    .foregroundStyle(active ? QuenyaTheme.ink : QuenyaTheme.muted)
                    .frame(maxWidth: .infinity, minHeight: 54)
                    .contentShape(Rectangle())
                    .background {
                        if active {
                            Capsule().fill(QuenyaTheme.webSegmentSelected)
                                .matchedGeometryEffect(id: "tab", in: namespace)
                        }
                    }
                }
                .buttonStyle(.plain)
                .accessibilityLabel(tab.title)
                .accessibilityAddTraits(active ? .isSelected : [])
            }
        }
        .foregroundStyle(QuenyaTheme.ink)
        .padding(6)
        .background(QuenyaTheme.webSurface, in: Capsule())
        .overlay(Capsule().stroke(QuenyaTheme.line, lineWidth: 0.5))
        .shadow(color: QuenyaTheme.ink.opacity(0.08), radius: 8, y: 3)
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(QuenyaTheme.webPhone.ignoresSafeArea(edges: .bottom))
    }

    private func choose(_ tab: AppTab) {
        guard tab != selection else { return }
        withAnimation(reduceMotion ? nil : .spring(response: 0.38, dampingFraction: 0.8)) { select(tab) }
    }
}
