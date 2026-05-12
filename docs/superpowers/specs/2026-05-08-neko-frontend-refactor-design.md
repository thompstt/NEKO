# NEKO Frontend Refactor — Server-Backed Client

**Date:** 2026-05-08
**Status:** Approved
**Depends on:** [NEKO Server Refactor](2026-05-08-neko-server-refactor-design.md)

## Overview

Refactor the NEKO Swift frontend from an in-process pipeline app to a thin client that delegates all pipeline work to neko-server via HTTP. The `TranslationPipeline` Swift package is removed entirely. A new `NEKOClient` API client replaces it, communicating with the server's REST + SSE endpoints.

### Design Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| TranslationPipeline package | Remove entirely | All pipeline work moves to server |
| State management | Local cache + server sync | Server authoritative, local cache for fast UI |
| SSE strategy | Persistent EventSource connection | Single connection for all events; scales to parallel model loading |
| Provider config | Frontend preferences → server | Frontend stores user prefs, pushes to server via PUT /config |
| Interactive editing | Client-side, sync on save | Instant feedback for manual regions/text edits, batched to server |
| Primary workflow | Step-by-step with review | User controls each stage, run-all as shortcut |
| Image artifacts | Fetch on demand | Fetch immediately when stage completes, cache in memory |

## Architecture

### Approach: Thin API Client Layer

A focused `NEKOClient` class with typed async methods for each server endpoint, plus an `EventStream` for SSE. The existing `WorkspaceViewModel` stays as the single coordinator, calling `NEKOClient` instead of `TranslationPipeline`.

Alternatives considered:
- **Service-oriented architecture** (PageService, PipelineService, etc.) — too heavy for a single-screen app with one ViewModel
- **Generated OpenAPI client** — doesn't handle SSE, adds code-gen dependency, verbose output

### New Files

```
NEKO/NEKO/Client/
├── NEKOClient.swift          // Typed async methods for all server endpoints
├── ServerModels.swift        // Codable structs mirroring server JSON responses
├── EventStream.swift         // Persistent SSE connection + typed event parsing
└── ServerConnection.swift    // Base URL, auth token, URLSession configuration
```

## Component Design

### ServerConnection

Holds the shared configuration for all network communication:
- Base URL (default: `http://localhost:8080`)
- Optional bearer auth token
- Configured `URLSession` instance

Shared by `NEKOClient` and `EventStream`.

### NEKOClient

Typed async methods mapping 1:1 to server endpoints:

**Page management:**
- `uploadPage(imageData: Data) async throws -> PageUploadResponse`
- `listPages() async throws -> [PageSummary]`
- `deletePage(_ pageId: String) async throws`
- `savePage(_ pageId: String) async throws -> String` (returns path)
- `loadPage(path: String) async throws -> PageUploadResponse`

**Pipeline stages:**
- `runDetection(_ pageId: String, confidence: Double?, minArea: Int?, margin: Int?) async throws -> DetectionResponse`
- `runOCR(_ pageId: String) async throws -> OCRResponse`
- `runTranslation(_ pageId: String) async throws -> TranslationResponse`
- `runInpaint(_ pageId: String) async throws -> InpaintResponse`
- `runRender(_ pageId: String) async throws -> RenderResponse`
- `fetchArtifact(_ pageId: String, stage: String) async throws -> Data`

**Configuration:**
- `health() async throws -> Bool`
- `getProviders() async throws -> [ProviderInfo]`
- `getConfig() async throws -> ServerConfig`
- `updateConfig(activeProviders: [String: String]) async throws`
- `updateRegions(_ pageId: String, regions: [ServerTextRegion]) async throws` (push client-side manual regions to server session)

All pipeline methods handle the 202 pattern: if the response status is 202, they return a response object with `isLoading = true` and the model name. The caller (ViewModel) marks the stage as loading and waits for EventStream notification.

### ServerModels

Codable structs matching the server's JSON response format:

```swift
struct ServerTextRegion: Codable, Hashable {
    let boundingBox: [Double]  // [x0, y0, x1, y1]
    let contourPoints: [[Double]]
    let regionType: String
    let blockType: String
    let confidence: Double
    
    enum CodingKeys: String, CodingKey {
        case boundingBox = "bounding_box"
        case contourPoints = "contour_points"
        case regionType = "region_type"
        case blockType = "block_type"
        case confidence
    }
}

struct ServerRecognizedText: Codable {
    let region: ServerTextRegion
    let text: String
    let confidence: Double
}

struct ServerTranslatedText: Codable {
    let original: ServerRecognizedText
    let translatedText: String
    
    enum CodingKeys: String, CodingKey {
        case original
        case translatedText = "translated_text"
    }
}

struct ServerProviderInfo: Codable {
    let name: String
    let stage: String
    let resourceType: String
    let status: String
    let loadProgress: Double?
    
    enum CodingKeys: String, CodingKey {
        case name, stage, status
        case resourceType = "resource_type"
        case loadProgress = "load_progress"
    }
}

struct DetectionResponse {
    let isLoading: Bool
    let modelName: String?
    let regions: [ServerTextRegion]
}

struct OCRResponse {
    let isLoading: Bool
    let modelName: String?
    let texts: [ServerRecognizedText]
}

struct TranslationResponse {
    let isLoading: Bool
    let modelName: String?
    let translations: [ServerTranslatedText]
}

struct InpaintResponse {
    let isLoading: Bool
    let modelName: String?
    let artifactURL: String?
}

struct RenderResponse {
    let isLoading: Bool
    let modelName: String?
    let artifactURL: String?
}

struct PageUploadResponse: Codable {
    let pageId: String
    let createdAt: String
    
    enum CodingKeys: String, CodingKey {
        case pageId = "page_id"
        case createdAt = "created_at"
    }
}
```

### EventStream

Manages a persistent SSE connection to `GET /events`:

```swift
@Observable
final class EventStream {
    var isConnected = false
    
    enum ServerEvent {
        case modelLoading(stage: String, provider: String)
        case modelLoaded(stage: String, provider: String)
        case stageProgress(stage: String, progress: Float, message: String)
        case stageCompleted(pageId: String, stage: String)
        case keepalive
    }
    
    func connect() -> AsyncStream<ServerEvent>
    func disconnect()
}
```

**Behavior:**
- Opens `URLSession` bytes stream to `/events`
- Parses SSE frames (`data:` lines), decodes JSON, emits typed `ServerEvent` values
- Automatic reconnection with backoff on disconnect
- 30-second server keepalive used as heartbeat for `isConnected`
- Clean teardown on `disconnect()`

## MangaPage Refactor

The `MangaPage` struct gains a server identity and is populated from server responses:

```swift
struct MangaPage: Identifiable {
    let id: UUID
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

**Key changes from current MangaPage:**
- `serverPageId: String` links to server session (set on upload)
- `completedStages` tracks what the server has processed
- `rawDetectedRegions` removed — server returns filtered results directly
- `detectedBubbles: [CGRect]` removed — bubble detection is now just the server's detect stage
- `manualRegions` stays client-side, synced to server before next stage runs
- Types change from TranslationPipeline types to ServerModels types

## WorkspaceViewModel Refactor

### Removed

- `import TranslationPipeline`
- `private var pipeline: MangaTranslationPipeline?`
- `func configure(with:)`
- `callBubbleEndpoint()`, `encodeImageToBase64()`, `detectTextInBubbles()`, `deduplicateRegions()`
- `detectionMode` (server handles detection strategy)
- Bubble server URL constant

### Added

```swift
private let client: NEKOClient
private let eventStream: EventStream
private var eventTask: Task<Void, Never>?

var loadingStages: Set<String> = []
var stageProgress: [String: Float] = [:]
```

### runStep() Pattern

Each stage follows the same pattern:

1. Call `client.runX(pageId)` 
2. If response is 202 loading → add to `loadingStages`, return (EventStream handles retry)
3. If 200 → cache result on MangaPage
4. For image artifacts (inpaint, render) → follow up with `fetchArtifact()` → decode to CGImage

### EventStream Listener

Long-running task started on appear:
- `modelLoaded` → remove from `loadingStages`, auto-retry the pending stage
- `stageProgress` → update `stageProgress[stage]` for progress bars
- Connection state drives UI disabled states

### 202 Retry Flow

```
POST /pages/{id}/detect → 202 (model loading)
  → loadingStages += "detect"
  → UI shows loading indicator on Detect button
  → EventStream receives modelLoaded(stage: "detect")
  → loadingStages -= "detect"  
  → auto-retry: POST /pages/{id}/detect → 200 (regions)
  → cache regions on MangaPage
```

### What Stays

- `importImages()` — loads CGImages, now also uploads to server
- `addManualRegion()`, `deleteSelectedRegion()` — local operations, synced before next stage
- `applyFilters()` — simplified to client-side post-filtering of server results (min confidence, min size). No detection re-run needed for filter changes.
- Canvas state: `canvasMode`, `isSpaceHeld`, `drawingRect`, `showOriginal`
- `runAll()` — iterates steps sequentially, same as today

## View Layer Changes

### MainWorkspaceView

- Remove `import TranslationPipeline`
- Remove `@AppStorage` cloud provider toggles
- Remove `configurePipeline()` and all `onChange` handlers
- Init creates `ServerConnection` → `NEKOClient` + `EventStream` → `WorkspaceViewModel`
- Layout structure unchanged (NavigationSplitView with sidebar + detail)

### PipelineToolbar

- Stage buttons show progress indicator when `loadingStages.contains(stage)`
- Per-stage progress bar from `stageProgress[stage]`
- "Loading model..." state for 202 responses
- Error display unchanged

### DetectionTuningPanel

- Remove cloud detection/OCR/inpainting toggles
- Remove detection mode picker (fullPage/bubblesOnly/fullPageAndBubbles)
- Keep bubble confidence, min area, margin sliders — sent as parameters on the detect call, not global config
- Add "Server" section: connection status, active providers
- Keep client-side filter sliders (min confidence, min size) for instant post-filtering of server results without re-running detection

### SettingsView

- Remove individual API key fields (DeepL, Google Vision, Stability AI)
- Add: server URL field, auth token field (stored in Keychain)
- Provider selection UI: fetch available providers, pick active per stage, apply via PUT /config

### CanvasView — No Changes

All interaction logic unchanged: image display, region overlays, manual drawing, zoom/pan, selection, popovers.

### PageListSidebar — Minor

Upload now triggers both local CGImage load and server upload. Optional upload progress indicator.

## Deletions

| Item | Reason |
|------|--------|
| `Packages/TranslationPipeline/` | Entire Swift package — server handles all pipeline work |
| `WorkspaceViewModel.callBubbleEndpoint()` | Replaced by `NEKOClient.runDetection()` |
| `WorkspaceViewModel.encodeImageToBase64()` | Server accepts multipart upload, not base64 |
| `WorkspaceViewModel.detectTextInBubbles()` | Server's detect stage handles bubble → text detection |
| `WorkspaceViewModel.deduplicateRegions()` | Server handles detection strategy internally |
| `WorkspaceViewModel.configure(with:)` | No local pipeline to configure |
| `MainWorkspaceView.configurePipeline()` | Provider config is server-side |
| `MainWorkspaceView` cloud `@AppStorage` toggles | Server owns provider selection |
| `DetectionTuningPanel` cloud toggle sections | Server owns provider selection |
| `SettingsView` API key fields | API keys are server-side env vars |

## Data Flow

### Page Lifecycle

1. **Import**: User picks files → CGImage loaded → PNG uploaded to `POST /pages` → `MangaPage` created with `serverPageId`
2. **Detect**: `POST /pages/{id}/detect` → regions cached → user reviews on canvas
3. **Edit**: Manual regions drawn/deleted locally (instant)
4. **OCR**: Manual regions synced → `POST /pages/{id}/ocr` → recognized texts cached
5. **Translate**: `POST /pages/{id}/translate` → translations cached → user can edit in popovers
6. **Inpaint**: `POST /pages/{id}/inpaint` → `GET /pages/{id}/artifacts/inpaint` → cleanedImage cached
7. **Render**: `POST /pages/{id}/render` → `GET /pages/{id}/artifacts/render` → finalImage cached
8. **Export**: ExportService works from locally cached CGImages — unchanged

### Error Handling

- Network errors → `errorMessage` shown in toolbar
- 409 (dependency not met) → "Run detection before OCR"
- 501 (stub provider) → "Provider not implemented yet"
- Connection lost → `isConnected = false` → buttons disabled, status shown

## Required Server-Side Addition

The current neko-server API does not have an endpoint for pushing client-side regions to a session. The frontend needs to sync manual regions (drawn by the user) before running OCR or inpaint, since those stages operate on the session's detection results.

**New endpoint needed:** `PUT /pages/{page_id}/regions` — accepts a list of regions and merges them into the session's detection result. Also needs detection parameters (confidence, min_area, margin) as optional body params on `POST /pages/{id}/detect`.

This is a small server-side change (add route in `pages.py`, update session model) that should be included in the implementation plan.

## Testing Strategy

- **NEKOClient**: Mock `URLSession` via protocol, verify request construction and response parsing
- **EventStream**: Feed mock SSE data, verify typed event emission
- **WorkspaceViewModel**: Inject mock NEKOClient, test full step flows including 202 retry
- **Integration**: Launch test server, run full page lifecycle from Swift tests
