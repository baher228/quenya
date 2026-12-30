import PhotosUI
import SwiftUI

struct ProfileView: View {
    @Environment(AppState.self) private var state
    @Environment(\.accessibilityReduceMotion) private var reduce
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var showingOrders = false
    @State private var choosingTheme = false
    @State private var editing = false
    @State private var warnSignOut = false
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
                            .overlay(Capsule().stroke(QuenyaTheme.border))
                    }
                }
                if let profile = state.fitProfile {
                    let fit = profile.details
                    VStack(alignment: .leading, spacing: 6) {
                        Text(fit.name.isEmpty ? "Your fit" : fit.name)
                            .font(.custom("Baskerville", size: 32, relativeTo: .title))
                        Text("Default sizes for new styles. Adjust them in any brief.")
                            .font(.subheadline).foregroundStyle(QuenyaTheme.muted)
                    }
                    let sizes = typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(spacing: 12)) : AnyLayout(HStackLayout(spacing: 0))
                    sizes {
                        size("Tops", fit.tops)
                        Divider()
                        size("Waist · in", fit.waist)
                        Divider()
                        size("Shoes · UK", fit.shoes)
                    }
                    .padding(.vertical, 16)
                    .background(QuenyaTheme.inset, in: RoundedRectangle(cornerRadius: 18))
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
                        Text("Optional full-length photos are saved to your account. Remove them here at any time. Current previews use a model.")
                            .font(.subheadline).foregroundStyle(QuenyaTheme.muted)
                    }
                    let photos = typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(spacing: 16)) : AnyLayout(HStackLayout(alignment: .top, spacing: 12))
                    photos {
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
                Button { choosingTheme = true } label: {
                    HStack(spacing: 12) {
                        ThemeSample(theme: ThemeSettings.shared.selection)
                        Text("Theme")
                        Spacer()
                        Text(ThemeSettings.shared.selection.title).foregroundStyle(QuenyaTheme.muted)
                        Image(systemName: "chevron.right").font(.caption.bold()).foregroundStyle(QuenyaTheme.muted)
                    }
                    .padding(16)
                    .background(QuenyaTheme.card, in: RoundedRectangle(cornerRadius: 16))
                }
                .buttonStyle(.plain)
                Button { showingOrders = true } label: {
                    HStack {
                        Label("Test orders", systemImage: "shippingbox")
                        Spacer()
                        Image(systemName: "chevron.right").font(.caption.bold())
                    }.frame(minHeight: 44).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                PillButton(title: "Sign out", busy: state.busy.isBusy("auth.signout"), fullWidth: true) {
                    if state.user?.role == "tester" && state.fitProfile?.connected != true {
                        warnSignOut = true
                    } else {
                        Task { await state.signOut() }
                    }
                }
                .confirmationDialog("You may need a new invitation to return. Connect a sign-in method first if available.",
                                    isPresented: $warnSignOut, titleVisibility: .visible) {
                    Button("Sign out anyway", role: .destructive) { Task { await state.signOut() } }
                    Button("Stay signed in", role: .cancel) {}
                }
                Button("Delete account", role: .destructive) { deleting = true }
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .confirmationDialog("Permanently delete your photos, fit, styles and history?",
                                        isPresented: $deleting, titleVisibility: .visible) {
                        Button("Delete account", role: .destructive) { Task { await state.deleteAccount() } }
                    }
                if state.busy.isBusy("auth.delete") {
                    ProgressView()
                }
                if let message = state.busy.error("auth.delete") { ErrorPanel(message: message) }
            }
            .quenyaPage().padding(20)
            .disabled(state.busy.isBusy("auth.delete") || state.busy.isBusy("auth.signout"))
        }
        .background(QuenyaTheme.canvas)
        .animation(reduce ? nil : .easeOut(duration: 0.22), value: state.fitProfile?.details)
        .refreshable { await state.refreshFit() }
        .navigationDestination(isPresented: $choosingTheme) { ThemePicker() }
        #if DEBUG && targetEnvironment(simulator)
        .onChange(of: state.fitProfile != nil, initial: true) { _, ready in
            guard ready && AppConfig.isDemo else { return }
            switch UserDefaults.standard.string(forKey: "QuenyaScreen") {
            case "fit": editing = true
            case "theme": choosingTheme = true
            default: break
            }
        }
        #endif
        .sheet(isPresented: $showingOrders) { OrderHistoryView() }
        .sheet(isPresented: $editing) {
            if let fit = state.fitProfile?.details { FitEditor(draft: fit).quenyaSheet() }
        }
    }

    private func size(_ title: String, _ value: String) -> some View {
        VStack(spacing: 5) {
            Text(title).font(.caption).foregroundStyle(QuenyaTheme.muted)
            Text(value.isEmpty ? "—" : value).font(.custom("Baskerville", size: 28, relativeTo: .title2))
                .lineLimit(1).minimumScaleFactor(0.65)
        }.frame(maxWidth: .infinity).accessibilityElement(children: .combine)
    }

    @ViewBuilder private func measurement(_ title: String, _ value: Int?) -> some View {
        if let value { LabeledContent(title) { Text("\(value) cm").foregroundStyle(QuenyaTheme.muted).monospacedDigit() } }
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
                Section("Display name") { TextField("First name or nickname", text: $draft.name,
                              prompt: Text("First name or nickname").foregroundColor(QuenyaTheme.muted)) }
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

            }
            .alert("Couldn’t save fit", isPresented: Binding(
                get: { error != nil }, set: { if !$0 { error = nil } }
            )) { Button("OK") { error = nil } } message: { Text(error ?? "") }
            .environment(\.defaultMinListRowHeight, 48)
            .disabled(saving)
            .keyboardDoneToolbar()
            .scrollDismissesKeyboard(.interactively)
            .scrollContentBackground(.hidden).background(QuenyaTheme.canvas)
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
            Text("Use a whole number in centimetres.").foregroundStyle(QuenyaTheme.warning).font(.footnote)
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
        guard draft.name.count <= 50, [draft.tops, draft.waist, draft.shoes].allSatisfy(FitDetails.validSize) else { error = "Use up to 50 characters for your name. Each size can contain up to 8 letters, numbers, spaces, dots, slashes or hyphens."; return }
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
        let surface = QuenyaTheme.inset
        let muted = QuenyaTheme.muted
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
            }.frame(minHeight: 44)
            PhotosPicker(selection: $selection, matching: .images) {
                RoundedRectangle(cornerRadius: 16).fill(surface)
                    .aspectRatio(1, contentMode: .fit)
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
            if let error { Text(error).font(.caption).foregroundStyle(QuenyaTheme.muted) }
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

struct ProfileSetupView: View {
    @Environment(AppState.self) private var state
    @Environment(\.dynamicTypeSize) private var typeSize
    @State var draft: FitDetails
    @FocusState private var focus: Field?
    @State private var attempted = false
    @State private var linking = false
    private enum Field: Hashable { case name, tops, waist, shoes }

    private var name: String { draft.name.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var key: String { "setup." + (state.user?.id ?? "") }
    private var saving: Bool { state.busy.isBusy(key) }
    private var invalidName: Bool { name.isEmpty || name.count > 50 || name.contains(where: { $0.isNewline }) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                Text("Quenya")
                    .font(.custom("Baskerville", fixedSize: 29)).tracking(-1)
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .accessibilityHidden(true)
                RegistrationHeading(step: 2, title: "Set up your profile",
                                    subtitle: "Your sizes are optional defaults for new styles. Edit them in Profile or adjust them in each brief.")
                VStack(alignment: .leading, spacing: 10) {
                    Text("First name or nickname · Required").font(.headline)
                    TextField("First name or nickname", text: $draft.name,
                              prompt: Text("e.g. Alex").foregroundColor(QuenyaTheme.muted))
                        .textContentType(.nickname).textInputAutocapitalization(.words)
                        .autocorrectionDisabled().focused($focus, equals: .name)
                        .submitLabel(.next).onSubmit { focus = .tops }
                        .padding(16)
                        .background(QuenyaTheme.card, in: RoundedRectangle(cornerRadius: 14))
                        .overlay(RoundedRectangle(cornerRadius: 14)
                            .stroke(focus == .name ? QuenyaTheme.action : QuenyaTheme.border,
                                    lineWidth: focus == .name ? 2 : 1))
                    if invalidName && (attempted || name.count > 50) {
                        Text("Enter a name of up to 50 characters.").font(.footnote).foregroundStyle(QuenyaTheme.accent)
                    }
                }
                VStack(alignment: .leading, spacing: 10) {
                    Text("Usual sizes").font(.headline) + Text("  Optional").font(.subheadline).foregroundColor(QuenyaTheme.muted)
                    VStack(spacing: 0) {
                        size("Tops", "e.g. M", $draft.tops, .tops, .waist)
                        Divider()
                        size("Waist (inches)", "e.g. 32", $draft.waist, .waist, .shoes)
                        Divider()
                        size("Shoes (UK)", "e.g. 8.5", $draft.shoes, .shoes, nil)
                    }
                    .padding(.horizontal, 16)
                    .background(QuenyaTheme.inset, in: RoundedRectangle(cornerRadius: 16))
                }
                if state.fitProfile?.connected == false && state.loginEnabled {
                    DisclosureGroup("Connect a sign-in method", isExpanded: $linking) {
                        VStack(alignment: .leading, spacing: 12) {
                            Text("Link this invite to an account so you can sign in again on another device.")
                                .font(.subheadline).foregroundStyle(QuenyaTheme.muted)
                            MemberLogin(linking: true)
                        }.padding(.top, 12)
                    }
                }
            }
            .frame(maxWidth: 440, alignment: .leading)
            .padding(24)
            .frame(maxWidth: .infinity)
            .disabled(saving)
        }
        .scrollDismissesKeyboard(.interactively)
        .safeAreaInset(edge: .bottom) {
            VStack {
                if let error = state.busy.error(key) { ErrorPanel(message: error) }
                PillButton(title: "Finish setup", primary: true, busy: saving, fullWidth: true, action: submit)
            }
            .frame(maxWidth: 440)
            .padding(.horizontal, 24).padding(.vertical, 12)
            .frame(maxWidth: .infinity)
            .background(QuenyaTheme.canvas)
        }
        .foregroundStyle(QuenyaTheme.ink)
        .background(QuenyaTheme.canvas.ignoresSafeArea())
    }

    private func size(_ label: String, _ example: String, _ value: Binding<String>,
                      _ field: Field, _ next: Field?) -> some View {
        let stacked = typeSize.isAccessibilitySize
        let layout = stacked ? AnyLayout(VStackLayout(alignment: .leading)) : AnyLayout(HStackLayout())
        return VStack(alignment: .leading, spacing: 4) {
            layout {
                Text(label).fixedSize(horizontal: false, vertical: true)
                TextField(example, text: value, prompt: Text(example).foregroundColor(QuenyaTheme.muted))
                    .accessibilityLabel(label)
                    .multilineTextAlignment(stacked ? .leading : .trailing)
                    .textInputAutocapitalization(.characters).autocorrectionDisabled()
                    .focused($focus, equals: field).submitLabel(next == nil ? .done : .next)
                    .onSubmit { focus = next }
                    .frame(minHeight: 44)
            }
            if !FitDetails.validSize(value.wrappedValue) {
                Text("Use up to 8 letters, numbers, spaces, dots, slashes or hyphens.")
                    .font(.footnote).foregroundStyle(QuenyaTheme.accent)
            }
        }.padding(.vertical, 6)
    }

    private func submit() {
        attempted = true
        guard !invalidName else { focus = .name; return }
        guard FitDetails.validSize(draft.tops) else { focus = .tops; return }
        guard FitDetails.validSize(draft.waist) else { focus = .waist; return }
        guard FitDetails.validSize(draft.shoes) else { focus = .shoes; return }
        focus = nil
        draft.name = name
        Task { await state.completeProfile(draft) }
    }
}

private struct ThemeSample: View {
    let theme: AppTheme

    var body: some View {
        let p = theme.palette
        HStack(spacing: -6) {
            ForEach([p.inset, p.action, p.ink], id: \.self) { rgb in
                Circle().fill(Color(hex: rgb)).frame(width: 22, height: 22)
                    .overlay(Circle().stroke(QuenyaTheme.card, lineWidth: 1))
            }
        }
        .accessibilityHidden(true)
    }
}

private struct ThemePicker: View {
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("Theme").font(.custom("Baskerville", size: 42, relativeTo: .largeTitle))
                    .accessibilityAddTraits(.isHeader)
                Text("Applies across Quenya on this device.")
                    .font(.subheadline).foregroundStyle(QuenyaTheme.muted).padding(.bottom, 12)
                ForEach(AppTheme.allCases, id: \.self) { theme in
                    let selected = ThemeSettings.shared.selection == theme
                    Button {
                        ThemeSettings.shared.selection = theme
                    } label: {
                        HStack(spacing: 16) {
                            ThemeSample(theme: theme)
                            Text(theme.title)
                            Spacer()
                            if selected {
                                Image(systemName: "checkmark.circle.fill")
                                    .foregroundStyle(QuenyaTheme.action).accessibilityHidden(true)
                            }
                        }
                        .padding(18)
                        .background(QuenyaTheme.card, in: RoundedRectangle(cornerRadius: 16))
                        .overlay(RoundedRectangle(cornerRadius: 16)
                            .stroke(selected ? QuenyaTheme.action : QuenyaTheme.line, lineWidth: selected ? 1.5 : 1))
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(selected ? .isSelected : [])
                }
            }
            .quenyaPage().padding(20)
        }
        .foregroundStyle(QuenyaTheme.ink)
        .background(QuenyaTheme.canvas)
        .navigationBarTitleDisplayMode(.inline)
    }
}
