import AppKit

// Bloqueador: headless helper (noTunes-style) bundled inside 🌌 Videoteca Original.app.
// Force-quits Apple Music (com.apple.Music / com.apple.iTunes) the instant it launches.
// Event-driven, no window, no Dock icon. Launched by ~/Library/LaunchAgents/cl.gianca.bloquear-musica.plist.
// It is a separate bundle id so macOS can still open the real app while it runs.
let blocked: Set<String> = ["com.apple.Music", "com.apple.iTunes"]
func kill(_ app: NSRunningApplication) {
    if let id = app.bundleIdentifier, blocked.contains(id) { app.forceTerminate() }
}
let app = NSApplication.shared
app.setActivationPolicy(.prohibited)
let center = NSWorkspace.shared.notificationCenter
for name in [NSWorkspace.willLaunchApplicationNotification, NSWorkspace.didLaunchApplicationNotification] {
    center.addObserver(forName: name, object: nil, queue: .main) { note in
        if let a = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication { kill(a) }
    }
}
NSWorkspace.shared.runningApplications.forEach(kill)
RunLoop.main.run()
