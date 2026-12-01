import Foundation
import GRDB

/// On-demand cover blobs for albums and artists.
///
/// Library-wide queries used to `SELECT artwork_data` for every album and artist, which
/// kept ~550 MB of JPEG/HEIC blobs resident (album covers twice: once on the tracks and
/// once on the album entities). Queries now select only `length(artwork_data)` and the
/// blob is read here, by id, only when a thumbnail isn't already on disk or in memory.
///
/// Uses its own read-only connection, so a read never waits behind a library write on
/// the main `DatabaseQueue` and can never re-enter it from inside a transaction.
final class LazyArtworkStore: @unchecked Sendable {
    static let shared = LazyArtworkStore()

    private let blobCache: NSCache<NSString, NSData> = {
        let cache = NSCache<NSString, NSData>()
        // Small on purpose: only the handful of covers being decoded or shown full size.
        cache.totalCostLimit = 24 * 1024 * 1024
        cache.countLimit = 160
        return cache
    }()

    private let lock = NSLock()
    private var reader: DatabaseQueue?
    private var didTryOpen = false
    private var observer: NSObjectProtocol?

    init() {
        // Covers can be replaced by an edit or a rescan; never serve a stale blob after that.
        observer = NotificationCenter.default.addObserver(
            forName: .libraryDataDidChange, object: nil, queue: nil
        ) { [weak self] _ in
            self?.blobCache.removeAllObjects()
        }
    }

    private func connection() -> DatabaseQueue? {
        lock.lock()
        defer { lock.unlock() }
        if let reader { return reader }
        guard !didTryOpen else { return nil }
        didTryOpen = true
        let path = AppInfo.dataDirectory.appendingPathComponent(AppInfo.databaseFilename).path
        var config = Configuration()
        config.readonly = true
        config.label = "cl.gianca.videoteca.lazy-artwork"
        config.busyMode = .timeout(5)
        do {
            reader = try DatabaseQueue(path: path, configuration: config)
        } catch {
            Logger.error("LazyArtworkStore: could not open read-only connection: \(error)")
        }
        return reader
    }

    /// Cheap content identity: id plus blob size, read without loading the blob.
    static func albumFingerprint(albumId: Int64, bytes: Int) -> String { "alb\(albumId)-\(bytes)" }
    static func artistFingerprint(artistId: Int64, bytes: Int) -> String { "art\(artistId)-\(bytes)" }

    func albumArtwork(albumId: Int64) -> Data? {
        blob(key: "alb-\(albumId)", sql: "SELECT artwork_data FROM albums WHERE id = ?", id: albumId)
    }

    func artistArtwork(artistId: Int64) -> Data? {
        blob(key: "art-\(artistId)", sql: "SELECT artwork_data FROM artists WHERE id = ?", id: artistId)
    }

    /// Drops a cached blob after its cover was replaced, so the next read sees the new one.
    func invalidateAlbum(_ albumId: Int64) { blobCache.removeObject(forKey: "alb-\(albumId)" as NSString) }
    func invalidateArtist(_ artistId: Int64) { blobCache.removeObject(forKey: "art-\(artistId)" as NSString) }

    private func blob(key: String, sql: String, id: Int64) -> Data? {
        let cacheKey = key as NSString
        if let hit = blobCache.object(forKey: cacheKey) { return hit as Data }
        guard let reader = connection() else { return nil }
        let data: Data? = try? reader.read { db in
            try Data.fetchOne(db, sql: sql, arguments: [id])
        }
        if let data, !data.isEmpty {
            blobCache.setObject(data as NSData, forKey: cacheKey, cost: data.count)
            return data
        }
        return nil
    }
}
