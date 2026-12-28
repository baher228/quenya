import SwiftUI

extension View {
    func destination(_ tab: AppTab) -> some View {
        modifier(TabDestination(tab: tab))
    }
}

private struct TabDestination: ViewModifier {
    @Environment(AppState.self) private var state
    let tab: AppTab

    func body(content: Content) -> some View {
        content
            .overlay(alignment: .bottom) {
                if state.selectedTab == tab, let toast = state.toast {
                    ToastView(toast: toast) {
                        state.toast = nil
                        state.setTab(.taste)
                    }
                }
            }
            .tabItem {
                Label(tab.title, systemImage: tab.symbol).environment(\.symbolVariants, .none)
            }
            .tag(tab)
    }
}

struct ProfileButton: View {
    @Environment(AppState.self) private var state

    var body: some View {
        Button { state.presentedSheet = .profile } label: {
            Group {
                if let initial = state.fitProfile?.details.name.first {
                    Text(String(initial).uppercased()).font(.custom("Baskerville", fixedSize: 22))
                } else {
                    Image(systemName: "person").font(.body)
                }
            }
            .foregroundStyle(QuenyaTheme.webPhone)
            .frame(width: 36, height: 36)
            .background(QuenyaTheme.sage, in: Circle())
            .frame(width: 44, height: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Profile")
    }
}
