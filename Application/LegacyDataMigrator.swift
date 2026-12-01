import Foundation

/// One-time, copy-only move from the pre-Videoteca identity (`org.Petrichor`,
/// `Application Support/org.Petrichor/petrichor.db`) to `cl.gianca.videoteca`,
/// `Application Support/Videoteca/videoteca.db`.
///
/// Nothing old is deleted: the legacy folder and preferences stay as a safety net.
/// Each step runs only when its destination is still empty, so it never overwrites
/// newer Videoteca data.
enum LegacyDataMigrator {
    static func runIfNeeded() {
        let legacyID = AppInfo.isProductionBuild
            ? About.legacyBundleIdentifier
            : About.legacyBundleIdentifier + ".debug"
        migratePreferences(from: legacyID)
        migrateData(from: legacyID)
    }

    private static func migratePreferences(from legacyID: String) {
        let defaults = UserDefaults.standard
        let currentID = AppInfo.bundleIdentifier
        let current = defaults.persistentDomain(forName: currentID) ?? [:]
        if current.isEmpty, let legacy = defaults.persistentDomain(forName: legacyID), !legacy.isEmpty {
            defaults.setPersistentDomain(legacy, forName: currentID)
            NSLog("Videoteca: copied %d preferences from %@", legacy.count, legacyID)
        }
        if defaults.object(forKey: "VideotecaMiniPlayerWindow") == nil,
           let frame = defaults.string(forKey: "PetrichorMiniPlayerWindow") {
            defaults.set(frame, forKey: "VideotecaMiniPlayerWindow")
        }
    }

    private static func migrateData(from legacyID: String) {
        let fm = FileManager.default
        guard let support = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask).first else { return }
        let legacyDir = support.appendingPathComponent(legacyID, isDirectory: true)
        guard fm.fileExists(atPath: legacyDir.path) else { return }
        let newDir = AppInfo.dataDirectory

        let legacyDB = AppInfo.isProductionBuild ? "petrichor.db" : "petrichor-debug.db"
        let newDB = newDir.appendingPathComponent(AppInfo.databaseFilename)
        if !fm.fileExists(atPath: newDB.path),
           fm.fileExists(atPath: legacyDir.appendingPathComponent(legacyDB).path) {
            // Copy the WAL/SHM siblings too so uncheckpointed writes come along.
            for suffix in ["", "-wal", "-shm"] {
                let source = legacyDir.appendingPathComponent(legacyDB + suffix)
                guard fm.fileExists(atPath: source.path) else { continue }
                let target = newDir.appendingPathComponent(AppInfo.databaseFilename + suffix)
                do {
                    try fm.copyItem(at: source, to: target)
                } catch {
                    NSLog("Videoteca: failed to copy %@: %@", source.path, error.localizedDescription)
                    // Never leave a half-copied database behind.
                    for cleanup in ["", "-wal", "-shm"] {
                        try? fm.removeItem(at: newDir.appendingPathComponent(AppInfo.databaseFilename + cleanup))
                    }
                    return
                }
            }
            NSLog("Videoteca: copied library database from %@", legacyDir.path)
        }

        for name in ["ArtistArtwork", "playback-session.plist"] {
            let source = legacyDir.appendingPathComponent(name)
            let target = newDir.appendingPathComponent(name)
            guard fm.fileExists(atPath: source.path), !fm.fileExists(atPath: target.path) else { continue }
            try? fm.copyItem(at: source, to: target)
        }
    }
}
