# NEKO Frontend Refactor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refactor the NEKO Swift frontend from an in-process pipeline app into a thin HTTP client that delegates all pipeline work to neko-server.

**Architecture:** Remove the `TranslationPipeline` Swift package dependency entirely. Add a `Client/` folder with `ServerConnection`, `NEKOClient`, `EventStream`, and `ServerModels`. Refactor `WorkspaceViewModel` to call `NEKOClient` instead of running local providers. Views updated to remove cloud-provider toggles and add server connection UI.

**Tech Stack:** Swift 6, SwiftUI, `@Observable` macro, URLSession async/await, SSE via URLSession bytes stream

**Spec:** `docs/superpowers/specs/2026-05-08-neko-frontend-refactor-design.md`

---

### Task 1: Server-Side Region Sync Endpoint

The server needs a `PUT /pages/{page_id}/regions` endpoint so the client can push manual regions before running OCR/inpaint. This is a prerequisite for the frontend refactor.

**Files:**
- Modify: `neko-server/neko/core/models.py`
- Modify: `neko-server/neko/pipeline/session.py`
- Modify: `neko-server/neko/api/pages.py`
- Test: `neko-server/tests/test_api/test_pages.py`

- [ ] **Step 1: Write failing test for PUT /pages/{id}/regions**

In `neko-server/tests/test_api/test_pages.py`, add:

```python
def test_update_regions(client, sample_image_bytes):
    """PUT /pages/{id}/regions merges manual regions into session."""
    # Upload a page
    resp = client.post("/pages", files={"file": ("test.png", sample_image_bytes, "image/png")})
    page_id = resp.json()["page_id"]

    regions = [
        {
            "bounding_box": [10, 20, 100, 200],
            "contour_points": [],
            "region_type": "sfx",
            "block_type": "text",
            "confidence": 1.0,
        }
    ]
    resp = client.put(f"/pages/{page_id}/regions", json={"regions": regions})
    assert resp.status_code == 200
    assert resp.json()["count"] == 1

    # Verify the regions are accessible via get artifacts
    resp = client.get(f"/pages/{page_id}")
    assert "detect" in resp.json()["completed_stages"]


def test_update_regions_404(client):
    """PUT /pages/{id}/regions returns 404 for unknown page."""
    resp = client.put("/pages/nonexistent/regions", json={"regions": []})
    assert resp.status_code == 404
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_api/test_pages.py::test_update_regions -v`
Expected: FAIL — 405 Method Not Allowed (route doesn't exist yet)

- [ ] **Step 3: Add manual_regions field to PageSession**

In `neko-server/neko/pipeline/session.py`, the `PageSession` class needs to store manual regions. Find the `PageSession` class and add:

```python
from neko.core.models import TextRegion, DetectionResult
from neko.core.enums import PipelineStage

# In PageSession.__init__ or as a field:
self.manual_regions: list[TextRegion] = []
```

- [ ] **Step 4: Add PUT /pages/{page_id}/regions route**

In `neko-server/neko/api/pages.py`, add:

```python
@pages_router.put("/{page_id}/regions")
async def update_regions(
    page_id: str,
    request: Request,
    sessions: SessionManager = Depends(get_sessions),
):
    """Push client-side manual regions into the session's detection result."""
    try:
        session = sessions.get(page_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Page '{page_id}' not found")

    body = await request.json()
    raw_regions = body.get("regions", [])
    from neko.core.models import TextRegion, DetectionResult
    from neko.core.enums import PipelineStage

    regions = [TextRegion(**r) for r in raw_regions]
    session.manual_regions = regions

    # Merge into detection result if one exists, or create a new one
    existing = session.artifacts.get(PipelineStage.DETECT)
    if existing is not None:
        merged = list(existing.regions) + regions
        session.artifacts[PipelineStage.DETECT] = DetectionResult(
            regions=merged,
            mask=existing.mask,
            metadata={**existing.metadata, "manual_count": len(regions)},
        )
    else:
        session.artifacts[PipelineStage.DETECT] = DetectionResult(
            regions=regions,
            mask=None,
            metadata={"manual_count": len(regions)},
        )

    return {"count": len(regions)}
```

Add `Request` to the imports at the top of `pages.py` if not already present.

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_api/test_pages.py -v`
Expected: All tests PASS including the two new ones.

- [ ] **Step 6: Run full test suite**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest -v`
Expected: All 176+ tests PASS.

- [ ] **Step 7: Commit**

```bash
cd /Users/thompson/Desktop/game
git add neko-server/neko/api/pages.py neko-server/neko/pipeline/session.py neko-server/tests/test_api/test_pages.py
git commit -m "feat(server): add PUT /pages/{id}/regions endpoint for manual region sync"
```

---

### Task 2: ServerModels — Wire Format Types

Define all the Codable structs that mirror the server's JSON responses. These replace the `TranslationPipeline` types (`TextRegion`, `RecognizedText`, `TranslatedText`, `RegionType`, `BlockType`).

**Files:**
- Create: `NEKO/NEKO/Client/ServerModels.swift`

- [ ] **Step 1: Create the Client directory**

```bash
mkdir -p /Users/thompson/Desktop/game/NEKO/NEKO/Client
```

- [ ] **Step 2: Write ServerModels.swift**

Create `NEKO/NEKO/Client/ServerModels.swift`:

```swift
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

struct ServerTextRegion: Codable, Hashable {
    let boundingBox: [Double]
    let contourPoints: [[Double]]
    let regionType: ServerRegionType
    let blockType: ServerBlockType
    let confidence: Double

    enum CodingKeys: String, CodingKey {
        case boundingBox = "bounding_box"
        case contourPoints = "contour_points"
        case regionType = "region_type"
        case blockType = "block_type"
        case confidence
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
```

- [ ] **Step 3: Verify the file compiles**

Open Xcode or run:
```bash
cd /Users/thompson/Desktop/game/NEKO && xcodebuild -scheme NEKO -destination 'platform=macOS' build 2>&1 | tail -5
```

The build will fail due to existing `TranslationPipeline` import errors — that's expected. The new file itself should have no syntax errors (check for `ServerModels.swift` specifically in the output).

- [ ] **Step 4: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO/Client/ServerModels.swift
git commit -m "feat(client): add ServerModels with Codable types mirroring server API"
```

---

### Task 3: ServerConnection — Network Configuration

**Files:**
- Create: `NEKO/NEKO/Client/ServerConnection.swift`

- [ ] **Step 1: Write ServerConnection.swift**

Create `NEKO/NEKO/Client/ServerConnection.swift`:

```swift
import Foundation

final class ServerConnection: Sendable {
    let baseURL: URL
    let authToken: String?
    let session: URLSession

    init(
        baseURL: URL = URL(string: "http://localhost:8080")!,
        authToken: String? = nil,
        session: URLSession = .shared
    ) {
        self.baseURL = baseURL
        self.authToken = authToken
        self.session = session
    }

    func makeRequest(path: String, method: String = "GET") -> URLRequest {
        let url = baseURL.appendingPathComponent(path)
        var request = URLRequest(url: url)
        request.httpMethod = method
        if let token = authToken {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        return request
    }

    func makeJSONRequest(path: String, method: String = "POST", body: Encodable? = nil) throws -> URLRequest {
        var request = makeRequest(path: path, method: method)
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let body {
            request.httpBody = try JSONEncoder().encode(body)
        }
        return request
    }
}
```

- [ ] **Step 2: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO/Client/ServerConnection.swift
git commit -m "feat(client): add ServerConnection for base URL, auth, and request building"
```

---

### Task 4: NEKOClient — API Client

**Files:**
- Create: `NEKO/NEKO/Client/NEKOClient.swift`

- [ ] **Step 1: Write NEKOClient.swift**

Create `NEKO/NEKO/Client/NEKOClient.swift`:

```swift
import Foundation
import CoreGraphics
import ImageIO

enum NEKOClientError: Error, LocalizedError {
    case httpError(statusCode: Int, detail: String)
    case decodingError(String)
    case imageDecodingFailed

    var errorDescription: String? {
        switch self {
        case .httpError(let code, let detail): return "Server error \(code): \(detail)"
        case .decodingError(let msg): return "Decoding error: \(msg)"
        case .imageDecodingFailed: return "Failed to decode image from server"
        }
    }
}

final class NEKOClient: Sendable {
    private let connection: ServerConnection
    private let decoder: JSONDecoder

    init(connection: ServerConnection) {
        self.connection = connection
        self.decoder = JSONDecoder()
    }

    // MARK: - Health

    func health() async throws -> Bool {
        let request = connection.makeRequest(path: "/health")
        let (data, response) = try await connection.session.data(for: request)
        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
            return false
        }
        let body = try decoder.decode(HealthResponse.self, from: data)
        return body.status == "ok"
    }

    // MARK: - Pages

    func uploadPage(imageData: Data, filename: String = "page.png") async throws -> PageUploadResponse {
        let boundary = UUID().uuidString
        var request = connection.makeRequest(path: "/pages", method: "POST")
        request.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")

        var body = Data()
        body.append("--\(boundary)\r\n".data(using: .utf8)!)
        body.append("Content-Disposition: form-data; name=\"file\"; filename=\"\(filename)\"\r\n".data(using: .utf8)!)
        body.append("Content-Type: image/png\r\n\r\n".data(using: .utf8)!)
        body.append(imageData)
        body.append("\r\n--\(boundary)--\r\n".data(using: .utf8)!)
        request.httpBody = body

        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data, expected: 201)
        return try decoder.decode(PageUploadResponse.self, from: data)
    }

    func listPages() async throws -> [PageDetailResponse] {
        let request = connection.makeRequest(path: "/pages")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        return try decoder.decode([PageDetailResponse].self, from: data)
    }

    func getPage(_ pageId: String) async throws -> PageDetailResponse {
        let request = connection.makeRequest(path: "/pages/\(pageId)")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        return try decoder.decode(PageDetailResponse.self, from: data)
    }

    func deletePage(_ pageId: String) async throws {
        let request = connection.makeRequest(path: "/pages/\(pageId)", method: "DELETE")
        let (_, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: Data(), expected: 204)
    }

    func savePage(_ pageId: String) async throws -> String {
        let request = connection.makeRequest(path: "/pages/\(pageId)/save", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        let body = try decoder.decode(PageSaveResponse.self, from: data)
        return body.path
    }

    func updateRegions(_ pageId: String, regions: [ServerTextRegion]) async throws {
        let payload = ["regions": regions]
        let request = try connection.makeJSONRequest(
            path: "/pages/\(pageId)/regions",
            method: "PUT",
            body: payload
        )
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
    }

    // MARK: - Pipeline Stages

    func runDetection(_ pageId: String) async throws -> StageResponse<[ServerTextRegion]> {
        let request = connection.makeRequest(path: "/pages/\(pageId)/detect", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        return try parseStageResponse(response, data: data) { (body: DetectionResponseBody) in
            body.regions
        }
    }

    func runOCR(_ pageId: String) async throws -> StageResponse<[ServerRecognizedText]> {
        let request = connection.makeRequest(path: "/pages/\(pageId)/ocr", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        return try parseStageResponse(response, data: data) { (body: OCRResponseBody) in
            body.texts
        }
    }

    func runTranslation(_ pageId: String) async throws -> StageResponse<[ServerTranslatedText]> {
        let request = connection.makeRequest(path: "/pages/\(pageId)/translate", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        return try parseStageResponse(response, data: data) { (body: TranslationResponseBody) in
            body.translations
        }
    }

    func runInpaint(_ pageId: String) async throws -> StageResponse<String> {
        let request = connection.makeRequest(path: "/pages/\(pageId)/inpaint", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        return try parseStageResponse(response, data: data) { (body: ArtifactResponseBody) in
            body.artifactUrl
        }
    }

    func runRender(_ pageId: String) async throws -> StageResponse<String> {
        let request = connection.makeRequest(path: "/pages/\(pageId)/render", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        return try parseStageResponse(response, data: data) { (body: ArtifactResponseBody) in
            body.artifactUrl
        }
    }

    func runAll(_ pageId: String) async throws -> [String] {
        let request = connection.makeRequest(path: "/pages/\(pageId)/run-all", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        let body = try decoder.decode(RunAllResponseBody.self, from: data)
        return body.completedStages
    }

    func fetchArtifact(_ pageId: String, stage: String) async throws -> Data {
        let request = connection.makeRequest(path: "/pages/\(pageId)/artifacts/\(stage)")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        return data
    }

    // MARK: - Config

    func getProviders() async throws -> [ServerProviderInfo] {
        let request = connection.makeRequest(path: "/config/providers")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        return try decoder.decode([ServerProviderInfo].self, from: data)
    }

    func getConfig() async throws -> ServerConfigResponse {
        let request = connection.makeRequest(path: "/config")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        return try decoder.decode(ServerConfigResponse.self, from: data)
    }

    func updateConfig(activeProviders: [String: String]) async throws {
        let payload = ["active_providers": activeProviders]
        let request = try connection.makeJSONRequest(path: "/config", method: "PUT", body: payload)
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
    }

    // MARK: - Helpers

    private func checkHTTPResponse(_ response: URLResponse, data: Data, expected: Int = 200) throws {
        guard let http = response as? HTTPURLResponse else { return }
        guard http.statusCode == expected else {
            let detail: String
            if let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let d = json["detail"] as? String {
                detail = d
            } else {
                detail = String(data: data, encoding: .utf8) ?? "Unknown error"
            }
            throw NEKOClientError.httpError(statusCode: http.statusCode, detail: detail)
        }
    }

    private func parseStageResponse<Body: Decodable, Result>(
        _ response: URLResponse,
        data: Data,
        transform: (Body) -> Result
    ) throws -> StageResponse<Result> {
        guard let http = response as? HTTPURLResponse else {
            throw NEKOClientError.httpError(statusCode: 0, detail: "Not an HTTP response")
        }

        if http.statusCode == 202 {
            let loading = try decoder.decode(LoadingResponseBody.self, from: data)
            return StageResponse(isLoading: true, modelName: loading.model, result: nil)
        }

        try checkHTTPResponse(response, data: data)
        let body = try decoder.decode(Body.self, from: data)
        return StageResponse(isLoading: false, modelName: nil, result: transform(body))
    }
}

// MARK: - CGImage decoding from PNG data

extension NEKOClient {
    func fetchArtifactImage(_ pageId: String, stage: String) async throws -> CGImage {
        let data = try await fetchArtifact(pageId, stage: stage)
        guard let provider = CGDataProvider(data: data as CFData),
              let image = CGImage(
                  pngDataProviderSource: provider,
                  decode: nil,
                  shouldInterpolate: true,
                  intent: .defaultIntent
              ) else {
            throw NEKOClientError.imageDecodingFailed
        }
        return image
    }
}
```

- [ ] **Step 2: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO/Client/NEKOClient.swift
git commit -m "feat(client): add NEKOClient with typed async methods for all server endpoints"
```

---

### Task 5: EventStream — SSE Connection

**Files:**
- Create: `NEKO/NEKO/Client/EventStream.swift`

- [ ] **Step 1: Write EventStream.swift**

Create `NEKO/NEKO/Client/EventStream.swift`:

```swift
import Foundation

enum ServerEvent: Sendable {
    case modelLoading(stage: String, provider: String)
    case modelLoaded(stage: String, provider: String)
    case stageProgress(stage: String, progress: Float, message: String)
    case stageCompleted(pageId: String, stage: String)
    case keepalive
}

@Observable
final class EventStream {
    var isConnected = false

    private let connection: ServerConnection
    private var streamTask: Task<Void, Never>?
    private var continuation: AsyncStream<ServerEvent>.Continuation?

    init(connection: ServerConnection) {
        self.connection = connection
    }

    func connect() -> AsyncStream<ServerEvent> {
        disconnect()

        let (stream, continuation) = AsyncStream.makeStream(of: ServerEvent.self)
        self.continuation = continuation

        streamTask = Task { [weak self] in
            guard let self else { return }
            var backoff: UInt64 = 1_000_000_000 // 1 second

            while !Task.isCancelled {
                do {
                    try await self.openStream(continuation: continuation)
                    backoff = 1_000_000_000
                } catch {
                    if Task.isCancelled { break }
                    await MainActor.run { self.isConnected = false }
                    try? await Task.sleep(nanoseconds: backoff)
                    backoff = min(backoff * 2, 30_000_000_000) // max 30s
                }
            }

            continuation.finish()
        }

        return stream
    }

    func disconnect() {
        streamTask?.cancel()
        streamTask = nil
        continuation?.finish()
        continuation = nil
        isConnected = false
    }

    private func openStream(continuation: AsyncStream<ServerEvent>.Continuation) async throws {
        let request = connection.makeRequest(path: "/events")
        let (bytes, response) = try await connection.session.bytes(for: request)

        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
            throw URLError(.badServerResponse)
        }

        await MainActor.run { self.isConnected = true }

        for try await line in bytes.lines {
            if Task.isCancelled { break }

            if line.hasPrefix("data:") {
                let jsonString = String(line.dropFirst(5)).trimmingCharacters(in: .whitespaces)
                if let event = parseEvent(jsonString) {
                    continuation.yield(event)
                }
            } else if line.hasPrefix(": keepalive") || line.hasPrefix(":") {
                continuation.yield(.keepalive)
            }
        }
    }

    private func parseEvent(_ json: String) -> ServerEvent? {
        guard let data = json.data(using: .utf8),
              let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return nil
        }

        guard let type = dict["type"] as? String else { return nil }

        switch type {
        case "model_loading":
            guard let stage = dict["stage"] as? String,
                  let provider = dict["provider"] as? String else { return nil }
            return .modelLoading(stage: stage, provider: provider)

        case "model_loaded":
            guard let stage = dict["stage"] as? String,
                  let provider = dict["provider"] as? String else { return nil }
            return .modelLoaded(stage: stage, provider: provider)

        case "stage_progress":
            guard let stage = dict["stage"] as? String,
                  let progress = dict["progress"] as? Double,
                  let message = dict["message"] as? String else { return nil }
            return .stageProgress(stage: stage, progress: Float(progress), message: message)

        case "stage_completed":
            guard let pageId = dict["page_id"] as? String,
                  let stage = dict["stage"] as? String else { return nil }
            return .stageCompleted(pageId: pageId, stage: stage)

        default:
            return nil
        }
    }
}
```

- [ ] **Step 2: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO/Client/EventStream.swift
git commit -m "feat(client): add EventStream with SSE parsing, reconnection, and typed events"
```

---

### Task 6: MangaPage Refactor

Replace the TranslationPipeline types in `MangaPage` with `ServerModels` types and add `serverPageId`.

**Files:**
- Modify: `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift` (lines 1-24: imports and MangaPage struct)

- [ ] **Step 1: Replace MangaPage struct**

In `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift`, replace the import and the `MangaPage` struct (lines 1-24):

Old:
```swift
import SwiftUI
import CoreGraphics
import ImageIO
import TranslationPipeline

enum PageStatus: Equatable {
    case pending
    case inProgress
    case translated
}

struct MangaPage: Identifiable {
    let id = UUID()
    let image: CGImage
    var status: PageStatus = .pending
    var rawDetectedRegions: [TextRegion] = []
    var regions: [TextRegion] = []
    var detectedBubbles: [CGRect] = []
    var manualRegions: [TextRegion] = []
    var recognizedTexts: [RecognizedText] = []
    var translatedTexts: [TranslatedText] = []
    var cleanedImage: CGImage?
    var finalImage: CGImage?
}
```

New:
```swift
import SwiftUI
import CoreGraphics
import ImageIO

enum PageStatus: Equatable {
    case pending
    case uploading
    case inProgress
    case translated
}

struct MangaPage: Identifiable {
    let id = UUID()
    let serverPageId: String
    let image: CGImage
    var status: PageStatus = .pending
    var completedStages: Set<String> = []

    var regions: [ServerTextRegion] = []
    var manualRegions: [ServerTextRegion] = []
    var recognizedTexts: [ServerRecognizedText] = []
    var translatedTexts: [ServerTranslatedText] = []
    var cleanedImage: CGImage?
    var finalImage: CGImage?
}
```

- [ ] **Step 2: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO/ViewModels/WorkspaceViewModel.swift
git commit -m "refactor: replace MangaPage TranslationPipeline types with ServerModels"
```

---

### Task 7: WorkspaceViewModel Refactor

Replace the local pipeline with NEKOClient calls. This is the largest task — it rewires every `runStep` case, removes dead code, and adds the EventStream listener.

**Files:**
- Modify: `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift`

- [ ] **Step 1: Replace the full WorkspaceViewModel**

Replace the entire content of `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift` with:

```swift
import SwiftUI
import CoreGraphics
import ImageIO

enum PageStatus: Equatable {
    case pending
    case uploading
    case inProgress
    case translated
}

struct MangaPage: Identifiable {
    let id = UUID()
    let serverPageId: String
    let image: CGImage
    var status: PageStatus = .pending
    var completedStages: Set<String> = []

    var regions: [ServerTextRegion] = []
    var manualRegions: [ServerTextRegion] = []
    var recognizedTexts: [ServerRecognizedText] = []
    var translatedTexts: [ServerTranslatedText] = []
    var cleanedImage: CGImage?
    var finalImage: CGImage?
}

enum CanvasMode: String, CaseIterable {
    case view = "View"
    case draw = "Draw"
}

enum PipelineStep: Int, CaseIterable {
    case detect, ocr, translate, inpaint, render

    var label: String {
        switch self {
        case .detect: return "Detect"
        case .ocr: return "OCR"
        case .translate: return "Translate"
        case .inpaint: return "Inpaint"
        case .render: return "Render"
        }
    }

    var serverStage: String {
        switch self {
        case .detect: return "detect"
        case .ocr: return "ocr"
        case .translate: return "translate"
        case .inpaint: return "inpaint"
        case .render: return "render"
        }
    }

    init?(serverStage: String) {
        switch serverStage {
        case "detect": self = .detect
        case "ocr": self = .ocr
        case "translate": self = .translate
        case "inpaint": self = .inpaint
        case "render": self = .render
        default: return nil
        }
    }
}

@Observable
final class WorkspaceViewModel {
    var pages: [MangaPage] = []
    var selectedPageIndex: Int?
    var selectedRegionIndex: Int?
    var currentStep: PipelineStep = .detect
    var isProcessing = false
    var errorMessage: String?

    // Client-side filters
    var filterBlockTypes: Set<ServerBlockType> = [.text]
    var filterMinConfidence: Float = 0.0
    var filterMinSize: Double = 0.02

    // Detection params (sent to server)
    var bubbleConfidence: Double = 0.5

    // Loading state
    var loadingStages: Set<String> = []
    var stageProgress: [String: Float] = [:]
    var isServerConnected: Bool { eventStream.isConnected }

    // Canvas state
    var showOriginal: Bool = false
    var canvasMode: CanvasMode = .view
    var isSpaceHeld = false
    var drawingRect: CGRect?

    let client: NEKOClient
    let eventStream: EventStream
    private var eventTask: Task<Void, Never>?

    var effectiveMode: CanvasMode {
        isSpaceHeld ? (canvasMode == .view ? .draw : .view) : canvasMode
    }

    var selectedPage: MangaPage? {
        guard let index = selectedPageIndex, pages.indices.contains(index) else { return nil }
        return pages[index]
    }

    var filteredRegions: [ServerTextRegion] {
        guard let page = selectedPage else { return [] }
        let all = page.regions + page.manualRegions
        return all.filter { region in
            filterBlockTypes.contains(region.blockType) &&
            Double(region.confidence) >= Double(filterMinConfidence) &&
            meetsMinSize(region)
        }
    }

    var filteredRegionCount: Int { filteredRegions.count }

    var selectedRegion: ServerTextRegion? {
        let regions = filteredRegions
        guard let regionIndex = selectedRegionIndex, regions.indices.contains(regionIndex) else { return nil }
        return regions[regionIndex]
    }

    init(client: NEKOClient, eventStream: EventStream) {
        self.client = client
        self.eventStream = eventStream
    }

    // MARK: - Lifecycle

    func start() {
        listenForEvents()
    }

    func stop() {
        eventTask?.cancel()
        eventTask = nil
        eventStream.disconnect()
    }

    // MARK: - Import

    func importImages(from urls: [URL]) {
        for url in urls {
            guard let provider = CGDataProvider(url: url as CFURL),
                  let image = CGImage(
                      pngDataProviderSource: provider,
                      decode: nil, shouldInterpolate: true,
                      intent: .defaultIntent
                  ) ?? CGImage(
                      jpegDataProviderSource: provider,
                      decode: nil, shouldInterpolate: true,
                      intent: .defaultIntent
                  ) else { continue }

            Task {
                await uploadAndAdd(image: image)
            }
        }
    }

    private func uploadAndAdd(image: CGImage) async {
        let pngData = encodePNG(image)
        guard !pngData.isEmpty else { return }

        do {
            let response = try await client.uploadPage(imageData: pngData)
            let page = MangaPage(serverPageId: response.pageId, image: image)
            await MainActor.run {
                pages.append(page)
                if selectedPageIndex == nil {
                    selectedPageIndex = 0
                }
            }
        } catch {
            await MainActor.run {
                errorMessage = "Upload failed: \(error.localizedDescription)"
            }
        }
    }

    // MARK: - Pipeline

    func runStep(_ step: PipelineStep) async {
        guard let pageIndex = selectedPageIndex,
              pages.indices.contains(pageIndex) else { return }

        isProcessing = true
        errorMessage = nil
        pages[pageIndex].status = .inProgress
        let pageId = pages[pageIndex].serverPageId

        do {
            // Sync manual regions before OCR or inpaint
            if (step == .ocr || step == .inpaint) && !pages[pageIndex].manualRegions.isEmpty {
                try await client.updateRegions(pageId, regions: pages[pageIndex].manualRegions)
            }

            switch step {
            case .detect:
                let response = try await client.runDetection(pageId)
                if response.isLoading {
                    loadingStages.insert(step.serverStage)
                    isProcessing = false
                    return
                }
                pages[pageIndex].regions = response.result ?? []
                pages[pageIndex].completedStages.insert("detect")

            case .ocr:
                let response = try await client.runOCR(pageId)
                if response.isLoading {
                    loadingStages.insert(step.serverStage)
                    isProcessing = false
                    return
                }
                pages[pageIndex].recognizedTexts = response.result ?? []
                pages[pageIndex].completedStages.insert("ocr")

            case .translate:
                let response = try await client.runTranslation(pageId)
                if response.isLoading {
                    loadingStages.insert(step.serverStage)
                    isProcessing = false
                    return
                }
                pages[pageIndex].translatedTexts = response.result ?? []
                pages[pageIndex].completedStages.insert("translate")

            case .inpaint:
                let response = try await client.runInpaint(pageId)
                if response.isLoading {
                    loadingStages.insert(step.serverStage)
                    isProcessing = false
                    return
                }
                let image = try await client.fetchArtifactImage(pageId, stage: "inpaint")
                pages[pageIndex].cleanedImage = image
                pages[pageIndex].completedStages.insert("inpaint")

            case .render:
                let response = try await client.runRender(pageId)
                if response.isLoading {
                    loadingStages.insert(step.serverStage)
                    isProcessing = false
                    return
                }
                let image = try await client.fetchArtifactImage(pageId, stage: "render")
                pages[pageIndex].finalImage = image
                pages[pageIndex].completedStages.insert("render")
                pages[pageIndex].status = .translated
            }

            if step.rawValue < PipelineStep.allCases.count - 1 {
                currentStep = PipelineStep(rawValue: step.rawValue + 1)!
            }
        } catch {
            errorMessage = error.localizedDescription
            pages[pageIndex].status = .pending
        }

        isProcessing = false
    }

    func runAll() async {
        for step in PipelineStep.allCases {
            await runStep(step)
            if errorMessage != nil { break }
        }
    }

    // MARK: - Manual Regions

    func addManualRegion(boundingBox: CGRect) {
        guard let pageIndex = selectedPageIndex,
              pages.indices.contains(pageIndex) else { return }

        let region = ServerTextRegion(
            boundingBox: [boundingBox.minX, boundingBox.minY, boundingBox.maxX, boundingBox.maxY].map(Double.init),
            contourPoints: [],
            regionType: .sfx,
            blockType: .text,
            confidence: 1.0
        )
        pages[pageIndex].manualRegions.append(region)
    }

    func deleteSelectedRegion() {
        guard let pageIndex = selectedPageIndex,
              pages.indices.contains(pageIndex),
              let regionIndex = selectedRegionIndex else { return }

        let regions = filteredRegions
        guard regions.indices.contains(regionIndex) else { return }
        let target = regions[regionIndex]

        let serverCount = pages[pageIndex].regions.count
        if regionIndex < serverCount {
            pages[pageIndex].regions.removeAll { $0 == target }
        } else {
            pages[pageIndex].manualRegions.removeAll { $0 == target }
        }

        selectedRegionIndex = nil
    }

    // MARK: - EventStream

    private func listenForEvents() {
        eventTask = Task { [weak self] in
            guard let self else { return }
            for await event in self.eventStream.connect() {
                if Task.isCancelled { break }
                await MainActor.run {
                    self.handleEvent(event)
                }
            }
        }
    }

    private func handleEvent(_ event: ServerEvent) {
        switch event {
        case .modelLoading(let stage, _):
            loadingStages.insert(stage)

        case .modelLoaded(let stage, _):
            loadingStages.remove(stage)
            if let step = PipelineStep(serverStage: stage) {
                Task { await runStep(step) }
            }

        case .stageProgress(let stage, let progress, _):
            stageProgress[stage] = progress

        case .stageCompleted(_, let stage):
            stageProgress.removeValue(forKey: stage)

        case .keepalive:
            break
        }
    }

    // MARK: - Helpers

    private func meetsMinSize(_ region: ServerTextRegion) -> Bool {
        guard let page = selectedPage else { return true }
        let imageHeight = Double(page.image.height)
        let minDimension = imageHeight * filterMinSize
        let rect = region.cgRect
        return Double(rect.height) >= minDimension || Double(rect.width) >= minDimension
    }

    private func encodePNG(_ image: CGImage) -> Data {
        let mutableData = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(mutableData, "public.png" as CFString, 1, nil) else {
            return Data()
        }
        CGImageDestinationAddImage(dest, image, nil)
        CGImageDestinationFinalize(dest)
        return mutableData as Data
    }
}
```

- [ ] **Step 2: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO/ViewModels/WorkspaceViewModel.swift
git commit -m "refactor: rewrite WorkspaceViewModel to use NEKOClient instead of local pipeline"
```

---

### Task 8: MainWorkspaceView Refactor

Remove TranslationPipeline setup, wire NEKOClient and EventStream.

**Files:**
- Modify: `NEKO/NEKO/Views/MainWorkspaceView.swift`

- [ ] **Step 1: Replace MainWorkspaceView**

Replace the entire content of `NEKO/NEKO/Views/MainWorkspaceView.swift` with:

```swift
import SwiftUI

struct MainWorkspaceView: View {
    @State var viewModel: WorkspaceViewModel

    init() {
        let connection = ServerConnection()
        let client = NEKOClient(connection: connection)
        let eventStream = EventStream(connection: connection)
        _viewModel = State(initialValue: WorkspaceViewModel(client: client, eventStream: eventStream))
    }

    var body: some View {
        NavigationSplitView {
            PageListSidebar(viewModel: viewModel)
                .frame(minWidth: 150)
        } detail: {
            VStack(spacing: 0) {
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
        .onAppear {
            viewModel.start()
        }
        .onDisappear {
            viewModel.stop()
        }
    }
}
```

- [ ] **Step 2: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO/Views/MainWorkspaceView.swift
git commit -m "refactor: simplify MainWorkspaceView — remove TranslationPipeline, wire NEKOClient"
```

---

### Task 9: CanvasView Refactor

Remove `TranslationPipeline` import, update to use `filteredRegions` and `ServerTextRegion` types. Remove bubble overlay loop (bubbles no longer tracked separately).

**Files:**
- Modify: `NEKO/NEKO/Views/CanvasView.swift`

- [ ] **Step 1: Replace CanvasView**

Replace the entire content of `NEKO/NEKO/Views/CanvasView.swift` with:

```swift
import SwiftUI
import AppKit

struct CanvasView: View {
    @Bindable var viewModel: WorkspaceViewModel
    @State private var zoomScale: CGFloat = 1.0
    @State private var lastZoomScale: CGFloat = 1.0
    @State private var offset: CGSize = .zero
    @State private var lastOffset: CGSize = .zero
    @State private var keyDownMonitor: Any?
    @State private var keyUpMonitor: Any?
    @State private var dragStart: CGPoint?
    @State private var imageGeometrySize: CGSize = .zero
    @State private var containerSize: CGSize = .zero

    var body: some View {
        GeometryReader { geometry in
            ZStack {
                Color(nsColor: .controlBackgroundColor)
                    .onTapGesture {
                        viewModel.selectedRegionIndex = nil
                    }

                if let page = viewModel.selectedPage {
                    let displayImage = viewModel.showOriginal ? page.image : (page.finalImage ?? page.cleanedImage ?? page.image)

                    ZStack {
                        Image(decorative: displayImage, scale: 1.0)
                            .resizable()
                            .aspectRatio(contentMode: .fit)

                        GeometryReader { imageGeometry in
                            Color.clear.onAppear { imageGeometrySize = imageGeometry.size }
                                .onChange(of: imageGeometry.size) { _, newSize in imageGeometrySize = newSize }
                            let imageSize = CGSize(
                                width: CGFloat(page.image.width),
                                height: CGFloat(page.image.height)
                            )
                            let displaySize = aspectFitSize(imageSize, in: imageGeometry.size)
                            let scaleX = displaySize.width / imageSize.width
                            let scaleY = displaySize.height / imageSize.height
                            let offsetX = (imageGeometry.size.width - displaySize.width) / 2
                            let offsetY = (imageGeometry.size.height - displaySize.height) / 2

                            let regions = viewModel.filteredRegions
                            ForEach(Array(regions.enumerated()), id: \.offset) { index, region in
                                let rect = regionDisplayRect(region, scaleX: scaleX, scaleY: scaleY, offsetX: offsetX, offsetY: offsetY)

                                Rectangle()
                                    .stroke(
                                        regionColor(region.regionType, isSelected: viewModel.selectedRegionIndex == index),
                                        style: region.regionType == .sfx
                                            ? StrokeStyle(lineWidth: 2, dash: [5, 3])
                                            : StrokeStyle(lineWidth: 2)
                                    )
                                    .fill(regionColor(region.regionType, isSelected: viewModel.selectedRegionIndex == index).opacity(0.1))
                                    .frame(width: rect.width, height: rect.height)
                                    .position(x: rect.midX, y: rect.midY)
                                    .onTapGesture {
                                        viewModel.selectedRegionIndex = index
                                    }
                            }

                            if let drawRect = viewModel.drawingRect {
                                ZStack(alignment: .topLeading) {
                                    Rectangle()
                                        .stroke(.red, style: StrokeStyle(lineWidth: 2, dash: [6, 4]))
                                        .frame(width: drawRect.width, height: drawRect.height)

                                    Text("SFX")
                                        .font(.caption2.bold())
                                        .foregroundStyle(.red)
                                        .offset(x: 2, y: -16)
                                }
                                .position(x: drawRect.midX, y: drawRect.midY)
                                .allowsHitTesting(false)
                            }

                            if let selectedIndex = viewModel.selectedRegionIndex,
                               regions.indices.contains(selectedIndex) {
                                let region = regions[selectedIndex]
                                let rect = regionDisplayRect(region, scaleX: scaleX, scaleY: scaleY, offsetX: offsetX, offsetY: offsetY)

                                RegionPopoverView(viewModel: viewModel, regionIndex: selectedIndex)
                                    .scaleEffect(1 / zoomScale)
                                    .position(
                                        x: min(rect.maxX + 130, imageGeometry.size.width - 130),
                                        y: max(rect.midY, 160)
                                    )
                            }
                        }
                    }
                    .scaleEffect(zoomScale)
                    .offset(offset)

                    VStack {
                        Spacer()
                        HStack {
                            PageSummaryBadge(
                                regionCount: viewModel.filteredRegions.count,
                                ocrCount: page.recognizedTexts.filter { !$0.text.isEmpty }.count,
                                translatedCount: page.translatedTexts.count
                            )

                            Picker("Mode", selection: $viewModel.canvasMode) {
                                ForEach(CanvasMode.allCases, id: \.self) { mode in
                                    Text(mode.rawValue).tag(mode)
                                }
                            }
                            .pickerStyle(.segmented)
                            .labelsHidden()
                            .frame(width: 120)
                            .padding(.horizontal, 6)
                            .padding(.vertical, 4)
                            .background(.ultraThinMaterial)
                            .clipShape(RoundedRectangle(cornerRadius: 8))

                            Spacer()
                        }
                        .padding(12)
                    }
                } else {
                    Text("Select a page to begin")
                        .foregroundStyle(.secondary)
                }
            }
            .onAppear { containerSize = geometry.size }
            .onChange(of: geometry.size) { _, newSize in containerSize = newSize }
            .gesture(
                MagnifyGesture()
                    .onChanged { value in
                        zoomScale = max(0.5, min(5.0, lastZoomScale * value.magnification))
                    }
                    .onEnded { value in
                        zoomScale = max(0.5, min(5.0, lastZoomScale * value.magnification))
                        lastZoomScale = zoomScale
                    }
            )
            .simultaneousGesture(
                DragGesture(minimumDistance: 5)
                    .onChanged { value in
                        if viewModel.effectiveMode == .draw {
                            let localStart = screenToLocal(value.startLocation)
                            let localPoint = screenToLocal(value.location)
                            if dragStart == nil {
                                dragStart = localStart
                            }
                            if let start = dragStart {
                                let origin = CGPoint(
                                    x: min(start.x, localPoint.x),
                                    y: min(start.y, localPoint.y)
                                )
                                let size = CGSize(
                                    width: abs(localPoint.x - start.x),
                                    height: abs(localPoint.y - start.y)
                                )
                                viewModel.drawingRect = CGRect(origin: origin, size: size)
                            }
                        } else {
                            offset = CGSize(
                                width: lastOffset.width + value.translation.width,
                                height: lastOffset.height + value.translation.height
                            )
                        }
                    }
                    .onEnded { value in
                        if viewModel.effectiveMode == .draw {
                            if let drawRect = viewModel.drawingRect,
                               drawRect.width >= 10 && drawRect.height >= 10,
                               let page = viewModel.selectedPage {

                                let imageSize = CGSize(
                                    width: CGFloat(page.image.width),
                                    height: CGFloat(page.image.height)
                                )
                                let displaySize = aspectFitSize(imageSize, in: imageGeometrySize)
                                let scaleX = displaySize.width / imageSize.width
                                let scaleY = displaySize.height / imageSize.height
                                let displayOffsetX = (imageGeometrySize.width - displaySize.width) / 2
                                let displayOffsetY = (imageGeometrySize.height - displaySize.height) / 2

                                let imageRect = CGRect(
                                    x: (drawRect.origin.x - displayOffsetX) / scaleX,
                                    y: (drawRect.origin.y - displayOffsetY) / scaleY,
                                    width: drawRect.width / scaleX,
                                    height: drawRect.height / scaleY
                                )
                                viewModel.addManualRegion(boundingBox: imageRect)
                            }
                            viewModel.drawingRect = nil
                            dragStart = nil
                        } else {
                            lastOffset = offset
                        }
                    }
            )
            .onAppear {
                keyDownMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
                    if event.keyCode == 49 {
                        if !event.isARepeat {
                            viewModel.isSpaceHeld = true
                        }
                        return nil
                    }
                    if event.keyCode == 51 || event.keyCode == 117 {
                        viewModel.deleteSelectedRegion()
                        return nil
                    }
                    if event.keyCode == 53 {
                        viewModel.selectedRegionIndex = nil
                        return nil
                    }
                    return event
                }
                keyUpMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyUp) { event in
                    if event.keyCode == 49 {
                        viewModel.isSpaceHeld = false
                        return nil
                    }
                    return event
                }
            }
            .onDisappear {
                if let monitor = keyDownMonitor { NSEvent.removeMonitor(monitor) }
                if let monitor = keyUpMonitor { NSEvent.removeMonitor(monitor) }
            }
            .onContinuousHover { phase in
                switch phase {
                case .active:
                    if viewModel.effectiveMode == .draw {
                        NSCursor.crosshair.push()
                    } else {
                        NSCursor.arrow.push()
                    }
                case .ended:
                    NSCursor.pop()
                }
            }
            .onChange(of: viewModel.effectiveMode) { _, newMode in
                if newMode == .draw {
                    NSCursor.crosshair.push()
                } else {
                    NSCursor.pop()
                }
            }
        }
    }

    private func regionDisplayRect(_ region: ServerTextRegion, scaleX: CGFloat, scaleY: CGFloat, offsetX: CGFloat, offsetY: CGFloat) -> CGRect {
        let box = region.cgRect
        return CGRect(
            x: box.origin.x * scaleX + offsetX,
            y: box.origin.y * scaleY + offsetY,
            width: box.width * scaleX,
            height: box.height * scaleY
        )
    }

    private func regionColor(_ type: ServerRegionType, isSelected: Bool) -> Color {
        if isSelected { return .yellow }
        switch type {
        case .bubble, .caption: return .blue
        case .sfx: return .orange
        }
    }

    private func screenToLocal(_ point: CGPoint) -> CGPoint {
        let centerX = containerSize.width / 2
        let centerY = containerSize.height / 2
        return CGPoint(
            x: (point.x - centerX - offset.width) / zoomScale + centerX,
            y: (point.y - centerY - offset.height) / zoomScale + centerY
        )
    }

    private func aspectFitSize(_ imageSize: CGSize, in containerSize: CGSize) -> CGSize {
        let widthRatio = containerSize.width / imageSize.width
        let heightRatio = containerSize.height / imageSize.height
        let scale = min(widthRatio, heightRatio)
        return CGSize(width: imageSize.width * scale, height: imageSize.height * scale)
    }
}
```

- [ ] **Step 2: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO/Views/CanvasView.swift
git commit -m "refactor: update CanvasView to use ServerTextRegion and filteredRegions"
```

---

### Task 10: RegionPopoverView Refactor

Update to use `ServerModels` types. The popover shows region details, OCR text, and editable translation.

**Files:**
- Modify: `NEKO/NEKO/Views/RegionPopoverView.swift`

- [ ] **Step 1: Replace RegionPopoverView**

Replace the entire content of `NEKO/NEKO/Views/RegionPopoverView.swift` with:

```swift
import SwiftUI

struct RegionPopoverView: View {
    @Bindable var viewModel: WorkspaceViewModel
    let regionIndex: Int

    private var page: MangaPage? { viewModel.selectedPage }
    private var region: ServerTextRegion? {
        let regions = viewModel.filteredRegions
        guard regions.indices.contains(regionIndex) else { return nil }
        return regions[regionIndex]
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    if let region = region {
                        regionHeader(region)

                        if let recognized = page?.recognizedTexts.first(where: { $0.region == region }) {
                            japaneseSection(recognized)
                        }

                        if let pageIndex = viewModel.selectedPageIndex,
                           let textIndex = page?.translatedTexts.firstIndex(where: { $0.original.region == region }) {
                            translationSection(pageIndex: pageIndex, textIndex: textIndex)
                        }

                        Divider()

                        Button(role: .destructive) {
                            viewModel.deleteSelectedRegion()
                        } label: {
                            Label("Delete Region", systemImage: "trash")
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.bordered)
                    }
                }
                .padding(10)
            }
        }
        .frame(width: 240)
        .frame(maxHeight: 300)
        .background(.ultraThickMaterial)
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .shadow(color: .black.opacity(0.3), radius: 12)
    }

    private var header: some View {
        HStack {
            Text("Region \(regionIndex + 1)")
                .font(.subheadline.bold())
            Spacer()
            Button {
                viewModel.selectedRegionIndex = nil
            } label: {
                Image(systemName: "xmark")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            .buttonStyle(.plain)
        }
        .padding(10)
    }

    private func regionHeader(_ region: ServerTextRegion) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(region.regionType.rawValue.capitalized)
                .font(.caption.bold())
                .foregroundStyle(.secondary)
            HStack {
                let rect = region.cgRect
                Text("\(Int(rect.width))x\(Int(rect.height))")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Spacer()
                Text(String(format: "%.0f%%", region.confidence * 100))
                    .font(.caption.bold())
                    .foregroundStyle(region.confidence > 0.8 ? .green : .orange)
            }
        }
    }

    private func japaneseSection(_ recognized: ServerRecognizedText) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("Japanese", systemImage: "character.ja")
                .font(.caption.bold())
                .foregroundStyle(.secondary)
            Text(recognized.text)
                .font(.callout)
                .padding(6)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color(nsColor: .textBackgroundColor))
                .clipShape(RoundedRectangle(cornerRadius: 4))
        }
    }

    private func translationSection(pageIndex: Int, textIndex: Int) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("English", systemImage: "character.en")
                .font(.caption.bold())
                .foregroundStyle(.secondary)
            TextField(
                "Translation",
                text: Binding(
                    get: { viewModel.pages[pageIndex].translatedTexts[textIndex].translatedText },
                    set: { newValue in
                        viewModel.pages[pageIndex].translatedTexts[textIndex].translatedText = newValue
                    }
                ),
                axis: .vertical
            )
            .textFieldStyle(.roundedBorder)
            .font(.callout)
            .lineLimit(2...4)
        }
    }
}
```

- [ ] **Step 2: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO/Views/RegionPopoverView.swift
git commit -m "refactor: update RegionPopoverView to use ServerModels types"
```

---

### Task 11: DetectionTuningPanel Refactor

Remove cloud toggles, detection mode picker, and Google Vision API settings. Keep bubble confidence slider and client-side filter sliders. Add server connection section.

**Files:**
- Modify: `NEKO/NEKO/Views/DetectionTuningPanel.swift`

- [ ] **Step 1: Replace DetectionTuningPanel**

Replace the entire content of `NEKO/NEKO/Views/DetectionTuningPanel.swift` with:

```swift
import SwiftUI

struct DetectionTuningPanel: View {
    @Bindable var viewModel: WorkspaceViewModel

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Detection Tuning")
                .font(.headline)
                .padding(12)

            Divider()

            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    serverSection
                    bubbleDetectionSection
                    liveFiltersSection
                    statsSection
                }
                .padding(12)
            }
        }
        .background(Color(nsColor: .controlBackgroundColor))
    }

    private var serverSection: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("Server", systemImage: "network")
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            HStack(spacing: 6) {
                Circle()
                    .fill(viewModel.isServerConnected ? .green : .red)
                    .frame(width: 8, height: 8)
                Text(viewModel.isServerConnected ? "Connected" : "Disconnected")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            if !viewModel.loadingStages.isEmpty {
                ForEach(Array(viewModel.loadingStages), id: \.self) { stage in
                    HStack {
                        ProgressView()
                            .scaleEffect(0.6)
                        Text("Loading \(stage)...")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        if let progress = viewModel.stageProgress[stage] {
                            Spacer()
                            Text(String(format: "%.0f%%", progress * 100))
                                .font(.caption.monospaced())
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }
        }
    }

    private var bubbleDetectionSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("Bubble Detection", systemImage: "bubble.left")
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            VStack(alignment: .leading, spacing: 2) {
                HStack {
                    Text("Confidence")
                        .font(.caption)
                    Spacer()
                    Text(String(format: "%.2f", viewModel.bubbleConfidence))
                        .font(.caption.monospaced())
                        .foregroundStyle(.secondary)
                }
                Slider(value: $viewModel.bubbleConfidence, in: 0.1...1.0, step: 0.05)
            }

            Button {
                Task { await viewModel.runStep(.detect) }
            } label: {
                Label("Re-detect", systemImage: "arrow.clockwise")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)
            .disabled(viewModel.isProcessing || viewModel.selectedPage == nil)
        }
    }

    private var liveFiltersSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("Live Filters", systemImage: "line.3.horizontal.decrease")
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            VStack(alignment: .leading, spacing: 4) {
                Text("Block Types")
                    .font(.caption)
                blockTypeToggle("Text", type: .text)
                blockTypeToggle("Picture", type: .picture)
                blockTypeToggle("Ruler", type: .ruler)
                blockTypeToggle("Barcode", type: .barcode)
            }

            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    Text("Confidence")
                        .font(.caption)
                    Spacer()
                    Text(String(format: "%.2f", viewModel.filterMinConfidence))
                        .font(.caption.monospaced())
                        .foregroundStyle(.secondary)
                }
                Slider(value: Binding(
                    get: { Double(viewModel.filterMinConfidence) },
                    set: { viewModel.filterMinConfidence = Float($0) }
                ), in: 0...1, step: 0.05)
            }

            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    Text("Min Region Size")
                        .font(.caption)
                    Spacer()
                    Text(String(format: "%.1f%%", viewModel.filterMinSize * 100))
                        .font(.caption.monospaced())
                        .foregroundStyle(.secondary)
                }
                Slider(value: $viewModel.filterMinSize, in: 0...0.1, step: 0.005)
            }
        }
    }

    private var statsSection: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("Detection Stats", systemImage: "chart.bar")
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            LabeledContent("Server regions") {
                Text("\(viewModel.selectedPage?.regions.count ?? 0)")
                    .font(.caption.monospaced())
            }
            .font(.caption)

            LabeledContent("Manual regions") {
                Text("\(viewModel.selectedPage?.manualRegions.count ?? 0)")
                    .font(.caption.monospaced())
            }
            .font(.caption)

            LabeledContent("After filters") {
                Text("\(viewModel.filteredRegionCount)")
                    .font(.caption.monospaced())
                    .foregroundStyle(.green)
            }
            .font(.caption)
        }
    }

    private func blockTypeToggle(_ label: String, type: ServerBlockType) -> some View {
        Toggle(label, isOn: Binding(
            get: { viewModel.filterBlockTypes.contains(type) },
            set: { enabled in
                if enabled {
                    viewModel.filterBlockTypes.insert(type)
                } else {
                    viewModel.filterBlockTypes.remove(type)
                }
            }
        ))
        .font(.caption)
        .toggleStyle(.checkbox)
    }
}
```

- [ ] **Step 2: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO/Views/DetectionTuningPanel.swift
git commit -m "refactor: simplify DetectionTuningPanel — remove cloud toggles, add server status"
```

---

### Task 12: PipelineToolbar Refactor

Add loading state indicators for 202 responses. Rename "Typeset" to "Render" to match server stages.

**Files:**
- Modify: `NEKO/NEKO/Views/PipelineToolbar.swift`

- [ ] **Step 1: Replace PipelineToolbar**

Replace the entire content of `NEKO/NEKO/Views/PipelineToolbar.swift` with:

```swift
import SwiftUI
import AppKit
import UniformTypeIdentifiers

struct PipelineToolbar: View {
    @Bindable var viewModel: WorkspaceViewModel

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 6) {
                ForEach(PipelineStep.allCases, id: \.self) { step in
                    stepButton(step)
                }

                Spacer()

                if let error = viewModel.errorMessage {
                    Text(error)
                        .font(.caption)
                        .foregroundStyle(.red)
                        .lineLimit(2)
                        .truncationMode(.tail)
                        .frame(maxWidth: 400)
                        .help(error)
                }

                Toggle(isOn: $viewModel.showOriginal) {
                    Label("Original", systemImage: "eye")
                }
                .toggleStyle(.button)
                .disabled(viewModel.selectedPage == nil)

                Button("Run All") {
                    Task { await viewModel.runAll() }
                }
                .buttonStyle(.borderedProminent)
                .tint(.green)
                .disabled(viewModel.isProcessing || viewModel.selectedPage == nil || !viewModel.isServerConnected)

                Button("Export") {
                    guard let image = viewModel.selectedPage?.finalImage else { return }
                    let panel = NSSavePanel()
                    panel.allowedContentTypes = [.png]
                    panel.nameFieldStringValue = "translated_page.png"
                    if panel.runModal() == .OK, let url = panel.url {
                        try? ExportService().exportPNG(image: image, to: url)
                    }
                }
                .disabled(viewModel.selectedPage?.finalImage == nil)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)

            Divider()
        }
        .background(Color(nsColor: .windowBackgroundColor))
    }

    private func stepButton(_ step: PipelineStep) -> some View {
        let isActive = step == viewModel.currentStep
        let isCompleted = step.rawValue < viewModel.currentStep.rawValue
        let isLoading = viewModel.loadingStages.contains(step.serverStage)

        return Button(step.label) {
            Task { await viewModel.runStep(step) }
        }
        .buttonStyle(.bordered)
        .tint(isActive ? .accentColor : (isCompleted ? .accentColor.opacity(0.5) : nil))
        .disabled(viewModel.isProcessing || viewModel.selectedPage == nil || isLoading || !viewModel.isServerConnected)
        .overlay {
            if isLoading || (viewModel.isProcessing && step == viewModel.currentStep) {
                ProgressView()
                    .scaleEffect(0.6)
            }
        }
    }
}
```

- [ ] **Step 2: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO/Views/PipelineToolbar.swift
git commit -m "refactor: update PipelineToolbar with loading states and server connection guard"
```

---

### Task 13: SettingsView Refactor

Replace API key fields with server URL and auth token. Add provider selection.

**Files:**
- Modify: `NEKO/NEKO/Views/SettingsView.swift`
- Modify: `NEKO/NEKO/Services/KeychainService.swift`

- [ ] **Step 1: Update KeychainService keys**

In `NEKO/NEKO/Services/KeychainService.swift`, replace the `Key` enum (lines 7-11):

Old:
```swift
    enum Key: String {
        case deepLApiKey = "deepl-api-key"
        case googleVisionApiKey = "google-vision-api-key"
        case stabilityApiKey = "stability-api-key"
    }
```

New:
```swift
    enum Key: String {
        case serverURL = "server-url"
        case serverAuthToken = "server-auth-token"
    }
```

- [ ] **Step 2: Replace SettingsView**

Replace the entire content of `NEKO/NEKO/Views/SettingsView.swift` with:

```swift
import SwiftUI

struct SettingsView: View {
    @State private var serverURL: String = ""
    @State private var authToken: String = ""
    @State private var saved = false

    private let keychain = KeychainService()

    var body: some View {
        TabView {
            serverTab
                .tabItem { Label("Server", systemImage: "network") }
        }
        .frame(width: 450, height: 250)
        .onAppear { loadSettings() }
    }

    private var serverTab: some View {
        Form {
            TextField("Server URL", text: $serverURL)
                .textFieldStyle(.roundedBorder)
            Text("Default: http://localhost:8080")
                .font(.caption)
                .foregroundStyle(.secondary)

            SecureField("Auth Token (optional)", text: $authToken)

            HStack {
                Spacer()
                if saved {
                    Text("Saved!")
                        .foregroundStyle(.green)
                        .font(.caption)
                }
                Button("Save") { saveSettings() }
                    .buttonStyle(.borderedProminent)
            }
        }
        .padding()
    }

    private func loadSettings() {
        serverURL = keychain.load(key: .serverURL) ?? "http://localhost:8080"
        authToken = keychain.load(key: .serverAuthToken) ?? ""
    }

    private func saveSettings() {
        try? keychain.save(key: .serverURL, value: serverURL)
        try? keychain.save(key: .serverAuthToken, value: authToken)
        saved = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { saved = false }
    }
}
```

- [ ] **Step 3: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO/Views/SettingsView.swift NEKO/NEKO/Services/KeychainService.swift
git commit -m "refactor: replace API key settings with server URL and auth token"
```

---

### Task 14: Remove TranslationPipeline Dependency

Remove the Xcode project reference to the TranslationPipeline package. The package directory is already gone from disk.

**Files:**
- Modify: `NEKO/NEKO.xcodeproj/project.pbxproj`

- [ ] **Step 1: Remove TranslationPipeline references from Xcode project**

There are six references to remove from `project.pbxproj`. The exact object IDs are:

1. Line with `F209819A2F9C2D16008D2C02 /* TranslationPipeline in Frameworks */` in PBXBuildFile section
2. Line with `F209819A2F9C2D16008D2C02 /* TranslationPipeline in Frameworks */` in PBXFrameworksBuildPhase files list
3. Line with `F20981992F9C2D16008D2C02 /* TranslationPipeline */` in PBXNativeTarget packageProductDependencies
4. The entire `XCLocalSwiftPackageReference` section entry for `F20981982F9C2D16008D2C02`
5. The entire `XCSwiftPackageProductDependency` section entry for `F20981992F9C2D16008D2C02`

Remove each line/block. Be careful to keep the section markers (`/* Begin ... */` and `/* End ... */`) intact.

- [ ] **Step 2: Add new Client files to Xcode project**

Open the project in Xcode (or use `xcodebuild`) to ensure the four new `Client/` files are included in the target. If using command line, the simplest approach is to open Xcode, drag the `Client` folder into the NEKO target, and save.

Alternatively, add them via `PBXFileReference`, `PBXGroup`, and `PBXBuildFile` entries in `project.pbxproj`. Since the exact UUIDs need to be unique, this is easier done in Xcode's UI.

- [ ] **Step 3: Build the project**

```bash
cd /Users/thompson/Desktop/game/NEKO && xcodebuild -scheme NEKO -destination 'platform=macOS' build 2>&1 | tail -20
```

Expected: BUILD SUCCEEDED. If there are compile errors, fix them before proceeding.

- [ ] **Step 4: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO.xcodeproj/project.pbxproj
git commit -m "chore: remove TranslationPipeline dependency, add Client files to Xcode project"
```

---

### Task 15: Delete TranslationPipeline Package

Clean up any remaining TranslationPipeline artifacts. The package source directory is already gone, but there may be build artifacts.

**Files:**
- Delete: Any remaining `Packages/TranslationPipeline/` artifacts

- [ ] **Step 1: Check for remaining artifacts**

```bash
find /Users/thompson/Desktop/game -path "*/TranslationPipeline*" -not -path "*/.git/*" 2>/dev/null
```

- [ ] **Step 2: Remove any found artifacts**

If any files are found (build caches, etc.), remove them:

```bash
rm -rf /path/to/found/artifacts
```

- [ ] **Step 3: Verify git status is clean**

```bash
cd /Users/thompson/Desktop/game && git status
```

- [ ] **Step 4: Commit if there were deletions**

```bash
cd /Users/thompson/Desktop/game
git add -A
git commit -m "chore: remove TranslationPipeline build artifacts"
```

---

### Task 16: Build and Smoke Test

Verify the entire app compiles and the basic flow works with the running neko-server.

**Files:** None (verification only)

- [ ] **Step 1: Clean build**

```bash
cd /Users/thompson/Desktop/game/NEKO && xcodebuild -scheme NEKO -destination 'platform=macOS' clean build 2>&1 | tail -20
```

Expected: BUILD SUCCEEDED

- [ ] **Step 2: Start neko-server**

```bash
cd /Users/thompson/Desktop/game/neko-server && python -m neko.main &
```

- [ ] **Step 3: Verify server health**

```bash
curl http://localhost:8080/health
```

Expected: `{"status":"ok","version":"0.1.0"}`

- [ ] **Step 4: Run the app and test**

Launch the app in Xcode. Verify:
1. Server connection indicator shows green in DetectionTuningPanel
2. Can import an image (file picker or drag-drop)
3. Image uploads to server (check server logs)
4. Click Detect — should see loading indicator if model not loaded, then regions appear
5. Click through OCR, Translate, Inpaint, Render steps
6. Export works from final image

- [ ] **Step 5: Test error cases**

1. Stop the server — verify disconnected state shown, buttons disabled
2. Restart server — verify reconnection via EventStream
3. Try running OCR before Detect — verify 409 error message shown

- [ ] **Step 6: Commit any fixes**

If smoke testing revealed issues, fix and commit:

```bash
cd /Users/thompson/Desktop/game
git add -A
git commit -m "fix: address issues found during smoke testing"
```
