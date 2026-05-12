import Foundation

enum LibraryMigration {
    private static let completedFlag = "NEKO.libraryMigrationV1Completed"

    /// Runs once on first launch after the library feature ships.
    /// If the old `…/NEKO/workspace/` directory exists, rename it to
    /// `…/NEKO/workspace.bak.<ISO8601>/`. Library starts empty.
    static func runIfNeeded(defaults: UserDefaults = .standard,
                            fileManager: FileManager = .default) {
        if defaults.bool(forKey: completedFlag) { return }

        do {
            let appSupport = try fileManager.url(
                for: .applicationSupportDirectory,
                in: .userDomainMask,
                appropriateFor: nil,
                create: true
            )
            let neko = appSupport.appendingPathComponent("NEKO", isDirectory: true)
            let oldWorkspace = neko.appendingPathComponent("workspace", isDirectory: true)

            if fileManager.fileExists(atPath: oldWorkspace.path) {
                let stamp = ISO8601DateFormatter().string(from: Date())
                    .replacingOccurrences(of: ":", with: "-")
                let backup = neko.appendingPathComponent("workspace.bak.\(stamp)", isDirectory: true)
                try fileManager.moveItem(at: oldWorkspace, to: backup)
                NSLog("[LibraryMigration] archived old workspace to \(backup.path)")
            }

            let library = neko.appendingPathComponent("library", isDirectory: true)
            try fileManager.createDirectory(at: library, withIntermediateDirectories: true)
        } catch {
            NSLog("[LibraryMigration] failed: \(error.localizedDescription)")
        }

        defaults.set(true, forKey: completedFlag)
    }
}
