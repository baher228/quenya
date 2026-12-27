import ImageIO
import SwiftUI
import UIKit

// Publish a small JPEG scan while the full card image is still downloading.
private final class ImageDownloads: NSObject, URLSessionDataDelegate, @unchecked Sendable {
    static let shared = ImageDownloads()
    static let previewReady = Notification.Name("QuenyaImagePreviewReady")

    private final class Transfer {
        var data = Data()
        var nextScan = 16 * 1024
        let completion: CheckedContinuation<Data?, Never>

        init(_ completion: CheckedContinuation<Data?, Never>) {
            self.completion = completion
        }
    }

    private let queue = OperationQueue()
    private var transfers: [Int: Transfer] = [:]
    private var session: URLSession!

    private override init() {
        super.init()
        queue.maxConcurrentOperationCount = 1
        let config = URLSessionConfiguration.default
        config.urlCache = URLCache(memoryCapacity: 8 << 20, diskCapacity: 160 << 20,
                                   diskPath: "QuenyaImages")
        session = URLSession(configuration: config, delegate: self, delegateQueue: queue)
    }

    func data(for url: URL) async -> Data? {
        await withCheckedContinuation { completion in
            queue.addOperation {
                let task = self.session.dataTask(with: url)
                self.transfers[task.taskIdentifier] = Transfer(completion)
                task.resume()
            }
        }
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        guard let transfer = transfers[dataTask.taskIdentifier] else { return }
        transfer.data.append(data)
        guard transfer.data.count >= transfer.nextScan, transfer.data.count <= 256 * 1024,
              transfer.data.starts(with: [0xff, 0xd8]),
              let url = dataTask.originalRequest?.url,
              let response = dataTask.response as? HTTPURLResponse,
              (200..<300).contains(response.statusCode) else { return }
        transfer.nextScan = transfer.data.count * 3
        let source = CGImageSourceCreateIncremental(nil)
        CGImageSourceUpdateData(source, transfer.data as CFData, false)
        guard let properties = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let jfif = properties[kCGImagePropertyJFIFDictionary] as? [CFString: Any],
              jfif[kCGImagePropertyJFIFIsProgressive] as? Bool == true,
              let frame = ImageCache.downsample(source, maxPixelSize: 240) else { return }
        transfer.nextScan = Int.max
        DispatchQueue.main.async {
            NotificationCenter.default.post(name: Self.previewReady, object: url,
                                            userInfo: ["frame": frame])
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        guard let transfer = transfers.removeValue(forKey: task.taskIdentifier) else { return }
        guard error == nil, let response = task.response as? HTTPURLResponse,
              (200..<300).contains(response.statusCode) else {
            transfer.completion.resume(returning: nil)
            return
        }
        transfer.completion.resume(returning: transfer.data)
    }
}

final class ImageCache: @unchecked Sendable {
    static let shared = ImageCache()
    private let cache = NSCache<NSString, UIImage>()
    private let lock = NSLock()
    private var inFlight: [String: Task<UIImage?, Never>] = [:]

    init() {
        cache.totalCostLimit = 80 * 1024 * 1024
    }

    static func pixelBucket(for size: CGSize, scale: CGFloat) -> Int {
        let requested = max(size.width, size.height) * scale
        if requested <= 400 { return 400 }
        if requested <= 800 { return 800 }
        return 1_400
    }

    func image(for url: URL, pixelBucket: Int) -> UIImage? {
        cache.object(forKey: cacheKey(url, pixelBucket: pixelBucket))
    }

    func preview(for dataURL: String?) -> UIImage? {
        guard let dataURL else { return nil }
        let key = "preview|\(dataURL)" as NSString
        if let cached = cache.object(forKey: key) { return cached }
        guard let comma = dataURL.firstIndex(of: ","),
              dataURL[..<comma].contains(";base64"),
              let data = Data(base64Encoded: String(dataURL[dataURL.index(after: comma)...])),
              let image = UIImage(data: data) else {
            return nil
        }
        let cost = image.cgImage.map { $0.bytesPerRow * $0.height } ?? 0
        cache.setObject(image, forKey: key, cost: cost)
        return image
    }

    func load(_ url: URL, pixelBucket: Int = 800) async -> UIImage? {
        if let cached = image(for: url, pixelBucket: pixelBucket) { return cached }
        let key = cacheKey(url, pixelBucket: pixelBucket)
        let task = lock.withLock {
            if let cached = cache.object(forKey: key) { return Task<UIImage?, Never> { cached } }
            if let existing = inFlight[key as String] { return existing }
            let task = Task.detached(priority: .userInitiated) {
                let image = await self.download(url, pixelBucket: pixelBucket)
                self.lock.withLock {
                    if let image {
                        let cost = image.cgImage.map { $0.bytesPerRow * $0.height } ?? 0
                        self.cache.setObject(image, forKey: key, cost: cost)
                    }
                    self.inFlight[key as String] = nil
                }
                return image
            }
            inFlight[key as String] = task
            return task
        }
        return await task.value
    }

    private func download(_ url: URL, pixelBucket: Int) async -> UIImage? {
        guard let data = await ImageDownloads.shared.data(for: url) else { return nil }
        return Self.downsample(data, maxPixelSize: pixelBucket)
    }

    func prefetch(_ paths: [String], pixelBucket: Int) async {
        let urls = paths.compactMap { URL(string: $0, relativeTo: AppConfig.baseURL)?.absoluteURL }
        await withTaskGroup(of: Void.self) { group in
            for url in urls {
                _ = group.addTaskUnlessCancelled { _ = await self.load(url, pixelBucket: pixelBucket) }
            }
        }
    }

    func prefetch(_ items: [Item], baseURL: URL) async -> [String: String] {
        var previews: [String: String] = [:]
        await withTaskGroup(of: (String, String?).self) { group in
            for item in items {
                guard !Task.isCancelled, let path = item.imagePath,
                      let url = URL(string: path, relativeTo: baseURL)?.absoluteURL else { continue }
                group.addTask {
                    guard let image = await self.load(url, pixelBucket: 1_400),
                          item.imagePreview == nil, item.source.lowercased() != "vinted",
                          let thumbnail = await image.byPreparingThumbnail(ofSize: CGSize(width: 160, height: 160)),
                          let jpeg = thumbnail.jpegData(compressionQuality: 0.65) else { return (path, nil) }
                    return (path, "data:image/jpeg;base64," + jpeg.base64EncodedString())
                }
            }
            for await (path, preview) in group {
                if let preview { previews[path] = preview }
            }
        }
        return previews
    }

    static func downsample(_ data: Data, maxPixelSize: Int) -> UIImage? {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
        return downsample(source, maxPixelSize: maxPixelSize)
    }

    fileprivate static func downsample(_ source: CGImageSource, maxPixelSize: Int) -> UIImage? {
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
            kCGImageSourceThumbnailMaxPixelSize: maxPixelSize
        ]
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else {
            return nil
        }
        return UIImage(cgImage: image)
    }

    private func cacheKey(_ url: URL, pixelBucket: Int) -> NSString {
        "\(url.absoluteString)|\(pixelBucket)" as NSString
    }
}

struct RemoteImage: View {
    let path: String?
    var contentMode: ContentMode = .fill
    var preview: String? = nil
    @Environment(\.displayScale) private var displayScale
    @State private var image: UIImage?
    @State private var partial: UIImage?
    @State private var partialURL: URL?
    @State private var loadedPath: String?
    @State private var failedPath: String?

    var body: some View {
        GeometryReader { geometry in
            let resolvedURL = path.flatMap {
                URL(string: $0, relativeTo: AppConfig.baseURL)?.absoluteURL
            }
            let pixelBucket = ImageCache.pixelBucket(for: geometry.size, scale: displayScale)
            let cachedImage = resolvedURL.flatMap {
                ImageCache.shared.image(for: $0, pixelBucket: pixelBucket)
            }
            let displayedImage = (loadedPath == path ? image : nil) ?? cachedImage
            let intermediate = partialURL == resolvedURL ? partial : nil
            let previewImage = intermediate ?? ImageCache.shared.preview(for: preview)
            let didFail = resolvedURL == nil || (failedPath != nil && failedPath == path)
            ZStack {
                if let previewImage, displayedImage == nil, !didFail {
                    Image(uiImage: previewImage)
                        .resizable()
                        .aspectRatio(contentMode: contentMode)
                        .blur(radius: 3)
                        .scaleEffect(contentMode == .fit ? 1 : 1.03)
                        .clipped()
                } else {
                    Rectangle().fill(QuenyaTheme.surface)
                }
                if let displayedImage {
                    Image(uiImage: displayedImage)
                        .resizable()
                        .aspectRatio(contentMode: contentMode)
                        .transition(.opacity)
                }
                if displayedImage == nil && didFail {
                    Image(systemName: "photo.badge.exclamationmark")
                        .foregroundStyle(QuenyaTheme.muted)
                        .accessibilityLabel("Photo unavailable")
                } else if displayedImage == nil {
                    ProgressView().tint(QuenyaTheme.muted)
                }
            }
            .frame(width: geometry.size.width, height: geometry.size.height)
            .clipped()
            .onReceive(NotificationCenter.default.publisher(for: ImageDownloads.previewReady)) { event in
                guard let url = event.object as? URL, url == resolvedURL, displayedImage == nil else { return }
                partialURL = url
                partial = event.userInfo?["frame"] as? UIImage
            }
            .task(id: "\(path ?? "")|\(pixelBucket)") {
                guard let path,
                      let url = URL(string: path, relativeTo: AppConfig.baseURL)?.absoluteURL else {
                    image = nil
                    loadedPath = nil
                    failedPath = path
                    return
                }
                image = nil
                loadedPath = nil
                failedPath = nil
                if let cached = ImageCache.shared.image(for: url, pixelBucket: pixelBucket) {
                    image = cached
                    loadedPath = path
                    return
                }
                let loaded = await ImageCache.shared.load(url, pixelBucket: pixelBucket)
                guard !Task.isCancelled else { return }
                if let loaded {
                    withAnimation(.easeOut(duration: 0.3)) {
                        image = loaded
                        loadedPath = path
                    }
                } else {
                    failedPath = path
                }
            }
        }
    }
}

import Vision
import CoreImage

/// Keep the framing decision with the processed pixels, including on cache hits.
final class GarmentRender: Sendable {
    let image: UIImage
    let isolated: Bool

    init(original: UIImage, cutout: UIImage?) {
        image = cutout ?? original
        isolated = cutout != nil
    }

    func fillsCard(onSwipe: Bool) -> Bool { onSwipe && !isolated }
}

// Serialize segmentation so scrolling through a batch doesn't run several models at once.
actor GarmentCutouts {
    static let shared = GarmentCutouts()
    private let cache = NSCache<NSString, GarmentRender>()
    private let context = CIContext()

    func extract(_ image: UIImage, url: URL) -> GarmentRender {
        guard let source = image.cgImage, !Task.isCancelled else { return GarmentRender(original: image, cutout: nil) }
        // Swipe uses a larger image than the same item in a two-column outfit.
        let key = "\(url.absoluteString)|\(source.width)x\(source.height)" as NSString
        if let cached = cache.object(forKey: key) { return cached }
        let result = GarmentRender(original: image, cutout: studioCutout(source) ?? foreground(source))
        cache.totalCostLimit = 32 * 1024 * 1024
        cache.setObject(result, forKey: key, cost: source.width * source.height * 4)
        return result
    }

    private func foreground(_ image: CGImage) -> UIImage? {
        let handler = VNImageRequestHandler(cgImage: image, options: [:])
        let request = VNGenerateForegroundInstanceMaskRequest()
        do {
            try handler.perform([request])
            guard let mask = request.results?.first, !mask.allInstances.isEmpty else { return nil }
            let buffer = try mask.generateMaskedImage(ofInstances: mask.allInstances,
                                                      from: handler, croppedToInstancesExtent: true)
            let output = CIImage(cvPixelBuffer: buffer)
            return context.createCGImage(output, from: output.extent).map { UIImage(cgImage: $0) }
        } catch {
            return nil
        }
    }

    // Remove only edge-connected studio backdrops. Interior details keep their original colours.
    private func studioCutout(_ image: CGImage) -> UIImage? {
        let w = image.width, h = image.height
        guard w > 8, h > 8,
              let bitmap = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8,
                                     bytesPerRow: w * 4, space: CGColorSpaceCreateDeviceRGB(),
                                     bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue),
              let data = bitmap.data else { return nil }
        bitmap.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
        let pixels = data.assumingMemoryBound(to: UInt8.self)
        let background = (0..<3).map { Int(pixels[$0]) }
        let transparent = pixels[3] == 0
        guard transparent || background.allSatisfy({ $0 > 155 }) else { return nil }
        func matches(_ index: Int) -> Bool {
            let offset = index * 4
            return pixels[offset + 3] != 0 && (0..<3).allSatisfy {
                abs(Int(pixels[offset + $0]) - background[$0]) < 22
            }
        }
        let corners = [w-1, w*(h-1), w*h-1]
        if transparent {
            guard corners.allSatisfy({ pixels[$0 * 4 + 3] == 0 }) else { return nil }
            return trimmed(bitmap, pixels, w, h)
        }
        guard corners.allSatisfy(matches) else { return nil }
        var queue = [Int]()
        func remove(_ index: Int) {
            guard matches(index) else { return }
            pixels.advanced(by: index * 4).update(repeating: 0, count: 4)
            queue.append(index)
        }
        for x in 0..<w { remove(x); remove(w*(h-1)+x) }
        for y in 0..<h { remove(y*w); remove(y*w+w-1) }
        while let i = queue.popLast() {
            if i % w > 0 { remove(i-1) }
            if i % w < w-1 { remove(i+1) }
            if i >= w { remove(i-w) }
            if i < w*(h-1) { remove(i+w) }
        }
        return trimmed(bitmap, pixels, w, h)
    }

    private func trimmed(_ bitmap: CGContext, _ pixels: UnsafeMutablePointer<UInt8>,
                         _ w: Int, _ h: Int) -> UIImage? {
        var left = w, right = 0, top = h, bottom = 0, count = 0
        for i in 0..<(w*h) where pixels[i*4+3] > 0 {
            count += 1
            left = min(left, i%w)
            right = max(right, i%w)
            top = min(top, i/w)
            bottom = max(bottom, i/w)
        }
        guard count > w*h/12, count < w*h*9/10 else { return nil }
        let bounds = CGRect(x: left, y: top, width: right-left+1, height: bottom-top+1)
        return bitmap.makeImage()?.cropping(to: bounds).map { UIImage(cgImage: $0) }
    }
}

// Report completion (including missing photos) from the actual rendered cutouts.
struct ResolvedGarments: PreferenceKey {
    static let defaultValue: Set<String> = []
    static func reduce(value: inout Set<String>, nextValue: () -> Set<String>) {
        value.formUnion(nextValue())
    }
}

struct GarmentImage: View {
    let item: Item
    var pixelBucket = 800
    var inOutfit = false
    var swipeInset: CGFloat?
    @Environment(AppState.self) private var state
    @State private var result: GarmentRender?
    @State private var loadedKey: String?

    var body: some View {
        let url = state.api.resolve(item.imagePath)
        let key = "\(url?.absoluteString ?? "")|\(pixelBucket)"
        ZStack {
            if loadedKey == key || url == nil {
                if let result, loadedKey == key {
                    if result.fillsCard(onSwipe: swipeInset != nil) {
                        GeometryReader { frame in
                            Image(uiImage: result.image).resizable().scaledToFill()
                                .frame(width: frame.size.width, height: frame.size.height)
                                .clipped()
                        }
                    } else {
                        Image(uiImage: result.image).resizable().scaledToFit()
                            .padding(swipeInset ?? 0)
                            .shadow(color: .black.opacity(0.12), radius: 3, y: 3)
                    }
                } else {
                    Image(systemName: "photo.badge.exclamationmark")
                        .foregroundStyle(QuenyaTheme.muted)
                        .accessibilityLabel("Photo unavailable")
                }
            } else if inOutfit {
                if let preview = ImageCache.shared.preview(for: item.imagePreview) {
                    Image(uiImage: preview).resizable().scaledToFit()
                } else {
                    Text(item.title).font(.caption).lineLimit(2)
                        .multilineTextAlignment(.center).foregroundStyle(QuenyaTheme.muted)
                }
            } else if url != nil {
                RemoteImage(path: item.imagePath, contentMode: swipeInset == nil ? .fit : .fill,
                            preview: item.imagePreview)
            } else {
                ProgressView().tint(QuenyaTheme.muted)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .preference(key: ResolvedGarments.self,
                    value: inOutfit && (loadedKey == key || url == nil) ? [item.id] : [])
        .task(id: key) {
            guard let url, loadedKey != key else { return }
            let image = await ImageCache.shared.load(url, pixelBucket: pixelBucket)
            guard !Task.isCancelled else { return }
            var processed: GarmentRender?
            if let image { processed = await GarmentCutouts.shared.extract(image, url: url) }
            guard !Task.isCancelled else { return }
            result = processed
            loadedKey = key
        }
    }
}
