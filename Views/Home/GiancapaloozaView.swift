import SwiftUI
import WebKit

/// Embeds Giancapalooza in Videoteca's main pane, themed to match the player.
struct GiancapaloozaView: View {
    @ObservedObject private var server = GiancapaloozaServerManager.shared

    var body: some View {
        ZStack {
            if server.isReady {
                GiancapaloozaWebView(url: GiancapaloozaServerManager.pageURL)
            } else {
                VStack(spacing: 16) {
                    ActivityAnimation(size: .medium)
                    Text(server.statusMessage ?? String(localized: "Abriendo Giancapalooza…"))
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

private struct GiancapaloozaWebView: NSViewRepresentable {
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

        func webView(
            _ webView: WKWebView,
            didFailProvisionalNavigation navigation: WKNavigation!,
            withError error: Error
        ) {
            recover(after: error)
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            recover(after: error)
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            webView.reload()
        }

        private func recover(after error: Error) {
            let nsError = error as NSError
            // Ignore cancelled loads (e.g. a quick re-navigation); recover on real failures.
            if nsError.domain == NSURLErrorDomain, nsError.code == NSURLErrorCancelled { return }
            Task { @MainActor in
                GiancapaloozaServerManager.shared.recoverAfterLoadFailure()
            }
        }
    }
}
