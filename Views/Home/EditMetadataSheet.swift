import SwiftUI
import AppKit
import UniformTypeIdentifiers

struct MetadataEditorRequest: Identifiable, Equatable {
    let id = UUID()
    let tracks: [Track]
}

struct EditMetadataSheet: View {
    let tracks: [Track]
    let onDismiss: () -> Void

    @EnvironmentObject var libraryManager: LibraryManager

    @State private var title = FieldState()
    @State private var artist = FieldState()
    @State private var album = FieldState()
    @State private var albumArtist = FieldState()
    @State private var genre = FieldState()
    @State private var year = FieldState()
    @State private var trackNumber = FieldState()
    @State private var artwork: Data?
    @State private var artworkDirty = false
    @State private var removeArtwork = false
    @State private var artworkMixed = false
    @State private var isSaving = false
    @State private var errorMessage: String?
    @State private var genreSuggestions: [String] = []

    private var isMulti: Bool { tracks.count > 1 }
    private var mixedPlaceholder: String { String(localized: "Varios valores") }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Divider()
            if let errorMessage {
                Text(errorMessage)
                    .font(.callout)
                    .foregroundStyle(.white)
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(Color.red.opacity(0.85))
            }
            Form {
                artworkRow
                field("Título", state: $title, disabled: false)
                field("Artista", state: $artist, disabled: false)
                field("Álbum", state: $album, disabled: false)
                field("Artista del álbum", state: $albumArtist, disabled: false)
                genreField
                field("Año", state: $year, disabled: false)
                if !isMulti {
                    field("Nº de pista", state: $trackNumber, disabled: false)
                }
            }
            .formStyle(.grouped)
            .disabled(isSaving)
            Divider()
            footer
        }
        .frame(width: 520, height: isMulti ? 620 : 680)
        .onAppear(perform: loadInitialValues)
    }

    private var header: some View {
        HStack(spacing: 10) {
            Image(systemName: "tag")
                .font(.system(size: 16, weight: .semibold))
                .foregroundStyle(Color.accentColor)
            VStack(alignment: .leading, spacing: 2) {
                Text("Editar MetaTags")
                    .font(.headline)
                Text(subtitle)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer()
        }
        .padding(.horizontal, 20)
        .padding(.vertical, 14)
    }

    private var subtitle: String {
        if tracks.count == 1 {
            return tracks[0].url.lastPathComponent
        }
        return String(localized: "\(tracks.count) temas seleccionados")
    }

    private var artworkRow: some View {
        HStack(alignment: .top, spacing: 16) {
            artworkPreview
                .frame(width: 96, height: 96)
                .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                        .stroke(Color.secondary.opacity(0.2), lineWidth: 1)
                )

            VStack(alignment: .leading, spacing: 8) {
                Text("Carátula")
                    .font(.headline)
                if artworkMixed && !artworkDirty {
                    Text(mixedPlaceholder)
                        .foregroundStyle(.secondary)
                        .font(.callout)
                }
                HStack(spacing: 8) {
                    Button("Cambiar carátula…") { chooseArtwork() }
                        .disabled(isSaving)
                    if artwork != nil || artworkMixed {
                        Button("Quitar", role: .destructive) {
                            artwork = nil
                            removeArtwork = true
                            artworkDirty = true
                            artworkMixed = false
                        }
                        .disabled(isSaving)
                    }
                }
            }
            Spacer()
        }
        .padding(.vertical, 4)
    }

    @ViewBuilder
    private var artworkPreview: some View {
        if let artwork, let image = NSImage(data: artwork) {
            Image(nsImage: image)
                .resizable()
                .scaledToFill()
        } else if artworkMixed && !artworkDirty {
            ZStack {
                Color.secondary.opacity(0.12)
                Image(systemName: "photo.on.rectangle.angled")
                    .foregroundStyle(.secondary)
            }
        } else {
            ZStack {
                Color.secondary.opacity(0.12)
                Image(systemName: "music.note")
                    .foregroundStyle(.secondary)
            }
        }
    }

    private func field(_ label: String, state: Binding<FieldState>, disabled: Bool) -> some View {
        TextField(
            "",
            text: Binding(
                get: { state.wrappedValue.text },
                set: { newValue in
                    state.wrappedValue.text = newValue
                    state.wrappedValue.isDirty = true
                    state.wrappedValue.isMixed = false
                }
            ),
            prompt: Text(state.wrappedValue.isMixed ? mixedPlaceholder : "")
        )
        .textFieldStyle(.roundedBorder)
        .disabled(disabled || isSaving)
        .onSubmit { }
        .labeledContentStyle(.automatic)
        // The Form label is applied below via LabeledContent for a native look.
        .transform { view in
            LabeledContent(label) { view }
        }
    }

    private var genreField: some View {
        LabeledContent("Género") {
            HStack(spacing: 8) {
                TextField(
                    "",
                    text: Binding(
                        get: { genre.text },
                        set: { newValue in
                            genre.text = newValue
                            genre.isDirty = true
                            genre.isMixed = false
                        }
                    ),
                    prompt: Text(genre.isMixed ? mixedPlaceholder : "")
                )
                .textFieldStyle(.roundedBorder)

                Menu {
                    ForEach(genreSuggestions, id: \.self) { name in
                        Button(name) {
                            genre.text = name
                            genre.isDirty = true
                            genre.isMixed = false
                        }
                    }
                } label: {
                    Image(systemName: "chevron.down")
                }
                .menuStyle(.borderlessButton)
                .fixedSize()
                .disabled(genreSuggestions.isEmpty)
                .help("Géneros de la biblioteca")
            }
        }
    }

    private var footer: some View {
        HStack {
            if isSaving {
                ProgressView()
                    .controlSize(.small)
                Text("Guardando…")
                    .foregroundStyle(.secondary)
            }
            Spacer()
            Button("Cancelar") { onDismiss() }
                .keyboardShortcut(.cancelAction)
                .disabled(isSaving)
            Button("Guardar") { save() }
                .keyboardShortcut(.defaultAction)
                .buttonStyle(.borderedProminent)
                .tint(Color.accentColor)
                .disabled(isSaving || !hasChanges)
        }
        .padding(16)
    }

    private var hasChanges: Bool {
        title.isDirty
            || artist.isDirty
            || album.isDirty
            || albumArtist.isDirty
            || genre.isDirty
            || year.isDirty
            || trackNumber.isDirty
            || artworkDirty
    }

    private func loadInitialValues() {
        title = FieldState.from(tracks.map(\.title))
        artist = FieldState.from(tracks.map(\.artist))
        album = FieldState.from(tracks.map(\.album))
        albumArtist = FieldState.from(tracks.map { $0.albumArtist ?? "" })
        genre = FieldState.from(tracks.map(\.genre))
        year = FieldState.from(tracks.map(\.year))
        if !isMulti {
            let values = tracks.map { $0.trackNumber.map(String.init) ?? "" }
            trackNumber = FieldState.from(values)
        }

        let arts = tracks.map { $0.albumArtworkData }
        if Set(arts.map { $0?.artworkFingerprint ?? "" }).count > 1 {
            artworkMixed = true
            artwork = arts.compactMap { $0 }.first
        } else {
            artwork = arts.first ?? nil
        }

        let unknown = LibraryFilterType.genres.unknownPlaceholder
        genreSuggestions = libraryManager
            .getLibraryFilterItemsFromDatabase(for: .genres)
            .map(\.name)
            .filter { $0 != unknown }
            .sorted { $0.localizedCaseInsensitiveCompare($1) == .orderedAscending }
    }

    private func chooseArtwork() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.png, .jpeg, .heic, .webP, UTType(filenameExtension: "webp")].compactMap { $0 }
        panel.allowsMultipleSelection = false
        panel.canChooseDirectories = false
        panel.message = String(localized: "Elige una carátula")
        panel.prompt = String(localized: "Elegir")
        guard panel.runModal() == .OK, let url = panel.url else { return }
        guard let data = try? Data(contentsOf: url),
              let jpeg = MetadataImageCoder.jpegData(from: data) else {
            errorMessage = String(localized: "No se pudo leer esa imagen")
            return
        }
        artwork = jpeg
        removeArtwork = false
        artworkDirty = true
        artworkMixed = false
        errorMessage = nil
    }

    private func save() {
        errorMessage = nil
        var fields = MetadataTagWriter.Fields()
        if title.isDirty { fields.title = title.text }
        if artist.isDirty { fields.artist = artist.text }
        if album.isDirty { fields.album = album.text }
        if albumArtist.isDirty { fields.albumArtist = albumArtist.text }
        if genre.isDirty { fields.genre = genre.text }
        if year.isDirty { fields.year = year.text }
        if !isMulti, trackNumber.isDirty {
            fields.trackNumber = Int(trackNumber.text.trimmingCharacters(in: .whitespacesAndNewlines))
        }
        if artworkDirty {
            if removeArtwork {
                fields.removeArtwork = true
            }
        }
        let artToSave: Data? = artworkDirty && !removeArtwork ? artwork : nil
        isSaving = true
        Task {
            let result = await libraryManager.saveEditedMetadata(
                tracks: tracks,
                fields: fields,
                artworkData: artToSave
            )
            await MainActor.run {
                isSaving = false
                if result.failures.isEmpty {
                    onDismiss()
                    return
                }
                let lines = result.failures.map { "\($0.track.filename): \($0.message)" }
                errorMessage = lines.joined(separator: "\n")
            }
        }
    }
}

private struct FieldState {
    var text = ""
    var isMixed = false
    var isDirty = false

    static func from(_ values: [String]) -> FieldState {
        let unique = Set(values)
        if unique.count <= 1 {
            return FieldState(text: values.first ?? "", isMixed: false)
        }
        return FieldState(text: "", isMixed: true)
    }
}

private extension View {
    func transform<T: View>(@ViewBuilder _ t: (Self) -> T) -> T { t(self) }
}
