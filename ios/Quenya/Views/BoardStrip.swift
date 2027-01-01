import SwiftUI

struct StyleMenu: View {
    @Environment(AppState.self) private var state

    let hasEdits: Bool
    @State private var pending: Destination?
    @State private var showingStyleManager = false

    private enum Destination {
        case create
        case existing(Board)
    }

    private func choose(_ destination: Destination) {
        if hasEdits { pending = destination } else { switchStyle(destination) }
    }

    private func switchStyle(_ destination: Destination) {
        switch destination {
        case .create: state.startNewStyle()
        case .existing(let board): Task { await state.activateFromStrip(board) }
        }
    }

    private var title: String {
        if let board = state.switchingStyle { return board.label }
        return state.briefMode == .new ? "New style" : state.activeBoard?.label ?? "Choose style"
    }

    var body: some View {
        Menu {
            ForEach(state.boards) { board in
                Button {
                    if !board.active || state.briefMode == .new { choose(.existing(board)) }
                } label: {
                    if board.active && state.briefMode == .edit {
                        Label(board.label, systemImage: "checkmark")
                    } else {
                        Text(board.label)
                    }
                }
            }
            Divider()
            if state.canCreateStyle && state.briefMode != .new {
                Button("New style", systemImage: "plus") { choose(.create) }
            }
            Button("Rename styles", systemImage: "pencil") {
                showingStyleManager = true
            }
        } label: {
            HStack(spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Style").font(.footnote.weight(.medium)).foregroundStyle(QuenyaTheme.softInk)
                    Text(title)
                        .font(.custom("Baskerville", size: 42, relativeTo: .largeTitle))
                        .tracking(-1.2)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if state.switchingStyle != nil {
                    ProgressView().controlSize(.small)
                } else {
                    Image(systemName: "chevron.down").font(.subheadline.weight(.semibold))
                        .foregroundStyle(QuenyaTheme.action)
                }
            }
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .disabled(state.switchingStyle != nil || state.creatingBrief)
        .accessibilityAddTraits(.isHeader)
        .accessibilityLabel("Style")
        .accessibilityValue(title)
        .accessibilityHint("Choose or create a style")
        .confirmationDialog("Discard your unsaved changes?", isPresented: Binding(
            get: { pending != nil },
            set: { if !$0 { pending = nil } }
        ), titleVisibility: .visible, presenting: pending) { destination in
            Button("Discard changes", role: .destructive) { switchStyle(destination) }
            Button("Keep editing", role: .cancel) {}
        }
        .alert("Couldn’t switch styles", isPresented: Binding(
            get: { state.failedStyle != nil && state.selectedTab == .brief },
            set: { if !$0 { state.failedStyle = nil } }
        ), presenting: state.failedStyle) { board in
            Button("Retry") { Task { _ = await state.activateFromStrip(board) } }
            Button("Cancel", role: .cancel) {}
        } message: { board in
            Text(state.busy.error("style.activate.\(board.id)") ?? "Please try again.")
        }
        .sheet(isPresented: $showingStyleManager) {
            StyleManagementView()
                .presentationDetents([.medium, .large])
                .quenyaSheet()
        }
    }
}
