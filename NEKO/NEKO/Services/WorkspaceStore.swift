import Foundation
import CoreGraphics
import ImageIO

// On-disk layout:
//   ~/Library/Application Support/NEKO/workspace/
//     workspace.json
//     pages/<serverPageId>/
//       original.png
//       detect.json     -- DetectionResult shape: {"regions": [...], "metadata": {...}}
//       ocr.json        -- bare array: [RecognizedText, ...]
//       translate.json  -- bare array: [TranslatedText, ...]
//       inpaint.png
//       render.png

struct WorkspaceManifest: Codable {
    var version: Int
    var pages: [WorkspacePageRecord]
}

struct WorkspacePageRecord: Codable {
    var serverPageId: String
    var order: Int
    var status: String
    var completedStages: [String]
}

enum WorkspaceStoreError: Error {
    case rootUnavailable
    case imageEncodingFailed
}

final class WorkspaceStore {
    static let manifestVersion = 1
    static let manifestFilename = "workspace.json"

    private let rootURL: URL
    private let fileManager: FileManager
    private let queue = DispatchQueue(label: "com.neko.WorkspaceStore", qos: .utility)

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
                .appendingPathComponent("workspace", isDirectory: true)
        }
        self.fileManager = fileManager
        try fileManager.createDirectory(at: self.rootURL, withIntermediateDirectories: true)
        try fileManager.createDirectory(at: pagesDir, withIntermediateDirectories: true)
    }

    var manifestURL: URL { rootURL.appendingPathComponent(Self.manifestFilename) }
    var pagesDir: URL { rootURL.appendingPathComponent("pages", isDirectory: true) }

    func pageDir(for serverPageId: String) -> URL {
        pagesDir.appendingPathComponent(serverPageId, isDirectory: true)
    }

    // MARK: - Load

    /// Returns the manifest plus reconstructed pages with cached images.
    func load() throws -> [MangaPage] {
        guard fileManager.fileExists(atPath: manifestURL.path) else { return [] }
        let data = try Data(contentsOf: manifestURL)
        let manifest = try JSONDecoder().decode(WorkspaceManifest.self, from: data)
        guard manifest.version == Self.manifestVersion else {
            NSLog("[WorkspaceStore] manifest version mismatch (%d); ignoring", manifest.version)
            return []
        }

        let sorted = manifest.pages.sorted { $0.order < $1.order }
        var result: [MangaPage] = []
        for record in sorted {
            guard let page = try? reconstructPage(record) else { continue }
            result.append(page)
        }
        return result
    }

    private func reconstructPage(_ record: WorkspacePageRecord) throws -> MangaPage {
        let dir = pageDir(for: record.serverPageId)
        let originalURL = dir.appendingPathComponent("original.png")
        guard let original = loadCGImage(at: originalURL) else {
            throw WorkspaceStoreError.imageEncodingFailed
        }
        let cleaned = loadCGImage(at: dir.appendingPathComponent("inpaint.png"))
        let final = loadCGImage(at: dir.appendingPathComponent("render.png"))

        let status: PageStatus
        switch record.status {
        case "pending": status = .pending
        case "uploading": status = .uploading
        case "in_progress": status = .inProgress
        case "translated": status = .translated
        default: status = .pending
        }

        var page = MangaPage(serverPageId: record.serverPageId, image: original, status: status)
        page.completedStages = Set(record.completedStages)
        page.cleanedImage = cleaned
        page.finalImage = final

        // Cached artifact JSON files (best-effort decode).
        // detect.json is a wrapper object; ocr.json and translate.json are bare arrays
        // (matching what `GET /pages/{id}/artifacts/{stage}` returns).
        page.regions = decodeWrapped(at: dir.appendingPathComponent("detect.json"),
                                     key: "regions")
        page.recognizedTexts = decodeBareArray(at: dir.appendingPathComponent("ocr.json"))
        page.translatedTexts = decodeBareArray(at: dir.appendingPathComponent("translate.json"))

        return page
    }

    // MARK: - Upsert / cache

    func upsertPage(_ page: MangaPage, order: Int) throws {
        try queue.sync {
            let dir = pageDir(for: page.serverPageId)
            try fileManager.createDirectory(at: dir, withIntermediateDirectories: true)

            let originalURL = dir.appendingPathComponent("original.png")
            if !fileManager.fileExists(atPath: originalURL.path) {
                try writeAtomicPNG(page.image, to: originalURL)
            }
            if let cleaned = page.cleanedImage {
                try writeAtomicPNG(cleaned, to: dir.appendingPathComponent("inpaint.png"))
            }
            if let final = page.finalImage {
                try writeAtomicPNG(final, to: dir.appendingPathComponent("render.png"))
            }

            try rewriteManifest { manifest in
                let record = WorkspacePageRecord(
                    serverPageId: page.serverPageId,
                    order: order,
                    status: statusString(page.status),
                    completedStages: Array(page.completedStages).sorted()
                )
                if let index = manifest.pages.firstIndex(where: { $0.serverPageId == page.serverPageId }) {
                    manifest.pages[index] = record
                } else {
                    manifest.pages.append(record)
                }
            }
        }
    }

    func cacheArtifact(serverPageId: String, stage: String, data: Data) throws {
        try queue.sync {
            let dir = pageDir(for: serverPageId)
            try fileManager.createDirectory(at: dir, withIntermediateDirectories: true)
            let filename: String
            switch stage {
            case "detect": filename = "detect.json"
            case "ocr": filename = "ocr.json"
            case "translate": filename = "translate.json"
            case "inpaint": filename = "inpaint.png"
            case "render": filename = "render.png"
            default: return
            }
            try writeAtomic(data, to: dir.appendingPathComponent(filename))
        }
    }

    func removePage(_ serverPageId: String) throws {
        try queue.sync {
            let dir = pageDir(for: serverPageId)
            if fileManager.fileExists(atPath: dir.path) {
                try fileManager.removeItem(at: dir)
            }
            try rewriteManifest { manifest in
                manifest.pages.removeAll { $0.serverPageId == serverPageId }
            }
        }
    }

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

    // MARK: - Helpers

    private func rewriteManifest(_ mutate: (inout WorkspaceManifest) -> Void) throws {
        var manifest: WorkspaceManifest
        if fileManager.fileExists(atPath: manifestURL.path),
           let data = try? Data(contentsOf: manifestURL),
           let existing = try? JSONDecoder().decode(WorkspaceManifest.self, from: data) {
            manifest = existing
        } else {
            manifest = WorkspaceManifest(version: Self.manifestVersion, pages: [])
        }
        mutate(&manifest)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let data = try encoder.encode(manifest)
        try writeAtomic(data, to: manifestURL)
    }

    private func writeAtomic(_ data: Data, to url: URL) throws {
        try data.write(to: url, options: .atomic)
    }

    private func writeAtomicPNG(_ image: CGImage, to url: URL) throws {
        let tmp = url.appendingPathExtension("tmp")
        guard let dest = CGImageDestinationCreateWithURL(tmp as CFURL, "public.png" as CFString, 1, nil) else {
            throw WorkspaceStoreError.imageEncodingFailed
        }
        CGImageDestinationAddImage(dest, image, nil)
        guard CGImageDestinationFinalize(dest) else {
            throw WorkspaceStoreError.imageEncodingFailed
        }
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

    private func statusString(_ status: PageStatus) -> String {
        switch status {
        case .pending: return "pending"
        case .uploading: return "uploading"
        case .inProgress: return "in_progress"
        case .translated: return "translated"
        }
    }

    /// Decodes a JSON object wrapper like `{"regions": [...]}` where the array is keyed by `key`.
    private func decodeWrapped<T: Decodable>(at url: URL, key: String) -> [T] {
        guard let data = try? Data(contentsOf: url),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let raw = json[key] as? [Any],
              let payload = try? JSONSerialization.data(withJSONObject: raw) else { return [] }
        return (try? JSONDecoder().decode([T].self, from: payload)) ?? []
    }

    /// Decodes a JSON file whose top-level value is a bare array.
    private func decodeBareArray<T: Decodable>(at url: URL) -> [T] {
        guard let data = try? Data(contentsOf: url) else { return [] }
        return (try? JSONDecoder().decode([T].self, from: data)) ?? []
    }
}
