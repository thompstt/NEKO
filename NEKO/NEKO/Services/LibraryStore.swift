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
        return manifest.series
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

    /// Returns server_page_ids stored in the chapter manifest's pageIds.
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
            return try makeDecoder().decode(LibraryManifest.self, from: data)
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
        return try makeDecoder().decode(Series.self, from: data)
    }

    private func readChapter(_ id: UUID, in seriesId: UUID) throws -> Chapter {
        let data = try Data(contentsOf: chapterManifestURL(seriesId: seriesId, chapterId: id))
        return try makeDecoder().decode(Chapter.self, from: data)
    }

    private func readChaptersManifest(_ seriesId: UUID) throws -> ChaptersManifest {
        guard fileManager.fileExists(atPath: chaptersManifestURL(seriesId).path) else {
            return ChaptersManifest(version: ChaptersManifest.version, chapters: [])
        }
        let data = try Data(contentsOf: chaptersManifestURL(seriesId))
        do {
            return try makeDecoder().decode(ChaptersManifest.self, from: data)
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
        if fileManager.fileExists(atPath: url.path) {
            _ = try fileManager.replaceItemAt(url, withItemAt: tmp)
        } else {
            try fileManager.moveItem(at: tmp, to: url)
        }
    }

    private func makeDecoder() -> JSONDecoder {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return decoder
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
