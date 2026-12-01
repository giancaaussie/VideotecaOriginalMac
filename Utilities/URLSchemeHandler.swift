import Foundation

enum URLSchemeHandler {
    static func handle(_ url: URL) {
        guard url.scheme == AppInfo.urlScheme else { return }

        Logger.info("URLSchemeHandler: Received callback - \(url.scheme ?? "nil")://\(url.host ?? "nil")")
        
        switch url.host {
        case "lastfm-callback":
            AppCoordinator.shared?.scrobbleManager.handleAuthCallback(url)
        case "downloader", "giancapalooza":
            // videoteca://downloader and videoteca://giancapalooza open that section.
            NotificationCenter.default.post(name: .videotecaOpenSection, object: url.host)
        default:
            Logger.warning("URLSchemeHandler: Unknown callback - \(url.host ?? "nil")")
        }
    }
}

extension Notification.Name {
    /// Posted with "downloader" or "giancapalooza" to select that sidebar section.
    static let videotecaOpenSection = Notification.Name("VideotecaOpenSection")
}
