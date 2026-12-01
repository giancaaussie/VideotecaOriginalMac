import Foundation

enum Sections: String, CaseIterable, Identifiable {
    case home
    case library
    case genres
    case folders

    var id: String { rawValue }

    var label: String {
        switch self {
        case .home: return String(localized: "Inicio")
        case .library: return String(localized: "Library")
        case .genres: return String(localized: "Géneros")
        case .folders: return String(localized: "Carpetas")
        }
    }

    var icon: String {
        switch self {
        case .home: return Icons.musicNoteHouse
        case .library: return Icons.customMusicNoteRectangleStack
        case .genres: return Icons.musicPagesFill
        case .folders: return Icons.folder
        }
    }

    var selectedIcon: String {
        switch self {
        case .home: return Icons.musicNoteHouseFill
        case .library: return Icons.customMusicNoteRectangleStackFill
        case .genres: return Icons.musicPagesFill
        case .folders: return Icons.folderFill
        }
    }

    /// Top tab bar: Library is hidden because Artists, Albums, Decades and Years live on Home.
    static func visibleTabs(showFolders: Bool) -> [Sections] {
        allCases.filter { section in
            switch section {
            case .library: return false
            case .folders: return showFolders
            case .home, .genres: return true
            }
        }
    }
}
