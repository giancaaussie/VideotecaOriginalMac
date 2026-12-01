import AppKit
import Foundation

extension Notification.Name {
    static let moveTracksToTrash = Notification.Name("MoveTracksToTrash")
}

extension LibraryManager {
    private static var neoSupportURL: URL {
        FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/NeoMusica", isDirectory: true)
    }

    static var borradasMacURL: URL {
        neoSupportURL.appendingPathComponent("borradas_mac.json")
    }

    static var refreshFlagURL: URL {
        neoSupportURL.appendingPathComponent("videoteca_refresh.flag")
    }

    /// Prevents ⌘⌫, the Tema menu, and the context menu from stacking two alerts.
    @MainActor
    private static var isPresentingTrashAlert = false

    /// Shows a native confirmation and, if accepted, moves the real files to Trash,
    /// removes them from the library, and records them for Videoteca Downloader.
    @MainActor
    func confirmAndTrashTracks(_ tracks: [Track]) {
        let unique = Self.uniqueTracks(tracks)
        guard !unique.isEmpty else { return }
        guard !Self.isPresentingTrashAlert else { return }
        Self.isPresentingTrashAlert = true

        let alert = NSAlert()
        if unique.count == 1, let track = unique.first {
            alert.messageText = "¿Mover «\(track.title)» a la Papelera?"
            alert.informativeText = "El archivo real se mueve a la Papelera del Mac (lo puedes recuperar desde ahí) y desaparece de tu biblioteca."
        } else {
            alert.messageText = "¿Mover \(unique.count) temas a la Papelera?"
            alert.informativeText = "Los archivos reales se mueven a la Papelera del Mac (los puedes recuperar desde ahí) y desaparecen de tu biblioteca."
        }
        alert.alertStyle = .warning
        let trashButton = alert.addButton(withTitle: "Mover a la Papelera")
        if #available(macOS 11.0, *) {
            trashButton.hasDestructiveAction = true
        }
        alert.addButton(withTitle: "Cancelar")

        let finish: (NSApplication.ModalResponse) -> Void = { response in
            Task { @MainActor in
                Self.isPresentingTrashAlert = false
                guard response == .alertFirstButtonReturn else { return }
                await self.trashConfirmedTracks(unique)
            }
        }

        // Prefer a window sheet so a second ⌘⌫ cannot open another dialog on top.
        // Fall back to runModal when no window is available (very early launch).
        if let parent = WindowManager.shared.mainWindow ?? NSApp.keyWindow ?? NSApp.mainWindow {
            alert.beginSheetModal(for: parent, completionHandler: finish)
        } else {
            finish(alert.runModal())
        }
    }

    @MainActor
    func trashConfirmedTracks(_ tracks: [Track]) async {
        let unique = Self.uniqueTracks(tracks)
        guard !unique.isEmpty else { return }

        AppCoordinator.shared?.playlistManager.handleTracksMovedToTrash(unique)

        var trashed: [Track] = []
        for track in unique {
            do {
                var resultingURL: NSURL?
                try FileManager.default.trashItem(at: track.url, resultingItemURL: &resultingURL)
                trashed.append(track)
            } catch {
                Logger.error("Couldn't move \(track.url.path) to Trash: \(error)")
                NotificationManager.shared.addMessage(
                    .error,
                    String(localized: "No pude mover «\(track.title)» a la Papelera")
                )
            }
        }

        guard !trashed.isEmpty else { return }

        TrackSelectionStore.shared.remove(trashed)
        NotificationCenter.default.post(
            name: .trackTableSelectionDidChange,
            object: nil,
            userInfo: ["tracks": TrackSelectionStore.shared.tracks]
        )

        appendBorradasMac(trashed)

        do {
            try await databaseManager.cleanupAfterTrackRemoval(trashed)
        } catch {
            Logger.error("Failed to remove trashed tracks from the database: \(error)")
        }

        let ids = Set(trashed.compactMap(\.trackId))
        let paths = Set(trashed.map { $0.url.path })
        self.tracks.removeAll { track in
            if let id = track.trackId, ids.contains(id) { return true }
            return paths.contains(track.url.path)
        }
        searchResults.removeAll { track in
            if let id = track.trackId, ids.contains(id) { return true }
            return paths.contains(track.url.path)
        }
        updateTotalCounts(notify: false)
        refreshLibraryCategories()
        if entitiesLoaded {
            await refreshEntitiesAsync()
        }
        NotificationCenter.default.post(name: .libraryDataDidChange, object: nil)

        let message = trashed.count == 1
            ? String(localized: "Moví «\(trashed[0].title)» a la Papelera")
            : String(localized: "Moví \(trashed.count) temas a la Papelera")
        NotificationManager.shared.addMessage(.info, message)
    }

    /// Reloads the in-memory library if the Downloader flagged a change
    /// (for example after moving a retired track to the Trash).
    @MainActor
    func reloadIfExternalTrashOccurred() {
        let flag = Self.refreshFlagURL
        guard FileManager.default.fileExists(atPath: flag.path) else { return }
        try? FileManager.default.removeItem(at: flag)
        scheduleLibraryReload(delay: 0.15)
    }

    private static func uniqueTracks(_ tracks: [Track]) -> [Track] {
        var seen = Set<String>()
        var out: [Track] = []
        for track in tracks {
            let key: String
            if let id = track.trackId {
                key = "id:\(id)"
            } else {
                key = "path:\(track.url.path)"
            }
            if seen.insert(key).inserted {
                out.append(track)
            }
        }
        return out
    }

    private func appendBorradasMac(_ tracks: [Track]) {
        let url = Self.borradasMacURL
        var items: [[String: Any]] = []
        if let data = try? Data(contentsOf: url),
           let json = try? JSONSerialization.jsonObject(with: data) {
            if let dict = json as? [String: Any], let existing = dict["items"] as? [[String: Any]] {
                items = existing
            } else if let array = json as? [[String: Any]] {
                items = array
            }
        }

        let index = Self.loadVideoIndex()
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withColonSeparatorInTimeZone]
        formatter.timeZone = TimeZone(identifier: "Australia/Brisbane")
        let now = formatter.string(from: Date())

        for track in tracks {
            let path = track.url.path
            var videoId = index[path] ?? ""
            if videoId.isEmpty {
                videoId = Self.videoId(matchingArtist: track.artist, title: track.title, in: index) ?? ""
            }
            let rec: [String: Any] = [
                "id": track.trackId.map { String($0) } ?? UUID().uuidString,
                "path": path,
                "title": track.title,
                "artist": track.artist,
                "album": track.album,
                "videoId": videoId,
                "deleted_at": now,
                "status": "pending"
            ]
            if let idx = items.firstIndex(where: { existing in
                let samePath = (existing["path"] as? String) == path
                let existingId = existing["videoId"] as? String ?? ""
                let sameVideo = !videoId.isEmpty && existingId == videoId
                return samePath || sameVideo
            }) {
                let previous = items[idx]["status"] as? String ?? "pending"
                if previous == "keep_ytm" || previous == "removed_ytm" {
                    var merged = rec
                    merged["status"] = previous
                    merged["id"] = items[idx]["id"] ?? rec["id"]!
                    items[idx] = merged
                    continue
                }
                items[idx] = rec
            } else {
                items.append(rec)
            }
        }

        let payload: [String: Any] = [
            "updated": now,
            "items": items
        ]
        do {
            try FileManager.default.createDirectory(
                at: Self.neoSupportURL,
                withIntermediateDirectories: true
            )
            let data = try JSONSerialization.data(withJSONObject: payload, options: [.prettyPrinted, .sortedKeys])
            try data.write(to: url, options: .atomic)
        } catch {
            Logger.error("Couldn't write borradas_mac.json: \(error)")
        }
    }

    /// indice_local_cache.json maps a file path to a list whose 6th field is the videoId.
    private static func loadVideoIndex() -> [String: String] {
        let cache = neoSupportURL.appendingPathComponent("indice_local_cache.json")
        guard let data = try? Data(contentsOf: cache),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return [:]
        }
        var out: [String: String] = [:]
        for (path, value) in json {
            guard let list = value as? [Any], list.count > 5,
                  let videoId = list[5] as? String, videoId.count == 11 else { continue }
            out[path] = videoId
        }
        return out
    }

    private static func videoId(matchingArtist artist: String, title: String, in index: [String: String]) -> String? {
        let target = normalizedKey(artist: artist, title: title)
        guard !target.isEmpty else { return nil }
        let cache = neoSupportURL.appendingPathComponent("indice_local_cache.json")
        guard let data = try? Data(contentsOf: cache),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return nil
        }
        for (_, value) in json {
            guard let list = value as? [Any], list.count > 5,
                  let videoId = list[5] as? String, videoId.count == 11 else { continue }
            let recArtist = list.count > 2 ? (list[2] as? String ?? "") : ""
            let recTitle = list.count > 3 ? (list[3] as? String ?? "") : ""
            if normalizedKey(artist: recArtist, title: recTitle) == target {
                return videoId
            }
        }
        if let library = try? Data(contentsOf: neoSupportURL.appendingPathComponent("ytmusic_library.json")),
           let json = try? JSONSerialization.jsonObject(with: library) as? [String: Any] {
            let playlists = json["playlists"]
            var lists: [[String: Any]] = []
            if let arr = playlists as? [[String: Any]] {
                lists = arr
            } else if let dict = playlists as? [String: [String: Any]] {
                lists = Array(dict.values)
            }
            for pl in lists {
                for track in (pl["tracks"] as? [[String: Any]] ?? []) {
                    let recArtist = (track["artist"] as? String)
                        ?? ((track["artists"] as? [[String: Any]])?.compactMap { $0["name"] as? String }.joined(separator: ", "))
                        ?? ""
                    let recTitle = track["title"] as? String ?? ""
                    if normalizedKey(artist: recArtist, title: recTitle) == target,
                       let videoId = track["videoId"] as? String, videoId.count == 11 {
                        return videoId
                    }
                }
            }
        }
        return nil
    }

    private static func normalizedKey(artist: String, title: String) -> String {
        func fold(_ raw: String) -> String {
            let folded = raw.folding(options: [.diacriticInsensitive, .caseInsensitive], locale: .current)
            let scalars = folded.unicodeScalars.map { CharacterSet.alphanumerics.contains($0) || $0 == " " ? Character($0) : " " }
            return String(scalars)
                .replacingOccurrences(of: "\\s+", with: " ", options: .regularExpression)
                .trimmingCharacters(in: .whitespacesAndNewlines)
        }
        let a = fold(artist)
        let t = fold(title)
        guard !a.isEmpty, !t.isEmpty else { return "" }
        return "\(a)|\(t)"
    }
}
