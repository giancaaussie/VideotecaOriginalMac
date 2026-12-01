import SwiftUI

struct EntityGridView<T: Entity>: View {
    let entities: [T]
    let onSelectEntity: (T) -> Void
    let contextMenuItems: (T) -> [ContextMenuItem]
    var artworkSize: CGFloat = ViewDefaults.gridArtworkSize
    var spacing: CGFloat = 16

    @State private var hoveredEntityID: UUID?

    private var columns: [GridItem] {
        [
            GridItem(.adaptive(minimum: artworkSize, maximum: artworkSize + 40), spacing: spacing)
        ]
    }

    var body: some View {
        ScrollView {
            LazyVGrid(columns: columns, spacing: spacing) {
                ForEach(entities) { entity in
                    EntityGridItem(
                        entity: entity,
                        artworkSize: artworkSize,
                        isHovered: hoveredEntityID == entity.id,
                        onSelect: {
                            onSelectEntity(entity)
                        },
                        onHover: { isHovered in
                            hoveredEntityID = isHovered ? entity.id : nil
                        }
                    )
                    .contextMenu {
                        ForEach(contextMenuItems(entity), id: \.id) { item in
                            contextMenuItem(item)
                        }
                    }
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 6)
        }
    }

    @ViewBuilder
    private func contextMenuItem(_ item: ContextMenuItem) -> some View {
        ContextMenuItemView(item: item)
    }
}

// MARK: - Image Cache

final class EntityArtworkCache: @unchecked Sendable {
    static let shared = EntityArtworkCache()
    private let cache = NSCache<NSString, NSImage>()
    private let loadQueue: OperationQueue = {
        let queue = OperationQueue()
        queue.maxConcurrentOperationCount = max(2, ProcessInfo.processInfo.activeProcessorCount / 2)
        queue.qualityOfService = .userInitiated
        return queue
    }()

    private static let pixelSize = Int(ViewDefaults.gridArtworkSize * 2)
    private static let bytesPerImage = pixelSize * pixelSize * 4

    init() {
        cache.countLimit = 1_000
        cache.totalCostLimit = 140 * 1024 * 1024
    }

    private func cacheKey(for entity: any Entity, isDark: Bool) -> NSString {
        // `artworkIdentity` defaults to "<id>-<artwork fingerprint>"; types with
        // lazily-rendered artwork override it. The scheme is in the key because procedural
        // artwork differs per appearance.
        "\(entity.artworkIdentity)-rendered-\(isDark ? "d" : "l")" as NSString
    }

    func getCachedImage(for entity: any Entity, isDark: Bool) -> NSImage? {
        cache.object(forKey: cacheKey(for: entity, isDark: isDark))
    }

    func loadImage(for entity: any Entity, isDark: Bool) async -> NSImage? {
        let key = cacheKey(for: entity, isDark: isDark)

        if let cached = cache.object(forKey: key) {
            return cached
        }

        // Bail before generating: a flick-scroll recycles tiles faster than they render, and
        // dead work here queues ahead of the tiles that are actually on screen.
        guard !Task.isCancelled else { return nil }

        guard let artworkData = await entity.resolvedArtworkData(isDark: isDark) else { return nil }

        return await loadQueue.renderArtwork { [self] in
            // Re-check cache, another operation may have loaded it while queued
            if let cached = cache.object(forKey: key) {
                return cached
            }

            let renderedImage = createRenderedImage(from: artworkData)

            if let image = renderedImage {
                cache.setObject(image, forKey: key, cost: Self.bytesPerImage)
            }

            return renderedImage
        }
    }
    
    /// Downsampled straight to 2x the grid size (no full-size decode), rounded corners baked in.
    private func createRenderedImage(from data: Data) -> NSImage? {
        let pointSize = ViewDefaults.gridArtworkSize
        let pixelSize = Int(pointSize * 2)
        guard let cgImage = ArtworkThumbnailer.squareThumbnail(from: data, pixelSize: pixelSize, cornerRadius: 16) else {
            return nil
        }
        return NSImage(cgImage: cgImage, size: NSSize(width: pointSize, height: pointSize))
    }

    /// Renders the first screens of Álbumes / Artistas ahead of time so they open with
    /// covers already in place. Bounded so it stays within the cache budget.
    func prewarm(_ entities: [any Entity], isDark: Bool) {
        let pending = entities.filter { getCachedImage(for: $0, isDark: isDark) == nil }
        guard !pending.isEmpty else { return }
        prewarmTask?.cancel()
        prewarmTask = Task.detached(priority: .utility) { [self] in
            for entity in pending {
                if Task.isCancelled { return }
                _ = await loadImage(for: entity, isDark: isDark)
            }
        }
    }

    private var prewarmTask: Task<Void, Never>?
}

// MARK: - Grid Item for Album and Artist views

private struct EntityGridItem<T: Entity>: View {
    let entity: T
    var artworkSize: CGFloat = ViewDefaults.gridArtworkSize
    let isHovered: Bool
    let onSelect: () -> Void
    let onHover: (Bool) -> Void

    @State private var renderedImage: NSImage?

    @Environment(\.colorScheme)
    private var colorScheme

    /// Cache hits draw on the very first frame, so prewarmed covers never pop in.
    private var displayedImage: NSImage? {
        EntityArtworkCache.shared.getCachedImage(for: entity, isDark: colorScheme == .dark) ?? renderedImage
    }

    var body: some View {
        VStack(spacing: 8) {
            Group {
                if let image = displayedImage {
                    Image(nsImage: image)
                        .resizable()
                        .interpolation(.high)
                        .frame(width: artworkSize, height: artworkSize)
                        // A shape shadow has a known path, so Core Animation doesn't need an
                        // offscreen pass per cover while scrolling (an image shadow does).
                        .background(
                            RoundedRectangle(cornerRadius: 8, style: .continuous)
                                .fill(Color.black.opacity(0.35))
                                .shadow(
                                    color: .black.opacity(0.2),
                                    radius: artworkSize < 130 ? 6 : 10,
                                    x: 0,
                                    y: artworkSize < 130 ? 3 : 5
                                )
                                .padding(1)
                        )
                } else {
                    Rectangle()
                        .fill(Color.gray.opacity(0.2))
                        .frame(width: artworkSize, height: artworkSize)
                        .overlay(
                            Group {
                                if entity is ArtistEntity {
                                    Text(entity.name.artistInitials)
                                        .font(.system(size: max(22, artworkSize * 0.25), weight: .medium, design: .rounded))
                                        .foregroundColor(.gray)
                                } else {
                                    // `SymbolImage`: category icons include custom asset symbols.
                                    SymbolImage(Icons.entityIcon(for: entity))
                                        .font(.system(size: max(24, artworkSize * 0.3)))
                                        .foregroundColor(.gray)
                                }
                            }
                        )
                        .cornerRadius(8)
                        .shadow(color: .black.opacity(0.2), radius: 10, x: 0, y: 5)
                }
            }
            .task(id: artworkTaskID) {
                await loadArtwork()
            }
            
            VStack(alignment: .leading, spacing: 2) {
                Text(entity.displayName)
                    .font(.system(size: 13, weight: .semibold))
                    .lineLimit(1)
                    .foregroundColor(.primary)
                    .help(entity.displayName)

                if let albumEntity = entity as? AlbumEntity {
                    if let artistName = albumEntity.artistName {
                        Text(artistName)
                            .font(.system(size: 11))
                            .foregroundColor(.primary)
                            .lineLimit(1)
                            .help(artistName)
                    }
                    
                    if let year = albumEntity.year {
                        Text(year)
                            .font(.system(size: 11))
                            .foregroundColor(.secondary)
                            .lineLimit(1)
                            .help(year)
                    }
                } else if let subtitle = entity.subtitle {
                    Text(subtitle)
                        .font(.system(size: 11))
                        .foregroundColor(.secondary)
                        .lineLimit(1)
                        .help(subtitle)
                }

                if entity is AlbumEntity {
                    Text("\(entity.trackCount) songs")
                        .font(.system(size: 11))
                        .foregroundColor(.secondary)
                        .lineLimit(1)
                }
            }
            .frame(width: artworkSize, alignment: .leading)
        }
        .padding(8)
        .background(
            RoundedRectangle(cornerRadius: 10)
                .fill(isHovered ? Color(NSColor.selectedContentBackgroundColor).opacity(0.15) : Color.clear)
                .animation(.easeInOut(duration: 0.08), value: isHovered)
        )
        .contentShape(Rectangle())
        .onTapGesture(perform: onSelect)
        .onHover(perform: onHover)
    }
    
    // Scheme-qualified: procedural artwork has a light and a dark variant.
    private var artworkTaskID: String { "\(entity.artworkIdentity)-\(colorScheme)" }

    private func loadArtwork() async {
        let isDark = colorScheme == .dark

        // Cache hits are drawn synchronously by `displayedImage`.
        if EntityArtworkCache.shared.getCachedImage(for: entity, isDark: isDark) != nil {
            return
        }

        renderedImage = nil
        let image = await EntityArtworkCache.shared.loadImage(for: entity, isDark: isDark)

        guard !Task.isCancelled else { return }
        renderedImage = image
    }
}



// MARK: - List rows for Artists, Albums, and category browsers

struct EntityRowsView<T: Entity>: View {
    let entities: [T]
    let onSelectEntity: (T) -> Void
    let contextMenuItems: (T) -> [ContextMenuItem]

    @State private var hoveredEntityID: UUID?

    var body: some View {
        ScrollView {
            LazyVStack(spacing: 0) {
                ForEach(entities) { entity in
                    EntityLibraryRow(
                        entity: entity,
                        isHovered: hoveredEntityID == entity.id,
                        onSelect: { onSelectEntity(entity) },
                        onHover: { hovering in
                            hoveredEntityID = hovering ? entity.id : nil
                        }
                    )
                    .contextMenu {
                        ForEach(contextMenuItems(entity), id: \.id) { item in
                            ContextMenuItemView(item: item)
                        }
                    }
                }
            }
            .padding(.vertical, 4)
        }
    }
}

private struct EntityLibraryRow<T: Entity>: View {
    let entity: T
    let isHovered: Bool
    let onSelect: () -> Void
    let onHover: (Bool) -> Void

    @State private var renderedImage: NSImage?

    @Environment(\.colorScheme)
    private var colorScheme

    private let thumbSize: CGFloat = 44

    private var displayedImage: NSImage? {
        EntityArtworkCache.shared.getCachedImage(for: entity, isDark: colorScheme == .dark) ?? renderedImage
    }

    var body: some View {
        HStack(spacing: 12) {
            Group {
                if let image = displayedImage {
                    Image(nsImage: image)
                        .resizable()
                        .interpolation(.high)
                        .scaledToFill()
                } else if entity is ArtistEntity {
                    ZStack {
                        Color.gray.opacity(0.16)
                        Text(entity.name.artistInitials)
                            .font(.system(size: 15, weight: .medium, design: .rounded))
                            .foregroundColor(.secondary)
                    }
                } else {
                    ZStack {
                        Color.gray.opacity(0.16)
                        SymbolImage(Icons.entityIcon(for: entity))
                            .font(.system(size: 16))
                            .foregroundColor(.secondary)
                    }
                }
            }
            .frame(width: thumbSize, height: thumbSize)
            .clipShape(RoundedRectangle(cornerRadius: entity is ArtistEntity ? thumbSize / 2 : 6, style: .continuous))
            .task(id: artworkTaskID) {
                await loadArtwork()
            }

            VStack(alignment: .leading, spacing: 2) {
                Text(entity.displayName)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundColor(.primary)
                    .lineLimit(1)
                    .help(entity.displayName)

                Text(rowSubtitle)
                    .font(.system(size: 11))
                    .foregroundColor(.secondary)
                    .lineLimit(1)
            }

            Spacer(minLength: 0)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 7)
        .background(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .fill(isHovered ? Color(NSColor.selectedContentBackgroundColor).opacity(0.15) : Color.clear)
                .animation(.easeInOut(duration: 0.08), value: isHovered)
        )
        .contentShape(Rectangle())
        .onTapGesture(perform: onSelect)
        .onHover(perform: onHover)
    }

    private var rowSubtitle: String {
        if let album = entity as? AlbumEntity {
            var parts: [String] = []
            if let artistName = album.artistName, !artistName.isEmpty {
                parts.append(artistName)
            }
            parts.append(String(localized: "\(album.trackCount) songs"))
            return parts.joined(separator: " · ")
        }
        return entity.subtitle ?? String(localized: "\(entity.trackCount) songs")
    }

    private var artworkTaskID: String { "\(entity.artworkIdentity)-\(colorScheme)" }

    private func loadArtwork() async {
        let isDark = colorScheme == .dark
        if EntityArtworkCache.shared.getCachedImage(for: entity, isDark: isDark) != nil {
            return
        }
        renderedImage = nil
        let image = await EntityArtworkCache.shared.loadImage(for: entity, isDark: isDark)
        guard !Task.isCancelled else { return }
        renderedImage = image
    }
}

// MARK: - Preview

#Preview("Album Grid") {
    let albums = [
        AlbumEntity(name: "Abbey Road", trackCount: 17, year: "1969", duration: 2832),
        AlbumEntity(name: "The Dark Side of the Moon", trackCount: 10, year: "1973", duration: 2580),
        AlbumEntity(name: "Led Zeppelin IV", trackCount: 8, year: "1971", duration: 2556),
        AlbumEntity(name: "A Night at the Opera", trackCount: 12, year: "1975", duration: 2628)
    ]

    EntityGridView(
        entities: albums,
        onSelectEntity: { album in
            Logger.debugPrint("Selected: \(album.name)")
        },
        contextMenuItems: { _ in [] }
    )
    .frame(height: 600)
}
