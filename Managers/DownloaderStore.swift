import AppKit
import Foundation

// MARK: - Models

struct DownloaderSong: Identifiable, Hashable, Sendable {
    enum Estado: String, Sendable { case ok, fail, skip, ahora }
    let id: String
    let n: Int
    let estado: Estado
    let artist: String
    let title: String
    let lista: String
    let fileURL: URL?
}

struct DownloaderCaso: Identifiable, Hashable, Sendable {
    let id: String
    let title: String
    let artist: String
    let playlist: String
    let problema: String
    let fileURL: URL?
}

struct DownloaderAviso: Identifiable, Hashable, Sendable {
    let id: String
    let texto: String
}

struct DownloaderSnapshot: Sendable, Equatable {
    enum Fase: String, Sendable, Equatable { case idle, listo, detenido, descanso, recuperando, bajando, revisando }

    var vivo = false
    var fase: Fase = .idle
    var estadoTexto = ""
    var cuando = ""
    var nota = ""
    var ok = 0
    var fail = 0
    var skip = 0
    var actual = 0
    var total = 0
    var llevamos = ""
    var cancionActual: DownloaderSong?
    var canciones: [DownloaderSong] = []
    var sinPendientes = false

    var casos: [DownloaderCaso] = []
    var avisos: [DownloaderAviso] = []

    /// Sidebar / tab badge: only actionable Recuperaciones, never background mirror lists.
    var pendingCount: Int { casos.count }

    var pillText: String {
        if vivo { return "En curso" }
        if fase == .detenido { return "Se detuvo" }
        return (sinPendientes || fase == .listo) ? "Al día" : "Listo"
    }
}

// MARK: - Sidebar badge

/// Just the sidebar's Downloader count, split out of `DownloaderStore` so the Home sidebar
/// re-renders only when that number changes, not on every Downloader refresh.
@MainActor
final class DownloaderBadge: ObservableObject {
    static let shared = DownloaderBadge()
    @Published private(set) var pendingCount = 0

    func update(_ count: Int) {
        if pendingCount != count { pendingCount = count }
    }
}

// MARK: - Store

/// Native Downloader state: reads Videoteca/Downloader's log and JSON files straight off disk
/// (no local server, no web view) and runs the existing Python scripts on demand.
@MainActor
final class DownloaderStore: ObservableObject {
    static let shared = DownloaderStore()

    @Published private(set) var snapshot = DownloaderSnapshot()
    @Published private(set) var hasLoaded = false
    @Published private(set) var isWorking = false
    @Published var mensaje: String?
    /// Recoveries + Mac-delete confirmations + YTM-retirement confirmations.
    @Published private(set) var pendingCount = 0

    /// Whether the Downloader is on screen. Visible: every 2 s while a run is live, 6 s
    /// otherwise. Hidden: one cheap check a minute, only to keep the sidebar badge current.
    var isActive = false {
        didSet {
            guard isActive != oldValue else { return }
            if isActive { refresh() }
            restartLoop()
        }
    }

    private var loopTask: Task<Void, Never>?
    private var refreshing = false
    private var refreshAgain = false

    func prepare() {
        if loopTask == nil {
            refresh()
            restartLoop()
        }
    }

    func stop() {
        loopTask?.cancel()
        loopTask = nil
    }

    private func restartLoop() {
        loopTask?.cancel()
        loopTask = Task { [weak self] in
            while !Task.isCancelled {
                let active = self?.isActive ?? false
                let running = self?.snapshot.vivo ?? false
                let seconds: UInt64 = active ? (running ? 2 : 6) : 60
                try? await Task.sleep(nanoseconds: seconds * 1_000_000_000)
                guard !Task.isCancelled, let self else { return }
                self.refresh()
            }
        }
    }

    func refresh() {
        if refreshing {
            refreshAgain = true
            return
        }
        refreshing = true
        let force = !hasLoaded
        Task.detached(priority: .utility) {
            // Songs deleted in the Finder since the last check (throttled to once a minute).
            if DownloaderEngine.detectarBorradasFinder() > 0 {
                await MainActor.run {
                    NotificationCenter.default.post(name: .videotecaFinderDeletionsDetected, object: nil)
                }
            }
            // Nothing on disk changed and no run is live: skip re-reading the 800 KB log.
            let snap: DownloaderSnapshot? = DownloaderEngine.snapshotIfChanged(force: force)
            await MainActor.run {
                let store = DownloaderStore.shared
                if let snap {
                    // Equatable: @Published only fires when the data actually changed.
                    if store.snapshot != snap { store.snapshot = snap }
                    if store.pendingCount != snap.pendingCount { store.pendingCount = snap.pendingCount }
                    DownloaderBadge.shared.update(snap.pendingCount)
                }
                if !store.hasLoaded { store.hasLoaded = true }
                store.refreshing = false
                if store.refreshAgain {
                    store.refreshAgain = false
                    store.refresh()
                }
            }
        }
    }

    // MARK: Actions

    func correrAhora() {
        guard !snapshot.vivo, !isWorking else { return }
        isWorking = true
        Task.detached {
            let r = DownloaderEngine.arrancar(
                script: DownloaderEngine.descargar,
                args: ["--desde-launchd", "--sin-notificar"],
                etiqueta: "Correr ahora (descargas + detección de caídas)"
            )
            await MainActor.run {
                let s = DownloaderStore.shared
                s.isWorking = false
                s.mensaje = r
                s.refresh()
            }
        }
    }

    func aprobar(_ ids: [String]?) {
        guard !isWorking else { return }
        isWorking = true
        let etiqueta = "Aprobar recuperaciones" + (ids.map { " (\($0.count))" } ?? " (todas)")
        Task.detached {
            let r = DownloaderEngine.arrancar(
                script: DownloaderEngine.recuperar, args: ["--aplicar"] + (ids ?? []), etiqueta: etiqueta
            )
            await MainActor.run {
                let s = DownloaderStore.shared
                s.isWorking = false
                s.mensaje = r ?? (ids == nil ? "Recuperando…" : "Recuperando esa canción…")
                s.refresh()
            }
        }
    }

    func descartar(_ id: String) {
        Task.detached {
            let ok = DownloaderEngine.descartar([id])
            await MainActor.run {
                let s = DownloaderStore.shared
                s.mensaje = ok ? "Listo, la dejé de lado." : "No pude descartar."
                s.refresh()
            }
        }
    }

    enum Confirmacion: String {
        case sacarYTM = "sacar-ytm"
        case mantenerYTM = "mantener-ytm"
        case papelera = "papelera"
        case mantenerMac = "mantener-mac"

        var exito: String {
            switch self {
            case .sacarYTM: return "Listo, la saqué de YouTube Music."
            case .mantenerYTM: return "Listo, se queda en YouTube Music y no se vuelve a bajar."
            case .papelera: return "Listo, la moví a la Papelera."
            case .mantenerMac: return "Listo, se queda en tu Mac."
            }
        }

        var exitoTodas: String {
            self == .sacarYTM ? "Listo, las saqué de YouTube Music." : "Listo, las moví a la Papelera."
        }
    }

    func confirmar(_ accion: Confirmacion, ids: [String], todas: Bool = false) {
        guard !isWorking else { return }
        isWorking = true
        Task.detached {
            let r = DownloaderEngine.correrAccion(accion.rawValue, ids: ids, todas: todas)
            await MainActor.run {
                let s = DownloaderStore.shared
                s.isWorking = false
                s.mensaje = r.ok ? (todas ? accion.exitoTodas : accion.exito) : (r.error ?? "No pude completar eso.")
                s.refresh()
            }
        }
    }
}

// MARK: - Engine (pure, runs off the main thread)

enum DownloaderEngine {
    static let home = FileManager.default.homeDirectoryForCurrentUser
    static let neo = home.appendingPathComponent("Library/Application Support/Videoteca/Downloader")
    static let music = home.appendingPathComponent("Music")
    static let log = neo.appendingPathComponent("Logs/launchd.out.log")
    static let python = "/opt/homebrew/bin/python3"
    /// Immutable code lives inside the app (Contents/Resources/Downloader); live data stays in `neo`.
    /// Outside a bundle (debug), falls back to the project's Downloader folder, then to `neo`.
    static let scripts: URL = {
        let fm = FileManager.default
        if let r = Bundle.main.resourceURL?.appendingPathComponent("Downloader", isDirectory: true),
           fm.fileExists(atPath: r.appendingPathComponent("descargar_faltantes.py").path) { return r }
        let dev = URL(fileURLWithPath: fm.currentDirectoryPath).appendingPathComponent("Downloader", isDirectory: true)
        if fm.fileExists(atPath: dev.appendingPathComponent("descargar_faltantes.py").path) { return dev }
        return neo
    }()
    /// Environment for every Python child: data dir, and bytecode cache outside the signed bundle.
    static func pythonEnv(_ base: [String: String] = ProcessInfo.processInfo.environment) -> [String: String] {
        var env = base
        env["VIDEOTECA_DATA_DIR"] = neo.path
        env["PYTHONPYCACHEPREFIX"] = neo.appendingPathComponent("__pycache__").path
        return env
    }
    static let descargar = scripts.appendingPathComponent("descargar_faltantes.py")
    static let recuperar = scripts.appendingPathComponent("recuperar_ytm_caidas.py")
    static let acciones = scripts.appendingPathComponent("downloader_acciones.py")
    static let lock = neo.appendingPathComponent("descargar_faltantes.lock")
    static let pend = neo.appendingPathComponent("📋 Pendientes Recuperacion.json")
    static let pendMusica = neo.appendingPathComponent("📋 Pendientes De Música.json")
    static let borradasURL = neo.appendingPathComponent("borradas_mac.json")
    static let retiradasURL = neo.appendingPathComponent("retiradas_pendientes.json")
    static let libraryURL = neo.appendingPathComponent("ytmusic_library.json")
    static let tz = TimeZone(identifier: "Australia/Brisbane") ?? .current
    static let audioExts: Set<String> = ["m4a", "mp3", "flac", "aac", "wav", "ogg", "alac", "aiff"]

    // MARK: Snapshot

    private static let signatureLock = NSLock()
    private nonisolated(unsafe) static var lastSignature = ""

    /// Size + mtime of every file the snapshot reads, plus whether a run is live.
    private static func inputsSignature(vivo: Bool) -> String {
        let fm = FileManager.default
        let parts = [log, pend, pendMusica, borradasURL, retiradasURL, libraryURL].map { url -> String in
            guard let attrs = try? fm.attributesOfItem(atPath: url.path) else { return "-" }
            let size = (attrs[.size] as? NSNumber)?.int64Value ?? 0
            let mtime = (attrs[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0
            return "\(size):\(Int(mtime * 1000))"
        }
        return parts.joined(separator: "|") + (vivo ? "|vivo" : "|quieto")
    }

    /// nil when nothing changed since the last snapshot and no run is live (a live run
    /// always rebuilds, so the elapsed time keeps ticking).
    static func snapshotIfChanged(force: Bool) -> DownloaderSnapshot? {
        let vivo = !jobsVivos().isEmpty
        let signature = inputsSignature(vivo: vivo)
        signatureLock.lock()
        let unchanged = signature == lastSignature
        lastSignature = signature
        signatureLock.unlock()
        if unchanged && !vivo && !force { return nil }
        return snapshot()
    }

    static func snapshot() -> DownloaderSnapshot {
        var s = DownloaderSnapshot()
        let run = ultimoRunYTM(leerLog())
        var ultimos: [(Int, String, String)] = []
        var pausa = false
        for l in run {
            if let m = match(#"^Plan:\s*(\d+)\s*para bajar,\s*(\d+)\s*ya estaban"#, l) {
                let bajar = Int(m[1]) ?? 0
                s.skip = Int(m[2]) ?? 0
                s.total = bajar + s.skip
                if bajar == 0 { s.actual = s.skip }
                continue
            }
            if let m = match(#"^\[(\d+)/(\d+)\]\s*(✅|❌|⏭️|⛔)?\s*(.*)$"#, l) {
                s.actual = Int(m[1]) ?? 0
                s.total = Int(m[2]) ?? 0
                let e = m[3]
                if e == "✅" { s.ok += 1 } else if e == "❌" { s.fail += 1 } else if e == "⏭️" { s.skip += 1 }
                ultimos.append((s.actual, e, m[4]))
                pausa = false
            } else if l.hasPrefix("⏸️") {
                pausa = true
            } else if l.hasPrefix("Resumen"),
                      let rm = match(#"(?i)ok=\s*(\d+)\s*omitidas=\s*(\d+)\s*fallidas=\s*(\d+)"#, l) {
                s.ok = Int(rm[1]) ?? 0
                s.skip = Int(rm[2]) ?? 0
                s.fail = Int(rm[3]) ?? 0
                if let de = match(#"\(de\s+(\d+)\)"#, l) {
                    s.total = Int(de[1]) ?? s.total
                    s.actual = s.total
                }
            }
        }

        let indice = MusicIndex.shared
        let songs = ultimos.suffix(40).map { n, e, texto -> DownloaderSong in
            let (artist, title, genero) = partirTema(texto)
            let estado: DownloaderSong.Estado = ["✅": .ok, "❌": .fail, "⏭️": .skip, "⛔": .fail][e] ?? .ahora
            return DownloaderSong(
                id: "\(n)-\(e)-\(texto.hashValue)", n: n, estado: estado, artist: artist,
                title: title.isEmpty ? String(texto.prefix(110)) : title, lista: genero,
                fileURL: indice.buscar(artist: artist, title: title)
            )
        }

        let jobs = jobsVivos()
        s.vivo = !jobs.isEmpty
        let etime = jobs.map(\.etime).max() ?? 0
        let kind = jobs.first?.kind ?? ""
        (s.fase, s.estadoTexto) = faseDe(run, vivo: s.vivo, kind: kind, ok: s.ok, fail: s.fail)
        if s.vivo && pausa {
            s.fase = .descanso
            s.estadoTexto = "Descansando un ratito, para que YouTube no te limite…"
        }
        if var actual = songs.last {
            if s.vivo && !pausa && s.fase == .bajando && ultimos.last?.1.isEmpty == true {
                actual = DownloaderSong(id: actual.id, n: actual.n, estado: .ahora, artist: actual.artist,
                                        title: actual.title, lista: actual.lista, fileURL: actual.fileURL)
            }
            s.cancionActual = actual
        }
        s.canciones = Array(songs.reversed())
        s.llevamos = s.vivo ? humanLleva(etime) : ""

        // Recoveries
        let pendData = jsonObject(pend) as? [String: Any] ?? [:]
        let casosRaw = pendData["casos"] as? [[String: Any]] ?? []
        s.casos = casosRaw.enumerated().map { i, c in
            let artist = str(c["artist"]), title = str(c["title"])
            return DownloaderCaso(
                id: str(c["id"]).isEmpty ? "caso-\(i)" : str(c["id"]),
                title: title.isEmpty ? "Canción sin título" : title,
                artist: artist, playlist: str(c["playlist"]), problema: problemaSimple(c),
                fileURL: indice.buscar(artist: artist, title: title, hint: str(c["path"]))
            )
        }
        var avisos: [DownloaderAviso] = []
        for (i, a) in (pendData["avisos"] as? [[String: Any]] ?? []).enumerated() {
            let quien = (str(a["artist"]).isEmpty ? "" : str(a["artist"]) + " — ") + (str(a["title"]).isEmpty ? "Una canción" : str(a["title"]))
            let lista = str(a["playlist"]).isEmpty ? "la lista" : str(a["playlist"])
            avisos.append(DownloaderAviso(id: "a\(i)", texto: "\(quien): sigue disponible en YouTube Music, pero no está en \(lista)."))
        }
        for (i, d) in (pendData["duplicados"] as? [[String: Any]] ?? []).enumerated() {
            let lista = str(d["playlist"]).isEmpty ? "una lista" : str(d["playlist"])
            avisos.append(DownloaderAviso(id: "d\(i)", texto: "En \(lista) aparece la misma canción más de una vez."))
        }
        s.avisos = avisos

        // Status lines
        let falt = jsonObject(pendMusica) as? [String: Any] ?? [:]
        var nFaltantes: Int?
        if let arr = falt["faltantes"] as? [Any] { nFaltantes = arr.count } else if let n = falt["faltantes"] as? Int { nFaltantes = n }
        var corrida = cuandoCorrida(run)
        if corrida.isEmpty { corrida = cuandoDeISO(str(pendData["generado"])) }
        if corrida.isEmpty { corrida = cuandoDeISO(str(falt["updated"])) }
        s.cuando = corrida.isEmpty ? "" : "Última revisión \(corrida)"
        s.sinPendientes = nFaltantes.map { $0 == 0 } ?? (s.ok == 0 && s.fail == 0 && !s.vivo)
        if !s.vivo && (s.fase == .listo || s.fase == .idle) {
            if s.sinPendientes {
                s.nota = "Sin canciones nuevas por bajar."
            } else if let n = nFaltantes, n > 0 {
                s.nota = "\(n) \(plural(n, "canción nueva por bajar", "canciones nuevas por bajar"))."
            }
        }
        return s
    }

    // MARK: Log parsing (port of visor.py)

    static func leerLog(maxBytes: UInt64 = 800_000) -> [String] {
        guard let fh = try? FileHandle(forReadingFrom: log) else { return [] }
        defer { try? fh.close() }
        let size = (try? fh.seekToEnd()) ?? 0
        try? fh.seek(toOffset: size > maxBytes ? size - maxBytes : 0)
        let data = (try? fh.readToEnd()) ?? Data()
        return String(decoding: data, as: UTF8.self).components(separatedBy: "\n")
    }

    static func esInicioIPhone(_ l: String) -> Bool { l.hasPrefix("—— ") && l.contains("iPhone") }

    static func esInicioYTM(_ l: String) -> Bool {
        l.hasPrefix("Listando playlists de YouTube Music") || (l.hasPrefix("—— ") && !esInicioIPhone(l))
    }

    static func ultimoRunYTM(_ lineas: [String]) -> [String] {
        var ini = 0
        if let last = lineas.lastIndex(where: esInicioYTM) {
            ini = last
        } else if let plan = lineas.indices.last(where: { lineas[$0].hasPrefix("Plan:") && !enSeccionIPhone(lineas, $0) }) {
            ini = plan
        }
        var run: [String] = []
        for l in lineas[ini...] {
            if esInicioIPhone(l) { break }
            run.append(l)
        }
        return run
    }

    static func enSeccionIPhone(_ lineas: [String], _ idx: Int) -> Bool {
        for l in lineas[...idx].reversed() {
            if esInicioIPhone(l) { return true }
            if esInicioYTM(l) { return false }
        }
        return false
    }

    static func faseDe(_ run: [String], vivo: Bool, kind: String, ok: Int, fail: Int) -> (DownloaderSnapshot.Fase, String) {
        if !vivo {
            let cuerpo = run.suffix(80).joined(separator: "\n")
            let termino = match(#"(?i)ok=\s*(\d+)\s*omitidas=\s*(\d+)\s*fallidas=\s*(\d+)"#, cuerpo) != nil
                || match(#"(?m)^Plan:\s*\d+\s*para bajar"#, cuerpo) != nil
                || cuerpo.contains("A recuperar:") || cuerpo.contains("Recuperación YTM")
                || cuerpo.contains("Nada nuevo que bajar")
            if termino {
                if ok == 0 && fail == 0 { return (.listo, "Todo al día") }
                var partes: [String] = []
                if ok > 0 { partes.append("Bajó \(ok) \(plural(ok, "canción nueva", "canciones nuevas"))") }
                if fail > 0 { partes.append("\(fail) no se \(plural(fail, "pudo", "pudieron")) bajar") }
                return (.listo, partes.joined(separator: ". ") + ".")
            }
            if run.contains(where: { $0.hasPrefix("—— ") || match(#"^\[(\d+)/(\d+)\]"#, $0) != nil }) {
                return (.detenido, "Se detuvo. Puedes correrlo de nuevo cuando quieras.")
            }
            return (.idle, "Dale a Correr ahora cuando quieras.")
        }
        let texto = run.suffix(40).joined(separator: "\n").lowercased()
        // Skip Python malloc noise and the short "⏳ Pausa" between songs, so a run that is
        // mid-download reads as Descargando (with its progress) instead of Buscando.
        let last = run.last(where: {
            !$0.trimmingCharacters(in: .whitespaces).isEmpty && !$0.contains("MallocStackLogging") && !$0.hasPrefix("⏳")
        }) ?? ""
        if last.hasPrefix("⏸️") || last.lowercased().contains("descanso de") {
            return (.descanso, "Descansando un ratito, para que YouTube no te limite…")
        }
        if kind == "recuperar" || texto.contains("recuperación ytm") || texto.contains("recuperando") {
            return (.recuperando, "Revisando si alguna canción se cayó…")
        }
        let planM = match(#"(?im)^plan:\s*(\d+)\s*para bajar"#, texto)
        if match(#"^\[(\d+)/(\d+)\]"#, last) != nil || planM != nil {
            if let planM, Int(planM[1]) == 0 { return (.recuperando, "Revisando si alguna canción se cayó…") }
            return (.bajando, "Descargando…")
        }
        return (.revisando, "Buscando canciones nuevas…")
    }

    static func partirTema(_ texto: String) -> (String, String, String) {
        var t = replace(#"\s*ya estaba$"#, in: texto.trimmingCharacters(in: .whitespaces), with: "")
        t = split(#" (catálogo Premium|ERROR:)"#, t).trimmingCharacters(in: .whitespaces)
        t = split(#"\s+·\s+(álbum|año)\b"#, t).trimmingCharacters(in: .whitespaces)
        t = replace(#"\s*\[[^\]]+\]"#, in: t, with: "").trimmingCharacters(in: .whitespaces)
        var genero = ""
        if let re = try? NSRegularExpression(pattern: #"\s*\(([^)]+)\)\s*$"#),
           let m = re.firstMatch(in: t, range: NSRange(t.startIndex..., in: t)),
           let g = Range(m.range(at: 1), in: t), let whole = Range(m.range, in: t) {
            let cand = t[g].trimmingCharacters(in: .whitespaces)
            if cand.count <= 40 {
                genero = cand
                t = String(t[..<whole.lowerBound]).trimmingCharacters(in: .whitespaces)
            }
        }
        if let r = t.range(of: " - ") {
            return (String(t[..<r.lowerBound]).trimmingCharacters(in: .whitespaces),
                    String(t[r.upperBound...]).trimmingCharacters(in: .whitespaces), genero)
        }
        return ("", t, genero)
    }

    static func problemaSimple(_ c: [String: Any]) -> String {
        let acc = str(c["accion"]).lowercased()
        let raw = (str(c["propuesta"]).isEmpty ? str(c["motivo"]) : str(c["propuesta"])).lowercased()
        if acc == "alternativa" || raw.contains("alternativa") {
            return "YouTube Music la dejó no disponible. Encontré otra versión oficial para agregar a la misma lista."
        }
        if acc == "subida" || raw.contains("subir") {
            return "YouTube Music la dejó no disponible. Podemos subir tu archivo del Mac a la misma lista."
        }
        if str(c["kind"]).contains("viva") || raw.contains("sigue vivo") || raw.contains("no está en la lista") {
            return "Esta canción sigue en YouTube Music, pero no está en la lista. Puede que la hayas sacado a propósito."
        }
        return "YouTube Music la dejó no disponible. Podemos buscar otra versión oficial o subir la tuya."
    }

    // MARK: Time helpers

    static func humanLleva(_ seg: Int) -> String {
        let s = max(0, seg)
        if s < 60 { return "\(s) s" }
        let m = s / 60
        if m < 60 { return m == 1 ? "1 min" : "\(m) min" }
        let h = m / 60, r = m % 60
        if r == 0 { return h == 1 ? "1 h" : "\(h) h" }
        return "\(h) h \(r) min"
    }

    static func cuandoCorrida(_ run: [String]) -> String {
        var found: Date?
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = tz
        f.dateFormat = "yyyy-MM-dd HH:mm"
        for l in run {
            if let m = match(#"(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})(?::\d{2})?"#, l), let d = f.date(from: m[1] + " " + m[2]) {
                found = d
            }
        }
        return formatearCuando(found)
    }

    static func cuandoDeISO(_ raw: String) -> String {
        let s = raw.trimmingCharacters(in: .whitespaces)
        guard !s.isEmpty else { return "" }
        let iso = ISO8601DateFormatter()
        iso.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let d = iso.date(from: s) { return formatearCuando(d) }
        iso.formatOptions = [.withInternetDateTime]
        if let d = iso.date(from: s) { return formatearCuando(d) }
        // Python isoformat with microseconds: trim to milliseconds.
        if let m = match(#"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(\.\d+)?([+-]\d{2}:\d{2}|Z)?$"#, s) {
            let f = DateFormatter()
            f.locale = Locale(identifier: "en_US_POSIX")
            f.timeZone = tz
            f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
            if m[3].isEmpty, let d = f.date(from: m[1]) { return formatearCuando(d) }
            iso.formatOptions = [.withInternetDateTime]
            if let d = iso.date(from: m[1] + (m[3] == "Z" ? "Z" : m[3])) { return formatearCuando(d) }
        }
        return ""
    }

    static func formatearCuando(_ d: Date?) -> String {
        guard let d else { return "" }
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = tz
        let f = DateFormatter()
        f.timeZone = tz
        f.dateFormat = "HH:mm"
        let hora = f.string(from: d)
        if cal.isDate(d, inSameDayAs: Date()) { return "hoy a las \(hora)" }
        let meses = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
        let c = cal.dateComponents([.day, .month], from: d)
        return "\(c.day ?? 1) \(meses[(c.month ?? 1) - 1]), \(hora)"
    }

    static func plural(_ n: Int, _ uno: String, _ muchos: String) -> String { n == 1 ? uno : muchos }

    // MARK: Processes

    struct Job { let pid: Int32; let kind: String; let etime: Int }

    private static let jobsLock = NSLock()
    private nonisolated(unsafe) static var cachedJobs: [Job] = []
    private nonisolated(unsafe) static var cachedJobsAt = Date.distantPast

    /// Live download/recovery runs, cheaply: the lock file's PID with `kill(pid, 0)`, and
    /// last known PIDs re-checked the same way. The full `ps -ax` scan runs at most once
    /// every 30 s (not every 2 s), or on demand before starting a run.
    static func jobsVivos(exact: Bool = false) -> [Job] {
        jobsLock.lock()
        defer { jobsLock.unlock() }

        var jobs: [Job] = []
        if let lockJob = lockJob() { jobs.append(lockJob) }

        let stale = Date().timeIntervalSince(cachedJobsAt) > 30
        if exact || stale {
            cachedJobs = scanJobs()
            cachedJobsAt = Date()
        } else {
            let elapsed = Int(Date().timeIntervalSince(cachedJobsAt))
            cachedJobs = cachedJobs
                .filter { kill($0.pid, 0) == 0 }
                .map { Job(pid: $0.pid, kind: $0.kind, etime: $0.etime + elapsed) }
            cachedJobsAt = Date()
        }
        for job in cachedJobs where !jobs.contains(where: { $0.pid == job.pid }) {
            jobs.append(job)
        }
        return jobs
    }

    /// `descargar_faltantes.lock` holds the running script's PID; its mtime is the start.
    private static func lockJob() -> Job? {
        guard let raw = try? String(contentsOf: lock, encoding: .utf8),
              let pid = Int32(raw.trimmingCharacters(in: .whitespacesAndNewlines)),
              pid > 0, kill(pid, 0) == 0 else { return nil }
        let started = (try? FileManager.default.attributesOfItem(atPath: lock.path)[.modificationDate] as? Date) ?? Date()
        return Job(pid: pid, kind: "descargas", etime: max(0, Int(Date().timeIntervalSince(started))))
    }

    private static func scanJobs() -> [Job] {
        guard let out = runCapture("/bin/ps", ["-ax", "-o", "pid=,state=,etime=,args="]) else { return [] }
        var hits: [Job] = []
        for raw in out.split(separator: "\n") {
            let parts = raw.split(separator: " ", maxSplits: 3, omittingEmptySubsequences: true).map(String.init)
            guard parts.count == 4 else { continue }
            let args = parts[3]
            if args.lowercased().contains("cursor-agent") || args.contains("visor.py") || parts[1].contains("Z") { continue }
            let toks = args.split(separator: " ").map(String.init)
            guard let exe = toks.first.map({ ($0 as NSString).lastPathComponent.lowercased() }),
                  ["python3", "python", "python3.15", "python3.14", "python3.13"].contains(exe) else { continue }
            let names = toks.map { ($0 as NSString).lastPathComponent }
            let kind: String
            if names.contains("descargar_faltantes.py") { kind = "descargas" } else if names.contains("recuperar_ytm_caidas.py") { kind = "recuperar" } else { continue }
            let segs = parts[2].split(whereSeparator: { $0 == "-" || $0 == ":" }).compactMap { Int($0) }
            let mult = [1, 60, 3600, 86400]
            let etime = segs.reversed().enumerated().reduce(0) { $0 + $1.element * mult[min($1.offset, 3)] }
            hits.append(Job(pid: Int32(parts[0]) ?? 0, kind: kind, etime: etime))
        }
        return hits
    }

    static func lockPidVivo() -> Bool {
        guard let raw = try? String(contentsOf: lock, encoding: .utf8),
              let pid = Int32(raw.trimmingCharacters(in: .whitespacesAndNewlines)) else { return false }
        return kill(pid, 0) == 0
    }

    /// Starts a long script in the background, logging to the same file the Downloader reads.
    /// Returns an error message, or nil when it started.
    static func arrancar(script: URL, args: [String], etiqueta: String) -> String? {
        if !jobsVivos(exact: true).isEmpty { return "Ya hay una revisión en curso." }
        if FileManager.default.fileExists(atPath: lock.path) && !lockPidVivo() {
            try? FileManager.default.removeItem(at: lock)
        }
        guard FileManager.default.fileExists(atPath: script.path),
              FileManager.default.isExecutableFile(atPath: python) else { return "No pude arrancar la revisión." }
        try? FileManager.default.createDirectory(at: log.deletingLastPathComponent(), withIntermediateDirectories: true)
        if !FileManager.default.fileExists(atPath: log.path) { FileManager.default.createFile(atPath: log.path, contents: nil) }
        let f = DateFormatter()
        f.timeZone = tz
        f.dateFormat = "yyyy-MM-dd HH:mm:ss"
        guard let fh = try? FileHandle(forWritingTo: log) else { return "No pude arrancar la revisión." }
        _ = try? fh.seekToEnd()
        fh.write(Data("\n—— \(f.string(from: Date())) \(etiqueta) ——\n".utf8))
        let p = Process()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = ["-u", script.path] + args
        p.currentDirectoryURL = neo
        var env = pythonEnv()
        env["PYTHONUNBUFFERED"] = "1"
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + (env["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin")
        p.environment = env
        p.standardInput = FileHandle.nullDevice
        p.standardOutput = fh
        p.standardError = fh
        do { try p.run() } catch { try? fh.close(); return "No pude arrancar la revisión." }
        try? fh.close()
        return nil
    }

    private static let finderLock = NSLock()
    private static var lastFinderCheck = Date.distantPast

    /// Runs `confirmar_borrados.py --detectar-finder` (same rules descargar_faltantes.py uses):
    /// files that were in the Mac inventory and are gone from disk become pending
    /// Records Finder / ⌘⌫ deletions into borradas_mac.json for the background mirror (espejo.py). Returns how many new ones it recorded.
    @discardableResult
    static func detectarBorradasFinder(force: Bool = false) -> Int {
        finderLock.lock()
        guard force || Date().timeIntervalSince(lastFinderCheck) > 60 else {
            finderLock.unlock()
            return 0
        }
        lastFinderCheck = Date()
        finderLock.unlock()
        let script = scripts.appendingPathComponent("confirmar_borrados.py")
        guard FileManager.default.fileExists(atPath: script.path),
              let out = runCapture(python, [script.path, "--detectar-finder"], cwd: neo, timeout: 60),
              let line = out.split(separator: "\n").last,
              let obj = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any] else { return 0 }
        return obj["n"] as? Int ?? 0
    }

    static func correrAccion(_ accion: String, ids: [String], todas: Bool) -> (ok: Bool, error: String?) {
        var args = [acciones.path, accion]
        if todas { args.append("--todas") }
        args += ids
        guard let out = runCapture(python, args, cwd: neo, timeout: 600),
              let line = out.split(separator: "\n").last,
              let obj = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any] else {
            return (false, "No pude completar eso.")
        }
        return ((obj["ok"] as? Bool) ?? false, obj["error"] as? String)
    }

    /// After ⌘⌫ in the app: take the songs out of their genre playlist and Videoteca 🌌 in
    /// YouTube Music (espejo.py, local session first). Offline, they stay pending in
    /// borradas_mac.json so the background mirror and the 🔔 bell can pick them up.
    static func sacarBorradasDeYTM(ids: [String]) {
        let clean = ids.filter { !$0.isEmpty }
        guard !clean.isEmpty else { return }
        _ = runCapture(python, [acciones.path, "borrar-mac"] + clean, cwd: neo, timeout: 600)
    }

    static func descartar(_ ids: [String]) -> Bool {
        var data = jsonObject(pend) as? [String: Any] ?? ["casos": [], "avisos": [], "duplicados": [], "descartadas": [], "generado": ""]
        var ya = Set((data["descartadas"] as? [Any] ?? []).map { str($0).trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty })
        ya.formUnion(ids)
        data["descartadas"] = ya.sorted()
        data["casos"] = (data["casos"] as? [[String: Any]] ?? []).filter { !ya.contains(str($0["id"]).trimmingCharacters(in: .whitespaces)) }
        if str(data["generado"]).isEmpty {
            let f = DateFormatter()
            f.timeZone = tz
            f.dateFormat = "yyyy-MM-dd HH:mm:ss"
            data["generado"] = f.string(from: Date())
        }
        guard var out = try? JSONSerialization.data(withJSONObject: data, options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]) else { return false }
        out.append(0x0A)
        let tmp = pend.deletingLastPathComponent().appendingPathComponent("." + pend.lastPathComponent + ".tmp")
        do {
            try out.write(to: tmp)
            _ = try FileManager.default.replaceItemAt(pend, withItemAt: tmp)
            return true
        } catch {
            return false
        }
    }

    static func runCapture(_ exe: String, _ args: [String], cwd: URL? = nil, stdin: Data? = nil, timeout: TimeInterval = 20) -> String? {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: exe)
        p.arguments = args
        if let cwd { p.currentDirectoryURL = cwd }
        p.environment = pythonEnv()
        let outPipe = Pipe()
        p.standardOutput = outPipe
        p.standardError = FileHandle.nullDevice
        let inPipe = Pipe()
        p.standardInput = stdin == nil ? FileHandle.nullDevice : inPipe
        do { try p.run() } catch { return nil }
        if let stdin {
            inPipe.fileHandleForWriting.write(stdin)
            try? inPipe.fileHandleForWriting.close()
        }
        let killer = DispatchWorkItem { if p.isRunning { p.terminate() } }
        DispatchQueue.global().asyncAfter(deadline: .now() + timeout, execute: killer)
        let data = outPipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        killer.cancel()
        return String(decoding: data, as: UTF8.self)
    }

    // MARK: Confirmations (port of confirmar_borrados.py rules)

    struct Pendiente {
        let ident: String; let title: String; let artist: String; let path: String
        var origen: String = ""

        /// «🧯 Hip-Hop · la borraste en el Finder»: folder + origin, only what is known.
        var nota: String {
            var partes: [String] = []
            let carpeta = URL(fileURLWithPath: path).deletingLastPathComponent().lastPathComponent
            if !path.isEmpty, !carpeta.isEmpty, carpeta != "Music" { partes.append(carpeta) }
            if origen == "finder" { partes.append("la borraste en el Finder") }
            return partes.joined(separator: " · ")
        }
    }

    static func items(_ url: URL) -> [[String: Any]] {
        let obj = jsonObject(url)
        if let arr = obj as? [[String: Any]] { return arr }
        return (obj as? [String: Any])?["items"] as? [[String: Any]] ?? []
    }

    static func pendientesBorradasMac() -> [Pendiente] {
        let pend = items(borradasURL).filter { (str($0["status"]).isEmpty ? "pending" : str($0["status"])) == "pending" }
        guard !pend.isEmpty else { return [] }
        let (ids, claves) = YTMIndex.shared.current()
        var out: [Pendiente] = []
        for it in pend {
            let vid = videoIdOK(it["videoId"])
            let k = Clave.clave(str(it["artist"]), str(it["title"]))
            let inYTM = (!vid.isEmpty && ids.contains(vid))
            let porClave = !k.isEmpty ? claves[k] : nil
            guard inYTM || porClave != nil else { continue }
            let videoId = vid.isEmpty ? (porClave ?? "") : vid
            let ident = str(it["id"]).isEmpty ? videoId : str(it["id"])
            out.append(Pendiente(ident: ident, title: str(it["title"]).isEmpty ? "Canción sin título" : str(it["title"]),
                                 artist: str(it["artist"]), path: str(it["path"]), origen: str(it["origen"])))
        }
        return out
    }

    static func pendientesRetiradasYTM() -> [Pendiente] {
        items(retiradasURL).compactMap { it in
            guard (str(it["status"]).isEmpty ? "pending" : str(it["status"])) == "pending" else { return nil }
            let path = str(it["path"]).precomposedStringWithCanonicalMapping
            guard path.isEmpty || FileManager.default.fileExists(atPath: path) else { return nil }
            let ident = [str(it["id"]), videoIdOK(it["videoId"]), path].first { !$0.isEmpty } ?? ""
            return Pendiente(ident: ident, title: str(it["title"]).isEmpty ? "Canción sin título" : str(it["title"]),
                             artist: str(it["artist"]), path: path)
        }
    }

    static func videoIdOK(_ v: Any?) -> String {
        let s = str(v).trimmingCharacters(in: .whitespaces)
        return match(#"^[A-Za-z0-9_-]{11}$"#, s) != nil ? s : ""
    }

    // MARK: Small utilities

    static func jsonObject(_ url: URL) -> Any? {
        guard let d = try? Data(contentsOf: url) else { return nil }
        return try? JSONSerialization.jsonObject(with: d)
    }

    static func str(_ v: Any?) -> String {
        switch v {
        case let s as String: return s
        case let n as NSNumber: return n.stringValue
        default: return ""
        }
    }

    private static var regexCache: [String: NSRegularExpression] = [:]
    private static let regexLock = NSLock()

    static func regex(_ p: String, options: NSRegularExpression.Options = []) -> NSRegularExpression? {
        let key = "\(options.rawValue)|\(p)"
        regexLock.lock(); defer { regexLock.unlock() }
        if let r = regexCache[key] { return r }
        let r = try? NSRegularExpression(pattern: p, options: options)
        regexCache[key] = r
        return r
    }

    /// Returns capture groups ("" when a group didn't participate), or nil on no match.
    static func match(_ p: String, _ s: String) -> [String]? {
        guard let re = regex(p), let m = re.firstMatch(in: s, range: NSRange(s.startIndex..., in: s)) else { return nil }
        return (0..<m.numberOfRanges).map { i in Range(m.range(at: i), in: s).map { String(s[$0]) } ?? "" }
    }

    static func replace(_ p: String, in s: String, with t: String, options: NSRegularExpression.Options = []) -> String {
        guard let re = regex(p, options: options) else { return s }
        return re.stringByReplacingMatches(in: s, range: NSRange(s.startIndex..., in: s), withTemplate: t)
    }

    static func split(_ p: String, _ s: String) -> String {
        guard let re = regex(p), let m = re.firstMatch(in: s, range: NSRange(s.startIndex..., in: s)),
              let r = Range(m.range, in: s) else { return s }
        return String(s[..<r.lowerBound])
    }
}

extension Notification.Name {
    /// Posted when the Downloader notices songs deleted in the Finder, so the library drops them.
    static let videotecaFinderDeletionsDetected = Notification.Name("VideotecaFinderDeletionsDetected")
}

// MARK: - Same song key as confirmar_borrados.clave()

enum Clave {
    static let featTail = #"(?i)\s*[\(\[]?\s*(feat\.?|ft\.?|featuring|con)\s+.+$"#
    static let noiseParens = #"""
    \s*[\(\[]\s*(
        official(\s*music)?\s*(video|audio)
        | official | lyric(s)?(\s*video)? | visualizer | audio
        | video(\s*oficial)? | music\s*video | hq | hd | 4k
        | remaster(ed)? | explicit | radio\s*edit
    )\s*[\)\]]
    """#

    static func fold(_ s: String) -> String {
        let sinMarcas = String(String.UnicodeScalarView(s.decomposedStringWithCanonicalMapping.unicodeScalars.filter {
            $0.properties.generalCategory != .nonspacingMark
        }))
        var t = sinMarcas.lowercased()
        t = DownloaderEngine.replace(#"[^\w\s]+"#, in: t, with: " ")
        t = DownloaderEngine.replace(#"\s+"#, in: t, with: " ")
        return t.trimmingCharacters(in: .whitespaces)
    }

    static func cleanTitle(_ s: String) -> String {
        var t = DownloaderEngine.replace(noiseParens, in: s, with: "", options: [.caseInsensitive, .allowCommentsAndWhitespace])
        t = DownloaderEngine.replace(featTail, in: t, with: "")
        return fold(t)
    }

    static func cleanArtist(_ s: String) -> String { fold(DownloaderEngine.replace(featTail, in: s, with: "")) }

    static func clave(_ artist: String, _ title: String) -> String {
        let a = cleanArtist(artist), t = cleanTitle(title)
        return (a.isEmpty || t.isEmpty) ? "" : "\(a)|\(t)"
    }
}

/// videoIds and song keys currently in YouTube Music playlists + likes, cached by file date.
final class YTMIndex: @unchecked Sendable {
    static let shared = YTMIndex()
    private let lock = NSLock()
    private var stamp: Date?
    private var ids: Set<String> = []
    private var claves: [String: String] = [:]

    func current() -> (Set<String>, [String: String]) {
        let url = DownloaderEngine.libraryURL
        let mtime = (try? url.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate
        lock.lock(); defer { lock.unlock() }
        if let mtime, mtime == stamp { return (ids, claves) }
        var newIDs = Set<String>()
        var newClaves: [String: String] = [:]
        let data = DownloaderEngine.jsonObject(url) as? [String: Any] ?? [:]
        var tracks: [[String: Any]] = []
        if let pls = data["playlists"] as? [[String: Any]] {
            for pl in pls { tracks += pl["tracks"] as? [[String: Any]] ?? [] }
        } else if let pls = data["playlists"] as? [String: [String: Any]] {
            for pl in pls.values { tracks += pl["tracks"] as? [[String: Any]] ?? [] }
        }
        var liked: Any? = data["liked"] ?? data["likes"]
        if let d = liked as? [String: Any] { liked = d["tracks"] }
        tracks += liked as? [[String: Any]] ?? []
        for t in tracks {
            let vid = DownloaderEngine.videoIdOK(t["videoId"])
            guard !vid.isEmpty else { continue }
            newIDs.insert(vid)
            let k = Clave.clave(Self.artista(t), DownloaderEngine.str(t["title"]))
            if !k.isEmpty { newClaves[k] = vid }
        }
        ids = newIDs
        claves = newClaves
        stamp = mtime
        return (ids, claves)
    }

    private static func artista(_ t: [String: Any]) -> String {
        let ar = t["artist"] ?? t["artists"] ?? t["channelTitle"]
        if let list = ar as? [Any] {
            return list.map { a -> String in
                if let d = a as? [String: Any] { return DownloaderEngine.str(d["name"] ?? d["artist"]) }
                return DownloaderEngine.str(a)
            }.filter { !$0.isEmpty }.joined(separator: ", ")
        }
        let s = DownloaderEngine.str(ar)
        return s
    }
}

/// Finds the downloaded file for a song in ~/Music (for its cover), cached for 90 s.
final class MusicIndex: @unchecked Sendable {
    static let shared = MusicIndex()
    private let lock = NSLock()
    private var builtAt = Date.distantPast
    private var map: [String: URL] = [:]
    private var memo: [String: URL?] = [:]

    func buscar(artist: String, title: String, hint: String = "") -> URL? {
        if !hint.isEmpty {
            let u = URL(fileURLWithPath: hint).resolvingSymlinksInPath()
            if DownloaderEngine.audioExts.contains(u.pathExtension.lowercased()),
               u.path.hasPrefix(DownloaderEngine.music.path + "/"),
               FileManager.default.fileExists(atPath: u.path) { return u }
        }
        guard !(artist.isEmpty && title.isEmpty) else { return nil }
        lock.lock(); defer { lock.unlock() }
        rebuildIfNeeded()
        let key = "\(artist)\u{1}\(title)"
        if let hit = memo[key] { return hit }
        let clave = Self.norm("\(artist) \(title)")
        var found: URL?
        if !clave.isEmpty {
            if let exact = map[clave] {
                found = exact
            } else {
                var best = 0
                for (k, u) in map where k.contains(clave) || clave.contains(k) {
                    let n = min(k.count, clave.count)
                    if n > best { best = n; found = u }
                }
            }
        }
        if memo.count > 5000 { memo.removeAll() }
        memo[key] = found
        return found
    }

    private func rebuildIfNeeded() {
        guard Date().timeIntervalSince(builtAt) > 90 || map.isEmpty && Date().timeIntervalSince(builtAt) > 10 else { return }
        var m: [String: URL] = [:]
        let fm = FileManager.default
        let folders = (try? fm.contentsOfDirectory(at: DownloaderEngine.music, includingPropertiesForKeys: [.isDirectoryKey], options: [.skipsHiddenFiles])) ?? []
        for folder in folders where (try? folder.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true {
            let files = (try? fm.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil, options: [.skipsHiddenFiles])) ?? []
            for f in files where DownloaderEngine.audioExts.contains(f.pathExtension.lowercased()) {
                m[Self.norm(f.deletingPathExtension().lastPathComponent)] = f
            }
        }
        map = m
        memo.removeAll()
        builtAt = Date()
    }

    static func norm(_ s: String) -> String {
        let ascii = String(String.UnicodeScalarView(s.decomposedStringWithCompatibilityMapping.unicodeScalars.filter(\.isASCII)))
        return DownloaderEngine.replace(#"[^a-z0-9]+"#, in: ascii.lowercased(), with: " ").trimmingCharacters(in: .whitespaces)
    }
}
