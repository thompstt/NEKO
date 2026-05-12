# Detection Tuning Panel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the RegionInspector right panel with a Detection Tuning Panel, move region detail to a floating popover, and move page summary to a compact badge overlay.

**Architecture:** The detection pipeline stores raw unfiltered blocks with blockType and confidence metadata. The view model applies live client-side filters (block type, confidence, min size, merge distance) to produce the displayed regions. The tuning panel controls these filters and API-level settings (model, layout mode). The region inspector becomes a popover anchored to clicked regions on the canvas.

**Tech Stack:** SwiftUI (macOS 14+), TranslationPipeline Swift Package, Google Cloud Vision API

**Spec:** `docs/superpowers/specs/2026-05-06-detection-tuning-panel-design.md`

---

## File Structure

**New files:**
| File | Responsibility |
|------|---------------|
| `NEKO/NEKO/Views/DetectionTuningPanel.swift` | Right-side panel with API settings and live filter controls |
| `NEKO/NEKO/Views/RegionPopoverView.swift` | Floating region inspector shown on region click |
| `NEKO/NEKO/Views/PageSummaryBadge.swift` | Compact stats overlay at bottom-left of canvas |

**Modified files:**
| File | Change |
|------|--------|
| `Packages/TranslationPipeline/Sources/TranslationPipeline/Models/TextRegion.swift` | Add `BlockType` enum, optional `blockType` and `confidence` fields |
| `Packages/TranslationPipeline/Sources/TranslationPipeline/Detection/CloudTextDetector.swift` | Parse blockType/confidence, add model/layout params, remove hardcoded filters |
| `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift` | Add filter state, `rawDetectedRegions`, `applyFilters()`, `redetect()` |
| `NEKO/NEKO/Views/CanvasView.swift` | Use filtered regions, add popover and badge overlays, click-to-dismiss |
| `NEKO/NEKO/Views/MainWorkspaceView.swift` | Replace RegionInspector with DetectionTuningPanel, update @AppStorage bindings |
| `NEKO/NEKO/Views/SettingsView.swift` | Remove detection-specific controls (sliders, cloud detection toggle) |
| `Packages/TranslationPipeline/Tests/TranslationPipelineTests/CloudTextDetectorTests.swift` | Update mocks for new response fields |

**Deleted files:**
| File | Reason |
|------|--------|
| `NEKO/NEKO/Views/RegionInspectorView.swift` | Split into RegionPopoverView + PageSummaryBadge |

---

### Task 1: TextRegion Model — Add BlockType and Confidence

**Files:**
- Modify: `Packages/TranslationPipeline/Sources/TranslationPipeline/Models/TextRegion.swift`
- Modify: `Packages/TranslationPipeline/Tests/TranslationPipelineTests/ModelTests.swift`

- [ ] **Step 1: Write failing test for BlockType on TextRegion**

Add to `Packages/TranslationPipeline/Tests/TranslationPipelineTests/ModelTests.swift`:

```swift
@Test("TextRegion carries optional blockType and confidence")
func textRegionBlockMetadata() {
    let region = TextRegion(
        boundingBox: CGRect(x: 0, y: 0, width: 100, height: 50),
        contour: [],
        type: .bubble,
        blockType: .text,
        confidence: 0.95
    )
    #expect(region.blockType == .text)
    #expect(region.confidence == 0.95)

    let plain = TextRegion(
        boundingBox: CGRect(x: 0, y: 0, width: 50, height: 50),
        contour: [],
        type: .bubble
    )
    #expect(plain.blockType == nil)
    #expect(plain.confidence == nil)
}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /Users/thompson/Desktop/game/Packages/TranslationPipeline && swift test --filter ModelTests 2>&1 | tail -10`

Expected: compilation error — `BlockType` not defined, `TextRegion` init doesn't accept `blockType`/`confidence`.

- [ ] **Step 3: Implement BlockType enum and update TextRegion**

Replace the contents of `Packages/TranslationPipeline/Sources/TranslationPipeline/Models/TextRegion.swift`:

```swift
import CoreGraphics

public enum RegionType: Codable, Equatable, Sendable {
    case bubble
    case caption
    case sfx
}

public enum BlockType: String, Codable, Equatable, Sendable {
    case text = "TEXT"
    case picture = "PICTURE"
    case ruler = "RULER"
    case barcode = "BARCODE"
    case unknown = "UNKNOWN"
}

public struct TextRegion: Codable, Equatable, Sendable {
    public let boundingBox: CGRect
    public let contour: [CGPoint]
    public let type: RegionType
    public let blockType: BlockType?
    public let confidence: Float?

    public init(boundingBox: CGRect, contour: [CGPoint], type: RegionType, blockType: BlockType? = nil, confidence: Float? = nil) {
        self.boundingBox = boundingBox
        self.contour = contour
        self.type = type
        self.blockType = blockType
        self.confidence = confidence
    }
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /Users/thompson/Desktop/game/Packages/TranslationPipeline && swift test 2>&1 | tail -10`

Expected: all tests pass. Existing code that creates `TextRegion` without `blockType`/`confidence` still compiles due to default `nil` values.

- [ ] **Step 5: Commit**

```bash
git -C /Users/thompson/Desktop/game add Packages/TranslationPipeline/Sources/TranslationPipeline/Models/TextRegion.swift \
  Packages/TranslationPipeline/Tests/TranslationPipelineTests/ModelTests.swift
git -C /Users/thompson/Desktop/game commit -m "feat: add BlockType enum and confidence to TextRegion"
```

---

### Task 2: CloudTextDetector — Parse Block Metadata and Parameterize

**Files:**
- Modify: `Packages/TranslationPipeline/Sources/TranslationPipeline/Detection/CloudTextDetector.swift`
- Modify: `Packages/TranslationPipeline/Tests/TranslationPipelineTests/CloudTextDetectorTests.swift`

- [ ] **Step 1: Update test to verify blockType and confidence parsing**

Replace `parsesRegionsFromResponse` test in `CloudTextDetectorTests.swift` with:

```swift
@Test("Parses block type and confidence from fullTextAnnotation")
func parsesBlockMetadata() async throws {
    let mockClient = MockNetworkClient()
    mockClient.responseData = """
    {
        "responses": [{
            "textAnnotations": [
                {"description": "テスト", "boundingPoly": {"vertices": [{"x":0,"y":0},{"x":100,"y":0},{"x":100,"y":50},{"x":0,"y":50}]}}
            ],
            "fullTextAnnotation": {
                "pages": [{
                    "blocks": [
                        {
                            "boundingBox": {"vertices": [{"x":10,"y":10},{"x":90,"y":10},{"x":90,"y":30},{"x":10,"y":30}]},
                            "blockType": "TEXT",
                            "confidence": 0.95,
                            "paragraphs": [{
                                "boundingBox": {"vertices": [{"x":10,"y":10},{"x":90,"y":10},{"x":90,"y":30},{"x":10,"y":30}]},
                                "words": [{"boundingBox": {"vertices": [{"x":10,"y":10},{"x":90,"y":10},{"x":90,"y":30},{"x":10,"y":30}]}, "symbols": [{"text":"テ"},{"text":"ス"},{"text":"ト"}]}]
                            }]
                        },
                        {
                            "boundingBox": {"vertices": [{"x":10,"y":40},{"x":90,"y":40},{"x":90,"y":50},{"x":10,"y":50}]},
                            "blockType": "PICTURE",
                            "confidence": 0.3,
                            "paragraphs": []
                        }
                    ]
                }]
            }
        }]
    }
    """.data(using: .utf8)!

    let detector = CloudTextDetector(apiKey: "test-key", networkClient: mockClient)
    let regions = try await detector.detect(in: makeTestImage())

    #expect(regions.count == 2)
    #expect(regions[0].blockType == .text)
    #expect(regions[0].confidence == 0.95)
    #expect(regions[1].blockType == .picture)
    #expect(regions[1].confidence == 0.3)
}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd /Users/thompson/Desktop/game/Packages/TranslationPipeline && swift test --filter CloudTextDetectorTests 2>&1 | tail -15`

Expected: FAIL — regions don't carry blockType or confidence yet.

- [ ] **Step 3: Update CloudTextDetector to parse block metadata, accept model/layout params, remove hardcoded filter**

Replace `CloudTextDetector.swift` with:

```swift
import Foundation
import CoreGraphics
import ImageIO

public final class CloudTextDetector: TextDetector, @unchecked Sendable {
    private let apiKey: String
    private let model: String
    private let useLegacyLayout: Bool
    private let networkClient: any NetworkClient
    private var _cachedAnnotations: [VisionAnnotation]?
    private var _cachedBlockText: [(CGRect, String)] = []

    public var cachedAnnotations: [VisionAnnotation]? { _cachedAnnotations }
    public var cachedBlockText: [(CGRect, String)] { _cachedBlockText }

    public init(
        apiKey: String,
        model: String = "builtin/stable",
        useLegacyLayout: Bool = false,
        networkClient: any NetworkClient = URLSession.shared
    ) {
        self.apiKey = apiKey
        self.model = model
        self.useLegacyLayout = useLegacyLayout
        self.networkClient = networkClient
    }

    public func detect(in image: CGImage) async throws -> [TextRegion] {
        let base64Image = encodeImageToBase64(image)

        var request = URLRequest(url: URL(string: "https://vision.googleapis.com/v1/images:annotate?key=\(apiKey)")!)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")

        var imageContext: [String: Any] = ["languageHints": ["ja"]]
        if useLegacyLayout {
            imageContext["textDetectionParams"] = ["advancedOcrOptions": ["legacyLayout"]]
        }

        let body: [String: Any] = [
            "requests": [[
                "image": ["content": base64Image],
                "features": [["type": "DOCUMENT_TEXT_DETECTION", "model": model]],
                "imageContext": imageContext
            ]]
        ]
        request.httpBody = try JSONSerialization.data(withJSONObject: body)

        let (data, urlResponse) = try await networkClient.data(for: request)

        if let httpResponse = urlResponse as? HTTPURLResponse, httpResponse.statusCode != 200 {
            if let errorResponse = try? JSONDecoder().decode(VisionErrorResponse.self, from: data) {
                throw VisionAPIError.apiError(errorResponse.error.message)
            }
            throw VisionAPIError.httpError(httpResponse.statusCode)
        }

        let response = try JSONDecoder().decode(VisionResponse.self, from: data)

        _cachedAnnotations = response.responses.first?.textAnnotations

        guard let fullText = response.responses.first?.fullTextAnnotation,
              let page = fullText.pages.first else {
            _cachedBlockText = []
            return []
        }

        var regions: [TextRegion] = []
        var blockText: [(CGRect, String)] = []

        for block in page.blocks {
            let vertices = block.boundingBox.vertices
            let xs = vertices.map(\.x)
            let ys = vertices.map(\.y)
            let minX = xs.min() ?? 0
            let minY = ys.min() ?? 0
            let maxX = xs.max() ?? 0
            let maxY = ys.max() ?? 0

            let boundingBox = CGRect(x: minX, y: minY, width: maxX - minX, height: maxY - minY)

            let text = block.paragraphs.flatMap { paragraph in
                paragraph.words.map { word in
                    word.symbols.map(\.text).joined()
                }
            }.joined()

            let parsedBlockType = BlockType(rawValue: block.blockType ?? "UNKNOWN") ?? .unknown

            blockText.append((boundingBox, text))

            regions.append(TextRegion(
                boundingBox: boundingBox,
                contour: vertices.map { CGPoint(x: $0.x, y: $0.y) },
                type: .bubble,
                blockType: parsedBlockType,
                confidence: block.confidence
            ))
        }

        _cachedBlockText = blockText
        return regions
    }

    private func encodeImageToBase64(_ image: CGImage) -> String {
        let width = image.width
        let height = image.height
        let colorSpace = CGColorSpaceCreateDeviceRGB()
        let bitmapInfo = CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue)
        guard let context = CGContext(data: nil, width: width, height: height,
                                       bitsPerComponent: 8, bytesPerRow: width * 4,
                                       space: colorSpace, bitmapInfo: bitmapInfo.rawValue) else {
            return ""
        }
        context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
        guard let data = context.makeImage().flatMap({
            let mutableData = NSMutableData()
            guard let dest = CGImageDestinationCreateWithData(mutableData, "public.png" as CFString, 1, nil) else { return nil as Data? }
            CGImageDestinationAddImage(dest, $0, nil)
            CGImageDestinationFinalize(dest)
            return mutableData as Data
        }) else { return "" }
        return data.base64EncodedString()
    }
}

public struct VisionAnnotation: Decodable, Sendable {
    public let description: String
    public let boundingPoly: BoundingPoly

    public struct BoundingPoly: Decodable, Sendable {
        public let vertices: [Vertex]
    }

    public struct Vertex: Decodable, Sendable {
        public let x: Int
        public let y: Int

        public init(from decoder: Decoder) throws {
            let container = try decoder.container(keyedBy: CodingKeys.self)
            self.x = try container.decodeIfPresent(Int.self, forKey: .x) ?? 0
            self.y = try container.decodeIfPresent(Int.self, forKey: .y) ?? 0
        }

        enum CodingKeys: String, CodingKey { case x, y }
    }
}

public enum VisionAPIError: Error, LocalizedError {
    case apiError(String)
    case httpError(Int)

    public var errorDescription: String? {
        switch self {
        case .apiError(let message): return "Vision API: \(message)"
        case .httpError(let code): return "Vision API returned HTTP \(code)"
        }
    }
}

private struct VisionErrorResponse: Decodable {
    let error: ErrorDetail

    struct ErrorDetail: Decodable {
        let code: Int
        let message: String
    }
}

private struct VisionResponse: Decodable {
    let responses: [AnnotateImageResponse]

    struct AnnotateImageResponse: Decodable {
        let textAnnotations: [VisionAnnotation]?
        let fullTextAnnotation: FullTextAnnotation?
    }
}

private struct FullTextAnnotation: Decodable {
    let pages: [Page]

    struct Page: Decodable {
        let blocks: [Block]
    }

    struct Block: Decodable {
        let boundingBox: VisionAnnotation.BoundingPoly
        let paragraphs: [Paragraph]
        let blockType: String?
        let confidence: Float?
    }

    struct Paragraph: Decodable {
        let boundingBox: VisionAnnotation.BoundingPoly
        let words: [Word]
    }

    struct Word: Decodable {
        let boundingBox: VisionAnnotation.BoundingPoly
        let symbols: [Symbol]
    }

    struct Symbol: Decodable {
        let text: String
    }
}
```

- [ ] **Step 4: Update remaining detector tests**

Update the `cachesBlockText` test to include `blockType` and `confidence` in mock JSON, and the `noTextDetected` test stays as-is. Also update the recognizer test mock data to include `blockType` and `confidence` fields in the block JSON.

- [ ] **Step 5: Run all tests**

Run: `cd /Users/thompson/Desktop/game/Packages/TranslationPipeline && swift test 2>&1 | tail -10`

Expected: all 36 tests pass.

- [ ] **Step 6: Commit**

```bash
git -C /Users/thompson/Desktop/game add Packages/TranslationPipeline/Sources/TranslationPipeline/Detection/CloudTextDetector.swift \
  Packages/TranslationPipeline/Tests/TranslationPipelineTests/CloudTextDetectorTests.swift
git -C /Users/thompson/Desktop/game commit -m "feat: parse blockType and confidence from Vision API, parameterize model and layout"
```

---

### Task 3: WorkspaceViewModel — Filter State and Logic

**Files:**
- Modify: `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift`

- [ ] **Step 1: Add rawDetectedRegions to MangaPage and filter state to ViewModel**

In `WorkspaceViewModel.swift`, add `rawDetectedRegions` to `MangaPage`:

```swift
struct MangaPage: Identifiable {
    let id = UUID()
    let image: CGImage
    var status: PageStatus = .pending
    var rawDetectedRegions: [TextRegion] = []
    var regions: [TextRegion] = []
    var recognizedTexts: [RecognizedText] = []
    var translatedTexts: [TranslatedText] = []
    var cleanedImage: CGImage?
    var finalImage: CGImage?
}
```

Add filter properties and methods to `WorkspaceViewModel`:

```swift
@Observable
final class WorkspaceViewModel {
    var pages: [MangaPage] = []
    var selectedPageIndex: Int?
    var selectedRegionIndex: Int?
    var currentStep: PipelineStep = .detect
    var isProcessing = false
    var errorMessage: String?

    var filterBlockTypes: Set<BlockType> = [.text]
    var filterMinConfidence: Float = 0.0
    var filterMinSize: Double = 0.02
    var filterMergeDistance: Double = 15

    private var pipeline: MangaTranslationPipeline?

    // ... existing computed properties ...

    var rawRegionCount: Int {
        selectedPage?.rawDetectedRegions.count ?? 0
    }

    var filteredRegionCount: Int {
        selectedPage?.regions.count ?? 0
    }

    func applyFilters() {
        guard let pageIndex = selectedPageIndex,
              pages.indices.contains(pageIndex) else { return }

        let raw = pages[pageIndex].rawDetectedRegions
        let imageHeight = CGFloat(pages[pageIndex].image.height)

        var filtered = raw

        filtered = filtered.filter { region in
            guard let bt = region.blockType else { return true }
            return filterBlockTypes.contains(bt)
        }

        filtered = filtered.filter { region in
            guard let conf = region.confidence else { return true }
            return conf >= filterMinConfidence
        }

        let minDimension = imageHeight * CGFloat(filterMinSize)
        filtered = filtered.filter {
            $0.boundingBox.height >= minDimension || $0.boundingBox.width >= minDimension
        }

        filtered = LocalTextDetector.mergeNearbyRegions(filtered, threshold: CGFloat(filterMergeDistance))

        pages[pageIndex].regions = filtered
    }

    // ... rest of existing code ...
}
```

- [ ] **Step 2: Update runStep(.detect) to store raw regions**

In the `runStep` method, update the `.detect` case:

```swift
case .detect:
    let regions = try await pipeline.configuration.detector.detect(in: pages[pageIndex].image)
    pages[pageIndex].rawDetectedRegions = regions
    applyFilters()
```

- [ ] **Step 3: Add redetect method**

```swift
func redetect() async {
    await runStep(.detect)
}
```

- [ ] **Step 4: Build to verify compilation**

Run: `cd /Users/thompson/Desktop/game && xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO build 2>&1 | tail -5`

Expected: BUILD SUCCEEDED.

- [ ] **Step 5: Commit**

```bash
git -C /Users/thompson/Desktop/game add NEKO/NEKO/ViewModels/WorkspaceViewModel.swift
git -C /Users/thompson/Desktop/game commit -m "feat: add detection filter state and applyFilters logic to WorkspaceViewModel"
```

---

### Task 4: DetectionTuningPanel View

**Files:**
- Create: `NEKO/NEKO/Views/DetectionTuningPanel.swift`

- [ ] **Step 1: Create DetectionTuningPanel.swift**

```swift
import SwiftUI
import TranslationPipeline

struct DetectionTuningPanel: View {
    @Bindable var viewModel: WorkspaceViewModel
    @AppStorage("useCloudDetection") private var useCloudDetection = false
    @AppStorage("detectionModel") private var detectionModel = "builtin/stable"
    @AppStorage("detectionLegacyLayout") private var useLegacyLayout = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Detection Tuning")
                .font(.headline)
                .padding(12)

            Divider()

            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    modeSection
                    if useCloudDetection {
                        apiSettingsSection
                    }
                    liveFiltersSection
                    statsSection
                }
                .padding(12)
            }
        }
        .background(Color(nsColor: .controlBackgroundColor))
    }

    private var modeSection: some View {
        VStack(alignment: .leading, spacing: 4) {
            Toggle("Cloud Detection (Google Vision)", isOn: $useCloudDetection)
                .font(.subheadline)
            Text(useCloudDetection ? "Using Google Cloud Vision API" : "Using Apple Vision framework")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private var apiSettingsSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("API Settings", systemImage: "cloud")
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            VStack(alignment: .leading, spacing: 4) {
                Text("Model")
                    .font(.caption)
                Picker("Model", selection: $detectionModel) {
                    Text("Stable").tag("builtin/stable")
                    Text("Latest").tag("builtin/latest")
                }
                .pickerStyle(.segmented)
                .labelsHidden()
            }

            VStack(alignment: .leading, spacing: 4) {
                Text("Layout Analysis")
                    .font(.caption)
                Picker("Layout", selection: $useLegacyLayout) {
                    Text("ML").tag(false)
                    Text("Legacy").tag(true)
                }
                .pickerStyle(.segmented)
                .labelsHidden()
            }

            Button {
                Task { await viewModel.redetect() }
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
                    set: { viewModel.filterMinConfidence = Float($0); viewModel.applyFilters() }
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
                Slider(value: Binding(
                    get: { viewModel.filterMinSize },
                    set: { viewModel.filterMinSize = $0; viewModel.applyFilters() }
                ), in: 0...0.1, step: 0.005)
            }

            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    Text("Merge Distance")
                        .font(.caption)
                    Spacer()
                    Text("\(Int(viewModel.filterMergeDistance))px")
                        .font(.caption.monospaced())
                        .foregroundStyle(.secondary)
                }
                Slider(value: Binding(
                    get: { viewModel.filterMergeDistance },
                    set: { viewModel.filterMergeDistance = $0; viewModel.applyFilters() }
                ), in: 0...50, step: 1)
            }
        }
    }

    private var statsSection: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("Detection Stats", systemImage: "chart.bar")
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            LabeledContent("Raw blocks") {
                Text("\(viewModel.rawRegionCount)")
                    .font(.caption.monospaced())
            }
            .font(.caption)

            LabeledContent("After filters") {
                Text("\(viewModel.filteredRegionCount)")
                    .font(.caption.monospaced())
                    .foregroundStyle(.green)
            }
            .font(.caption)

            LabeledContent("Filtered out") {
                Text("\(viewModel.rawRegionCount - viewModel.filteredRegionCount)")
                    .font(.caption.monospaced())
                    .foregroundStyle(.red)
            }
            .font(.caption)
        }
    }

    private func blockTypeToggle(_ label: String, type: BlockType) -> some View {
        Toggle(label, isOn: Binding(
            get: { viewModel.filterBlockTypes.contains(type) },
            set: { enabled in
                if enabled {
                    viewModel.filterBlockTypes.insert(type)
                } else {
                    viewModel.filterBlockTypes.remove(type)
                }
                viewModel.applyFilters()
            }
        ))
        .font(.caption)
        .toggleStyle(.checkbox)
    }
}
```

- [ ] **Step 2: Build to verify compilation**

Run: `cd /Users/thompson/Desktop/game && xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO build 2>&1 | tail -5`

Expected: BUILD SUCCEEDED.

- [ ] **Step 3: Commit**

```bash
git -C /Users/thompson/Desktop/game add NEKO/NEKO/Views/DetectionTuningPanel.swift
git -C /Users/thompson/Desktop/game commit -m "feat: add DetectionTuningPanel view with API settings and live filters"
```

---

### Task 5: PageSummaryBadge View

**Files:**
- Create: `NEKO/NEKO/Views/PageSummaryBadge.swift`

- [ ] **Step 1: Create PageSummaryBadge.swift**

```swift
import SwiftUI

struct PageSummaryBadge: View {
    let regionCount: Int
    let ocrCount: Int
    let translatedCount: Int

    var body: some View {
        HStack(spacing: 12) {
            statItem(value: regionCount, label: "regions", color: .blue)
            statItem(value: ocrCount, label: "OCR", color: .green)
            statItem(value: translatedCount, label: "translated", color: .purple)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
        .background(.ultraThinMaterial)
        .clipShape(RoundedRectangle(cornerRadius: 8))
    }

    private func statItem(value: Int, label: String, color: Color) -> some View {
        HStack(spacing: 4) {
            Text("\(value)")
                .font(.caption.bold().monospaced())
                .foregroundStyle(color)
            Text(label)
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }
}
```

- [ ] **Step 2: Commit**

```bash
git -C /Users/thompson/Desktop/game add NEKO/NEKO/Views/PageSummaryBadge.swift
git -C /Users/thompson/Desktop/game commit -m "feat: add PageSummaryBadge compact stats overlay"
```

---

### Task 6: RegionPopoverView

**Files:**
- Create: `NEKO/NEKO/Views/RegionPopoverView.swift`

- [ ] **Step 1: Create RegionPopoverView.swift**

Extract the selected-region content from the old `RegionInspectorView` into a popover:

```swift
import SwiftUI
import TranslationPipeline

struct RegionPopoverView: View {
    @Bindable var viewModel: WorkspaceViewModel
    let regionIndex: Int

    private var page: MangaPage? { viewModel.selectedPage }
    private var region: TextRegion? {
        guard let page = page, page.regions.indices.contains(regionIndex) else { return nil }
        return page.regions[regionIndex]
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
                    }
                }
                .padding(10)
            }
        }
        .frame(width: 240, maxHeight: 300)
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

    private func regionHeader(_ region: TextRegion) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(region.type.label)
                .font(.caption.bold())
                .foregroundStyle(.secondary)
            HStack {
                Text("\(Int(region.boundingBox.width))×\(Int(region.boundingBox.height))")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                if let conf = region.confidence {
                    Spacer()
                    Text(String(format: "%.0f%%", conf * 100))
                        .font(.caption.bold())
                        .foregroundStyle(conf > 0.8 ? .green : .orange)
                }
            }
        }
    }

    private func japaneseSection(_ recognized: RecognizedText) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("Japanese", systemImage: "character.ja")
                .font(.caption.bold())
                .foregroundStyle(.secondary)
            Text(recognized.japaneseText)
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
                    get: { viewModel.pages[pageIndex].translatedTexts[textIndex].englishText },
                    set: { newValue in
                        let original = viewModel.pages[pageIndex].translatedTexts[textIndex].original
                        viewModel.pages[pageIndex].translatedTexts[textIndex] = TranslatedText(
                            original: original,
                            englishText: newValue
                        )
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

extension RegionType {
    var label: String {
        switch self {
        case .bubble: return "Bubble"
        case .caption: return "Caption"
        case .sfx: return "SFX"
        }
    }
}
```

- [ ] **Step 2: Commit**

```bash
git -C /Users/thompson/Desktop/game add NEKO/NEKO/Views/RegionPopoverView.swift
git -C /Users/thompson/Desktop/game commit -m "feat: add RegionPopoverView floating region inspector"
```

---

### Task 7: MainWorkspaceView + CanvasView — Wire Everything Together

**Files:**
- Modify: `NEKO/NEKO/Views/MainWorkspaceView.swift`
- Modify: `NEKO/NEKO/Views/CanvasView.swift`
- Delete: `NEKO/NEKO/Views/RegionInspectorView.swift`

- [ ] **Step 1: Update CanvasView to show popover and badge**

Replace `NEKO/NEKO/Views/CanvasView.swift`:

```swift
import SwiftUI
import TranslationPipeline

struct CanvasView: View {
    @Bindable var viewModel: WorkspaceViewModel
    @State private var zoomScale: CGFloat = 1.0
    @State private var offset: CGSize = .zero

    var body: some View {
        GeometryReader { geometry in
            ZStack {
                Color(nsColor: .controlBackgroundColor)
                    .onTapGesture {
                        viewModel.selectedRegionIndex = nil
                    }

                if let page = viewModel.selectedPage {
                    let displayImage = page.finalImage ?? page.cleanedImage ?? page.image

                    ZStack {
                        Image(decorative: displayImage, scale: 1.0)
                            .resizable()
                            .aspectRatio(contentMode: .fit)

                        GeometryReader { imageGeometry in
                            let imageSize = CGSize(
                                width: CGFloat(page.image.width),
                                height: CGFloat(page.image.height)
                            )
                            let displaySize = aspectFitSize(imageSize, in: imageGeometry.size)
                            let scaleX = displaySize.width / imageSize.width
                            let scaleY = displaySize.height / imageSize.height
                            let offsetX = (imageGeometry.size.width - displaySize.width) / 2
                            let offsetY = (imageGeometry.size.height - displaySize.height) / 2

                            ForEach(Array(page.regions.enumerated()), id: \.offset) { index, region in
                                let rect = CGRect(
                                    x: region.boundingBox.origin.x * scaleX + offsetX,
                                    y: region.boundingBox.origin.y * scaleY + offsetY,
                                    width: region.boundingBox.width * scaleX,
                                    height: region.boundingBox.height * scaleY
                                )

                                Rectangle()
                                    .stroke(
                                        regionColor(region.type, isSelected: viewModel.selectedRegionIndex == index),
                                        style: region.type == .sfx
                                            ? StrokeStyle(lineWidth: 2, dash: [5, 3])
                                            : StrokeStyle(lineWidth: 2)
                                    )
                                    .fill(regionColor(region.type, isSelected: viewModel.selectedRegionIndex == index).opacity(0.1))
                                    .frame(width: rect.width, height: rect.height)
                                    .position(x: rect.midX, y: rect.midY)
                                    .onTapGesture {
                                        viewModel.selectedRegionIndex = index
                                    }
                            }

                            if let selectedIndex = viewModel.selectedRegionIndex,
                               page.regions.indices.contains(selectedIndex) {
                                let region = page.regions[selectedIndex]
                                let rect = CGRect(
                                    x: region.boundingBox.origin.x * scaleX + offsetX,
                                    y: region.boundingBox.origin.y * scaleY + offsetY,
                                    width: region.boundingBox.width * scaleX,
                                    height: region.boundingBox.height * scaleY
                                )

                                RegionPopoverView(viewModel: viewModel, regionIndex: selectedIndex)
                                    .position(
                                        x: min(rect.maxX + 130, imageGeometry.size.width - 130),
                                        y: max(rect.midY, 160)
                                    )
                            }
                        }
                    }
                    .scaleEffect(zoomScale)
                    .offset(offset)
                    .gesture(
                        MagnifyGesture()
                            .onChanged { value in
                                zoomScale = max(0.5, min(5.0, value.magnification))
                            }
                    )
                    .simultaneousGesture(
                        DragGesture()
                            .onChanged { value in
                                offset = value.translation
                            }
                    )

                    VStack {
                        Spacer()
                        HStack {
                            PageSummaryBadge(
                                regionCount: page.regions.count,
                                ocrCount: page.recognizedTexts.filter { !$0.japaneseText.isEmpty }.count,
                                translatedCount: page.translatedTexts.count
                            )
                            Spacer()
                        }
                        .padding(12)
                    }
                } else {
                    Text("Select a page to begin")
                        .foregroundStyle(.secondary)
                }
            }
        }
    }

    private func regionColor(_ type: RegionType, isSelected: Bool) -> Color {
        if isSelected { return .yellow }
        switch type {
        case .bubble, .caption: return .blue
        case .sfx: return .orange
        }
    }

    private func aspectFitSize(_ imageSize: CGSize, in containerSize: CGSize) -> CGSize {
        let widthRatio = containerSize.width / imageSize.width
        let heightRatio = containerSize.height / imageSize.height
        let scale = min(widthRatio, heightRatio)
        return CGSize(width: imageSize.width * scale, height: imageSize.height * scale)
    }
}
```

- [ ] **Step 2: Update MainWorkspaceView — replace RegionInspector with DetectionTuningPanel**

Replace `NEKO/NEKO/Views/MainWorkspaceView.swift`:

```swift
import SwiftUI
import TranslationPipeline

struct MainWorkspaceView: View {
    @State var viewModel = WorkspaceViewModel()
    @AppStorage("useCloudDetection") private var useCloudDetection = false
    @AppStorage("useCloudOCR") private var useCloudOCR = false
    @AppStorage("useCloudInpainting") private var useCloudInpainting = false
    @AppStorage("detectionModel") private var detectionModel = "builtin/stable"
    @AppStorage("detectionLegacyLayout") private var useLegacyLayout = false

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
                        .frame(width: 260)
                }
            }
        }
        .frame(minWidth: 800, minHeight: 600)
        .onAppear {
            configurePipeline()
        }
        .onChange(of: useCloudDetection) { _, _ in configurePipeline() }
        .onChange(of: useCloudOCR) { _, _ in configurePipeline() }
        .onChange(of: useCloudInpainting) { _, _ in configurePipeline() }
        .onChange(of: detectionModel) { _, _ in configurePipeline() }
        .onChange(of: useLegacyLayout) { _, _ in configurePipeline() }
    }

    private func configurePipeline() {
        let keychain = KeychainService()
        let deepLKey = keychain.load(key: .deepLApiKey) ?? ""
        let visionKey = keychain.load(key: .googleVisionApiKey) ?? ""
        let stabilityKey = keychain.load(key: .stabilityApiKey) ?? ""

        let detector: any TextDetector
        let recognizer: any TextRecognizer

        if useCloudDetection {
            let cloudDetector = CloudTextDetector(
                apiKey: visionKey,
                model: detectionModel,
                useLegacyLayout: useLegacyLayout
            )
            detector = cloudDetector
            if useCloudOCR {
                recognizer = CloudTextRecognizer(detector: cloudDetector)
            } else {
                recognizer = LocalTextRecognizer()
            }
        } else {
            detector = LocalTextDetector()
            if useCloudOCR {
                let cloudDetector = CloudTextDetector(apiKey: visionKey)
                recognizer = CloudTextRecognizer(detector: cloudDetector)
            } else {
                recognizer = LocalTextRecognizer()
            }
        }

        let config = PipelineConfiguration(
            detector: detector,
            recognizer: recognizer,
            translator: DeepLTranslator(apiKey: deepLKey),
            inpainter: useCloudInpainting ? CloudInpainter(apiKey: stabilityKey) : LocalInpainter(),
            typesetter: BubbleTypesetter()
        )
        viewModel.configure(with: MangaTranslationPipeline(configuration: config))
    }
}
```

- [ ] **Step 3: Delete RegionInspectorView.swift**

```bash
git -C /Users/thompson/Desktop/game rm NEKO/NEKO/Views/RegionInspectorView.swift
```

Note: The `RegionType.label` extension is now in `RegionPopoverView.swift`.

- [ ] **Step 4: Remove RegionInspectorView from Xcode project if needed**

Check if the project references the file and remove it. If using folder references, the delete handles it.

- [ ] **Step 5: Build to verify compilation**

Run: `cd /Users/thompson/Desktop/game && xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO build 2>&1 | tail -10`

Expected: BUILD SUCCEEDED.

- [ ] **Step 6: Commit**

```bash
git -C /Users/thompson/Desktop/game add NEKO/NEKO/Views/CanvasView.swift \
  NEKO/NEKO/Views/MainWorkspaceView.swift
git -C /Users/thompson/Desktop/game commit -m "feat: wire up detection tuning panel, region popover, and page summary badge"
```

---

### Task 8: SettingsView Cleanup

**Files:**
- Modify: `NEKO/NEKO/Views/SettingsView.swift`

- [ ] **Step 1: Remove detection controls from SettingsView**

Remove from SettingsView:
- The `useCloudDetection` state property and its toggle
- The `detectionSensitivitySection` view and its `@AppStorage` properties (`detectionMinTextHeight`, `detectionMergeThreshold`)
- The detection-related `onAppear` loading

Keep:
- Cloud OCR toggle
- Cloud inpainting toggle
- API keys tab

Replace the `processingTab` computed property:

```swift
private var processingTab: some View {
    Form {
        Toggle("Use cloud OCR (Google Vision)", isOn: $useCloudOCR)
            .onChange(of: useCloudOCR) { _, newValue in
                UserDefaults.standard.set(newValue, forKey: "useCloudOCR")
            }
        Text("Local OCR uses manga-ocr server. Cloud OCR uses Google Cloud Vision API.")
            .font(.caption)
            .foregroundStyle(.secondary)

        Divider()

        Toggle("Use cloud inpainting (Stability AI)", isOn: $useCloudInpainting)
            .onChange(of: useCloudInpainting) { _, newValue in
                UserDefaults.standard.set(newValue, forKey: "useCloudInpainting")
            }
        Text("Local inpainting fills text regions with the surrounding color. Cloud inpainting uses Stability AI for higher quality results.")
            .font(.caption)
            .foregroundStyle(.secondary)
    }
    .padding()
    .onAppear {
        useCloudOCR = UserDefaults.standard.bool(forKey: "useCloudOCR")
        useCloudInpainting = UserDefaults.standard.bool(forKey: "useCloudInpainting")
    }
}
```

Remove the state properties that are no longer needed: `useCloudDetection`, and the `detectionSensitivitySection` view. Remove the `@AppStorage` properties for `detectionMinTextHeight` and `detectionMergeThreshold`.

- [ ] **Step 2: Build to verify compilation**

Run: `cd /Users/thompson/Desktop/game && xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO build 2>&1 | tail -5`

Expected: BUILD SUCCEEDED.

- [ ] **Step 3: Run full test suite**

Run: `cd /Users/thompson/Desktop/game/Packages/TranslationPipeline && swift test 2>&1 | tail -10`

Expected: all tests pass.

- [ ] **Step 4: Commit**

```bash
git -C /Users/thompson/Desktop/game add NEKO/NEKO/Views/SettingsView.swift
git -C /Users/thompson/Desktop/game commit -m "refactor: remove detection controls from SettingsView, now in DetectionTuningPanel"
```
