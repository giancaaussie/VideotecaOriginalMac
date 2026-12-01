import Foundation
import GRDB

extension DatabaseManager {
    /// Updates one track's tags in the database and rebuilds artist / album / genre links.
    func applyEditedMetadata(
        trackId: Int64,
        fields: MetadataTagWriter.Fields,
        artworkData: Data?
    ) throws {
        try dbQueue.write { db in
            guard var track = try FullTrack
                .filter(FullTrack.Columns.trackId == trackId)
                .fetchOne(db) else {
                throw DatabaseError.invalidTrackId
            }

            if let title = fields.title {
                track.title = title.isEmpty ? track.url.deletingPathExtension().lastPathComponent : title
            }
            if let artist = fields.artist {
                track.artist = artist.isEmpty ? "Unknown Artist" : artist
            }
            if let album = fields.album {
                track.album = album.isEmpty ? "Unknown Album" : album
            }
            if let albumArtist = fields.albumArtist {
                track.albumArtist = albumArtist.isEmpty ? nil : albumArtist
            }
            if let genre = fields.genre {
                track.genre = genre.isEmpty ? "Unknown Genre" : genre
            }
            if let year = fields.year {
                track.year = year.isEmpty ? "Unknown Year" : year
            }
            if let trackNumber = fields.trackNumber {
                track.trackNumber = trackNumber
            }
            track.dateModified = Date()

            try processTrackAlbum(&track, in: db)

            if fields.removeArtwork == true {
                track.trackArtworkData = nil
                if let albumId = track.albumId {
                    try Album
                        .filter(Album.Columns.id == albumId)
                        .updateAll(
                            db,
                            Album.Columns.artworkData.set(to: nil as Data?),
                            Album.Columns.updatedAt.set(to: Date())
                        )
                }
            } else if let artworkData, !artworkData.isEmpty {
                if let albumId = track.albumId {
                    try updateAlbumArtwork(
                        albumId,
                        artworkData: artworkData,
                        replacingExisting: true,
                        in: db
                    )
                    track.trackArtworkData = nil
                } else {
                    track.trackArtworkData = artworkData
                }
            }

            try track.update(db)

            guard let savedId = track.trackId else {
                throw DatabaseError.invalidTrackId
            }

            try TrackArtist
                .filter(TrackArtist.Columns.trackId == savedId)
                .deleteAll(db)
            try TrackGenre
                .filter(TrackGenre.Columns.trackId == savedId)
                .deleteAll(db)

            try processTrackArtists(track, in: db)
            try processTrackGenres(track, in: db)

            try db.execute(sql: "DELETE FROM albums WHERE NOT EXISTS (SELECT 1 FROM tracks WHERE tracks.album_id = albums.id)")
            try db.execute(
                sql: """
                DELETE FROM artists
                WHERE NOT EXISTS (SELECT 1 FROM track_artists WHERE track_artists.artist_id = artists.id)
                  AND NOT EXISTS (SELECT 1 FROM album_artists WHERE album_artists.artist_id = artists.id)
                """
            )
            try db.execute(sql: "DELETE FROM genres WHERE NOT EXISTS (SELECT 1 FROM track_genres WHERE track_genres.genre_id = genres.id)")
            try updateEntityStats(in: db)
        }
    }
}
