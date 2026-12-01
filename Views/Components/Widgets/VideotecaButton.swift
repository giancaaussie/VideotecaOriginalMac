import SwiftUI
import WebKit

/// Replaces the AirPlay control. Opens the local Videoteca page in a popover.
struct VideotecaButton: View {
    @State private var isPresented = false
    @ObservedObject private var server = VideotecaServerManager.shared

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
            VideotecaPopover()
        }
        .onChange(of: isPresented) { _, open in
            if open { server.prepare() }
        }
    }
}

private struct VideotecaPopover: View {
    @ObservedObject private var server = VideotecaServerManager.shared

    var body: some View {
        ZStack {
            if server.isReady {
                VideotecaWebView(url: VideotecaServerManager.pageURL)
            } else {
                VStack(spacing: 16) {
                    ActivityAnimation(size: .medium)
                    Text(server.statusMessage ?? String(localized: "Starting Videoteca…"))
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                        .frame(maxWidth: 280)
                }
            }
        }
        .frame(width: 460, height: 720)
        .onAppear { server.prepare() }
    }
}

private struct VideotecaWebView: NSViewRepresentable {
    let url: URL

    func makeNSView(context: Context) -> WKWebView {
        let webView = WKWebView(frame: .zero)
        webView.load(URLRequest(url: url))
        return webView
    }

    func updateNSView(_ webView: WKWebView, context: Context) {}
}
