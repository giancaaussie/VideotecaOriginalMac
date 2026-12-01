import SwiftUI

enum AlbumSortOption: String, Codable {
    case album
    case artist
    case year
    case dateAdded
}

/// What the Home detail overlay is showing: any entity, or a playlist.
enum HomeDetailTarget: Identifiable, Equatable {
    case entity(any Entity)
    case playlist(UUID)

    var id: UUID {
        switch self {
        case .entity(let entity): return entity.id
        case .playlist(let playlistID): return playlistID
        }
    }

    // `any Entity` isn't Equatable; identity is (case, id), which suffices because
    // entity ids are deterministic and namespaced.
    static func == (lhs: Self, rhs: Self) -> Bool {
        switch (lhs, rhs) {
        case let (.entity(left), .entity(right)): return left.id == right.id
        case let (.playlist(left), .playlist(right)): return left == right
        default: return false
        }
    }
}

struct HomeView: View {
    @EnvironmentObject var libraryManager: LibraryManager
    @EnvironmentObject var playlistManager: PlaylistManager
    
    @AppStorage("trackTableRowSize")
    private var trackTableRowSize: TableRowSize = .expanded
    
    @Binding var selectedSidebarItem: HomeSidebarItem?
    @Binding var pendingFilter: LibraryFilterRequest?
    @State private var pinnedItemTracks: [Track] = []
    @State private var pinnedEntity: (any Entity)?
    @State private var resolvedPinnedItemID: Int64?
    @State private var resolvingPinnedItemID: Int64?
    @State private var homeDetail: HomeDetailTarget?
    /// Carries the role behind an album-artist or composer tile into its detail view.
    @State private var detailRoleCarrier: PinnedItem?
    @State private var trackTableSortOrder = [KeyPathComparator(\Track.title)]
    /// True while Home is the selected tab. HomeView is never torn down on tab switches,
    /// so this is the only signal its children have that they became visible again.
    var isActiveTab: Bool = true
    
    private var isGiancapaloozaSelected: Bool {
        if case .fixed(.giancapalooza) = selectedSidebarItem?.source {
            return true
        }
        return false
    }

    private var isDownloaderSelected: Bool {
        if case .fixed(.downloader) = selectedSidebarItem?.source {
            return true
        }
        return false
    }

    var body: some View {
        ZStack {
                // Base content (always rendered)
                VStack(spacing: 0) {
                    if let selectedItem = selectedSidebarItem {
                        switch selectedItem.source {
                        case .fixed(let type):
                            switch type {
                            case .discover:
                                discoverView
                            case .giancapalooza, .downloader:
                                // The live WKWebView is kept mounted below so tab
                                // switches and window resizes stay instantaneous.
                                Color.clear
                            case .tracks:
                                tracksView
                            case .favorites:
                                favoritesView
                            }
                        case .pinned(let pinnedItem):
                            if pinnedItem.itemType == .category, let filterType = pinnedItem.filterType {
                                EntityTypeView(filterType: filterType) { entity, roleCarrier in
                                    detailRoleCarrier = roleCarrier
                                    homeDetail = .entity(entity)
                                }
                                .id(selectedSidebarItem?.id)
                            } else {
                                pinnedItemTracksView
                                    .id(selectedSidebarItem?.id)
                            }
                        }
                    } else {
                        emptySelectionView
                    }
                }
                .navigationTitle(selectedSidebarItem?.title ?? String(localized: "Inicio"))
                .navigationSubtitle("")

                // Detail overlay: any entity, or a playlist tile from Discover.
                if let detail = homeDetail {
                    detailOverlay(for: detail)
                        // Fresh view per target: EntityDetailView reloads on
                        // `.onChange(of: entity.id)` but never resets its artwork-override,
                        // bio or selection state.
                        .id(detail.id)
                        .zIndex(1)
                }

                // Keep Giancapalooza (served in-process, no local server) alive across sidebar changes.
                GiancapaloozaView()
                    .opacity(isGiancapaloozaSelected && homeDetail == nil ? 1 : 0)
                    .allowsHitTesting(isGiancapaloozaSelected && homeDetail == nil)
                    .accessibilityHidden(!(isGiancapaloozaSelected && homeDetail == nil))
                    .zIndex(isGiancapaloozaSelected && homeDetail == nil ? 2 : 0)

                VideotecaDownloaderView(isActive: isDownloaderSelected && homeDetail == nil)
                    .opacity(isDownloaderSelected && homeDetail == nil ? 1 : 0)
                    .allowsHitTesting(isDownloaderSelected && homeDetail == nil)
                    .accessibilityHidden(!(isDownloaderSelected && homeDetail == nil))
                    .zIndex(isDownloaderSelected && homeDetail == nil ? 3 : 0)
        }
        .onAppear {
            DownloaderStore.shared.prepare()
        }
        .task {
            // Preload the library and its covers right after launch (off the main thread),
            // so Temas opens without a spinner and every section shows artwork instantly.
            try? await Task.sleep(nanoseconds: 600_000_000)
            await libraryManager.loadAllTracks()
            TrackArtworkCache.shared.prewarm(libraryManager.tracks)
            await libraryManager.loadEntitiesAsync()
            libraryManager.prewarmEntityArtwork()
            // Notice songs deleted in the Finder while Videoteca was closed.
            await libraryManager.reconcileFinderDeletions(force: true)
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            Task { await libraryManager.reconcileFinderDeletions() }
        }
        .onReceive(NotificationCenter.default.publisher(for: .videotecaFinderDeletionsDetected)) { _ in
            Task { await libraryManager.reconcileFinderDeletions(force: true) }
        }
        .onReceive(NotificationCenter.default.publisher(for: .videotecaOpenSection)) { note in
            switch note.object as? String {
            case "downloader": selectedSidebarItem = HomeSidebarItem(type: .downloader)
            case "giancapalooza": selectedSidebarItem = HomeSidebarItem(type: .giancapalooza)
            case "discover":
                homeDetail = nil
                selectedSidebarItem = HomeSidebarItem(type: .discover)
            case "genres":
                homeDetail = nil
                openPinnedCategory(LibraryFilterRequest(filterType: .genres, value: ""))
            default: break
            }
        }
        .onChange(of: selectedSidebarItem) { _, newItem in
                homeDetail = nil
                detailRoleCarrier = nil
                pinnedEntity = nil
                resolvedPinnedItemID = nil
                resolvingPinnedItemID = nil

                if case .pinned(let pinnedItem)? = newItem?.source {
                    loadTracksForPinnedItem(pinnedItem)
                }
        }
        .onChange(of: homeDetail) {
                if homeDetail == nil {
                    detailRoleCarrier = nil
                }
        }
        .onChange(of: pendingFilter) { _, request in
            guard let request else { return }
            pendingFilter = nil
            openPinnedCategory(request)
        }
    }

    // MARK: - Discover View

    private var discoverView: some View {
        // Only built when Discover is the selected sidebar item, so visibility reduces
        // to whether Home is the active tab.
        DiscoverView(
            libraryManager: libraryManager,
            playlistManager: playlistManager,
            isVisible: isActiveTab
        ) { target in
            detailRoleCarrier = nil
            homeDetail = target
        }
    }

    // MARK: - Detail Overlay

    @ViewBuilder
    private func detailOverlay(for detail: HomeDetailTarget) -> some View {
        switch detail {
        case .entity(let entity):
            EntityDetailView(
                entity: entity,
                onBack: { homeDetail = nil },
                pinnedItem: detailRoleCarrier
            )
        case .playlist(let playlistID):
            PlaylistDetailView(playlistID: playlistID) { homeDetail = nil }
        }
    }
    
    // MARK: - Tracks View

    private var displayedHomeTracks: [Track] {
        libraryManager.globalSearchText.isEmpty
            ? libraryManager.tracks
            : libraryManager.searchResults
    }

    private func openPinnedCategory(_ request: LibraryFilterRequest) {
        guard let pin = libraryManager.pinnedItems.first(where: {
            $0.itemType == .category && $0.filterType == request.filterType
        }) else { return }

        selectedSidebarItem = HomeSidebarItem(pinnedItem: pin, trackCount: pinCount(for: pin))

        // A bare category pin just shows the grid (artists photos, albums, decades, years).
        // A specific value opens that entity's detail on top.
        guard !request.value.isEmpty else { return }

        let entity: any Entity
        switch request.filterType {
        case .artists, .albumArtists, .composers:
            entity = libraryManager.cachedArtistEntities.first { $0.name == request.value }
                ?? ArtistEntity(name: request.value, trackCount: 0)
        case .albums:
            if let albumId = request.albumId,
               let match = libraryManager.cachedAlbumEntities.first(where: { $0.albumId == albumId }) {
                entity = match
            } else {
                entity = libraryManager.cachedAlbumEntities.first { $0.name == request.value }
                    ?? AlbumEntity(name: request.value, trackCount: 0, albumId: request.albumId)
            }
        case .decades, .years, .genres:
            entity = CategoryEntity(name: request.value, trackCount: 0, filterType: request.filterType)
        }

        detailRoleCarrier = pin
        homeDetail = .entity(entity)
    }

    private func pinCount(for pin: PinnedItem) -> Int {
        switch pin.filterType {
        case .artists: return libraryManager.artistCount
        case .albums: return libraryManager.cachedAlbumEntities.count
        case .genres:
            return libraryManager.getLibraryFilterItemsFromDatabase(for: .genres)
                .filter { $0.name != LibraryFilterType.genres.unknownPlaceholder }
                .count
        default: return 0
        }
    }
    
    private var displayedFavoriteTracks: [Track] {
        let source = libraryManager.globalSearchText.isEmpty
            ? libraryManager.tracks
            : libraryManager.searchResults
        return source.filter(\.isFavorite)
    }

    private var favoritesView: some View {
        // Filter the library once per render, not once per use.
        let favorites = displayedFavoriteTracks
        return VStack(alignment: .leading, spacing: 0) {
            TrackListHeader(
                title: String(localized: "Favoritos"),
                sortOrder: $trackTableSortOrder,
                tableRowSize: $trackTableRowSize
            )

            Divider()

            if favorites.isEmpty && libraryManager.tracks.isEmpty && libraryManager.globalSearchText.isEmpty {
                // The library hasn't been read into memory yet: don't claim there are no favorites.
                ActivityAnimation(size: .large)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .task { await libraryManager.loadAllTracks() }
            } else if favorites.isEmpty {
                VStack(spacing: 12) {
                    Image(systemName: Icons.starFill)
                        .font(.system(size: 36, weight: .semibold))
                        .foregroundStyle(Color.accentColor)
                        .symbolRenderingMode(.hierarchical)
                    Text(String(localized: "Marca canciones como favoritas para verlas aquí"))
                        .font(.system(size: 15, weight: .medium))
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                TrackView(
                    tracks: favorites,
                    playlistID: nil,
                    entityID: nil,
                    sortOrder: $trackTableSortOrder,
                    onPlayTrack: { track in
                        playlistManager.playTrack(track, fromTracks: favorites)
                        playlistManager.currentQueueSource = .library
                    },
                    contextMenuItems: { track, _ in
                        TrackContextMenu.createMenuItems(
                            for: track,
                            playlistManager: playlistManager,
                            currentContext: .library
                        )
                    }
                )
            }
        }
    }

    private var tracksView: some View {
        VStack(alignment: .leading, spacing: 0) {
            // Header
            TrackListHeader(
                title: libraryManager.globalSearchText.isEmpty
                    ? String(localized: "Todos los temas")
                    : String(localized: "Resultados"),
                sortOrder: $trackTableSortOrder,
                tableRowSize: $trackTableRowSize
            )
            
            Divider()
            
            // Show loading or tracks
            if displayedHomeTracks.isEmpty && libraryManager.tracks.isEmpty && libraryManager.globalSearchText.isEmpty {
                ActivityAnimation(size: .large)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .onAppear {
                        Task {
                            await libraryManager.loadAllTracks()
                        }
                    }
            } else {
                TrackView(
                    tracks: displayedHomeTracks,
                    playlistID: nil,
                    entityID: nil,
                    sortOrder: $trackTableSortOrder,
                    onPlayTrack: { track in
                        playlistManager.playTrack(track, fromTracks: displayedHomeTracks)
                        playlistManager.currentQueueSource = .library
                    },
                    contextMenuItems: { track, _ in
                        TrackContextMenu.createMenuItems(
                            for: track,
                            playlistManager: playlistManager,
                            currentContext: .library
                        )
                    }
                )
            }
        }
    }

    // MARK: - Pinned Item Tracks View
    
    private var pinnedItemTracksView: some View {
        VStack(spacing: 0) {
            if let selectedItem = selectedSidebarItem,
               case .pinned(let pinnedItem) = selectedItem.source {
                if pinnedItem.itemType == .playlist,
                   let playlistId = pinnedItem.playlistId,
                   let playlist = playlistManager.playlists.first(where: { $0.id == playlistId }) {
                    PlaylistDetailView(playlist: playlist)
                } else if let entity = pinnedEntity, resolvedPinnedItemID == pinnedItem.id {
                    EntityDetailView(entity: entity, pinnedItem: pinnedItem)
                } else if (pinnedItem.filterType == .artists || pinnedItem.filterType == .albums)
                            && (resolvingPinnedItemID == pinnedItem.id || !libraryManager.entitiesLoaded) {
                    ActivityAnimation(size: .large)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    NoMusicEmptyStateView(context: .localLibrary)
                }
            } else {
                NoMusicEmptyStateView(context: .localLibrary)
            }
        }
    }

    private func buildArtistEntityForPerson(name: String) -> ArtistEntity {
        let data = libraryManager.databaseManager.getArtistArtworkAndBio(for: name)
        let trackCount = pinnedItemTracks.count
        return ArtistEntity(name: name, trackCount: trackCount, artworkData: data.artworkData)
    }
    
    // MARK: - Helpers
    
    private var emptySelectionView: some View {
        VStack(spacing: 16) {
            Image(systemName: Icons.musicNoteHouse)
                .font(.system(size: 48))
                .foregroundColor(.gray)
            
            Text("Select an item from the sidebar")
                .font(.headline)
                .foregroundColor(.secondary)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    
    private func loadTracksForPinnedItem(_ item: PinnedItem) {
        // Category pins render a grid of entities; `EntityTypeView` owns their loading.
        guard item.itemType != .category else {
            pinnedItemTracks = []
            pinnedEntity = nil
            resolvedPinnedItemID = nil
            resolvingPinnedItemID = nil
            return
        }

        let tracks = item.itemType == .playlist
            ? playlistManager.getTracksForPinnedPlaylist(item)
            : libraryManager.getTracksForPinnedItem(item)

        pinnedItemTracks = tracks

        // Folders are identified by path (filterType is nil); build a FolderEntity directly.
        if item.itemType == .folder {
            pinnedEntity = FolderEntity(
                path: item.filterValue ?? "",
                name: item.displayName,
                trackCount: tracks.count
            )
            resolvedPinnedItemID = item.id
            return
        }

        // Build the entity for all library pinned types
        if let filterType = item.filterType, let filterValue = item.filterValue {
            switch filterType {
            case .artists:
                loadPinnedArtistOrAlbumEntity(item, filterType: filterType, filterValue: filterValue)
            case .albums:
                loadPinnedArtistOrAlbumEntity(item, filterType: filterType, filterValue: filterValue)
            case .albumArtists, .composers:
                pinnedEntity = buildArtistEntityForPerson(name: filterValue)
                resolvedPinnedItemID = item.id
            case .genres, .decades, .years:
                pinnedEntity = CategoryEntity(name: filterValue, trackCount: tracks.count, filterType: filterType)
                resolvedPinnedItemID = item.id
            }
        } else {
            pinnedEntity = nil
            resolvedPinnedItemID = nil
        }
    }

    private func loadPinnedArtistOrAlbumEntity(
        _ item: PinnedItem,
        filterType: LibraryFilterType,
        filterValue: String
    ) {
        pinnedEntity = nil
        let pinnedId = item.id
        resolvingPinnedItemID = pinnedId
        Task {
            await libraryManager.loadEntitiesAsync()
            guard case .pinned(let selected)? = selectedSidebarItem?.source,
                  selected.id == pinnedId else { return }

            switch filterType {
            case .artists:
                pinnedEntity = libraryManager.cachedArtistEntities.first { $0.name == filterValue }
            case .albums:
                // Match the exact album by id (titles aren't unique); legacy nil falls back to title.
                if let albumId = item.albumId {
                    pinnedEntity = libraryManager.cachedAlbumEntities.first { $0.albumId == albumId }
                        ?? libraryManager.cachedAlbumEntities.first { $0.name == filterValue }
                } else {
                    pinnedEntity = libraryManager.cachedAlbumEntities.first { $0.name == filterValue }
                }
            default:
                break
            }
            resolvedPinnedItemID = pinnedEntity == nil ? nil : pinnedId
            resolvingPinnedItemID = nil
        }
    }
}

#Preview {
    @Previewable @State var selectedSidebarItem: HomeSidebarItem?

    HomeView(selectedSidebarItem: $selectedSidebarItem, pendingFilter: .constant(nil))
        .environmentObject(LibraryManager())
        .environmentObject(PlaybackManager(libraryManager: LibraryManager(), playlistManager: PlaylistManager()))
        .environmentObject(PlaylistManager())
        .frame(width: 800, height: 600)
}
