import SwiftUI

struct PhotoRouteSheet: View {
    @Environment(AppState.self) private var state
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var typeSize
    let upload: UploadResult
    @State private var pendingAssignment: Assignment?
    @State private var tapCount = 0

    private struct Assignment: Equatable {
        var boardId: String?
        var label: String?
        var title: String
    }

    private var matchingBoard: Board? {
        state.boards.first {
            !$0.active && $0.label.localizedCaseInsensitiveCompare(upload.route.label) == .orderedSame
        }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 13) {
                    H3(text: "This looks like \(upload.route.label).")
                    Text(upload.read.oneLine).font(.body).foregroundStyle(QuenyaTheme.muted)
                    Text(upload.route.reason).font(.subheadline).foregroundStyle(QuenyaTheme.muted)
                    if let matchingBoard {
                        routeButton(Assignment(boardId: matchingBoard.id, label: nil, title: "Add to \(matchingBoard.label)"))
                    } else if state.canCreateStyle {
                        routeButton(Assignment(boardId: nil, label: upload.route.label, title: "Create style “\(upload.route.label)”"))
                    }
                    if let active = state.activeBoard {
                        routeButton(Assignment(boardId: active.id, label: nil, title: "Add to \(active.label)"))
                    }
                    if let error = state.busy.error("photo.assign"), let pendingAssignment {
                        ErrorPanel(message: error) { Task { await assign(pendingAssignment) } }
                    }
                }
                .quenyaPage()
                .padding(18)
                .frame(maxHeight: .infinity, alignment: .topLeading)
            }
            .background(QuenyaTheme.webPhone)
            .navigationTitle("Choose a style")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }.disabled(state.busy.isBusy("photo.assign"))
                }
            }
            .interactiveDismissDisabled(state.busy.isBusy("photo.assign"))
            .navigationBarTitleDisplayMode(.inline)
        }
        .quenyaSheet()
        .presentationDetents(typeSize >= .xxLarge ? [.large] : [.height(345), .large])
        .sensoryFeedback(.impact(weight: .light), trigger: tapCount)
    }

    private func routeButton(_ assignment: Assignment) -> some View {
        let isSelected = pendingAssignment == assignment
        let title = assignment.title
        return Button {
            tapCount += 1
            Task { await assign(assignment) }
        } label: {
            HStack {
                Text(title).foregroundStyle(QuenyaTheme.ink)
                Spacer()
                if isSelected && state.busy.isBusy("photo.assign") {
                    ProgressView().controlSize(.small).tint(QuenyaTheme.sage)
                } else {
                    Image(systemName: "arrow.right").foregroundStyle(QuenyaTheme.rust)
                }
            }
            .padding(13)
            .background(QuenyaTheme.webSurface2, in: RoundedRectangle(cornerRadius: 13))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(state.busy.isBusy("photo.assign"))
        .accessibilityLabel(title)
        .accessibilityValue(isSelected && state.busy.isBusy("photo.assign") ? "Loading" : "")
    }

    private func assign(_ assignment: Assignment) async {
        pendingAssignment = assignment
        _ = await state.assignPhoto(upload, boardId: assignment.boardId, label: assignment.label)
    }
}
