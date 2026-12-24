import SwiftUI

struct CustomTabBar: View {
    let selection: AppTab
    let select: (AppTab) -> Void

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Namespace private var namespace

    var body: some View {
        HStack(spacing: 0) {
            ForEach(AppTab.allCases) { tab in
                let active = tab == selection
                Button { choose(tab) } label: {
                    VStack(spacing: 2) {
                        Image(systemName: tab.symbol)
                            .symbolVariant(active ? .fill : .none)
                            .font(.system(size: 22, weight: active ? .semibold : .regular))
                            .frame(height: 25)
                        Text(tab.title)
                            .font(.caption2.weight(active ? .semibold : .medium))
                            .lineLimit(1)
                            .minimumScaleFactor(0.8)
                    }
                    .foregroundStyle(active ? QuenyaTheme.ink : QuenyaTheme.webMuted)
                    .frame(maxWidth: .infinity, minHeight: 52)
                    .contentShape(Rectangle())
                    .background {
                        if active {
                            Capsule().fill(QuenyaTheme.softFlax)
                                .matchedGeometryEffect(id: "tab", in: namespace)
                        }
                    }
                }
                .buttonStyle(.plain)
                .accessibilityLabel(tab.title)
                .accessibilityAddTraits(active ? .isSelected : [])
            }
        }
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
        .sensoryFeedback(.selection, trigger: selection)
        .padding(4)
        .background {
            Capsule()
                .fill(QuenyaTheme.webSurface)
                .shadow(color: QuenyaTheme.ink.opacity(0.10), radius: 10, y: 4)
        }
        .overlay(Capsule().strokeBorder(QuenyaTheme.webLine.opacity(0.6), lineWidth: 0.5))
        .frame(maxWidth: 480)
        .padding(.horizontal, 16)
        .padding(.vertical, 6)
    }

    private func choose(_ tab: AppTab) {
        guard tab != selection else { return }
        withAnimation(reduceMotion ? nil : .spring(response: 0.38, dampingFraction: 0.8)) { select(tab) }
    }
}
