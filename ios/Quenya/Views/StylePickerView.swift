import SwiftUI

struct StylePickerView: View {
    @Environment(AppState.self) private var state
    @State private var showingDebug = false
    @State private var tapCount = 0

    private var activating: Bool {
        state.switchingStyle != nil
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                HStack { H1(text: "Choose a style"); Spacer(); ProfileButton() }
                if state.boards.isEmpty {
                    Text("Start with a brief.")
                        .font(.system(size: 15))
                        .foregroundStyle(QuenyaTheme.muted)
                    PillButton(title: "Write a brief", primary: true) {
                        state.setTab(.brief)
                    }
                } else {
                    VStack(spacing: 0) {
                        ForEach(state.boards) { board in
                            let key = "style.activate.\(board.id)"
                            Button {
                                tapCount += 1
                                Task { await state.selectBoardForSwipe(board) }
                            } label: {
                                HStack(spacing: 10) {
                                    VStack(alignment: .leading, spacing: 5) {
                                        Text(board.label)
                                            .font(.system(size: 17, weight: .semibold))
                                            .foregroundStyle(QuenyaTheme.ink)
                                        Text([board.brief.season == "any" ? "Any season" : board.brief.season.capitalized, gbp(board.brief.budgetGbp), board.counts.swipes == 1 ? "1 swipe" : "\(board.counts.swipes) swipes"].filter { !$0.isEmpty }.joined(separator: " · "))
                                            .font(.footnote)
                                            .foregroundStyle(QuenyaTheme.muted)
                                    }
                                    Spacer()
                                    if state.busy.isBusy(key) {
                                        ProgressView().controlSize(.small).tint(QuenyaTheme.action)
                                    } else {
                                        Image(systemName: board.active ? "checkmark" : "chevron.right")
                                            .accessibilityHidden(true)
                                            .foregroundStyle(QuenyaTheme.accent)
                                    }
                                }
                                .padding(.vertical, 17)
                                .padding(.horizontal, 16)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .disabled(activating)
                            .accessibilityLabel(state.busy.isBusy(key) ? "Switching to \(board.label)" : board.label)
                            .accessibilityAddTraits(board.active ? .isSelected : [])
                            .sensoryFeedback(.impact(weight: .light), trigger: tapCount)
                            if board.id != state.boards.last?.id || state.canCreateStyle {
                                Divider().overlay(QuenyaTheme.line)
                            }
                        }
                        if state.canCreateStyle {
                            Button { state.startNewStyle() } label: {
                                HStack {
                                    VStack(alignment: .leading, spacing: 5) {
                                        Text("New style").font(.system(size: 16, weight: .semibold)).foregroundStyle(QuenyaTheme.ink)
                                        Text("Write a brief").font(.footnote).foregroundStyle(QuenyaTheme.muted)
                                    }
                                    Spacer()
                                    Image(systemName: "plus").foregroundStyle(QuenyaTheme.accent)
                                }
                                .padding(16)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .background(QuenyaTheme.inset, in: RoundedRectangle(cornerRadius: 20))
                    if let board = state.boards.first(where: { state.busy.error("style.activate.\($0.id)") != nil }),
                       let error = state.busy.error("style.activate.\(board.id)") {
                        ErrorPanel(message: error) { Task { await state.selectBoardForSwipe(board) } }
                    }
                }
                if state.isDebug {
                    Button("Debug") { showingDebug = true }
                        .font(.system(size: 13))
                        .foregroundStyle(QuenyaTheme.muted)
                }
            }
            .quenyaPage()
            .padding(18)
        }
        .scrollContentBackground(.hidden)
        .background(QuenyaTheme.canvas.ignoresSafeArea())
        .sheet(isPresented: $showingDebug) { DebugSettingsView() }
        .quenyaSheet()
    }
}

struct StyleManagementView: View {
    @Environment(AppState.self) private var state
    @Environment(\.dismiss) private var dismiss
    @State private var renamingBoard: Board?

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 10) {
                    ForEach(state.boards) { board in
                        HStack(spacing: 12) {
                            VStack(alignment: .leading, spacing: 5) {
                                Text(board.label)
                                    .font(.system(size: 17, weight: .semibold))
                                    .foregroundStyle(QuenyaTheme.ink)
                                if board.active {
                                    Text("Current style")
                                        .font(.footnote)
                                        .foregroundStyle(QuenyaTheme.muted)
                                }
                            }
                            Spacer(minLength: 8)
                            Button {
                                renamingBoard = board
                            } label: {
                                Image(systemName: "pencil")
                                    .font(.system(size: 15, weight: .semibold))
                                    .foregroundStyle(QuenyaTheme.action)
                                    .frame(minWidth: 44, minHeight: 44)
                                    .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                            .accessibilityLabel("Rename \(board.label)")
                        }
                        .padding(.leading, 16)
                        .padding(.trailing, 6)
                        .background(QuenyaTheme.card, in: RoundedRectangle(cornerRadius: 16))
                    }
                }
                .padding(18)
            }
            .scrollContentBackground(.hidden)
            .background(QuenyaTheme.canvas.ignoresSafeArea())
            .navigationTitle("Rename styles")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
        }
        .sheet(item: $renamingBoard) { board in
            RenameStyleSheet(board: board)
                .presentationDetents([.medium])
                .presentationDragIndicator(.visible)
                .quenyaSheet()
        }
    }
}

private struct RenameStyleSheet: View {
    @Environment(AppState.self) private var state
    @Environment(\.dismiss) private var dismiss

    let board: Board
    @State private var label: String
    @State private var requestError: String?
    @State private var saving = false

    private var trimmedLabel: String {
        label.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private var trimmedLabelLength: Int {
        trimmedLabel.unicodeScalars.count
    }

    private var canSave: Bool {
        !trimmedLabel.isEmpty && trimmedLabelLength <= 80 && trimmedLabel != board.label
    }

    init(board: Board) {
        self.board = board
        _label = State(initialValue: board.label)
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Style name", text: $label)
                        .textInputAutocapitalization(.words)
                        .autocorrectionDisabled()
                        .submitLabel(.done)
                        .onSubmit(save)
                        .onChange(of: label) { _, _ in requestError = nil }
                    Text("\(trimmedLabelLength)/80 characters")
                        .font(.footnote)
                        .foregroundStyle(QuenyaTheme.muted)
                }
                if let requestError {
                    Section {
                        Text(requestError)
                            .font(.footnote)
                            .foregroundStyle(QuenyaTheme.warning)
                    }
                }
            }
            .scrollContentBackground(.hidden)
            .background(QuenyaTheme.canvas.ignoresSafeArea())
            .navigationTitle("Rename style")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                        .disabled(saving)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save", action: save)
                        .disabled(!canSave || saving)
                }
            }
        }
        .interactiveDismissDisabled(saving)
    }

    private func save() {
        guard canSave, !saving else { return }
        saving = true
        requestError = nil
        Task {
            let renamed = await state.renameStyle(board, to: trimmedLabel)
            saving = false
            if renamed {
                dismiss()
            } else {
                requestError = state.busy.error("style.rename.\(board.id)")
                    ?? "Couldn’t rename this style. Please try again."
            }
        }
    }
}
