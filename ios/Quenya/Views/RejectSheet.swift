import SwiftUI

struct RejectSheet: View {
    let boardId: String
    let outfit: Outfit

    var body: some View {
        NavigationStack {
            OutfitFeedback(boardId: boardId, outfit: outfit)
        }
        .quenyaSheet()
        .presentationDetents([.height(570), .large])
    }
}

struct OutfitFeedback: View {
    @Environment(AppState.self) private var state
    @Environment(\.dismiss) private var dismiss
    let boardId: String
    @State private var ownReason = ""
    @State private var pendingReason = ""
    @State private var lastSubmitted = ""
    @FocusState private var reasonFocused: Bool
    let outfit: Outfit
    var onRebuild: (() -> Void)? = nil
    private var rebuilding: Bool { onRebuild != nil }
    private let reasons = [
        "Too generic", "Colours don't work together", "Too expensive",
        "Wrong fit for me", "Too theatrical"
    ]

    private var verdictKey: String { "verdict.\(outfit.id)" }
    private var busy: Bool { state.busy.isBusy(verdictKey) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 8) {
                Text(rebuilding ? "Feedback informs future picks. Rebuilding uses one outfit and keeps locked pieces." : "Choose a reason or write your own. This saves feedback without using a build or changing your bookmarks.")
                    .font(.subheadline).foregroundStyle(QuenyaTheme.muted)
                ForEach(reasons, id: \.self) { reason in
                    Button {
                        pendingReason = reason
                        if rebuilding { ownReason = ""; reasonFocused = false }
                        else { Task { await submit(reason) } }
                    } label: {
                        HStack {
                            Text(reason).foregroundStyle(QuenyaTheme.ink)
                            Spacer()
                            if busy && pendingReason == reason { ProgressView().tint(QuenyaTheme.action) }
                            else if rebuilding {
                                Image(systemName: pendingReason == reason ? "checkmark.circle.fill" : "circle")
                                    .foregroundStyle(QuenyaTheme.action)
                            } else { Image(systemName: "arrow.right").foregroundStyle(QuenyaTheme.accent) }
                        }
                        .padding(13)
                        .background(QuenyaTheme.inset, in: RoundedRectangle(cornerRadius: 13))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .disabled(busy)
                    .accessibilityAddTraits(rebuilding && pendingReason == reason ? .isSelected : [])
                }
                TextField("Another reason", text: $ownReason)
                    .font(.body)
                    .disabled(busy)
                    .focused($reasonFocused)
                    .submitLabel(rebuilding ? .done : .send)
                    .onSubmit {
                        reasonFocused = false
                        guard !rebuilding else { return }
                        pendingReason = ownReason.trimmingCharacters(in: .whitespacesAndNewlines)
                        Task { await submit(pendingReason) }
                    }
                    .padding(12)
                    .background(QuenyaTheme.inset, in: RoundedRectangle(cornerRadius: 12))
                    .overlay(RoundedRectangle(cornerRadius: 12).stroke(QuenyaTheme.border, lineWidth: 1))
                    .onChange(of: ownReason) { _, value in
                        if rebuilding && !value.isEmpty { pendingReason = "" }
                        if value.count > 200 { ownReason = String(value.prefix(200)) }
                    }
                PillButton(
                    title: rebuilding ? "Send feedback and rebuild" : "Send feedback",
                    primary: true,
                    disabled: input.isEmpty || busy,
                    busy: busy && (rebuilding || !reasons.contains(pendingReason)), fullWidth: true
                ) {
                    pendingReason = input
                    Task { await submit(pendingReason) }
                }
                .frame(maxWidth: .infinity)
                if rebuilding && input.isEmpty {
                    Button("Rebuild without feedback") { onRebuild?() }
                        .frame(maxWidth: .infinity, minHeight: 44).disabled(busy)
                }
                if let error = state.busy.error(verdictKey) {
                    ErrorPanel(message: error) { Task { await submit(lastSubmitted) } }
                }
            }
            .quenyaPage()
            .padding(20)
        }
        .background(QuenyaTheme.canvas)
        .scrollDismissesKeyboard(.interactively)
        .dismissKeyboardOnTap()
        .navigationTitle(rebuilding ? "What didn’t work?" : "Not for me")
        .navigationBarTitleDisplayMode(.inline)
        .navigationBarBackButtonHidden(busy)
        .toolbar {
            if !rebuilding {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Cancel") { dismiss() }.disabled(busy).foregroundStyle(QuenyaTheme.ink)
                }
            }
        }
        .interactiveDismissDisabled(busy)
        .keyboardDoneToolbar()
    }

    private var input: String {
        let typed = ownReason.trimmingCharacters(in: .whitespacesAndNewlines)
        return rebuilding && typed.isEmpty ? pendingReason : typed
    }

    private func submit(_ reason: String) async {
        guard !busy, !reason.isEmpty else { return }
        lastSubmitted = reason
        guard await state.verdict(outfit, like: false, reason: reason, styleId: boardId) else { return }
        if let onRebuild { onRebuild() } else { dismiss() }
    }
}
