import AppKit
import SwiftUI

/// Circular artist photo for Library > Artists sidebar rows.
/// Loads from the in-memory entity cache, then the on-disk ArtistArtwork store, then the database.
struct ArtistSidebarPhoto: View {
    let artistName: String
    let isSelected: Bool

    @EnvironmentObject private var libraryManager: LibraryManager
    @State private var image: NSImage?

    private let size: CGFloat = 28

    var body: some View {
        ZStack {
            Circle()
                .fill(Color.primary.opacity(isSelected ? 0.18 : 0.08))

            if let image {
                Image(nsImage: image)
                    .resizable()
                    .interpolation(.high)
                    .scaledToFill()
                    .frame(width: size, height: size)
                    .clipShape(Circle())
            } else {
                Text(artistName.artistInitials)
                    .font(.system(size: 10, weight: .medium, design: .rounded))
                    .foregroundStyle(isSelected ? Color.white : Color.secondary)
            }
        }
        .frame(width: size, height: size)
        .overlay(
            Circle()
                .strokeBorder(Color.black.opacity(isSelected ? 0.0 : 0.12), lineWidth: 0.5)
        )
        .task(id: artistName) {
            image = await Self.loadPhoto(named: artistName, libraryManager: libraryManager)
        }
    }

    static func loadPhoto(named name: String, libraryManager: LibraryManager) async -> NSImage? {
        if let data = libraryManager.cachedArtistEntities.first(where: { $0.name == name })?.artworkData,
           let image = NSImage(data: data) {
            return image
        }

        return await Task.detached(priority: .userInitiated) {
            if let data = ArtistArtworkStore.load(artistName: name),
               let image = NSImage(data: data) {
                return image
            }

            let (data, _) = libraryManager.databaseManager.getArtistArtworkAndBio(for: name)
            if let data, let image = NSImage(data: data) {
                return image
            }
            return nil
        }.value
    }
}
