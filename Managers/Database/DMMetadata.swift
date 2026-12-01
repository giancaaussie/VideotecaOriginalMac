//
// DatabaseManager class extension
//
// This extension contains track metadata management methods which allow for setting up parsed
// track information into track table.
//

import Foundation
import GRDB

extension DatabaseManager {
    func applyMetadataToTrack(_ track: inout FullTrack, from metadata: TrackMetadata, at fileURL: URL) {
        // Core fields
        track.title = metadata.title?.nilIfEmpty ?? fileURL.deletingPathExtension().lastPathComponent
        track.artist = metadata.artist?.nilIfEmpty ?? "Unknown Artist"
        track.album = metadata.album?.nilIfEmpty ?? "Unknown Album"
        track.genre = metadata.genre?.nilIfEmpty ?? "Unknown Genre"
        track.composer = metadata.composer?.nilIfEmpty ?? "Unknown Composer"
        track.year = metadata.year?.nilIfEmpty ?? ""
        track.duration = HelperUtils.sanitizedDuration(metadata.duration)
        
        track.trackArtworkData = metadata.artworkData

        // Additional metadata
        track.albumArtist = metadata.albumArtist
        track.trackNumber = metadata.trackNumber
        track.totalTracks = metadata.totalTracks
        track.discNumber = metadata.discNumber
        track.totalDiscs = metadata.totalDiscs
        track.rating = metadata.rating
        track.compilation = metadata.compilation
        track.releaseDate = metadata.releaseDate
        track.originalReleaseDate = metadata.originalReleaseDate
        track.bpm = metadata.bpm
        track.mediaType = metadata.mediaType

        // Sort fields
        track.sortTitle = metadata.sortTitle
        track.sortArtist = metadata.sortArtist
        track.sortAlbum = metadata.sortAlbum
        track.sortAlbumArtist = metadata.sortAlbumArtist

        // Audio properties
        track.bitrate = metadata.bitrate
        track.sampleRate = metadata.sampleRate
        track.channels = metadata.channels
        track.codec = metadata.codec
        track.bitDepth = metadata.bitDepth
        track.lossless = metadata.lossless

        // File properties
        if let attributes = try? fileURL.resourceValues(forKeys: [.fileSizeKey, .contentModificationDateKey]) {
            track.fileSize = attributes.fileSize.map { Int64($0) }
            track.dateModified = attributes.contentModificationDate
        }

        // Extended metadata
        track.extendedMetadata = metadata.extended
    }

    func updateTrackIfNeeded(_ track: inout FullTrack, with metadata: TrackMetadata, at fileURL: URL) -> Bool {
        var hasChanges = false

        // Update core metadata
        hasChanges = updateCoreMetadata(&track, with: metadata) || hasChanges

        // Update additional metadata
        hasChanges = updateAdditionalMetadata(&track, with: metadata) || hasChanges

        // Update audio properties
        hasChanges = updateAudioProperties(&track, with: metadata) || hasChanges

        // Update file properties
        hasChanges = updateFileProperties(&track, at: fileURL) || hasChanges

        // Always update extended metadata
        track.extendedMetadata = metadata.extended
        hasChanges = true

        return hasChanges
    }

    func updateCoreMetadata(_ track: inout FullTrack, with metadata: TrackMetadata) -> Bool {
        var hasChanges = false

        if let newTitle = metadata.title, !newTitle.isEmpty && newTitle != track.title {
            track.title = newTitle
            hasChanges = true
        }

        if let newArtist = metadata.artist, !newArtist.isEmpty && newArtist != track.artist {
            track.artist = newArtist
            hasChanges = true
        }

        if let newAlbum = metadata.album, !newAlbum.isEmpty && newAlbum != track.album {
            track.album = newAlbum
            hasChanges = true
        }

        if let newGenre = metadata.genre,
           !newGenre.isEmpty,
           track.genre == "Unknown Genre" || track.genre != newGenre {
            track.genre = newGenre
            hasChanges = true
        }

        if let newComposer = metadata.composer,
           !newComposer.isEmpty,
           track.composer == "Unknown Composer" || track.composer.isEmpty || track.composer != newComposer {
            track.composer = newComposer
            hasChanges = true
        }

        if let newYear = metadata.year,
           !newYear.isEmpty,
           track.year.isEmpty || track.year == "Unknown Year" || track.year != newYear {
            track.year = newYear
            hasChanges = true
        }

        let newDuration = HelperUtils.sanitizedDuration(metadata.duration)
        if newDuration > 0 && abs(newDuration - track.duration) > 0.1 {
            track.duration = newDuration
            hasChanges = true
        }

        return hasChanges
    }

    func updateAdditionalMetadata(_ track: inout FullTrack, with metadata: TrackMetadata) -> Bool {
        var hasChanges = false

        // Album metadata
        if let newAlbumArtist = metadata.albumArtist, !newAlbumArtist.isEmpty && newAlbumArtist != track.albumArtist {
            track.albumArtist = newAlbumArtist
            hasChanges = true
        }

        // Track/Disc numbers
        if let newTrackNumber = metadata.trackNumber, newTrackNumber != track.trackNumber {
            track.trackNumber = newTrackNumber
            hasChanges = true
        }

        if let newTotalTracks = metadata.totalTracks, newTotalTracks != track.totalTracks {
            track.totalTracks = newTotalTracks
            hasChanges = true
        }

        if let newDiscNumber = metadata.discNumber, newDiscNumber != track.discNumber {
            track.discNumber = newDiscNumber
            hasChanges = true
        }

        if let newTotalDiscs = metadata.totalDiscs, newTotalDiscs != track.totalDiscs {
            track.totalDiscs = newTotalDiscs
            hasChanges = true
        }

        // Other metadata
        if let newRating = metadata.rating, newRating != track.rating {
            track.rating = newRating
            hasChanges = true
        }

        if metadata.compilation != track.compilation {
            track.compilation = metadata.compilation
            hasChanges = true
        }

        if let newReleaseDate = metadata.releaseDate, !newReleaseDate.isEmpty && newReleaseDate != track.releaseDate {
            track.releaseDate = newReleaseDate
            hasChanges = true
        }

        if let newOriginalReleaseDate = metadata.originalReleaseDate,
           !newOriginalReleaseDate.isEmpty,
           newOriginalReleaseDate != track.originalReleaseDate {
            track.originalReleaseDate = newOriginalReleaseDate
            hasChanges = true
        }

        if let newBpm = metadata.bpm, newBpm != track.bpm {
            track.bpm = newBpm
            hasChanges = true
        }

        if let newMediaType = metadata.mediaType, !newMediaType.isEmpty && newMediaType != track.mediaType {
            track.mediaType = newMediaType
            hasChanges = true
        }

        // Sort fields
        if let newSortTitle = metadata.sortTitle, !newSortTitle.isEmpty && newSortTitle != track.sortTitle {
            track.sortTitle = newSortTitle
            hasChanges = true
        }

        if let newSortArtist = metadata.sortArtist, !newSortArtist.isEmpty && newSortArtist != track.sortArtist {
            track.sortArtist = newSortArtist
            hasChanges = true
        }

        if let newSortAlbum = metadata.sortAlbum, !newSortAlbum.isEmpty && newSortAlbum != track.sortAlbum {
            track.sortAlbum = newSortAlbum
            hasChanges = true
        }

        if let newSortAlbumArtist = metadata.sortAlbumArtist, !newSortAlbumArtist.isEmpty && newSortAlbumArtist != track.sortAlbumArtist {
            track.sortAlbumArtist = newSortAlbumArtist
            hasChanges = true
        }

        return hasChanges
    }

    func updateAudioProperties(_ track: inout FullTrack, with metadata: TrackMetadata) -> Bool {
        var hasChanges = false

        if let newBitrate = metadata.bitrate, newBitrate != track.bitrate {
            track.bitrate = newBitrate
            hasChanges = true
        }

        if let newSampleRate = metadata.sampleRate, newSampleRate != track.sampleRate {
            track.sampleRate = newSampleRate
            hasChanges = true
        }

        if let newChannels = metadata.channels, newChannels != track.channels {
            track.channels = newChannels
            hasChanges = true
        }

        if let newCodec = metadata.codec, !newCodec.isEmpty && newCodec != track.codec {
            track.codec = newCodec
            hasChanges = true
        }

        if let newBitDepth = metadata.bitDepth, newBitDepth != track.bitDepth {
            track.bitDepth = newBitDepth
            hasChanges = true
        }
        
        if let newLossless = metadata.lossless, newLossless != track.lossless {
            track.lossless = newLossless
            hasChanges = true
        }

        return hasChanges
    }

    // MARK: - Artist Info Updates

    /// Cover art from one of the artist's albums, used when no photo source has a picture.
    func representativeAlbumArtwork(forArtistId artistId: Int64) -> Data? {
        do {
            return try dbQueue.read { db in
                try Data.fetchOne(
                    db,
                    sql: """
                    SELECT albums.artwork_data
                    FROM albums
                    JOIN tracks ON tracks.album_id = albums.id
                    JOIN track_artists ON track_artists.track_id = tracks.id
                    WHERE track_artists.artist_id = ?
                      AND albums.artwork_data IS NOT NULL
                    ORDER BY albums.total_tracks DESC
                    LIMIT 1
                    """,
                    arguments: [artistId]
                )
            }
        } catch {
            Logger.error("Failed to read album artwork for artist \(artistId): \(error)")
            return nil
        }
    }

    /// Distinct album covers for an artist, for the Choose Artist Image picker and fallbacks.
    func albumArtworks(forArtistId artistId: Int64, limit: Int = 8) -> [(id: Int64, title: String, data: Data)] {
        do {
            return try dbQueue.read { db in
                let rows = try Row.fetchAll(
                    db,
                    sql: """
                    SELECT albums.id, albums.title, albums.artwork_data
                    FROM albums
                    JOIN tracks ON tracks.album_id = albums.id
                    JOIN track_artists ON track_artists.track_id = tracks.id
                    WHERE track_artists.artist_id = ?
                      AND albums.artwork_data IS NOT NULL
                    GROUP BY albums.id
                    ORDER BY albums.total_tracks DESC
                    LIMIT ?
                    """,
                    arguments: [artistId, limit]
                )
                return rows.compactMap { row in
                    guard let data: Data = row["artwork_data"], !data.isEmpty else { return nil }
                    let title: String = row["title"] ?? String(localized: "Álbum")
                    let id: Int64 = row["id"]
                    return (id: id, title: title, data: data)
                }
            }
        } catch {
            Logger.error("Failed to read album covers for artist \(artistId): \(error)")
            return []
        }
    }

    func artistsWithStoredImages() -> [(id: Int64, name: String, data: Data, url: String?)] {
        do {
            return try dbQueue.read { db in
                let rows = try Row.fetchAll(
                    db,
                    sql: """
                    SELECT id, name, artwork_data, image_url
                    FROM artists
                    WHERE artwork_data IS NOT NULL
                    """
                )
                return rows.compactMap { row in
                    guard let data: Data = row["artwork_data"], !data.isEmpty else { return nil }
                    let id: Int64 = row["id"]
                    let name: String = row["name"] ?? ""
                    let url: String? = row["image_url"]
                    return (id: id, name: name, data: data, url: url)
                }
            }
        } catch {
            Logger.error("Failed to list artist images: \(error)")
            return []
        }
    }

    func getArtistImage(artistId: Int64) async throws -> (data: Data?, url: String?, source: String?) {
        try await dbQueue.read { db in
            guard let artist = try Artist.fetchOne(db, key: artistId) else {
                return (nil, nil, nil)
            }
            return (artist.artworkData, artist.imageUrl, artist.imageSource)
        }
    }

    func setArtistImage(
        artistId: Int64,
        imageData: Data,
        imageUrl: String,
        imageSource: String
    ) async throws {
        _ = try await dbQueue.write { db in
            try Artist
                .filter(Artist.Columns.id == artistId)
                .updateAll(
                    db,
                    Artist.Columns.artworkData.set(to: imageData),
                    Artist.Columns.imageUrl.set(to: imageUrl),
                    Artist.Columns.imageSource.set(to: imageSource),
                    Artist.Columns.imageUpdatedAt.set(to: Date()),
                    Artist.Columns.updatedAt.set(to: Date())
                )
        }
    }

    func deleteArtistImageAsync(artistId: Int64) async throws {
        _ = try await dbQueue.write { db in
            try Artist
                .filter(Artist.Columns.id == artistId)
                .updateAll(
                    db,
                    Artist.Columns.artworkData.set(to: nil),
                    Artist.Columns.imageUrl.set(to: nil),
                    Artist.Columns.imageSource.set(to: "deleted"),
                    Artist.Columns.imageUpdatedAt.set(to: Date()),
                    Artist.Columns.updatedAt.set(to: Date())
                )
        }
    }

    func updateArtistInfo(
        artistId: Int64,
        imageData: Data? = nil,
        imageUrl: String? = nil,
        imageSource: String? = nil,
        bio: String? = nil,
        bioSource: String? = nil
    ) {
        do {
            _ = try dbQueue.write { db in
                var assignments: [ColumnAssignment] = []

                if let imageData { assignments.append(Artist.Columns.artworkData.set(to: imageData)) }
                if let imageUrl { assignments.append(Artist.Columns.imageUrl.set(to: imageUrl)) }
                if let imageSource {
                    assignments.append(Artist.Columns.imageSource.set(to: imageSource))
                    assignments.append(Artist.Columns.imageUpdatedAt.set(to: Date()))
                }
                if let bio { assignments.append(Artist.Columns.bio.set(to: bio)) }
                if let bioSource {
                    assignments.append(Artist.Columns.bioSource.set(to: bioSource))
                    assignments.append(Artist.Columns.bioUpdatedAt.set(to: Date()))
                }

                guard !assignments.isEmpty else { return }
                assignments.append(Artist.Columns.updatedAt.set(to: Date()))

                try Artist
                    .filter(Artist.Columns.id == artistId)
                    .updateAll(db, assignments)

                if let imageData, let artist = try Artist.filter(Artist.Columns.id == artistId).fetchOne(db) {
                    ArtistArtworkStore.save(data: imageData, artistName: artist.name)
                }
            }
        } catch {
            Logger.error("Failed to update artist info for ID \(artistId): \(error)")
        }
    }

    func deleteArtistImage(artistId: Int64) {
        do {
            _ = try dbQueue.write { db in
                try Artist
                    .filter(Artist.Columns.id == artistId)
                    .updateAll(
                        db,
                        Artist.Columns.artworkData.set(to: nil),
                        Artist.Columns.imageUrl.set(to: nil),
                        Artist.Columns.imageSource.set(to: "deleted"),
                        Artist.Columns.imageUpdatedAt.set(to: Date()),
                        Artist.Columns.updatedAt.set(to: Date())
                    )
            }
        } catch {
            Logger.error("Failed to delete artist image for ID \(artistId): \(error)")
        }
    }

    func markArtistImageFetchFailed(artistId: Int64) {
        do {
            _ = try dbQueue.write { db in
                try Artist
                    .filter(Artist.Columns.id == artistId)
                    .updateAll(
                        db,
                        Artist.Columns.imageUpdatedAt.set(to: Date()),
                        Artist.Columns.updatedAt.set(to: Date())
                    )
            }
        } catch {
            Logger.error("Failed to mark artist image fetch failed for ID \(artistId): \(error)")
        }
    }

    func markArtistBioFetchFailed(artistId: Int64) {
        do {
            _ = try dbQueue.write { db in
                try Artist
                    .filter(Artist.Columns.id == artistId)
                    .updateAll(
                        db,
                        Artist.Columns.bioUpdatedAt.set(to: Date()),
                        Artist.Columns.updatedAt.set(to: Date())
                    )
            }
        } catch {
            Logger.error("Failed to mark artist bio fetch failed for ID \(artistId): \(error)")
        }
    }

    struct ArtistFetchInfo {
        let id: Int64
        let name: String
        let needsImage: Bool
        let needsBio: Bool
    }

    func getArtistsNeedingImageOrBio(periodicRefreshEnabled: Bool) -> [ArtistFetchInfo] {
        do {
            return try dbQueue.read { db in
                let sevenDaysAgo = Calendar.current.date(byAdding: .day, value: -7, to: Date()) ?? Date()
                let imageNeverAttempted = Artist.Columns.imageUpdatedAt == nil
                let bioNeverAttempted = Artist.Columns.bioUpdatedAt == nil
                // Paparazzi-prone sources must be upgraded to Deezer / TheAudioDB / album art
                // even when periodic refresh is off; curated sources only refresh periodically.
                let paparazziImage = ["musicbrainz", "tmdb", "wikipedia", "wikimedia", "wikidata"]
                    .contains(Artist.Columns.imageSource)
                let curatedImage = ["deezer", "theaudiodb"]
                    .contains(Artist.Columns.imageSource)
                let needsImage = imageNeverAttempted || paparazziImage || (
                    periodicRefreshEnabled && curatedImage && Artist.Columns.imageUpdatedAt < sevenDaysAgo.databaseValue
                )
                let needsBio = periodicRefreshEnabled
                    ? bioNeverAttempted || Artist.Columns.bioUpdatedAt < sevenDaysAgo.databaseValue
                    : bioNeverAttempted

                let rows = try Artist
                    .select(
                        Artist.Columns.id,
                        Artist.Columns.name,
                        Artist.Columns.imageSource,
                        Artist.Columns.imageUpdatedAt,
                        Artist.Columns.bioUpdatedAt
                    )
                    // INNER JOIN to require >=1 track; .distinct() collapses the
                    // per-(artist, track) rows it emits (artist with N tracks -> N rows).
                    .joining(required: Artist.tracks)
                    .distinct()
                    .filter(needsImage || needsBio)
                    .order(Artist.Columns.totalTracks.desc)
                    .asRequest(of: Row.self)
                    .fetchAll(db)

                return rows.compactMap { row in
                    guard let id: Int64 = row["id"],
                          let name: String = row["name"] else { return nil }
                    let imageSource: String? = row["image_source"]
                    let imageUpdatedAt: Date? = row["image_updated_at"]
                    let bioUpdatedAt: Date? = row["bio_updated_at"]
                    let paparazziSources = ["musicbrainz", "tmdb", "wikipedia", "wikimedia", "wikidata"]
                    let curatedSources = ["deezer", "theaudiodb"]
                    let shouldFetchImage = imageUpdatedAt == nil
                        || (imageSource.map { paparazziSources.contains($0) } == true)
                        || (
                            periodicRefreshEnabled
                            && imageSource.map { curatedSources.contains($0) } == true
                            && imageUpdatedAt.map { $0 < sevenDaysAgo } == true
                        )
                    let shouldFetchBio = bioUpdatedAt == nil || (
                        periodicRefreshEnabled && bioUpdatedAt.map { $0 < sevenDaysAgo } == true
                    )
                    return ArtistFetchInfo(
                        id: id,
                        name: name,
                        needsImage: shouldFetchImage,
                        needsBio: shouldFetchBio
                    )
                }
            }
        } catch {
            Logger.error("Failed to get artists needing image or bio: \(error)")
            return []
        }
    }

    func getArtistBio(for artistName: String) -> String? {
        do {
            return try dbQueue.read { db in
                try Artist
                    .filter(Artist.Columns.name == artistName)
                    .fetchOne(db)?
                    .bio
            }
        } catch {
            Logger.error("Failed to get artist bio: \(error)")
            return nil
        }
    }


    func updateFileProperties(_ track: inout FullTrack, at fileURL: URL) -> Bool {
        var hasChanges = false

        if let attributes = try? fileURL.resourceValues(forKeys: [.fileSizeKey, .contentModificationDateKey]) {
            if let newFileSize = attributes.fileSize.map({ Int64($0) }), newFileSize != track.fileSize {
                track.fileSize = newFileSize
                hasChanges = true
            }

            if let newDateModified = attributes.contentModificationDate, newDateModified != track.dateModified {
                track.dateModified = newDateModified
                hasChanges = true
            }
        }

        return hasChanges
    }
}
