import Combine
import SwiftUI

private struct DiscoverInitialScanBanner: View {
    @ObservedObject var libraryManager: LibraryManager

    var body: some View {
        if libraryManager.isInitialOnboardingScan,
           libraryManager.hasReachedInitialScanThreshold,
           libraryManager.isScanning {
            HStack(spacing: 12) {
                ActivityAnimation(size: .small)

                VStack(alignment: .leading, spacing: 2) {
                    Text("Descubrir se llenará cuando termine el escaneo")
                        .font(.system(size: 13, weight: .semibold))

                    Text(statusText)
                        .font(.system(size: 11))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }

                Spacer()
            }
            .padding(.horizontal, 14)
            .frame(height: 44)
            .background(Color.accentColor.opacity(0.08))
        }
    }

    private var statusText: String {
        libraryManager.scanStatusMessage.isEmpty
            ? String(localized: "Descubrir terminará de cargar cuando se complete el escaneo.")
            : libraryManager.scanStatusMessage
    }
}

private final class DiscoverViewModel: ObservableObject {
    @Published private(set) var featuredSection: DiscoverSection
    @Published private(set) var recentlyPlayedSection: DiscoverSection
    @Published private(set) var mostLovedSection: DiscoverSection
    @Published private(set) var tracks: [Track]
    @Published private(set) var isLoadingTracks: Bool
    @Published private(set) var showsRecentlyPlayed: Bool
    @Published private(set) var showsMostLoved: Bool

    init(libraryManager: LibraryManager) {
        featuredSection = libraryManager.featuredSection
        recentlyPlayedSection = libraryManager.recentlyPlayedSection
        mostLovedSection = libraryManager.mostLovedSection
        tracks = libraryManager.discoverTracks
        isLoadingTracks = libraryManager.isLoadingDiscoverTracks
        showsRecentlyPlayed = libraryManager.isDiscoverRecentlyPlayedUnlocked
        showsMostLoved = libraryManager.isDiscoverMostLovedUnlocked

        libraryManager.$featuredSection.assign(to: &$featuredSection)
        libraryManager.$recentlyPlayedSection.assign(to: &$recentlyPlayedSection)
        libraryManager.$mostLovedSection.assign(to: &$mostLovedSection)
        libraryManager.$discoverTracks.assign(to: &$tracks)
        libraryManager.$isLoadingDiscoverTracks.assign(to: &$isLoadingTracks)
        libraryManager.$isDiscoverRecentlyPlayedUnlocked.assign(to: &$showsRecentlyPlayed)
        libraryManager.$isDiscoverMostLovedUnlocked.assign(to: &$showsMostLoved)
    }
}

/// The Discover screen: three horizontally scrolling entity rows above the Fresh Music
/// track list, composed as one vertically scrolling page with pinned section headers.
///
/// Fresh Music uses `TrackListView` rather than `TrackTableView`; see its doc for why a
/// `Table` can't participate in this layout.
struct DiscoverView: View {
    private let libraryManager: LibraryManager
    private let playlistManager: PlaylistManager

    /// Whether Discover is on screen; `HomeView` is never torn down on tab switches.
    let isVisible: Bool

    /// Raised to `HomeView`, which owns the detail overlay.
    let onSelectDetail: (HomeDetailTarget) -> Void

    @StateObject private var viewModel: DiscoverViewModel

    @AppStorage("trackTableRowSize")
    private var trackTableRowSize: TableRowSize = .expanded

    @State private var selectedTrackID: TrackListIdentity?
    @State private var trackTableSortOrder = [KeyPathComparator(\Track.title)]
    @State private var metrics: EntityListMetrics = .regular
    @State private var recentlyPlayedIsStale = false
    @State private var homeGenres: [LibraryFilterItem] = []
    @State private var recentlyAddedTracks: [Track] = []
    @State private var rediscoverPool: [Track] = []
    @State private var rediscoverSeed = Int(Calendar.current.ordinality(of: .day, in: .era, for: Date()) ?? 1)

    init(
        libraryManager: LibraryManager,
        playlistManager: PlaylistManager,
        isVisible: Bool,
        onSelectDetail: @escaping (HomeDetailTarget) -> Void
    ) {
        self.libraryManager = libraryManager
        self.playlistManager = playlistManager
        self.isVisible = isVisible
        self.onSelectDetail = onSelectDetail
        _viewModel = StateObject(wrappedValue: DiscoverViewModel(libraryManager: libraryManager))
        // Frame 1 already has the genre count (never «0 géneros») and the track rows.
        // Read once per launch: SwiftUI re-runs init on every parent update.
        let boot = Self.bootstrap(libraryManager)
        _homeGenres = State(initialValue: boot.genres)
        _recentlyAddedTracks = State(initialValue: boot.recentlyAdded)
        _rediscoverPool = State(initialValue: boot.rediscover)
    }

    private struct Bootstrap {
        let genres: [LibraryFilterItem]
        let recentlyAdded: [Track]
        let rediscover: [Track]
    }

    @MainActor private static var bootCache: Bootstrap?

    @MainActor
    private static func bootstrap(_ libraryManager: LibraryManager) -> Bootstrap {
        if let bootCache { return bootCache }
        // Never block the first frame on SQLite or tile I/O. Cached genres (or an
        // empty list) paint immediately; `loadHomeExtras()` fills the rows off-main.
        let genres = libraryManager.cachedLibraryFilterItems(for: .genres).map {
            $0.filter { $0.name != LibraryFilterType.genres.unknownPlaceholder }
                .sorted { $0.count > $1.count }
        } ?? []
        return Bootstrap(genres: genres, recentlyAdded: [], rediscover: [])
    }

    private static func homeGenreItems(_ libraryManager: LibraryManager) -> [LibraryFilterItem] {
        (libraryManager.cachedLibraryFilterItems(for: .genres) ?? libraryManager.getLibraryFilterItemsFromDatabase(for: .genres))
            .filter { $0.name != LibraryFilterType.genres.unknownPlaceholder }
            .sorted { $0.count > $1.count }
    }

    // MARK: - Layout

    private enum Layout {
        /// Sized against two carousels plus the third's header, not all three and a slice
        /// of Fresh Music: requiring everything visible at rest would force the smallest
        /// tiles at the default window size. The page scrolls and every header pins.
        static func metrics(forAvailableHeight height: CGFloat) -> EntityListMetrics {
            func fits(_ candidate: EntityListMetrics) -> Bool {
                candidate.totalHeight * 2 + candidate.headerHeight <= height
            }

            if fits(.regular) { return .regular }
            if fits(.compact) { return .compact }
            return .mini
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            DiscoverInitialScanBanner(libraryManager: libraryManager)

            ScrollViewReader { proxy in
                ScrollView(.vertical) {
                    LazyVStack(spacing: 0, pinnedViews: [.sectionHeaders]) {
                        DiscoverHeroBanner(
                            trackCount: libraryManager.totalTrackCount,
                            artistCount: libraryManager.artistCount,
                            genreCount: homeGenres.count,
                            onSurprise: surpriseMe
                        )

                        if !homeGenres.isEmpty {
                            Section {
                                DiscoverGenreRow(genres: homeGenres, onSelect: openGenre)
                            } header: {
                                EntityListHeader(title: String(localized: "Tus géneros"), metrics: metrics)
                            }
                        }

                        Section {
                            featuredRow
                        } header: {
                            EntityListHeader(title: String(localized: "Destacados"), metrics: metrics) {
                                refreshButton(help: String(localized: "Actualizar destacados")) {
                                    Task { await libraryManager.refreshFeatured() }
                                }
                            }
                        }

                        if !recentlyAddedTracks.isEmpty {
                            Section {
                                DiscoverTrackRow(
                                    tracks: recentlyAddedTracks,
                                    emptyMessage: String(localized: "Aún no hay temas recientes"),
                                    onPlay: playHomeTrack
                                )
                            } header: {
                                EntityListHeader(title: String(localized: "Recién agregados"), metrics: metrics)
                            }
                        }

                        if viewModel.showsRecentlyPlayed {
                            Section {
                                recentlyPlayedRow
                            } header: {
                                EntityListHeader(title: String(localized: "Escuchado recientemente"), metrics: metrics)
                            }
                        }

                        Section {
                            DiscoverTrackRow(
                                tracks: rediscoverTracks,
                                emptyMessage: String(localized: "No hay joyas por redescubrir por ahora"),
                                onPlay: playHomeTrack
                            )
                        } header: {
                            EntityListHeader(title: String(localized: "Joyas para redescubrir"), metrics: metrics) {
                                refreshButton(help: String(localized: "Mezclar otras joyas")) {
                                    rediscoverSeed &+= 17
                                }
                            }
                        }

                        if viewModel.showsMostLoved {
                            Section {
                                mostLovedRow
                            } header: {
                                EntityListHeader(title: String(localized: "Favoritos y más escuchados"), metrics: metrics)
                            }
                        }

                        Section {
                            freshMusicContent { identity in
                                proxy.scrollTo(identity, anchor: .center)
                            }
                        } header: {
                            freshMusicHeader
                        }
                    }
                }
            }
            .background {
                GeometryReader { geometry in
                    Color.clear
                        .onAppear { updateMetrics(forAvailableHeight: geometry.size.height) }
                        .onChange(of: geometry.size.height) { _, newHeight in
                            updateMetrics(forAvailableHeight: newHeight)
                        }
                }
            }
        }
        .task {
            loadHomeExtras()
            warmTrackTiles()
            await libraryManager.loadDiscover()
            loadHomeExtras()
            warmTrackTiles()
        }
        // Categories land a moment after launch: keep the genre count real as they do.
        .onReceive(NotificationCenter.default.publisher(for: .libraryDataDidChange)) { _ in
            loadHomeExtras()
        }
        // Refreshing on screen would reshuffle tiles under the user, so mark it stale and
        // settle when Discover next becomes visible. Most Loved & Played tracks its own
        // staleness in `LibraryManager`, since plays land whether or not Discover is open.
        .onReceive(NotificationCenter.default.publisher(for: .trackPlayCountUpdated)) { _ in
            if isVisible {
                recentlyPlayedIsStale = false
                Task { await libraryManager.loadDiscover() }
            } else {
                recentlyPlayedIsStale = true
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: .trackFavoriteStatusChanged)) { _ in
            guard isVisible else { return }
            Task { await libraryManager.loadDiscover() }
        }
        // Generation is skipped while a scan is running, so pick it up once the scan ends.
        .onReceive(libraryManager.$isScanning.removeDuplicates().dropFirst()) { scanning in
            guard !scanning else { return }
            Task { await libraryManager.loadDiscover() }
        }
        .onChange(of: isVisible) { _, nowVisible in
            guard nowVisible else { return }
            // A loved reselection is a full load, which recomputes Recently Played anyway.
            if libraryManager.discoverLovedNeedsRefresh {
                recentlyPlayedIsStale = false
                Task { await libraryManager.loadDiscover() }
            } else if recentlyPlayedIsStale {
                recentlyPlayedIsStale = false
                Task { await libraryManager.reloadDiscoverRecentlyPlayed() }
            }
            loadHomeExtras()
        }
    }

    // MARK: - Carousels

    private var featuredRow: some View {
        EntityListRow(
            entities: viewModel.featuredSection.entities,
            state: listState(
                for: viewModel.featuredSection,
                emptyMessage: String(localized: "Agrega más música para ver destacados")
            ),
            metrics: metrics,
            onSelectEntity: select,
            contextMenuItems: contextMenuItems
        )
    }

    private var recentlyPlayedRow: some View {
        EntityListRow(
            entities: viewModel.recentlyPlayedSection.entities,
            state: listState(
                for: viewModel.recentlyPlayedSection,
                emptyMessage: String(localized: "Reproduce algo para verlo aquí")
            ),
            metrics: metrics,
            onSelectEntity: select,
            contextMenuItems: contextMenuItems
        )
    }

    private var mostLovedRow: some View {
        EntityListRow(
            entities: viewModel.mostLovedSection.entities,
            state: listState(
                for: viewModel.mostLovedSection,
                emptyMessage: String(localized: "Reproduce o marca favoritos para verlos aquí")
            ),
            metrics: metrics,
            onSelectEntity: select,
            contextMenuItems: contextMenuItems
        )
    }

    private func listState(for section: DiscoverSection, emptyMessage: String) -> EntityListState {
        if section.isLoading { return .loading }
        return section.entities.isEmpty ? .empty(message: emptyMessage) : .loaded
    }

    private func updateMetrics(forAvailableHeight height: CGFloat) {
        let newMetrics = Layout.metrics(forAvailableHeight: height)
        guard newMetrics != metrics else { return }
        metrics = newMetrics
    }

    // MARK: - Fresh Music

    /// Pinned by the enclosing `Section`. No divider: `TrackListHeader`'s opaque fill
    /// already covers rows scrolling under it.
    private var freshMusicHeader: some View {
        TrackListHeader(
            title: String(localized: "Música nueva"),
            sortOrder: $trackTableSortOrder,
            tableRowSize: $trackTableRowSize
        ) {
            refreshButton(help: String(localized: "Actualizar música nueva")) {
                Task { await libraryManager.refreshFreshMusic() }
            }
        }
    }

    @ViewBuilder
    private func freshMusicContent(
        onKeyboardSelection: @escaping (TrackListIdentity) -> Void
    ) -> some View {
        if viewModel.isLoadingTracks {
            TrackListSkeleton()
        } else if viewModel.tracks.isEmpty {
            freshMusicEmptyState
        } else {
            TrackListView(
                tracks: viewModel.tracks,
                selectedTrackID: $selectedTrackID,
                playlistID: nil,
                entityID: nil,
                sortOrder: $trackTableSortOrder,
                onPlayTrack: { track, displayedTracks in
                    playlistManager.playTrack(track, fromTracks: displayedTracks)
                    playlistManager.currentQueueSource = .library
                },
                onKeyboardSelection: onKeyboardSelection,
                onToggleFavorite: { track, currentState in
                    playlistManager.toggleFavorite(for: track, currentState: currentState)
                },
                contextMenuItems: { tracks, _ in
                    guard let track = tracks.first else { return [] }
                    return TrackContextMenu.createMenuItems(
                        for: track,
                        playlistManager: playlistManager,
                        currentContext: .library
                    )
                }
            )
        }
    }

    /// Needs an explicit height; nothing stretches it inside a scrolling page.
    private var freshMusicEmptyState: some View {
        VStack(spacing: 10) {
            Image(systemName: Icons.sparkles)
                .font(.system(size: 32))
                .foregroundColor(.gray)

            Text("No hay temas por descubrir")
                .font(.headline)

            Text("¡Ya reproduciste todos los temas de tu biblioteca!")
                .font(.subheadline)
                .foregroundColor(.secondary)
        }
        .frame(maxWidth: .infinity)
        .frame(height: 180)
        .padding()
    }

    // MARK: - Actions

    private func select(_ entity: any Entity) {
        if let playlistEntity = entity as? PlaylistEntity {
            onSelectDetail(.playlist(playlistEntity.id))
        } else {
            onSelectDetail(.entity(entity))
        }
    }

    private func contextMenuItems(for entity: any Entity) -> [ContextMenuItem] {
        if let playlistEntity = entity as? PlaylistEntity {
            guard let playlist = playlistManager.playlists.first(where: { $0.id == playlistEntity.id }) else {
                return []
            }
            return [playlistManager.createPinContextMenuItem(for: playlist)]
        }
        return libraryManager.contextMenuItems(for: entity)
    }

    private var rediscoverTracks: [Track] {
        var generator = SplitMix64(state: UInt64(bitPattern: Int64(rediscoverSeed)))
        return Array(rediscoverPool.shuffled(using: &generator).prefix(16))
    }

    /// Renders the track-row covers (memory + disk) even while those rows are still
    /// off-screen, so scrolling down or the next cold launch never shows a gray tile.
    private func warmTrackTiles() {
        let tracks = Array(recentlyAddedTracks.prefix(16)) + rediscoverTracks
        Task.detached(priority: .utility) {
            for track in tracks where TrackArtworkCache.shared.getCachedImage(for: track, pixelSize: 224) == nil {
                _ = await TrackArtworkCache.shared.loadImage(for: track, pixelSize: 224)
            }
        }
    }

    private func loadHomeExtras() {
        if let cached = libraryManager.cachedLibraryFilterItems(for: .genres) {
            let genres = cached
                .filter { $0.name != LibraryFilterType.genres.unknownPlaceholder }
                .sorted { $0.count > $1.count }
            if !genres.isEmpty || homeGenres.isEmpty { homeGenres = genres }
        }
        let db = libraryManager.databaseManager
        let manager = libraryManager
        Task.detached(priority: .userInitiated) {
            GenreArtworkStore.shared.preload()
            let genres = Self.homeGenreItems(manager)
            let recent = db.getRecentlyAddedTracks(limit: 16)
            let rediscover = db.getRediscoverGemTracks()
            await MainActor.run {
                if !genres.isEmpty || homeGenres.isEmpty { homeGenres = genres }
                recentlyAddedTracks = recent
                rediscoverPool = rediscover
                Self.bootCache = Bootstrap(genres: genres, recentlyAdded: recent, rediscover: rediscover)
            }
        }
    }

    private func surpriseMe() {
        let tracks = libraryManager.tracks.isEmpty
            ? libraryManager.databaseManager.getAllTracks()
            : libraryManager.tracks
        guard let start = tracks.randomElement() else { return }
        playlistManager.isShuffleEnabled = true
        playlistManager.playTrack(start, fromTracks: tracks)
    }

    private func playHomeTrack(_ track: Track) {
        // Play the chosen song and queue the rest of the visible row around it.
        let context: [Track]
        if let id = track.trackId, recentlyAddedTracks.contains(where: { $0.trackId == id }) {
            context = recentlyAddedTracks
        } else if let id = track.trackId, rediscoverTracks.contains(where: { $0.trackId == id }) {
            context = rediscoverTracks
        } else {
            context = [track]
        }
        playlistManager.playTrack(track, fromTracks: context)
    }

    private func openGenre(_ item: LibraryFilterItem) {
        NotificationCenter.default.post(
            name: .goToLibraryFilter,
            object: nil,
            userInfo: [
                "filterType": LibraryFilterType.genres,
                "filterValue": item.name
            ]
        )
    }

    private func refreshButton(help: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: "arrow.clockwise")
                .font(.system(size: 14))
                .foregroundColor(.secondary)
        }
        .buttonStyle(.borderless)
        .hoverEffect(scale: 1.1)
        .help(help)
    }
}
