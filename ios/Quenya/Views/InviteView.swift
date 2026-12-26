import SwiftUI

struct InviteView: View {
    @Environment(AppState.self) private var state
    @State private var input = ""
    @State private var showingDebug = false
    @FocusState private var inviteFocused: Bool

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                Spacer(minLength: 42)
                Text("Quenya")
                    .font(.custom("Baskerville", size: 58, relativeTo: .largeTitle))
                    .accessibilityAddTraits(.isHeader)
                    .foregroundStyle(QuenyaTheme.ink)
                Text("Welcome to the private beta. Paste your invite link to start building your style.")
                    .font(.body)
                    .foregroundStyle(QuenyaTheme.softInk)
                TextField("Invite link or token", text: $input, axis: .vertical)
                    .font(.body)
                    .focused($inviteFocused)
                    .submitLabel(.go)
                    .onSubmit {
                        inviteFocused = false
                        Task { await state.redeemInvite(input) }
                    }
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.URL)
                    .padding(16)
                    .background(QuenyaTheme.webSurface2, in: RoundedRectangle(cornerRadius: 14))
                    .overlay(RoundedRectangle(cornerRadius: 14).stroke(QuenyaTheme.webLine2, lineWidth: 1))
                    .lineLimit(1...3)
                PillButton(
                    title: "Continue",
                    primary: true,
                    disabled: input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                    busy: state.busy.isBusy("auth.invite")
                ) {
                    Task { await state.redeemInvite(input) }
                }
                if case .signedOut(let message) = state.authPhase, let message {
                    ErrorPanel(message: message)
                }
                if state.isDebug {
                    Button("Debug") { showingDebug = true }
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(QuenyaTheme.muted)
                        .padding(.top, 12)
                }
                Spacer(minLength: 40)
            }
            .quenyaPage()
            .padding(24)
        }
        .background(QuenyaTheme.webPhone.ignoresSafeArea())
        .scrollDismissesKeyboard(.interactively)
        .dismissKeyboardOnTap()
        .keyboardDoneToolbar()
        .sheet(isPresented: $showingDebug) { DebugSettingsView() }
        .quenyaSheet()
    }
}
