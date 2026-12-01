import AppKit
import Foundation
import ImageIO

// MARK: - Genre identity (UI only)

/// Per-genre emoji and SF Symbol, mirroring Gianca's YouTube Music playlists.
/// Display only: genre tags in the audio files and `videoteca.db` are never changed.
enum GenreStyle {
    private struct Style {
        let emoji: String
        let symbol: String
    }

    /// Every symbol verified with `NSImage(systemSymbolName:)` on macOS 26.
    private static let styles: [String: Style] = [
        "alternativa": Style(emoji: "🎴", symbol: "rectangle.portrait.on.rectangle.portrait.angled.fill"),
        "alternative": Style(emoji: "🎴", symbol: "rectangle.portrait.on.rectangle.portrait.angled.fill"),
        "ambient": Style(emoji: "🪷", symbol: "camera.macro"),
        "beats": Style(emoji: "🎧", symbol: "headphones"),
        "del baul": Style(emoji: "🚪", symbol: "door.left.hand.open"),
        "electro": Style(emoji: "⚡", symbol: "bolt.fill"),
        "hip-hop": Style(emoji: "🧯", symbol: "fire.extinguisher.fill"),
        "indie": Style(emoji: "🌕", symbol: "moonphase.full.moon"),
        "latino": Style(emoji: "🏞", symbol: "mountain.2.fill"),
        "lo-fi": Style(emoji: "🌙", symbol: "moon.fill"),
        "lofi": Style(emoji: "🌙", symbol: "moon.fill"),
        "new wave": Style(emoji: "📼", symbol: "recordingtape"),
        "rap": Style(emoji: "🎤", symbol: "mic.fill"),
        "reggae": Style(emoji: "🌴", symbol: "tree.fill"),
        "rock": Style(emoji: "🎸", symbol: "guitars.fill"),
        "spinettiano": Style(emoji: "🌞", symbol: "sun.max.fill"),
        "urbano": Style(emoji: "🌃", symbol: "building.2.fill")
    ]

    static func key(_ name: String) -> String {
        name.folding(options: [.diacriticInsensitive, .caseInsensitive], locale: Locale(identifier: "es_CL"))
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    static func symbol(for name: String) -> String? { styles[key(name)]?.symbol }
    static func emoji(for name: String) -> String? { styles[key(name)]?.emoji }

    /// "🎸 Rock", like the playlist title. Unknown genres come back unchanged.
    static func decoratedName(_ name: String) -> String {
        guard let emoji = emoji(for: name) else { return name }
        return "\(emoji) \(name)"
    }
}

// MARK: - HD genre covers

/// The 15 original 2048×2048 playlist covers (from Drive, in
/// `~/Library/Application Support/Videoteca/GenreArtwork/` with a `manifest.json`).
///
/// Never decoded at full size per card: each cover is downsampled once into Retina 2x
/// JPEG tiles in `~/Library/Caches/cl.gianca.videoteca/GenreTiles/`, and the small tiles'
/// bytes are kept in memory so Géneros, Destacados and the detail header paint the real
/// cover on frame 1.
final class GenreArtworkStore: @unchecked Sendable {
    static let shared = GenreArtworkStore()

    /// 640 px: crisp for grid tiles, carousel tiles and the 120 pt detail header at 2x.
    static let tilePixelSize = 640

    private let lock = NSLock()
    private let loadLock = NSLock()
    private var tiles: [String: Data] = [:]
    private var fingerprints: [String: String] = [:]
    private var sources: [String: URL] = [:]
    private var didLoad = false

    private static let sourceDirectory = AppInfo.dataDirectory.appendingPathComponent("GenreArtwork", isDirectory: true)

    private static let tileDirectory: URL? = {
        let base = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first
        let dir = base?.appendingPathComponent((Bundle.main.bundleIdentifier ?? "cl.gianca.videoteca") + "/GenreTiles", isDirectory: true)
        if let dir { try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true) }
        return dir
    }()

    /// Reads the manifest and makes (or reuses) every tile. Call off the main thread at
    /// launch; ~1.5 MB resident afterwards.
    func preload() {
        // Held for the whole load: a second caller (the Descubrir bootstrap) waits for the
        // background launch preload instead of seeing an empty store.
        loadLock.lock()
        defer { loadLock.unlock() }
        lock.lock()
        let alreadyLoaded = didLoad
        lock.unlock()
        if alreadyLoaded { return }

        let started = Date()
        let manifestURL = Self.sourceDirectory.appendingPathComponent("manifest.json")
        var map: [String: URL] = [:]
        var hashes: [String: String] = [:]
        if let data = try? Data(contentsOf: manifestURL),
           let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let items = json["items"] as? [String: [String: Any]] {
            for (genre, item) in items {
                guard let filename = item["filename"] as? String else { continue }
                if let valid = item["valid"] as? Bool, !valid { continue }
                let url = Self.sourceDirectory.appendingPathComponent(filename)
                guard FileManager.default.fileExists(atPath: url.path) else { continue }
                map[GenreStyle.key(genre)] = url
                hashes[GenreStyle.key(genre)] = (item["sha256"] as? String).map { String($0.prefix(16)) }
            }
        }

        var loaded: [String: Data] = [:]
        var prints: [String: String] = [:]
        for (key, url) in map {
            let fingerprint = hashes[key] ?? Self.fileFingerprint(url)
            if let tile = Self.tile(for: url, fingerprint: fingerprint, pixelSize: Self.tilePixelSize) {
                loaded[key] = tile
                prints[key] = fingerprint
            }
        }

        lock.lock()
        sources = map
        tiles = loaded
        fingerprints = prints
        didLoad = true
        lock.unlock()
        Logger.info("GenreArtworkStore: \(loaded.count) HD genre covers ready in \(String(format: "%.2f", Date().timeIntervalSince(started)))s")
    }

    /// Memory only (safe in a view body); nil until `preload()` ran or for unknown genres.
    func tileData(for genre: String) -> Data? {
        lock.lock()
        defer { lock.unlock() }
        return tiles[GenreStyle.key(genre)]
    }

    /// Changes when the cover file changes, so stale rendered tiles are never reused.
    func fingerprint(for genre: String) -> String? {
        lock.lock()
        defer { lock.unlock() }
        return fingerprints[GenreStyle.key(genre)]
    }

    /// Whether an HD cover is loaded for the genre.
    func hasCover(for genre: String) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return tiles[GenreStyle.key(genre)] != nil
    }

    // MARK: Tiles

    private static func fileFingerprint(_ url: URL) -> String {
        let attrs = try? FileManager.default.attributesOfItem(atPath: url.path)
        let size = (attrs?[.size] as? NSNumber)?.intValue ?? 0
        let mtime = Int((attrs?[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0)
        return "\(size)-\(mtime)"
    }

    private static func tile(for source: URL, fingerprint: String, pixelSize: Int) -> Data? {
        let name = "\(source.deletingPathExtension().lastPathComponent)-\(fingerprint)-\(pixelSize).jpg"
        let tileURL = tileDirectory?.appendingPathComponent(name)
        if let tileURL, let cached = try? Data(contentsOf: tileURL), !cached.isEmpty {
            return cached
        }

        // Downsampled straight from the JPEG (no full 2048² decode in memory).
        guard let src = CGImageSourceCreateWithURL(source as CFURL, nil) else { return nil }
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
            kCGImageSourceThumbnailMaxPixelSize: pixelSize
        ]
        guard let cgImage = CGImageSourceCreateThumbnailAtIndex(src, 0, options as CFDictionary) else { return nil }

        let output = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(output, "public.jpeg" as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(dest, cgImage, [kCGImageDestinationLossyCompressionQuality: 0.92] as CFDictionary)
        guard CGImageDestinationFinalize(dest) else { return nil }
        let data = output as Data

        if let tileURL {
            // Drop tiles of an older version of this cover.
            if let dir = tileDirectory,
               let old = try? FileManager.default.contentsOfDirectory(atPath: dir.path) {
                let prefix = source.deletingPathExtension().lastPathComponent + "-"
                for file in old where file.hasPrefix(prefix) && file.hasSuffix("-\(pixelSize).jpg") && file != name {
                    try? FileManager.default.removeItem(at: dir.appendingPathComponent(file))
                }
            }
            try? data.write(to: tileURL, options: .atomic)
        }
        return data
    }
}
