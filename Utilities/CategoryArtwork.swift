import AppKit
import CoreText

// Split out of `ImageUtils`, which is at SwiftLint's type-length limit.

private final class CategoryArtworkOperation: Operation, @unchecked Sendable {
    private let continuation: CheckedContinuation<Data?, Never>
    private let work: (@escaping () -> Bool) -> Data?

    init(
        continuation: CheckedContinuation<Data?, Never>,
        work: @escaping (@escaping () -> Bool) -> Data?
    ) {
        self.continuation = continuation
        self.work = work
        super.init()
    }

    override func main() {
        continuation.resume(returning: isCancelled ? nil : work { self.isCancelled })
    }
}

// MARK: - Procedural Artwork Style

/// Visual family for generated artwork: a hue band plus a background figure, one per type.
enum CategoryArtworkStyle: String {
    case genre
    case year
    case decade
    case folder

    /// Narrow hue range per type, except genres, decades, and years, which use the whole wheel
    /// so adjacent decades/years can land on visually distinct colors.
    private var hueBand: (start: CGFloat, span: CGFloat) {
        switch self {
        case .genre, .year, .decade: return (0, 1)
        case .folder: return (0.25, 0.13)  // sage → green
        }
    }

    /// Hue distance between a tile's two stops, capped so one tile never reads as a duotone.
    private var gradientSpread: CGFloat {
        if self == .year || self == .decade { return 0.12 }
        return min(hueBand.span * 0.45, 0.1)
    }

    /// Bucketed so two entities either share a hue or differ visibly, never collide invisibly.
    private var hueBucketCount: Int {
        max(6, Int((hueBand.span * 24).rounded()))
    }

    private static let goldenRatio: CGFloat = 0.618033988749895

    /// Curated hues for common decades; anything else (and every year) uses a golden-ratio
    /// step from the numeric value so adjacent tiles don't share a color.
    private static let decadeHues: [Int: CGFloat] = [
        1940: 0.08,  // amber
        1950: 0.58,  // teal
        1960: 0.78,  // violet
        1970: 0.12,  // gold
        1980: 0.92,  // magenta
        1990: 0.33,  // green
        2000: 0.62,  // blue
        2010: 0.48,  // cyan
        2020: 0.72   // purple
    ]

    private static func distinctHue(from label: String?, style: CategoryArtworkStyle) -> CGFloat? {
        guard style == .year || style == .decade, let label else { return nil }
        let digits = label.filter(\.isNumber)
        guard let value = Int(digits), !digits.isEmpty else { return nil }
        if style == .decade {
            let decade = (value / 10) * 10
            if let hue = decadeHues[decade] { return hue }
            return (CGFloat(decade) * 0.17).truncatingRemainder(dividingBy: 1.0)
        }
        // ~133° between consecutive years, so 1991 and 1992 never look alike.
        return (CGFloat(value) * 0.37).truncatingRemainder(dividingBy: 1.0)
    }

    /// Only years and decades: short fixed-width values that won't truncate at tile size.
    var drawsLabel: Bool {
        self == .year || self == .decade
    }

    func palette(hue hueHash: Int, isDark: Bool, label: String? = nil) -> CategoryArtworkPalette {
        let band = hueBand

        // Years and decades take a hue from the number itself so neighbors (1991 vs 1992,
        // 1960s vs 1970s) land far apart on the wheel instead of sharing one amber/teal band.
        let hue: CGFloat
        if let labeledHue = Self.distinctHue(from: label, style: self) {
            hue = labeledHue
        } else {
            let bucket = hueHash % hueBucketCount
            let position = (CGFloat(bucket) * Self.goldenRatio).truncatingRemainder(dividingBy: 1.0)
            hue = (band.start + position * band.span).truncatingRemainder(dividingBy: 1.0)
        }
        let secondHue = (hue + gradientSpread).truncatingRemainder(dividingBy: 1.0)

        // Tone varies within a bucket, so a hue collision still reads as a different shade.
        let tone = CGFloat(ImageUtils.mix(hueHash, 11) % 101) / 100.0 - 0.5

        func tint(_ hue: CGFloat, saturation: CGFloat, brightness: CGFloat) -> NSColor {
            NSColor(
                hue: hue,
                saturation: min(max(saturation + tone * 0.14, 0.15), 0.7),
                brightness: min(max(brightness - tone * 0.05, 0.22), 0.98),
                alpha: 1
            )
        }

        // Pastel in light mode, pulled down in dark so a wall of tiles doesn't glare.
        // Decades and years get a slightly richer saturation so their varied hues read clearly.
        let rich = self == .year || self == .decade
        return CategoryArtworkPalette(
            start: tint(hue, saturation: isDark ? (rich ? 0.52 : 0.42) : (rich ? 0.44 : 0.34), brightness: isDark ? 0.42 : 0.94),
            end: tint(secondHue, saturation: isDark ? (rich ? 0.60 : 0.5) : (rich ? 0.54 : 0.46), brightness: isDark ? 0.30 : 0.86),
            accent: NSColor(hue: secondHue, saturation: isDark ? 0.35 : 0.30, brightness: isDark ? 0.62 : 1.0, alpha: 1),
            accentAlpha: isDark ? 0.14 : 0.32,
            // Stepped away from the backdrop's brightness, or the number is as faint as the lines.
            label: isDark
                ? NSColor(hue: secondHue, saturation: 0.22, brightness: 0.95, alpha: 0.42)
                : NSColor(hue: secondHue, saturation: 0.38, brightness: 0.58, alpha: 0.5)
        )
    }
}

struct CategoryArtworkPalette {
    let start: NSColor
    let end: NSColor
    let accent: NSColor
    let accentAlpha: CGFloat
    let label: NSColor
}

extension ImageUtils {
    private static let generationQueue: OperationQueue = {
        let queue = OperationQueue()
        queue.maxConcurrentOperationCount = max(2, ProcessInfo.processInfo.activeProcessorCount / 2)
        queue.qualityOfService = .utility
        return queue
    }()

    private static let generatedArtworkCache: NSCache<NSString, NSData> = {
        let cache = NSCache<NSString, NSData>()
        // The key carries the colour scheme, so both appearances would otherwise be retained.
        cache.countLimit = 1_000
        cache.totalCostLimit = 24 * 1024 * 1024
        return cache
    }()

    /// Scheme is in the key: each style renders a light and a dark variant off the same seed.
    private static func artworkCacheKey(seed: String, style: CategoryArtworkStyle, isDark: Bool) -> NSString {
        "\(seed)-\(style.rawValue)-\(isDark ? "d" : "l")" as NSString
    }

    /// Cache lookup only, so it is safe in a view body; nil if nothing has rendered yet.
    static func generatedCategoryArtwork(seed: String, style: CategoryArtworkStyle, isDark: Bool) -> Data? {
        generatedArtworkCache.object(forKey: artworkCacheKey(seed: seed, style: style, isDark: isDark)) as Data?
    }

    /// The off-main hop every procedural entity takes to render its artwork.
    static func proceduralArtwork(
        seed: String,
        style: CategoryArtworkStyle,
        isDark: Bool,
        label: String? = nil
    ) async -> Data? {
        final class Holder: @unchecked Sendable {
            var operation: CategoryArtworkOperation?
        }
        let holder = Holder()

        return await withTaskCancellationHandler {
            await withCheckedContinuation { continuation in
                let operation = CategoryArtworkOperation(continuation: continuation) { isCancelled in
                    cachedCategoryArtwork(
                        seed: seed,
                        style: style,
                        isDark: isDark,
                        label: label,
                        isCancelled: isCancelled
                    )
                }
                holder.operation = operation
                generationQueue.addOperation(operation)
            }
        } onCancel: {
            holder.operation?.cancel()
        }
    }

    static func cachedCategoryArtwork(
        seed: String,
        style: CategoryArtworkStyle,
        isDark: Bool,
        label: String? = nil,
        isCancelled: () -> Bool = { false }
    ) -> Data? {
        let cacheKey = artworkCacheKey(seed: seed, style: style, isDark: isDark)
        if let cached = generatedArtworkCache.object(forKey: cacheKey) {
            return cached as Data
        }

        guard !isCancelled() else { return nil }
        let generated = generateCategoryArtwork(
            seed: seed,
            style: style,
            isDark: isDark,
            label: label,
            isCancelled: isCancelled
        )
        if let generated {
            generatedArtworkCache.setObject(generated as NSData, forKey: cacheKey, cost: generated.count)
        }
        return generated
    }

    // MARK: - Procedural Artwork

    /// Mix two integers into a new pseudo-random value (xorshift-style)
    fileprivate static func mix(_ a: Int, _ b: Int) -> Int {
        var x = a &+ b &* 2654435761
        x ^= (x >> 16)
        x &*= 0x45d9f3b
        x ^= (x >> 16)
        return x & Int.max
    }

    /// Deterministic: the same seed and style always produce the same image.
    static func generateCategoryArtwork(
        seed: String,
        style: CategoryArtworkStyle,
        isDark: Bool,
        label: String? = nil,
        isCancelled: () -> Bool = { false }
    ) -> Data? {
        guard !isCancelled() else { return nil }
        // Layout stays in the original 240-unit space (same look as before), but the bitmap
        // is 640 px and the context is scaled, so shapes and the year/decade label are drawn
        // as vectors at full Retina resolution: razor-sharp on 160 pt tiles (320 px) and on
        // the 120 pt detail header, never a 240 px image upscaled.
        let size = 240
        let pixelSize = 640
        let hash = seed.deterministicHash
        let colorSpace = CGColorSpaceCreateDeviceRGB()

        guard let ctx = CGContext(
            data: nil,
            width: pixelSize,
            height: pixelSize,
            bitsPerComponent: 8,
            bytesPerRow: 0,
            space: colorSpace,
            bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue
        ) else { return nil }
        ctx.scaleBy(x: CGFloat(pixelSize) / CGFloat(size), y: CGFloat(pixelSize) / CGFloat(size))
        ctx.interpolationQuality = .high
        ctx.setShouldAntialias(true)

        let hColor = mix(hash, 1)
        let hLayout = mix(hash, 2)
        let hAngle = mix(hash, 3)

        let palette = style.palette(hue: hColor, isDark: isDark, label: label)

        let angle = CGFloat(hAngle % 628) / 100.0  // 0 to ~2π
        let endX = CGFloat(size) * (0.5 + 0.5 * cos(angle))
        let endY = CGFloat(size) * (0.5 + 0.5 * sin(angle))

        guard let gradient = CGGradient(
            colorsSpace: colorSpace,
            colors: [palette.start.cgColor, palette.end.cgColor] as CFArray,
            locations: [0, 1]
        ) else { return nil }

        ctx.drawLinearGradient(
            gradient,
            start: CGPoint(x: CGFloat(size) - endX, y: CGFloat(size) - endY),
            end: CGPoint(x: endX, y: endY),
            options: [.drawsBeforeStartLocation, .drawsAfterEndLocation]
        )

        guard !isCancelled() else { return nil }
        drawGeometry(in: ctx, size: size, style: style, palette: palette, layoutHash: hLayout)

        guard !isCancelled() else { return nil }
        if style.drawsLabel, let label, !label.isEmpty {
            drawCornerLabel(label, in: ctx, size: size, color: palette.label)
        }

        guard !isCancelled() else { return nil }
        guard let cgImage = ctx.makeImage() else { return nil }
        return encodeJPEG(cgImage, quality: 0.92)
    }

    /// Background figure under the label; each style draws a different one.
    private static func drawGeometry(
        in ctx: CGContext,
        size: Int,
        style: CategoryArtworkStyle,
        palette: CategoryArtworkPalette,
        layoutHash: Int
    ) {
        let side = CGFloat(size)

        switch style {
        case .genre:
            // Scattered organic shapes, the look Petrichor has shipped since 1.6.
            for index in 0..<(3 + layoutHash % 3) {
                let shapeHash = mix(layoutHash, index &* 31)
                let x = CGFloat(shapeHash % (size + 80)) - 40
                let y = CGFloat(mix(shapeHash, 7) % (size + 80)) - 40
                let diameter = CGFloat(100 + mix(shapeHash, 13) % 120)
                ctx.setFillColor(
                    (index.isMultiple(of: 2) ? palette.accent : palette.start)
                        .withAlphaComponent(palette.accentAlpha + CGFloat(mix(shapeHash, 19) % 15) / 100)
                        .cgColor
                )

                switch mix(shapeHash, 37) % 3 {
                case 0:
                    ctx.fillEllipse(in: CGRect(x: x - diameter / 2, y: y - diameter / 2, width: diameter, height: diameter))
                case 1:
                    ctx.addPath(CGPath(
                        roundedRect: CGRect(x: x - diameter / 2, y: y - diameter / 2, width: diameter, height: diameter * 0.75),
                        cornerWidth: 16,
                        cornerHeight: 16,
                        transform: nil
                    ))
                    ctx.fillPath()
                default:
                    ctx.saveGState()
                    ctx.translateBy(x: x, y: y)
                    ctx.rotate(by: .pi / 4)
                    let radius = diameter * 0.4
                    ctx.fill(CGRect(x: -radius, y: -radius, width: radius * 2, height: radius * 2))
                    ctx.restoreGState()
                }
            }

        case .year:
            // Vertical bars, reading as measured rather than organic.
            let barCount = 11
            let barWidth = side / CGFloat(barCount * 2 - 1)
            ctx.setFillColor(palette.accent.withAlphaComponent(palette.accentAlpha).cgColor)
            for index in 0..<barCount {
                let height = side * (0.25 + CGFloat(mix(layoutHash, index &* 17) % 60) / 100)
                ctx.fill(CGRect(x: CGFloat(index * 2) * barWidth, y: 0, width: barWidth, height: height))
            }

        case .decade:
            let corner = mix(layoutHash, 5) % 4
            let origin = CGPoint(
                x: corner == 1 || corner == 2 ? side : 0,
                y: corner >= 2 ? side : 0
            )
            ctx.setFillColor(palette.accent.withAlphaComponent(palette.accentAlpha).cgColor)
            let rayCount = 9
            for index in stride(from: 0, to: rayCount, by: 2) {
                let start = (.pi / 2) * CGFloat(index) / CGFloat(rayCount) + CGFloat(corner) * (.pi / 2)
                let end = (.pi / 2) * CGFloat(index + 1) / CGFloat(rayCount) + CGFloat(corner) * (.pi / 2)
                let reach = side * 1.6
                ctx.beginPath()
                ctx.move(to: origin)
                ctx.addLine(to: CGPoint(x: origin.x + cos(start) * reach, y: origin.y + sin(start) * reach))
                ctx.addLine(to: CGPoint(x: origin.x + cos(end) * reach, y: origin.y + sin(end) * reach))
                ctx.closePath()
                ctx.fillPath()
            }

        case .folder:
            // Stacked sheets, echoing the folder metaphor.
            ctx.setFillColor(palette.accent.withAlphaComponent(palette.accentAlpha).cgColor)
            for index in 0..<3 {
                let inset = side * (0.12 + CGFloat(index) * 0.09)
                let offset = side * 0.05 * CGFloat(index)
                ctx.addPath(CGPath(
                    roundedRect: CGRect(x: inset + offset, y: inset - offset, width: side - inset * 2, height: side - inset * 2),
                    cornerWidth: 18,
                    cornerHeight: 18,
                    transform: nil
                ))
                ctx.fillPath()
            }
        }
    }

    /// Core Text, not `NSString.draw`: no `NSGraphicsContext` here, so that would draw nothing.
    private static func drawCornerLabel(_ text: String, in ctx: CGContext, size: Int, color: NSColor) {
        let side = CGFloat(size)
        let inset = side * 0.045
        let available = side - inset * 2

        // Optical bounds, not typographic: ascent overshoots digits and unbalances the top margin.
        func line(at fontSize: CGFloat) -> (line: CTLine, ink: CGRect) {
            let attributed = NSAttributedString(string: text, attributes: [
                .font: NSFont.systemFont(ofSize: fontSize, weight: .bold),
                .foregroundColor: color
            ])
            let line = CTLineCreateWithAttributedString(attributed)
            return (line, CTLineGetBoundsWithOptions(line, .useOpticalBounds))
        }

        var measured = line(at: side * 0.25)

        // Shrink to fit rather than truncate; below the floor it's unreadable, so drop it.
        if measured.ink.width > available {
            let fitted = side * 0.25 * (available / measured.ink.width)
            guard fitted >= side * 0.08 else { return }
            measured = line(at: fitted)
        }

        ctx.saveGState()
        ctx.textMatrix = .identity
        // `maxX`/`maxY`: the ink rect is relative to the text origin.
        ctx.textPosition = CGPoint(
            x: side - inset - measured.ink.maxX,
            y: side - inset - measured.ink.maxY
        )
        CTLineDraw(measured.line, ctx)
        ctx.restoreGState()
    }
}
