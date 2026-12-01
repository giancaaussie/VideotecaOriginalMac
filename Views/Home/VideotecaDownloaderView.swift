import AVFoundation
import SwiftUI

/// 100 % native Downloader: status, live progress and the four review tabs.
/// Reads Videoteca/Downloader's files straight from disk through `DownloaderStore` (no server, no web view).
struct VideotecaDownloaderView: View {
    /// Whether the Downloader is on screen (refreshes every 2 s then, every 15 s otherwise).
    var isActive: Bool = true
    var compact: Bool = false
    @ObservedObject private var store = DownloaderStore.shared
    @State private var tab: Tab = .descargas
    @State private var pregunta: Pregunta?

    enum Tab: String, CaseIterable, Identifiable {
        case descargas, recup, borradas, retiradas
        var id: String { rawValue }
        var titulo: String {
            switch self {
            case .descargas: return "Descargas"
            case .recup: return "Recuperaciones"
            case .borradas: return "Borradas en Mac"
            case .retiradas: return "Retiradas de YT Music"
            }
        }
    }

    struct Pregunta: Identifiable {
        let id = UUID()
        let titulo: String
        let boton: String
        let destructiva: Bool
        let accion: () -> Void
    }

    private var s: DownloaderSnapshot { store.snapshot }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                header
                statusCard
                if s.vivo { heroCard }
                tabBar
                pane
                    .animation(.easeOut(duration: 0.18), value: tab)
            }
            .padding(.horizontal, compact ? 16 : 28)
            .padding(.vertical, compact ? 16 : 22)
            .frame(maxWidth: 860, alignment: .leading)
            .frame(maxWidth: .infinity, alignment: .center)
        }
        .scrollIndicators(.automatic)
        .background(Color(nsColor: .windowBackgroundColor).opacity(compact ? 1 : 0))
        .onAppear {
            store.prepare()
            store.isActive = isActive
        }
        .onChange(of: isActive) { _, active in store.isActive = active }
        .alert(pregunta?.titulo ?? "", isPresented: Binding(get: { pregunta != nil }, set: { if !$0 { pregunta = nil } })) {
            if let p = pregunta {
                Button(p.boton, role: p.destructiva ? .destructive : nil) { p.accion() }
                Button("Cancelar", role: .cancel) {}
            }
        }
    }

    // MARK: Header

    private var header: some View {
        HStack(alignment: .center, spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Downloader")
                    .font(.system(size: compact ? 22 : 28, weight: .bold, design: .rounded))
                Text("Tu YouTube Music y tu Mac, siempre a la par")
                    .font(.system(size: 12.5))
                    .foregroundStyle(.secondary)
            }
            Spacer(minLength: 8)
            Button {
                tab = .descargas
                store.correrAhora()
            } label: {
                HStack(spacing: 7) {
                    if s.vivo || store.isWorking {
                        ProgressView().controlSize(.small).tint(.white)
                    } else {
                        Image(systemName: "arrow.down.circle.fill")
                    }
                    Text(s.vivo ? "En curso…" : "Correr ahora")
                }
                .font(.system(size: 13.5, weight: .semibold))
                .foregroundStyle(.white)
                .padding(.horizontal, 16)
                .padding(.vertical, 9)
                .background(Capsule().fill(LinearGradient(
                    colors: [Color.accentColor, Color.accentColor.opacity(0.8)], startPoint: .top, endPoint: .bottom)))
                .shadow(color: Color.accentColor.opacity(0.35), radius: 8, y: 3)
                .opacity(s.vivo ? 0.75 : 1)
            }
            .buttonStyle(.plain)
            .disabled(s.vivo || store.isWorking || !store.hasLoaded)
            .help(s.vivo ? "Ya hay una revisión en curso" : "Busca canciones nuevas, las baja y revisa caídas")
        }
    }

    // MARK: Status

    private var pillColor: Color {
        if s.vivo { return .accentColor }
        if s.fase == .detenido || s.fail > 0 { return .orange }
        if s.fase == .listo || s.sinPendientes { return .green }
        return .secondary
    }

    private var statusCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 6) {
                Circle().fill(pillColor).frame(width: 7, height: 7)
                    .overlay(Circle().stroke(pillColor.opacity(0.35), lineWidth: s.vivo ? 4 : 0))
                Text(store.hasLoaded ? s.pillText : "Cargando…")
                    .font(.system(size: 11.5, weight: .semibold))
                    .foregroundStyle(pillColor)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 4)
            .background(Capsule().fill(pillColor.opacity(0.13)))

            Text(store.hasLoaded ? s.estadoTexto : "Leyendo tus descargas…")
                .font(.system(size: compact ? 17 : 20, weight: .semibold))
                .fixedSize(horizontal: false, vertical: true)
            if !s.cuando.isEmpty {
                Text(s.cuando).font(.system(size: 12.5)).foregroundStyle(.secondary)
            }
            notaLinks
            countPills
            if let m = store.mensaje {
                Label(m, systemImage: "checkmark.circle")
                    .font(.system(size: 12.5, weight: .medium))
                    .foregroundStyle(Color.accentColor)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(18)
        .background(card)
    }

    @ViewBuilder private var notaLinks: some View {
        let links: [(String, Tab)] = [
            s.casos.isEmpty ? nil : ("Hay \(s.casos.count) \(s.casos.count == 1 ? "canción para recuperar" : "canciones para recuperar").", Tab.recup),
            s.borradas.isEmpty ? nil : ("Hay \(s.borradas.count) \(s.borradas.count == 1 ? "canción borrada en tu Mac" : "canciones borradas en tu Mac") por confirmar.", Tab.borradas),
            s.retiradas.isEmpty ? nil : ("Hay \(s.retiradas.count) \(s.retiradas.count == 1 ? "canción salida de YouTube Music" : "canciones salidas de YouTube Music") por confirmar.", Tab.retiradas),
        ].compactMap { $0 }
        if !s.nota.isEmpty || !links.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                if !s.nota.isEmpty {
                    Text(s.nota).font(.system(size: 13)).foregroundStyle(.secondary)
                }
                ForEach(links, id: \.0) { texto, destino in
                    Button { tab = destino } label: {
                        HStack(spacing: 4) {
                            Text(texto)
                            Image(systemName: "chevron.right").font(.system(size: 9, weight: .bold))
                        }
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(Color.accentColor)
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    @ViewBuilder private var countPills: some View {
        let running = s.vivo && (s.fase == .bajando || s.fase == .descanso)
        if s.ok > 0 || s.fail > 0 || (running && s.skip > 0) {
            HStack(spacing: 8) {
                if running || s.ok > 0 { pill("\(s.ok) \(s.ok == 1 ? "nueva" : "nuevas")", .green) }
                if running && s.skip > 0 { pill("\(s.skip) ya en el Mac", .secondary) }
                if running || s.fail > 0 { pill("\(s.fail) \(s.fail == 1 ? "no se pudo" : "no se pudieron")", .red) }
            }
        }
    }

    private func pill(_ t: String, _ c: Color) -> some View {
        Text(t)
            .font(.system(size: 11.5, weight: .semibold))
            .foregroundStyle(c == .secondary ? Color.secondary : c)
            .padding(.horizontal, 9)
            .padding(.vertical, 3)
            .background(Capsule().fill((c == .secondary ? Color.gray : c).opacity(0.13)))
    }

    // MARK: Hero (live progress)

    private var heroCard: some View {
        let c = s.cancionActual
        let meta: String = {
            if s.fase == .bajando && s.total > 0 { return "\(s.actual) de \(s.total)" }
            if s.fase == .revisando { return "Preparando el listado…" }
            return s.llevamos.isEmpty ? "" : "Llevamos \(s.llevamos)"
        }()
        return VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 16) {
                DownloaderCover(url: c?.fileURL, size: compact ? 64 : 84)
                VStack(alignment: .leading, spacing: 4) {
                    Text(c?.title ?? s.estadoTexto)
                        .font(.system(size: compact ? 16 : 19, weight: .semibold))
                        .lineLimit(2)
                    if let a = c?.artist, !a.isEmpty {
                        Text(a).font(.system(size: 13.5)).foregroundStyle(.secondary).lineLimit(1)
                    }
                    if !meta.isEmpty {
                        Text(meta).font(.system(size: 12, weight: .medium)).foregroundStyle(.tertiary)
                            .monospacedDigit()
                    }
                }
                Spacer(minLength: 0)
            }
            if s.fase == .bajando && s.total > 0 {
                ProgressView(value: Double(min(s.actual, s.total)), total: Double(s.total))
                    .progressViewStyle(.linear)
                    .tint(.accentColor)
            }
        }
        .padding(18)
        .background(
            RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(LinearGradient(colors: [Color.accentColor.opacity(0.16), Color.accentColor.opacity(0.05)],
                                     startPoint: .topLeading, endPoint: .bottomTrailing))
                .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).stroke(Color.accentColor.opacity(0.22)))
        )
    }

    // MARK: Tabs

    private func count(for t: Tab) -> Int {
        switch t {
        case .descargas: return 0
        case .recup: return s.casos.count
        case .borradas: return s.borradas.count
        case .retiradas: return s.retiradas.count
        }
    }

    private var tabBar: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) {
                ForEach(Tab.allCases) { t in
                    let on = tab == t
                    Button { tab = t } label: {
                        HStack(spacing: 6) {
                            Text(t.titulo)
                            let n = count(for: t)
                            if n > 0 {
                                Text("\(n)")
                                    .font(.system(size: 10.5, weight: .bold))
                                    .foregroundStyle(on ? Color.accentColor : .white)
                                    .padding(.horizontal, 6)
                                    .padding(.vertical, 1)
                                    .background(Capsule().fill(on ? Color.white : Color.accentColor))
                            }
                        }
                        .font(.system(size: 12.5, weight: on ? .semibold : .medium))
                        .foregroundStyle(on ? Color.white : Color.primary)
                        .padding(.horizontal, 13)
                        .padding(.vertical, 7)
                        .background(Capsule().fill(on ? Color.accentColor : Color.primary.opacity(0.06)))
                        .contentShape(Capsule())
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    @ViewBuilder private var pane: some View {
        switch tab {
        case .descargas: descargasPane
        case .recup: recupPane
        case .borradas: borradasPane
        case .retiradas: retiradasPane
        }
    }

    private var descargasPane: some View {
        let items = s.canciones.filter { [.ok, .fail, .ahora].contains($0.estado) || (s.vivo && $0.estado == .skip) }
        let nOk = s.canciones.filter { $0.estado == .ok }.count
        return VStack(alignment: .leading, spacing: 10) {
            if items.isEmpty {
                vacio("Todo tranquilo por acá. Cuando bajen canciones nuevas, aparecen en esta lista.")
            } else {
                seccion(s.vivo ? "En esta revisión" : (nOk > 0 ? "Canciones nuevas (\(nOk))" : "Canciones de esta revisión"))
                LazyVStack(spacing: 8) {
                    ForEach(items.prefix(12)) { c in
                        HStack(spacing: 12) {
                            DownloaderCover(url: c.fileURL, size: 44)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(c.title).font(.system(size: 13.5, weight: .semibold)).lineLimit(1)
                                if !c.artist.isEmpty {
                                    Text(c.artist).font(.system(size: 12)).foregroundStyle(.secondary).lineLimit(1)
                                }
                            }
                            Spacer(minLength: 8)
                            tag(for: c.estado)
                        }
                        .padding(10)
                        .background(card)
                    }
                }
            }
        }
    }

    @ViewBuilder private func tag(for e: DownloaderSong.Estado) -> some View {
        switch e {
        case .ok: pill("Nueva", .green)
        case .skip: pill("Ya estaba en el Mac", .secondary)
        case .fail: pill("No se pudo bajar", .red)
        case .ahora: pill("Bajando ahora", .accentColor)
        }
    }

    private var recupPane: some View {
        VStack(alignment: .leading, spacing: 10) {
            if s.casos.isEmpty {
                vacio("No hay nada que recuperar por ahora. Si YouTube Music deja una canción no disponible, aparece acá.")
            } else {
                topAction("Aprobar todas", destructive: false) {
                    pregunta = Pregunta(titulo: "¿Las recuperamos todas? No se borra nada de tu Mac.", boton: "Recuperar todas",
                                        destructiva: false) { store.aprobar(nil); tab = .descargas }
                }
                ForEach(s.casos) { c in
                    casoCard(title: c.title, artist: c.artist, extra: c.playlist, url: c.fileURL, problema: c.problema) {
                        accion("Aprobar", primary: true) { store.aprobar([c.id]); tab = .descargas }
                        accion("Descartar", primary: false) { store.descartar(c.id) }
                    }
                }
            }
            ForEach(s.avisos) { a in
                Label(a.texto, systemImage: "info.circle")
                    .font(.system(size: 12.5))
                    .foregroundStyle(.secondary)
                    .padding(12)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(card)
            }
        }
    }

    private var borradasPane: some View {
        VStack(alignment: .leading, spacing: 10) {
            if s.borradas.isEmpty {
                vacio("Cuando borres una canción en tu Mac, aparece acá si todavía está en YouTube Music. Nada se saca de allá hasta que lo confirmes.")
            } else {
                if s.borradas.count > 1 {
                    topAction("Sacar todas de YT Music", destructive: true) {
                        pregunta = Pregunta(titulo: "¿Las sacamos todas de tus listas de YouTube Music? Tus archivos del Mac no se tocan.",
                                            boton: "Sacar todas", destructiva: true) { store.confirmar(.sacarYTM, ids: [], todas: true) }
                    }
                }
                ForEach(s.borradas) { c in
                    casoCard(title: c.title, artist: c.artist, extra: c.nota, url: c.fileURL,
                             problema: "La sacaste de tu Mac. ¿También la sacamos de YouTube Music, o la dejamos allá sin volver a bajarla?") {
                        accion("Sacar de YT Music", primary: false, destructive: true) {
                            pregunta = Pregunta(titulo: "¿La sacamos de tus listas de YouTube Music? El archivo del Mac ya no está.",
                                                boton: "Sacar", destructiva: true) { store.confirmar(.sacarYTM, ids: [c.id]) }
                        }
                        accion("Mantener en YT Music", primary: true) { store.confirmar(.mantenerYTM, ids: [c.id]) }
                    }
                }
            }
        }
    }

    private var retiradasPane: some View {
        VStack(alignment: .leading, spacing: 10) {
            if s.retiradas.isEmpty {
                vacio("Si sacas una canción de YouTube Music y todavía está en tu Mac, aparece acá. Nada se mueve a la Papelera hasta que lo confirmes.")
            } else {
                if s.retiradas.count > 1 {
                    topAction("Mover todas a la Papelera", destructive: true) {
                        pregunta = Pregunta(titulo: "¿Movemos todas estas canciones a la Papelera del Mac? Las puedes recuperar desde ahí.",
                                            boton: "Mover todas", destructiva: true) { store.confirmar(.papelera, ids: [], todas: true) }
                    }
                }
                ForEach(s.retiradas) { c in
                    casoCard(title: c.title, artist: c.artist, extra: c.nota, url: c.fileURL,
                             problema: "Ya no está en tus listas de YouTube Music. ¿La movemos a la Papelera del Mac, o la dejamos acá?") {
                        accion("Mover a la Papelera", primary: false, destructive: true) {
                            pregunta = Pregunta(titulo: "¿La movemos a la Papelera del Mac? La puedes recuperar desde ahí.",
                                                boton: "Mover a la Papelera", destructiva: true) { store.confirmar(.papelera, ids: [c.id]) }
                        }
                        accion("Mantener en Mac", primary: true) { store.confirmar(.mantenerMac, ids: [c.id]) }
                    }
                }
            }
        }
    }

    // MARK: Building blocks

    private var card: some View {
        RoundedRectangle(cornerRadius: 14, style: .continuous)
            .fill(Color.primary.opacity(0.045))
            .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(Color.primary.opacity(0.07)))
    }

    private func seccion(_ t: String) -> some View {
        Text(t.uppercased())
            .font(.system(size: 11, weight: .semibold))
            .tracking(1.1)
            .foregroundStyle(.secondary)
    }

    private func vacio(_ t: String) -> some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "checkmark.seal").foregroundStyle(Color.accentColor)
            Text(t).font(.system(size: 13)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(card)
    }

    private func topAction(_ t: String, destructive: Bool, _ action: @escaping () -> Void) -> some View {
        HStack {
            Spacer()
            accion(t, primary: !destructive, destructive: destructive, action)
        }
    }

    private func accion(_ t: String, primary: Bool, destructive: Bool = false, _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(t)
                .font(.system(size: 12.5, weight: .semibold))
                .foregroundStyle(primary ? Color.white : (destructive ? Color.red : Color.primary))
                .padding(.horizontal, 13)
                .padding(.vertical, 6)
                .background(Capsule().fill(primary ? Color.accentColor : (destructive ? Color.red.opacity(0.12) : Color.primary.opacity(0.07))))
        }
        .buttonStyle(.plain)
        .disabled(store.isWorking)
    }

    private func casoCard<Actions: View>(title: String, artist: String, extra: String, url: URL?, problema: String,
                                         @ViewBuilder actions: () -> Actions) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 12) {
                DownloaderCover(url: url, size: 48)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.system(size: 14, weight: .semibold)).lineLimit(2)
                    if !artist.isEmpty { Text(artist).font(.system(size: 12.5)).foregroundStyle(.secondary).lineLimit(1) }
                    if !extra.isEmpty { Text(extra).font(.system(size: 12)).foregroundStyle(.tertiary).lineLimit(1) }
                }
                Spacer(minLength: 0)
            }
            Text(problema).font(.system(size: 12.5)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 8) { actions() }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(card)
    }
}

// MARK: - Cover art straight from the downloaded file

struct DownloaderCover: View {
    let url: URL?
    let size: CGFloat
    @State private var image: NSImage?

    var body: some View {
        ZStack {
            if let image {
                Image(nsImage: image).resizable().aspectRatio(contentMode: .fill)
            } else {
                LinearGradient(colors: [Color.accentColor.opacity(0.55), Color.accentColor.opacity(0.25)],
                               startPoint: .topLeading, endPoint: .bottomTrailing)
                Image(systemName: "music.note").font(.system(size: size * 0.36, weight: .medium)).foregroundStyle(.white.opacity(0.9))
            }
        }
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: size * 0.18, style: .continuous))
        .task(id: url) { image = await DownloaderCoverCache.shared.image(for: url) }
    }
}

actor DownloaderCoverCache {
    static let shared = DownloaderCoverCache()
    private var cache: [URL: NSImage] = [:]
    private var misses: Set<URL> = []

    func image(for url: URL?) async -> NSImage? {
        guard let url else { return nil }
        if let hit = cache[url] { return hit }
        if misses.contains(url) { return nil }
        let asset = AVURLAsset(url: url)
        var found: NSImage?
        if let items = try? await asset.load(.commonMetadata) {
            for item in AVMetadataItem.metadataItems(from: items, filteredByIdentifier: .commonIdentifierArtwork) {
                if let data = try? await item.load(.dataValue), let img = NSImage(data: data) {
                    found = Self.thumbnail(img)
                    break
                }
            }
        }
        if let found {
            if cache.count > 200 { cache.removeAll() }
            cache[url] = found
        } else {
            misses.insert(url)
        }
        return found
    }

    private static func thumbnail(_ img: NSImage) -> NSImage {
        let side: CGFloat = 200
        let out = NSImage(size: NSSize(width: side, height: side))
        out.lockFocus()
        NSGraphicsContext.current?.imageInterpolation = .high
        let s = img.size
        let scale = max(side / max(s.width, 1), side / max(s.height, 1))
        let w = s.width * scale, h = s.height * scale
        img.draw(in: NSRect(x: (side - w) / 2, y: (side - h) / 2, width: w, height: h))
        out.unlockFocus()
        return out
    }
}
