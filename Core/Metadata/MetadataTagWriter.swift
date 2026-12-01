import Foundation

/// Writes selected tags to an audio file through the bundled mutagen helper.
enum MetadataTagWriter {
    struct Fields: Encodable {
        var title: String?
        var artist: String?
        var album: String?
        var albumArtist: String?
        var genre: String?
        var year: String?
        var trackNumber: Int?
        var artworkBase64: String?
        var removeArtwork: Bool?

        var isEmpty: Bool {
            title == nil
                && artist == nil
                && album == nil
                && albumArtist == nil
                && genre == nil
                && year == nil
                && trackNumber == nil
                && artworkBase64 == nil
                && removeArtwork != true
        }

        enum CodingKeys: String, CodingKey {
            case title, artist, album, genre, year
            case albumArtist = "album_artist"
            case trackNumber = "track_number"
            case artworkBase64 = "artwork_base64"
            case removeArtwork = "remove_artwork"
        }
    }

    struct WriterError: LocalizedError {
        let errorDescription: String?
    }

    static func write(to url: URL, fields: Fields) throws {
        guard !fields.isEmpty else { return }
        guard FileManager.default.fileExists(atPath: url.path) else {
            throw WriterError(errorDescription: "No se encontró el archivo \(url.lastPathComponent)")
        }

        let python = pythonExecutable()
        let script = try scriptURL()
        let mutagenPath = try mutagenSitePackages()

        let payload: [String: Any] = [
            "path": url.path,
            "fields": try jsonObject(from: fields)
        ]
        let input = try JSONSerialization.data(withJSONObject: payload)

        let process = Process()
        process.executableURL = URL(fileURLWithPath: python)
        process.arguments = [script.path]
        var environment = ProcessInfo.processInfo.environment
        let existing = environment["PYTHONPATH"] ?? ""
        environment["PYTHONPATH"] = existing.isEmpty ? mutagenPath : "\(mutagenPath):\(existing)"
        environment["PYTHONIOENCODING"] = "utf-8"
        process.environment = environment

        let stdin = Pipe()
        let stdout = Pipe()
        let stderr = Pipe()
        process.standardInput = stdin
        process.standardOutput = stdout
        process.standardError = stderr

        try process.run()
        stdin.fileHandleForWriting.write(input)
        try stdin.fileHandleForWriting.close()
        process.waitUntilExit()

        let outputData = stdout.fileHandleForReading.readDataToEndOfFile()
        let errorData = stderr.fileHandleForReading.readDataToEndOfFile()

        if let result = try? JSONDecoder().decode(ScriptResult.self, from: outputData) {
            if result.ok { return }
            throw WriterError(errorDescription: result.error ?? "No se pudieron guardar las etiquetas")
        }

        let stderrText = String(data: errorData, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines)
        if process.terminationStatus != 0 {
            throw WriterError(
                errorDescription: stderrText?.isEmpty == false
                    ? stderrText
                    : "El escritor de etiquetas falló (código \(process.terminationStatus))"
            )
        }
    }

    // MARK: - Discovery

    private static func pythonExecutable() -> String {
        let candidates = [
            "/opt/homebrew/bin/python3",
            "/usr/local/bin/python3",
            "/usr/bin/python3"
        ]
        return candidates.first { FileManager.default.isExecutableFile(atPath: $0) } ?? "/opt/homebrew/bin/python3"
    }

    private static func scriptURL() throws -> URL {
        if let bundled = Bundle.main.url(forResource: "write_metatags", withExtension: "py") {
            return bundled
        }
        // Source-tree fallback so a local test can run without a bundle.
        let source = URL(fileURLWithPath: #file)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Resources/write_metatags.py")
        if FileManager.default.fileExists(atPath: source.path) {
            return source
        }
        throw WriterError(errorDescription: "No se encontró el script write_metatags.py")
    }

    private static func mutagenSitePackages() throws -> String {
        let cellar = "/opt/homebrew/Cellar/yt-dlp"
        if let matches = try? FileManager.default.contentsOfDirectory(atPath: cellar) {
            let packages = matches.sorted().reversed().compactMap { version -> String? in
                let libRoot = "\(cellar)/\(version)/libexec/lib"
                guard let pythons = try? FileManager.default.contentsOfDirectory(atPath: libRoot) else { return nil }
                return pythons
                    .filter { $0.hasPrefix("python") }
                    .sorted()
                    .reversed()
                    .map { "\(libRoot)/\($0)/site-packages" }
                    .first { FileManager.default.fileExists(atPath: "\($0)/mutagen") }
            }
            if let path = packages.first {
                return path
            }
        }
        throw WriterError(errorDescription: "No se encontró mutagen. Instala o actualiza yt-dlp con Homebrew.")
    }

    private static func jsonObject(from fields: Fields) throws -> [String: Any] {
        let data = try JSONEncoder().encode(fields)
        guard let object = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw WriterError(errorDescription: "No se pudo serializar las etiquetas")
        }
        return object
    }

    private struct ScriptResult: Decodable {
        let ok: Bool
        let error: String?
    }
}
