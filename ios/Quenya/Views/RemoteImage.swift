import ImageIO
import SwiftUI
import UIKit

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
        do {
            let (data, response) = try await URLSession.shared.data(from: url)
            guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
                return nil
            }
            return Self.downsample(data, maxPixelSize: pixelBucket)
        } catch {
            return nil
        }
    }

    func prefetch(_ paths: [String], pixelBucket: Int) async {
        let urls = paths.compactMap { URL(string: $0, relativeTo: AppConfig.baseURL)?.absoluteURL }
        await withTaskGroup(of: Void.self) { group in
            for url in urls {
                _ = group.addTaskUnlessCancelled { _ = await self.load(url, pixelBucket: pixelBucket) }
            }
        }
    }

    static func downsample(_ data: Data, maxPixelSize: Int) -> UIImage? {
        guard let source = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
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
            let previewImage = ImageCache.shared.preview(for: preview)
            let didFail = resolvedURL == nil || (failedPath != nil && failedPath == path)
            ZStack {
                if let previewImage, !didFail {
                    Image(uiImage: previewImage)
                        .resizable()
                        .aspectRatio(contentMode: contentMode)
                        .blur(radius: 14)
                        .scaleEffect(1.12)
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

// Serialize segmentation so scrolling through a batch doesn't run several models at once.
actor GarmentCutouts {
    static let shared = GarmentCutouts()
    private let cache = NSCache<NSString, UIImage>()
    private let context = CIContext()

    func extract(_ image: UIImage, url: URL) -> UIImage {
        guard let source = image.cgImage, !Task.isCancelled else { return image }
        // Swipe uses a larger image than the same item in a two-column outfit.
        let key = "\(url.absoluteString)|\(source.width)x\(source.height)" as NSString
        if let cached = cache.object(forKey: key) { return cached }
        let result = studioCutout(source) ?? foreground(source) ?? image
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

struct GarmentImage: View {
    let item: Item
    var pixelBucket = 800
    @Environment(AppState.self) private var state
    @State private var result: UIImage?
    @State private var loadedKey: String?

    var body: some View {
        let url = state.api.resolve(item.imagePath)
        let key = "\(url?.absoluteString ?? "")|\(pixelBucket)"
        ZStack {
            if loadedKey == key || url == nil {
                if let result, loadedKey == key {
                    Image(uiImage: result).resizable().scaledToFit()
                        .shadow(color: .black.opacity(0.12), radius: 3, y: 3)
                } else {
                    Image(systemName: "photo.badge.exclamationmark")
                        .foregroundStyle(QuenyaTheme.muted)
                        .accessibilityLabel("Photo unavailable")
                }
            } else {
                ProgressView().tint(QuenyaTheme.muted)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .task(id: key) {
            guard let url, loadedKey != key else { return }
            let image = await ImageCache.shared.load(url, pixelBucket: pixelBucket)
            guard !Task.isCancelled else { return }
            var processed: UIImage?
            if let image { processed = await GarmentCutouts.shared.extract(image, url: url) }
            guard !Task.isCancelled else { return }
            result = processed
            loadedKey = key
        }
    }
}
