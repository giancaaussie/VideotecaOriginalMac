import SwiftUI
import WebKit

/// Embeds Videoteca Downloader in the main pane, themed to match the player.
struct VideotecaDownloaderView: View {
    @ObservedObject private var server = VideotecaServerManager.shared

    var body: some View {
        ZStack {
            if server.isReady {
                VideotecaDownloaderWebView(url: VideotecaServerManager.pageURL)
            } else {
                VStack(spacing: 16) {
                    ActivityAnimation(size: .medium)
                    Text(server.statusMessage ?? String(localized: "Abriendo Downloader…"))
                        .font(.system(size: 14, weight: .medium))
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                        .frame(maxWidth: 320)
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .onAppear { server.prepare() }
    }
}

private struct VideotecaDownloaderWebView: NSViewRepresentable {
    let url: URL

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    func makeNSView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        let webView = WKWebView(frame: .zero, configuration: config)
        webView.navigationDelegate = context.coordinator
        webView.setValue(false, forKey: "drawsBackground")
        webView.underPageBackgroundColor = .clear
        if #available(macOS 13.3, *) {
            webView.isInspectable = false
        }
        webView.load(URLRequest(url: url))
        return webView
    }

    func updateNSView(_ webView: WKWebView, context: Context) {}

    final class Coordinator: NSObject, WKNavigationDelegate {
        func webView(
            _ webView: WKWebView,
            decidePolicyFor navigationAction: WKNavigationAction,
            decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
        ) {
            guard let url = navigationAction.request.url else {
                decisionHandler(.allow)
                return
            }

            if url.host == "127.0.0.1" || url.scheme == "about" || url.scheme == "blob" {
                decisionHandler(.allow)
                return
            }

            if url.scheme == "http" || url.scheme == "https" {
                NSWorkspace.shared.open(url)
                decisionHandler(.cancel)
                return
            }

            decisionHandler(.allow)
        }
    }
}
