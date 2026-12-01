import Foundation
import GRDB

extension DatabaseManager {
    /// Newest tracks in the library, with album artwork populated for Home cards.
    func getRecentlyAddedTracks(limit: Int = 16) -> [Track] {
        do {
            return try dbQueue.read { db in
                var tracks = try applyDuplicateFilter(Track.all())
                    .order(Track.Columns.dateAdded.desc)
                    .limit(limit)
                    .fetchAll(db)
                try populateAlbumArtworkForTracks(&tracks, db: db)
                return tracks
            }
        } catch {
            Logger.error("Failed to get recently added tracks: \(error)")
            return []
        }
    }

    /// A pool of unplayed and least-recently-played tracks for the rediscover row.
    /// The view shuffles this pool with a daily/session seed so a refresh can reshuffle.
    func getRediscoverGemTracks(poolLimit: Int = 80) -> [Track] {
        do {
            return try dbQueue.read { db in
                let unplayed = try applyDuplicateFilter(Track.all())
                    .filter(Track.Columns.lastPlayedDate == nil)
                    .order(Track.Columns.dateAdded.asc)
                    .limit(poolLimit)
                    .fetchAll(db)

                let stale = try applyDuplicateFilter(Track.all())
                    .filter(Track.Columns.lastPlayedDate != nil)
                    .order(Track.Columns.lastPlayedDate.asc, Track.Columns.playCount.asc)
                    .limit(poolLimit)
                    .fetchAll(db)

                var seen = Set<Int64>()
                var merged: [Track] = []
                for track in unplayed + stale {
                    guard let id = track.trackId, seen.insert(id).inserted else { continue }
                    merged.append(track)
                }
                try populateAlbumArtworkForTracks(&merged, db: db)
                return merged
            }
        } catch {
            Logger.error("Failed to get rediscover tracks: \(error)")
            return []
        }
    }
}
