import AppKit
import WebKit

/// Shared source of truth for the tracks currently selected in any list or table.
/// Updated immediately on click / multi-select so ⌘⌫ can read it regardless of SwiftUI focus.
@MainActor
final class TrackSelectionStore {
    static let shared = TrackSelectionStore()
    private(set) var tracks: [Track] = []
    private init() {}

    func set(_ tracks: [Track]) {
        self.tracks = tracks
    }

    /// Drops the selection when the list that owns it leaves the screen, so ⌘⌫ never
    /// targets tracks the user can no longer see (for example after switching to Descubrir).
    func clear(ifOwnedBy visibleTracks: [Track]) {
        guard !tracks.isEmpty else { return }
        let visible = Set(visibleTracks.map(Self.key))
        if tracks.allSatisfy({ visible.contains(Self.key($0)) }) {
            tracks = []
        }
    }

    /// Forgets tracks that were just moved to the Trash.
    func remove(_ removed: [Track]) {
        let gone = Set(removed.map(Self.key))
        tracks.removeAll { gone.contains(Self.key($0)) }
    }

    private static func key(_ track: Track) -> String {
        track.trackId.map { "id:\($0)" } ?? "path:\(track.url.path)"
    }
}

/// App-wide ⌘⌫ handler. SwiftUI `.onKeyPress` and menu `keyboardShortcut` often never
/// fire when focus sits inside a native `Table` / `NSTableView`, which is why the
/// shortcut appeared broken. This local monitor sees the key regardless of focus.
final class TrackTrashKeyMonitor {
    static let shared = TrackTrashKeyMonitor()

    private var monitor: Any?

    private static let deleteKey: UInt16 = 51
    private static let forwardDeleteKey: UInt16 = 117

    private init() {}

    func install() {
        guard monitor == nil else { return }
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            self?.handle(event) ?? event
        }
        // Show ⌘⌫ on the Tema menu item without letting SwiftUI register a
        // competing .keyboardShortcut (which would steal the key from Search).
        scheduleMenuKeyEquivalent(retries: 20)
    }

    func uninstall() {
        if let monitor {
            NSEvent.removeMonitor(monitor)
            self.monitor = nil
        }
    }

    private func handle(_ event: NSEvent) -> NSEvent? {
        guard isCommandDelete(event) else { return event }
        if shouldPassThrough(event) { return event }

        let tracks = currentSelection()
        guard !tracks.isEmpty else { return event }

        // Present synchronously on the main actor so the single-flight guard
        // is set before any menu / onKeyPress handler can run.
        presentConfirmation(tracks)
        return nil
    }


    private func scheduleMenuKeyEquivalent(retries: Int) {
        let work = { [weak self] in
            guard let self else { return }
            if self.applyMenuKeyEquivalent(enabled: true) { return }
            if retries > 0 {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
                    self.scheduleMenuKeyEquivalent(retries: retries - 1)
                }
            }
        }
        if Thread.isMainThread {
            work()
        } else {
            DispatchQueue.main.async(execute: work)
        }
    }

    @discardableResult
    private func applyMenuKeyEquivalent(enabled: Bool) -> Bool {
        let apply = { () -> Bool in
            guard let mainMenu = NSApp.mainMenu else { return false }
            for menu in mainMenu.items {
                guard let submenu = menu.submenu else { continue }
                for item in submenu.items where item.title.hasPrefix("Mover a la Papelera") {
                    if enabled {
                        item.keyEquivalent = "\u{8}"
                        item.keyEquivalentModifierMask = .command
                    } else {
                        item.keyEquivalent = ""
                    }
                    return true
                }
            }
            return false
        }
        if Thread.isMainThread {
            return apply()
        }
        var result = false
        DispatchQueue.main.sync { result = apply() }
        return result
    }

    private func presentConfirmation(_ tracks: [Track]) {
        let run = {
            MainActor.assumeIsolated {
                AppCoordinator.shared?.libraryManager.confirmAndTrashTracks(tracks)
            }
        }
        if Thread.isMainThread {
            run()
        } else {
            DispatchQueue.main.sync(execute: run)
        }
    }

    private func isCommandDelete(_ event: NSEvent) -> Bool {
        guard event.keyCode == Self.deleteKey || event.keyCode == Self.forwardDeleteKey else {
            return false
        }
        let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask)
        guard flags.contains(.command) else { return false }
        if flags.contains(.option) || flags.contains(.control) { return false }
        return true
    }

    private func shouldPassThrough(_ event: NSEvent) -> Bool {
        if NSApp.modalWindow != nil { return true }

        guard let keyWindow = NSApp.keyWindow else { return true }
        if keyWindow.attachedSheet != nil || !keyWindow.sheets.isEmpty { return true }

        if let main = mainWindowIfAvailable(), keyWindow != main {
            return true
        }

        if isEditingText(in: keyWindow.firstResponder) {
            // Temporarily drop the menu key equivalent so ⌘⌫ reaches the
            // field (delete-to-start-of-line / delete character) instead of
            // the Tema menu.
            applyMenuKeyEquivalent(enabled: false)
            DispatchQueue.main.async { [weak self] in
                self?.applyMenuKeyEquivalent(enabled: true)
            }
            return true
        }
        if isWebContent(keyWindow.firstResponder) { return true }
        return false
    }

    private func isEditingText(in responder: NSResponder?) -> Bool {
        var current = responder
        while let responder = current {
            if responder is NSTextView || responder is NSText {
                return true
            }
            if let textField = responder as? NSTextField, textField.isEditable {
                return true
            }
            current = responder.nextResponder
        }
        return false
    }

    private func isWebContent(_ responder: NSResponder?) -> Bool {
        var current = responder
        while let responder = current {
            if responder is WKWebView { return true }
            let name = NSStringFromClass(type(of: responder))
            if name.contains("WK") { return true }
            current = responder.nextResponder
        }
        return false
    }


    /// `WindowManager` is `@MainActor`; local key monitors run on the main thread.
    private func mainWindowIfAvailable() -> NSWindow? {
        if Thread.isMainThread {
            return MainActor.assumeIsolated { WindowManager.shared.mainWindow }
        }
        var window: NSWindow?
        DispatchQueue.main.sync {
            window = WindowManager.shared.mainWindow
        }
        return window
    }

    private func currentSelection() -> [Track] {
        if Thread.isMainThread {
            return MainActor.assumeIsolated { TrackSelectionStore.shared.tracks }
        }
        var tracks: [Track] = []
        DispatchQueue.main.sync {
            tracks = TrackSelectionStore.shared.tracks
        }
        return tracks
    }
}
