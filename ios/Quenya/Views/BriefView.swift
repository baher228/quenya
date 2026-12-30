import PhotosUI
import SwiftUI
import UIKit

struct BriefView: View {
    @Environment(AppState.self) private var state
    @State private var draft = Brief.default
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var initialized = false
    @State private var photoSelection: [PhotosPickerItem] = []
    @State private var loadingPhotos = false
    @State private var photoIssue: String?
    @State private var photoData: [Data] = []
    @FocusState private var searchingBrands: Bool
    @FocusState private var fieldFocused: Bool
    @FocusState private var editingDescription: Bool
    @State private var attemptedSubmit = false
    @ScaledMetric(relativeTo: .body) private var editorHeight: CGFloat = 94

    private var descriptionTooShort: Bool {
        draft.text.trimmingCharacters(in: .whitespacesAndNewlines).count < 3
    }

    private var showDescriptionError: Bool {
        descriptionTooShort && (attemptedSubmit || (!editingDescription && !draft.text.isEmpty))
    }

    private let slots: [(String, String)] = [
        ("outerwear", "Outerwear"), ("top", "Tops"), ("knitwear", "Knitwear"),
        ("bottom", "Trousers & skirts"), ("dress", "Dresses"), ("shoes", "Shoes"),
        ("bag", "Bags"), ("accessory", "Accessories")
    ]

    private static let budgetSteps: [Int] = {
        Array(stride(from: 50, through: 500, by: 10))
        + Array(stride(from: 525, through: 1000, by: 25))
        + Array(stride(from: 1100, through: 3000, by: 100))
        + Array(stride(from: 3250, through: 10000, by: 250))
    }()

    private var budgetIndex: Double {
        Double(Self.budgetSteps.enumerated().min(by: {
            abs($0.element - Int(draft.budgetGbp)) < abs($1.element - Int(draft.budgetGbp))
        })?.offset ?? 0)
    }

    private var nicheWord: String {
        switch draft.niche {
        case ..<0.3: "Classic"
        case ..<0.6: "A little different"
        case ..<0.85: "Niche"
        default: "Deep cut"
        }
    }

    private var hasEdits: Bool {
        !photoSelection.isEmpty || (initialized && draft != state.currentBrief.merged())
    }

    private var showSubmit: Bool {
        state.briefMode == .new || state.creatingBrief || state.briefError != nil ||
            loadingPhotos || hasEdits
    }

    private var styleHeader: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                if state.boards.isEmpty { H1(text: "Your first style") }
                else { StyleMenu(hasEdits: hasEdits) }
                Spacer(minLength: 8)
                ProfileButton()
            }
            let heading = typeSize >= .xxLarge
                ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
                : AnyLayout(HStackLayout(alignment: .firstTextBaseline))
            heading {
                Text("Describe your style").font(.headline).fixedSize(horizontal: false, vertical: true)
                if typeSize < .xxLarge { Spacer(minLength: 8) }
                if editingDescription {
                    Button("Done") { editingDescription = false }
                        .font(.body.weight(.semibold))
                        .foregroundStyle(QuenyaTheme.action)
                        .frame(minWidth: 44, minHeight: 44, alignment: .trailing)
                } else {
                    Text("Required").font(.footnote).foregroundStyle(QuenyaTheme.muted)
                }
            }
            .frame(minHeight: 44)

            TextEditor(text: $draft.text)
                .font(.body)
                .foregroundStyle(QuenyaTheme.ink)
                .scrollContentBackground(.hidden)
                .focused($editingDescription)
                .tint(QuenyaTheme.action)
                .accessibilityLabel("Describe your style, required")
                .accessibilityHint("For example, boxy jackets, loose jeans and muted colours.")
                .accessibilityIdentifier("brief.description")
                .frame(height: editorHeight)
                .overlay(alignment: .topLeading) {
                    if draft.text.isEmpty {
                        Text(typeSize.isAccessibilitySize ? "E.g. loose jeans" : "E.g. boxy jackets, loose jeans and muted colours. No big logos.")
                            .font(.body)
                            .foregroundStyle(QuenyaTheme.muted)
                            .padding(.horizontal, 5)
                            .padding(.top, 8)
                            .allowsHitTesting(false)
                            .accessibilityHidden(true)
                    }
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 4)
                .background(QuenyaTheme.card, in: RoundedRectangle(cornerRadius: 14))
                .overlay {
                    RoundedRectangle(cornerRadius: 14)
                        .strokeBorder(showDescriptionError ? QuenyaTheme.warning :
                                      editingDescription ? QuenyaTheme.action : QuenyaTheme.border,
                                      lineWidth: editingDescription || showDescriptionError ? 2 : 1)
                        .allowsHitTesting(false)
                }
                .onChange(of: draft.text) { _, value in
                    if value.count > 600 { draft.text = String(value.prefix(600)) }
                    if !descriptionTooShort { attemptedSubmit = false }
                }
                .id("styleDescription")

            if showDescriptionError {
                Label("Describe your style in at least 3 characters.", systemImage: "exclamationmark.circle")
                    .font(.footnote).foregroundStyle(QuenyaTheme.warning)
            } else if draft.text.count >= 500 {
                Text("\(draft.text.count)/600").font(.footnote).foregroundStyle(QuenyaTheme.muted)
            } else if state.briefMode == .new {
                if draft.text.isEmpty && !editingDescription {
                    Menu {
                        ForEach(["Loose denim, faded graphics and chunky trainers",
                                 "Soft knitwear, pleated trousers and a cropped jacket"], id: \.self) { example in
                            Button(example) { draft.text = example; editingDescription = true }
                        }
                    } label: {
                        Label("Start with an example", systemImage: "text.badge.plus")
                            .font(.subheadline).frame(minHeight: 44)
                    }
                }
            }
        }
    }

    var body: some View {
        ScrollViewReader { proxy in
            form(proxy)
        }
    }

    private func form(_ proxy: ScrollViewProxy) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                styleHeader.padding(.bottom, 16)
                VStack(spacing: 0) {
                    PreferenceRow("Department", selection: $draft.gender, options: [
                        ("menswear", "Menswear"), ("womenswear", "Womenswear"), ("both", "Both")
                    ])
                    Divider()
                    PreferenceRow("Looking for", selection: $draft.lookingFor, options: [
                        ("outfits", "Outfits"), ("pieces", "Single pieces")
                    ])
                    Divider()
                    PreferenceRow("Condition", selection: $draft.condition, options: [
                        ("second-hand", "Second-hand"), ("new", "New"), ("both", "New & second-hand")
                    ])
                    if draft.lookingFor == "pieces" {
                        Divider()
                        VStack(alignment: .leading, spacing: 10) {
                            FieldLabel(text: "Pieces")
                            FlowLayout(spacing: 8) {
                                ForEach(slots, id: \.0) { slot, label in
                                    ChoicePill(title: label, selected: draft.pieces.contains(slot)) {
                                        if draft.pieces.contains(slot) {
                                            draft.pieces.removeAll { $0 == slot }
                                        } else {
                                            draft.pieces.append(slot)
                                        }
                                    }
                                }
                            }
                        }
                        .padding(.vertical, 14)
                    }
                }
                .briefGroup()
                .padding(.bottom, 16)
                ShoppingPreferences(draft: $draft)
                    .briefGroup()
                    .padding(.bottom, 16)
                VStack(alignment: .leading, spacing: 0) {
                    DisclosureGroup {
                        VStack(alignment: .leading, spacing: 18) {
                            VStack(alignment: .leading, spacing: 8) {
                                FieldLabel(text: draft.lookingFor == "outfits" ? "Budget per outfit" : "Total budget", detail: "up to £\(Int(draft.budgetGbp).formatted())")
                                Slider(
                                    value: Binding(
                                        get: { budgetIndex },
                                        set: { draft.budgetGbp = Double(Self.budgetSteps[max(0, min(Self.budgetSteps.count - 1, Int($0.rounded())))] ) }
                                    ),
                                    in: 0...Double(Self.budgetSteps.count - 1),
                                    step: 1
                                )
                                .tint(QuenyaTheme.action)
                                .accessibilityLabel(draft.lookingFor == "outfits" ? "Budget per outfit" : "Total budget")
                                .accessibilityValue(gbp(draft.budgetGbp))
                                Stepper("Budget · " + gbp(draft.budgetGbp), value: Binding(
                                    get: { Int(budgetIndex) },
                                    set: { draft.budgetGbp = Double(Self.budgetSteps[$0]) }
                                ), in: 0...(Self.budgetSteps.count - 1)).font(.subheadline)
                            }
                            VStack(alignment: .leading, spacing: 8) {
                                FieldLabel(text: "Sizes")
                                let sizes = typeSize.isAccessibilitySize
                                    ? AnyLayout(VStackLayout(spacing: 10)) : AnyLayout(HStackLayout(spacing: 10))
                                sizes {
                                    sizeField("Tops", keyPath: \.tops)
                                    sizeField("Waist · in", keyPath: \.waist)
                                    sizeField("Shoes · UK", keyPath: \.shoes)
                                }
                            }
                        }
                        .padding(.vertical, 12)
                    } label: {
                        HStack {
                            Text("Budget & sizes")
                            Spacer()
                            Text(gbp(draft.budgetGbp)).foregroundStyle(QuenyaTheme.muted)
                        }
                        .frame(minHeight: 52)
                    }
                    Divider()
                    DisclosureGroup {
                        VStack(alignment: .leading, spacing: 18) {
                            VStack(alignment: .leading, spacing: 8) {
                                FieldLabel(text: "How experimental?", detail: nicheWord)
                                Slider(value: $draft.niche, in: 0...1)
                                    .accessibilityLabel("How experimental?")
                                    .accessibilityValue(nicheWord)
                                    .tint(QuenyaTheme.action)
                                Text("Classic favours familiar cuts. Niche explores unusual shapes and labels.")
                                    .font(.footnote).foregroundStyle(QuenyaTheme.softInk)
                            }
                            BrandPicker(selection: $draft.preferredBrands, focused: $searchingBrands) {
                                proxy.scrollTo("brandSearch", anchor: .top)
                            }
                            .id(state.briefMode == .edit ? state.activeBoard?.id : nil)
                            VStack(alignment: .leading, spacing: 10) {
                                FieldLabel(text: "Inspiration photos", detail: "optional · up to 3")
                                HStack(spacing: 10) {
                                    ForEach(Array(photoData.enumerated()), id: \.offset) { index, data in
                                        Button {
                                            photoData.remove(at: index)
                                            if index < photoSelection.count { photoSelection.remove(at: index) }
                                        } label: {
                                            Group {
                                                if let image = UIImage(data: data) {
                                                    Image(uiImage: image).resizable().scaledToFill()
                                                } else {
                                                    Rectangle().fill(QuenyaTheme.line)
                                                }
                                            }
                                            .frame(width: 70, height: 70)
                                            .clipShape(RoundedRectangle(cornerRadius: 12))
                                            .overlay(alignment: .topTrailing) {
                                                Image(systemName: "xmark.circle.fill")
                                                    .symbolRenderingMode(.palette)
                                                    .foregroundStyle(QuenyaTheme.canvas, QuenyaTheme.ink)
                                                    .padding(4)
                                            }
                                        }
                                        .buttonStyle(.plain)
                                        .accessibilityLabel("Remove photo \(index + 1)")
                                    }
                                    if photoData.count < 3 {
                                        PhotosPicker(selection: $photoSelection, maxSelectionCount: 3, matching: .images) { [ink = QuenyaTheme.ink, surface = QuenyaTheme.inset] in
                                            Text("+ Add")
                                                .font(.system(size: 13, weight: .medium))
                                                .foregroundStyle(ink)
                                                .frame(width: 70, height: 70)
                                                .background(surface, in: RoundedRectangle(cornerRadius: 12))
                                        }
                                    }
                                }
                            }

                            if let photoIssue { ErrorPanel(message: photoIssue) }
                        }
                        .padding(.vertical, 12)
                    } label: {
                        Text("Brands & inspiration").frame(minHeight: 52)
                    }
                }
                .briefGroup()
            }
            .disabled(state.creatingBrief || loadingPhotos)
            .quenyaPage()
            .padding(.horizontal, 20)
            .padding(.top, 10)
            .padding(.bottom, searchingBrands ? 180 : 36)
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if showSubmit && !searchingBrands {
                VStack(spacing: 8) {
                    if state.creatingBrief {
                        LoadingLabel(title: "Building your style")
                        SlowHint(text: "Reading your brief and choosing pieces…")
                    } else if loadingPhotos {
                        LoadingLabel(title: "Preparing photos")
                    } else {
                        if let error = state.briefError { ErrorPanel(message: error) }
                        if draft.lookingFor == "pieces" && draft.pieces.isEmpty {
                            Text("Choose at least one type of piece.").font(.footnote)
                        }
                        if !editingDescription && !fieldFocused {
                            Text((draft.lookingFor == "outfits" ? "Per outfit · Up to " : "Up to ") + gbp(draft.budgetGbp))
                                .font(.footnote).foregroundStyle(QuenyaTheme.softInk)
                        }
                        PillButton(
                            title: state.briefMode == .edit ? "Save changes" : "See my picks",
                            primary: true,
                            disabled: draft.lookingFor == "pieces" && draft.pieces.isEmpty,
                            busy: state.busy.isBusy("brief.submit"), fullWidth: true
                        ) {
                            guard !descriptionTooShort else {
                                attemptedSubmit = true
                                editingDescription = true
                                proxy.scrollTo("styleDescription", anchor: .center)
                                return
                            }
                            editingDescription = false
                            fieldFocused = false
                            var submitted = draft
                            if submitted.lookingFor == "pieces" {
                                submitted.outerwear = "auto"
                                if !submitted.pieces.contains("bottom") { submitted.bottoms = "any" }
                            }
                            Task {
                                await state.submitBrief(submitted, photos: photoData)
                                if state.briefError == nil {
                                    photoSelection = []
                                    photoData = []
                                    photoIssue = nil
                                }
                            }
                        }
                    }
                }
                .quenyaPage()
                .padding(.horizontal, 20)
                .padding(.vertical, 10)
                .background(QuenyaTheme.canvas)
                .background(alignment: .top) {
                    LinearGradient(colors: [.clear, QuenyaTheme.canvas], startPoint: .top, endPoint: .bottom)
                        .frame(height: 24).offset(y: -24).allowsHitTesting(false)
                }
            }
        }
        .background(QuenyaTheme.canvas)
        .animation(reduceMotion ? nil : .easeOut(duration: 0.2), value: showSubmit)
        .scrollDismissesKeyboard(.interactively)
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                if !editingDescription && !searchingBrands {
                    Spacer()
                    Button("Done") {
                        UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder),
                                                        to: nil, from: nil, for: nil)
                    }
                }
            }
        }
        #if DEBUG && targetEnvironment(simulator)
        .task {
            if AppConfig.isDemo && UserDefaults.standard.string(forKey: "QuenyaScreen") == "typing" {
                try? await Task.sleep(for: .milliseconds(500))
                if !Task.isCancelled { editingDescription = true }
            }
        }
        #endif
        .onAppear {
            guard !initialized else { return }
            draft = state.currentBrief.merged()
            initialized = true
        }
        .onChange(of: state.currentBrief) { previous, value in
            var sizesOnly = previous
            sizesOnly.sizes = value.sizes
            if sizesOnly == value && state.briefMode == .new {
                var sizes = draft.sizes
                if sizes.tops == previous.sizes.tops { sizes.tops = value.sizes.tops }
                if sizes.waist == previous.sizes.waist { sizes.waist = value.sizes.waist }
                if sizes.shoes == previous.sizes.shoes { sizes.shoes = value.sizes.shoes }
                draft.sizes = sizes
            } else { draft = value.merged() }
        }
        .task(id: photoSelection) {
            let items = photoSelection
            loadingPhotos = !items.isEmpty
            var loaded: [Data] = []
            var valid: [PhotosPickerItem] = []
            for item in items.prefix(3) {
                if let data = try? await item.loadTransferable(type: Data.self),
                   let jpeg = jpegData(data) {
                    valid.append(item)
                    loaded.append(jpeg)
                }
                guard !Task.isCancelled else { return }
            }
            guard !Task.isCancelled, items == photoSelection else { return }
            photoData = loaded
            loadingPhotos = false
            if valid.count != items.count {
                photoIssue = "Some photos couldn’t be opened. Please choose another image."
                photoSelection = valid
            }
        }
        .onChange(of: photoSelection) { previous, items in
            if items.count > previous.count { photoIssue = nil }
        }
    }

    private func sizeField(_ label: String, keyPath: WritableKeyPath<Sizes, String>) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(label).font(.footnote).foregroundStyle(QuenyaTheme.muted)
            TextField(label, text: Binding(
                get: { draft.sizes[keyPath: keyPath] },
                set: { draft.sizes[keyPath: keyPath] = String($0.prefix(8)) }
            ))
            .font(.body)
            .focused($fieldFocused)
            .submitLabel(.done)
            .onSubmit { fieldFocused = false }
            .textInputAutocapitalization(.characters)
            .padding(10)
            .background(QuenyaTheme.inset, in: RoundedRectangle(cornerRadius: 12))
            .overlay(RoundedRectangle(cornerRadius: 12).stroke(QuenyaTheme.border, lineWidth: 1))
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

private extension View {
    func briefGroup() -> some View {
        padding(.horizontal, 16)
            .background(QuenyaTheme.card, in: RoundedRectangle(cornerRadius: 18))
    }
}

private struct ShoppingPreferences: View {
    @Binding var draft: Brief

    var body: some View {
        VStack(spacing: 0) {
            PreferenceRow("Season", selection: $draft.season, options: [
                ("any", "Any season"), ("spring", "Spring"), ("summer", "Summer"),
                ("autumn", "Autumn"), ("winter", "Winter")
            ])
            if draft.lookingFor == "outfits" {
                Divider()
                PreferenceRow("Outerwear", selection: $draft.outerwear, options: [
                    ("auto", "As needed"), ("required", "Always include"), ("none", "Never include")
                ])
            }
            if draft.lookingFor == "outfits" && draft.outerwear == "auto" && draft.season != "any" {
                Text("As needed lets the stylist choose a layer for the season. Choose Always include to require one.")
                    .font(.footnote).foregroundStyle(QuenyaTheme.softInk).padding(.bottom, 8)
            }
            if draft.lookingFor == "outfits" || draft.pieces.contains("bottom") {
                Divider()
                PreferenceRow("Bottoms", selection: $draft.bottoms, options: [
                    ("any", "No preference"), ("trousers", "Long trousers"), ("shorts", "Shorts")
                ])
            }
            if draft.lookingFor == "outfits" {
                Divider()
                Toggle("Include shoes", isOn: $draft.includeShoes)
                    .tint(QuenyaTheme.action).frame(minHeight: 52)
            }
        }
    }
}

private struct PreferenceRow: View {
    let title: String
    @Binding var selection: String
    let options: [(String, String)]
    @Environment(\.dynamicTypeSize) private var typeSize

    init(_ title: String, selection: Binding<String>, options: [(String, String)]) {
        self.title = title
        _selection = selection
        self.options = options
    }

    var body: some View {
        let label = options.first { $0.0 == selection }?.1 ?? "Any"
        return Menu {
            Picker(title, selection: $selection) {
                ForEach(options, id: \.0) { key, name in Text(name).tag(key) }
            }
        } label: {
            let layout = typeSize >= .xxLarge
                ? AnyLayout(VStackLayout(alignment: .leading, spacing: 4))
                : AnyLayout(HStackLayout(spacing: 8))
            layout {
                Text(title).foregroundStyle(QuenyaTheme.ink)
                if typeSize < .xxLarge { Spacer(minLength: 0) }
                HStack(spacing: 8) {
                    Text(label).foregroundStyle(QuenyaTheme.ink).multilineTextAlignment(.leading)
                    Image(systemName: "chevron.up.chevron.down").font(.caption.weight(.medium))
                }
                .foregroundStyle(QuenyaTheme.muted)
            }
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, minHeight: 52, alignment: .leading)
            .contentShape(Rectangle())
        }
        .accessibilityLabel(title)
        .accessibilityValue(label)
    }
}

struct FlowLayout: Layout {
    var spacing: CGFloat

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity
        var x: CGFloat = 0
        var y: CGFloat = 0
        var rowHeight: CGFloat = 0
        for subview in subviews {
            let size = subview.sizeThatFits(.unspecified)
            if x + size.width > width, x > 0 {
                x = 0
                y += rowHeight + spacing
                rowHeight = 0
            }
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
        }
        return CGSize(width: width, height: y + rowHeight)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX
        var y = bounds.minY
        var rowHeight: CGFloat = 0
        for subview in subviews {
            let size = subview.sizeThatFits(.unspecified)
            if x + size.width > bounds.maxX, x > bounds.minX {
                x = bounds.minX
                y += rowHeight + spacing
                rowHeight = 0
            }
            subview.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(size))
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
        }
    }
}

private func jpegData(_ data: Data) -> Data? {
    guard let image = UIImage(data: data) else { return nil }
    let side = max(image.size.width, image.size.height)
    let resized: UIImage
    if side > 1600 {
        let scale = 1600 / side
        let size = CGSize(width: image.size.width * scale, height: image.size.height * scale)
        UIGraphicsBeginImageContextWithOptions(size, true, 1)
        image.draw(in: CGRect(origin: .zero, size: size))
        resized = UIGraphicsGetImageFromCurrentImageContext() ?? image
        UIGraphicsEndImageContext()
    } else {
        resized = image
    }
    return resized.jpegData(compressionQuality: 0.85)
}

private struct BrandPicker: View {
    @Environment(AppState.self) private var state
    @Binding var selection: [String]
    let focused: FocusState<Bool>.Binding
    let revealResults: () -> Void
    @State private var query = ""
    @State private var matches: [String] = []
    @State private var message: String?
    @State private var retry = 0
    @State private var failed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            FieldLabel(text: "Favourite brands", detail: "optional")
            Text("We’ll look for these labels first and still show you others.")
                .font(.footnote).foregroundStyle(QuenyaTheme.muted)
            ForEach(selection, id: \.self) { name in
                Button {
                    selection.removeAll { $0 == name }
                } label: {
                    HStack {
                        Text(name).multilineTextAlignment(.leading)
                        Spacer()
                        Image(systemName: "minus.circle")
                    }.frame(minHeight: 44).contentShape(Rectangle())
                }.accessibilityLabel("Remove \(name)")
            }
            if selection.count < 20 {
                TextField("Search brands", text: $query)
                    .focused(focused)
                    .submitLabel(.done)
                    .onSubmit { focused.wrappedValue = false }
                    .autocorrectionDisabled()
                    .id("brandSearch")
                    .onChange(of: matches) { _, results in
                        if focused.wrappedValue && !results.isEmpty { revealResults() }
                    }
                    .onChange(of: query) { _, value in
                        if value.count > 64 { query = String(value.prefix(64)) }
                    }
                    .padding(14)
                    .background(QuenyaTheme.inset, in: RoundedRectangle(cornerRadius: 12))
                    .task(id: "\(retry)-\(query)") {
                        matches = []
                        failed = false
                        message = nil
                        let value = query.trimmingCharacters(in: .whitespacesAndNewlines)
                        guard !value.isEmpty else { return }
                        do {
                            try await Task.sleep(for: .milliseconds(250))
                            let response = try await state.api.brands(query: value)
                            try Task.checkCancellation()
                            matches = response.filter { name in
                                !selection.contains { $0.caseInsensitiveCompare(name) == .orderedSame }
                            }
                            if matches.isEmpty { message = "No more matching brands." }
                        } catch {
                            if !Task.isCancelled {
                                failed = true
                                message = "Couldn’t load brands."
                            }
                        }
                    }
                if let message {
                    HStack {
                        Text(message).font(.footnote)
                        if failed { Button("Retry") { retry += 1 } }
                    }
                }
                ForEach(matches, id: \.self) { name in
                    Button {
                        focused.wrappedValue = false
                        if !selection.contains(name) { selection.append(name) }
                        query = ""
                        matches = []
                    } label: {
                        HStack {
                            Text(name)
                            Spacer()
                            Image(systemName: "plus")
                        }.frame(minHeight: 44).contentShape(Rectangle())
                    }.accessibilityLabel("Add \(name)")
                }
            }
        }
        .foregroundStyle(QuenyaTheme.ink)
    }
}
