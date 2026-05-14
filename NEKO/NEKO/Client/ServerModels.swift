import Foundation
import CoreGraphics

// MARK: - Enums matching server values

enum ServerRegionType: String, Codable, Hashable {
    case bubble
    case caption
    case sfx
}

enum ServerBlockType: String, Codable, Hashable, CaseIterable {
    case text
    case picture
    case ruler
    case barcode
}

enum ServerProviderStatus: String, Codable {
    case notLoaded = "not_loaded"
    case loading
    case ready
    case error
}

// MARK: - Region and detection types

struct ServerFontHints: Codable, Hashable {
    /// Decoded as JSON [r, g, b] integer arrays.
    let textColor: [Int]
    let strokeColor: [Int]
    let strokeWidth: Double
    let fontSize: Double
    let lineSpacing: Double
    /// "horizontal" or "vertical"
    let direction: String
    /// Degrees, -90...+90
    let angle: Double

    enum CodingKeys: String, CodingKey {
        case textColor = "text_color"
        case strokeColor = "stroke_color"
        case strokeWidth = "stroke_width"
        case fontSize = "font_size"
        case lineSpacing = "line_spacing"
        case direction
        case angle
    }
}

struct ServerTextRegion: Codable, Hashable {
    let boundingBox: [Double]
    let contourPoints: [[Double]]
    let regionType: ServerRegionType
    let blockType: ServerBlockType
    let confidence: Double
    let fontHints: ServerFontHints?

    enum CodingKeys: String, CodingKey {
        case boundingBox = "bounding_box"
        case contourPoints = "contour_points"
        case regionType = "region_type"
        case blockType = "block_type"
        case confidence
        case fontHints = "font_hints"
    }

    init(
        boundingBox: [Double],
        contourPoints: [[Double]],
        regionType: ServerRegionType,
        blockType: ServerBlockType,
        confidence: Double,
        fontHints: ServerFontHints? = nil
    ) {
        self.boundingBox = boundingBox
        self.contourPoints = contourPoints
        self.regionType = regionType
        self.blockType = blockType
        self.confidence = confidence
        self.fontHints = fontHints
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.boundingBox = try c.decode([Double].self, forKey: .boundingBox)
        self.contourPoints = try c.decode([[Double]].self, forKey: .contourPoints)
        self.regionType = try c.decode(ServerRegionType.self, forKey: .regionType)
        self.blockType = try c.decode(ServerBlockType.self, forKey: .blockType)
        self.confidence = try c.decode(Double.self, forKey: .confidence)
        self.fontHints = try c.decodeIfPresent(ServerFontHints.self, forKey: .fontHints)
    }

    var cgRect: CGRect {
        guard boundingBox.count == 4 else { return .zero }
        let x0 = boundingBox[0], y0 = boundingBox[1]
        let x1 = boundingBox[2], y1 = boundingBox[3]
        return CGRect(x: x0, y: y0, width: x1 - x0, height: y1 - y0)
    }
}

struct ServerRecognizedText: Codable, Hashable {
    let region: ServerTextRegion
    let text: String
    let confidence: Double
}

struct ServerTranslatedText: Codable, Hashable {
    let original: ServerRecognizedText
    var translatedText: String

    enum CodingKeys: String, CodingKey {
        case original
        case translatedText = "translated_text"
    }
}

// MARK: - API response types

struct PageUploadResponse: Codable {
    let pageId: String
    let createdAt: String

    enum CodingKeys: String, CodingKey {
        case pageId = "page_id"
        case createdAt = "created_at"
    }
}

struct PageDetailResponse: Codable {
    let pageId: String
    let createdAt: String
    let completedStages: [String]

    enum CodingKeys: String, CodingKey {
        case pageId = "page_id"
        case createdAt = "created_at"
        case completedStages = "completed_stages"
    }
}

struct ServerProviderInfo: Codable {
    let name: String
    let stage: String
    let resourceType: String
    let status: ServerProviderStatus
    let loadProgress: Double?

    enum CodingKeys: String, CodingKey {
        case name, stage, status
        case resourceType = "resource_type"
        case loadProgress = "load_progress"
    }
}

struct ServerConfigResponse: Codable {
    let activeProviders: [String: String]
    let host: String
    let port: Int

    enum CodingKeys: String, CodingKey {
        case activeProviders = "active_providers"
        case host, port
    }
}

struct HealthResponse: Codable {
    let status: String
    let version: String
}

// MARK: - Pipeline response wrappers

struct StageResponse<T> {
    let isLoading: Bool
    let modelName: String?
    let result: T?
}

struct DetectionResponseBody: Codable {
    let regions: [ServerTextRegion]
}

struct OCRResponseBody: Codable {
    let texts: [ServerRecognizedText]
}

struct TranslationResponseBody: Codable {
    let translations: [ServerTranslatedText]
}

struct ArtifactResponseBody: Codable {
    let artifactUrl: String

    enum CodingKeys: String, CodingKey {
        case artifactUrl = "artifact_url"
    }
}

struct LoadingResponseBody: Codable {
    let status: String
    let model: String
}

struct RunAllResponseBody: Codable {
    let completedStages: [String]

    enum CodingKeys: String, CodingKey {
        case completedStages = "completed_stages"
    }
}

struct RegionUpdateResponse: Codable {
    let count: Int
}

struct ConfigUpdateResponse: Codable {
    let status: String
    let activeProviders: [String: String]

    enum CodingKeys: String, CodingKey {
        case status
        case activeProviders = "active_providers"
    }
}

struct PageSaveResponse: Codable {
    let path: String
}

// MARK: - Model management types

struct ServerModelInfo: Codable, Identifiable {
    let id: String
    let repoId: String
    let filename: String
    let stage: String
    let builtin: Bool
    let status: String
    let downloadProgress: Double?
    let extraFiles: [String]
    let queuePosition: Int?

    enum CodingKeys: String, CodingKey {
        case id, filename, stage, builtin, status
        case repoId = "repo_id"
        case downloadProgress = "download_progress"
        case extraFiles = "extra_files"
        case queuePosition = "queue_position"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        repoId = try c.decode(String.self, forKey: .repoId)
        filename = try c.decode(String.self, forKey: .filename)
        stage = try c.decode(String.self, forKey: .stage)
        builtin = try c.decode(Bool.self, forKey: .builtin)
        status = try c.decode(String.self, forKey: .status)
        downloadProgress = try c.decodeIfPresent(Double.self, forKey: .downloadProgress)
        // Older servers may omit extra_files entirely — default to empty
        extraFiles = (try? c.decode([String].self, forKey: .extraFiles)) ?? []
        queuePosition = try? c.decode(Int.self, forKey: .queuePosition)
    }

    init(
        id: String, repoId: String, filename: String, stage: String,
        builtin: Bool, status: String, downloadProgress: Double?,
        extraFiles: [String], queuePosition: Int? = nil
    ) {
        self.id = id
        self.repoId = repoId
        self.filename = filename
        self.stage = stage
        self.builtin = builtin
        self.status = status
        self.downloadProgress = downloadProgress
        self.extraFiles = extraFiles
        self.queuePosition = queuePosition
    }

    func with(status: String, downloadProgress: Double?, queuePosition: Int? = nil) -> ServerModelInfo {
        ServerModelInfo(
            id: id, repoId: repoId, filename: filename, stage: stage,
            builtin: builtin, status: status, downloadProgress: downloadProgress,
            extraFiles: extraFiles, queuePosition: queuePosition
        )
    }
}

struct AddModelRequest: Codable {
    let repoId: String
    let filename: String
    let stage: String

    enum CodingKeys: String, CodingKey {
        case repoId = "repo_id"
        case filename, stage
    }
}

// MARK: - Translation secrets

/// Presence-only status — server never returns the actual key values.
struct SecretsStatus: Codable {
    let deeplApiKey: Bool
    let googleApiKey: Bool

    enum CodingKeys: String, CodingKey {
        case deeplApiKey = "deepl_api_key"
        case googleApiKey = "google_api_key"
    }
}
