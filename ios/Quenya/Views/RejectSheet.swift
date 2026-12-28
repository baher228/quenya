import SwiftUI

struct RejectSheet: View {
    @Environment(AppState.self) private var state
    @Environment(\.dismiss) private var dismiss
    let boardId: String
    @State private var ownReason = ""
    @State private var pendingReason = ""
    @FocusState private var reasonFocused: Bool
    let outfit: Outfit
    private let reasons = [
        "Too generic", "Colours don't work together", "Too expensive",
        "Wrong fit for me", "Too theatrical"
    ]

    private var verdictKey: String { "verdict.\(outfit.id)" }
    private var busy: Bool { state.busy.isBusy(verdictKey) }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Choose one reason to send feedback, or write your own.")
                        .font(.subheadline).foregroundStyle(QuenyaTheme.muted)
                    ForEach(reasons, id: \.self) { reason in
                        Button {
                            pendingReason = reason
                            Task { await submit(reason) }
                        } label: {
                            HStack {
                                Text(reason).foregroundStyle(QuenyaTheme.ink)
                                Spacer()
                                if busy && pendingReason == reason { ProgressView().tint(QuenyaTheme.sage) }
                                else { Image(systemName: "arrow.right").foregroundStyle(QuenyaTheme.rust) }
                            }
                            .padding(13)
                            .background(QuenyaTheme.surface, in: RoundedRectangle(cornerRadius: 13))
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .disabled(busy)
                    }
                    TextField("Another reason", text: $ownReason)
                        .font(.body)
                        .disabled(busy)
                        .focused($reasonFocused)
                        .submitLabel(.send)
                        .onSubmit {
                            reasonFocused = false
                            pendingReason = ownReason.trimmingCharacters(in: .whitespacesAndNewlines)
                            Task { await submit(pendingReason) }
                        }
                        .padding(12)
                        .background(QuenyaTheme.webSurface2, in: RoundedRectangle(cornerRadius: 12))
                        .overlay(RoundedRectangle(cornerRadius: 12).stroke(QuenyaTheme.webLine2, lineWidth: 1))
                        .onChange(of: ownReason) { _, value in if value.count > 200 { ownReason = String(value.prefix(200)) } }
                    PillButton(
                        title: "Send feedback",
                        primary: true,
                        disabled: ownReason.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                        busy: busy && !reasons.contains(pendingReason), fullWidth: true
                    ) {
                        pendingReason = ownReason.trimmingCharacters(in: .whitespacesAndNewlines)
                        Task { await submit(pendingReason) }
                    }
                    .frame(maxWidth: .infinity)
                    if let error = state.busy.error(verdictKey) {
                        ErrorPanel(message: error) { Task { await submit(pendingReason) } }
                    }
                }
                .quenyaPage()
                .padding(20)
            }
            .background(QuenyaTheme.webPhone)
            .scrollDismissesKeyboard(.interactively)
            .dismissKeyboardOnTap()
            .navigationTitle("Not for me")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Cancel") { dismiss() }.disabled(busy).foregroundStyle(QuenyaTheme.ink)
                }
            }
        }
        .quenyaSheet()
        .interactiveDismissDisabled(busy)
        .presentationDetents([.height(570), .large])
        .keyboardDoneToolbar()
    }

    private func submit(_ reason: String) async {
        guard !busy, !reason.isEmpty else { return }
        if await state.verdict(outfit, like: false, reason: reason, styleId: boardId) { dismiss() }
    }
}
