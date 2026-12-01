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

    /// 28 pt circles at 2x, decoded off the main thread and kept across sidebar redraws.
    private static let thumbnails: NSCache<NSString, NSImage> = {
        let cache = NSCache<NSString, NSImage>()
        cache.countLimit = 2_000
        return cache
    }()

    private var displayedImage: NSImage? {
        Self.thumbnails.object(forKey: artistName as NSString) ?? image
    }

    var body: some View {
        ZStack {
            Circle()
                .fill(Color.primary.opacity(isSelected ? 0.18 : 0.08))

            if let image = displayedImage {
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
            guard Self.thumbnails.object(forKey: artistName as NSString) == nil else { return }
            image = await Self.loadPhoto(named: artistName, libraryManager: libraryManager)
        }
    }

    /// Drops a cached photo after the user picks a new artist image.
    static func invalidate(artistName: String) {
        thumbnails.removeObject(forKey: artistName as NSString)
    }

    static func loadPhoto(named name: String, libraryManager: LibraryManager) async -> NSImage? {
        let key = name as NSString
        if let cached = thumbnails.object(forKey: key) {
            return cached
        }
        let entityData = libraryManager.cachedArtistEntities.first(where: { $0.name == name })?.artworkData
        let databaseManager = libraryManager.databaseManager

        let cgImage = await Task.detached(priority: .userInitiated) { () -> CGImage? in
            let data = entityData
                ?? ArtistArtworkStore.load(artistName: name)
                ?? databaseManager.getArtistArtworkAndBio(for: name).0
            guard let data else { return nil }
            return ArtworkThumbnailer.squareThumbnail(from: data, pixelSize: 56)
        }.value
        guard let cgImage else { return nil }
        let image = NSImage(cgImage: cgImage, size: NSSize(width: 28, height: 28))
        thumbnails.setObject(image, forKey: key)
        return image
    }
}
