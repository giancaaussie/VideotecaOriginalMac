import AppKit
import SwiftUI

// MARK: - Formatting

enum ChileanCountFormat {
    private static let formatter: NumberFormatter = {
        let formatter = NumberFormatter()
        formatter.locale = Locale(identifier: "es_CL")
        formatter.numberStyle = .decimal
        formatter.usesGroupingSeparator = true
        return formatter
    }()

    static func number(_ value: Int) -> String {
        formatter.string(from: NSNumber(value: value)) ?? "\(value)"
    }

    static func labeled(_ value: Int, singular: String, plural: String) -> String {
        "\(number(value)) \(value == 1 ? singular : plural)"
    }

    static func temas(_ value: Int) -> String {
        labeled(value, singular: "tema", plural: "temas")
    }
}

enum VideotecaPalette {
    static let accent = Color(red: 124 / 255, green: 92 / 255, blue: 1)
    static let lilac = Color(red: 167 / 255, green: 139 / 255, blue: 250 / 255)
    static let deepIndigo = Color(red: 28 / 255, green: 12 / 255, blue: 68 / 255)
    static let midPurple = Color(red: 62 / 255, green: 32 / 255, blue: 140 / 255)
    static let nebula = Color(red: 92 / 255, green: 48 / 255, blue: 180 / 255)

    static func color(_ hex: String) -> Color {
        let cleaned = hex.trimmingCharacters(in: CharacterSet.alphanumerics.inverted)
        var int: UInt64 = 0
        Scanner(string: cleaned).scanHexInt64(&int)
        let r = Double((int >> 16) & 0xFF) / 255
        let g = Double((int >> 8) & 0xFF) / 255
        let b = Double(int & 0xFF) / 255
        return Color(red: r, green: g, blue: b)
    }
}

struct SplitMix64: RandomNumberGenerator {
    var state: UInt64

    mutating func next() -> UInt64 {
        state &+= 0x9E3779B97F4A7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58476D1CE4E5B9
        z = (z ^ (z >> 27)) &* 0x94D049BB133111EB
        return z ^ (z >> 31)
    }
}

// MARK: - Galaxy Hero

struct DiscoverHeroBanner: View {
    let trackCount: Int
    let artistCount: Int
    let genreCount: Int
    let onSurprise: () -> Void

    var body: some View {
        TimelineView(.periodic(from: .now, by: 60)) { context in
            banner(at: context.date)
        }
        .padding(.horizontal, 18)
        .padding(.top, 16)
        .padding(.bottom, 16)
    }

    /// Gradient, blurred nebula glows and stars, flattened into one Metal layer by
    /// `.drawingGroup()` so scrolling Descubrir never re-blurs them per frame.
    private var heroBackdrop: some View {
        ZStack {
            RoundedRectangle(cornerRadius: 18, style: .continuous)
                .fill(
                    LinearGradient(
                        colors: [
                            VideotecaPalette.deepIndigo,
                            VideotecaPalette.midPurple,
                            VideotecaPalette.nebula,
                            VideotecaPalette.accent
                        ],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                )

            // Soft nebula glows
            Circle()
                .fill(VideotecaPalette.lilac.opacity(0.28))
                .frame(width: 220, height: 220)
                .blur(radius: 36)
                .offset(x: 280, y: -70)

            Circle()
                .fill(VideotecaPalette.accent.opacity(0.22))
                .frame(width: 160, height: 160)
                .blur(radius: 28)
                .offset(x: -40, y: 50)

            StarfieldView()
        }
        .drawingGroup()
        .clipShape(RoundedRectangle(cornerRadius: 18, style: .continuous))
        .allowsHitTesting(false)
    }

    private func banner(at date: Date) -> some View {
        ZStack(alignment: .bottomLeading) {
            heroBackdrop

            VStack(alignment: .leading, spacing: 10) {
                Text(greeting(at: date))
                    .font(.system(size: 26, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white)
                    .shadow(color: .black.opacity(0.25), radius: 8, y: 2)

                Text(statsLine)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(Color.white.opacity(0.82))

                Button(action: onSurprise) {
                    HStack(spacing: 8) {
                        Image(systemName: Icons.shuffleFill)
                            .font(.system(size: 13, weight: .semibold))
                        Text("Sorpréndeme")
                            .font(.system(size: 13, weight: .semibold))
                    }
                    .foregroundStyle(VideotecaPalette.deepIndigo)
                    .padding(.horizontal, 16)
                    .padding(.vertical, 8)
                    .background(
                        Capsule()
                            .fill(Color.white)
                            .shadow(color: VideotecaPalette.lilac.opacity(0.45), radius: 10, y: 3)
                    )
                }
                .buttonStyle(.plain)
                .padding(.top, 4)
                .accessibilityLabel("Sorpréndeme")
                .accessibilityHint("Reproduce tu biblioteca al azar")
            }
            .padding(22)
        }
        .frame(maxWidth: .infinity, minHeight: 156)
        .overlay(
            RoundedRectangle(cornerRadius: 18, style: .continuous)
                .strokeBorder(Color.white.opacity(0.14), lineWidth: 1)
        )
        .shadow(color: .black.opacity(0.08), radius: 10, y: 4)
    }

    private func greeting(at date: Date) -> String {
        let hour = Calendar.current.component(.hour, from: date)
        switch hour {
        case 5..<12: return "Buenos días, Gianca"
        case 12..<20: return "Buenas tardes, Gianca"
        default: return "Buenas noches, Gianca"
        }
    }

    private var statsLine: String {
        [
            ChileanCountFormat.temas(trackCount),
            ChileanCountFormat.labeled(artistCount, singular: "artista", plural: "artistas"),
            ChileanCountFormat.labeled(genreCount, singular: "género", plural: "géneros")
        ].joined(separator: " · ")
    }
}

private struct StarfieldView: View {
    var body: some View {
        Canvas { context, size in
            var rng = SplitMix64(state: 0xC0FFEE_9A11)
            for index in 0..<70 {
                let x = CGFloat(rng.next() % 10_000) / 10_000 * size.width
                let y = CGFloat(rng.next() % 10_000) / 10_000 * size.height
                let radius: CGFloat = index.isMultiple(of: 11) ? 1.4 : (index.isMultiple(of: 5) ? 0.9 : 0.5)
                let opacity = index.isMultiple(of: 7) ? 0.85 : 0.45
                let rect = CGRect(x: x, y: y, width: radius * 2, height: radius * 2)
                context.fill(Path(ellipseIn: rect), with: .color(.white.opacity(opacity)))
            }
        }
        .allowsHitTesting(false)
    }
}

// MARK: - Genre cards

struct DiscoverGenreRow: View {
    let genres: [LibraryFilterItem]
    let onSelect: (LibraryFilterItem) -> Void

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            LazyHStack(spacing: 12) {
                ForEach(genres) { genre in
                    DiscoverGenreCard(item: genre, onSelect: { onSelect(genre) })
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
        }
    }
}

private struct DiscoverGenreCard: View {
    let item: LibraryFilterItem
    let onSelect: () -> Void

    @State private var isHovered = false

    var body: some View {
        Button(action: onSelect) {
            ZStack(alignment: .bottomLeading) {
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .fill(
                        LinearGradient(
                            colors: GenreMood.colors(for: item.name),
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )

                VStack(alignment: .leading, spacing: 4) {
                    Text(item.name)
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(.white)
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                    Text(ChileanCountFormat.temas(item.count))
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(Color.white.opacity(0.82))
                }
                .padding(14)
            }
            .frame(width: 168, height: 100)
            .overlay(alignment: .topTrailing) {
                GenreSymbolBadge(genre: item.name)
                    .padding(.top, 12)
                    .padding(.trailing, 12)
            }
            .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .strokeBorder(Color.white.opacity(isHovered ? 0.28 : 0.10), lineWidth: 1)
            )
            .scaleEffect(isHovered ? 1.03 : 1)
            .shadow(color: GenreMood.colors(for: item.name)[0].opacity(isHovered ? 0.35 : 0.18), radius: isHovered ? 12 : 8, y: 4)
        }
        .buttonStyle(.plain)
        .onHover { isHovered = $0 }
        .animation(.easeInOut(duration: 0.15), value: isHovered)
        .accessibilityLabel("\(item.name), \(ChileanCountFormat.temas(item.count))")
        .accessibilityHint("Abre este género")
    }
}

/// Translucent glass circle with the genre's white SF Symbol centred inside, echoing the
/// emoji of the matching YouTube Music playlist (🎸 → guitars, 🎧 → headphones, …).
private struct GenreSymbolBadge: View {
    let genre: String

    private static let diameter: CGFloat = 52

    var body: some View {
        ZStack {
            Circle()
                .fill(Color.white.opacity(0.16))
            Circle()
                .strokeBorder(Color.white.opacity(0.30), lineWidth: 1)
            // Pure vector glyph, solid white, no blur or shadow: razor-sharp at 2x.
            Image(systemName: GenreStyle.symbol(for: genre) ?? "music.note")
                .symbolRenderingMode(.monochrome)
                .font(.system(size: 21, weight: .semibold))
                .imageScale(.medium)
                .foregroundStyle(Color.white)
                .frame(width: Self.diameter * 0.62, height: Self.diameter * 0.62)
        }
        .frame(width: Self.diameter, height: Self.diameter)
        .accessibilityHidden(true)
    }
}

private enum GenreMood {
    static func colors(for name: String) -> [Color] {
        switch name.lowercased() {
        case "hip-hop":
            return [VideotecaPalette.color("3B1028"), VideotecaPalette.color("8B2D4A"), VideotecaPalette.color("C45C2A")]
        case "indie":
            return [VideotecaPalette.color("26144D"), VideotecaPalette.color("5B3DC4"), VideotecaPalette.color("A78BFA")]
        case "del baúl":
            return [VideotecaPalette.color("3A2410"), VideotecaPalette.color("8A5A22"), VideotecaPalette.color("D4A054")]
        case "latino":
            return [VideotecaPalette.color("4A1230"), VideotecaPalette.color("B03A62"), VideotecaPalette.color("E07A4C")]
        case "alternativa", "alternative":
            return [VideotecaPalette.color("12283A"), VideotecaPalette.color("2C6B78"), VideotecaPalette.color("7C5CFF")]
        case "rap":
            return [VideotecaPalette.color("2A0E18"), VideotecaPalette.color("7A1F33"), VideotecaPalette.color("C43B4A")]
        case "lo-fi", "lofi":
            return [VideotecaPalette.color("2A2040"), VideotecaPalette.color("6A4A78"), VideotecaPalette.color("C9A0B8")]
        case "electro":
            return [VideotecaPalette.color("0E1A40"), VideotecaPalette.color("2A4CFF"), VideotecaPalette.color("7C5CFF")]
        case "spinettiano":
            return [VideotecaPalette.color("14241A"), VideotecaPalette.color("2F6A48"), VideotecaPalette.color("C9A24A")]
        case "beats":
            return [VideotecaPalette.color("201810"), VideotecaPalette.color("5A4630"), VideotecaPalette.color("A8844A")]
        case "new wave":
            return [VideotecaPalette.color("0C2048"), VideotecaPalette.color("1E6AD4"), VideotecaPalette.color("6EC8FF")]
        case "rock":
            return [VideotecaPalette.color("1A1214"), VideotecaPalette.color("6A2030"), VideotecaPalette.color("C05040")]
        case "ambient":
            return [VideotecaPalette.color("0C2428"), VideotecaPalette.color("1E5A62"), VideotecaPalette.color("7FA8B8")]
        case "reggae":
            return [VideotecaPalette.color("143018"), VideotecaPalette.color("2E7A32"), VideotecaPalette.color("C8A428")]
        case "urbano":
            return [VideotecaPalette.color("24104A"), VideotecaPalette.color("6A2CD0"), VideotecaPalette.color("E060C0")]
        default:
            return [VideotecaPalette.deepIndigo, VideotecaPalette.midPurple, VideotecaPalette.accent]
        }
    }
}

// MARK: - Horizontal track cards

struct DiscoverTrackRow: View {
    let tracks: [Track]
    let emptyMessage: String
    let onPlay: (Track) -> Void

    var body: some View {
        Group {
            if tracks.isEmpty {
                Text(emptyMessage)
                    .font(.system(size: 12))
                    .foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 16)
                    .padding(.vertical, 18)
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    LazyHStack(alignment: .top, spacing: 14) {
                        ForEach(tracks) { track in
                            DiscoverTrackCard(track: track) {
                                onPlay(track)
                            }
                        }
                    }
                    .padding(.horizontal, 16)
                    .padding(.vertical, 8)
                }
            }
        }
        .frame(minHeight: 168)
    }
}

private struct DiscoverTrackCard: View {
    let track: Track
    let onPlay: () -> Void

    @State private var isHovered = false
    @State private var loadedArtwork: NSImage?

    init(track: Track, onPlay: @escaping () -> Void) {
        self.track = track
        self.onPlay = onPlay
        // Frame 1 already has the cover (memory, else one small disk tile): no gray flash,
        // and `body` itself never touches the disk.
        _loadedArtwork = State(initialValue: TrackArtworkCache.shared.cachedOrDiskImage(for: track, pixelSize: Self.tilePixelSize))
    }

    var body: some View {
        Button(action: onPlay) {
            VStack(alignment: .leading, spacing: 7) {
                ZStack(alignment: .bottomTrailing) {
                    artwork
                        .frame(width: 112, height: 112)
                        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
                        .shadow(color: .black.opacity(0.18), radius: 8, y: 4)

                    if isHovered {
                        Image(systemName: "play.fill")
                            .font(.system(size: 11, weight: .bold))
                            .foregroundStyle(.white)
                            .padding(7)
                            .background(Circle().fill(VideotecaPalette.accent.opacity(0.95)))
                            .padding(7)
                    }
                }

                Text(track.title)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(.primary)
                    .lineLimit(1)
                    .frame(width: 112, alignment: .leading)

                Text(track.artist)
                    .font(.system(size: 11))
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .frame(width: 112, alignment: .leading)
            }
        }
        .buttonStyle(.plain)
        .onHover { isHovered = $0 }
        .animation(.easeInOut(duration: 0.12), value: isHovered)
        .help("\(track.title) — \(track.artist)")
        .accessibilityLabel("\(track.title), \(track.artist)")
        .accessibilityHint("Reproduce este tema")
    }

    /// 112 pt tile at 2x. Decoded off the main thread and cached, instead of decoding the
    /// full-size cover inside `body` on every hover/re-render.
    private static let tilePixelSize = 224

    private var displayedArtwork: NSImage? {
        TrackArtworkCache.shared.getCachedImage(for: track, pixelSize: Self.tilePixelSize) ?? loadedArtwork
    }

    @ViewBuilder private var artwork: some View {
        if let image = displayedArtwork {
            Image(nsImage: image)
                .resizable()
                .interpolation(.high)
                .scaledToFill()
        } else if track.hasArtwork {
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .fill(Color.gray.opacity(0.16))
                .task(id: TrackArtworkCache.shared.artworkIdentity(for: track)) {
                    let image = await TrackArtworkCache.shared.loadImage(for: track, pixelSize: Self.tilePixelSize)
                    if !Task.isCancelled { loadedArtwork = image }
                }
        } else {
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .fill(Color.gray.opacity(0.16))
                .overlay {
                    Image(systemName: "music.note")
                        .font(.system(size: 22, weight: .medium))
                        .foregroundStyle(.secondary)
                }
        }
    }
}
