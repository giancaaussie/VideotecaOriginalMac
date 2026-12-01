import AppKit
import SwiftUI

/// Cool purple used for highlights, selections, and native controls.
/// Light `#7C5CFF`, dark `#A78BFA`, from the `AccentColor` asset.
enum AppAccent {
    static var color: Color { .accentColor }

    static var nsColor: NSColor {
        NSColor(named: "AccentColor") ?? NSColor(srgbRed: 0.486, green: 0.361, blue: 1, alpha: 1)
    }
}
