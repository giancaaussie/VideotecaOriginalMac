import Foundation
import AppKit

extension LibraryManager {
    struct MetadataSaveResult {
        var saved: Int
        var failures: [(track: Track, message: String)]
    }

    /// Writes only the provided fields to each file, then syncs videoteca.db and UI caches.
    func saveEditedMetadata(
        tracks: [Track],
        fields: MetadataTagWriter.Fields,
        artworkData: Data?
    ) async -> MetadataSaveResult {
        var result = MetadataSaveResult(saved: 0, failures: [])
        guard !fields.isEmpty else { return result }

        var payload = fields
        if payload.removeArtwork == true {
            payload.artworkBase64 = nil
        } else if let artworkData, !artworkData.isEmpty {
            payload.artworkBase64 = artworkData.base64EncodedString()
            payload.removeArtwork = nil
        }

        for track in tracks {
            do {
                try MetadataTagWriter.write(to: track.url, fields: payload)
                if let trackId = track.trackId {
                    try databaseManager.applyEditedMetadata(
                        trackId: trackId,
                        fields: payload,
                        artworkData: artworkData
                    )
                }
                result.saved += 1
            } catch {
                result.failures.append((track, error.localizedDescription))
                Logger.error("Failed to edit metadata for \(track.url.lastPathComponent): \(error)")
            }
        }

        await refreshAfterMetadataEdits()
        return result
    }

    @MainActor
    private func refreshAfterMetadataEdits() async {
        refreshLibraryCategories()
        await loadAllTracks()
        await loadEntitiesAsync()
        updateTotalCounts()
        NotificationCenter.default.post(name: .libraryDataDidChange, object: nil)
    }
}

enum MetadataImageCoder {
    static func jpegData(from data: Data, maxDimension: CGFloat = 1400) -> Data? {
        guard let image = NSImage(data: data) else { return nil }
        let size = image.size
        let longest = max(size.width, size.height)
        let scaled = longest > maxDimension ? maxDimension / longest : 1
        let target = NSSize(width: max(1, size.width * scaled), height: max(1, size.height * scaled))
        let bitmap = NSBitmapImageRep(
            bitmapDataPlanes: nil,
            pixelsWide: Int(target.width.rounded()),
            pixelsHigh: Int(target.height.rounded()),
            bitsPerSample: 8,
            samplesPerPixel: 4,
            hasAlpha: true,
            isPlanar: false,
            colorSpaceName: .deviceRGB,
            bytesPerRow: 0,
            bitsPerPixel: 0
        )
        guard let bitmap else { return nil }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
        image.draw(
            in: NSRect(origin: .zero, size: target),
            from: NSRect(origin: .zero, size: size),
            operation: .copy,
            fraction: 1
        )
        NSGraphicsContext.restoreGraphicsState()
        return bitmap.representation(using: .jpeg, properties: [.compressionFactor: 0.9])
    }
}
