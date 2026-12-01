import AppKit

/// Last Discover screen as rendered, kept on disk so a cold launch paints Destacados,
/// Escuchado recientemente and Lo más querido on the very first frame instead of gray
/// skeletons. The live load replaces it a moment later with identical (or fresher) rows.
struct DiscoverScreenSnapshot: Codable {
    struct Row: Codable {
        let ref: DiscoverEntityRef
        let trackCount: Int
        let artworkData: Data?
        let year: String?
        let artistName: String?
    }

    var featured: [Row]?
    var loved: [Row]?
    var recent: [Row]?
    var lovedUnlocked: Bool = false
    var recentUnlocked: Bool = false
}

extension DiscoverScreenSnapshot.Row {
    init(_ row: DiscoverEntityRow) {
        self.init(ref: row.ref, trackCount: row.trackCount, artworkData: row.artworkData,
                  year: row.year, artistName: row.artistName)
    }

    var entityRow: DiscoverEntityRow {
        DiscoverEntityRow(ref: ref, trackCount: trackCount, artworkData: artworkData,
                          year: year, artistName: artistName)
    }
}

extension LibraryManager {
    static let discoverSnapshotURL: URL? = {
        let base = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first
        guard let dir = base?.appendingPathComponent(Bundle.main.bundleIdentifier ?? "cl.gianca.videoteca", isDirectory: true) else { return nil }
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appendingPathComponent("discover_snapshot.plist")
    }()

    private static let discoverSnapshotQueue = DispatchQueue(label: "cl.gianca.videoteca.discover-snapshot", qos: .utility)

    /// Synchronous on purpose: runs before the first frame.
    @MainActor
    func restoreDiscoverSnapshot() {
        guard let url = Self.discoverSnapshotURL,
              let data = try? Data(contentsOf: url),
              let snapshot = try? PropertyListDecoder().decode(DiscoverScreenSnapshot.self, from: data)
        else { return }
        if featuredSection.isLoading, let rows = snapshot.featured, !rows.isEmpty {
            featuredSection = .loaded(makeDiscoverEntities(from: rows.map(\.entityRow)))
        }
        if mostLovedSection.isLoading, let rows = snapshot.loved, !rows.isEmpty {
            mostLovedSection = .loaded(makeDiscoverEntities(from: rows.map(\.entityRow)))
            isDiscoverMostLovedUnlocked = isDiscoverMostLovedUnlocked || snapshot.lovedUnlocked
        }
        if recentlyPlayedSection.isLoading, let rows = snapshot.recent, !rows.isEmpty {
            recentlyPlayedSection = .loaded(makeDiscoverEntities(from: rows.map(\.entityRow)))
            isDiscoverRecentlyPlayedUnlocked = isDiscoverRecentlyPlayedUnlocked || snapshot.recentUnlocked
        }
        // Covers for the restored tiles: read their rendered tiles into memory now.
        let entities = featuredSection.entities + recentlyPlayedSection.entities + mostLovedSection.entities
        let isDark = NSApp?.effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        for entity in entities { _ = EntityArtworkCache.shared.getCachedImage(for: entity, isDark: isDark) }
    }

    /// `nil` keeps what the file already holds for that row.
    func persistDiscoverSnapshot(
        featured: [DiscoverEntityRow]? = nil,
        loved: [DiscoverEntityRow]? = nil,
        recent: [DiscoverEntityRow]? = nil,
        lovedUnlocked: Bool? = nil,
        recentUnlocked: Bool? = nil
    ) {
        guard let url = Self.discoverSnapshotURL else { return }
        let featured = featured?.map(DiscoverScreenSnapshot.Row.init)
        let loved = loved?.map(DiscoverScreenSnapshot.Row.init)
        let recent = recent?.map(DiscoverScreenSnapshot.Row.init)
        Self.discoverSnapshotQueue.async {
            var snapshot = (try? Data(contentsOf: url)).flatMap {
                try? PropertyListDecoder().decode(DiscoverScreenSnapshot.self, from: $0)
            } ?? DiscoverScreenSnapshot()
            if let featured { snapshot.featured = featured }
            if let loved { snapshot.loved = loved }
            if let recent { snapshot.recent = recent }
            if let lovedUnlocked { snapshot.lovedUnlocked = lovedUnlocked }
            if let recentUnlocked { snapshot.recentUnlocked = recentUnlocked }
            let encoder = PropertyListEncoder()
            encoder.outputFormat = .binary
            if let data = try? encoder.encode(snapshot) { try? data.write(to: url, options: .atomic) }
        }
    }

    func clearDiscoverSnapshot() {
        guard let url = Self.discoverSnapshotURL else { return }
        Self.discoverSnapshotQueue.async { try? FileManager.default.removeItem(at: url) }
    }
}
