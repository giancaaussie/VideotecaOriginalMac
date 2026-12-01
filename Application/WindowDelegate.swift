//
// WindowDelegate class
//
// This class handles app window management based on user settings
//

import AppKit

@MainActor
class WindowDelegate: NSObject, NSWindowDelegate {
    /// When Giancapalooza is showing, keep the window wide enough for a full-height 2:3 poster
    /// plus the concerts list, so the poster never gets letterboxed top and bottom.
    var isGiancapaloozaActive = false

    private static let playerBarHeight: CGFloat = 110
    private static let concertsListMinWidth: CGFloat = 360
    private static let splitDividerWidth: CGFloat = 8

    func windowWillResize(_ sender: NSWindow, to frameSize: NSSize) -> NSSize {
        guard isGiancapaloozaActive else { return frameSize }
        return constrainedGiancapaloozaSize(for: sender, proposed: frameSize)
    }

    func enforceGiancapaloozaSizeIfNeeded() {
        guard isGiancapaloozaActive, let window = WindowManager.shared.mainWindow ?? NSApp.keyWindow else { return }
        let needed = constrainedGiancapaloozaSize(for: window, proposed: window.frame.size)
        guard needed.width > window.frame.width + 0.5 else { return }

        var frame = window.frame
        frame.size.width = needed.width
        if let screen = window.screen ?? NSScreen.main {
            let visible = screen.visibleFrame
            if frame.width > visible.width {
                frame.size.width = visible.width
                frame.origin.x = visible.minX
            } else if frame.maxX > visible.maxX {
                frame.origin.x = max(visible.minX, visible.maxX - frame.width)
            }
        }
        window.setFrame(frame, display: true, animate: true)
    }

    private func constrainedGiancapaloozaSize(for window: NSWindow, proposed: NSSize) -> NSSize {
        let contentRect = window.contentRect(forFrameRect: NSRect(origin: .zero, size: proposed))
        let contentHeight = max(0, contentRect.height - Self.playerBarHeight)
        let stored = UserDefaults.standard.double(forKey: "leftSidebarSplitPosition")
        let sidebarWidth = stored > 0 ? CGFloat(stored) : SplitViewConstants.leftSidebarDefaultWidth
        let minWidth = sidebarWidth + Self.splitDividerWidth + Self.concertsListMinWidth + contentHeight * (2.0 / 3.0)
        var size = proposed
        size.width = max(size.width, minWidth, 1100)
        size.height = max(size.height, 600)
        if let screen = window.screen ?? NSScreen.main {
            size.width = min(size.width, screen.visibleFrame.width)
        }
        return size
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        // Save playback state when window closes
        AppCoordinator.shared?.savePlaybackState()

        // If menubar mode is enabled, hide instead of close
        if UserDefaults.standard.bool(forKey: "closeToMenubar") {
            Logger.info("Menubar mode enabled - hiding window instead of closing")

            // Hide the window
            sender.orderOut(nil)
            DispatchQueue.main.async {
                WindowManager.shared.playbackWindowVisibilityDidChange()
            }

            // Hide dock icon after a short delay
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) {
                Logger.info("Hiding dock icon...")
                NSApp.setActivationPolicy(.accessory)
            }

            // Prevent actual close
            return false
        }

        // Normal close if menubar mode is disabled
        DispatchQueue.main.async {
            WindowManager.shared.playbackWindowVisibilityDidChange()
        }
        return true
    }

    func windowDidBecomeKey(_ notification: Notification) {
        WindowManager.shared.playbackWindowVisibilityDidChange()
    }

    func windowDidMiniaturize(_ notification: Notification) {
        WindowManager.shared.playbackWindowVisibilityDidChange()
    }

    func windowDidDeminiaturize(_ notification: Notification) {
        WindowManager.shared.playbackWindowVisibilityDidChange()
    }
}
