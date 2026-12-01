import SwiftUI

/// Single source of truth for a playlist's options menu (Pin, Edit, Delete), so the Playlist
/// sidebar and the Home sidebar (for pinned playlists) present the exact same menu. Editing
/// (including renaming) happens through the editor sheet, so there's no inline-rename action.
enum PlaylistMenuBuilder {
    static func items(
        for playlist: Playlist,
        playlistManager: PlaylistManager,
        onDelete: @escaping () -> Void
    ) -> [ContextMenuItem] {
        var items: [ContextMenuItem] = [playlistManager.createPinContextMenuItem(for: playlist)]

        guard playlist.isUserEditable else { return items }

        items.append(.divider)

        // Legacy station collections are hidden. If one is still reachable, don't open the
        // track editor against a playlist whose members are not tracks.
        if playlist.type != .stations {
            items.append(.button(title: String(localized: "Edit")) {
                switch playlist.type {
                case .smart:
                    playlistManager.showEditSmartPlaylistModal(playlist)
                case .regular:
                    playlistManager.showEditRegularPlaylistModal(playlist)
                case .stations:
                    break
                }
            })
            items.append(.divider)
        }

        items.append(.button(title: String(localized: "Delete"), role: .destructive) {
            onDelete()
        })

        return items
    }
}
