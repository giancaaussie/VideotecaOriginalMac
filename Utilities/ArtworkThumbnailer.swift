import AppKit
import ImageIO

/// Fast, thread-safe artwork downsampling for list and grid cells.
///
/// Uses `CGImageSourceCreateThumbnailAtIndex`, which decodes straight to a small bitmap
/// instead of decoding the full-size cover first, so scrolling never pays for a
/// 1400 px JPEG just to draw a 40 pt thumbnail. Always call it off the main thread.
enum ArtworkThumbnailer {
    /// Returns a square, aspect-filled bitmap of `pixelSize` × `pixelSize` pixels,
    /// optionally clipped to rounded corners (in pixels).
    static func squareThumbnail(from data: Data, pixelSize: Int, cornerRadius: CGFloat = 0) -> CGImage? {
        guard pixelSize > 0, !data.isEmpty else { return nil }
        guard let source = downsampledImage(from: data, minSide: pixelSize) ?? fallbackDecode(data) else {
            return nil
        }

        let width = source.width
        let height = source.height
        let side = min(width, height)
        guard side > 0 else { return nil }
        let cropRect = CGRect(x: (width - side) / 2, y: (height - side) / 2, width: side, height: side)
        let cropped = source.cropping(to: cropRect) ?? source

        let hasAlpha = cornerRadius > 0
        let bitmapInfo = (hasAlpha ? CGImageAlphaInfo.premultipliedFirst : CGImageAlphaInfo.noneSkipFirst).rawValue
            | CGBitmapInfo.byteOrder32Little.rawValue
        guard let context = CGContext(
            data: nil,
            width: pixelSize,
            height: pixelSize,
            bitsPerComponent: 8,
            bytesPerRow: 0,
            space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: bitmapInfo
        ) else { return nil }

        let rect = CGRect(x: 0, y: 0, width: pixelSize, height: pixelSize)
        if hasAlpha {
            context.addPath(CGPath(roundedRect: rect, cornerWidth: cornerRadius, cornerHeight: cornerRadius, transform: nil))
            context.clip()
        }
        context.interpolationQuality = .high
        context.draw(cropped, in: rect)
        return context.makeImage()
    }

    /// Decodes at (about) the size we need. The thumbnail's longest side is chosen so
    /// its *shortest* side still covers `minSide`, which keeps aspect-fill crops sharp.
    private static func downsampledImage(from data: Data, minSide: Int) -> CGImage? {
        let sourceOptions = [kCGImageSourceShouldCache: false] as CFDictionary
        guard let source = CGImageSourceCreateWithData(data as CFData, sourceOptions),
              CGImageSourceGetCount(source) > 0 else { return nil }

        var maxPixel = minSide
        if let props = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
           let w = props[kCGImagePropertyPixelWidth] as? Int,
           let h = props[kCGImagePropertyPixelHeight] as? Int,
           w > 0, h > 0 {
            let longest = max(w, h)
            let shortest = min(w, h)
            maxPixel = min(longest, Int((Double(minSide) * Double(longest) / Double(shortest)).rounded(.up)))
        }

        let options = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
            kCGImageSourceThumbnailMaxPixelSize: max(1, maxPixel)
        ] as CFDictionary
        return CGImageSourceCreateThumbnailAtIndex(source, 0, options)
    }

    /// Some odd embedded covers make ImageIO fail; AppKit can still read them.
    private static func fallbackDecode(_ data: Data) -> CGImage? {
        NSImage(data: data)?.cgImage(forProposedRect: nil, context: nil, hints: nil)
    }
}
