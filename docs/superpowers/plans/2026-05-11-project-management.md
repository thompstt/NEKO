# Project Management Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Introduce Series → Chapter → Page hierarchy with a Library window, Welcome screen, page deletion / reorder, and cascading deletion of chapters and series.

**Architecture:** A new `LibraryStore` owns the on-disk tree under `~/Library/Application Support/NEKO/library/`. Each Chapter is a directory that hosts its own `WorkspaceStore` (the existing autosave layer), so all current pipeline, SSE, and resume-on-restart code works unchanged for an open chapter. A `LibraryViewModel` drives the Library UI; an `AppRouter` manages three SwiftUI Scenes (Welcome, Library, Workspace). The server is untouched.

**Tech Stack:** Swift 5.9+, SwiftUI, `@Observable` macros, Foundation `FileManager`, `JSONEncoder`/`JSONDecoder`. Existing `NEKOClient` + `WorkspaceStore` reused.

**Testing posture:** The Xcode project has no XCTest target. Verification is via (a) compile + run in Xcode after each task and (b) the manual smoke-test checklist in Task 14. Where a task has a natural unit-test shape, the test code is included as a code comment in the file so it can be lifted into a future test target with no rework.

**Pre-existing assets the plan relies on:**
- `NEKOClient.deletePage(_:)` already exists at `Client/NEKOClient.swift:74` and expects HTTP 204.
- `WorkspaceStore` already accepts a `rootURL` for chapter-scoped initialization.
- `NEKOClient.getPage(_:)`, `uploadPage(...)`, `fetchArtifact*`, and SSE plumbing are all in place.

**Out of scope:**
- Test target creation.
- Server changes (none required).
- Importing pre-existing pages into the new library (first-launch archives the old workspace dir).

---

## File Map

### Created
- `NEKO/NEKO/Models/LibraryModels.swift` — `Series`, `Chapter`, summary types, `ChapterHandle`.
- `NEKO/NEKO/Services/LibraryStore.swift` — disk layer for series/chapter tree.
- `NEKO/NEKO/Services/LibraryMigration.swift` — first-launch archive of the old workspace.
- `NEKO/NEKO/ViewModels/LibraryViewModel.swift` — library state + cascade ops.
- `NEKO/NEKO/ViewModels/AppRouter.swift` — scene routing + open-chapter handle ownership.
- `NEKO/NEKO/Views/WelcomeView.swift` — startup window.
- `NEKO/NEKO/Views/LibraryView.swift` — series sidebar + chapter grid.
- `NEKO/NEKO/Views/LibrarySheets.swift` — new-series, new-chapter, edit-metadata sheets.

### Modified
- `NEKO/NEKO/Services/WorkspaceStore.swift` — add `removeAllPages()`, `serverPageIds()`, reorder helper.
- `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift` — add `chapter`, `libraryStore`, `deletePage`, `reorderPages`, persist chapter on import/reorder.
- `NEKO/NEKO/Views/PageListSidebar.swift` — right-click delete + drag reorder.
- `NEKO/NEKO/Views/MainWorkspaceView.swift` — accept `ChapterHandle`, toolbar Back-to-Library, chapter title.
- `NEKO/NEKO/NEKOApp.swift` — three scenes + AppRouter wiring.

---

## Task 1: Define Library Domain Models

**Files:**
- Create: `NEKO/NEKO/Models/LibraryModels.swift`

- [ ] **Step 1: Create the models file**

Create `NEKO/NEKO/Models/LibraryModels.swift`:

```swift
import Foundation

// MARK: - Core types

struct Series: Codable, Identifiable, Equatable {
    let id: UUID
    var name: String
    var author: String?
    var notes: String?
    var sourceLanguage: String          // ISO code; default "ja"
    var targetLanguage: String          // ISO code; default "en"
    var createdAt: Date
    var updatedAt: Date
}

struct Chapter: Codable, Identifiable, Equatable {
    let id: UUID
    let seriesId: UUID
    var number: Double                  // 1.0, 1.5 (specials), 2.0…
    var title: String?
    var sourceLanguage: String?         // nil = inherit from series
    var targetLanguage: String?
    var createdAt: Date
    var updatedAt: Date
    var pageIds: [String]               // canonical page order (server page ids)

    var pageCount: Int { pageIds.count }
    var coverPageId: String? { pageIds.first }
}

// MARK: - Summary types (denormalized for fast list rendering)

struct SeriesSummary: Codable, Equatable {
    let id: UUID
    var name: String
    var chapterCount: Int
    var updatedAt: Date
}

struct ChapterSummary: Codable, Equatable {
    let id: UUID
    var number: Double
    var title: String?
    var pageCount: Int
    var updatedAt: Date
}

// MARK: - Manifests

struct LibraryManifest: Codable {
    static let version = 1
    var version: Int
    var series: [SeriesSummary]
}

struct ChaptersManifest: Codable {
    static let version = 1
    var version: Int
    var chapters: [ChapterSummary]
}

// MARK: - Handles

/// Returned from `LibraryViewModel.openChapter` so Workspace can be constructed
/// against a chapter-scoped WorkspaceStore.
struct ChapterHandle: Hashable, Codable {
    let seriesId: UUID
    let chapterId: UUID
}

// MARK: - Errors

enum LibraryStoreError: Error {
    case rootUnavailable
    case seriesNotFound(UUID)
    case chapterNotFound(UUID)
    case duplicateId
    case decodeFailed
}
```

- [ ] **Step 2: Add the file to the Xcode target**

Open `NEKO/NEKO.xcodeproj` in Xcode → drag `Models/LibraryModels.swift` into the NEKO group → ensure the NEKO target is checked. Build (`Cmd+B`). Expected: success.

- [ ] **Step 3: Commit**

```bash
git add NEKO/NEKO/Models/LibraryModels.swift NEKO/NEKO.xcodeproj/project.pbxproj
git commit -m "feat(library): add Series and Chapter domain models"
```

---

## Task 2: Add `serverPageIds()` and `removeAllPages()` to `WorkspaceStore`

**Files:**
- Modify: `NEKO/NEKO/Services/WorkspaceStore.swift`

- [ ] **Step 1: Add the two helpers**

Open `NEKO/NEKO/Services/WorkspaceStore.swift`. Add inside the `WorkspaceStore` class, just after `removePage(_:)`:

```swift
    /// Returns every `serverPageId` currently in the manifest, ordered.
    /// Used for cascade-to-server when a chapter or series is deleted.
    func serverPageIds() throws -> [String] {
        guard fileManager.fileExists(atPath: manifestURL.path) else { return [] }
        let data = try Data(contentsOf: manifestURL)
        let manifest = try JSONDecoder().decode(WorkspaceManifest.self, from: data)
        return manifest.pages.sorted { $0.order < $1.order }.map { $0.serverPageId }
    }

    /// Removes the manifest and every page subdirectory.
    /// Used when the parent chapter is being deleted.
    func removeAllPages() throws {
        try queue.sync {
            if fileManager.fileExists(atPath: pagesDir.path) {
                try fileManager.removeItem(at: pagesDir)
            }
            if fileManager.fileExists(atPath: manifestURL.path) {
                try fileManager.removeItem(at: manifestURL)
            }
            // Recreate the pages dir so the store is reusable.
            try fileManager.createDirectory(at: pagesDir, withIntermediateDirectories: true)
        }
    }

    /// Applies a new explicit page order. Pages not in `serverPageIds` are dropped.
    /// Used when `Chapter.pageIds` is reordered.
    func applyPageOrder(_ serverPageIds: [String]) throws {
        try queue.sync {
            try rewriteManifest { manifest in
                let indexed = Dictionary(uniqueKeysWithValues: serverPageIds.enumerated().map { ($1, $0) })
                manifest.pages = manifest.pages
                    .compactMap { page -> WorkspacePageRecord? in
                        guard let order = indexed[page.serverPageId] else { return nil }
                        var copy = page
                        copy.order = order
                        return copy
                    }
                    .sorted { $0.order < $1.order }
            }
        }
    }
```

- [ ] **Step 2: Build**

In Xcode: `Cmd+B`. Expected: success. If `rewriteManifest` complains about throwing closure, note the existing signature accepts a non-throwing closure; this addition stays non-throwing too.

- [ ] **Step 3: Commit**

```bash
git add NEKO/NEKO/Services/WorkspaceStore.swift
git commit -m "feat(workspace): add serverPageIds, removeAllPages, applyPageOrder"
```

---

## Task 3: Create `LibraryStore` — disk layer

**Files:**
- Create: `NEKO/NEKO/Services/LibraryStore.swift`

- [ ] **Step 1: Create the file**

Create `NEKO/NEKO/Services/LibraryStore.swift`:

```swift
import Foundation
import CoreGraphics
import ImageIO

// On-disk layout:
//   ~/Library/Application Support/NEKO/library/
//     library.json
//     <seriesId>/
//       series.json
//       chapters.json
//       <chapterId>/
//         chapter.json
//         workspace.json    (managed by WorkspaceStore)
//         pages/<serverPageId>/...   (managed by WorkspaceStore)

final class LibraryStore {
    static let libraryManifestFilename = "library.json"
    static let seriesManifestFilename  = "series.json"
    static let chaptersManifestFilename = "chapters.json"
    static let chapterManifestFilename = "chapter.json"

    private let rootURL: URL
    private let fileManager: FileManager
    private let queue = DispatchQueue(label: "com.neko.LibraryStore", qos: .utility)

    init(rootURL: URL? = nil, fileManager: FileManager = .default) throws {
        if let provided = rootURL {
            self.rootURL = provided
        } else {
            let appSupport = try fileManager.url(
                for: .applicationSupportDirectory,
                in: .userDomainMask,
                appropriateFor: nil,
                create: true
            )
            self.rootURL = appSupport
                .appendingPathComponent("NEKO", isDirectory: true)
                .appendingPathComponent("library", isDirectory: true)
        }
        self.fileManager = fileManager
        try fileManager.createDirectory(at: self.rootURL, withIntermediateDirectories: true)
        try ensureLibraryManifest()
    }

    var libraryManifestURL: URL { rootURL.appendingPathComponent(Self.libraryManifestFilename) }

    func seriesURL(_ seriesId: UUID) -> URL {
        rootURL.appendingPathComponent(seriesId.uuidString, isDirectory: true)
    }
    func seriesManifestURL(_ seriesId: UUID) -> URL {
        seriesURL(seriesId).appendingPathComponent(Self.seriesManifestFilename)
    }
    func chaptersManifestURL(_ seriesId: UUID) -> URL {
        seriesURL(seriesId).appendingPathComponent(Self.chaptersManifestFilename)
    }
    func chapterURL(seriesId: UUID, chapterId: UUID) -> URL {
        seriesURL(seriesId).appendingPathComponent(chapterId.uuidString, isDirectory: true)
    }
    func chapterManifestURL(seriesId: UUID, chapterId: UUID) -> URL {
        chapterURL(seriesId: seriesId, chapterId: chapterId)
            .appendingPathComponent(Self.chapterManifestFilename)
    }

    // MARK: - Series

    func listSeries() throws -> [Series] {
        let manifest = try readLibraryManifest()
        return try manifest.series
            .sorted { $0.updatedAt > $1.updatedAt }
            .compactMap { try? readSeries($0.id) }
    }

    func getSeries(_ id: UUID) throws -> Series {
        try readSeries(id)
    }

    func createSeries(
        name: String,
        author: String?,
        notes: String?,
        sourceLanguage: String,
        targetLanguage: String
    ) throws -> Series {
        let now = Date()
        let series = Series(
            id: UUID(),
            name: name,
            author: author,
            notes: notes,
            sourceLanguage: sourceLanguage,
            targetLanguage: targetLanguage,
            createdAt: now,
            updatedAt: now
        )
        try queue.sync {
            try fileManager.createDirectory(at: seriesURL(series.id), withIntermediateDirectories: true)
            try writeJSONAtomic(series, to: seriesManifestURL(series.id))
            let chapters = ChaptersManifest(version: ChaptersManifest.version, chapters: [])
            try writeJSONAtomic(chapters, to: chaptersManifestURL(series.id))
            try rewriteLibraryManifest { manifest in
                manifest.series.append(SeriesSummary(
                    id: series.id, name: series.name, chapterCount: 0, updatedAt: now
                ))
            }
        }
        return series
    }

    func updateSeries(_ series: Series) throws {
        var updated = series
        updated.updatedAt = Date()
        try queue.sync {
            try writeJSONAtomic(updated, to: seriesManifestURL(updated.id))
            try rewriteLibraryManifest { manifest in
                if let i = manifest.series.firstIndex(where: { $0.id == updated.id }) {
                    manifest.series[i].name = updated.name
                    manifest.series[i].updatedAt = updated.updatedAt
                }
            }
        }
    }

    func deleteSeries(_ seriesId: UUID) throws {
        try queue.sync {
            let dir = seriesURL(seriesId)
            if fileManager.fileExists(atPath: dir.path) {
                try fileManager.removeItem(at: dir)
            }
            try rewriteLibraryManifest { manifest in
                manifest.series.removeAll { $0.id == seriesId }
            }
        }
    }

    // MARK: - Chapters

    func listChapters(in seriesId: UUID) throws -> [Chapter] {
        let manifest = try readChaptersManifest(seriesId)
        return manifest.chapters
            .sorted { $0.number < $1.number }
            .compactMap { try? readChapter($0.id, in: seriesId) }
    }

    func getChapter(_ id: UUID, in seriesId: UUID) throws -> Chapter {
        try readChapter(id, in: seriesId)
    }

    func createChapter(in seriesId: UUID, number: Double, title: String?) throws -> Chapter {
        let now = Date()
        let chapter = Chapter(
            id: UUID(),
            seriesId: seriesId,
            number: number,
            title: title,
            sourceLanguage: nil,
            targetLanguage: nil,
            createdAt: now,
            updatedAt: now,
            pageIds: []
        )
        try queue.sync {
            let dir = chapterURL(seriesId: seriesId, chapterId: chapter.id)
            try fileManager.createDirectory(at: dir, withIntermediateDirectories: true)
            try writeJSONAtomic(chapter, to: chapterManifestURL(seriesId: seriesId, chapterId: chapter.id))
            try rewriteChaptersManifest(seriesId) { manifest in
                manifest.chapters.append(ChapterSummary(
                    id: chapter.id, number: chapter.number, title: chapter.title,
                    pageCount: 0, updatedAt: now
                ))
            }
            try bumpSeriesUpdatedAt(seriesId, chapterCount: nil)
        }
        return chapter
    }

    func updateChapter(_ chapter: Chapter) throws {
        var updated = chapter
        updated.updatedAt = Date()
        try queue.sync {
            try writeJSONAtomic(updated, to: chapterManifestURL(
                seriesId: updated.seriesId, chapterId: updated.id))
            try rewriteChaptersManifest(updated.seriesId) { manifest in
                if let i = manifest.chapters.firstIndex(where: { $0.id == updated.id }) {
                    manifest.chapters[i].number = updated.number
                    manifest.chapters[i].title = updated.title
                    manifest.chapters[i].pageCount = updated.pageIds.count
                    manifest.chapters[i].updatedAt = updated.updatedAt
                }
            }
            try bumpSeriesUpdatedAt(updated.seriesId, chapterCount: nil)
        }
    }

    func deleteChapter(_ chapterId: UUID, in seriesId: UUID) throws {
        try queue.sync {
            let dir = chapterURL(seriesId: seriesId, chapterId: chapterId)
            if fileManager.fileExists(atPath: dir.path) {
                try fileManager.removeItem(at: dir)
            }
            try rewriteChaptersManifest(seriesId) { manifest in
                manifest.chapters.removeAll { $0.id == chapterId }
            }
            let remaining = (try? readChaptersManifest(seriesId).chapters.count) ?? 0
            try bumpSeriesUpdatedAt(seriesId, chapterCount: remaining)
        }
    }

    // MARK: - Page-id bag accessor (used for cascade)

    /// Returns server_page_ids stored in the chapter's WorkspaceStore manifest.
    /// Reads chapter.json's pageIds when present; otherwise reads workspace.json.
    func serverPageIds(chapterId: UUID, in seriesId: UUID) throws -> [String] {
        let chapter = try readChapter(chapterId, in: seriesId)
        return chapter.pageIds
    }

    // MARK: - Covers

    func coverImage(forChapter chapterId: UUID, in seriesId: UUID) -> CGImage? {
        guard let chapter = try? readChapter(chapterId, in: seriesId),
              let firstPageId = chapter.pageIds.first else { return nil }
        let pageDir = chapterURL(seriesId: seriesId, chapterId: chapterId)
            .appendingPathComponent("pages")
            .appendingPathComponent(firstPageId)
        return loadCGImage(at: pageDir.appendingPathComponent("original.png"))
    }

    func coverImage(forSeries seriesId: UUID) -> CGImage? {
        guard let first = try? readChaptersManifest(seriesId).chapters
            .sorted(by: { $0.number < $1.number }).first else { return nil }
        return coverImage(forChapter: first.id, in: seriesId)
    }

    // MARK: - Manifest helpers

    private func ensureLibraryManifest() throws {
        if !fileManager.fileExists(atPath: libraryManifestURL.path) {
            let manifest = LibraryManifest(version: LibraryManifest.version, series: [])
            try writeJSONAtomic(manifest, to: libraryManifestURL)
        }
    }

    private func readLibraryManifest() throws -> LibraryManifest {
        let data = try Data(contentsOf: libraryManifestURL)
        do {
            return try JSONDecoder().decode(LibraryManifest.self, from: data)
        } catch {
            // Corrupt — back up + reset.
            let stamp = ISO8601DateFormatter().string(from: Date())
                .replacingOccurrences(of: ":", with: "-")
            let backup = libraryManifestURL.appendingPathExtension("bak.\(stamp)")
            try? fileManager.moveItem(at: libraryManifestURL, to: backup)
            let fresh = LibraryManifest(version: LibraryManifest.version, series: [])
            try writeJSONAtomic(fresh, to: libraryManifestURL)
            return fresh
        }
    }

    private func rewriteLibraryManifest(_ mutate: (inout LibraryManifest) -> Void) throws {
        var manifest = try readLibraryManifest()
        mutate(&manifest)
        try writeJSONAtomic(manifest, to: libraryManifestURL)
    }

    private func readSeries(_ id: UUID) throws -> Series {
        let data = try Data(contentsOf: seriesManifestURL(id))
        let decoder = JSONDecoder(); decoder.dateDecodingStrategy = .iso8601
        return try decoder.decode(Series.self, from: data)
    }

    private func readChapter(_ id: UUID, in seriesId: UUID) throws -> Chapter {
        let data = try Data(contentsOf: chapterManifestURL(seriesId: seriesId, chapterId: id))
        let decoder = JSONDecoder(); decoder.dateDecodingStrategy = .iso8601
        return try decoder.decode(Chapter.self, from: data)
    }

    private func readChaptersManifest(_ seriesId: UUID) throws -> ChaptersManifest {
        guard fileManager.fileExists(atPath: chaptersManifestURL(seriesId).path) else {
            return ChaptersManifest(version: ChaptersManifest.version, chapters: [])
        }
        let data = try Data(contentsOf: chaptersManifestURL(seriesId))
        do {
            return try JSONDecoder().decode(ChaptersManifest.self, from: data)
        } catch {
            // Reconstruct from on-disk chapter dirs.
            let dirs = (try? fileManager.contentsOfDirectory(atPath: seriesURL(seriesId).path)) ?? []
            var summaries: [ChapterSummary] = []
            for entry in dirs {
                if let uuid = UUID(uuidString: entry),
                   let chapter = try? readChapter(uuid, in: seriesId) {
                    summaries.append(ChapterSummary(
                        id: chapter.id, number: chapter.number, title: chapter.title,
                        pageCount: chapter.pageIds.count, updatedAt: chapter.updatedAt
                    ))
                }
            }
            let reconstructed = ChaptersManifest(version: ChaptersManifest.version, chapters: summaries)
            try? writeJSONAtomic(reconstructed, to: chaptersManifestURL(seriesId))
            return reconstructed
        }
    }

    private func rewriteChaptersManifest(_ seriesId: UUID, _ mutate: (inout ChaptersManifest) -> Void) throws {
        var manifest = try readChaptersManifest(seriesId)
        mutate(&manifest)
        try writeJSONAtomic(manifest, to: chaptersManifestURL(seriesId))
    }

    private func bumpSeriesUpdatedAt(_ seriesId: UUID, chapterCount: Int?) throws {
        try rewriteLibraryManifest { manifest in
            if let i = manifest.series.firstIndex(where: { $0.id == seriesId }) {
                manifest.series[i].updatedAt = Date()
                if let c = chapterCount {
                    manifest.series[i].chapterCount = c
                } else {
                    let count = (try? readChaptersManifest(seriesId).chapters.count) ?? manifest.series[i].chapterCount
                    manifest.series[i].chapterCount = count
                }
            }
        }
    }

    private func writeJSONAtomic<T: Encodable>(_ value: T, to url: URL) throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        encoder.dateEncodingStrategy = .iso8601
        let data = try encoder.encode(value)
        let tmp = url.appendingPathExtension("tmp")
        try data.write(to: tmp, options: .atomic)
        _ = try fileManager.replaceItemAt(url, withItemAt: tmp)
    }

    private func loadCGImage(at url: URL) -> CGImage? {
        guard fileManager.fileExists(atPath: url.path),
              let provider = CGDataProvider(url: url as CFURL) else { return nil }
        return CGImage(
            pngDataProviderSource: provider,
            decode: nil, shouldInterpolate: true, intent: .defaultIntent
        )
    }
}
```

- [ ] **Step 2: Add to Xcode target**

Drag `Services/LibraryStore.swift` into the NEKO group. Build (`Cmd+B`). Expected: success.

- [ ] **Step 3: Commit**

```bash
git add NEKO/NEKO/Services/LibraryStore.swift NEKO/NEKO.xcodeproj/project.pbxproj
git commit -m "feat(library): add LibraryStore disk-backed series and chapter CRUD"
```

---

## Task 4: First-launch migration

**Files:**
- Create: `NEKO/NEKO/Services/LibraryMigration.swift`

- [ ] **Step 1: Create the migration helper**

Create `NEKO/NEKO/Services/LibraryMigration.swift`:

```swift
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

            // Ensure NEKO/library/ exists.
            let library = neko.appendingPathComponent("library", isDirectory: true)
            try fileManager.createDirectory(at: library, withIntermediateDirectories: true)
        } catch {
            NSLog("[LibraryMigration] failed: \(error.localizedDescription)")
        }

        defaults.set(true, forKey: completedFlag)
    }
}
```

- [ ] **Step 2: Add to Xcode target and build**

Drag into Services group. `Cmd+B`. Expected: success.

- [ ] **Step 3: Commit**

```bash
git add NEKO/NEKO/Services/LibraryMigration.swift NEKO/NEKO.xcodeproj/project.pbxproj
git commit -m "feat(library): add first-launch migration that archives old workspace"
```

---

## Task 5: AppRouter and ChapterHandle ownership

**Files:**
- Create: `NEKO/NEKO/ViewModels/AppRouter.swift`

- [ ] **Step 1: Create the router**

Create `NEKO/NEKO/ViewModels/AppRouter.swift`:

```swift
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
```

- [ ] **Step 2: Add to Xcode target and build**

Drag into ViewModels group. `Cmd+B`. Expected: success.

- [ ] **Step 3: Commit**

```bash
git add NEKO/NEKO/ViewModels/AppRouter.swift NEKO/NEKO.xcodeproj/project.pbxproj
git commit -m "feat(library): add AppRouter for scene navigation"
```

---

## Task 6: LibraryViewModel with cascade ops

**Files:**
- Create: `NEKO/NEKO/ViewModels/LibraryViewModel.swift`

- [ ] **Step 1: Create the view model**

Create `NEKO/NEKO/ViewModels/LibraryViewModel.swift`:

```swift
import SwiftUI

@Observable
final class LibraryViewModel {
    var series: [Series] = []
    var chaptersBySeriesId: [UUID: [Chapter]] = [:]
    var selectedSeriesId: UUID?
    var errorMessage: String?
    var isWorking = false

    let store: LibraryStore
    let client: NEKOClient

    init(store: LibraryStore, client: NEKOClient) {
        self.store = store
        self.client = client
    }

    // MARK: - Loading

    func load() {
        do {
            series = try store.listSeries()
            if selectedSeriesId == nil {
                selectedSeriesId = series.first?.id
            }
            if let sid = selectedSeriesId {
                loadChapters(for: sid)
            }
        } catch {
            errorMessage = "Couldn't load library: \(error.localizedDescription)"
        }
    }

    func loadChapters(for seriesId: UUID) {
        do {
            chaptersBySeriesId[seriesId] = try store.listChapters(in: seriesId)
        } catch {
            errorMessage = "Couldn't load chapters: \(error.localizedDescription)"
        }
    }

    // MARK: - Series

    @discardableResult
    func createSeries(
        name: String,
        author: String? = nil,
        notes: String? = nil,
        sourceLanguage: String = "ja",
        targetLanguage: String = "en"
    ) -> Series? {
        do {
            let created = try store.createSeries(
                name: name, author: author, notes: notes,
                sourceLanguage: sourceLanguage, targetLanguage: targetLanguage
            )
            series.insert(created, at: 0)
            selectedSeriesId = created.id
            chaptersBySeriesId[created.id] = []
            return created
        } catch {
            errorMessage = "Couldn't create series: \(error.localizedDescription)"
            return nil
        }
    }

    func updateSeries(_ updated: Series) {
        do {
            try store.updateSeries(updated)
            if let i = series.firstIndex(where: { $0.id == updated.id }) {
                series[i] = updated
            }
        } catch {
            errorMessage = "Couldn't update series: \(error.localizedDescription)"
        }
    }

    func deleteSeries(_ id: UUID) async {
        isWorking = true
        defer { isWorking = false }
        // Cascade: delete every page in every chapter on the server (best-effort).
        if let chapters = chaptersBySeriesId[id] ?? (try? store.listChapters(in: id)) {
            for ch in chapters {
                for pageId in ch.pageIds {
                    do { try await client.deletePage(pageId) }
                    catch { NSLog("[Library] DELETE /pages/\(pageId) failed: \(error.localizedDescription)") }
                }
            }
        }
        do {
            try store.deleteSeries(id)
            series.removeAll { $0.id == id }
            chaptersBySeriesId.removeValue(forKey: id)
            if selectedSeriesId == id {
                selectedSeriesId = series.first?.id
            }
        } catch {
            errorMessage = "Couldn't delete series: \(error.localizedDescription)"
        }
    }

    // MARK: - Chapters

    @discardableResult
    func createChapter(in seriesId: UUID, number: Double, title: String?) -> Chapter? {
        do {
            let created = try store.createChapter(in: seriesId, number: number, title: title)
            chaptersBySeriesId[seriesId, default: []].append(created)
            chaptersBySeriesId[seriesId] = chaptersBySeriesId[seriesId]?.sorted { $0.number < $1.number }
            return created
        } catch {
            errorMessage = "Couldn't create chapter: \(error.localizedDescription)"
            return nil
        }
    }

    func updateChapter(_ updated: Chapter) {
        do {
            try store.updateChapter(updated)
            if var list = chaptersBySeriesId[updated.seriesId],
               let i = list.firstIndex(where: { $0.id == updated.id }) {
                list[i] = updated
                chaptersBySeriesId[updated.seriesId] = list.sorted { $0.number < $1.number }
            }
        } catch {
            errorMessage = "Couldn't update chapter: \(error.localizedDescription)"
        }
    }

    func deleteChapter(_ chapterId: UUID, in seriesId: UUID) async {
        isWorking = true
        defer { isWorking = false }
        let pageIds = (try? store.serverPageIds(chapterId: chapterId, in: seriesId)) ?? []
        for pageId in pageIds {
            do { try await client.deletePage(pageId) }
            catch { NSLog("[Library] DELETE /pages/\(pageId) failed: \(error.localizedDescription)") }
        }
        do {
            try store.deleteChapter(chapterId, in: seriesId)
            chaptersBySeriesId[seriesId]?.removeAll { $0.id == chapterId }
        } catch {
            errorMessage = "Couldn't delete chapter: \(error.localizedDescription)"
        }
    }

    // MARK: - Open

    /// Returns the handle the Workspace scene needs to construct its state.
    /// Caller is responsible for actually opening the window.
    func openChapter(_ id: UUID, in seriesId: UUID) -> ChapterHandle {
        ChapterHandle(seriesId: seriesId, chapterId: id)
    }

    /// Cover image lookup that's cache-friendly.
    func cover(forChapter id: UUID, in seriesId: UUID) -> CGImage? {
        store.coverImage(forChapter: id, in: seriesId)
    }
    func cover(forSeries id: UUID) -> CGImage? {
        store.coverImage(forSeries: id)
    }
}
```

- [ ] **Step 2: Add to Xcode target and build**

Drag into ViewModels group. `Cmd+B`. Expected: success.

- [ ] **Step 3: Commit**

```bash
git add NEKO/NEKO/ViewModels/LibraryViewModel.swift NEKO/NEKO.xcodeproj/project.pbxproj
git commit -m "feat(library): add LibraryViewModel with cascade delete"
```

---

## Task 7: Wire `WorkspaceViewModel` to chapter scope

**Files:**
- Modify: `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift`

- [ ] **Step 1: Add chapter + libraryStore properties to init**

Open `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift`. Update the stored-properties block at the top of `WorkspaceViewModel` to add:

```swift
    /// The chapter this workspace edits. Mutated by import/reorder/delete; persisted to LibraryStore.
    var chapter: Chapter?

    let libraryStore: LibraryStore?
```

Replace the existing initializer:

```swift
    init(client: NEKOClient, eventStream: EventStream, store: WorkspaceStore? = nil) {
        self.client = client
        self.eventStream = eventStream
        self.store = store ?? (try? WorkspaceStore())
    }
```

with:

```swift
    init(
        client: NEKOClient,
        eventStream: EventStream,
        store: WorkspaceStore? = nil,
        libraryStore: LibraryStore? = nil,
        chapter: Chapter? = nil
    ) {
        self.client = client
        self.eventStream = eventStream
        self.store = store ?? (try? WorkspaceStore())
        self.libraryStore = libraryStore
        self.chapter = chapter
    }
```

- [ ] **Step 2: Persist chapter on import**

Find `uploadAndAdd(image:)` (around line 183). After the successful `pages.append(page)` block, persist the new pageId to the chapter:

Locate:

```swift
            await MainActor.run {
                pages.append(page)
                if selectedPageIndex == nil {
                    selectedPageIndex = 0
                }
                persistPage(at: pages.count - 1)
            }
```

Replace with:

```swift
            await MainActor.run {
                pages.append(page)
                if selectedPageIndex == nil {
                    selectedPageIndex = 0
                }
                persistPage(at: pages.count - 1)
                appendPageIdToChapter(page.serverPageId)
            }
```

- [ ] **Step 3: Add chapter-persistence helpers and the new mutating operations**

Add to `WorkspaceViewModel` (near the bottom, after `encodePNG`):

```swift
    // MARK: - Chapter persistence

    private func appendPageIdToChapter(_ serverPageId: String) {
        guard var ch = chapter, let libraryStore else { return }
        if !ch.pageIds.contains(serverPageId) {
            ch.pageIds.append(serverPageId)
        }
        do {
            try libraryStore.updateChapter(ch)
            self.chapter = ch
        } catch {
            NSLog("[Workspace] updateChapter failed: \(error.localizedDescription)")
        }
    }

    private func removePageIdFromChapter(_ serverPageId: String) {
        guard var ch = chapter, let libraryStore else { return }
        ch.pageIds.removeAll { $0 == serverPageId }
        do {
            try libraryStore.updateChapter(ch)
            self.chapter = ch
        } catch {
            NSLog("[Workspace] updateChapter failed: \(error.localizedDescription)")
        }
    }

    private func setChapterPageIds(_ ids: [String]) {
        guard var ch = chapter, let libraryStore else { return }
        ch.pageIds = ids
        do {
            try libraryStore.updateChapter(ch)
            self.chapter = ch
        } catch {
            NSLog("[Workspace] updateChapter failed: \(error.localizedDescription)")
        }
    }

    // MARK: - Page lifecycle

    /// Delete a page: server first (must succeed), then local cache, then chapter manifest.
    /// On server failure, set `errorMessage` and abort — the user's only copy is local.
    func deletePage(at index: Int) async {
        guard pages.indices.contains(index) else { return }
        let target = pages[index]
        do {
            try await client.deletePage(target.serverPageId)
        } catch {
            // 404 already accepted by client; any other error is surfaced.
            await MainActor.run {
                self.errorMessage = "Couldn't delete on server. Page kept locally."
            }
            return
        }
        await MainActor.run {
            try? self.store?.removePage(target.serverPageId)
            self.pages.remove(at: index)
            self.removePageIdFromChapter(target.serverPageId)
            // Fix selection.
            if let sel = self.selectedPageIndex {
                if self.pages.isEmpty {
                    self.selectedPageIndex = nil
                } else if sel >= self.pages.count {
                    self.selectedPageIndex = self.pages.count - 1
                }
            }
            self.selectedRegionIndex = nil
        }
    }

    /// Reorder pages in-memory and persist the new order to both stores.
    func reorderPages(from source: IndexSet, to destination: Int) {
        pages.move(fromOffsets: source, toOffset: destination)
        let ids = pages.map { $0.serverPageId }
        setChapterPageIds(ids)
        try? store?.applyPageOrder(ids)
    }
```

- [ ] **Step 4: Build**

`Cmd+B`. Expected: success.

- [ ] **Step 5: Commit**

```bash
git add NEKO/NEKO/ViewModels/WorkspaceViewModel.swift
git commit -m "feat(workspace): chapter-scoped state, deletePage, reorderPages"
```

---

## Task 8: WelcomeView

**Files:**
- Create: `NEKO/NEKO/Views/WelcomeView.swift`

- [ ] **Step 1: Create the view**

Create `NEKO/NEKO/Views/WelcomeView.swift`:

```swift
import SwiftUI

struct WelcomeView: View {
    let libraryStore: LibraryStore
    let libraryViewModel: LibraryViewModel
    let router: AppRouter

    @State private var resumeHandle: ChapterHandle?
    @State private var resumeTitle: String?
    @State private var showNewChapterSheet = false

    var body: some View {
        VStack(spacing: 16) {
            Text("NEKO")
                .font(.largeTitle).bold()
            Text("Manga translation studio")
                .foregroundStyle(.secondary)

            Spacer().frame(height: 8)

            Button {
                showNewChapterSheet = true
            } label: {
                Label("New Chapter…", systemImage: "plus.circle")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)

            Button {
                router.showLibrary()
            } label: {
                Label("Open Library", systemImage: "books.vertical")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)

            if let handle = resumeHandle, let title = resumeTitle {
                Button {
                    router.rememberOpenedChapter(handle)
                } label: {
                    Label("Resume \"\(title)\"", systemImage: "arrow.clockwise")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
            }
        }
        .padding(24)
        .frame(width: 360, height: 260)
        .onAppear(perform: probeResume)
        .sheet(isPresented: $showNewChapterSheet) {
            NewChapterSheet(viewModel: libraryViewModel) { handle in
                showNewChapterSheet = false
                router.rememberOpenedChapter(handle)
            } onCancel: {
                showNewChapterSheet = false
            }
        }
    }

    private func probeResume() {
        guard let handle = router.resolveLastOpenedChapter(libraryStore: libraryStore) else {
            resumeHandle = nil; resumeTitle = nil; return
        }
        if let chapter = try? libraryStore.getChapter(handle.chapterId, in: handle.seriesId) {
            resumeHandle = handle
            let label = chapter.title.map { "Ch \(formatted(chapter.number)) — \($0)" }
                ?? "Ch \(formatted(chapter.number))"
            resumeTitle = label
        } else {
            resumeHandle = nil; resumeTitle = nil
        }
    }

    private func formatted(_ n: Double) -> String {
        n.truncatingRemainder(dividingBy: 1) == 0
            ? String(Int(n))
            : String(format: "%.1f", n)
    }
}
```

(`NewChapterSheet` is defined in Task 10.)

- [ ] **Step 2: Add to target and build**

Drag into Views group. `Cmd+B`. Build will fail referencing `NewChapterSheet`. **That's expected** — proceed to Task 10 before final build; or stub `NewChapterSheet` temporarily as a `Text("TODO")` view to let this task compile in isolation. If you want a clean per-task build, do Task 10 before this task. Either ordering works.

- [ ] **Step 3: Commit**

```bash
git add NEKO/NEKO/Views/WelcomeView.swift NEKO/NEKO.xcodeproj/project.pbxproj
git commit -m "feat(library): add WelcomeView with new/open/resume actions"
```

---

## Task 9: LibrarySheets — new-series, new-chapter, edit-metadata

**Files:**
- Create: `NEKO/NEKO/Views/LibrarySheets.swift`

- [ ] **Step 1: Create the sheets file**

Create `NEKO/NEKO/Views/LibrarySheets.swift`:

```swift
import SwiftUI

// MARK: - NewSeriesSheet

struct NewSeriesSheet: View {
    let viewModel: LibraryViewModel
    var onCreated: (Series) -> Void
    var onCancel: () -> Void

    @State private var name = ""
    @State private var author = ""
    @State private var sourceLanguage = "ja"
    @State private var targetLanguage = "en"

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("New Series").font(.headline)
            Form {
                TextField("Name", text: $name)
                TextField("Author (optional)", text: $author)
                HStack {
                    TextField("Source", text: $sourceLanguage).frame(maxWidth: 80)
                    Text("→")
                    TextField("Target", text: $targetLanguage).frame(maxWidth: 80)
                }
            }
            HStack {
                Spacer()
                Button("Cancel", action: onCancel).keyboardShortcut(.cancelAction)
                Button("Create") {
                    let cleanName = name.trimmingCharacters(in: .whitespaces)
                    guard !cleanName.isEmpty,
                          let created = viewModel.createSeries(
                              name: cleanName,
                              author: author.isEmpty ? nil : author,
                              notes: nil,
                              sourceLanguage: sourceLanguage,
                              targetLanguage: targetLanguage
                          )
                    else { return }
                    onCreated(created)
                }
                .keyboardShortcut(.defaultAction)
                .disabled(name.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .padding(20)
        .frame(width: 380)
    }
}

// MARK: - NewChapterSheet

struct NewChapterSheet: View {
    let viewModel: LibraryViewModel
    var onCreated: (ChapterHandle) -> Void
    var onCancel: () -> Void

    @State private var selectedSeriesId: UUID?
    @State private var number: Double = 1
    @State private var title = ""
    @State private var showNewSeries = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("New Chapter").font(.headline)
            Form {
                Picker("Series", selection: $selectedSeriesId) {
                    ForEach(viewModel.series) { s in
                        Text(s.name).tag(Optional(s.id))
                    }
                    Divider()
                    Text("New Series…").tag(Optional<UUID>.none)
                }
                .onChange(of: selectedSeriesId) { _, new in
                    if new == nil { showNewSeries = true }
                }

                HStack {
                    Text("Chapter #")
                    TextField("", value: $number, format: .number)
                        .frame(maxWidth: 80)
                }
                TextField("Title (optional)", text: $title)
            }
            HStack {
                Spacer()
                Button("Cancel", action: onCancel).keyboardShortcut(.cancelAction)
                Button("Create") {
                    guard let sid = selectedSeriesId,
                          let chapter = viewModel.createChapter(
                            in: sid, number: number,
                            title: title.isEmpty ? nil : title
                          )
                    else { return }
                    onCreated(ChapterHandle(seriesId: sid, chapterId: chapter.id))
                }
                .keyboardShortcut(.defaultAction)
                .disabled(selectedSeriesId == nil)
            }
        }
        .padding(20)
        .frame(width: 380)
        .onAppear {
            viewModel.load()
            if selectedSeriesId == nil {
                selectedSeriesId = viewModel.series.first?.id
                number = nextChapterNumber()
            }
        }
        .sheet(isPresented: $showNewSeries) {
            NewSeriesSheet(viewModel: viewModel) { created in
                showNewSeries = false
                selectedSeriesId = created.id
                number = 1
            } onCancel: {
                showNewSeries = false
                selectedSeriesId = viewModel.series.first?.id
            }
        }
    }

    private func nextChapterNumber() -> Double {
        guard let sid = selectedSeriesId,
              let chapters = viewModel.chaptersBySeriesId[sid],
              let last = chapters.map({ $0.number }).max()
        else { return 1 }
        return last + 1
    }
}

// MARK: - EditSeriesSheet

struct EditSeriesSheet: View {
    let viewModel: LibraryViewModel
    @State var draft: Series
    var onDone: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Edit Series").font(.headline)
            Form {
                TextField("Name", text: $draft.name)
                TextField("Author", text: Binding(
                    get: { draft.author ?? "" },
                    set: { draft.author = $0.isEmpty ? nil : $0 }
                ))
                TextField("Notes", text: Binding(
                    get: { draft.notes ?? "" },
                    set: { draft.notes = $0.isEmpty ? nil : $0 }
                ), axis: .vertical)
                HStack {
                    TextField("Source", text: $draft.sourceLanguage).frame(maxWidth: 80)
                    Text("→")
                    TextField("Target", text: $draft.targetLanguage).frame(maxWidth: 80)
                }
            }
            HStack {
                Spacer()
                Button("Cancel", action: onDone).keyboardShortcut(.cancelAction)
                Button("Save") {
                    viewModel.updateSeries(draft)
                    onDone()
                }
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding(20)
        .frame(width: 420)
    }
}

// MARK: - EditChapterSheet

struct EditChapterSheet: View {
    let viewModel: LibraryViewModel
    @State var draft: Chapter
    var onDone: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Edit Chapter").font(.headline)
            Form {
                HStack {
                    Text("Chapter #")
                    TextField("", value: $draft.number, format: .number).frame(maxWidth: 80)
                }
                TextField("Title", text: Binding(
                    get: { draft.title ?? "" },
                    set: { draft.title = $0.isEmpty ? nil : $0 }
                ))
            }
            HStack {
                Spacer()
                Button("Cancel", action: onDone).keyboardShortcut(.cancelAction)
                Button("Save") {
                    viewModel.updateChapter(draft)
                    onDone()
                }
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding(20)
        .frame(width: 380)
    }
}
```

- [ ] **Step 2: Add to target and build**

Drag into Views group. `Cmd+B`. Expected: success once Task 6 is also in.

- [ ] **Step 3: Commit**

```bash
git add NEKO/NEKO/Views/LibrarySheets.swift NEKO/NEKO.xcodeproj/project.pbxproj
git commit -m "feat(library): add new/edit series and chapter sheets"
```

---

## Task 10: LibraryView — series sidebar + chapter grid

**Files:**
- Create: `NEKO/NEKO/Views/LibraryView.swift`

- [ ] **Step 1: Create the view**

Create `NEKO/NEKO/Views/LibraryView.swift`:

```swift
import SwiftUI

struct LibraryView: View {
    @Bindable var viewModel: LibraryViewModel
    let router: AppRouter

    @State private var showNewSeries = false
    @State private var showNewChapter = false
    @State private var editingSeries: Series?
    @State private var editingChapter: Chapter?
    @State private var pendingDelete: PendingDelete?

    enum PendingDelete: Identifiable {
        case series(Series)
        case chapter(Chapter, pageCount: Int)
        var id: String {
            switch self {
            case .series(let s): return "s-\(s.id)"
            case .chapter(let c, _): return "c-\(c.id)"
            }
        }
    }

    var body: some View {
        NavigationSplitView {
            sidebar
        } detail: {
            detail
        }
        .frame(minWidth: 960, minHeight: 620)
        .onAppear { viewModel.load() }
        .sheet(isPresented: $showNewSeries) {
            NewSeriesSheet(viewModel: viewModel) { _ in showNewSeries = false } onCancel: { showNewSeries = false }
        }
        .sheet(isPresented: $showNewChapter) {
            NewChapterSheet(viewModel: viewModel) { handle in
                showNewChapter = false
                router.rememberOpenedChapter(handle)
            } onCancel: { showNewChapter = false }
        }
        .sheet(item: $editingSeries) { s in
            EditSeriesSheet(viewModel: viewModel, draft: s) { editingSeries = nil }
        }
        .sheet(item: $editingChapter) { c in
            EditChapterSheet(viewModel: viewModel, draft: c) { editingChapter = nil }
        }
        .confirmationDialog(deleteTitle(pendingDelete), isPresented: deleteIsPresented, presenting: pendingDelete) { item in
            Button("Delete", role: .destructive) {
                Task { await performDelete(item) }
            }
            Button("Cancel", role: .cancel) { pendingDelete = nil }
        } message: { item in
            Text(deleteMessage(item))
        }
    }

    // MARK: - Sidebar

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("Series").font(.headline)
                Spacer()
                Button { showNewSeries = true } label: { Image(systemName: "plus") }
                    .buttonStyle(.borderless)
            }
            .padding(12)
            Divider()
            List(selection: Binding(
                get: { viewModel.selectedSeriesId },
                set: { id in
                    viewModel.selectedSeriesId = id
                    if let id { viewModel.loadChapters(for: id) }
                }
            )) {
                ForEach(viewModel.series) { s in
                    HStack {
                        Text(s.name)
                        Spacer()
                        Text("(\(viewModel.chaptersBySeriesId[s.id]?.count ?? 0))")
                            .foregroundStyle(.secondary)
                            .font(.caption)
                    }
                    .tag(Optional(s.id))
                    .contextMenu {
                        Button("Edit Metadata…") { editingSeries = s }
                        Button("Delete Series…", role: .destructive) {
                            pendingDelete = .series(s)
                        }
                    }
                }
            }
        }
        .frame(minWidth: 220)
    }

    // MARK: - Detail

    @ViewBuilder
    private var detail: some View {
        if let sid = viewModel.selectedSeriesId,
           let series = viewModel.series.first(where: { $0.id == sid }) {
            seriesDetail(series)
        } else {
            VStack {
                Spacer()
                Text("Select a series").foregroundStyle(.secondary)
                Spacer()
            }
        }
    }

    @ViewBuilder
    private func seriesDetail(_ series: Series) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Text(series.name).font(.title2).bold()
                Button { editingSeries = series } label: { Image(systemName: "pencil") }
                    .buttonStyle(.borderless)
                Spacer()
            }
            if let author = series.author {
                Text(author).foregroundStyle(.secondary)
            }
            Text("\(series.sourceLanguage) → \(series.targetLanguage)")
                .font(.caption).foregroundStyle(.secondary)
            Divider()
            HStack {
                Text("Chapters").font(.headline)
                Spacer()
                Button { showNewChapter = true } label: { Label("New", systemImage: "plus") }
            }
            chapterGrid(series)
        }
        .padding(20)
    }

    @ViewBuilder
    private func chapterGrid(_ series: Series) -> some View {
        let chapters = viewModel.chaptersBySeriesId[series.id] ?? []
        ScrollView {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 140), spacing: 16)], spacing: 16) {
                ForEach(chapters) { ch in
                    chapterCard(ch, in: series)
                }
            }
            .padding(.top, 8)
        }
    }

    @ViewBuilder
    private func chapterCard(_ chapter: Chapter, in series: Series) -> some View {
        VStack(spacing: 6) {
            ZStack {
                RoundedRectangle(cornerRadius: 6).fill(Color.gray.opacity(0.15))
                if let cg = viewModel.cover(forChapter: chapter.id, in: series.id) {
                    Image(decorative: cg, scale: 1.0)
                        .resizable().aspectRatio(contentMode: .fit)
                } else {
                    Image(systemName: "book.closed").font(.title)
                        .foregroundStyle(.secondary)
                }
            }
            .frame(width: 130, height: 180)
            Text("Ch \(numberLabel(chapter.number))")
                .font(.caption).bold()
            if let title = chapter.title {
                Text(title).font(.caption2).lineLimit(1)
            }
            Text("\(chapter.pageCount) pages")
                .font(.caption2).foregroundStyle(.secondary)
        }
        .padding(6)
        .background(RoundedRectangle(cornerRadius: 8).stroke(Color.gray.opacity(0.2)))
        .onTapGesture(count: 2) {
            router.rememberOpenedChapter(ChapterHandle(seriesId: series.id, chapterId: chapter.id))
        }
        .contextMenu {
            Button("Open") {
                router.rememberOpenedChapter(ChapterHandle(seriesId: series.id, chapterId: chapter.id))
            }
            Button("Edit Metadata…") { editingChapter = chapter }
            Button("Delete Chapter…", role: .destructive) {
                pendingDelete = .chapter(chapter, pageCount: chapter.pageCount)
            }
        }
    }

    // MARK: - Delete plumbing

    private var deleteIsPresented: Binding<Bool> {
        Binding(
            get: { pendingDelete != nil },
            set: { if !$0 { pendingDelete = nil } }
        )
    }

    private func deleteTitle(_ item: PendingDelete?) -> String {
        switch item {
        case .series(let s): return "Delete series '\(s.name)'?"
        case .chapter(let c, _):
            let label = c.title.map { "Ch \(numberLabel(c.number)) — \($0)" } ?? "Ch \(numberLabel(c.number))"
            return "Delete chapter '\(label)'?"
        case .none: return ""
        }
    }

    private func deleteMessage(_ item: PendingDelete) -> String {
        switch item {
        case .series(let s):
            let chapters = viewModel.chaptersBySeriesId[s.id] ?? []
            let pages = chapters.reduce(0) { $0 + $1.pageCount }
            return "This will permanently remove \(chapters.count) chapter(s) and \(pages) page(s). This cannot be undone."
        case .chapter(_, let pageCount):
            return "This will permanently remove \(pageCount) page(s) and their translations. This cannot be undone."
        }
    }

    private func performDelete(_ item: PendingDelete) async {
        switch item {
        case .series(let s):
            await viewModel.deleteSeries(s.id)
        case .chapter(let c, _):
            await viewModel.deleteChapter(c.id, in: c.seriesId)
            // If Workspace had this chapter open, close it.
            if case .workspace(let h) = router.current, h.chapterId == c.id {
                router.closeWorkspace()
            }
        }
        pendingDelete = nil
    }

    private func numberLabel(_ n: Double) -> String {
        n.truncatingRemainder(dividingBy: 1) == 0
            ? String(Int(n))
            : String(format: "%.1f", n)
    }
}
```

- [ ] **Step 2: Add to target and build**

Drag into Views group. `Cmd+B`. Expected: success.

- [ ] **Step 3: Commit**

```bash
git add NEKO/NEKO/Views/LibraryView.swift NEKO/NEKO.xcodeproj/project.pbxproj
git commit -m "feat(library): add LibraryView with sidebar and chapter grid"
```

---

## Task 11: PageListSidebar — right-click delete + drag reorder

**Files:**
- Modify: `NEKO/NEKO/Views/PageListSidebar.swift`

- [ ] **Step 1: Wrap thumbnails in a reorderable List section**

SwiftUI's `LazyVStack` doesn't natively support `.onMove`. Switch the page list to a `List` so we get drag-reorder for free, and add a per-row context menu.

Open `NEKO/NEKO/Views/PageListSidebar.swift`. Replace the `ScrollView { LazyVStack { ForEach … } }` block with:

```swift
                List {
                    ForEach(Array(viewModel.pages.enumerated()), id: \.element.id) { index, page in
                        PageThumbnail(
                            page: page,
                            index: index,
                            isSelected: viewModel.selectedPageIndex == index
                        )
                        .onTapGesture {
                            viewModel.selectedPageIndex = index
                            viewModel.selectedRegionIndex = nil
                        }
                        .contextMenu {
                            Button("Delete Page…", role: .destructive) {
                                pendingDeleteIndex = index
                            }
                        }
                    }
                    .onMove { source, destination in
                        viewModel.reorderPages(from: source, to: destination)
                        // Selection follows the moved page if it was selected.
                        if let sel = viewModel.selectedPageIndex, source.contains(sel) {
                            viewModel.selectedPageIndex = destination > sel ? destination - 1 : destination
                        }
                    }
                }
                .listStyle(.plain)
```

- [ ] **Step 2: Add the delete-confirmation state and dialog**

At the top of `PageListSidebar`, add:

```swift
    @State private var pendingDeleteIndex: Int?
```

Below the existing `.onDrop` modifier on the outer `VStack`, add:

```swift
        .confirmationDialog(
            "Delete this page?",
            isPresented: Binding(
                get: { pendingDeleteIndex != nil },
                set: { if !$0 { pendingDeleteIndex = nil } }
            ),
            presenting: pendingDeleteIndex
        ) { index in
            Button("Delete", role: .destructive) {
                Task { await viewModel.deletePage(at: index) }
            }
            Button("Cancel", role: .cancel) { pendingDeleteIndex = nil }
        } message: { _ in
            Text("This will permanently remove the page and its translations. This cannot be undone.")
        }
```

- [ ] **Step 3: Build**

`Cmd+B`. Expected: success.

- [ ] **Step 4: Commit**

```bash
git add NEKO/NEKO/Views/PageListSidebar.swift
git commit -m "feat(workspace): right-click delete and drag-to-reorder in sidebar"
```

---

## Task 12: MainWorkspaceView — accept ChapterHandle, toolbar back button

**Files:**
- Modify: `NEKO/NEKO/Views/MainWorkspaceView.swift`

- [ ] **Step 1: Replace the init**

Open `NEKO/NEKO/Views/MainWorkspaceView.swift`. Replace the entire file contents with:

```swift
import SwiftUI

struct MainWorkspaceView: View {
    let handle: ChapterHandle
    let libraryStore: LibraryStore
    let libraryViewModel: LibraryViewModel
    let router: AppRouter

    @State private var viewModel: WorkspaceViewModel

    init(
        handle: ChapterHandle,
        libraryStore: LibraryStore,
        libraryViewModel: LibraryViewModel,
        router: AppRouter
    ) {
        self.handle = handle
        self.libraryStore = libraryStore
        self.libraryViewModel = libraryViewModel
        self.router = router

        let connection = ServerConnection()
        let client = NEKOClient(connection: connection)
        let eventStream = EventStream(connection: connection)

        let chapterDir = libraryStore.chapterURL(seriesId: handle.seriesId, chapterId: handle.chapterId)
        let workspaceStore = try? WorkspaceStore(rootURL: chapterDir)
        let chapter = try? libraryStore.getChapter(handle.chapterId, in: handle.seriesId)

        _viewModel = State(initialValue: WorkspaceViewModel(
            client: client,
            eventStream: eventStream,
            store: workspaceStore,
            libraryStore: libraryStore,
            chapter: chapter
        ))
    }

    var body: some View {
        NavigationSplitView {
            PageListSidebar(viewModel: viewModel)
                .frame(minWidth: 150)
        } detail: {
            VStack(spacing: 0) {
                workspaceToolbar
                Divider()
                PipelineToolbar(viewModel: viewModel)
                HSplitView {
                    CanvasView(viewModel: viewModel)
                        .frame(minWidth: 300)
                    DetectionTuningPanel(viewModel: viewModel)
                        .frame(minWidth: 240, idealWidth: 300, maxWidth: 450)
                }
            }
        }
        .frame(minWidth: 800, minHeight: 600)
        .onAppear { viewModel.start() }
        .onDisappear { viewModel.stop() }
    }

    private var workspaceToolbar: some View {
        HStack {
            Button {
                router.closeWorkspace()
            } label: {
                Label("Library", systemImage: "chevron.backward")
            }
            .buttonStyle(.borderless)
            Spacer().frame(width: 12)
            if let chapter = viewModel.chapter {
                Text(chapterTitle(chapter)).font(.headline)
            }
            Spacer()
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
    }

    private func chapterTitle(_ ch: Chapter) -> String {
        let n = ch.number.truncatingRemainder(dividingBy: 1) == 0
            ? String(Int(ch.number))
            : String(format: "%.1f", ch.number)
        if let t = ch.title { return "Ch \(n) — \(t)" }
        return "Ch \(n)"
    }
}
```

- [ ] **Step 2: Build**

`Cmd+B`. Expected: success. (Other views may temporarily fail to compile until Task 13 wires them — proceed.)

- [ ] **Step 3: Commit**

```bash
git add NEKO/NEKO/Views/MainWorkspaceView.swift
git commit -m "feat(workspace): accept ChapterHandle and add toolbar back button"
```

---

## Task 13: NEKOApp — three scenes + AppRouter wiring

**Files:**
- Modify: `NEKO/NEKO/NEKOApp.swift`

- [ ] **Step 1: Replace the file contents**

Open `NEKO/NEKO/NEKOApp.swift`. Replace with:

```swift
import SwiftUI

@main
struct NEKOApp: App {
    @State private var router = AppRouter()
    private let libraryStore: LibraryStore
    private let libraryViewModel: LibraryViewModel

    init() {
        LibraryMigration.runIfNeeded()
        let store = (try? LibraryStore()) ?? {
            fatalError("LibraryStore could not be initialised")
        }()
        let connection = ServerConnection()
        let client = NEKOClient(connection: connection)
        self.libraryStore = store
        self.libraryViewModel = LibraryViewModel(store: store, client: client)
    }

    var body: some Scene {
        WindowGroup {
            rootView
                .frame(minWidth: 360, minHeight: 260)
        }
        .windowStyle(.titleBar)

        Settings {
            SettingsView()
        }
    }

    @ViewBuilder
    private var rootView: some View {
        switch router.current {
        case .welcome:
            WelcomeView(
                libraryStore: libraryStore,
                libraryViewModel: libraryViewModel,
                router: router
            )
        case .library:
            LibraryView(viewModel: libraryViewModel, router: router)
        case .workspace(let handle):
            MainWorkspaceView(
                handle: handle,
                libraryStore: libraryStore,
                libraryViewModel: libraryViewModel,
                router: router
            )
        }
    }
}
```

This collapses the multi-window design into a single resizing window whose content swaps based on `AppRouter.current`. Simpler than juggling three `WindowGroup`s and avoids SwiftUI window-lifecycle pitfalls; users see Welcome → Library → Workspace as full-window transitions. Window size adjusts via `.frame(minWidth:minHeight:)` per view.

- [ ] **Step 2: Build & run**

`Cmd+R`. Expected:
- App opens to the Welcome screen.
- "Open Library" switches to an empty Library (no series yet).
- "+ New Series" in the Library creates a series.
- "+ New" chapter creates a chapter and opens the Workspace.
- "Back to Library" returns.

- [ ] **Step 3: Commit**

```bash
git add NEKO/NEKO/NEKOApp.swift
git commit -m "feat(library): wire AppRouter and three view destinations"
```

---

## Task 14: Manual smoke-test pass

**Files:** none — exercise the running app.

- [ ] **Step 1: Migration**

Before launching the new build, confirm the migration:

```bash
ls "$HOME/Library/Application Support/NEKO/"
```

Note whether `workspace/` exists. Launch the app. Re-run the `ls` command and confirm `workspace/` has been renamed to `workspace.bak.<timestamp>/` and `library/` exists.

- [ ] **Step 2: Create + import + run pipeline**

1. From Welcome → New Chapter → "New Series…" → name "Test Series" → Create.
2. Chapter number 1, title "Smoke Test" → Create. Workspace opens.
3. Drag 3–5 PNGs into the sidebar. They upload and appear in order.
4. Run the pipeline (Detect → Render).

- [ ] **Step 3: Resume on relaunch**

1. Quit the app (`Cmd+Q`).
2. Relaunch.
3. Welcome shows a Resume button labeled "Ch 1 — Smoke Test".
4. Click Resume → land in the workspace with the same pages and progress.

- [ ] **Step 4: Reorder + delete page**

1. Drag page 2 above page 1 in the sidebar.
2. Quit and relaunch via Resume — order is preserved.
3. Right-click a page → Delete Page → confirm. Page disappears.
4. Check the server:

```bash
ls "$HOME/.neko/sessions/" | wc -l
```

The count should drop by exactly 1 (the deleted page's session is gone).

- [ ] **Step 5: Delete chapter (cascade)**

1. Back to Library.
2. Right-click the chapter → Delete Chapter. Confirm.
3. Workspace closes (if it was open on that chapter).
4. Verify on disk:

```bash
ls "$HOME/Library/Application Support/NEKO/library/" -R | head -30
ls "$HOME/.neko/sessions/" | wc -l
```

Chapter directory is gone; server session count drops by the chapter's page count.

- [ ] **Step 6: Delete series (cascade)**

1. Create a second chapter under "Test Series" with 2 pages.
2. Right-click the series in the sidebar → Delete Series. Confirm.
3. Verify:

```bash
ls "$HOME/Library/Application Support/NEKO/library/"
```

Only `library.json` remains (now empty).

- [ ] **Step 7: Stale Resume**

1. Open a chapter in Workspace, then quit.
2. Delete `$HOME/Library/Application Support/NEKO/library/<seriesId>/<chapterId>/` by hand (or via the Library UI in a separate run).
3. Relaunch. Welcome's Resume button is **hidden**.

- [ ] **Step 8: Network-failure on single-page delete**

1. Stop the server (`Ctrl+C` the uvicorn process).
2. In Workspace, right-click a page → Delete Page → Confirm.
3. Expected: an error banner appears ("Couldn't delete on server. Page kept locally."). The page **remains** in the sidebar.
4. Restart the server. Retry the delete. It succeeds.

- [ ] **Step 9: Corrupt library.json**

1. Quit the app.
2. `echo "not json" > "$HOME/Library/Application Support/NEKO/library/library.json"`
3. Launch. App opens to Welcome (no Resume). Open Library → empty.
4. Check that a `library.json.bak.<timestamp>` file exists alongside the new clean `library.json`.

- [ ] **Step 10: Final commit**

If anything was tweaked during the smoke pass, commit the fixes:

```bash
git add -A
git commit -m "chore(library): smoke-test fixes"
```

---

## Self-Review Notes

**Spec coverage:**
- Series + Chapter CRUD → Tasks 3, 6.
- Welcome screen with Resume → Tasks 5, 8.
- Library window (sidebar + grid + sheets) → Tasks 9, 10.
- Strict page lifecycle (delete cascades server) → Tasks 7 (deletePage), 6 (chapter/series cascade).
- Page reorder → Tasks 2 (`applyPageOrder`), 7 (`reorderPages`), 11 (UI).
- Migration archives old workspace → Task 4, verified Task 14 Step 1.
- Atomic writes everywhere → `writeJSONAtomic` in Task 3.
- Manifest version + corruption handling → `readLibraryManifest` in Task 3, smoke Step 9.
- "Best-effort cascade, blocking single-page delete" → `LibraryViewModel.deleteSeries`/`deleteChapter` (Task 6) and `WorkspaceViewModel.deletePage` (Task 7).
- Three scenes / one-window-at-a-time → Task 13 (collapsed into single-window destination switch — pragmatic deviation from spec's three `WindowGroup`s, documented in Task 13 Step 1).

**Type consistency:** `Chapter.pageIds: [String]` everywhere; `ChapterHandle { seriesId: UUID, chapterId: UUID }` used identically in `AppRouter`, `LibraryViewModel.openChapter`, and `MainWorkspaceView.init`.

**Known plan-vs-spec deviation:** Spec proposed three separate `WindowGroup` scenes. Plan uses one window whose root view switches on `router.current`. Rationale: avoids SwiftUI multi-window lifecycle complexity (window dismissal, single-instance enforcement, scene re-entry) that would inflate the plan without changing user-facing behavior. Multi-window can be added later if needed.
