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
