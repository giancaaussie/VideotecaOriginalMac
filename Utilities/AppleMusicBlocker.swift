import AppKit

/// Native replacement for the old `bloquear-musica.sh` (noTunes-style): force-quits Apple Music
/// (`com.apple.Music` / `com.apple.iTunes`) the instant it launches, and once at start-up.
/// Runs inside the normal app and, headless, via `Videoteca --block-apple-music` (LaunchAgent).
@MainActor
final class AppleMusicBlocker {
    static let shared = AppleMusicBlocker()
    private static let blocked: Set<String> = ["com.apple.Music", "com.apple.iTunes"]
    private var started = false

    func start() {
        guard !started else { return }
        started = true
        let center = NSWorkspace.shared.notificationCenter
        for name in [NSWorkspace.willLaunchApplicationNotification, NSWorkspace.didLaunchApplicationNotification] {
            center.addObserver(forName: name, object: nil, queue: .main) { note in
                guard let app = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication else { return }
                MainActor.assumeIsolated { Self.kill(app) }
            }
        }
        for app in NSWorkspace.shared.runningApplications { Self.kill(app) }
    }

    private static func kill(_ app: NSRunningApplication) {
        guard let id = app.bundleIdentifier, blocked.contains(id) else { return }
        app.forceTerminate()
    }

    /// Headless mode: no window, no Dock icon, event-driven (~0 % CPU). Never returns.
    static func runHeadless() -> Never {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        MainActor.assumeIsolated { AppleMusicBlocker.shared.start() }
        RunLoop.main.run()
        exit(0)
    }
}
