import SwiftUI

struct ItemDetailSheet: View {
    @Environment(AppState.self) private var state
    @Environment(\.dismiss) private var dismiss
    let item: Item
    @State private var note = ""
    @State private var busy = BusyTracker()
    @State private var submitted = false
    private var admin: Bool { state.user?.role == "admin" }
    @State private var safari: SafariTarget?
    @State private var tags: ItemTags?
    @FocusState private var noteFocused: Bool

    private var provenance: String {
        let source = item.source == "vinted" ? "Vinted" : item.source == "retail" ? "Retail" : item.source
        return [source, tags?.condition ?? item.condition].compactMap { $0 }.joined(separator: " · ")
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    RemoteImage(path: item.imagePath, contentMode: .fit, preview: item.imagePreview)
                        .containerRelativeFrame(.vertical) { height, _ in min(430, max(228, height * 0.50)) }
                        .clipShape(RoundedRectangle(cornerRadius: 12))
                    VStack(alignment: .leading, spacing: 7) {
                        HStack(alignment: .firstTextBaseline) {
                            Text(item.displayBrand).font(.headline)
                            Spacer()
                            Text(gbp(item.priceGbp)).font(.headline).monospacedDigit()
                        }
                        Text(item.productName).font(.body)
                        Text(provenance).font(.subheadline).foregroundStyle(QuenyaTheme.muted)
                        if let warning = item.sizeWarning {
                            Label(warning, systemImage: "ruler")
                                .font(.subheadline.weight(.medium)).foregroundStyle(QuenyaTheme.accent)
                            Text("Check the size and measurements on the original listing.")
                                .font(.footnote).foregroundStyle(QuenyaTheme.muted)
                        } else if let size = item.size, !size.isEmpty {
                            Label("Size " + size, systemImage: "ruler").font(.subheadline)
                        } else {
                            Label("Size unknown · Check the original listing", systemImage: "ruler").font(.subheadline)
                        }
                    }
                    if let url = URL(string: item.sourceUrl), ["https", "http"].contains(url.scheme?.lowercased() ?? ""), url.host != nil {
                        Button { safari = SafariTarget(url: url) } label: {
                            Label(listingTitle, systemImage: "arrow.up.right")
                                .font(.subheadline.weight(.semibold))
                                .padding(.horizontal, 14)
                                .frame(maxWidth: .infinity, minHeight: 48)
                                .background(QuenyaTheme.ink, in: Capsule())
                                .foregroundStyle(QuenyaTheme.canvas)
                        }
                    }
                    if let tags {
                        VStack(spacing: 0) {
                            tagRow("Read as", tags.oneLine)
                            tagRow("Category", "\(tags.slot) · \(tags.category)")
                            tagRow("Style", tags.aesthetics.joined(separator: ", "))
                            tagRow("Colour", tags.colours.joined(separator: ", ") + (tags.era == "unknown" ? "" : " · \(tags.era)"))
                        }
                        .padding(12)
                        .background(QuenyaTheme.inset, in: RoundedRectangle(cornerRadius: 16))
                    }

                    DisclosureGroup(admin ? "Correct listing tags" : "Suggest a correction") {
                        VStack(alignment: .leading, spacing: 10) {
                            TextField("e.g. This is a 90s cut", text: $note)
                                .font(.body)
                                .accessibilityLabel("What should we change?")
                                .focused($noteFocused)
                                .submitLabel(.done)
                                .onSubmit { noteFocused = false }
                                .textInputAutocapitalization(.sentences)
                                .padding(12)
                                .background(QuenyaTheme.inset, in: RoundedRectangle(cornerRadius: 12))
                                .overlay(RoundedRectangle(cornerRadius: 12).stroke(QuenyaTheme.border, lineWidth: 1))
                                .onChange(of: note) { _, value in if !value.isEmpty { submitted = false }; if value.count > 300 { note = String(value.prefix(300)) } }
                            PillButton(title: "Send correction", primary: true, disabled: note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, busy: busy.isBusy("item.tags"), fullWidth: true) {
                                Task { await correct() }
                            }
                        }
                        if submitted {
                            Label(admin ? "Item details updated" : "Sent for review", systemImage: "checkmark.circle")
                                .font(.footnote).foregroundStyle(QuenyaTheme.muted)
                        }
                        if let error = busy.error("item.tags") {
                            ErrorPanel(message: error) { Task { await correct() } }
                        }
                    }
                }
                .quenyaPage()
                .padding(18)
            }
            .background(QuenyaTheme.canvas)
            .scrollDismissesKeyboard(.interactively)
            .dismissKeyboardOnTap()
            .navigationTitle("Listing")
            .navigationBarTitleDisplayMode(.inline)
            .toolbarBackground(QuenyaTheme.canvas, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Close") { dismiss() }.foregroundStyle(QuenyaTheme.ink)
                }
            }
        }
        .quenyaSheet()
        .keyboardDoneToolbar()
        .onAppear { tags = item.tags }
        .fullScreenCover(item: $safari) { target in SafariView(url: target.url) }
    }

    private var listingTitle: String {
        let host = URL(string: item.sourceUrl)?.host?.replacingOccurrences(of: "www.", with: "") ?? "listing"
        if host == "127.0.0.1" || host == "localhost" { return "View original photo" }
        return "View listing on \(item.source == "vinted" ? "Vinted" : host)"
    }

    private func tagRow(_ title: String, _ value: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Text(title).font(.footnote.weight(.semibold)).foregroundStyle(QuenyaTheme.muted).frame(width: 82, alignment: .leading)
            Text(value.isEmpty ? "—" : value).font(.footnote).foregroundStyle(QuenyaTheme.ink).frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.vertical, 7)
    }

    private func correct() async {
        await busy.run("item.tags") {
            let comment = note.trimmingCharacters(in: .whitespacesAndNewlines)
            if admin {
                let result = try await state.correctTags(item: item, note: comment)
                self.tags = result.tags
            } else {
                try await state.api.suggestCorrection(itemId: item.id, note: comment)
            }
            submitted = true
            self.note = ""
        }
    }
}
