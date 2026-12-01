import SwiftUI

/// Replaces the AirPlay control. Opens the native Downloader in a popover.
struct VideotecaButton: View {
    @State private var isPresented = false

    var body: some View {
        Button {
            isPresented.toggle()
        } label: {
            Image(systemName: "sparkles.rectangle.stack")
                .font(.system(size: 14, weight: .medium))
        }
        .buttonStyle(.plain)
        .help("Videoteca")
        .popover(isPresented: $isPresented, arrowEdge: .bottom) {
            VideotecaDownloaderView(isActive: isPresented, compact: true)
                .frame(width: 460, height: 720)
        }
    }
}
