import Foundation

/// Starts the local Videoteca visor when its page is not already up, and stops
/// that process on quit only if this app launched it.
@MainActor
final class VideotecaServerManager: ObservableObject {
    static let shared = VideotecaServerManager()
    static let pageURL = URL(string: "http://127.0.0.1:51111/")!

    @Published private(set) var isReady = false
    @Published private(set) var statusMessage: String?
    /// Recoveries + Mac-delete confirmations + YTM-retirement confirmations.
    @Published private(set) var pendingCount = 0

    private var process: Process?
    private var launchedByApp = false
    private var prepareTask: Task<Void, Never>?
    private var pollTask: Task<Void, Never>?

    private static let pythonPath = "/opt/homebrew/bin/python3"
    private static let scriptPath = ("~/Library/Application Support/NeoMusica/visor/visor.py" as NSString)
        .expandingTildeInPath
    private static let pollInterval: UInt64 = 300_000_000
    private static let pollAttempts = 20

    func prepare() {
        if isReady {
            if pollTask == nil { startPollingCounts() }
            return
        }
        if prepareTask != nil { return }
        statusMessage = nil
        prepareTask = Task { [weak self] in
            await self?.ensureRunning()
            self?.prepareTask = nil
        }
    }

    /// Called when the page or the badge poll can't reach visor.py (stopped or crashed):
    /// shows the loading state again and relaunches the server if needed.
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
            startPollingCounts()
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
                startPollingCounts()
                return
            }
        }

        guard !Task.isCancelled else { return }
        statusMessage = String(localized: "Videoteca didn't start. Check that visor.py is installed.")
    }

    private func launch() -> Bool {
        guard FileManager.default.isExecutableFile(atPath: Self.pythonPath) else {
            statusMessage = String(localized: "Couldn't find Homebrew Python at /opt/homebrew/bin/python3.")
            return false
        }
        guard FileManager.default.fileExists(atPath: Self.scriptPath) else {
            statusMessage = String(localized: "Couldn't find visor.py in Application Support.")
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
            statusMessage = String(localized: "Couldn't start Videoteca.")
            Logger.error("Failed to launch visor.py: \(error)")
            return false
        }
        self.process = process
        launchedByApp = true
        return true
    }

    private func startPollingCounts() {
        pollTask?.cancel()
        pollTask = Task { [weak self] in
            var failures = 0
            while !Task.isCancelled {
                guard let self else { return }
                if await self.refreshPendingCount() {
                    failures = 0
                } else {
                    failures += 1
                    // Two misses in a row (~20 s): visor.py stopped, so bring it back.
                    if failures >= 2 {
                        failures = 0
                        self.recoverAfterLoadFailure()
                    }
                }
                // /estado reads the downloader log, so keep the badge poll light.
                try? await Task.sleep(nanoseconds: Self.badgePollInterval)
            }
        }
    }

    private static let badgePollInterval: UInt64 = 10_000_000_000

    @discardableResult
    func refreshPendingCount() async -> Bool {
        guard let url = URL(string: "http://127.0.0.1:51111/estado") else { return false }
        var request = URLRequest(url: url)
        request.timeoutInterval = 1.2
        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode),
                  let json = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                return false
            }
            let recuperaciones = json["n_pendientes"] as? Int ?? 0
            let borradas = json["n_borradas_mac"] as? Int ?? 0
            let retiradas = json["n_retiradas_ytm"] as? Int ?? 0
            let total = recuperaciones + borradas + retiradas
            if pendingCount != total {
                pendingCount = total
            }
            return true
        } catch {
            // The visor may be briefly down; keep the last known count.
            return false
        }
    }

    private func isReachable() async -> Bool {
        var request = URLRequest(url: Self.pageURL)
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
