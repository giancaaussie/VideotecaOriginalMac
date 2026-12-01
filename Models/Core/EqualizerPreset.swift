import Foundation

// MARK: - Equalizer Preset

/// Available equalizer presets matching Apple Music presets
public enum EqualizerPreset: String, CaseIterable {
    case flat = "flat"
    case acoustic = "acoustic"
    case classical = "classical"
    case dance = "dance"
    case deep = "deep"
    case electronic = "electronic"
    case hipHop = "hiphop"
    case increaseBass = "increasebass"
    case increaseTreble = "increasetreble"
    case increaseVocals = "increasevocals"
    case jazz = "jazz"
    case latin = "latin"
    case loudness = "loudness"
    case lounge = "lounge"
    case piano = "piano"
    case pop = "pop"
    case rnb = "rnb"
    case reduceBass = "reducebass"
    case reduceTreble = "reducetreble"
    case rock = "rock"
    case smallSpeakers = "smallspeakers"
    case spokenWord = "spokenword"
    case wow = "wow"

    /// Configuration for each preset (gains, display name, description)
    private var config:
        (gains: [Float], displayName: String, description: String) {
        switch self {
        case .flat:
            return (
                [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
                String(localized: "Flat"),
                "Sin ajustes"
            )
        case .acoustic:
            return (
                [5, 4, 3, 1, 2, 2, 3, 3, 3, 2],
                String(localized: "Acoustic"),
                "Más claridad y calidez para música acústica"
            )
        case .rock:
            return (
                [4, 3, -1, -1, 1, 2, 3, 3, 3, 3],
                String(localized: "Rock"),
                "Graves y agudos realzados con medios presentes"
            )
        case .pop:
            return (
                [-1, -1, 0, 2, 4, 4, 2, 0, -1, -1],
                String(localized: "Pop"),
                "Medios realzados con graves y agudos controlados"
            )
        case .jazz:
            return (
                [3, 2, 1, 2, -1, -1, 0, 1, 2, 3],
                String(localized: "Jazz"),
                "Más calidez con agudos claros"
            )
        case .classical:
            return (
                [4, 3, 2, 0, 0, 0, -1, -2, -2, -3],
                String(localized: "Classical"),
                "Sonido natural con más claridad"
            )
        case .electronic:
            return (
                [6, 5, 3, 0, -2, 0, 2, 3, 4, 5],
                String(localized: "Electronic"),
                "Graves potentes con agudos cristalinos"
            )
        case .dance:
            return (
                [5, 6, 4, 0, 2, 3, 4, 3, 2, 1],
                String(localized: "Dance"),
                "Graves potentes con medios con pegada"
            )
        case .hipHop:
            return (
                [7, 6, 3, 2, -1, -1, 1, 2, 3, 4],
                String(localized: "Hip-Hop"),
                "Graves pesados con voces claras"
            )
        case .rnb:
            return (
                [6, 5, 2, -1, -2, 1, 2, 2, 3, 4],
                String(localized: "R&B"),
                "Graves suaves con voces presentes"
            )
        case .latin:
            return (
                [4, 3, 0, 0, -1, -1, 2, 3, 4, 5],
                String(localized: "Latin"),
                "Sonido brillante y enérgico"
            )
        case .increaseBass:
            return (
                [8, 7, 6, 4, 2, 0, 0, 0, 0, 0],
                String(localized: "Bass Booster"),
                "Máximo refuerzo de graves"
            )
        case .reduceBass:
            return (
                [-6, -5, -4, -2, -1, 0, 0, 0, 0, 0],
                String(localized: "Bass Reducer"),
                "Graves reducidos"
            )
        case .increaseTreble:
            return (
                [0, 0, 0, 0, 0, 2, 4, 6, 7, 8],
                String(localized: "Treble Booster"),
                "Máximo refuerzo de agudos"
            )
        case .reduceTreble:
            return (
                [0, 0, 0, 0, 0, -1, -2, -4, -5, -6],
                String(localized: "Treble Reducer"),
                "Agudos reducidos"
            )
        case .increaseVocals:
            return (
                [-2, -1, -1, 1, 3, 4, 4, 3, 1, 0],
                String(localized: "Vocal Booster"),
                "Más presencia vocal"
            )
        case .deep:
            return (
                [7, 6, 4, 2, 1, -1, -2, -3, -3, -4],
                String(localized: "Deep"),
                "Máxima presencia de graves"
            )
        case .lounge:
            return (
                [-3, -2, -1, 1, 3, 2, 0, -1, 2, 1],
                String(localized: "Lounge"),
                "Sonido suave y relajado"
            )
        case .piano:
            return (
                [-1, 0, 1, 2, 3, 2, 1, 3, 4, 3],
                String(localized: "Piano"),
                "Claridad para piano y cuerdas"
            )
        case .spokenWord:
            return (
                [-3, -2, 0, 1, 3, 4, 4, 3, 2, 0],
                String(localized: "Spoken Word"),
                "Voces más claras para podcasts"
            )
        case .smallSpeakers:
            return (
                [5, 4, 3, 2, 1, 0, -1, -2, -2, -3],
                String(localized: "Small Speakers"),
                "Pensado para parlantes pequeños"
            )
        case .loudness:
            return (
                [6, 4, 0, 0, 0, 0, -1, 3, 5, 6],
                String(localized: "Loudness"),
                "Más volumen percibido"
            )
        case .wow:
            return (
                [8, 7, 5, 2, 1, 1, 2, 3, 4, 3],
                String(localized: "Wow"),
                "Realce extremo para máximo impacto"
            )
        }
    }

    /// Gain values for 10 bands: 32Hz, 64Hz, 125Hz, 250Hz, 500Hz, 1kHz, 2kHz, 4kHz, 8kHz, 16kHz
    /// Values are in dB, range typically -12 to +12
    var gains: [Float] {
        config.gains
    }

    /// Human-readable display name for the preset
    var displayName: String {
        config.displayName
    }

    /// Description of what the preset does
    var description: String {
        config.description
    }
}

// MARK: - Equalizer Frequencies

/// Standard 10-band equalizer frequencies
public enum EqualizerFrequency: Float, CaseIterable {
    case hz32 = 32
    case hz64 = 64
    case hz125 = 125
    case hz250 = 250
    case hz500 = 500
    case hz1000 = 1000
    case hz2000 = 2000
    case hz4000 = 4000
    case hz8000 = 8000
    case hz16000 = 16000

    /// Human-readable label for the frequency
    var label: String {
        if rawValue >= 1000 {
            return "\(Int(rawValue / 1000))K"
        } else {
            return "\(Int(rawValue))"
        }
    }

    /// Get all frequencies as an array of Float values
    static var allFrequencies: [Float] {
        allCases.map { $0.rawValue }
    }
}
