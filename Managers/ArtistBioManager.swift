//
//  ArtistBioManager.swift
//  Petrichor
//
//  Fetches artist portraits from curated music sources (Deezer, TheAudioDB)
//  with a local album-art fallback, and bios from Last.fm, then stores them
//  in the database. Paparazzi-prone sources (TMDB, Wikimedia, Wikipedia,
//  Wikidata, MusicBrainz images) are not used for photos.
//

import Foundation

class ArtistBioManager {
    // MARK: - Singleton

    static let shared = ArtistBioManager()

    /// Minimum image size in bytes to filter out placeholder/silhouette images
    private static let minimumImageSize = 15_000

    // MARK: - Constants

    private enum Deezer {
        static let searchURL = "https://api.deezer.com/search/artist"
        static let rateLimitDelay: TimeInterval = 0.25
    }

    private enum TheAudioDB {
        static let searchURL = "https://www.theaudiodb.com/api/v1/json/2/search.php"
        static let rateLimitDelay: TimeInterval = 0.4
    }

    private enum LastFM {
        static let apiBaseURL = "https://ws.audioscrobbler.com/2.0/"
        static let rateLimitDelay: TimeInterval = 0.25
    }

    private enum UserDefaultsKeys {
        static let artistInfoFetchEnabled = "artistInfoFetchEnabled"
        static let artistInfoPeriodicRefreshEnabled = "artistInfoPeriodicRefreshEnabled"
    }

    // MARK: - Properties

    private var fetchTask: Task<Void, Never>?
    private var lastDeezerRequest: Date?
    private var lastAudioDBRequest: Date?
    private var lastLastFMRequest: Date?

    private var lastfmApiKey: String? {
        Bundle.main.object(forInfoDictionaryKey: "LASTFM_API_KEY") as? String
    }

    var isArtistInfoFetchEnabled: Bool {
        UserDefaults.standard.bool(forKey: UserDefaultsKeys.artistInfoFetchEnabled)
    }

    private var isPeriodicRefreshEnabled: Bool {
        UserDefaults.standard.bool(forKey: UserDefaultsKeys.artistInfoPeriodicRefreshEnabled)
    }

    // MARK: - Initialization

    private init() {}

    // MARK: - Types

    struct ImageResult {
        let imageData: Data
        let imageUrl: String
        let source: String
    }

    private enum FetchOutcome<Value> {
        case notRequested
        case found(Value)
        case missing
        case transientFailure

        var value: Value? {
            guard case .found(let value) = self else { return nil }
            return value
        }

        var isMissing: Bool {
            if case .missing = self { return true }
            return false
        }

        var isTransientFailure: Bool {
            if case .transientFailure = self { return true }
            return false
        }
    }

    // MARK: - Public Methods

    func fetchMissingArtistImages(using libraryManager: LibraryManager) {
        fetchTask?.cancel()

        let databaseManager = libraryManager.databaseManager

        fetchTask = Task.detached(priority: .utility) { [weak self] in
            guard let self else { return }
            guard self.isArtistInfoFetchEnabled else {
                Logger.info("Artist info fetching is disabled")
                return
            }

            let artists = databaseManager.getArtistsNeedingImageOrBio(
                periodicRefreshEnabled: self.isPeriodicRefreshEnabled
            )
            guard !artists.isEmpty else {
                Logger.info("No artists need fetching")
                return
            }

            Logger.info("Starting fetch for \(artists.count) artists")

            var pendingUpdates: [(name: String, artworkData: Data)] = []
            var lastUIUpdate = Date.distantPast
            let uiUpdateInterval: TimeInterval = 2

            // Stop a doomed run (offline / APIs down) instead of timing out on every
            // artist. The list is popular-first, so a long run yielding neither image
            // nor bio means "offline", not "no data exists".
            let maxConsecutiveFailures = 10
            var consecutiveFailures = 0
            var stoppedEarly = false

            // Full (image+bio) misses deferred until we can tell "offline" from "no
            // data": a success or finishing the whole list stamps them; any early exit
            // (offline breaker or cancel) drops them so a later refresh retries them.
            var deferredFullMisses: [Int64] = []
            func flushDeferredFailures() {
                for artistId in deferredFullMisses {
                    databaseManager.markArtistImageFetchFailed(artistId: artistId)
                    databaseManager.markArtistBioFetchFailed(artistId: artistId)
                }
                deferredFullMisses.removeAll()
            }

            for artist in artists {
                guard !Task.isCancelled, self.isArtistInfoFetchEnabled else {
                    Logger.info("Fetch stopped")
                    stoppedEarly = true
                    break
                }

                // Fetch image and bio, then write once
                Logger.info("Fetching info for '\(artist.name)' (image: \(artist.needsImage), bio: \(artist.needsBio))")
                let imageOutcome: FetchOutcome<ImageResult> = artist.needsImage
                    ? await self.fetchArtistImage(name: artist.name, artistId: artist.id, databaseManager: databaseManager)
                    : .notRequested
                let bioOutcome: FetchOutcome<String> = artist.needsBio
                    ? await self.fetchArtistBio(name: artist.name)
                    : .notRequested
                let imageResult = imageOutcome.value
                let bio = bioOutcome.value

                // A cancel mid-fetch surfaces as nil results; bail before treating them
                // as misses so we don't stamp an interrupted artist as failed.
                if Task.isCancelled {
                    stoppedEarly = true
                    break
                }

                if let imageResult,
                   let compressed = ImageUtils.compressImage(from: imageResult.imageData, source: "ArtistBioManager/\(imageResult.source)") {
                    let source = imageResult.source.components(separatedBy: " – ").first ?? imageResult.source
                    databaseManager.updateArtistInfo(
                        artistId: artist.id,
                        imageData: compressed,
                        imageUrl: imageResult.imageUrl,
                        imageSource: source,
                        bio: bio,
                        bioSource: bio != nil ? "last.fm" : nil
                    )
                    pendingUpdates.append((name: artist.name, artworkData: compressed))
                } else if let bio {
                    databaseManager.updateArtistInfo(artistId: artist.id, bio: bio, bioSource: "last.fm")
                }

                // A miss = an attempted fetch that got an empty remote response.
                // (A downloaded image that fails local compression is not a miss; it
                // stays unstamped so it retries rather than being skipped for 7 days.)
                let imageMiss = imageOutcome.isMissing
                let bioMiss = bioOutcome.isMissing
                let transientFailure = imageOutcome.isTransientFailure || bioOutcome.isTransientFailure

                if imageResult != nil || bio != nil {
                    // Got data, so we're online: flush deferred full misses (genuine),
                    // stamp this artist's own miss, reset the breaker.
                    flushDeferredFailures()
                    if imageMiss { databaseManager.markArtistImageFetchFailed(artistId: artist.id) }
                    if bioMiss { databaseManager.markArtistBioFetchFailed(artistId: artist.id) }
                    consecutiveFailures = 0
                } else if transientFailure {
                    let shouldStop = self.handleTransientFailure(
                        imageMissing: imageMiss,
                        bioMissing: bioMiss,
                        artistId: artist.id,
                        databaseManager: databaseManager,
                        consecutiveFailures: &consecutiveFailures,
                        limit: maxConsecutiveFailures
                    )
                    if shouldStop {
                        Logger.warning("Stopping artist fetch after \(maxConsecutiveFailures) consecutive failures (likely offline)")
                        stoppedEarly = true
                        break
                    }
                } else if imageMiss && bioMiss {
                    let shouldStop = self.handleFullMiss(
                        artistId: artist.id,
                        databaseManager: databaseManager,
                        deferredFullMisses: &deferredFullMisses,
                        consecutiveFailures: &consecutiveFailures,
                        limit: maxConsecutiveFailures
                    )
                    if shouldStop {
                        Logger.warning("Stopping artist fetch after \(maxConsecutiveFailures) consecutive failures (likely offline)")
                        stoppedEarly = true
                        break
                    }
                } else {
                    // Only one field was attempted and authoritatively returned nothing
                    // (e.g. no Last.fm bio exists, or no Last.fm key): a genuine miss,
                    // not evidence of offline. Stamp it; leave the breaker untouched.
                    if imageMiss { databaseManager.markArtistImageFetchFailed(artistId: artist.id) }
                    if bioMiss { databaseManager.markArtistBioFetchFailed(artistId: artist.id) }
                }

                // Flush pending UI updates every 2 seconds
                if !pendingUpdates.isEmpty && Date().timeIntervalSince(lastUIUpdate) >= uiUpdateInterval {
                    await self.flushUIUpdates(pendingUpdates, using: libraryManager)
                    pendingUpdates.removeAll()
                    lastUIUpdate = Date()
                }
            }

            // Stamp trailing full misses only if we finished the whole list; any early
            // exit (offline or cancel) leaves them for a later retry.
            if !stoppedEarly { flushDeferredFailures() }

            // Flush remaining updates
            if !pendingUpdates.isEmpty {
                await self.flushUIUpdates(pendingUpdates, using: libraryManager)
            }

            Logger.info("Finished fetch")
        }
    }

    /// Search curated music sources for artist portraits (used by the image picker sheet).
    func searchAllImages(for artistName: String) async -> [ImageResult] {
        async let deezerResults = (try? searchDeezerImages(name: artistName)) ?? []
        async let audioDBResults = (try? searchAudioDBImages(name: artistName)) ?? []
        return await deezerResults + audioDBResults
    }

    // MARK: - Private: Image Fetch

    /// Curated portraits first: Deezer press photos, then TheAudioDB, then the
    /// artist's own album art. No TMDB / Wikimedia / Wikipedia / MusicBrainz images.
    private func fetchArtistImage(
        name: String,
        artistId: Int64,
        databaseManager: DatabaseManager
    ) async -> FetchOutcome<ImageResult> {
        var hadTransientFailure = false

        let attempts: [(String, () async throws -> ImageResult?)] = [
            ("Deezer", { try await self.searchDeezerImages(name: name, limit: 5).first }),
            ("TheAudioDB", { try await self.searchAudioDBImages(name: name).first })
        ]

        for (source, attempt) in attempts {
            if Task.isCancelled { return .transientFailure }
            do {
                if let result = try await attempt() {
                    return .found(result)
                }
            } catch {
                if isCancellation(error) { return .transientFailure }
                hadTransientFailure = true
                Logger.error("\(source) error for '\(name)': \(error.localizedDescription)")
            }
        }

        if let artwork = databaseManager.representativeAlbumArtwork(forArtistId: artistId), !artwork.isEmpty {
            return .found(ImageResult(imageData: artwork, imageUrl: "library://album", source: "library"))
        }

        return hadTransientFailure ? .transientFailure : .missing
    }

    // MARK: - Deezer

    private func searchDeezerImages(name: String, limit: Int = 3) async throws -> [ImageResult] {
        await waitForRateLimit(lastRequest: &lastDeezerRequest, delay: Deezer.rateLimitDelay)

        guard var components = URLComponents(string: Deezer.searchURL) else { return [] }
        components.queryItems = [
            URLQueryItem(name: "q", value: name),
            URLQueryItem(name: "limit", value: String(max(limit, 5)))
        ]
        guard let url = components.url else { return [] }

        let json = try await fetchJSONObject(from: url)
        let artists = json["data"] as? [[String: Any]] ?? []
        let ranked = artists.sorted { deezerMatchScore(query: name, artist: $0) > deezerMatchScore(query: name, artist: $1) }

        var images: [ImageResult] = []
        for artist in ranked {
            guard let resultName = artist["name"] as? String, isNameMatch(query: name, result: resultName) else { continue }
            let picture = (artist["picture_xl"] as? String) ?? (artist["picture_big"] as? String)
            guard let picture, !isDeezerPlaceholder(picture) else { continue }
            if let imageData = try await downloadImageData(from: picture) {
                images.append(ImageResult(imageData: imageData, imageUrl: picture, source: "deezer"))
                if images.count == limit { break }
            }
        }
        return images
    }

    private func deezerMatchScore(query: String, artist: [String: Any]) -> Int {
        let result = (artist["name"] as? String) ?? ""
        if normalizedArtistKey(result) == normalizedArtistKey(query) { return 3 }
        return 0
    }

    /// Deezer's blank silhouette uses an empty MD5 between the slashes
    /// (`/images/artist//1000x1000-...`). The `-000000-80-0-0` suffix is present
    /// on every Deezer image URL and must not be treated as a placeholder.
    private func isDeezerPlaceholder(_ url: String) -> Bool {
        if let range = url.range(of: "/images/artist/") {
            let remainder = url[range.upperBound...]
            if remainder.hasPrefix("/") { return true }
        }
        return url.contains("/images/artist//")
    }

    // MARK: - TheAudioDB

    private func searchAudioDBImages(name: String) async throws -> [ImageResult] {
        await waitForRateLimit(lastRequest: &lastAudioDBRequest, delay: TheAudioDB.rateLimitDelay)

        guard var components = URLComponents(string: TheAudioDB.searchURL) else { return [] }
        components.queryItems = [URLQueryItem(name: "s", value: name)]
        guard let url = components.url else { return [] }

        let json = try await fetchJSONObject(from: url)
        guard let artists = json["artists"] as? [[String: Any]] else { return [] }

        var images: [ImageResult] = []
        for artist in artists {
            guard let resultName = artist["strArtist"] as? String, isNameMatch(query: name, result: resultName) else { continue }
            let picture = nonEmpty(artist["strArtistThumb"]) ?? nonEmpty(artist["strArtistCutout"])
            guard let picture, let imageData = try await downloadImageData(from: picture) else { continue }
            images.append(ImageResult(imageData: imageData, imageUrl: picture, source: "theaudiodb"))
            break
        }
        return images
    }

    private func nonEmpty(_ value: Any?) -> String? {
        guard let string = value as? String, !string.isEmpty else { return nil }
        return string
    }

    private func fetchJSONObject(from url: URL) async throws -> [String: Any] {
        var request = URLRequest(url: url)
        request.timeoutInterval = 8
        request.setValue(AppInfo.userAgent, forHTTPHeaderField: "User-Agent")
        let (data, response) = try await AppInfo.urlSession.data(for: request)
        guard let http = response as? HTTPURLResponse, http.statusCode == 200,
              let json = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw URLError(.badServerResponse)
        }
        return json
    }

    // MARK: - Last.fm Bio

    private func fetchArtistBio(name: String) async -> FetchOutcome<String> {
        guard let apiKey = lastfmApiKey, !apiKey.isEmpty else { return .missing }

        await waitForRateLimit(lastRequest: &lastLastFMRequest, delay: LastFM.rateLimitDelay)

        guard var components = URLComponents(string: LastFM.apiBaseURL) else { return .missing }
        components.queryItems = [
            URLQueryItem(name: "method", value: "artist.getinfo"),
            URLQueryItem(name: "artist", value: name),
            URLQueryItem(name: "api_key", value: apiKey),
            URLQueryItem(name: "format", value: "json")
        ]

        guard let url = components.url else { return .missing }

        do {
            var request = URLRequest(url: url)
            request.setValue(AppInfo.userAgent, forHTTPHeaderField: "User-Agent")

            let (data, response) = try await AppInfo.urlSession.data(for: request)
            guard let httpResponse = response as? HTTPURLResponse,
                  httpResponse.statusCode == 200 else {
                throw URLError(.badServerResponse)
            }

            guard let json = try JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let artist = json["artist"] as? [String: Any],
                  let bio = artist["bio"] as? [String: Any],
                  let content = bio["summary"] as? String else {
                return .missing
            }

            // Last.fm appends a "Read more" link in HTML
            let cleaned = content
                .replacingOccurrences(of: "<a href=\".*?\">.*?</a>", with: "", options: .regularExpression)
                .trimmingCharacters(in: .whitespacesAndNewlines)

            return cleaned.isEmpty ? .missing : .found(cleaned)
        } catch {
            if isCancellation(error) { return .transientFailure }
            Logger.error("Last.fm bio error for '\(name)': \(error.localizedDescription)")
            return .transientFailure
        }
    }

    // MARK: - UI Updates

    private func flushUIUpdates(
        _ updates: [(name: String, artworkData: Data)],
        using libraryManager: LibraryManager
    ) async {
        await MainActor.run {
            for update in updates {
                libraryManager.updateArtistEntityArtwork(name: update.name, artworkData: update.artworkData)
            }
        }
    }

    // MARK: - Helpers

    private func handleFullMiss(
        artistId: Int64,
        databaseManager: DatabaseManager,
        deferredFullMisses: inout [Int64],
        consecutiveFailures: inout Int,
        limit: Int
    ) -> Bool {
        if isPeriodicRefreshEnabled {
            deferredFullMisses.append(artistId)
        } else {
            databaseManager.markArtistImageFetchFailed(artistId: artistId)
            databaseManager.markArtistBioFetchFailed(artistId: artistId)
        }
        consecutiveFailures += 1
        return consecutiveFailures >= limit
    }

    private func handleTransientFailure(
        imageMissing: Bool,
        bioMissing: Bool,
        artistId: Int64,
        databaseManager: DatabaseManager,
        consecutiveFailures: inout Int,
        limit: Int
    ) -> Bool {
        if imageMissing { databaseManager.markArtistImageFetchFailed(artistId: artistId) }
        if bioMissing { databaseManager.markArtistBioFetchFailed(artistId: artistId) }
        consecutiveFailures += 1
        return consecutiveFailures >= limit
    }

    /// A cancelled URLSession request throws `URLError.cancelled`, not `CancellationError`,
    /// so the fetch task being restarted/cancelled would otherwise log as an error.
    private func isCancellation(_ error: Error) -> Bool {
        if error is CancellationError { return true }
        if let urlError = error as? URLError, urlError.code == .cancelled { return true }
        return false
    }

    private func downloadImageData(from urlString: String) async throws -> Data? {
        guard let url = URL(string: urlString) else { return nil }
        let (data, response) = try await AppInfo.urlSession.data(from: url)
        guard let httpResponse = response as? HTTPURLResponse,
              httpResponse.statusCode == 200 else { throw URLError(.badServerResponse) }
        return data.count >= Self.minimumImageSize ? data : nil
    }

    /// Exact match after folding case, diacritics, punctuation, and a leading "the".
    /// Avoids "Pink" matching "Pink Floyd" or Deezer's related-artist suggestions.
    private func isNameMatch(query: String, result: String) -> Bool {
        normalizedArtistKey(query) == normalizedArtistKey(result)
    }

    private func normalizedArtistKey(_ name: String) -> String {
        let folded = name.folding(options: [.diacriticInsensitive, .caseInsensitive], locale: .current)
            .lowercased()
        let scalars = folded.unicodeScalars.map { CharacterSet.alphanumerics.contains($0) ? Character($0) : " " }
        var key = String(scalars)
            .split(whereSeparator: { $0.isWhitespace })
            .joined(separator: " ")
        if key.hasPrefix("the ") {
            key = String(key.dropFirst(4))
        }
        return key
    }

    // MARK: - Rate Limiting

    private func waitForRateLimit(lastRequest: inout Date?, delay: TimeInterval) async {
        if let last = lastRequest {
            let elapsed = Date().timeIntervalSince(last)
            let waitTime = delay - elapsed
            if waitTime > 0 {
                try? await Task.sleep(nanoseconds: UInt64(waitTime * 1_000_000_000))
            }
        }
        lastRequest = Date()
    }
}
