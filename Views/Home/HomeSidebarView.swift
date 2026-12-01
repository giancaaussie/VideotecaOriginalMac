import SwiftUI

struct HomeSidebarView: View {
    @EnvironmentObject var libraryManager: LibraryManager
    @EnvironmentObject var playlistManager: PlaylistManager
    @Binding var selectedItem: HomeSidebarItem?

    @State private var allItems: [HomeSidebarItem] = []
    @State private var hasLoadedInitialCounts = false
    @State private var pinnedItemTrackCounts: [Int64: Int] = [:]
    @State private var playlistToDelete: Playlist?
    @State private var showingDeleteConfirmation = false
    @State private var hoveredItemID: UUID?
    @State private var draggedItemID: UUID?
    @State private var dropTargetItemID: UUID?
    /// Only the badge count: the full store refreshes far more often than the sidebar needs.
    @ObservedObject private var downloaderBadge = DownloaderBadge.shared

    private var fixedItemCount: Int {
        allItems.filter {
            if case .fixed = $0.source { return true }
            return false
        }.count
    }

    private var exploreItems: [HomeSidebarItem] {
        allItems.filter { $0.type == .discover || $0.type == .giancapalooza }
    }

    private var libraryItems: [HomeSidebarItem] {
        allItems.filter { $0.type != .discover && $0.type != .giancapalooza && $0.type != .downloader }
    }

    private var syncItems: [HomeSidebarItem] {
        allItems.filter { $0.type == .downloader }
    }

    var body: some View {
        VStack(spacing: 0) {
            videotecaHeader

            ScrollView(.vertical) {
                LazyVStack(alignment: .leading, spacing: 7) {
                    if !exploreItems.isEmpty {
                        sectionLabel(String(localized: "EXPLORAR"))
                        ForEach(exploreItems) { item in
                            row(for: item, isDraggable: false)
                        }
                    }

                    if !libraryItems.isEmpty {
                        sectionLabel(String(localized: "BIBLIOTECA"))
                            .padding(.top, exploreItems.isEmpty ? 0 : 16)

                        ForEach(libraryItems) { item in
                            row(for: item, isDraggable: {
                                if case .pinned = item.source { return true }
                                return false
                            }())
                        }

                        if isReorderingEnabled {
                            Color.clear
                                .frame(height: 24)
                                .contentShape(Rectangle())
                                .onDrop(
                                    of: [.text],
                                    delegate: HomeSidebarEndDropDelegate(
                                        items: allItems,
                                        reorderableFromIndex: fixedItemCount,
                                        draggedItemID: $draggedItemID,
                                        dropTargetItemID: $dropTargetItemID,
                                        onReorder: handlePinnedItemsReorder
                                    )
                                )
                        }
                    }

                    if !syncItems.isEmpty {
                        sectionLabel(String(localized: "SINCRONIZAR"))
                            .padding(.top, 16)

                        ForEach(syncItems) { item in
                            row(for: item, isDraggable: false)
                        }
                    }
                }
                .padding(.horizontal, 8)
                .padding(.bottom, 10)
            }
            .onAppear {
                draggedItemID = nil
                dropTargetItemID = nil
            }
        }
        .alert("Delete Playlist", isPresented: $showingDeleteConfirmation) {
            Button("Cancel", role: .cancel) {
                playlistToDelete = nil
            }
            Button("Delete", role: .destructive) {
                if let playlist = playlistToDelete {
                    playlistManager.deletePlaylist(playlist)
                    playlistToDelete = nil
                }
            }
        } message: {
            if let playlist = playlistToDelete {
                Text("Are you sure you want to delete \"\(DefaultPlaylists.displayName(for: playlist))\"? This action cannot be undone.")
            }
        }
        .onAppear {
            updateAllItems()

            if !hasLoadedInitialCounts {
                hasLoadedInitialCounts = true
                Task {
                    await updatePinnedItemTrackCounts()
                }
            }
        }
        .onChange(of: libraryManager.tracks.count) {
            updateAllItems()
        }
        .onChange(of: libraryManager.favoriteTrackCount) {
            updateAllItems()
        }
        .onChange(of: downloaderBadge.pendingCount) {
            updateAllItems()
        }
        .onAppear {
            DownloaderStore.shared.prepare()
        }
        .onReceive(NotificationCenter.default.publisher(for: .trackFavoriteStatusChanged)) { _ in
            updateAllItems()
        }
        .onChange(of: libraryManager.pinnedItems) {
            updateAllItems()
            // Update selection if a pinned item was removed
            if let selected = selectedItem,
               case .pinned(let pinnedItem) = selected.source {
                if !libraryManager.pinnedItems.contains(where: { $0.id == pinnedItem.id }) {
                    selectedItem = allItems.first
                }
            }
        }
        .onChange(of: pinnedPlaylistCountSignature) {
            // Only rebuild when a *pinned* playlist's count changes. Count changes on
            // non-pinned playlists don't affect anything shown in the Home sidebar.
            updateAllItems()
        }
        .onReceive(NotificationCenter.default.publisher(for: .libraryDataDidChange)) { _ in
            updateAllItems()
            Task {
                await updatePinnedItemTrackCounts()
            }
        }
    }

    // MARK: - Header & Sections

    /// Compact wordmark that occupies the unified-toolbar strip beside the
    /// traffic lights, so the space is never an empty bar with a dangling divider.
    private var videotecaHeader: some View {
        HStack(spacing: 6) {
            Image(systemName: Icons.sparkles)
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(Color.accentColor)
                .symbolRenderingMode(.hierarchical)

            Text("VIDEOTECA ORIGINAL")
                .font(.system(size: 10, weight: .semibold, design: .rounded))
                .tracking(0.6)
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
        }
        // Centred across the full sidebar width, with symmetric insets.
        .padding(.horizontal, 12)
        .frame(maxWidth: .infinity, alignment: .center)
        .frame(height: 52)
    }

    private func sectionLabel(_ title: String) -> some View {
        Text(title)
            .font(.system(size: 11, weight: .semibold))
            .tracking(0.8)
            .foregroundStyle(.secondary)
            .padding(.horizontal, 10)
            .padding(.top, 12)
            .padding(.bottom, 6)
    }

    @ViewBuilder
    private func row(for item: HomeSidebarItem, isDraggable: Bool) -> some View {
        HomeSidebarRow(
            item: item,
            isSelected: selectedItem?.id == item.id,
            isHovered: hoveredItemID == item.id
        )
        .onTapGesture {
            selectedItem = item
        }
        .onHover { hovering in
            hoveredItemID = hovering ? item.id : nil
        }
        .contextMenu {
            ForEach(Array(createContextMenuItems(for: item).enumerated()), id: \.offset) { _, menuItem in
                ContextMenuItemView(item: menuItem)
            }
        }
        .overlay(alignment: .top) {
            if dropTargetItemID == item.id && draggedItemID != item.id && isDraggable {
                RoundedRectangle(cornerRadius: 1)
                    .fill(Color.accentColor)
                    .frame(height: 2)
                    .padding(.horizontal, 6)
            }
        }
        .if(isDraggable && isReorderingEnabled) { view in
            view.onDrag {
                draggedItemID = item.id
                return NSItemProvider(object: item.id.uuidString as NSString)
            }
            .onDrop(
                of: [.text],
                delegate: HomeSidebarReorderDropDelegate(
                    targetItem: item,
                    targetIndex: allItems.firstIndex(where: { $0.id == item.id }) ?? 0,
                    items: allItems,
                    reorderableFromIndex: fixedItemCount,
                    draggedItemID: $draggedItemID,
                    dropTargetItemID: $dropTargetItemID,
                    onReorder: handlePinnedItemsReorder
                )
            )
        }
    }

    // MARK: - Update Items Helper

    /// Change signature of just the pinned playlists' counts, so the Home sidebar only
    /// rebuilds when a pinned playlist's count changes (not on any library playlist edit).
    private var pinnedPlaylistCountSignature: String {
        let playlistsById = Dictionary(playlistManager.playlists.map { ($0.id, $0) }) { first, _ in first }
        return libraryManager.pinnedItems
            .compactMap { $0.playlistId }
            .map { id in "\(id)-\(playlistsById[id]?.trackCount ?? 0)" }
            .joined(separator: ",")
    }

    private var isReorderingEnabled: Bool {
        libraryItems.contains { item in
            if case .pinned = item.source { return true }
            return false
        }
    }

    private func updateAllItems() {
        let playlistsById = Dictionary(playlistManager.playlists.map { ($0.id, $0) }) { first, _ in first }
        let pinnedSidebarItems = libraryManager.pinnedItems.compactMap { pinnedItem -> HomeSidebarItem? in
            let playlist = pinnedItem.playlistId.flatMap { playlistsById[$0] }
            // Legacy station collections stay in the database but are not a sidebar surface.
            if playlist?.type == .stations { return nil }
            let cachedCount = pinnedItemTrackCounts[pinnedItem.id ?? 0] ?? fallbackCount(for: pinnedItem)
            return HomeSidebarItem(pinnedItem: pinnedItem, trackCount: cachedCount, playlist: playlist)
        }

        var items: [HomeSidebarItem] = [
            HomeSidebarItem(type: .discover),
            HomeSidebarItem(type: .giancapalooza)
        ]
        if libraryManager.hasLocalMusic {
            items.append(HomeSidebarItem(type: .tracks, trackCount: libraryManager.totalTrackCount))
            items.append(HomeSidebarItem(type: .favorites, trackCount: libraryManager.favoriteTrackCount))
        }
        items.append(contentsOf: pinnedSidebarItems)
        let pending = downloaderBadge.pendingCount
        items.append(HomeSidebarItem(type: .downloader, trackCount: pending > 0 ? pending : nil))

        allItems = items
        restoreSelection(defaultType: .discover)

        // Update track counts asynchronously to avoid blocking UI
        Task {
            await updatePinnedItemTrackCounts()
        }
    }

    /// Stand-in until the async count lands, so default pins don't read "0 artists" at first.
    private func fallbackCount(for pinnedItem: PinnedItem) -> Int {
        guard pinnedItem.itemType == .category else { return 0 }

        switch pinnedItem.filterType {
        case .artists: return libraryManager.artistCount
        case .albums: return libraryManager.albumCount
        case .genres:
            return libraryManager.getLibraryFilterItemsFromDatabase(for: .genres)
                .filter { $0.name != LibraryFilterType.genres.unknownPlaceholder }
                .count
        default: return 0
        }
    }

    private func updatePinnedItemTrackCounts() async {
        // Don't update if we have no pinned items
        guard !libraryManager.pinnedItems.isEmpty else { return }

        // Create a single batch query for all library pinned items
        let pinnedItemCounts = await libraryManager.getTrackCountForPinnedItems(libraryManager.pinnedItems)

        // Update the UI on main thread
        await MainActor.run {
            for (pinnedId, trackCount) in pinnedItemCounts where pinnedItemTrackCounts[pinnedId] != trackCount {
                pinnedItemTrackCounts[pinnedId] = trackCount

                // Update the corresponding item in allItems
                if let index = allItems.firstIndex(where: {
                    if case .pinned(let item) = $0.source {
                        return item.id == pinnedId
                    }
                    return false
                }) {
                    if let pinnedItem = libraryManager.pinnedItems.first(where: { $0.id == pinnedId }) {
                        let playlist = pinnedItem.playlistId.flatMap { id in
                            playlistManager.playlists.first { $0.id == id }
                        }
                        allItems[index] = HomeSidebarItem(pinnedItem: pinnedItem, trackCount: trackCount, playlist: playlist)
                    }
                }
            }
        }
    }

    // MARK: - Context Menu & Trailing Content

    private func createContextMenuItems(for item: HomeSidebarItem) -> [ContextMenuItem] {
        guard case .pinned(let pinnedItem) = item.source else { return [] }

        // Pinned playlist: show the full playlist options menu, identical to the Playlist
        // sidebar's. (The Pin entry reads "Remove from Home" since it's already pinned.)
        if let playlist = playlist(for: item) {
            return PlaylistMenuBuilder.items(for: playlist, playlistManager: playlistManager) {
                playlistToDelete = playlist
                showingDeleteConfirmation = true
            }
        }

        // Pinned library item (artist/album/etc.): just unpin.
        return [
            .button(title: String(localized: "Quitar de Inicio"), role: nil) {
                Task {
                    await libraryManager.removePinnedItem(pinnedItem)
                }
            }
        ]
    }

    /// Resolves the underlying playlist for a pinned playlist item, if any.
    private func playlist(for item: HomeSidebarItem) -> Playlist? {
        guard case .pinned(let pinnedItem) = item.source,
              let playlistId = pinnedItem.playlistId else { return nil }
        return playlistManager.playlists.first { $0.id == playlistId }
    }

    // MARK: - Reorder Pinned Items

    private func handlePinnedItemsReorder(_ reorderedItems: [HomeSidebarItem]) {
        let visiblePinned = reorderedItems.dropFirst(fixedItemCount).compactMap { item -> PinnedItem? in
            if case .pinned(let pinnedItem) = item.source {
                return pinnedItem
            }
            return nil
        }
        let visibleIds = Set(visiblePinned.compactMap(\.id))
        var iterator = visiblePinned.makeIterator()
        let reorderedPinned = libraryManager.pinnedItems.map { item in
            guard let id = item.id, visibleIds.contains(id) else { return item }
            return iterator.next() ?? item
        }

        allItems = reorderedItems

        Task {
            await libraryManager.reorderPinnedItems(reorderedPinned)
        }
    }

    private func restoreSelection(defaultType: HomeSidebarItem.HomeItemType) {
        if let currentId = selectedItem?.id,
           let matching = allItems.first(where: { $0.id == currentId }) {
            selectedItem = matching
        } else {
            selectedItem = allItems.first { $0.type == defaultType } ?? allItems.first
        }
    }
}

// MARK: - Row

private struct HomeSidebarRow: View {
    let item: HomeSidebarItem
    let isSelected: Bool
    let isHovered: Bool

    var body: some View {
        HStack(spacing: 10) {
            iconBadge

            Text(item.title)
                .font(.system(size: 15, weight: isSelected ? .semibold : .medium))
                .foregroundStyle(isSelected ? Color.white : Color.primary)
                .lineLimit(1)

            Spacer(minLength: 6)

            if let count = item.count {
                Text(count, format: .number.grouping(.automatic))
                    .font(.system(size: 12, weight: .medium, design: .rounded))
                    .monospacedDigit()
                    .foregroundStyle(isSelected ? Color.white.opacity(0.85) : Color.secondary)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2)
                    .background(
                        Capsule()
                            .fill(isSelected ? Color.white.opacity(0.18) : Color.primary.opacity(0.06))
                    )
            }
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 10)
        .contentShape(Rectangle())
        .background(rowBackground)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .accessibilityLabel(accessibilityLabel)
    }

    private var accessibilityLabel: String {
        if let count = item.count {
            return "\(item.title), \(count.formatted(.number.grouping(.automatic)))"
        }
        return item.title
    }

    @ViewBuilder
    private var iconBadge: some View {
        if let icon = item.icon {
            Group {
                if icon.hasPrefix("custom.") {
                    Image(icon)
                } else {
                    Image(systemName: icon)
                }
            }
            .font(.system(size: 16, weight: .semibold))
            .foregroundStyle(isSelected ? Color.white : Color.accentColor)
            .symbolRenderingMode(.hierarchical)
            .frame(width: 32, height: 32)
            .background(
                RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .fill(isSelected ? Color.white.opacity(0.18) : Color.accentColor.opacity(0.14))
            )
        }
    }

    private var rowBackground: some View {
        RoundedRectangle(cornerRadius: 8, style: .continuous)
            .fill(backgroundFill)
            .animation(.easeInOut(duration: 0.12), value: isHovered)
            .animation(.easeInOut(duration: 0.08), value: isSelected)
    }

    private var backgroundFill: some ShapeStyle {
        if isSelected {
            return AnyShapeStyle(
                LinearGradient(
                    colors: [
                        Color.accentColor,
                        Color.accentColor.opacity(0.82)
                    ],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                )
            )
        }
        if isHovered {
            return AnyShapeStyle(Color.accentColor.opacity(0.10))
        }
        return AnyShapeStyle(Color.clear)
    }
}

// MARK: - Reorder Drop Delegates

private struct HomeSidebarReorderDropDelegate: DropDelegate {
    let targetItem: HomeSidebarItem
    let targetIndex: Int
    let items: [HomeSidebarItem]
    let reorderableFromIndex: Int
    @Binding var draggedItemID: UUID?
    @Binding var dropTargetItemID: UUID?
    let onReorder: ([HomeSidebarItem]) -> Void

    func dropEntered(info: DropInfo) {
        guard let draggedItemID, draggedItemID != targetItem.id else { return }
        dropTargetItemID = targetItem.id
    }

    func dropExited(info: DropInfo) {
        if dropTargetItemID == targetItem.id {
            dropTargetItemID = nil
        }
    }

    func dropUpdated(info: DropInfo) -> DropProposal? {
        guard draggedItemID != nil else { return nil }
        return DropProposal(operation: .move)
    }

    func performDrop(info: DropInfo) -> Bool {
        defer {
            draggedItemID = nil
            dropTargetItemID = nil
        }

        guard let draggedID = draggedItemID,
              let fromIndex = items.firstIndex(where: { $0.id == draggedID }),
              fromIndex >= reorderableFromIndex,
              targetIndex >= reorderableFromIndex else {
            return false
        }

        var reordered = items
        let movedItem = reordered.remove(at: fromIndex)
        let toIndex = fromIndex < targetIndex ? targetIndex - 1 : targetIndex
        let clampedIndex = max(reorderableFromIndex, min(toIndex, reordered.count))
        reordered.insert(movedItem, at: clampedIndex)

        onReorder(reordered)
        return true
    }
}

private struct HomeSidebarEndDropDelegate: DropDelegate {
    let items: [HomeSidebarItem]
    let reorderableFromIndex: Int
    @Binding var draggedItemID: UUID?
    @Binding var dropTargetItemID: UUID?
    let onReorder: ([HomeSidebarItem]) -> Void

    func dropUpdated(info: DropInfo) -> DropProposal? {
        guard draggedItemID != nil else { return nil }
        return DropProposal(operation: .move)
    }

    func performDrop(info: DropInfo) -> Bool {
        defer {
            draggedItemID = nil
            dropTargetItemID = nil
        }

        guard let draggedID = draggedItemID,
              let fromIndex = items.firstIndex(where: { $0.id == draggedID }),
              fromIndex >= reorderableFromIndex else {
            return false
        }

        var reordered = items
        let movedItem = reordered.remove(at: fromIndex)
        reordered.append(movedItem)
        onReorder(reordered)
        return true
    }
}

#Preview {
    @Previewable @State var selectedItem: HomeSidebarItem?

    HomeSidebarView(selectedItem: $selectedItem)
        .environmentObject(LibraryManager())
        .environmentObject(PlaylistManager())
        .frame(width: 250, height: 500)
}
