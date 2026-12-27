import PhotosUI
import SwiftUI
import UIKit

struct BriefView: View {
    @Environment(AppState.self) private var state
    @State private var draft = Brief.default
    @State private var photoSelection: [PhotosPickerItem] = []
    @State private var photoData: [Data] = []
    @FocusState private var fieldFocused: Bool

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
        case ..<0.3: "mainstream"
        case ..<0.6: "A little different"
        case ..<0.85: "niche"
        default: "deep cut"
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                H1(text: state.briefMode == .edit ? "Style brief" : "New style")

                VStack(alignment: .leading, spacing: 8) {
                    FieldLabel(text: "What would you like to wear?")
                    TextField("Style", text: $draft.text,
                              prompt: Text("Loose trousers, a cropped jacket and small Japanese labels…")
                                .foregroundColor(QuenyaTheme.muted), axis: .vertical)
                        .accessibilityLabel("Describe your style")
                        .lineLimit(3...7)
                        .focused($fieldFocused)
                        .submitLabel(.done)
                        .onSubmit { fieldFocused = false }
                        .font(.system(size: 16))
                        .padding(14)
                        .background(QuenyaTheme.webSurface2, in: RoundedRectangle(cornerRadius: 14))
                        .overlay(RoundedRectangle(cornerRadius: 14).stroke(QuenyaTheme.webLine2, lineWidth: 1))
                        .onChange(of: draft.text) { _, value in
                            if value.count > 600 { draft.text = String(value.prefix(600)) }
                        }
                    Text("\(draft.text.count)/600")
                        .font(.system(size: 11))
                        .foregroundStyle(QuenyaTheme.muted)
                        .frame(maxWidth: .infinity, alignment: .trailing)
                }

                SegmentedChoice(title: "Department", selected: $draft.gender, options: [
                    ("menswear", "Menswear"), ("womenswear", "Womenswear"), ("both", "Both")
                ])
                SegmentedChoice(title: "Looking for", selected: $draft.lookingFor, options: [
                    ("outfits", "Outfits"), ("pieces", "Single pieces")
                ])
                if draft.lookingFor == "outfits" {
                    SegmentedChoice(
                        title: "Shoes",
                        selected: Binding(
                            get: { draft.includeShoes ? "yes" : "no" },
                            set: { draft.includeShoes = $0 == "yes" }
                        ),
                        options: [("yes", "Include shoes"), ("no", "Clothes only")]
                    )
                }
                if draft.lookingFor == "pieces" {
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
                }
                SegmentedChoice(title: "Condition", selected: $draft.condition, options: [
                    ("second-hand", "Second-hand"), ("new", "New"), ("both", "Both")
                ])
                VStack(alignment: .leading, spacing: 8) {
                    FieldLabel(text: "How experimental?", detail: nicheWord)
                    Slider(value: $draft.niche, in: 0...1)
                        .accessibilityLabel("How experimental?")
                        .accessibilityValue(nicheWord)
                        .tint(QuenyaTheme.sage)
                }
                VStack(alignment: .leading, spacing: 8) {
                    FieldLabel(text: "Budget per outfit", detail: "up to £\(Int(draft.budgetGbp).formatted())")
                    Slider(
                        value: Binding(
                            get: { budgetIndex },
                            set: { draft.budgetGbp = Double(Self.budgetSteps[max(0, min(Self.budgetSteps.count - 1, Int($0.rounded())))] ) }
                        ),
                        in: 0...Double(Self.budgetSteps.count - 1),
                        step: 1
                    )
                    .tint(QuenyaTheme.sage)
                    .accessibilityLabel("Budget per outfit")
                    .accessibilityValue(gbp(draft.budgetGbp))
                }
                BrandPicker(selection: $draft.preferredBrands)
                    .id(state.briefMode == .edit ? state.activeBoard?.id : nil)
                VStack(alignment: .leading, spacing: 8) {
                    FieldLabel(text: "Sizes")
                    HStack(spacing: 10) {
                        sizeField("Tops", keyPath: \.tops)
                        sizeField("Waist", keyPath: \.waist)
                        sizeField("Shoes UK", keyPath: \.shoes)
                    }
                }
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
                                        .foregroundStyle(QuenyaTheme.webPhone, QuenyaTheme.webText)
                                        .padding(4)
                                }
                            }
                            .buttonStyle(.plain)
                            .accessibilityLabel("Remove photo \(index + 1)")
                        }
                        if photoData.count < 3 {
                            PhotosPicker(selection: $photoSelection, maxSelectionCount: 3, matching: .images) { [ink = QuenyaTheme.ink, surface = QuenyaTheme.surface] in
                                Text("+ Add")
                                    .font(.system(size: 13, weight: .medium))
                                    .foregroundStyle(ink)
                                    .frame(width: 70, height: 70)
                                    .background(surface, in: RoundedRectangle(cornerRadius: 12))
                            }
                        }
                    }
                }

                if state.creatingBrief {
                    LoadingLabel(title: "Building your style")
                    SlowHint(text: "Still working, reading your brief and picking a first deck…")
                } else if let error = state.briefError {
                    ErrorPanel(message: error)
                }
                PillButton(
                    title: state.briefMode == .edit ? "Update style" : "Create style",
                    primary: true,
                    disabled: draft.text.trimmingCharacters(in: .whitespacesAndNewlines).count < 3,
                    busy: state.busy.isBusy("brief.submit")
                ) {
                    Task { await state.submitBrief(draft, photos: photoData) }
                }
                .frame(maxWidth: .infinity)
                if !state.creatingBrief && state.briefMode == .edit && state.canCreateStyle {
                    Button("+ New style instead") { state.startNewStyle() }
                        .font(.system(size: 13))
                        .foregroundStyle(QuenyaTheme.muted)
                        .frame(maxWidth: .infinity)
                        .contentShape(Rectangle())
                }
            }
            .quenyaPage()
            .padding(18)
        }
        .background(QuenyaTheme.cream)
        .scrollDismissesKeyboard(.immediately)
        .dismissKeyboardOnTap()
        .keyboardDoneToolbar()
        .onAppear { draft = state.currentBrief.merged() }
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
        .onChange(of: photoSelection) { _, items in
            Task {
                var loaded: [Data] = []
                for item in items.prefix(3) {
                    if let data = try? await item.loadTransferable(type: Data.self),
                       let jpeg = jpegData(data) {
                        loaded.append(jpeg)
                    }
                }
                photoData = loaded
            }
        }
    }

    private func sizeField(_ label: String, keyPath: WritableKeyPath<Sizes, String>) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(label).font(.footnote).foregroundStyle(QuenyaTheme.muted)
            TextField(label, text: Binding(
                get: { draft.sizes[keyPath: keyPath] },
                set: { draft.sizes[keyPath: keyPath] = String($0.prefix(8)) }
            ))
            .font(.system(size: 16))
            .focused($fieldFocused)
            .submitLabel(.done)
            .onSubmit { fieldFocused = false }
            .textInputAutocapitalization(.characters)
            .padding(10)
            .background(QuenyaTheme.webSurface2, in: RoundedRectangle(cornerRadius: 12))
            .overlay(RoundedRectangle(cornerRadius: 12).stroke(QuenyaTheme.webLine2, lineWidth: 1))
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

private struct SegmentedChoice: View {
    let title: String
    @Binding var selected: String
    let options: [(String, String)]
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            FieldLabel(text: title)
            let layout = typeSize >= .xxLarge ? AnyLayout(VStackLayout(spacing: 3)) : AnyLayout(HStackLayout(spacing: 3))
            layout {
                ForEach(options, id: \.0) { value, label in
                    Button { selected = value } label: {
                        Text(label)
                            .font(.subheadline.weight(selected == value ? .semibold : .regular))
                            .lineLimit(typeSize.isAccessibilitySize ? nil : 1)
                            .minimumScaleFactor(0.8)
                            .foregroundStyle(selected == value ? QuenyaTheme.webText : QuenyaTheme.webSegmentMuted)
                            .frame(maxWidth: .infinity, minHeight: 44)
                            .padding(.horizontal, 4)
                            .background(selected == value ? QuenyaTheme.webSegmentSelected : .clear, in: RoundedRectangle(cornerRadius: 9))
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(selected == value ? .isSelected : [])
                }
            }
            .padding(3)
            .background(QuenyaTheme.webSurface2, in: RoundedRectangle(cornerRadius: 12))
        }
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
                    }.frame(minHeight: 44)
                }.accessibilityLabel("Remove \(name)")
            }
            if selection.count < 20 {
                TextField("Search brands", text: $query)
                    .autocorrectionDisabled()
                    .onChange(of: query) { _, value in
                        if value.count > 64 { query = String(value.prefix(64)) }
                    }
                    .padding(14)
                    .background(QuenyaTheme.webSurface2, in: RoundedRectangle(cornerRadius: 12))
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
                        if !selection.contains(name) { selection.append(name) }
                        query = ""
                        matches = []
                    } label: {
                        HStack {
                            Text(name)
                            Spacer()
                            Image(systemName: "plus")
                        }.frame(minHeight: 44)
                    }.accessibilityLabel("Add \(name)")
                }
            }
        }
        .foregroundStyle(QuenyaTheme.ink)
    }
}
