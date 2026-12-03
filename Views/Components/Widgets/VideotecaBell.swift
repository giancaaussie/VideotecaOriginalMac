import AppKit
import SwiftUI

// MARK: - Model

/// One real, actionable notice from Videoteca/Downloader/notificaciones.json
/// (written by espejo.py / notificaciones.py). Never technical logs.
struct VideotecaAviso: Identifiable, Hashable, Sendable {
    enum Tipo: String, Sendable {
        case bajaYouTube = "baja_youtube", papeleraYTM = "papelera_ytm", sesion
        case subidaPendiente = "subida_pendiente"
    }

    let id: String
    let tipo: Tipo
    let estado: String
    let titulo: String
    let artista: String
    let origen: String
    let detalle: String
    let videoId: String
    /// Last upload error written by subir_ytm_comet.py (empty when fine).
    var errorSubida: String = ""

    var nueva: Bool { estado == "nueva" }
}

// MARK: - Store

@MainActor
final class VideotecaBellStore: ObservableObject {
    static let shared = VideotecaBellStore()

    @Published private(set) var avisos: [VideotecaAviso] = []
    @Published private(set) var trabajando: Set<String> = []

    static let carpeta = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/Videoteca/Downloader", isDirectory: true)
    static let archivo = carpeta.appendingPathComponent("notificaciones.json")
    static let script = DownloaderEngine.scripts.appendingPathComponent("notificaciones.py")
    static let subir = DownloaderEngine.scripts.appendingPathComponent("subir_ytm_comet.py")

    /// Status line per notice for «Subir a YT Music» (errors stay until the next try).
    @Published private(set) var estadoSubida: [String: String] = [:]

    private var lastStamp = ""
    private var loop: Task<Void, Never>?

    var noLeidas: Int { avisos.filter(\.nueva).count }

    func start() {
        guard loop == nil else { return }
        reload(force: true)
        // A cheap stat every 20 s; the JSON is only re-read when it changed.
        loop = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 20 * 1_000_000_000)
                self?.reload()
            }
        }
    }

    func reload(force: Bool = false) {
        let url = Self.archivo
        let attrs = try? FileManager.default.attributesOfItem(atPath: url.path)
        let stamp = "\((attrs?[.size] as? NSNumber)?.intValue ?? -1):\((attrs?[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0)"
        guard force || stamp != lastStamp else { return }
        lastStamp = stamp
        let nuevos = Self.leer()
        if nuevos != avisos { avisos = nuevos }
    }

    nonisolated static func leer() -> [VideotecaAviso] {
        guard let data = try? Data(contentsOf: archivo),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let items = obj["items"] as? [[String: Any]] else { return [] }
        var vistos = Set<String>()
        return items.compactMap { it in
            let estado = it["estado"] as? String ?? "nueva"
            guard estado == "nueva" || estado == "vista",
                  let id = it["id"] as? String, vistos.insert(id).inserted,
                  let tipo = VideotecaAviso.Tipo(rawValue: it["tipo"] as? String ?? "") else { return nil }
            return VideotecaAviso(
                id: id, tipo: tipo, estado: estado,
                titulo: (it["titulo"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? "Canción sin título",
                artista: it["artista"] as? String ?? "",
                origen: it["origen"] as? String ?? "",
                detalle: it["detalle"] as? String ?? "",
                videoId: it["videoId"] as? String ?? (it["video_id"] as? String ?? ""),
                errorSubida: it["error_subida"] as? String ?? ""
            )
        }
    }

    /// Opening the bell marks everything as seen (badge off), without hiding anything.
    func marcarVistas() {
        guard noLeidas > 0 else { return }
        editar { items in
            for i in items.indices where (items[i]["estado"] as? String ?? "nueva") == "nueva" {
                items[i]["estado"] = "vista"
            }
        }
    }

    /// One click: hide every notice. They stay remembered so they never come back.
    func limpiar() {
        editar { items in
            for i in items.indices {
                let e = items[i]["estado"] as? String ?? "nueva"
                if e == "nueva" || e == "vista" { items[i]["estado"] = "descartada" }
            }
        }
    }

    func accion(_ cual: String, _ aviso: VideotecaAviso) {
        guard !trabajando.contains(aviso.id) else { return }
        trabajando.insert(aviso.id)
        let id = aviso.id
        Task.detached(priority: .userInitiated) {
            _ = DownloaderEngine.runCapture(DownloaderEngine.python, [Self.script.path, cual, id],
                                            cwd: Self.carpeta, timeout: 900)
            await MainActor.run {
                let s = VideotecaBellStore.shared
                s.trabajando.remove(id)
                s.reload(force: true)
                DownloaderStore.shared.refresh()
                AppCoordinator.shared?.libraryManager.reloadIfExternalTrashOccurred()
            }
        }
    }

    /// «Subir a YT Music»: subir_ytm_comet.py --notif <id> in the background (☄️ Comet Bot + OAuth).
    func subirYTM(_ aviso: VideotecaAviso) {
        correrSubida(aviso, ["--notif", aviso.id], timeout: 1500, mensaje: "Subiendo con Comet Bot…")
    }

    /// «Omitir»: never ask again for this videoId (subidas_omitidas.json).
    func omitirSubida(_ aviso: VideotecaAviso) {
        avisos.removeAll { $0.id == aviso.id }
        correrSubida(aviso, ["--omitir", aviso.id], timeout: 30, mensaje: nil)
    }

    private func correrSubida(_ aviso: VideotecaAviso, _ args: [String], timeout: TimeInterval, mensaje: String?) {
        guard !trabajando.contains(aviso.id) else { return }
        trabajando.insert(aviso.id)
        let id = aviso.id
        if let mensaje { estadoSubida[id] = mensaje }
        Task.detached(priority: .userInitiated) {
            let out = DownloaderEngine.runCapture(DownloaderEngine.python, [Self.subir.path] + args,
                                                  cwd: Self.carpeta, timeout: timeout) ?? ""
            let linea = out.split(separator: "\n").last.map(String.init) ?? ""
            var error: String?
            if let data = linea.data(using: .utf8),
               let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                if (obj["ok"] as? Bool) != true { error = obj["error"] as? String ?? "No pude completar eso." }
            } else {
                error = "No pude completar eso (se cortó el proceso)."
            }
            await MainActor.run {
                let s = VideotecaBellStore.shared
                s.trabajando.remove(id)
                if let error { s.estadoSubida[id] = error } else { s.estadoSubida.removeValue(forKey: id) }
                s.reload(force: true)
                DownloaderStore.shared.refresh()
            }
        }
    }

    private func editar(_ cambio: (inout [[String: Any]]) -> Void) {
        let url = Self.archivo
        guard let data = try? Data(contentsOf: url),
              var obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              var items = obj["items"] as? [[String: Any]] else { return }
        cambio(&items)
        obj["items"] = items
        let f = ISO8601DateFormatter()
        f.timeZone = TimeZone(identifier: "Australia/Brisbane")
        obj["updated"] = f.string(from: Date())
        guard let out = try? JSONSerialization.data(withJSONObject: obj, options: [.prettyPrinted, .sortedKeys]) else { return }
        try? out.write(to: url, options: .atomic)
        reload(force: true)
    }
}

// MARK: - Toolbar bell

struct VideotecaBell: View {
    @ObservedObject private var store = VideotecaBellStore.shared
    @State private var showing = false
    @State private var hovered = false

    var body: some View {
        Button {
            guard !store.avisos.isEmpty else { return }
            showing.toggle()
        } label: {
            ZStack {
                if hovered && !store.avisos.isEmpty {
                    Circle().fill(Color.primary.opacity(0.08)).frame(width: 26, height: 26)
                }
                if store.noLeidas > 0 {
                    Image(systemName: "bell.badge.fill")
                        .symbolRenderingMode(.palette)
                        .foregroundStyle(Color.red, Color.primary.opacity(0.85))
                        .font(.system(size: 14, weight: .medium))
                } else {
                    Image(systemName: "bell")
                        .font(.system(size: 14, weight: .regular))
                        .foregroundStyle(store.avisos.isEmpty ? Color.secondary.opacity(0.55) : Color.primary.opacity(0.8))
                }
            }
            .frame(width: 26, height: 24)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(store.avisos.isEmpty ? "Sin avisos" : "Avisos de Videoteca")
        .onHover { hovered = $0 }
        .popover(isPresented: $showing, arrowEdge: .bottom) {
            VideotecaBellPopover(isPresented: $showing)
        }
        .onChange(of: showing) { _, open in
            if open { store.marcarVistas() }
        }
        .onAppear { store.start() }
        .accessibilityLabel(store.noLeidas > 0 ? "Avisos sin leer: \(store.noLeidas)" : "Avisos")
    }
}

// MARK: - Popover

struct VideotecaBellPopover: View {
    @ObservedObject private var store = VideotecaBellStore.shared
    @Binding var isPresented: Bool

    private var bajas: [VideotecaAviso] { store.avisos.filter { $0.tipo == .bajaYouTube } }
    private var papelera: [VideotecaAviso] { store.avisos.filter { $0.tipo == .papeleraYTM } }
    private var sesion: [VideotecaAviso] { store.avisos.filter { $0.tipo == .sesion } }
    private var subidas: [VideotecaAviso] { store.avisos.filter { $0.tipo == .subidaPendiente } }

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text("Avisos").font(.headline)
                Spacer()
                Button("Limpiar") {
                    store.limpiar()
                    isPresented = false
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
            }
            .padding(12)
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if !sesion.isEmpty { seccionSesion }
                    if !subidas.isEmpty { seccionSubidas }
                    if !bajas.isEmpty { seccionBajas }
                    if !papelera.isEmpty { seccionPapelera }
                }
                .padding(12)
            }
        }
        .frame(width: 380)
        .frame(maxHeight: 460)
    }

    private func titulo(_ t: String, _ symbol: String) -> some View {
        Label(t, systemImage: symbol)
            .font(.system(size: 11, weight: .semibold))
            .textCase(.uppercase)
            .foregroundStyle(.secondary)
    }

    private var seccionSesion: some View {
        VStack(alignment: .leading, spacing: 6) {
            titulo("Sesión local de YouTube Music", "person.crop.circle.badge.exclamationmark")
            ForEach(sesion) { a in
                VStack(alignment: .leading, spacing: 3) {
                    Text(a.titulo).font(.system(size: 13, weight: .semibold))
                    if !a.detalle.isEmpty {
                        Text(a.detalle).font(.system(size: 12)).foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
    }

    private var seccionSubidas: some View {
        VStack(alignment: .leading, spacing: 8) {
            titulo("Bajaron sin ficha", "icloud.and.arrow.up")
            ForEach(subidas) { a in
                VStack(alignment: .leading, spacing: 6) {
                    fila(a)
                    if !a.detalle.isEmpty {
                        Text(a.detalle).font(.system(size: 12)).foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    HStack(spacing: 6) {
                        Button("Subir a YT Music") { store.subirYTM(a) }
                            .buttonStyle(.bordered).controlSize(.small).tint(.accentColor)
                            .disabled(store.trabajando.contains(a.id))
                        Button("Omitir") { store.omitirSubida(a) }
                            .buttonStyle(.bordered).controlSize(.small)
                            .disabled(store.trabajando.contains(a.id))
                        if store.trabajando.contains(a.id) { ProgressView().controlSize(.small) }
                    }
                    if let estado = store.estadoSubida[a.id] ?? (a.errorSubida.isEmpty ? nil : a.errorSubida) {
                        Text(estado).font(.system(size: 11.5))
                            .foregroundStyle(store.trabajando.contains(a.id) ? Color.secondary : Color.red)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
    }

    private var seccionBajas: some View {
        VStack(alignment: .leading, spacing: 8) {
            titulo("Dadas de baja por YouTube", "exclamationmark.icloud")
            ForEach(bajas) { a in
                VStack(alignment: .leading, spacing: 6) {
                    fila(a)
                    HStack(spacing: 6) {
                        boton("Recuperar", a, "recuperar", primary: true)
                        boton("Mantener en Mac", a, "mantener")
                        boton("Sacar", a, "sacar", destructive: true)
                        if store.trabajando.contains(a.id) { ProgressView().controlSize(.small) }
                    }
                }
            }
        }
    }

    private var seccionPapelera: some View {
        VStack(alignment: .leading, spacing: 6) {
            titulo("Movidas a la Papelera desde YouTube Music", "trash")
            let canciones = papelera.filter { $0.origen != "tope" }
            if !canciones.isEmpty {
                Text(canciones.count == 1
                     ? "La sacaste de YouTube Music y su archivo pasó a la Papelera del Mac."
                     : "Sacaste \(canciones.count) canciones de YouTube Music y sus archivos pasaron a la Papelera del Mac.")
                    .font(.system(size: 12)).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ForEach(papelera) { a in
                if a.origen == "tope" {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(a.titulo).font(.system(size: 13, weight: .semibold))
                        Text(a.detalle).font(.system(size: 12)).foregroundStyle(.secondary)
                    }
                } else {
                    fila(a)
                }
            }
        }
    }

    private func fila(_ a: VideotecaAviso) -> some View {
        HStack(spacing: 8) {
            if a.nueva { Circle().fill(Color.accentColor).frame(width: 6, height: 6) }
            VStack(alignment: .leading, spacing: 1) {
                Text(a.titulo).font(.system(size: 13, weight: .medium)).lineLimit(1)
                let sub = [a.artista, a.origen.isEmpty ? "" : "desde \(a.origen)"].filter { !$0.isEmpty }.joined(separator: " · ")
                if !sub.isEmpty { Text(sub).font(.system(size: 11.5)).foregroundStyle(.secondary).lineLimit(1) }
            }
        }
    }

    private func boton(_ t: String, _ a: VideotecaAviso, _ cual: String, primary: Bool = false, destructive: Bool = false) -> some View {
        Button(t) { store.accion(cual, a) }
            .buttonStyle(.bordered)
            .controlSize(.small)
            .tint(primary ? .accentColor : (destructive ? .red : nil))
            .disabled(store.trabajando.contains(a.id))
    }
}
