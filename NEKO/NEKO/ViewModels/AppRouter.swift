import SwiftUI

@Observable
final class AppRouter {
    enum Destination: Hashable {
        case welcome
        case library
        case workspace(ChapterHandle)
    }

    var current: Destination = .welcome
    var openWorkspace: ChapterHandle? = nil

    private let defaultsKey = "NEKO.lastOpenedChapter"
    private let defaults: UserDefaults

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
    }

    /// Returns the last-opened chapter handle if both directories still exist.
    func resolveLastOpenedChapter(libraryStore: LibraryStore) -> ChapterHandle? {
        guard let data = defaults.data(forKey: defaultsKey),
              let handle = try? JSONDecoder().decode(ChapterHandle.self, from: data) else {
            return nil
        }
        let dir = libraryStore.chapterURL(seriesId: handle.seriesId, chapterId: handle.chapterId)
        guard FileManager.default.fileExists(atPath: dir.path) else {
            defaults.removeObject(forKey: defaultsKey)
            return nil
        }
        return handle
    }

    func rememberOpenedChapter(_ handle: ChapterHandle) {
        if let data = try? JSONEncoder().encode(handle) {
            defaults.set(data, forKey: defaultsKey)
        }
        openWorkspace = handle
        current = .workspace(handle)
    }

    func showWelcome() {
        current = .welcome
    }

    func showLibrary() {
        current = .library
    }

    func closeWorkspace() {
        openWorkspace = nil
        current = .library
    }
}
