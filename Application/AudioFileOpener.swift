import AppKit
import Foundation
import GRDB

/// Plays audio files opened from Finder (double-click, "Open With", `open -a`).
///
/// Matches each file to its library track by path so the player shows the real title,
/// artwork and ⭐; files outside the library still play directly. `.m3u`/`.m3u8` files are
/// imported as playlists. Opens that arrive during a cold launch are queued until the
/// app has finished starting.
@MainActor
enum AudioFileOpener {
    private static var pending: [URL] = []
    private static var retryScheduled = false
    private static let playlistExtensions: Set<String> = ["m3u", "m3u8"]

    static func open(_ urls: [URL]) {
        let files = urls.filter(\.isFileURL)
        guard !files.isEmpty else { return }
        guard let coordinator = AppCoordinator.shared else {
            pending.append(contentsOf: files)
            scheduleRetry()
            return
        }
        handle(files, coordinator: coordinator)
    }

    private static func scheduleRetry() {
        guard !retryScheduled else { return }
        retryScheduled = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) {
            retryScheduled = false
            let queued = pending
            pending = []
            open(queued)
        }
    }

    private static func handle(_ files: [URL], coordinator: AppCoordinator) {
        let playlists = files.filter { playlistExtensions.contains($0.pathExtension.lowercased()) }
        let audio = files.filter { !playlistExtensions.contains($0.pathExtension.lowercased()) }

        if !playlists.isEmpty {
            Task { _ = await coordinator.playlistManager.importPlaylists(from: playlists) }
        }

        let tracks = audio.compactMap { resolveTrack(for: $0, library: coordinator.libraryManager) }
        guard let first = tracks.first else { return }

        coordinator.playlistManager.playTrack(first, fromTracks: tracks)
        NSApp.activate(ignoringOtherApps: true)
        WindowManager.shared.mainWindow?.makeKeyAndOrderFront(nil)
        Logger.info("Opened \(tracks.count) audio file(s) from Finder")
    }

    private static func resolveTrack(for url: URL, library: LibraryManager) -> Track? {
        let path = url.standardizedFileURL.resolvingSymlinksInPath().path
        guard FileManager.default.fileExists(atPath: path) else {
            Logger.warning("Can't open missing audio file: \(path)")
            return nil
        }
        // Swift string equality is Unicode-canonical, so NFC/NFD paths (accents, emoji
        // folder names) still match the in-memory library.
        if let match = library.tracks.first(where: { $0.url.path == path }) {
            return match
        }
        if let match = library.databaseManager.libraryTrack(atPath: path) {
            return match
        }
        return Track(url: URL(fileURLWithPath: path))
    }
}

extension DatabaseManager {
    /// The library row for a file path (with artwork), trying NFC and NFD spellings.
    func libraryTrack(atPath path: String) -> Track? {
        let variants = Array(Set([
            path,
            path.precomposedStringWithCanonicalMapping,
            path.decomposedStringWithCanonicalMapping
        ]))
        do {
            let id: Int64? = try dbQueue.read { db in
                try Track.filter(variants.contains(Track.Columns.path)).fetchOne(db)?.trackId
            }
            guard let id else { return nil }
            return getTracksWithArtwork(byIds: [id]).first
        } catch {
            Logger.error("Failed to look up track at \(path): \(error)")
            return nil
        }
    }
}
