import AuthenticationServices
import CryptoKit
import SwiftUI

struct AuthorizationFlow {
    let state = UUID().uuidString
    let verifier = UUID().uuidString + UUID().uuidString

    func url(domain: String, client: String, provider: String?) -> URL? {
        let challenge = Data(SHA256.hash(data: Data(verifier.utf8))).base64EncodedString()
            .replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
        var parts = URLComponents()
        parts.scheme = "https"
        parts.host = domain
        parts.path = "/oauth2/authorize"
        var fields = ["response_type": "code", "client_id": client, "scope": "openid email",
                      "redirect_uri": "quenya://auth/callback", "state": state,
                      "code_challenge": challenge, "code_challenge_method": "S256"]
        if let provider { fields["identity_provider"] = provider }
        parts.queryItems = fields.map { URLQueryItem(name: $0.key, value: $0.value) }
        return parts.url
    }

    func result(_ url: URL) throws -> LoginCode {
        let parts = URLComponents(url: url, resolvingAgainstBaseURL: false)
        let fields = parts?.queryItems ?? []
        let codes = fields.filter { $0.name == "code" }
        guard parts?.scheme == "quenya", parts?.host == "auth", parts?.path == "/callback",
              parts?.user == nil, parts?.port == nil, parts?.fragment == nil,
              fields.filter({ $0.name == "state" }).map(\.value) == [state],
              !fields.contains(where: { $0.name == "error" }),
              codes.count == 1, let code = codes.first?.value, !code.isEmpty else {
            throw APIError(status: 0, message: "Sign-in couldn’t be verified. Try again.", requestIds: [])
        }
        return LoginCode(code: code, verifier: verifier)
    }
}

@MainActor
private final class BrowserLogin: NSObject, ASWebAuthenticationPresentationContextProviding {
    private var session: ASWebAuthenticationSession?
    private let window: UIWindow
    init(window: UIWindow) { self.window = window }
    func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor { window }

    func open(_ url: URL) async throws -> URL {
        defer { session = nil }
        return try await withCheckedThrowingContinuation { continuation in
            let browser = ASWebAuthenticationSession(url: url, callbackURLScheme: "quenya") { result, error in
                if let result { continuation.resume(returning: result) }
                else { continuation.resume(throwing: error ?? CancellationError()) }
            }
            browser.presentationContextProvider = self
            browser.prefersEphemeralWebBrowserSession = true
            session = browser
            if !browser.start() { continuation.resume(throwing: URLError(.cannotConnectToHost)) }
        }
    }
}

struct MemberLogin: View {
    @Environment(AppState.self) private var state
    var linking = false
    var signInOnly = false
    var initialOptions: SignInOptions?
    @State private var loaded: SignInOptions?
    private var options: SignInOptions? { initialOptions ?? loaded }
    @State private var busy: String?
    @State private var error: String?

    var body: some View {
        VStack(spacing: 10) {
            if let options, options.clientId != nil {
                provider("Apple", id: "SignInWithApple")
                provider("Google", id: "Google")
                provider("email", id: nil)
            } else if options == nil && error == nil {
                ProgressView().frame(height: 44)
            }
            if let error {
                Text(error).font(.footnote).foregroundStyle(QuenyaTheme.webMuted)
                if options == nil { Button("Retry") { Task { await load() } } }
            }
        }
        .disabled(busy != nil || state.busy.isBusy("auth.invite"))
        .task { if options == nil { await load() } }
    }

    private func load() async {
        error = nil
        do { loaded = try await state.api.signInOptions() }
        catch { self.error = "Couldn’t load sign-in options." }
    }

    private func provider(_ label: String, id: String?) -> some View {
        Button { Task { await authorize(label, provider: id) } } label: {
            HStack(spacing: 8) {
                if busy == label { ProgressView().tint(label == "Apple" ? .white : QuenyaTheme.ink) }
                else if label == "Apple" { Image(systemName: "apple.logo") }
                else if label == "email" { Image(systemName: "envelope") }
                Text(linking ? "Connect with \(label)" : signInOnly ? "Sign in with \(label)" : "Sign up with \(label)")
            }
            .font(.body.weight(.medium))
            .foregroundStyle(label == "Apple" ? Color.white : QuenyaTheme.ink)
            .frame(maxWidth: .infinity).padding(.vertical, 15)
            .background(label == "Apple" ? Color.black : Color.white, in: Capsule())
            .overlay(Capsule().stroke(label == "Apple" ? .clear : RegistrationStyle.line))
        }.buttonStyle(.plain)
    }

    @MainActor private func authorize(_ label: String, provider: String?) async {
        if AppConfig.isDemo {
            error = "Demo only. Use the invite token demo."
            return
        }
        let flow = AuthorizationFlow()
        guard busy == nil, let domain = options?.domain, let client = options?.clientId,
              let url = flow.url(domain: domain, client: client, provider: provider),
              let window = UIApplication.shared.connectedScenes.compactMap({ $0 as? UIWindowScene })
                .first(where: { $0.activationState == .foregroundActive })?.keyWindow else { return }
        let owner = state.user?.id
        busy = label
        error = nil
        defer { busy = nil }
        do {
            let callback = try await BrowserLogin(window: window).open(url)
            var code = try flow.result(callback)
            if signInOnly { code.signInOnly = true }
            guard owner == state.user?.id else { return }
            if linking {
                try await state.api.connect(code)
                if owner == state.user?.id { state.fitProfile?.connected = true }
            } else {
                await state.authenticate { try await state.api.exchange(code) }
            }
        } catch ASWebAuthenticationSessionError.canceledLogin { }
        catch is CancellationError { }
        catch { self.error = error.localizedDescription }
    }
}

private struct WelcomeCollage: View {
    @Environment(\.accessibilityReduceMotion) private var reduce
    @State private var entered = false

    var body: some View {
        GeometryReader { frame in
            let width = max(frame.size.width * 0.39, frame.size.height * 0.29)
            let gap = width * 0.045
            HStack(alignment: .top, spacing: gap) {
                VStack(spacing: gap) {
                    tile("p8", width, 0.95, zoom: 2.2)
                    tile("people-1", width, 1.54, zoom: 2.08)
                    tile("techno-61", width, 1.1, zoom: 1.3)
                }.offset(y: -width * 0.25)
                VStack(spacing: gap) {
                    tile("people-67", width, 1.97, zoom: 2.32)
                    tile("f1", width, 0.87, zoom: 0.9, angle: -18)
                    tile("people-120", width, 1.2, zoom: 2.45)
                }
                VStack(spacing: gap) {
                    tile("people-121", width, 1.6, zoom: 1.55)
                    tile("gorp-92", width, 1.04, zoom: 1.36)
                    tile("people-69", width, 1.5, zoom: 1.7)
                }.offset(y: -width * 0.33)
            }
            .frame(width: frame.size.width, height: frame.size.height, alignment: .top)
            .offset(y: entered || reduce ? -width * 0.12 : 0)
            .onAppear { withAnimation(.easeOut(duration: 0.85)) { entered = true } }
        }
        .clipped()
        .mask(LinearGradient(stops: [.init(color: .black.opacity(0.18), location: 0.08),
                                     .init(color: .black, location: 0.22),
                                     .init(color: .black, location: 0.66),
                                     .init(color: .clear, location: 1)], startPoint: .top, endPoint: .bottom))
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }

    private func tile(_ name: String, _ width: CGFloat, _ ratio: CGFloat,
                      zoom: CGFloat, angle: Double = 0) -> some View {
        RegistrationStyle.field
            .frame(width: width, height: width * ratio)
            .overlay {
                if let data = NSDataAsset(name: "Welcome-" + name), let photo = UIImage(data: data.data) {
                    Image(uiImage: photo).resizable().scaledToFit().scaleEffect(zoom)
                        .rotationEffect(.degrees(angle))
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: width * 0.1, style: .continuous))
    }
}

enum RegistrationStyle {
    static let paper = Color(hex: 0xFBFBF9)
    static let field = Color(hex: 0xF0F0ED)
    static let line = Color(hex: 0xCECEC8)
    static let secondary = Color(hex: 0x5F605C)
}

struct RegistrationHeading: View {
    let step: Int?
    let title: String
    let subtitle: String

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let step {
                HStack(spacing: 6) {
                    ForEach(1...2, id: \.self) { i in
                        Capsule().fill(i <= step ? QuenyaTheme.sage : RegistrationStyle.line)
                            .frame(height: 3)
                    }
                }
                .accessibilityHidden(true)
                Text(step == 1 ? "1 of 2  ·  Account" : "2 of 2  ·  Profile")
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(QuenyaTheme.sage)
                    .padding(.bottom, 16)
            }
            Text(title)
                .font(.custom("Baskerville", size: 44, relativeTo: .largeTitle))
                .tracking(-1.2)
                .accessibilityAddTraits(.isHeader)
            Text(subtitle).foregroundStyle(RegistrationStyle.secondary).lineSpacing(3)
        }
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct InviteView: View {
    private enum Panel: String, Identifiable {
        case account, signIn, invite, debug
        var id: String { rawValue }
    }

    @Environment(AppState.self) private var state
    @State private var options: SignInOptions?
    @State private var unavailable = false
    @State private var panel: Panel?
    @State private var input = ""
    @FocusState private var focused: Bool
    @Environment(\.dynamicTypeSize) private var typeSize


    private var open: Bool { options?.openSignup == true && options?.clientId != nil }
    private var working: Bool { state.busy.isBusy("auth.invite") }

    var body: some View {
        NavigationStack {
            welcome
                .navigationDestination(item: $panel) { selection in
                    if selection == .debug { DebugSettingsView() }
                    else { accountPage(selection) }
                }
        }
        .preferredColorScheme(.light)
        .task { await load() }
    }

    private var welcome: some View {
        GeometryReader { proxy in
            ScrollView {
                VStack(spacing: 0) {
                    Spacer(minLength: max(130, proxy.size.height * 0.55))
                    Text("Quenya")
                        .font(.custom("Baskerville", size: 84, relativeTo: .largeTitle))
                        .tracking(-4).lineLimit(1).minimumScaleFactor(0.45)
                        .accessibilityAddTraits(.isHeader)
                    Text("Swipe on pieces. Build your outfits.")
                        .font(.body).multilineTextAlignment(.center)
                        .foregroundStyle(QuenyaTheme.webSoft).padding(.top, 8)
                    actions.padding(.top, 32)
                    if panel == nil { feedback }
                    HStack(spacing: 24) {
                        if let privacy = URL(string: "https://quenya.co.uk/privacy") {
                            Link("Privacy notice", destination: privacy).underline()
                        }
                        if state.isDebug { Button("Debug") { panel = .debug } }
                    }
                    .font(.footnote).foregroundStyle(QuenyaTheme.webMuted)
                    .frame(minHeight: 44).padding(.top, 8)
                }
                .frame(maxWidth: 430)
                .padding(.horizontal, 26).padding(.bottom, 10)
                .frame(maxWidth: .infinity, minHeight: proxy.size.height)
                .background(alignment: .top) {
                    WelcomeCollage()
                        .frame(height: max(130, proxy.size.height * 0.55) + proxy.safeAreaInsets.top)
                        .offset(y: -proxy.safeAreaInsets.top)
                }
            }
            .scrollClipDisabled()
            .scrollBounceBehavior(.basedOnSize)
        }
        .background(RegistrationStyle.paper.ignoresSafeArea())
    }

    private var collectionStrip: some View {
        HStack(spacing: 5) {
            ForEach(["people-1", "people-120", "people-67"], id: \.self) { name in
                if let data = NSDataAsset(name: "Welcome-" + name), let photo = UIImage(data: data.data) {
                    Color.clear
                        .aspectRatio(0.88, contentMode: .fit)
                        .overlay {
                            Image(uiImage: photo).resizable().scaledToFill()
                                .scaleEffect(name == "people-67" ? 1.68 : 1.42, anchor: .init(x: 0.5, y: 0.26))
                        }
                        .clipped()
                }
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: 12))
        .accessibilityHidden(true)
    }

    private func accountPage(_ selection: Panel) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 24) {
                switch selection {
                case .account:
                    RegistrationHeading(step: 1, title: "Create your account",
                                        subtitle: "Save your favourite pieces and build outfits around them.")
                case .invite:
                    RegistrationHeading(step: 1, title: "Your invitation",
                                        subtitle: "Paste the link or code from your invitation to join Quenya.")
                default:
                    RegistrationHeading(step: nil, title: "Welcome back",
                                        subtitle: "Sign in with the account you used to join Quenya.")
                }
                if !typeSize.isAccessibilitySize && !focused {
                    collectionStrip
                }
                if selection == .invite {
                    inviteForm
                } else {
                    MemberLogin(signInOnly: selection == .signIn, initialOptions: options)
                        .id(selection)
                }
                feedback
                if selection != .signIn && options?.clientId != nil {
                    Button("Already a member? Sign in") { panel = .signIn }
                        .frame(maxWidth: .infinity, minHeight: 44)
                } else if selection == .signIn && open {
                    Button("New to Quenya? Sign up") { panel = .account }
                        .frame(maxWidth: .infinity, minHeight: 44)
                }
            }
            .font(.body)
            .frame(maxWidth: 440)
            .padding(24)
            .frame(maxWidth: .infinity)
        }
        .scrollDismissesKeyboard(.interactively)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .principal) {
                Text("Quenya").font(.custom("Baskerville", fixedSize: 29)).tracking(-1)
            }
        }
        .background(RegistrationStyle.paper.ignoresSafeArea())
    }

    private var actions: some View {
        VStack(spacing: 4) {
            if options == nil && !unavailable {
                ProgressView("Loading sign-in options").frame(minHeight: 54)
                Button("I have an invite") { panel = .invite }.frame(minHeight: 44)
            } else {
                Button { panel = open ? .account : .invite } label: {
                    Text(open ? "Create account" : "Use an invite")
                        .font(.body.weight(.semibold)).foregroundStyle(QuenyaTheme.webPhone)
                        .frame(maxWidth: .infinity).padding(.vertical, 17)
                        .background(QuenyaTheme.ink, in: Capsule())
                }
                if open {
                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 24) { returningActions }
                        VStack(spacing: 0) { returningActions }
                    }
                } else if options?.clientId != nil {
                    Button("Already a member? Sign in") { panel = .signIn }.frame(minHeight: 44)
                } else if unavailable {
                    Button("Retry loading sign-in options") { Task { await load() } }.frame(minHeight: 44)
                } else {
                    Text("Private beta · Invite required").foregroundStyle(QuenyaTheme.webMuted).frame(minHeight: 44)
                }
            }
        }.font(.subheadline.weight(.medium)).buttonStyle(.plain).disabled(working)
    }

    @ViewBuilder private var returningActions: some View {
        Button("Sign in") { panel = .signIn }.fixedSize().frame(minHeight: 44)
        Button("I have an invite") { panel = .invite }.fixedSize().frame(minHeight: 44)
    }

    private var inviteForm: some View {
        VStack(spacing: 16) {
            TextField("Invite link or code", text: $input,
                      prompt: Text("Invite link or code").foregroundColor(QuenyaTheme.webMuted))
                .textInputAutocapitalization(.never).autocorrectionDisabled()
                .padding().background(Color.white, in: RoundedRectangle(cornerRadius: 14))
                .overlay(RoundedRectangle(cornerRadius: 14).stroke(focused ? QuenyaTheme.sage : RegistrationStyle.line))
                .focused($focused).submitLabel(.go).onSubmit(redeem)
            let empty = input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            Button(action: redeem) {
                Text("Continue").font(.headline).opacity(working ? 0 : 1)
                    .frame(maxWidth: .infinity, minHeight: 52)
                    .foregroundStyle(empty ? RegistrationStyle.secondary : Color.white)
                    .background(empty ? RegistrationStyle.field : QuenyaTheme.ink, in: Capsule())
                    .overlay { if working { ProgressView().tint(.white) } }
            }
            .buttonStyle(.plain)
            .disabled(empty || working)
        }
    }

    @ViewBuilder private var feedback: some View {
        if case .signedOut(let message) = state.authPhase, let message { ErrorPanel(message: message) }
    }

    private func redeem() {
        guard !working, !input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        focused = false
        Task { await state.redeemInvite(input) }
    }

    private func load() async {
        unavailable = false
        #if DEBUG && targetEnvironment(simulator)
        if AppConfig.isDemo, let mode = UserDefaults.standard.string(forKey: "WelcomePreview") {
            options = mode == "private" ? SignInOptions(domain: nil, clientId: nil, openSignup: false)
                : SignInOptions(domain: "demo.invalid", clientId: "demo", openSignup: mode != "beta")
            if ["invite", "account", "signIn"].contains(mode) { panel = Panel(rawValue: mode) }
            return
        }
        #endif
        do { options = try await state.api.signInOptions() }
        catch { unavailable = true }
    }
}
