import SwiftUI
import WebKit

/// Shows Giancapalooza (poster, concert list and «Vista e Itinerario») inside Videoteca
/// with ZERO local servers: ui.html and its data are served in-process through the
/// `giancapalooza://` scheme, and `embed_cli.py` runs only once per request.
struct GiancapaloozaView: View {
    var body: some View {
        GiancapaloozaWebView()
            .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

private struct GiancapaloozaWebView: NSViewRepresentable {
    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.setURLSchemeHandler(GiancapaloozaSchemeHandler.shared, forURLScheme: GiancapaloozaSchemeHandler.scheme)
        let webView = WKWebView(frame: .zero, configuration: config)
        webView.navigationDelegate = context.coordinator
        webView.setValue(false, forKey: "drawsBackground")
        webView.underPageBackgroundColor = .clear
        if #available(macOS 13.3, *) {
            webView.isInspectable = false
        }
        webView.load(URLRequest(url: GiancapaloozaSchemeHandler.pageURL))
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
            if url.scheme == GiancapaloozaSchemeHandler.scheme || url.scheme == "about" || url.scheme == "blob" {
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

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            webView.load(URLRequest(url: GiancapaloozaSchemeHandler.pageURL))
        }
    }
}

/// Serves `~/grok-conciertos` to the embedded page without opening any port.
final class GiancapaloozaSchemeHandler: NSObject, WKURLSchemeHandler {
    static let shared = GiancapaloozaSchemeHandler()
    static let scheme = "giancapalooza"
    static let pageURL = URL(string: "giancapalooza://app/?embed=videoteca")!

    private static let base = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("grok-conciertos")
    private static let cli = base.appendingPathComponent("embed_cli.py")
    private static let python = "/opt/homebrew/bin/python3"
    private static let allowed: [String: String] = [
        "ui.html": "text/html; charset=utf-8",
        "icono.png": "image/png",
        "datos/poster.png": "image/png",
        "datos/poster_vista.jpg": "image/jpeg",
    ]

    private let queue = DispatchQueue(label: "cl.gianca.videoteca.giancapalooza", qos: .userInitiated, attributes: .concurrent)
    private var stopped = Set<ObjectIdentifier>()

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        guard let url = task.request.url else { return finish(task, status: 400, type: "text/plain", body: Data()) }
        let path = url.path.isEmpty ? "/" : url.path
        let query = url.query ?? ""
        let method = (task.request.httpMethod ?? "GET").uppercased()

        switch path {
        case "/", "/ui.html", "/index.html":
            guard var html = try? String(contentsOf: Self.base.appendingPathComponent("ui.html"), encoding: .utf8) else {
                return finish(task, status: 404, type: "text/plain", body: Data())
            }
            if query.contains("embed=videoteca"), let r = html.range(of: "<html lang=\"es\">") {
                html.replaceSubrange(r, with: "<html lang=\"es\" class=\"videoteca-embed\">")
            }
            finish(task, status: 200, type: "text/html; charset=utf-8", body: Data(html.utf8))
        case "/api/health", "/health":
            finish(task, status: 200, type: "application/json", body: Data("{\"ok\":true}".utf8))
        case "/api/state":
            runCLI(task, args: ["state"], input: nil)
        case "/api/cmd":
            guard method == "POST" else { return finish(task, status: 405, type: "text/plain", body: Data()) }
            let body = task.request.httpBody ?? Self.readStream(task.request.httpBodyStream) ?? Data("{}".utf8)
            guard (try? JSONSerialization.jsonObject(with: body)) is [String: Any] else {
                return finish(task, status: 400, type: "application/json", body: Data("{\"ok\":false,\"error\":\"bad_json\"}".utf8))
            }
            runCLI(task, args: ["cmd"], input: body)
        default:
            let rel = String(path.dropFirst())
            guard let type = Self.allowed[rel] else { return finish(task, status: 404, type: "text/plain", body: Data()) }
            queue.async { [weak self] in
                let data = try? Data(contentsOf: Self.base.appendingPathComponent(rel))
                DispatchQueue.main.async {
                    self?.finish(task, status: data == nil ? 404 : 200, type: type, body: data ?? Data())
                }
            }
        }
    }

    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {
        stopped.insert(ObjectIdentifier(task))
    }

    private func runCLI(_ task: WKURLSchemeTask, args: [String], input: Data?) {
        queue.async { [weak self] in
            let out = DownloaderEngine.runCapture(Self.python, [Self.cli.path] + args, cwd: Self.base, stdin: input, timeout: 60)
            let data = out.flatMap { $0.isEmpty ? nil : Data($0.utf8) }
            DispatchQueue.main.async {
                if let data {
                    self?.finish(task, status: 200, type: "application/json; charset=utf-8", body: data)
                } else {
                    self?.finish(task, status: 500, type: "application/json", body: Data("{\"ok\":false}".utf8))
                }
            }
        }
    }

    private func finish(_ task: WKURLSchemeTask, status: Int, type: String, body: Data) {
        let key = ObjectIdentifier(task)
        if stopped.remove(key) != nil { return }
        guard let url = task.request.url,
              let response = HTTPURLResponse(url: url, statusCode: status, httpVersion: "HTTP/1.1", headerFields: [
                  "Content-Type": type,
                  "Content-Length": String(body.count),
                  "Cache-Control": "no-store",
              ]) else { return }
        task.didReceive(response)
        task.didReceive(body)
        task.didFinish()
    }

    private static func readStream(_ stream: InputStream?) -> Data? {
        guard let stream else { return nil }
        stream.open()
        defer { stream.close() }
        var data = Data()
        var buf = [UInt8](repeating: 0, count: 16_384)
        while stream.hasBytesAvailable {
            let n = stream.read(&buf, maxLength: buf.count)
            if n <= 0 { break }
            data.append(buf, count: n)
            if data.count > 1_000_000 { break }
        }
        return data
    }
}
