import CryptoKit
import Foundation
import GRDB

/// Persistent on-disk cache of artist photos, keyed by normalized artist name.
/// Lives beside the database in Application Support so rescans and association
/// rebuilds can restore `artists.artwork_data` instead of leaving it NULL.
enum ArtistArtworkStore {
    private static let folderName = "ArtistArtwork"
    private static let ioQueue = DispatchQueue(label: "org.Petrichor.artistArtwork", qos: .utility)

    private static var directory: URL? {
        let bundleID = Bundle.main.bundleIdentifier ?? About.bundleIdentifier
        let appSupport = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
        guard let appSupport else { return nil }
        let url = appSupport.appendingPathComponent(bundleID, isDirectory: true)
            .appendingPathComponent(folderName, isDirectory: true)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    /// Writes a photo to disk. Safe to call from any queue.
    static func save(data: Data, artistName: String) {
        guard !data.isEmpty else { return }
        let normalized = ArtistParser.normalizeArtistName(artistName)
        guard !normalized.isEmpty, let directory else { return }
        let url = fileURL(in: directory, normalizedName: normalized, data: data)
        ioQueue.async {
            do {
                try data.write(to: url, options: .atomic)
            } catch {
                Logger.error("Failed to persist artist artwork for '\(artistName)': \(error)")
            }
        }
    }

    /// Reads a previously saved photo, if any.
    static func load(artistName: String) -> Data? {
        let normalized = ArtistParser.normalizeArtistName(artistName)
        guard !normalized.isEmpty, let directory else { return nil }
        let base = fileBase(for: normalized)
        for ext in ["heic", "jpg", "jpeg", "png"] {
            let url = directory.appendingPathComponent("\(base).\(ext)")
            if let data = try? Data(contentsOf: url), !data.isEmpty {
                return data
            }
        }
        return nil
    }

    /// Export every stored DB photo to disk, then fill any NULL `artwork_data` from disk.
    static func synchronize(with dbQueue: DatabaseQueue) {
        do {
            let exported = try exportAll(from: dbQueue)
            let restored = try restoreMissing(in: dbQueue)
            if exported > 0 || restored > 0 {
                Logger.info("Artist artwork store: exported \(exported), restored \(restored)")
            }
        } catch {
            Logger.error("Artist artwork store sync failed: \(error)")
        }
    }

    @discardableResult
    static func exportAll(from dbQueue: DatabaseQueue) throws -> Int {
        let rows: [(name: String, data: Data)] = try dbQueue.read { db in
            try Row.fetchAll(
                db,
                sql: "SELECT name, artwork_data FROM artists WHERE artwork_data IS NOT NULL AND length(artwork_data) > 0"
            ).compactMap { row in
                guard let name: String = row["name"], let data: Data = row["artwork_data"] else { return nil }
                return (name, data)
            }
        }
        guard let directory else { return 0 }
        var count = 0
        for row in rows {
            let normalized = ArtistParser.normalizeArtistName(row.name)
            guard !normalized.isEmpty else { continue }
            let url = fileURL(in: directory, normalizedName: normalized, data: row.data)
            if !FileManager.default.fileExists(atPath: url.path) {
                try row.data.write(to: url, options: .atomic)
            }
            count += 1
        }
        return count
    }

    @discardableResult
    static func restoreMissing(in dbQueue: DatabaseQueue) throws -> Int {
        let missing: [(id: Int64, name: String)] = try dbQueue.read { db in
            try Row.fetchAll(
                db,
                sql: "SELECT id, name FROM artists WHERE artwork_data IS NULL OR length(artwork_data) = 0"
            ).compactMap { row in
                guard let id: Int64 = row["id"], let name: String = row["name"] else { return nil }
                return (id, name)
            }
        }

        var restored = 0
        for artist in missing {
            guard let data = load(artistName: artist.name) else { continue }
            try dbQueue.write { db in
                try db.execute(
                    sql: """
                        UPDATE artists
                        SET artwork_data = ?, image_source = COALESCE(image_source, 'cache'), updated_at = ?
                        WHERE id = ? AND (artwork_data IS NULL OR length(artwork_data) = 0)
                        """,
                    arguments: [data, Date(), artist.id]
                )
            }
            restored += 1
        }
        return restored
    }

    // MARK: - Paths

    private static func fileBase(for normalizedName: String) -> String {
        let digest = SHA256.hash(data: Data(normalizedName.utf8))
        return digest.map { String(format: "%02x", $0) }.joined()
    }

    private static func fileURL(in directory: URL, normalizedName: String, data: Data) -> URL {
        directory.appendingPathComponent("\(fileBase(for: normalizedName)).\(fileExtension(for: data))")
    }

    private static func fileExtension(for data: Data) -> String {
        if data.count >= 12 {
            let header = data.prefix(16)
            if header.contains(where: { _ in true }),
               header.range(of: Data("heic".utf8)) != nil || header.range(of: Data("heif".utf8)) != nil {
                return "heic"
            }
        }
        if data.starts(with: [0xFF, 0xD8]) { return "jpg" }
        if data.starts(with: [0x89, 0x50, 0x4E, 0x47]) { return "png" }
        return "heic"
    }
}
