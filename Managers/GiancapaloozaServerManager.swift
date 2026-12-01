import Foundation

/// Starts the local Giancapalooza embed server when its page is not already up,
/// and stops that process on quit only if this app launched it.
///
/// The server reuses `~/grok-conciertos` data and never launches or modifies
/// `🎸 Giancapalooza.app`.
@MainActor
final class GiancapaloozaServerManager: ObservableObject {
    static let shared = GiancapaloozaServerManager()
    static let pageURL = URL(string: "http://127.0.0.1:18787/?embed=videoteca")!
    static let healthURL = URL(string: "http://127.0.0.1:18787/api/health")!

    @Published private(set) var isReady = false
    @Published private(set) var statusMessage: String?

    private var process: Process?
    private var launchedByApp = false
    private var prepareTask: Task<Void, Never>?

    private static let pythonPath = "/opt/homebrew/bin/python3"
    private static let scriptPath = ("~/grok-conciertos/embed_server.py" as NSString)
        .expandingTildeInPath
    private static let pollInterval: UInt64 = 300_000_000
    private static let pollAttempts = 20

    func prepare() {
        if isReady { return }
        if prepareTask != nil { return }
        statusMessage = nil
        prepareTask = Task { [weak self] in
            await self?.ensureRunning()
            self?.prepareTask = nil
        }
    }

    /// Called by the web view when the page can't load (server stopped or crashed):
    /// shows the loading state again and relaunches embed_server.py if needed.
    func recoverAfterLoadFailure() {
        guard prepareTask == nil else { return }
        isReady = false
        prepare()
    }

    func stopIfLaunched() {
        guard launchedByApp, let process, process.isRunning else { return }
        process.terminate()
        launchedByApp = false
        self.process = nil
    }

    private func ensureRunning() async {
        if await isReachable() {
            guard !Task.isCancelled else { return }
            isReady = true
            return
        }

        if process?.isRunning != true {
            guard launch() else { return }
        }

        for _ in 0..<Self.pollAttempts {
            if Task.isCancelled { return }
            try? await Task.sleep(nanoseconds: Self.pollInterval)
            if await isReachable() {
                guard !Task.isCancelled else { return }
                isReady = true
                statusMessage = nil
                return
            }
        }

        guard !Task.isCancelled else { return }
        statusMessage = String(localized: "No se pudo abrir Giancapalooza.")
    }

    private func launch() -> Bool {
        guard FileManager.default.isExecutableFile(atPath: Self.pythonPath) else {
            statusMessage = String(localized: "No se encontró Python de Homebrew.")
            return false
        }
        guard FileManager.default.fileExists(atPath: Self.scriptPath) else {
            statusMessage = String(localized: "No se encontró el servidor de Giancapalooza.")
            return false
        }

        let process = Process()
        process.executableURL = URL(fileURLWithPath: Self.pythonPath)
        process.arguments = [Self.scriptPath]
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
        } catch {
            statusMessage = String(localized: "No se pudo iniciar Giancapalooza.")
            Logger.error("Failed to launch embed_server.py: \(error)")
            return false
        }
        self.process = process
        launchedByApp = true
        return true
    }

    private func isReachable() async -> Bool {
        var request = URLRequest(url: Self.healthURL)
        request.timeoutInterval = 0.8
        do {
            let (_, response) = try await URLSession.shared.data(for: request)
            guard let http = response as? HTTPURLResponse else { return false }
            return (200..<500).contains(http.statusCode)
        } catch {
            return false
        }
    }
}
