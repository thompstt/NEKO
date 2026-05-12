# Manga OCR Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace Google Vision OCR with manga-ocr for improved Japanese manga text recognition accuracy, add Apple Vision framework for local text detection, and provide independent cloud/local toggles.

**Architecture:** A Python FastAPI server wraps the manga-ocr model and serves recognition requests over HTTP. The Swift `LocalTextRecognizer` crops detected text regions, sends them to the server, and collects results. `LocalTextDetector` uses Apple's Vision framework to find text bounding boxes on-device. Independent toggles in the Settings UI let the user mix cloud/local for detection and OCR independently.

**Tech Stack:** Swift (TranslationPipeline package, SwiftUI app), Python (FastAPI, manga-ocr, uvicorn), Apple Vision framework, Apple Testing framework

**Spec:** `docs/superpowers/specs/2026-05-06-manga-ocr-integration-design.md`

---

## File Structure

**New files:**
| File | Responsibility |
|------|---------------|
| `tools/manga-ocr-server/server.py` | FastAPI server wrapping manga-ocr, single POST /ocr endpoint |
| `tools/manga-ocr-server/requirements.txt` | Python dependencies |
| `tools/manga-ocr-server/README.md` | Setup and usage instructions |
| `Packages/TranslationPipeline/Tests/TranslationPipelineTests/LocalTextRecognizerTests.swift` | Tests for manga-ocr HTTP client |
| `Packages/TranslationPipeline/Tests/TranslationPipelineTests/LocalTextDetectorTests.swift` | Tests for Apple Vision detection + region merging |

**Modified files:**
| File | Change |
|------|--------|
| `Packages/TranslationPipeline/Sources/TranslationPipeline/OCR/LocalTextRecognizer.swift` | Replace stub with manga-ocr HTTP client |
| `Packages/TranslationPipeline/Sources/TranslationPipeline/Detection/LocalTextDetector.swift` | Replace stub with Apple Vision implementation |
| `NEKO/NEKO/Views/SettingsView.swift` | Add detection and OCR toggles to Processing tab |
| `NEKO/NEKO/Views/MainWorkspaceView.swift` | Update `configurePipeline()` to read new toggles |
| `Packages/TranslationPipeline/Tests/TranslationPipelineTests/PipelineTests.swift` | Add tests for local component combinations |

---

### Task 1: manga-ocr HTTP Server

**Files:**
- Create: `tools/manga-ocr-server/server.py`
- Create: `tools/manga-ocr-server/requirements.txt`
- Create: `tools/manga-ocr-server/README.md`

- [ ] **Step 1: Create requirements.txt**

```
manga-ocr
fastapi
uvicorn[standard]
```

- [ ] **Step 2: Create server.py**

```python
from fastapi import FastAPI
from pydantic import BaseModel
from manga_ocr import MangaOcr
import base64
from PIL import Image
import io

app = FastAPI()
mocr = MangaOcr()


class OCRRequest(BaseModel):
    image: str


class OCRResponse(BaseModel):
    text: str


@app.post("/ocr", response_model=OCRResponse)
async def ocr(request: OCRRequest):
    img_bytes = base64.b64decode(request.image)
    img = Image.open(io.BytesIO(img_bytes))
    text = mocr(img)
    return OCRResponse(text=text)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8080)
```

- [ ] **Step 3: Create README.md**

```markdown
# manga-ocr Server

Local HTTP server wrapping [manga-ocr](https://github.com/kha-white/manga-ocr) for Japanese manga text recognition.

## Setup

```bash
cd tools/manga-ocr-server
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run

```bash
python server.py
```

Server starts on `http://localhost:8080`.

## Test

```bash
# Base64-encode a manga text crop and POST it:
IMAGE_B64=$(base64 < test_crop.png)
curl -X POST http://localhost:8080/ocr \
  -H "Content-Type: application/json" \
  -d "{\"image\": \"$IMAGE_B64\"}"

# Expected response:
# {"text": "recognized japanese text"}
```
```

- [ ] **Step 4: Commit**

```bash
git add tools/manga-ocr-server/
git commit -m "feat: add manga-ocr FastAPI server"
```

---

### Task 2: LocalTextRecognizer (manga-ocr HTTP Client)

**Files:**
- Test: `Packages/TranslationPipeline/Tests/TranslationPipelineTests/LocalTextRecognizerTests.swift`
- Modify: `Packages/TranslationPipeline/Sources/TranslationPipeline/OCR/LocalTextRecognizer.swift`

**Context:** The existing `LocalTextRecognizer` is a stub that throws `LocalModelError.modelNotAvailable("manga-ocr")`. Replace it with an HTTP client that talks to the manga-ocr server. Uses the existing `NetworkClient` protocol and `MockNetworkClient` test helper (in `Tests/TranslationPipelineTests/Helpers/MockNetworkClient.swift`).

**Key types already defined:**
- `TextRecognizer` protocol: `func recognize(regions: [TextRegion], in image: CGImage) async throws -> [RecognizedText]`
- `TextRegion`: has `boundingBox: CGRect`, `contour: [CGPoint]`, `type: RegionType`
- `RecognizedText`: has `region: TextRegion`, `japaneseText: String`, `confidence: Float`
- `MockNetworkClient`: has `responseData: Data`, `responseStatusCode: Int`, `lastRequest: URLRequest?`
- `makeTestImage(width:height:)`: creates a valid CGImage for testing

- [ ] **Step 1: Write failing tests**

Create `Packages/TranslationPipeline/Tests/TranslationPipelineTests/LocalTextRecognizerTests.swift`:

```swift
import Testing
import Foundation
import CoreGraphics
@testable import TranslationPipeline

@Suite("LocalTextRecognizer")
struct LocalTextRecognizerTests {
    let mockClient = MockNetworkClient()

    private func makeRegion(x: Int, y: Int, width: Int, height: Int) -> TextRegion {
        let rect = CGRect(x: x, y: y, width: width, height: height)
        return TextRegion(
            boundingBox: rect,
            contour: [
                CGPoint(x: rect.minX, y: rect.minY),
                CGPoint(x: rect.maxX, y: rect.minY),
                CGPoint(x: rect.maxX, y: rect.maxY),
                CGPoint(x: rect.minX, y: rect.maxY)
            ],
            type: .bubble
        )
    }

    @Test("Recognizes text from server response")
    func recognizesText() async throws {
        mockClient.responseData = """
        {"text": "こんにちは"}
        """.data(using: .utf8)!

        let recognizer = LocalTextRecognizer(
            baseURL: URL(string: "http://localhost:8080")!,
            networkClient: mockClient
        )
        let region = makeRegion(x: 10, y: 10, width: 50, height: 20)
        let image = makeTestImage(width: 100, height: 100)
        let results = try await recognizer.recognize(regions: [region], in: image)

        #expect(results.count == 1)
        #expect(results[0].japaneseText == "こんにちは")
        #expect(results[0].confidence == 1.0)
    }

    @Test("Sends base64 PNG to correct endpoint")
    func sendsCorrectRequest() async throws {
        mockClient.responseData = """
        {"text": "テスト"}
        """.data(using: .utf8)!

        let recognizer = LocalTextRecognizer(
            baseURL: URL(string: "http://localhost:9999")!,
            networkClient: mockClient
        )
        let region = makeRegion(x: 0, y: 0, width: 50, height: 50)
        let image = makeTestImage(width: 100, height: 100)
        _ = try await recognizer.recognize(regions: [region], in: image)

        let request = try #require(mockClient.lastRequest)
        #expect(request.url?.absoluteString == "http://localhost:9999/ocr")
        #expect(request.httpMethod == "POST")
        #expect(request.value(forHTTPHeaderField: "Content-Type") == "application/json")

        let body = try #require(request.httpBody)
        let json = try JSONSerialization.jsonObject(with: body) as? [String: String]
        #expect(json?["image"] != nil)
        #expect(json?["image"]?.isEmpty == false)
    }

    @Test("Returns empty text on server error for individual region")
    func handlesServerError() async throws {
        mockClient.responseStatusCode = 500
        mockClient.responseData = Data()

        let recognizer = LocalTextRecognizer(
            baseURL: URL(string: "http://localhost:8080")!,
            networkClient: mockClient
        )
        let region = makeRegion(x: 10, y: 10, width: 50, height: 20)
        let image = makeTestImage(width: 100, height: 100)
        let results = try await recognizer.recognize(regions: [region], in: image)

        #expect(results.count == 1)
        #expect(results[0].japaneseText == "")
        #expect(results[0].confidence == 0.0)
    }

    @Test("Handles empty regions list")
    func handlesEmptyRegions() async throws {
        let recognizer = LocalTextRecognizer(
            baseURL: URL(string: "http://localhost:8080")!,
            networkClient: mockClient
        )
        let image = makeTestImage(width: 100, height: 100)
        let results = try await recognizer.recognize(regions: [], in: image)

        #expect(results.isEmpty)
    }

    @Test("Processes multiple regions")
    func processesMultipleRegions() async throws {
        mockClient.responseData = """
        {"text": "テスト"}
        """.data(using: .utf8)!

        let recognizer = LocalTextRecognizer(
            baseURL: URL(string: "http://localhost:8080")!,
            networkClient: mockClient
        )
        let regions = [
            makeRegion(x: 10, y: 10, width: 50, height: 20),
            makeRegion(x: 10, y: 40, width: 50, height: 20),
            makeRegion(x: 10, y: 70, width: 50, height: 20)
        ]
        let image = makeTestImage(width: 100, height: 100)
        let results = try await recognizer.recognize(regions: regions, in: image)

        #expect(results.count == 3)
        for result in results {
            #expect(result.japaneseText == "テスト")
            #expect(result.confidence == 1.0)
        }
    }
}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/thompson/Desktop/game/Packages/TranslationPipeline && swift test --filter LocalTextRecognizerTests 2>&1 | tail -20`

Expected: compilation errors — `LocalTextRecognizer` constructor doesn't accept `baseURL` or `networkClient` parameters yet.

- [ ] **Step 3: Implement LocalTextRecognizer**

Replace the contents of `Packages/TranslationPipeline/Sources/TranslationPipeline/OCR/LocalTextRecognizer.swift` with:

```swift
import Foundation
import CoreGraphics
import ImageIO

public enum MangaOCRError: Error, LocalizedError {
    case serverNotRunning
    case cropFailed(CGRect)

    public var errorDescription: String? {
        switch self {
        case .serverNotRunning:
            return "manga-ocr server not running — start it with: python tools/manga-ocr-server/server.py"
        case .cropFailed(let rect):
            return "Failed to crop image region at \(rect)"
        }
    }
}

public final class LocalTextRecognizer: TextRecognizer, @unchecked Sendable {
    private let baseURL: URL
    private let networkClient: any NetworkClient
    private let maxConcurrency = 4

    public init(
        baseURL: URL = URL(string: "http://localhost:8080")!,
        networkClient: any NetworkClient = URLSession.shared
    ) {
        self.baseURL = baseURL
        self.networkClient = networkClient
    }

    public func recognize(regions: [TextRegion], in image: CGImage) async throws -> [RecognizedText] {
        guard !regions.isEmpty else { return [] }

        var results: [RecognizedText] = []

        for startIndex in stride(from: 0, to: regions.count, by: maxConcurrency) {
            let endIndex = min(startIndex + maxConcurrency, regions.count)
            let chunk = Array(regions[startIndex..<endIndex])

            let chunkResults = try await withThrowingTaskGroup(of: RecognizedText.self) { group in
                for region in chunk {
                    group.addTask {
                        do {
                            return try await self.recognizeRegion(region, in: image)
                        } catch let error as URLError
                            where error.code == .cannotConnectToHost
                               || error.code == .cannotFindHost
                               || error.code == .timedOut {
                            throw MangaOCRError.serverNotRunning
                        } catch is MangaOCRError {
                            throw error
                        } catch {
                            return RecognizedText(region: region, japaneseText: "", confidence: 0.0)
                        }
                    }
                }

                var batch: [RecognizedText] = []
                for try await result in group {
                    batch.append(result)
                }
                return batch
            }

            results.append(contentsOf: chunkResults)
        }

        return results
    }

    private func recognizeRegion(_ region: TextRegion, in image: CGImage) async throws -> RecognizedText {
        guard let cropped = image.cropping(to: region.boundingBox) else {
            return RecognizedText(region: region, japaneseText: "", confidence: 0.0)
        }

        let base64Image = encodeImageToBase64(cropped)

        let url = baseURL.appendingPathComponent("ocr")
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")

        let body = ["image": base64Image]
        request.httpBody = try JSONSerialization.data(withJSONObject: body)

        let (data, response) = try await networkClient.data(for: request)

        if let httpResponse = response as? HTTPURLResponse, httpResponse.statusCode != 200 {
            return RecognizedText(region: region, japaneseText: "", confidence: 0.0)
        }

        let ocrResponse = try JSONDecoder().decode(OCRResponse.self, from: data)
        return RecognizedText(region: region, japaneseText: ocrResponse.text, confidence: 1.0)
    }

    private func encodeImageToBase64(_ image: CGImage) -> String {
        let mutableData = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(mutableData, "public.png" as CFString, 1, nil) else {
            return ""
        }
        CGImageDestinationAddImage(dest, image, nil)
        CGImageDestinationFinalize(dest)
        return (mutableData as Data).base64EncodedString()
    }
}

private struct OCRResponse: Decodable {
    let text: String
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /Users/thompson/Desktop/game/Packages/TranslationPipeline && swift test --filter LocalTextRecognizerTests 2>&1 | tail -20`

Expected: all 5 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add Packages/TranslationPipeline/Sources/TranslationPipeline/OCR/LocalTextRecognizer.swift \
       Packages/TranslationPipeline/Tests/TranslationPipelineTests/LocalTextRecognizerTests.swift
git commit -m "feat: implement LocalTextRecognizer as manga-ocr HTTP client"
```

---

### Task 3: LocalTextDetector (Apple Vision Framework)

**Files:**
- Test: `Packages/TranslationPipeline/Tests/TranslationPipelineTests/LocalTextDetectorTests.swift`
- Modify: `Packages/TranslationPipeline/Sources/TranslationPipeline/Detection/LocalTextDetector.swift`

**Context:** The existing `LocalTextDetector` is a stub that throws `LocalModelError.modelNotAvailable("comic-text-detector")`. Replace it with an Apple Vision framework implementation. The region merging logic is extracted as a `static` method so it can be tested with synthetic data without needing real Vision framework results.

**Key types:**
- `TextDetector` protocol: `func detect(in image: CGImage) async throws -> [TextRegion]`
- `TextRegion`: has `boundingBox: CGRect`, `contour: [CGPoint]`, `type: RegionType`

- [ ] **Step 1: Write failing tests**

Create `Packages/TranslationPipeline/Tests/TranslationPipelineTests/LocalTextDetectorTests.swift`:

```swift
import Testing
import Foundation
import CoreGraphics
@testable import TranslationPipeline

@Suite("LocalTextDetector")
struct LocalTextDetectorTests {
    private func makeRegion(x: CGFloat, y: CGFloat, width: CGFloat, height: CGFloat) -> TextRegion {
        let rect = CGRect(x: x, y: y, width: width, height: height)
        return TextRegion(
            boundingBox: rect,
            contour: [
                CGPoint(x: rect.minX, y: rect.minY),
                CGPoint(x: rect.maxX, y: rect.minY),
                CGPoint(x: rect.maxX, y: rect.maxY),
                CGPoint(x: rect.minX, y: rect.maxY)
            ],
            type: .bubble
        )
    }

    @Test("Merges overlapping regions")
    func mergesOverlapping() {
        let regions = [
            makeRegion(x: 10, y: 10, width: 50, height: 20),
            makeRegion(x: 30, y: 10, width: 50, height: 20)
        ]

        let merged = LocalTextDetector.mergeNearbyRegions(regions, threshold: 10)

        #expect(merged.count == 1)
        #expect(merged[0].boundingBox == CGRect(x: 10, y: 10, width: 70, height: 20))
    }

    @Test("Merges regions within threshold distance")
    func mergesNearby() {
        let regions = [
            makeRegion(x: 10, y: 10, width: 40, height: 15),
            makeRegion(x: 10, y: 30, width: 40, height: 15)
        ]

        let merged = LocalTextDetector.mergeNearbyRegions(regions, threshold: 10)

        #expect(merged.count == 1)
        #expect(merged[0].boundingBox == CGRect(x: 10, y: 10, width: 40, height: 35))
    }

    @Test("Does not merge distant regions")
    func keepsDistantRegions() {
        let regions = [
            makeRegion(x: 10, y: 10, width: 40, height: 15),
            makeRegion(x: 10, y: 100, width: 40, height: 15)
        ]

        let merged = LocalTextDetector.mergeNearbyRegions(regions, threshold: 10)

        #expect(merged.count == 2)
    }

    @Test("Handles empty regions")
    func handlesEmpty() {
        let merged = LocalTextDetector.mergeNearbyRegions([], threshold: 10)

        #expect(merged.isEmpty)
    }

    @Test("Handles single region")
    func handlesSingleRegion() {
        let regions = [makeRegion(x: 10, y: 10, width: 50, height: 20)]

        let merged = LocalTextDetector.mergeNearbyRegions(regions, threshold: 10)

        #expect(merged.count == 1)
        #expect(merged[0].boundingBox == regions[0].boundingBox)
    }

    @Test("Merges chain of adjacent regions into one")
    func mergesChain() {
        let regions = [
            makeRegion(x: 10, y: 10, width: 40, height: 12),
            makeRegion(x: 10, y: 22, width: 40, height: 12),
            makeRegion(x: 10, y: 34, width: 40, height: 12)
        ]

        let merged = LocalTextDetector.mergeNearbyRegions(regions, threshold: 5)

        #expect(merged.count == 1)
        #expect(merged[0].boundingBox == CGRect(x: 10, y: 10, width: 40, height: 36))
    }

    @Test("Detects text in a test image")
    func detectsTextInImage() async throws {
        let detector = LocalTextDetector()
        let image = makeTestImage(width: 200, height: 200)
        let regions = try await detector.detect(in: image)

        // makeTestImage is a blank image, so no text should be detected
        #expect(regions.isEmpty)
    }
}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/thompson/Desktop/game/Packages/TranslationPipeline && swift test --filter LocalTextDetectorTests 2>&1 | tail -20`

Expected: compilation errors — `LocalTextDetector.mergeNearbyRegions` doesn't exist yet.

- [ ] **Step 3: Implement LocalTextDetector**

Replace the contents of `Packages/TranslationPipeline/Sources/TranslationPipeline/Detection/LocalTextDetector.swift` with:

```swift
import CoreGraphics
import Vision

public final class LocalTextDetector: TextDetector, Sendable {
    public init() {}

    public func detect(in image: CGImage) async throws -> [TextRegion] {
        let observations = try await performTextDetection(on: image)
        let imageWidth = CGFloat(image.width)
        let imageHeight = CGFloat(image.height)

        let regions = observations.map { observation -> TextRegion in
            let box = observation.boundingBox
            let pixelBox = CGRect(
                x: box.origin.x * imageWidth,
                y: (1 - box.origin.y - box.height) * imageHeight,
                width: box.width * imageWidth,
                height: box.height * imageHeight
            )

            let topLeft = CGPoint(x: pixelBox.minX, y: pixelBox.minY)
            let topRight = CGPoint(x: pixelBox.maxX, y: pixelBox.minY)
            let bottomRight = CGPoint(x: pixelBox.maxX, y: pixelBox.maxY)
            let bottomLeft = CGPoint(x: pixelBox.minX, y: pixelBox.maxY)

            return TextRegion(
                boundingBox: pixelBox,
                contour: [topLeft, topRight, bottomRight, bottomLeft],
                type: .bubble
            )
        }

        return Self.mergeNearbyRegions(regions, threshold: 10)
    }

    private func performTextDetection(on image: CGImage) async throws -> [VNRecognizedTextObservation] {
        try await withCheckedThrowingContinuation { continuation in
            let request = VNRecognizeTextRequest { request, error in
                if let error = error {
                    continuation.resume(throwing: error)
                    return
                }
                let observations = request.results as? [VNRecognizedTextObservation] ?? []
                continuation.resume(returning: observations)
            }
            request.recognitionLevel = .accurate
            request.recognitionLanguages = ["ja"]
            request.usesLanguageCorrection = false

            let handler = VNImageRequestHandler(cgImage: image, options: [:])
            do {
                try handler.perform([request])
            } catch {
                continuation.resume(throwing: error)
            }
        }
    }

    public static func mergeNearbyRegions(_ regions: [TextRegion], threshold: CGFloat = 10) -> [TextRegion] {
        guard !regions.isEmpty else { return [] }

        var merged = regions
        var didMerge = true

        while didMerge {
            didMerge = false
            var i = 0
            while i < merged.count {
                var j = i + 1
                while j < merged.count {
                    let expanded = merged[i].boundingBox.insetBy(dx: -threshold, dy: -threshold)
                    if expanded.intersects(merged[j].boundingBox) {
                        let union = merged[i].boundingBox.union(merged[j].boundingBox)
                        let contour = [
                            CGPoint(x: union.minX, y: union.minY),
                            CGPoint(x: union.maxX, y: union.minY),
                            CGPoint(x: union.maxX, y: union.maxY),
                            CGPoint(x: union.minX, y: union.maxY)
                        ]
                        merged[i] = TextRegion(boundingBox: union, contour: contour, type: .bubble)
                        merged.remove(at: j)
                        didMerge = true
                    } else {
                        j += 1
                    }
                }
                i += 1
            }
        }

        return merged
    }
}

public enum LocalModelError: Error, CustomStringConvertible {
    case modelNotAvailable(String)

    public var description: String {
        switch self {
        case .modelNotAvailable(let name):
            return "Local model '\(name)' is not yet available. Use cloud mode or convert the model to CoreML."
        }
    }
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /Users/thompson/Desktop/game/Packages/TranslationPipeline && swift test --filter LocalTextDetectorTests 2>&1 | tail -20`

Expected: all 7 tests PASS.

- [ ] **Step 5: Run full test suite to check for regressions**

Run: `cd /Users/thompson/Desktop/game/Packages/TranslationPipeline && swift test 2>&1 | tail -30`

Expected: all tests pass. The `LocalModelError` enum is preserved in `LocalTextDetector.swift` so existing references still compile.

- [ ] **Step 6: Commit**

```bash
git add Packages/TranslationPipeline/Sources/TranslationPipeline/Detection/LocalTextDetector.swift \
       Packages/TranslationPipeline/Tests/TranslationPipelineTests/LocalTextDetectorTests.swift
git commit -m "feat: implement LocalTextDetector with Apple Vision framework"
```

---

### Task 4: Settings UI & Pipeline Configuration

**Files:**
- Modify: `NEKO/NEKO/Views/SettingsView.swift`
- Modify: `NEKO/NEKO/Views/MainWorkspaceView.swift`

**Context:** The current `SettingsView` has one toggle (`useCloudInpainting`) in the Processing tab. Add two more toggles: `useCloudDetection` and `useCloudOCR`. Then update `configurePipeline()` in `MainWorkspaceView` to read all three toggles and assemble the pipeline with the appropriate implementations.

**Current `SettingsView.processingTab`:**
```swift
private var processingTab: some View {
    Form {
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
        useCloudInpainting = UserDefaults.standard.bool(forKey: "useCloudInpainting")
    }
}
```

**Current `MainWorkspaceView.configurePipeline()`:**
```swift
private func configurePipeline() {
    let keychain = KeychainService()
    let deepLKey = keychain.load(key: .deepLApiKey) ?? ""
    let visionKey = keychain.load(key: .googleVisionApiKey) ?? ""
    let stabilityKey = keychain.load(key: .stabilityApiKey) ?? ""
    let useCloud = UserDefaults.standard.bool(forKey: "useCloudInpainting")

    let cloudDetector = CloudTextDetector(apiKey: visionKey)
    let config = PipelineConfiguration(
        detector: cloudDetector,
        recognizer: CloudTextRecognizer(detector: cloudDetector),
        translator: DeepLTranslator(apiKey: deepLKey),
        inpainter: useCloud ? CloudInpainter(apiKey: stabilityKey) : LocalInpainter(),
        typesetter: BubbleTypesetter()
    )
    viewModel.configure(with: MangaTranslationPipeline(configuration: config))
}
```

- [ ] **Step 1: Update SettingsView — add state properties**

Add two new `@State` properties after the existing `useCloudInpainting`:

```swift
@State private var useCloudDetection = false
@State private var useCloudOCR = false
```

- [ ] **Step 2: Update SettingsView — replace processingTab**

Replace the `processingTab` computed property with:

```swift
private var processingTab: some View {
    Form {
        Toggle("Use cloud text detection (Google Vision)", isOn: $useCloudDetection)
            .onChange(of: useCloudDetection) { _, newValue in
                UserDefaults.standard.set(newValue, forKey: "useCloudDetection")
            }
        Text("Local detection uses Apple Vision framework. Cloud detection uses Google Cloud Vision API.")
            .font(.caption)
            .foregroundStyle(.secondary)

        Divider()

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
        useCloudDetection = UserDefaults.standard.bool(forKey: "useCloudDetection")
        useCloudOCR = UserDefaults.standard.bool(forKey: "useCloudOCR")
        useCloudInpainting = UserDefaults.standard.bool(forKey: "useCloudInpainting")
    }
}
```

- [ ] **Step 3: Update MainWorkspaceView — replace configurePipeline()**

Replace the `configurePipeline()` method with:

```swift
private func configurePipeline() {
    let keychain = KeychainService()
    let deepLKey = keychain.load(key: .deepLApiKey) ?? ""
    let visionKey = keychain.load(key: .googleVisionApiKey) ?? ""
    let stabilityKey = keychain.load(key: .stabilityApiKey) ?? ""
    let useCloudDetection = UserDefaults.standard.bool(forKey: "useCloudDetection")
    let useCloudOCR = UserDefaults.standard.bool(forKey: "useCloudOCR")
    let useCloudInpainting = UserDefaults.standard.bool(forKey: "useCloudInpainting")

    let detector: any TextDetector
    let recognizer: any TextRecognizer

    if useCloudDetection {
        let cloudDetector = CloudTextDetector(apiKey: visionKey)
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
```

- [ ] **Step 4: Build the app to verify compilation**

Run: `cd /Users/thompson/Desktop/game && xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO build 2>&1 | tail -20`

Expected: BUILD SUCCEEDED.

- [ ] **Step 5: Commit**

```bash
git add NEKO/NEKO/Views/SettingsView.swift NEKO/NEKO/Views/MainWorkspaceView.swift
git commit -m "feat: add independent cloud/local toggles for detection and OCR"
```

---

### Task 5: Pipeline Integration Tests

**Files:**
- Modify: `Packages/TranslationPipeline/Tests/TranslationPipelineTests/PipelineTests.swift`

**Context:** The existing `PipelineTests` tests the full pipeline using all mock implementations. Add tests verifying that the pipeline works with different cloud/local component combinations. Uses `MockDetector`, `MockRecognizer`, `MockTranslator`, `MockInpainter`, `MockTypesetter`, and `makeTestImage()` from `Helpers/MockImplementations.swift`.

**Existing mock pattern:**
```swift
// MockDetector has: regionsToReturn, detectCallCount
// MockRecognizer has: textsToReturn, recognizeCallCount
// MockTranslator has: translationsToReturn, translateCallCount
// MockInpainter has: imageToReturn, inpaintCallCount
// MockTypesetter has: imageToReturn, typesetCallCount
```

- [ ] **Step 1: Add integration tests for component combinations**

Append the following tests to the existing `PipelineTests` struct in `Packages/TranslationPipeline/Tests/TranslationPipelineTests/PipelineTests.swift`:

```swift
@Test("Pipeline works with mock local detector and mock local recognizer")
func localDetectorLocalRecognizer() async throws {
    let testImage = makeTestImage()
    let region = TextRegion(
        boundingBox: CGRect(x: 10, y: 10, width: 50, height: 20),
        contour: [CGPoint(x: 10, y: 10), CGPoint(x: 60, y: 10),
                  CGPoint(x: 60, y: 30), CGPoint(x: 10, y: 30)],
        type: .bubble
    )

    let mockDetector = MockDetector()
    mockDetector.regionsToReturn = [region]

    let mockRecognizer = MockRecognizer()
    mockRecognizer.textsToReturn = [
        RecognizedText(region: region, japaneseText: "テスト", confidence: 1.0)
    ]

    let mockTranslator = MockTranslator()
    mockTranslator.translationsToReturn = [
        TranslatedText(original: RecognizedText(region: region, japaneseText: "テスト", confidence: 1.0),
                       englishText: "Test")
    ]

    let mockInpainter = MockInpainter()
    mockInpainter.imageToReturn = testImage

    let mockTypesetter = MockTypesetter()
    mockTypesetter.imageToReturn = testImage

    let config = PipelineConfiguration(
        detector: mockDetector,
        recognizer: mockRecognizer,
        translator: mockTranslator,
        inpainter: mockInpainter,
        typesetter: mockTypesetter
    )
    let pipeline = MangaTranslationPipeline(configuration: config)
    let result = try await pipeline.process(page: testImage)

    #expect(mockDetector.detectCallCount == 1)
    #expect(mockRecognizer.recognizeCallCount == 1)
    #expect(mockTranslator.translateCallCount == 1)
    #expect(mockInpainter.inpaintCallCount == 1)
    #expect(mockTypesetter.typesetCallCount == 1)
    #expect(result.texts.count == 1)
    #expect(result.texts[0].englishText == "Test")
}

@Test("Pipeline handles mixed cloud detector with local recognizer")
func cloudDetectorLocalRecognizer() async throws {
    let testImage = makeTestImage()
    let region = TextRegion(
        boundingBox: CGRect(x: 5, y: 5, width: 40, height: 15),
        contour: [CGPoint(x: 5, y: 5), CGPoint(x: 45, y: 5),
                  CGPoint(x: 45, y: 20), CGPoint(x: 5, y: 20)],
        type: .bubble
    )

    let mockDetector = MockDetector()
    mockDetector.regionsToReturn = [region]

    let mockRecognizer = MockRecognizer()
    mockRecognizer.textsToReturn = [
        RecognizedText(region: region, japaneseText: "混合", confidence: 1.0)
    ]

    let mockTranslator = MockTranslator()
    mockTranslator.translationsToReturn = [
        TranslatedText(original: RecognizedText(region: region, japaneseText: "混合", confidence: 1.0),
                       englishText: "Mixed")
    ]

    let mockInpainter = MockInpainter()
    mockInpainter.imageToReturn = testImage

    let mockTypesetter = MockTypesetter()
    mockTypesetter.imageToReturn = testImage

    let config = PipelineConfiguration(
        detector: mockDetector,
        recognizer: mockRecognizer,
        translator: mockTranslator,
        inpainter: mockInpainter,
        typesetter: mockTypesetter
    )
    let pipeline = MangaTranslationPipeline(configuration: config)
    let result = try await pipeline.process(page: testImage)

    #expect(result.regions.count == 1)
    #expect(result.texts[0].englishText == "Mixed")
}
```

- [ ] **Step 2: Run tests to verify they pass**

Run: `cd /Users/thompson/Desktop/game/Packages/TranslationPipeline && swift test --filter PipelineTests 2>&1 | tail -20`

Expected: all pipeline tests pass (existing + new).

- [ ] **Step 3: Run full test suite**

Run: `cd /Users/thompson/Desktop/game/Packages/TranslationPipeline && swift test 2>&1 | tail -30`

Expected: all tests pass across all test suites.

- [ ] **Step 4: Commit**

```bash
git add Packages/TranslationPipeline/Tests/TranslationPipelineTests/PipelineTests.swift
git commit -m "test: add pipeline integration tests for local component combinations"
```
