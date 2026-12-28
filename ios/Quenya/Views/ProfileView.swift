import PhotosUI
import SwiftUI

struct FitDetails: Codable, Equatable {
    var name = ""
    var height: Int?
    var chest: Int?
    var hips: Int?
    var inseam: Int?
    var tops = ""
    var waist = ""
    var shoes = ""
}

enum FitSlot: String, Codable, CaseIterable {
    case front, side
}

struct FitProfile: Decodable {
    var details: FitDetails
    var photos: [FitSlot]
    var connected: Bool
}

struct ProfileView: View {
    @Environment(AppState.self) private var state
    @Environment(\.accessibilityReduceMotion) private var reduce
    @State private var editing = false
    @State private var deleting = false
    @State private var connecting = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                HStack {
                    Text("Profile").font(.custom("Baskerville", size: 42, relativeTo: .largeTitle))
                        .accessibilityAddTraits(.isHeader)
                    Spacer()
                    if state.fitProfile != nil {
                        Button("Edit fit") { editing = true }
                            .padding(.horizontal, 18).frame(minHeight: 44)
                            .overlay(Capsule().stroke(QuenyaTheme.webLine2))
                    }
                }
                if let profile = state.fitProfile {
                    let fit = profile.details
                    VStack(alignment: .leading, spacing: 6) {
                        Text(fit.name.isEmpty ? "Your fit" : fit.name)
                            .font(.custom("Baskerville", size: 32, relativeTo: .title))
                        Text("Default sizes for new styles. Adjust them in any brief.")
                            .font(.subheadline).foregroundStyle(QuenyaTheme.webMuted)
                    }
                    HStack(spacing: 0) {
                        size("Tops", fit.tops)
                        Divider()
                        size("Waist · in", fit.waist)
                        Divider()
                        size("Shoes · UK", fit.shoes)
                    }
                    .padding(.vertical, 16)
                    .background(QuenyaTheme.webSurface2, in: RoundedRectangle(cornerRadius: 18))
                    if [fit.height, fit.chest, fit.hips, fit.inseam].contains(where: { $0 != nil }) {
                        VStack(spacing: 10) {
                            measurement("Height", fit.height)
                            measurement("Chest", fit.chest)
                            measurement("Hips", fit.hips)
                            measurement("Inside leg", fit.inseam)
                        }
                    }
                    Divider()
                    VStack(alignment: .leading, spacing: 8) {
                        Text("Try-on photos").font(.custom("Baskerville", size: 29, relativeTo: .title2))
                        Text("Optional, private full-length photos for future try-ons. Previews currently use a model.")
                            .font(.subheadline).foregroundStyle(QuenyaTheme.webMuted)
                    }
                    HStack(alignment: .top, spacing: 12) {
                        ForEach(FitSlot.allCases, id: \.self) { slot in
                            FitPhoto(slot: slot, saved: profile.photos.contains(slot))
                        }
                    }
                    Divider()
                    if profile.connected {
                        Label("Sign-in connected", systemImage: "checkmark.circle")
                    } else if state.user?.role == "tester" && state.loginEnabled {
                        DisclosureGroup("Connect a sign-in method", isExpanded: $connecting) {
                            MemberLogin(linking: true).padding(.top, 12)
                        }
                    }
                } else if let error = state.busy.error("fit." + (state.user?.id ?? "")) {
                    ErrorPanel(message: error) { Task { await state.refreshFit() } }
                } else { LoadingLabel(title: "Loading your profile") }
                PillButton(title: "Sign out", busy: state.busy.isBusy("auth.signout"), fullWidth: true) {
                    Task { await state.signOut() }
                }
                Button("Delete account", role: .destructive) { deleting = true }
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .confirmationDialog("Permanently delete your photos, fit, styles and history?",
                                        isPresented: $deleting, titleVisibility: .visible) {
                        Button("Delete account", role: .destructive) { Task { await state.deleteAccount() } }
                    }
                if state.busy.isBusy("auth.delete") || state.busy.isBusy("auth.signout") {
                    ProgressView()
                }
                if let message = state.busy.error("auth.delete") { ErrorPanel(message: message) }
            }
            .quenyaPage().padding(20)
            .disabled(state.busy.isBusy("auth.delete") || state.busy.isBusy("auth.signout"))
        }
        .background(QuenyaTheme.webPhone)
        .animation(reduce ? nil : .easeOut(duration: 0.22), value: state.fitProfile?.details)
        .refreshable { await state.refreshFit() }
        #if DEBUG && targetEnvironment(simulator)
        .onChange(of: state.fitProfile != nil, initial: true) { _, ready in
            if ready && AppConfig.isDemo && UserDefaults.standard.string(forKey: "QuenyaScreen") == "fit" {
                editing = true
            }
        }
        #endif
        .sheet(isPresented: $editing) {
            if let fit = state.fitProfile?.details { FitEditor(draft: fit).quenyaSheet() }
        }
    }

    private func size(_ title: String, _ value: String) -> some View {
        VStack(spacing: 5) {
            Text(title).font(.caption).foregroundStyle(QuenyaTheme.webMuted)
            Text(value.isEmpty ? "—" : value).font(.custom("Baskerville", size: 28, relativeTo: .title2))
                .lineLimit(1).minimumScaleFactor(0.65)
        }.frame(maxWidth: .infinity).accessibilityElement(children: .combine)
    }

    @ViewBuilder private func measurement(_ title: String, _ value: Int?) -> some View {
        if let value { LabeledContent(title) { Text("\(value) cm").foregroundStyle(QuenyaTheme.webMuted).monospacedDigit() } }
    }
}

private struct FitEditor: View {
    @Environment(AppState.self) private var state
    @Environment(\.dismiss) private var dismiss
    @State var draft: FitDetails
    @State private var saving = false
    @State private var invalidMeasurements: [String: String] = [:]
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                Section("Display name") { TextField("First name or nickname", text: $draft.name) }
                Section("Usual sizes") {
                    field("Tops", $draft.tops)
                    field("Waist · inches", $draft.waist)
                    field("Shoes · UK", $draft.shoes)
                }
                Section("Measurements · centimetres") {
                    number("Height", $draft.height)
                    number("Chest", $draft.chest)
                    number("Hips", $draft.hips)
                    number("Inside leg", $draft.inseam)
                }
                if let error { Text(error).foregroundStyle(.red) }
            }
            .environment(\.defaultMinListRowHeight, 48)
            .disabled(saving)
            .keyboardDoneToolbar()
            .scrollDismissesKeyboard(.interactively)
            .scrollContentBackground(.hidden).background(QuenyaTheme.webPhone)
            .navigationTitle("Edit fit").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() }.disabled(saving) }
                ToolbarItem(placement: .confirmationAction) {
                    if saving { ProgressView() }
                    else { Button("Save") { Task { await save() } }.disabled(!invalidMeasurements.isEmpty) }
                }
            }
            .interactiveDismissDisabled(saving)
        }
    }

    private func field(_ title: String, _ value: Binding<String>) -> some View {
        LabeledContent(title) {
            TextField("Optional", text: value).multilineTextAlignment(.trailing)
                .accessibilityLabel(title).autocorrectionDisabled()
        }
    }
    @ViewBuilder private func number(_ title: String, _ value: Binding<Int?>) -> some View {
        LabeledContent(title) {
            TextField("Optional", text: Binding(
                get: { invalidMeasurements[title] ?? value.wrappedValue.map(String.init) ?? "" },
                set: { text in
                    guard text.isEmpty || (Int(text) != nil && text.allSatisfy({ $0.isNumber })) else {
                        invalidMeasurements[title] = text
                        return
                    }
                    invalidMeasurements[title] = nil
                    value.wrappedValue = Int(text)
                }))
                .keyboardType(.numberPad).multilineTextAlignment(.trailing).accessibilityLabel(title)
        }
        if invalidMeasurements[title] != nil {
            Text("Use a whole number in centimetres.").foregroundStyle(.red).font(.footnote)
        }
    }
    private func save() async {
        guard !saving, invalidMeasurements.isEmpty else { return }
        for (name, value, range) in [("Height", draft.height, 80...250), ("Chest", draft.chest, 40...220),
                                     ("Hips", draft.hips, 40...240), ("Inside leg", draft.inseam, 30...130)] {
            if let value, !range.contains(value) {
                error = "\(name) must be between \(range.lowerBound) and \(range.upperBound) cm."
                return
            }
        }
        guard draft.name.count <= 50, [draft.tops, draft.waist, draft.shoes].allSatisfy({
            $0.range(of: "^[A-Za-z0-9 /.-]{0,8}$", options: .regularExpression) != nil
        }) else { error = "Use up to 50 characters for your name and 8 for each size."; return }
        saving = true
        defer { saving = false }
        let owner = state.user?.id
        do {
            let details = try await state.api.saveFit(draft)
            guard state.user?.id == owner else { return }
            state.updateFitDetails(details)
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}

private struct FitPhoto: View {
    @Environment(AppState.self) private var state
    @Environment(\.accessibilityReduceMotion) private var reduce
    let slot: FitSlot
    let saved: Bool
    @State private var image: UIImage?
    @State private var selection: PhotosPickerItem?
    @State private var busy = false
    @State private var confirm = false
    @State private var error: String?

    var body: some View {
        let surface = QuenyaTheme.webSurface2
        let muted = QuenyaTheme.webMuted
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                Text(slot.rawValue.capitalized + " view").font(.subheadline.weight(.medium))
                Spacer()
                if saved {
                    Button(role: .destructive) { confirm = true } label: {
                        Image(systemName: "trash").frame(width: 44, height: 44)
                    }.accessibilityLabel("Remove \(slot.rawValue) photo")
                    .confirmationDialog("Delete this photo?", isPresented: $confirm) {
                        Button("Delete photo", role: .destructive) { Task { await change(nil) } }
                    }
                }
            }.frame(minHeight: 26)
            PhotosPicker(selection: $selection, matching: .images) {
                RoundedRectangle(cornerRadius: 16).fill(surface)
                    .aspectRatio(saved ? 0.83 : 1.2, contentMode: .fit)
                    .overlay {
                        if let image { Image(uiImage: image).resizable().scaledToFit() }
                        else if !busy {
                            VStack(spacing: 10) {
                                Image(systemName: slot == .front ? "figure.stand" : "figure.walk")
                                    .font(.system(size: 42, weight: .ultraLight))
                                Label(saved ? "Replace" : "Add photo", systemImage: "plus")
                                    .font(.subheadline)
                            }.foregroundStyle(muted)
                        }
                        if busy { ProgressView().padding().background(.regularMaterial, in: Circle()) }
                    }
                    .clipShape(RoundedRectangle(cornerRadius: 16))
            }.accessibilityLabel("\(saved ? "Replace" : "Add") \(slot.rawValue) photo")
            if let error { Text(error).font(.caption).foregroundStyle(QuenyaTheme.webMuted) }
        }
        .animation(reduce ? nil : .easeOut(duration: 0.24), value: image != nil)
        .disabled(busy)
        .task { if saved && image == nil { await download() } }
        .onChange(of: selection) { _, item in
            guard let item else { return }
            Task { await change(item) }
        }
    }

    private func download() async {
        busy = true
        defer { busy = false }
        do { image = UIImage(data: try await state.api.photo(slot)) }
        catch { self.error = "Photo unavailable." }
    }

    private func change(_ item: PhotosPickerItem?) async {
        guard !busy else { return }
        busy = true
        error = nil
        defer { busy = false; selection = nil }
        let owner = state.user?.id
        do {
            var jpeg: Data?
            if let item {
                guard let raw = try await item.loadTransferable(type: Data.self),
                      let data = await Task.detached(priority: .userInitiated, operation: {
                          ImageCache.downsample(raw, maxPixelSize: 1600)?.jpegData(compressionQuality: 0.84)
                      }).value, data.count <= 3 * 1024 * 1024 else {
                    error = "Choose a smaller photo."
                    return
                }
                jpeg = data
            }
            guard owner == state.user?.id else { return }
            try await state.api.changePhoto(slot, jpeg: jpeg)
            guard owner == state.user?.id else { return }
            image = jpeg.flatMap { UIImage(data: $0) }
            state.fitProfile?.photos.removeAll { $0 == slot }
            if jpeg != nil { state.fitProfile?.photos.append(slot) }
        } catch { self.error = error.localizedDescription }
    }
}
