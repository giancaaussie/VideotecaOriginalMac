import Foundation

enum URLSchemeHandler {
    static func handle(_ url: URL) {
        guard url.scheme == AppInfo.urlScheme else { return }

        Logger.info("URLSchemeHandler: Received callback - \(url.scheme ?? "nil")://\(url.host ?? "nil")")
        
        switch url.host {
        case "lastfm-callback":
            AppCoordinator.shared?.scrobbleManager.handleAuthCallback(url)
        case "downloader", "giancapalooza", "discover", "genres":
            // videoteca://downloader, giancapalooza, discover and genres open that section.
            NotificationCenter.default.post(name: .videotecaOpenSection, object: url.host)
        case "descubrir":
            NotificationCenter.default.post(name: .videotecaOpenSection, object: "discover")
        case "generos", "géneros":
            NotificationCenter.default.post(name: .videotecaOpenSection, object: "genres")
        case "refrescar", "refresh":
            // videoteca://refrescar: rescan the music folders (the Downloader calls it after new songs or trash).
            Task { @MainActor in
                guard let library = AppCoordinator.shared?.libraryManager, !library.isScanning else { return }
                library.refreshLibrary()
            }
        default:
            Logger.warning("URLSchemeHandler: Unknown callback - \(url.host ?? "nil")")
        }
    }
}

extension Notification.Name {
    /// Posted with "downloader", "giancapalooza", "discover" or "genres" to select that sidebar section.
    static let videotecaOpenSection = Notification.Name("VideotecaOpenSection")
}
