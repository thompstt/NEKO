# Manga Translator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a macOS desktop app that translates Japanese manga pages to English — detecting text, extracting it via OCR, translating, cleaning the original text, and typesetting the translation back seamlessly.

**Architecture:** Swift Package (`TranslationPipeline`) containing the full pipeline as protocol-based steps with swappable local/cloud implementations. macOS SwiftUI app is a thin UI shell. Pipeline: Detect → OCR → Translate ∥ Inpaint → Typeset.

**Tech Stack:** Swift 5.9+, SwiftUI, CoreML, CoreGraphics, CoreText. APIs: DeepL (translation), Google Cloud Vision (cloud detection+OCR), Stability AI (cloud inpainting). Local models: comic-text-detector, Manga OCR, LaMa (CoreML). Minimum deployment: macOS 14.

---

## File Structure

```
MangaTranslator/
├── Packages/
│   └── TranslationPipeline/
│       ├── Package.swift
│       ├── Sources/
│       │   └── TranslationPipeline/
│       │       ├── Models/
│       │       │   ├── TextRegion.swift
│       │       │   ├── RecognizedText.swift
│       │       │   ├── TranslatedText.swift
│       │       │   └── TranslatedPage.swift
│       │       ├── Protocols/
│       │       │   ├── TextDetector.swift
│       │       │   ├── TextRecognizer.swift
│       │       │   ├── TextTranslator.swift
│       │       │   ├── ImageInpainter.swift
│       │       │   └── TextTypesetter.swift
│       │       ├── Pipeline/
│       │       │   ├── TranslationPipeline.swift
│       │       │   └── PipelineConfiguration.swift
│       │       ├── Networking/
│       │       │   └── NetworkClient.swift
│       │       ├── Detection/
│       │       │   ├── LocalTextDetector.swift
│       │       │   └── CloudTextDetector.swift
│       │       ├── OCR/
│       │       │   ├── LocalTextRecognizer.swift
│       │       │   └── CloudTextRecognizer.swift
│       │       ├── Translation/
│       │       │   └── DeepLTranslator.swift
│       │       ├── Inpainting/
│       │       │   ├── LocalInpainter.swift
│       │       │   └── CloudInpainter.swift
│       │       └── Typesetting/
│       │           └── BubbleTypesetter.swift
│       └── Tests/
│           └── TranslationPipelineTests/
│               ├── Helpers/
│               │   ├── MockNetworkClient.swift
│               │   └── MockImplementations.swift
│               ├── PipelineTests.swift
│               ├── DeepLTranslatorTests.swift
│               ├── CloudTextDetectorTests.swift
│               ├── CloudTextRecognizerTests.swift
│               ├── CloudInpainterTests.swift
│               └── BubbleTypesetterTests.swift
├── MangaTranslatorMac/
│   ├── MangaTranslatorApp.swift
│   ├── Info.plist
│   ├── MangaTranslatorMac.entitlements
│   ├── Views/
│   │   ├── MainWorkspaceView.swift
│   │   ├── PageListSidebar.swift
│   │   ├── CanvasView.swift
│   │   ├── RegionInspectorView.swift
│   │   ├── PipelineToolbar.swift
│   │   └── SettingsView.swift
│   ├── ViewModels/
│   │   └── WorkspaceViewModel.swift
│   └── Services/
│       ├── ProjectManager.swift
│       ├── ExportService.swift
│       └── KeychainService.swift
└── MangaTranslator.xcodeproj/
```

---

## Phase 1: Foundation

### Task 1: Swift Package Scaffolding

**Files:**
- Create: `Packages/TranslationPipeline/Package.swift`
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/TranslationPipeline.swift` (empty namespace file)

- [ ] **Step 1: Create directory structure**

```bash
mkdir -p Packages/TranslationPipeline/Sources/TranslationPipeline/{Models,Protocols,Pipeline,Networking,Detection,OCR,Translation,Inpainting,Typesetting}
mkdir -p Packages/TranslationPipeline/Tests/TranslationPipelineTests/Helpers
```

- [ ] **Step 2: Write Package.swift**

```swift
// Packages/TranslationPipeline/Package.swift
// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "TranslationPipeline",
    platforms: [
        .macOS(.v14),
        .iOS(.v17)
    ],
    products: [
        .library(name: "TranslationPipeline", targets: ["TranslationPipeline"])
    ],
    targets: [
        .target(name: "TranslationPipeline"),
        .testTarget(
            name: "TranslationPipelineTests",
            dependencies: ["TranslationPipeline"]
        )
    ]
)
```

- [ ] **Step 3: Create namespace file**

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/TranslationPipeline.swift
import Foundation
```

- [ ] **Step 4: Verify the package builds**

Run: `cd Packages/TranslationPipeline && swift build`
Expected: Build succeeds with no errors.

- [ ] **Step 5: Commit**

```bash
git init
git add Packages/TranslationPipeline/Package.swift Packages/TranslationPipeline/Sources/
git commit -m "chore: scaffold TranslationPipeline Swift Package"
```

---

### Task 2: Data Models

**Files:**
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Models/TextRegion.swift`
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Models/RecognizedText.swift`
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Models/TranslatedText.swift`
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Models/TranslatedPage.swift`
- Create: `Packages/TranslationPipeline/Tests/TranslationPipelineTests/ModelTests.swift`

- [ ] **Step 1: Write failing test for TextRegion**

```swift
// Packages/TranslationPipeline/Tests/TranslationPipelineTests/ModelTests.swift
import Testing
import CoreGraphics
@testable import TranslationPipeline

@Suite("Data Models")
struct ModelTests {

    @Test("TextRegion stores bounding box, contour, and type")
    func textRegionConstruction() {
        let region = TextRegion(
            boundingBox: CGRect(x: 10, y: 20, width: 100, height: 50),
            contour: [CGPoint(x: 10, y: 20), CGPoint(x: 110, y: 20), CGPoint(x: 110, y: 70), CGPoint(x: 10, y: 70)],
            type: .bubble
        )
        #expect(region.boundingBox.width == 100)
        #expect(region.contour.count == 4)
        #expect(region.type == .bubble)
    }

    @Test("RecognizedText links region to extracted Japanese text")
    func recognizedTextConstruction() {
        let region = TextRegion(
            boundingBox: CGRect(x: 0, y: 0, width: 50, height: 30),
            contour: [],
            type: .caption
        )
        let recognized = RecognizedText(region: region, japaneseText: "こんにちは", confidence: 0.95)
        #expect(recognized.japaneseText == "こんにちは")
        #expect(recognized.confidence == 0.95)
        #expect(recognized.region.type == .caption)
    }

    @Test("TranslatedText pairs original with English translation")
    func translatedTextConstruction() {
        let region = TextRegion(boundingBox: .zero, contour: [], type: .bubble)
        let recognized = RecognizedText(region: region, japaneseText: "ありがとう", confidence: 0.99)
        let translated = TranslatedText(original: recognized, englishText: "Thank you")
        #expect(translated.englishText == "Thank you")
        #expect(translated.original.japaneseText == "ありがとう")
    }
}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd Packages/TranslationPipeline && swift test --filter ModelTests`
Expected: FAIL — `TextRegion`, `RecognizedText`, `TranslatedText` not defined.

- [ ] **Step 3: Implement data models**

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Models/TextRegion.swift
import CoreGraphics

public enum RegionType: Codable, Equatable, Sendable {
    case bubble
    case caption
    case sfx
}

public struct TextRegion: Codable, Equatable, Sendable {
    public let boundingBox: CGRect
    public let contour: [CGPoint]
    public let type: RegionType

    public init(boundingBox: CGRect, contour: [CGPoint], type: RegionType) {
        self.boundingBox = boundingBox
        self.contour = contour
        self.type = type
    }
}
```

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Models/RecognizedText.swift
import Foundation

public struct RecognizedText: Sendable {
    public let region: TextRegion
    public let japaneseText: String
    public let confidence: Float

    public init(region: TextRegion, japaneseText: String, confidence: Float) {
        self.region = region
        self.japaneseText = japaneseText
        self.confidence = confidence
    }
}
```

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Models/TranslatedText.swift
import Foundation

public struct TranslatedText: Sendable {
    public let original: RecognizedText
    public let englishText: String

    public init(original: RecognizedText, englishText: String) {
        self.original = original
        self.englishText = englishText
    }
}
```

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Models/TranslatedPage.swift
import CoreGraphics

public struct TranslatedPage: Sendable {
    public let original: CGImage
    public let translated: CGImage
    public let regions: [TextRegion]
    public let texts: [TranslatedText]

    public init(original: CGImage, translated: CGImage, regions: [TextRegion], texts: [TranslatedText]) {
        self.original = original
        self.translated = translated
        self.regions = regions
        self.texts = texts
    }
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd Packages/TranslationPipeline && swift test --filter ModelTests`
Expected: All 3 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add Packages/TranslationPipeline/Sources/TranslationPipeline/Models/ Packages/TranslationPipeline/Tests/
git commit -m "feat: add core data models — TextRegion, RecognizedText, TranslatedText, TranslatedPage"
```

---

### Task 3: Pipeline Protocols

**Files:**
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Protocols/TextDetector.swift`
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Protocols/TextRecognizer.swift`
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Protocols/TextTranslator.swift`
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Protocols/ImageInpainter.swift`
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Protocols/TextTypesetter.swift`

- [ ] **Step 1: Write all five protocols**

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Protocols/TextDetector.swift
import CoreGraphics

public protocol TextDetector: Sendable {
    func detect(in image: CGImage) async throws -> [TextRegion]
}
```

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Protocols/TextRecognizer.swift
import CoreGraphics

public protocol TextRecognizer: Sendable {
    func recognize(regions: [TextRegion], in image: CGImage) async throws -> [RecognizedText]
}
```

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Protocols/TextTranslator.swift
import Foundation

public protocol TextTranslator: Sendable {
    func translate(texts: [RecognizedText]) async throws -> [TranslatedText]
}
```

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Protocols/ImageInpainter.swift
import CoreGraphics

public protocol ImageInpainter: Sendable {
    func inpaint(image: CGImage, regions: [TextRegion]) async throws -> CGImage
}
```

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Protocols/TextTypesetter.swift
import CoreGraphics

public protocol TextTypesetter: Sendable {
    func typeset(texts: [TranslatedText], onto image: CGImage, regions: [TextRegion]) async throws -> CGImage
}
```

- [ ] **Step 2: Verify package builds**

Run: `cd Packages/TranslationPipeline && swift build`
Expected: Build succeeds.

- [ ] **Step 3: Commit**

```bash
git add Packages/TranslationPipeline/Sources/TranslationPipeline/Protocols/
git commit -m "feat: add pipeline step protocols — TextDetector, TextRecognizer, TextTranslator, ImageInpainter, TextTypesetter"
```

---

### Task 4: Pipeline Orchestrator

**Files:**
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Pipeline/PipelineConfiguration.swift`
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Pipeline/TranslationPipeline.swift`
- Create: `Packages/TranslationPipeline/Tests/TranslationPipelineTests/Helpers/MockImplementations.swift`
- Create: `Packages/TranslationPipeline/Tests/TranslationPipelineTests/PipelineTests.swift`

- [ ] **Step 1: Write mock implementations for testing**

```swift
// Packages/TranslationPipeline/Tests/TranslationPipelineTests/Helpers/MockImplementations.swift
import CoreGraphics
@testable import TranslationPipeline

final class MockDetector: TextDetector {
    var regionsToReturn: [TextRegion] = []
    var detectCallCount = 0

    func detect(in image: CGImage) async throws -> [TextRegion] {
        detectCallCount += 1
        return regionsToReturn
    }
}

final class MockRecognizer: TextRecognizer {
    var textsToReturn: [RecognizedText] = []
    var recognizeCallCount = 0

    func recognize(regions: [TextRegion], in image: CGImage) async throws -> [RecognizedText] {
        recognizeCallCount += 1
        return textsToReturn
    }
}

final class MockTranslator: TextTranslator {
    var translationsToReturn: [TranslatedText] = []
    var translateCallCount = 0

    func translate(texts: [RecognizedText]) async throws -> [TranslatedText] {
        translateCallCount += 1
        return translationsToReturn
    }
}

final class MockInpainter: ImageInpainter {
    var imageToReturn: CGImage!
    var inpaintCallCount = 0

    func inpaint(image: CGImage, regions: [TextRegion]) async throws -> CGImage {
        inpaintCallCount += 1
        return imageToReturn ?? image
    }
}

final class MockTypesetter: TextTypesetter {
    var imageToReturn: CGImage!
    var typesetCallCount = 0

    func typeset(texts: [TranslatedText], onto image: CGImage, regions: [TextRegion]) async throws -> CGImage {
        typesetCallCount += 1
        return imageToReturn ?? image
    }
}

func makeTestImage(width: Int = 100, height: Int = 100) -> CGImage {
    let colorSpace = CGColorSpaceCreateDeviceRGB()
    let context = CGContext(
        data: nil, width: width, height: height,
        bitsPerComponent: 8, bytesPerRow: width * 4,
        space: colorSpace,
        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
    )!
    return context.makeImage()!
}
```

- [ ] **Step 2: Write failing test for pipeline orchestrator**

```swift
// Packages/TranslationPipeline/Tests/TranslationPipelineTests/PipelineTests.swift
import Testing
import CoreGraphics
@testable import TranslationPipeline

@Suite("TranslationPipeline")
struct PipelineTests {

    @Test("Pipeline runs all steps in order and returns TranslatedPage")
    func fullPipelineExecution() async throws {
        let testImage = makeTestImage()
        let region = TextRegion(boundingBox: CGRect(x: 0, y: 0, width: 50, height: 30), contour: [], type: .bubble)
        let recognized = RecognizedText(region: region, japaneseText: "テスト", confidence: 0.99)
        let translated = TranslatedText(original: recognized, englishText: "Test")

        let detector = MockDetector()
        detector.regionsToReturn = [region]
        let recognizer = MockRecognizer()
        recognizer.textsToReturn = [recognized]
        let translator = MockTranslator()
        translator.translationsToReturn = [translated]
        let inpainter = MockInpainter()
        inpainter.imageToReturn = testImage
        let typesetter = MockTypesetter()
        typesetter.imageToReturn = testImage

        let config = PipelineConfiguration(
            detector: detector,
            recognizer: recognizer,
            translator: translator,
            inpainter: inpainter,
            typesetter: typesetter
        )
        let pipeline = MangaTranslationPipeline(configuration: config)
        let result = try await pipeline.process(page: testImage)

        #expect(detector.detectCallCount == 1)
        #expect(recognizer.recognizeCallCount == 1)
        #expect(translator.translateCallCount == 1)
        #expect(inpainter.inpaintCallCount == 1)
        #expect(typesetter.typesetCallCount == 1)
        #expect(result.regions.count == 1)
        #expect(result.texts.count == 1)
        #expect(result.texts[0].englishText == "Test")
    }

    @Test("Pipeline handles page with no detected text regions")
    func emptyPageProducesEmptyResult() async throws {
        let testImage = makeTestImage()

        let detector = MockDetector()
        detector.regionsToReturn = []
        let recognizer = MockRecognizer()
        let translator = MockTranslator()
        translator.translationsToReturn = []
        let inpainter = MockInpainter()
        inpainter.imageToReturn = testImage
        let typesetter = MockTypesetter()
        typesetter.imageToReturn = testImage

        let config = PipelineConfiguration(
            detector: detector,
            recognizer: recognizer,
            translator: translator,
            inpainter: inpainter,
            typesetter: typesetter
        )
        let pipeline = MangaTranslationPipeline(configuration: config)
        let result = try await pipeline.process(page: testImage)

        #expect(result.regions.isEmpty)
        #expect(result.texts.isEmpty)
    }
}
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd Packages/TranslationPipeline && swift test --filter PipelineTests`
Expected: FAIL — `PipelineConfiguration` and `MangaTranslationPipeline` not defined.

- [ ] **Step 4: Implement PipelineConfiguration and MangaTranslationPipeline**

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Pipeline/PipelineConfiguration.swift
import Foundation

public struct PipelineConfiguration: Sendable {
    public let detector: any TextDetector
    public let recognizer: any TextRecognizer
    public let translator: any TextTranslator
    public let inpainter: any ImageInpainter
    public let typesetter: any TextTypesetter

    public init(
        detector: any TextDetector,
        recognizer: any TextRecognizer,
        translator: any TextTranslator,
        inpainter: any ImageInpainter,
        typesetter: any TextTypesetter
    ) {
        self.detector = detector
        self.recognizer = recognizer
        self.translator = translator
        self.inpainter = inpainter
        self.typesetter = typesetter
    }
}
```

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Pipeline/TranslationPipeline.swift
import CoreGraphics

public final class MangaTranslationPipeline: Sendable {
    public let configuration: PipelineConfiguration

    public init(configuration: PipelineConfiguration) {
        self.configuration = configuration
    }

    public func process(page: CGImage) async throws -> TranslatedPage {
        let regions = try await configuration.detector.detect(in: page)
        let recognized = try await configuration.recognizer.recognize(regions: regions, in: page)

        async let translated = configuration.translator.translate(texts: recognized)
        async let cleaned = configuration.inpainter.inpaint(image: page, regions: regions)

        let translatedTexts = try await translated
        let cleanedImage = try await cleaned

        let result = try await configuration.typesetter.typeset(
            texts: translatedTexts, onto: cleanedImage, regions: regions
        )

        return TranslatedPage(
            original: page,
            translated: result,
            regions: regions,
            texts: translatedTexts
        )
    }
}
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd Packages/TranslationPipeline && swift test --filter PipelineTests`
Expected: All 2 tests PASS.

- [ ] **Step 6: Commit**

```bash
git add Packages/TranslationPipeline/Sources/TranslationPipeline/Pipeline/ Packages/TranslationPipeline/Tests/
git commit -m "feat: add pipeline orchestrator with parallel translate+inpaint execution"
```

---

## Phase 2: Pipeline Implementations

### Task 5: Networking Layer

**Files:**
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Networking/NetworkClient.swift`
- Create: `Packages/TranslationPipeline/Tests/TranslationPipelineTests/Helpers/MockNetworkClient.swift`

- [ ] **Step 1: Write NetworkClient protocol and URLSession conformance**

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Networking/NetworkClient.swift
import Foundation

public protocol NetworkClient: Sendable {
    func data(for request: URLRequest) async throws -> (Data, URLResponse)
}

extension URLSession: NetworkClient {}
```

- [ ] **Step 2: Write MockNetworkClient for testing**

```swift
// Packages/TranslationPipeline/Tests/TranslationPipelineTests/Helpers/MockNetworkClient.swift
import Foundation
@testable import TranslationPipeline

final class MockNetworkClient: NetworkClient, @unchecked Sendable {
    var responseData: Data = Data()
    var responseStatusCode: Int = 200
    var lastRequest: URLRequest?

    func data(for request: URLRequest) async throws -> (Data, URLResponse) {
        lastRequest = request
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: responseStatusCode,
            httpVersion: nil,
            headerFields: nil
        )!
        return (responseData, response)
    }
}
```

- [ ] **Step 3: Verify package builds**

Run: `cd Packages/TranslationPipeline && swift build`
Expected: Build succeeds.

- [ ] **Step 4: Commit**

```bash
git add Packages/TranslationPipeline/Sources/TranslationPipeline/Networking/ Packages/TranslationPipeline/Tests/TranslationPipelineTests/Helpers/MockNetworkClient.swift
git commit -m "feat: add NetworkClient protocol with URLSession conformance and mock"
```

---

### Task 6: DeepL Translator

**Files:**
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Translation/DeepLTranslator.swift`
- Create: `Packages/TranslationPipeline/Tests/TranslationPipelineTests/DeepLTranslatorTests.swift`

- [ ] **Step 1: Write failing tests**

```swift
// Packages/TranslationPipeline/Tests/TranslationPipelineTests/DeepLTranslatorTests.swift
import Testing
import Foundation
import CoreGraphics
@testable import TranslationPipeline

@Suite("DeepLTranslator")
struct DeepLTranslatorTests {

    private func makeRecognizedText(_ japanese: String) -> RecognizedText {
        let region = TextRegion(boundingBox: .zero, contour: [], type: .bubble)
        return RecognizedText(region: region, japaneseText: japanese, confidence: 0.99)
    }

    @Test("Translates single text via DeepL API")
    func translateSingleText() async throws {
        let mockClient = MockNetworkClient()
        mockClient.responseData = """
        {
            "translations": [
                {"detected_source_language": "JA", "text": "Hello"}
            ]
        }
        """.data(using: .utf8)!

        let translator = DeepLTranslator(apiKey: "test-key", networkClient: mockClient)
        let input = [makeRecognizedText("こんにちは")]
        let result = try await translator.translate(texts: input)

        #expect(result.count == 1)
        #expect(result[0].englishText == "Hello")
        #expect(result[0].original.japaneseText == "こんにちは")
    }

    @Test("Translates multiple texts in a single API call")
    func translateMultipleTexts() async throws {
        let mockClient = MockNetworkClient()
        mockClient.responseData = """
        {
            "translations": [
                {"detected_source_language": "JA", "text": "Hello"},
                {"detected_source_language": "JA", "text": "Thank you"}
            ]
        }
        """.data(using: .utf8)!

        let translator = DeepLTranslator(apiKey: "test-key", networkClient: mockClient)
        let input = [makeRecognizedText("こんにちは"), makeRecognizedText("ありがとう")]
        let result = try await translator.translate(texts: input)

        #expect(result.count == 2)
        #expect(result[0].englishText == "Hello")
        #expect(result[1].englishText == "Thank you")
    }

    @Test("Sends correct request to DeepL API")
    func sendsCorrectRequest() async throws {
        let mockClient = MockNetworkClient()
        mockClient.responseData = """
        {"translations": [{"detected_source_language": "JA", "text": "Test"}]}
        """.data(using: .utf8)!

        let translator = DeepLTranslator(apiKey: "my-api-key", networkClient: mockClient)
        _ = try await translator.translate(texts: [makeRecognizedText("テスト")])

        let request = mockClient.lastRequest!
        #expect(request.url?.host == "api-free.deepl.com")
        #expect(request.httpMethod == "POST")
        #expect(request.value(forHTTPHeaderField: "Authorization") == "DeepL-Auth-Key my-api-key")
    }

    @Test("Returns empty array for empty input")
    func emptyInput() async throws {
        let mockClient = MockNetworkClient()
        let translator = DeepLTranslator(apiKey: "test-key", networkClient: mockClient)
        let result = try await translator.translate(texts: [])

        #expect(result.isEmpty)
    }
}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd Packages/TranslationPipeline && swift test --filter DeepLTranslatorTests`
Expected: FAIL — `DeepLTranslator` not defined.

- [ ] **Step 3: Implement DeepLTranslator**

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Translation/DeepLTranslator.swift
import Foundation

public final class DeepLTranslator: TextTranslator, @unchecked Sendable {
    private let apiKey: String
    private let networkClient: any NetworkClient
    private let baseURL: URL

    public init(
        apiKey: String,
        networkClient: any NetworkClient = URLSession.shared,
        useFreeAPI: Bool = true
    ) {
        self.apiKey = apiKey
        self.networkClient = networkClient
        let host = useFreeAPI ? "api-free.deepl.com" : "api.deepl.com"
        self.baseURL = URL(string: "https://\(host)/v2/translate")!
    }

    public func translate(texts: [RecognizedText]) async throws -> [TranslatedText] {
        if texts.isEmpty { return [] }

        var request = URLRequest(url: baseURL)
        request.httpMethod = "POST"
        request.setValue("DeepL-Auth-Key \(apiKey)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")

        let body = DeepLRequest(
            text: texts.map(\.japaneseText),
            sourceLang: "JA",
            targetLang: "EN"
        )
        request.httpBody = try JSONEncoder().encode(body)

        let (data, response) = try await networkClient.data(for: request)

        guard let httpResponse = response as? HTTPURLResponse, httpResponse.statusCode == 200 else {
            throw DeepLError.requestFailed
        }

        let decoded = try JSONDecoder().decode(DeepLResponse.self, from: data)

        return zip(texts, decoded.translations).map { original, translation in
            TranslatedText(original: original, englishText: translation.text)
        }
    }
}

enum DeepLError: Error {
    case requestFailed
}

private struct DeepLRequest: Encodable {
    let text: [String]
    let sourceLang: String
    let targetLang: String

    enum CodingKeys: String, CodingKey {
        case text
        case sourceLang = "source_lang"
        case targetLang = "target_lang"
    }
}

private struct DeepLResponse: Decodable {
    let translations: [Translation]

    struct Translation: Decodable {
        let text: String
    }
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd Packages/TranslationPipeline && swift test --filter DeepLTranslatorTests`
Expected: All 4 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add Packages/TranslationPipeline/Sources/TranslationPipeline/Translation/ Packages/TranslationPipeline/Tests/TranslationPipelineTests/DeepLTranslatorTests.swift
git commit -m "feat: add DeepL API translation client"
```

---

### Task 7: Cloud Text Detector (Google Cloud Vision)

**Files:**
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Detection/CloudTextDetector.swift`
- Create: `Packages/TranslationPipeline/Tests/TranslationPipelineTests/CloudTextDetectorTests.swift`

- [ ] **Step 1: Write failing test**

```swift
// Packages/TranslationPipeline/Tests/TranslationPipelineTests/CloudTextDetectorTests.swift
import Testing
import Foundation
import CoreGraphics
@testable import TranslationPipeline

@Suite("CloudTextDetector")
struct CloudTextDetectorTests {

    @Test("Parses Vision API response into TextRegions")
    func parsesRegionsFromResponse() async throws {
        let mockClient = MockNetworkClient()
        mockClient.responseData = """
        {
            "responses": [{
                "textAnnotations": [
                    {
                        "description": "こんにちは\\nありがとう",
                        "boundingPoly": {"vertices": [{"x":0,"y":0},{"x":100,"y":0},{"x":100,"y":50},{"x":0,"y":50}]}
                    },
                    {
                        "description": "こんにちは",
                        "boundingPoly": {"vertices": [{"x":10,"y":10},{"x":90,"y":10},{"x":90,"y":30},{"x":10,"y":30}]}
                    },
                    {
                        "description": "ありがとう",
                        "boundingPoly": {"vertices": [{"x":10,"y":35},{"x":90,"y":35},{"x":90,"y":50},{"x":10,"y":50}]}
                    }
                ]
            }]
        }
        """.data(using: .utf8)!

        let detector = CloudTextDetector(apiKey: "test-key", networkClient: mockClient)
        let testImage = makeTestImage()
        let regions = try await detector.detect(in: testImage)

        // First annotation is the full-page summary — skipped. Individual word annotations become regions.
        #expect(regions.count == 2)
        #expect(regions[0].boundingBox == CGRect(x: 10, y: 10, width: 80, height: 20))
        #expect(regions[0].contour.count == 4)
    }

    @Test("Returns empty array when no text detected")
    func noTextDetected() async throws {
        let mockClient = MockNetworkClient()
        mockClient.responseData = """
        {"responses": [{}]}
        """.data(using: .utf8)!

        let detector = CloudTextDetector(apiKey: "test-key", networkClient: mockClient)
        let regions = try await detector.detect(in: makeTestImage())

        #expect(regions.isEmpty)
    }

    @Test("Caches response for CloudTextRecognizer reuse")
    func cachesResponse() async throws {
        let mockClient = MockNetworkClient()
        mockClient.responseData = """
        {
            "responses": [{
                "textAnnotations": [
                    {"description": "全文", "boundingPoly": {"vertices": [{"x":0,"y":0},{"x":100,"y":0},{"x":100,"y":50},{"x":0,"y":50}]}},
                    {"description": "テスト", "boundingPoly": {"vertices": [{"x":10,"y":10},{"x":50,"y":10},{"x":50,"y":30},{"x":10,"y":30}]}}
                ]
            }]
        }
        """.data(using: .utf8)!

        let detector = CloudTextDetector(apiKey: "test-key", networkClient: mockClient)
        _ = try await detector.detect(in: makeTestImage())

        let cached = detector.cachedAnnotations
        #expect(cached != nil)
        #expect(cached!.count == 2)
    }
}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd Packages/TranslationPipeline && swift test --filter CloudTextDetectorTests`
Expected: FAIL — `CloudTextDetector` not defined.

- [ ] **Step 3: Implement CloudTextDetector**

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Detection/CloudTextDetector.swift
import Foundation
import CoreGraphics

public final class CloudTextDetector: TextDetector, @unchecked Sendable {
    private let apiKey: String
    private let networkClient: any NetworkClient
    private var _cachedAnnotations: [VisionAnnotation]?

    public var cachedAnnotations: [VisionAnnotation]? { _cachedAnnotations }

    public init(apiKey: String, networkClient: any NetworkClient = URLSession.shared) {
        self.apiKey = apiKey
        self.networkClient = networkClient
    }

    public func detect(in image: CGImage) async throws -> [TextRegion] {
        let base64Image = encodeImageToBase64(image)

        var request = URLRequest(url: URL(string: "https://vision.googleapis.com/v1/images:annotate?key=\(apiKey)")!)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")

        let body: [String: Any] = [
            "requests": [[
                "image": ["content": base64Image],
                "features": [["type": "TEXT_DETECTION"]]
            ]]
        ]
        request.httpBody = try JSONSerialization.data(withJSONObject: body)

        let (data, _) = try await networkClient.data(for: request)
        let response = try JSONDecoder().decode(VisionResponse.self, from: data)

        guard let annotations = response.responses.first?.textAnnotations, !annotations.isEmpty else {
            _cachedAnnotations = nil
            return []
        }

        _cachedAnnotations = annotations

        // First annotation is the full-page text summary — skip it
        return annotations.dropFirst().map { annotation in
            let vertices = annotation.boundingPoly.vertices
            let xs = vertices.map(\.x)
            let ys = vertices.map(\.y)
            let minX = xs.min() ?? 0
            let minY = ys.min() ?? 0
            let maxX = xs.max() ?? 0
            let maxY = ys.max() ?? 0

            return TextRegion(
                boundingBox: CGRect(x: minX, y: minY, width: maxX - minX, height: maxY - minY),
                contour: vertices.map { CGPoint(x: $0.x, y: $0.y) },
                type: .bubble
            )
        }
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

private struct VisionResponse: Decodable {
    let responses: [AnnotateImageResponse]

    struct AnnotateImageResponse: Decodable {
        let textAnnotations: [VisionAnnotation]?
    }
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd Packages/TranslationPipeline && swift test --filter CloudTextDetectorTests`
Expected: All 3 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add Packages/TranslationPipeline/Sources/TranslationPipeline/Detection/CloudTextDetector.swift Packages/TranslationPipeline/Tests/TranslationPipelineTests/CloudTextDetectorTests.swift
git commit -m "feat: add Google Cloud Vision text detector with response caching"
```

---

### Task 8: Cloud Text Recognizer (Google Cloud Vision — reuses cached response)

**Files:**
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/OCR/CloudTextRecognizer.swift`
- Create: `Packages/TranslationPipeline/Tests/TranslationPipelineTests/CloudTextRecognizerTests.swift`

- [ ] **Step 1: Write failing test**

```swift
// Packages/TranslationPipeline/Tests/TranslationPipelineTests/CloudTextRecognizerTests.swift
import Testing
import Foundation
import CoreGraphics
@testable import TranslationPipeline

@Suite("CloudTextRecognizer")
struct CloudTextRecognizerTests {

    @Test("Matches cached annotations to detected regions by bounding box overlap")
    func matchesCachedAnnotations() async throws {
        let mockClient = MockNetworkClient()
        mockClient.responseData = """
        {
            "responses": [{
                "textAnnotations": [
                    {"description": "こんにちは ありがとう", "boundingPoly": {"vertices": [{"x":0,"y":0},{"x":200,"y":0},{"x":200,"y":100},{"x":0,"y":100}]}},
                    {"description": "こんにちは", "boundingPoly": {"vertices": [{"x":10,"y":10},{"x":90,"y":10},{"x":90,"y":40},{"x":10,"y":40}]}},
                    {"description": "ありがとう", "boundingPoly": {"vertices": [{"x":110,"y":10},{"x":190,"y":10},{"x":190,"y":40},{"x":110,"y":40}]}}
                ]
            }]
        }
        """.data(using: .utf8)!

        let detector = CloudTextDetector(apiKey: "test-key", networkClient: mockClient)
        let testImage = makeTestImage(width: 200, height: 100)
        let regions = try await detector.detect(in: testImage)

        let recognizer = CloudTextRecognizer(detector: detector)
        let results = try await recognizer.recognize(regions: regions, in: testImage)

        #expect(results.count == 2)
        #expect(results[0].japaneseText == "こんにちは")
        #expect(results[1].japaneseText == "ありがとう")
        #expect(results[0].confidence == 1.0)
    }

    @Test("Returns empty when no regions provided")
    func emptyRegions() async throws {
        let mockClient = MockNetworkClient()
        let detector = CloudTextDetector(apiKey: "test-key", networkClient: mockClient)
        let recognizer = CloudTextRecognizer(detector: detector)
        let results = try await recognizer.recognize(regions: [], in: makeTestImage())

        #expect(results.isEmpty)
    }
}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd Packages/TranslationPipeline && swift test --filter CloudTextRecognizerTests`
Expected: FAIL — `CloudTextRecognizer` not defined.

- [ ] **Step 3: Implement CloudTextRecognizer**

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/OCR/CloudTextRecognizer.swift
import CoreGraphics

public final class CloudTextRecognizer: TextRecognizer, @unchecked Sendable {
    private let detector: CloudTextDetector

    public init(detector: CloudTextDetector) {
        self.detector = detector
    }

    public func recognize(regions: [TextRegion], in image: CGImage) async throws -> [RecognizedText] {
        guard let annotations = detector.cachedAnnotations, annotations.count > 1 else {
            return regions.map { RecognizedText(region: $0, japaneseText: "", confidence: 0) }
        }

        let wordAnnotations = Array(annotations.dropFirst())

        return regions.map { region in
            let matchedText = wordAnnotations
                .filter { annotation in
                    let vertices = annotation.boundingPoly.vertices
                    let xs = vertices.map(\.x)
                    let ys = vertices.map(\.y)
                    let annotationRect = CGRect(
                        x: xs.min() ?? 0, y: ys.min() ?? 0,
                        width: (xs.max() ?? 0) - (xs.min() ?? 0),
                        height: (ys.max() ?? 0) - (ys.min() ?? 0)
                    )
                    return region.boundingBox.intersects(annotationRect)
                }
                .map(\.description)
                .joined(separator: "")

            return RecognizedText(region: region, japaneseText: matchedText, confidence: 1.0)
        }
    }
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd Packages/TranslationPipeline && swift test --filter CloudTextRecognizerTests`
Expected: All 2 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add Packages/TranslationPipeline/Sources/TranslationPipeline/OCR/CloudTextRecognizer.swift Packages/TranslationPipeline/Tests/TranslationPipelineTests/CloudTextRecognizerTests.swift
git commit -m "feat: add Cloud Vision OCR recognizer reusing cached detector response"
```

---

### Task 9: Cloud Inpainter

**Files:**
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Inpainting/CloudInpainter.swift`
- Create: `Packages/TranslationPipeline/Tests/TranslationPipelineTests/CloudInpainterTests.swift`

- [ ] **Step 1: Write failing test**

```swift
// Packages/TranslationPipeline/Tests/TranslationPipelineTests/CloudInpainterTests.swift
import Testing
import Foundation
import CoreGraphics
@testable import TranslationPipeline

@Suite("CloudInpainter")
struct CloudInpainterTests {

    @Test("Sends image and mask to inpainting API and returns result image")
    func inpaintsImage() async throws {
        let testImage = makeTestImage()

        // Create a minimal valid PNG for the response
        let pngData = createMinimalPNG()

        let mockClient = MockNetworkClient()
        mockClient.responseData = pngData

        let inpainter = CloudInpainter(apiKey: "test-key", networkClient: mockClient)
        let region = TextRegion(
            boundingBox: CGRect(x: 10, y: 10, width: 30, height: 20),
            contour: [], type: .bubble
        )

        let result = try await inpainter.inpaint(image: testImage, regions: [region])
        #expect(result.width > 0)
        #expect(result.height > 0)
    }

    @Test("Returns original image when no regions to inpaint")
    func noRegions() async throws {
        let testImage = makeTestImage(width: 50, height: 50)
        let mockClient = MockNetworkClient()
        let inpainter = CloudInpainter(apiKey: "test-key", networkClient: mockClient)

        let result = try await inpainter.inpaint(image: testImage, regions: [])
        #expect(result.width == 50)
        #expect(result.height == 50)
    }

    @Test("Request includes authorization header")
    func sendsAuthHeader() async throws {
        let pngData = createMinimalPNG()
        let mockClient = MockNetworkClient()
        mockClient.responseData = pngData

        let inpainter = CloudInpainter(apiKey: "my-stability-key", networkClient: mockClient)
        let region = TextRegion(boundingBox: CGRect(x: 0, y: 0, width: 10, height: 10), contour: [], type: .bubble)
        _ = try await inpainter.inpaint(image: makeTestImage(), regions: [region])

        #expect(mockClient.lastRequest?.value(forHTTPHeaderField: "Authorization") == "Bearer my-stability-key")
    }
}

private func createMinimalPNG() -> Data {
    let image = makeTestImage(width: 10, height: 10)
    let mutableData = NSMutableData()
    let dest = CGImageDestinationCreateWithData(mutableData, "public.png" as CFString, 1, nil)!
    CGImageDestinationAddImage(dest, image, nil)
    CGImageDestinationFinalize(dest)
    return mutableData as Data
}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd Packages/TranslationPipeline && swift test --filter CloudInpainterTests`
Expected: FAIL — `CloudInpainter` not defined.

- [ ] **Step 3: Implement CloudInpainter**

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Inpainting/CloudInpainter.swift
import Foundation
import CoreGraphics
import ImageIO

public final class CloudInpainter: ImageInpainter, @unchecked Sendable {
    private let apiKey: String
    private let networkClient: any NetworkClient

    public init(apiKey: String, networkClient: any NetworkClient = URLSession.shared) {
        self.apiKey = apiKey
        self.networkClient = networkClient
    }

    public func inpaint(image: CGImage, regions: [TextRegion]) async throws -> CGImage {
        if regions.isEmpty { return image }

        let boundary = UUID().uuidString
        let imageData = encodeImageToPNG(image)
        let maskData = createMask(for: regions, width: image.width, height: image.height)

        var request = URLRequest(url: URL(string: "https://api.stability.ai/v2beta/stable-image/edit/erase")!)
        request.httpMethod = "POST"
        request.setValue("Bearer \(apiKey)", forHTTPHeaderField: "Authorization")
        request.setValue("image/png", forHTTPHeaderField: "Accept")
        request.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")

        var body = Data()
        body.appendMultipart(boundary: boundary, name: "image", filename: "image.png", mimeType: "image/png", data: imageData)
        body.appendMultipart(boundary: boundary, name: "mask", filename: "mask.png", mimeType: "image/png", data: maskData)
        body.append("--\(boundary)--\r\n".data(using: .utf8)!)
        request.httpBody = body

        let (data, _) = try await networkClient.data(for: request)

        guard let provider = CGDataProvider(data: data as CFData),
              let resultImage = CGImage(
                  pngDataProviderSource: provider,
                  decode: nil, shouldInterpolate: true,
                  intent: .defaultIntent
              ) else {
            throw InpaintingError.invalidResponse
        }

        return resultImage
    }

    private func createMask(for regions: [TextRegion], width: Int, height: Int) -> Data {
        let colorSpace = CGColorSpaceCreateDeviceGray()
        let context = CGContext(
            data: nil, width: width, height: height,
            bitsPerComponent: 8, bytesPerRow: width,
            space: colorSpace, bitmapInfo: 0
        )!

        context.setFillColor(gray: 0, alpha: 1)
        context.fill(CGRect(x: 0, y: 0, width: width, height: height))

        context.setFillColor(gray: 1, alpha: 1)
        for region in regions {
            let flippedRect = CGRect(
                x: region.boundingBox.origin.x,
                y: CGFloat(height) - region.boundingBox.origin.y - region.boundingBox.height,
                width: region.boundingBox.width,
                height: region.boundingBox.height
            )
            context.fill(flippedRect)
        }

        let maskImage = context.makeImage()!
        let mutableData = NSMutableData()
        let dest = CGImageDestinationCreateWithData(mutableData, "public.png" as CFString, 1, nil)!
        CGImageDestinationAddImage(dest, maskImage, nil)
        CGImageDestinationFinalize(dest)
        return mutableData as Data
    }

    private func encodeImageToPNG(_ image: CGImage) -> Data {
        let mutableData = NSMutableData()
        let dest = CGImageDestinationCreateWithData(mutableData, "public.png" as CFString, 1, nil)!
        CGImageDestinationAddImage(dest, image, nil)
        CGImageDestinationFinalize(dest)
        return mutableData as Data
    }
}

private extension Data {
    mutating func appendMultipart(boundary: String, name: String, filename: String, mimeType: String, data: Data) {
        append("--\(boundary)\r\n".data(using: .utf8)!)
        append("Content-Disposition: form-data; name=\"\(name)\"; filename=\"\(filename)\"\r\n".data(using: .utf8)!)
        append("Content-Type: \(mimeType)\r\n\r\n".data(using: .utf8)!)
        append(data)
        append("\r\n".data(using: .utf8)!)
    }
}

enum InpaintingError: Error {
    case invalidResponse
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd Packages/TranslationPipeline && swift test --filter CloudInpainterTests`
Expected: All 3 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add Packages/TranslationPipeline/Sources/TranslationPipeline/Inpainting/CloudInpainter.swift Packages/TranslationPipeline/Tests/TranslationPipelineTests/CloudInpainterTests.swift
git commit -m "feat: add Stability AI cloud inpainting client with mask generation"
```

---

### Task 10: Typesetting Engine

**Files:**
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Typesetting/BubbleTypesetter.swift`
- Create: `Packages/TranslationPipeline/Tests/TranslationPipelineTests/BubbleTypesetterTests.swift`

- [ ] **Step 1: Write failing tests**

```swift
// Packages/TranslationPipeline/Tests/TranslationPipelineTests/BubbleTypesetterTests.swift
import Testing
import CoreGraphics
import CoreText
@testable import TranslationPipeline

@Suite("BubbleTypesetter")
struct BubbleTypesetterTests {

    private func makeTranslatedText(_ english: String, regionType: RegionType = .bubble) -> TranslatedText {
        let region = TextRegion(
            boundingBox: CGRect(x: 20, y: 20, width: 160, height: 80),
            contour: [
                CGPoint(x: 20, y: 20), CGPoint(x: 180, y: 20),
                CGPoint(x: 180, y: 100), CGPoint(x: 20, y: 100)
            ],
            type: regionType
        )
        let recognized = RecognizedText(region: region, japaneseText: "テスト", confidence: 0.99)
        return TranslatedText(original: recognized, englishText: english)
    }

    @Test("Typesets text onto image and returns modified image")
    func typesetsText() async throws {
        let image = makeTestImage(width: 200, height: 200)
        let text = makeTranslatedText("Hello world")
        let typesetter = BubbleTypesetter()

        let result = try await typesetter.typeset(
            texts: [text], onto: image,
            regions: [text.original.region]
        )

        #expect(result.width == 200)
        #expect(result.height == 200)
    }

    @Test("Returns unmodified image when no texts provided")
    func emptyTexts() async throws {
        let image = makeTestImage(width: 100, height: 100)
        let typesetter = BubbleTypesetter()

        let result = try await typesetter.typeset(texts: [], onto: image, regions: [])
        #expect(result.width == 100)
        #expect(result.height == 100)
    }

    @Test("Calculates fitting font size for given region")
    func fontSizeFitting() {
        let typesetter = BubbleTypesetter()
        let region = TextRegion(
            boundingBox: CGRect(x: 0, y: 0, width: 100, height: 50),
            contour: [
                CGPoint(x: 0, y: 0), CGPoint(x: 100, y: 0),
                CGPoint(x: 100, y: 50), CGPoint(x: 0, y: 50)
            ],
            type: .bubble
        )

        let fontSize = typesetter.fittingFontSize(for: "Hi", in: region, maxSize: 36, minSize: 8)
        #expect(fontSize >= 8)
        #expect(fontSize <= 36)
    }

    @Test("Returns minimum font size for text that cannot fit")
    func textTooLongForRegion() {
        let typesetter = BubbleTypesetter()
        let tinyRegion = TextRegion(
            boundingBox: CGRect(x: 0, y: 0, width: 20, height: 10),
            contour: [
                CGPoint(x: 0, y: 0), CGPoint(x: 20, y: 0),
                CGPoint(x: 20, y: 10), CGPoint(x: 0, y: 10)
            ],
            type: .bubble
        )

        let fontSize = typesetter.fittingFontSize(
            for: "This is a very long sentence that will never fit in this tiny region",
            in: tinyRegion, maxSize: 36, minSize: 8
        )
        #expect(fontSize == 8)
    }
}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd Packages/TranslationPipeline && swift test --filter BubbleTypesetterTests`
Expected: FAIL — `BubbleTypesetter` not defined.

- [ ] **Step 3: Implement BubbleTypesetter**

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Typesetting/BubbleTypesetter.swift
import CoreGraphics
import CoreText
import Foundation

public final class BubbleTypesetter: TextTypesetter, @unchecked Sendable {
    private let defaultMaxFontSize: CGFloat = 36
    private let defaultMinFontSize: CGFloat = 8
    private let padding: CGFloat = 6

    public init() {}

    public func typeset(texts: [TranslatedText], onto image: CGImage, regions: [TextRegion]) async throws -> CGImage {
        if texts.isEmpty { return image }

        let width = image.width
        let height = image.height
        let colorSpace = CGColorSpaceCreateDeviceRGB()
        guard let context = CGContext(
            data: nil, width: width, height: height,
            bitsPerComponent: 8, bytesPerRow: width * 4,
            space: colorSpace,
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        ) else {
            return image
        }

        context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))

        for text in texts {
            let region = text.original.region
            let fontName = fontNameForRegion(region.type)
            let fontSize = fittingFontSize(
                for: text.englishText,
                in: region,
                maxSize: defaultMaxFontSize,
                minSize: defaultMinFontSize
            )

            let insetRect = region.boundingBox.insetBy(dx: padding, dy: padding)
            let flippedRect = CGRect(
                x: insetRect.origin.x,
                y: CGFloat(height) - insetRect.origin.y - insetRect.height,
                width: insetRect.width,
                height: insetRect.height
            )

            let font = CTFontCreateWithName(fontName as CFString, fontSize, nil)
            let strokeAttributes: [NSAttributedString.Key: Any] = [
                .font: font,
                .foregroundColor: CGColor(gray: 1, alpha: 1),
                .strokeColor: CGColor(gray: 0, alpha: 1),
                .strokeWidth: NSNumber(value: -3.0),
                .paragraphStyle: centeredParagraphStyle()
            ]

            let attrString = NSAttributedString(string: text.englishText, attributes: strokeAttributes)
            let framesetter = CTFramesetterCreateWithAttributedString(attrString)
            let textSize = CTFramesetterSuggestFrameSizeWithConstraints(
                framesetter, CFRange(location: 0, length: 0),
                nil, flippedRect.size, nil
            )

            let textRect = CGRect(
                x: flippedRect.midX - textSize.width / 2,
                y: flippedRect.midY - textSize.height / 2,
                width: textSize.width,
                height: textSize.height
            )

            let path = CGPath(rect: textRect, transform: nil)
            let frame = CTFramesetterCreateFrame(framesetter, CFRange(location: 0, length: 0), path, nil)

            context.saveGState()
            CTFrameDraw(frame, context)
            context.restoreGState()
        }

        return context.makeImage() ?? image
    }

    public func fittingFontSize(for text: String, in region: TextRegion, maxSize: CGFloat, minSize: CGFloat) -> CGFloat {
        let insetRect = region.boundingBox.insetBy(dx: padding, dy: padding)
        guard insetRect.width > 0, insetRect.height > 0 else { return minSize }

        var lo = minSize
        var hi = maxSize
        var bestSize = minSize

        while hi - lo > 0.5 {
            let mid = (lo + hi) / 2
            let font = CTFontCreateWithName(fontNameForRegion(region.type) as CFString, mid, nil)
            let attrs: [NSAttributedString.Key: Any] = [
                .font: font,
                .paragraphStyle: centeredParagraphStyle()
            ]
            let attrString = NSAttributedString(string: text, attributes: attrs)
            let framesetter = CTFramesetterCreateWithAttributedString(attrString)
            let size = CTFramesetterSuggestFrameSizeWithConstraints(
                framesetter, CFRange(location: 0, length: 0),
                nil, CGSize(width: insetRect.width, height: .greatestFiniteMagnitude), nil
            )

            if size.width <= insetRect.width && size.height <= insetRect.height {
                bestSize = mid
                lo = mid + 0.5
            } else {
                hi = mid - 0.5
            }
        }

        return bestSize
    }

    private func fontNameForRegion(_ type: RegionType) -> String {
        switch type {
        case .bubble: return "Helvetica-Bold"
        case .caption: return "Helvetica"
        case .sfx: return "Helvetica-BoldOblique"
        }
    }

    private func centeredParagraphStyle() -> NSParagraphStyle {
        let style = NSMutableParagraphStyle()
        style.alignment = .center
        return style
    }
}
```

Note: Using system Helvetica fonts as defaults. Manga-specific fonts (CC Wild Words, etc.) require licensing and can be swapped in later by updating `fontNameForRegion`. The algorithm and rendering are font-agnostic.

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd Packages/TranslationPipeline && swift test --filter BubbleTypesetterTests`
Expected: All 4 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add Packages/TranslationPipeline/Sources/TranslationPipeline/Typesetting/ Packages/TranslationPipeline/Tests/TranslationPipelineTests/BubbleTypesetterTests.swift
git commit -m "feat: add typesetting engine with binary-search font fitting and stroke rendering"
```

---

### Task 11: Local Model Stubs

**Files:**
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Detection/LocalTextDetector.swift`
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/OCR/LocalTextRecognizer.swift`
- Create: `Packages/TranslationPipeline/Sources/TranslationPipeline/Inpainting/LocalInpainter.swift`

These stubs conform to the protocols and are placeholders until CoreML model files are converted and bundled. They return empty results so the app compiles and can be configured with local implementations selected — the user sees "no text detected" rather than a crash.

- [ ] **Step 1: Write local stubs**

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Detection/LocalTextDetector.swift
import CoreGraphics

public final class LocalTextDetector: TextDetector, Sendable {
    public init() {}

    public func detect(in image: CGImage) async throws -> [TextRegion] {
        // Requires comic-text-detector CoreML model — not yet bundled
        throw LocalModelError.modelNotAvailable("comic-text-detector")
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

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/OCR/LocalTextRecognizer.swift
import CoreGraphics

public final class LocalTextRecognizer: TextRecognizer, Sendable {
    public init() {}

    public func recognize(regions: [TextRegion], in image: CGImage) async throws -> [RecognizedText] {
        throw LocalModelError.modelNotAvailable("manga-ocr")
    }
}
```

```swift
// Packages/TranslationPipeline/Sources/TranslationPipeline/Inpainting/LocalInpainter.swift
import CoreGraphics

public final class LocalInpainter: ImageInpainter, Sendable {
    public init() {}

    public func inpaint(image: CGImage, regions: [TextRegion]) async throws -> CGImage {
        throw LocalModelError.modelNotAvailable("lama-inpainter")
    }
}
```

- [ ] **Step 2: Verify package builds**

Run: `cd Packages/TranslationPipeline && swift build`
Expected: Build succeeds.

- [ ] **Step 3: Commit**

```bash
git add Packages/TranslationPipeline/Sources/TranslationPipeline/Detection/LocalTextDetector.swift Packages/TranslationPipeline/Sources/TranslationPipeline/OCR/LocalTextRecognizer.swift Packages/TranslationPipeline/Sources/TranslationPipeline/Inpainting/LocalInpainter.swift
git commit -m "feat: add local model stubs for CoreML implementations (detection, OCR, inpainting)"
```

---

### Task 12: Run Full Package Test Suite

- [ ] **Step 1: Run all tests**

Run: `cd Packages/TranslationPipeline && swift test`
Expected: All tests pass (ModelTests: 3, PipelineTests: 2, DeepLTranslatorTests: 4, CloudTextDetectorTests: 3, CloudTextRecognizerTests: 2, CloudInpainterTests: 3, BubbleTypesetterTests: 4 — 21 total).

- [ ] **Step 2: Fix any failures before proceeding to Phase 3**

---

## Phase 3: macOS App

### Task 13: Xcode Project & App Shell

**Files:**
- Create: `MangaTranslatorMac/MangaTranslatorApp.swift`
- Create: `MangaTranslatorMac/Views/MainWorkspaceView.swift`
- Create: `MangaTranslatorMac/ViewModels/WorkspaceViewModel.swift`
- Create: Xcode project referencing the local Swift Package

- [ ] **Step 1: Create Xcode project**

Open Xcode → File → New → Project → macOS → App.
- Product Name: `MangaTranslatorMac`
- Team: your dev team
- Organization Identifier: your identifier
- Interface: SwiftUI
- Language: Swift
- Minimum Deployment: macOS 14.0
- Save in the project root (`MangaTranslator/`)

- [ ] **Step 2: Add TranslationPipeline package dependency**

In Xcode: File → Add Package Dependencies → Add Local → select `Packages/TranslationPipeline`. Add `TranslationPipeline` library to the `MangaTranslatorMac` target.

- [ ] **Step 3: Write WorkspaceViewModel**

```swift
// MangaTranslatorMac/ViewModels/WorkspaceViewModel.swift
import SwiftUI
import CoreGraphics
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
    var regions: [TextRegion] = []
    var recognizedTexts: [RecognizedText] = []
    var translatedTexts: [TranslatedText] = []
    var cleanedImage: CGImage?
    var finalImage: CGImage?
}

enum PipelineStep: Int, CaseIterable {
    case detect, ocr, translate, inpaint, typeset

    var label: String {
        switch self {
        case .detect: return "Detect"
        case .ocr: return "OCR"
        case .translate: return "Translate"
        case .inpaint: return "Inpaint"
        case .typeset: return "Typeset"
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

    private var pipeline: MangaTranslationPipeline?

    var selectedPage: MangaPage? {
        guard let index = selectedPageIndex, pages.indices.contains(index) else { return nil }
        return pages[index]
    }

    var selectedRegion: TextRegion? {
        guard let page = selectedPage,
              let regionIndex = selectedRegionIndex,
              page.regions.indices.contains(regionIndex) else { return nil }
        return page.regions[regionIndex]
    }

    func configure(with pipeline: MangaTranslationPipeline) {
        self.pipeline = pipeline
    }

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

            pages.append(MangaPage(image: image))
        }
        if selectedPageIndex == nil && !pages.isEmpty {
            selectedPageIndex = 0
        }
    }

    func runStep(_ step: PipelineStep) async {
        guard let pageIndex = selectedPageIndex,
              pages.indices.contains(pageIndex),
              let pipeline = pipeline else { return }

        isProcessing = true
        errorMessage = nil
        pages[pageIndex].status = .inProgress

        do {
            switch step {
            case .detect:
                let regions = try await pipeline.configuration.detector.detect(in: pages[pageIndex].image)
                pages[pageIndex].regions = regions

            case .ocr:
                let recognized = try await pipeline.configuration.recognizer.recognize(
                    regions: pages[pageIndex].regions,
                    in: pages[pageIndex].image
                )
                pages[pageIndex].recognizedTexts = recognized

            case .translate:
                let translated = try await pipeline.configuration.translator.translate(
                    texts: pages[pageIndex].recognizedTexts
                )
                pages[pageIndex].translatedTexts = translated

            case .inpaint:
                let cleaned = try await pipeline.configuration.inpainter.inpaint(
                    image: pages[pageIndex].image,
                    regions: pages[pageIndex].regions
                )
                pages[pageIndex].cleanedImage = cleaned

            case .typeset:
                let baseImage = pages[pageIndex].cleanedImage ?? pages[pageIndex].image
                let final = try await pipeline.configuration.typesetter.typeset(
                    texts: pages[pageIndex].translatedTexts,
                    onto: baseImage,
                    regions: pages[pageIndex].regions
                )
                pages[pageIndex].finalImage = final
                pages[pageIndex].status = .translated
            }

            if step.rawValue < PipelineStep.allCases.count - 1 {
                currentStep = PipelineStep(rawValue: step.rawValue + 1)!
            }
        } catch {
            errorMessage = error.localizedDescription
        }

        isProcessing = false
    }

    func runAll() async {
        for step in PipelineStep.allCases {
            await runStep(step)
            if errorMessage != nil { break }
        }
    }
}
```

- [ ] **Step 4: Write MainWorkspaceView (three-panel layout shell)**

```swift
// MangaTranslatorMac/Views/MainWorkspaceView.swift
import SwiftUI
import TranslationPipeline

struct MainWorkspaceView: View {
    @State var viewModel = WorkspaceViewModel()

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
                    RegionInspectorView(viewModel: viewModel)
                        .frame(width: 260)
                }
            }
        }
        .frame(minWidth: 800, minHeight: 600)
        .onAppear {
            configurePipeline()
        }
    }

    private func configurePipeline() {
        // Default to cloud mode — API keys loaded from Keychain later (Task 17)
        let config = PipelineConfiguration(
            detector: LocalTextDetector(),
            recognizer: LocalTextRecognizer(),
            translator: DeepLTranslator(apiKey: ""),
            inpainter: LocalInpainter(),
            typesetter: BubbleTypesetter()
        )
        viewModel.configure(with: MangaTranslationPipeline(configuration: config))
    }
}
```

- [ ] **Step 5: Write MangaTranslatorApp entry point**

```swift
// MangaTranslatorMac/MangaTranslatorApp.swift
import SwiftUI

@main
struct MangaTranslatorApp: App {
    var body: some Scene {
        WindowGroup {
            MainWorkspaceView()
        }
        .windowStyle(.titleBar)

        Settings {
            SettingsView()
        }
    }
}
```

Create placeholder `SettingsView.swift`:

```swift
// MangaTranslatorMac/Views/SettingsView.swift
import SwiftUI

struct SettingsView: View {
    var body: some View {
        Text("Settings")
            .frame(width: 400, height: 300)
    }
}
```

- [ ] **Step 6: Build and run — verify empty three-panel window appears**

Run: Build and run in Xcode (Cmd+R).
Expected: App launches with an empty three-panel layout. No functionality yet — just the shell.

- [ ] **Step 7: Commit**

```bash
git add MangaTranslatorMac/ MangaTranslator.xcodeproj/
git commit -m "feat: add macOS app shell with three-panel workspace layout"
```

---

### Task 14: Page List Sidebar

**Files:**
- Create: `MangaTranslatorMac/Views/PageListSidebar.swift`

- [ ] **Step 1: Implement PageListSidebar**

```swift
// MangaTranslatorMac/Views/PageListSidebar.swift
import SwiftUI
import UniformTypeIdentifiers

struct PageListSidebar: View {
    @Bindable var viewModel: WorkspaceViewModel
    @State private var isTargeted = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("Pages")
                    .font(.headline)
                Spacer()
                Button(action: openFileDialog) {
                    Image(systemName: "plus")
                }
                .buttonStyle(.borderless)
            }
            .padding(12)

            Divider()

            if viewModel.pages.isEmpty {
                VStack {
                    Spacer()
                    Text("Drop manga pages here")
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                    Spacer()
                }
                .frame(maxWidth: .infinity)
            } else {
                ScrollView {
                    LazyVStack(spacing: 8) {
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
                        }
                    }
                    .padding(8)
                }
            }
        }
        .onDrop(of: [.fileURL], isTargeted: $isTargeted) { providers in
            handleDrop(providers)
            return true
        }
        .overlay {
            if isTargeted {
                RoundedRectangle(cornerRadius: 8)
                    .stroke(Color.accentColor, lineWidth: 2)
            }
        }
    }

    private func openFileDialog() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = true
        panel.allowedContentTypes = [.png, .jpeg, .webP]
        if panel.runModal() == .OK {
            viewModel.importImages(from: panel.urls)
        }
    }

    private func handleDrop(_ providers: [NSItemProvider]) {
        for provider in providers {
            provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { data, _ in
                guard let data = data as? Data,
                      let url = URL(dataRepresentation: data, relativeTo: nil) else { return }
                Task { @MainActor in
                    viewModel.importImages(from: [url])
                }
            }
        }
    }
}

private struct PageThumbnail: View {
    let page: MangaPage
    let index: Int
    let isSelected: Bool

    var body: some View {
        VStack(spacing: 4) {
            Image(decorative: page.image, scale: 1.0)
                .resizable()
                .aspectRatio(contentMode: .fit)
                .frame(height: 100)
                .clipShape(RoundedRectangle(cornerRadius: 4))

            Text("Page \(index + 1)")
                .font(.caption2)

            Text(statusLabel)
                .font(.caption2)
                .foregroundStyle(statusColor)
        }
        .padding(6)
        .background(isSelected ? Color.accentColor.opacity(0.15) : Color.clear)
        .clipShape(RoundedRectangle(cornerRadius: 6))
        .overlay(
            RoundedRectangle(cornerRadius: 6)
                .stroke(isSelected ? Color.accentColor : Color.clear, lineWidth: 1)
        )
    }

    private var statusLabel: String {
        switch page.status {
        case .pending: return "Pending"
        case .inProgress: return "In Progress"
        case .translated: return "Translated"
        }
    }

    private var statusColor: Color {
        switch page.status {
        case .pending: return .secondary
        case .inProgress: return .orange
        case .translated: return .green
        }
    }
}
```

- [ ] **Step 2: Build and run — verify page import via drag-and-drop and file dialog**

Run: Build and run. Drag a PNG/JPEG image onto the sidebar, or click `+`.
Expected: Page appears as a thumbnail with "Pending" status. Clicking selects it.

- [ ] **Step 3: Commit**

```bash
git add MangaTranslatorMac/Views/PageListSidebar.swift
git commit -m "feat: add page list sidebar with drag-and-drop import"
```

---

### Task 15: Canvas View

**Files:**
- Create: `MangaTranslatorMac/Views/CanvasView.swift`

- [ ] **Step 1: Implement CanvasView with region overlays**

```swift
// MangaTranslatorMac/Views/CanvasView.swift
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

- [ ] **Step 2: Build and run — verify canvas displays imported page with region overlays**

Run: Build and run. Import a page, then (since detect hasn't run yet) verify the image displays centered. Once detection runs (Task 14's toolbar), overlays should appear.
Expected: Image displays, zoom/pan gestures work.

- [ ] **Step 3: Commit**

```bash
git add MangaTranslatorMac/Views/CanvasView.swift
git commit -m "feat: add canvas view with region overlays and zoom/pan"
```

---

### Task 16: Region Inspector

**Files:**
- Create: `MangaTranslatorMac/Views/RegionInspectorView.swift`

- [ ] **Step 1: Implement RegionInspectorView**

```swift
// MangaTranslatorMac/Views/RegionInspectorView.swift
import SwiftUI
import TranslationPipeline

struct RegionInspectorView: View {
    @Bindable var viewModel: WorkspaceViewModel

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Region Inspector")
                .font(.headline)
                .padding(12)

            Divider()

            if let page = viewModel.selectedPage,
               let regionIndex = viewModel.selectedRegionIndex,
               page.regions.indices.contains(regionIndex) {

                let region = page.regions[regionIndex]

                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        regionHeader(region, index: regionIndex)

                        if let recognized = page.recognizedTexts.first(where: { $0.region == region }) {
                            japaneseSection(recognized)
                        }

                        if let translatedIndex = page.translatedTexts.firstIndex(where: { $0.original.region == region }) {
                            translationSection(pageIndex: viewModel.selectedPageIndex!, textIndex: translatedIndex)
                        }

                        if !page.translatedTexts.isEmpty {
                            typesetSection()
                        }
                    }
                    .padding(12)
                }
            } else {
                VStack {
                    Spacer()
                    Text("Select a region on the canvas")
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                    Spacer()
                }
                .frame(maxWidth: .infinity)
            }
        }
        .background(Color(nsColor: .controlBackgroundColor))
    }

    private func regionHeader(_ region: TextRegion, index: Int) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Region \(index + 1) — \(region.type.label)")
                .font(.subheadline.bold())
            Text("\(Int(region.boundingBox.width))×\(Int(region.boundingBox.height)) at (\(Int(region.boundingBox.origin.x)), \(Int(region.boundingBox.origin.y)))")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private func japaneseSection(_ recognized: RecognizedText) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("Japanese", systemImage: "character.ja")
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            Text(recognized.japaneseText)
                .font(.body)
                .padding(8)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color(nsColor: .textBackgroundColor))
                .clipShape(RoundedRectangle(cornerRadius: 6))

            HStack {
                Text("Confidence")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Text(String(format: "%.1f%%", recognized.confidence * 100))
                    .font(.caption.bold())
                    .foregroundStyle(recognized.confidence > 0.8 ? .green : .orange)
            }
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
            .lineLimit(3...6)
        }
    }

    private func typesetSection() -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Label("Typeset Options", systemImage: "textformat")
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            LabeledContent("Font") {
                Text("Helvetica Bold")
                    .font(.caption)
            }
            LabeledContent("Size") {
                Text("Auto")
                    .font(.caption)
            }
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

- [ ] **Step 2: Build and run — verify inspector shows region details when selected**

Run: Build and run. Import a page, run detection, click a region on the canvas.
Expected: Inspector shows region info, Japanese text, English translation (editable), and typeset options.

- [ ] **Step 3: Commit**

```bash
git add MangaTranslatorMac/Views/RegionInspectorView.swift
git commit -m "feat: add region inspector with editable translations and typeset options"
```

---

### Task 17: Pipeline Toolbar

**Files:**
- Create: `MangaTranslatorMac/Views/PipelineToolbar.swift`

- [ ] **Step 1: Implement PipelineToolbar**

```swift
// MangaTranslatorMac/Views/PipelineToolbar.swift
import SwiftUI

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
                        .lineLimit(1)
                        .truncationMode(.tail)
                        .frame(maxWidth: 200)
                }

                Button("Run All") {
                    Task { await viewModel.runAll() }
                }
                .buttonStyle(.borderedProminent)
                .tint(.green)
                .disabled(viewModel.isProcessing || viewModel.selectedPage == nil)

                Button("Export") {
                    // Implemented in Task 19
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

        return Button(step.label) {
            Task { await viewModel.runStep(step) }
        }
        .buttonStyle(.bordered)
        .tint(isActive ? .accentColor : (isCompleted ? .accentColor.opacity(0.5) : nil))
        .disabled(viewModel.isProcessing || viewModel.selectedPage == nil)
        .overlay {
            if viewModel.isProcessing && step == viewModel.currentStep {
                ProgressView()
                    .scaleEffect(0.6)
            }
        }
    }
}
```

- [ ] **Step 2: Build and run — verify toolbar shows pipeline steps and Run All button**

Run: Build and run. Import a page. Click "Detect" — it should call the detector (will show error if using local stub without model).
Expected: Step buttons appear, clicking them triggers the corresponding pipeline step, "Run All" runs all steps sequentially.

- [ ] **Step 3: Commit**

```bash
git add MangaTranslatorMac/Views/PipelineToolbar.swift
git commit -m "feat: add pipeline toolbar with step-by-step and Run All controls"
```

---

## Phase 4: Persistence & Export

### Task 18: Project Persistence

**Files:**
- Create: `MangaTranslatorMac/Services/ProjectManager.swift`

- [ ] **Step 1: Write failing test**

```swift
// Create a test file in the Xcode test target
// MangaTranslatorMacTests/ProjectManagerTests.swift
import Testing
import Foundation
@testable import MangaTranslatorMac

@Suite("ProjectManager")
struct ProjectManagerTests {

    @Test("Saves and loads project manifest")
    func roundTripManifest() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let manifest = ProjectManifest(
            name: "Test Project",
            pageCount: 3,
            pages: [
                PageManifest(filename: "page_001.png", status: "pending"),
                PageManifest(filename: "page_002.png", status: "translated"),
                PageManifest(filename: "page_003.png", status: "pending")
            ]
        )

        let manager = ProjectManager()
        try manager.saveManifest(manifest, to: tempDir)

        let loaded = try manager.loadManifest(from: tempDir)
        #expect(loaded.name == "Test Project")
        #expect(loaded.pages.count == 3)
        #expect(loaded.pages[1].status == "translated")
    }
}
```

- [ ] **Step 2: Run test to verify it fails**

Run: Build and test in Xcode (Cmd+U).
Expected: FAIL — `ProjectManager`, `ProjectManifest` not defined.

- [ ] **Step 3: Implement ProjectManager**

```swift
// MangaTranslatorMac/Services/ProjectManager.swift
import Foundation
import CoreGraphics
import ImageIO

struct ProjectManifest: Codable {
    var name: String
    var pageCount: Int
    var pages: [PageManifest]
}

struct PageManifest: Codable {
    var filename: String
    var status: String
    var regionsFile: String?
    var translationsFile: String?
}

final class ProjectManager {
    private let manifestFilename = "project.json"

    func saveProject(_ pages: [MangaPage], name: String, to directory: URL) throws {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)

        let imagesDir = directory.appendingPathComponent("images")
        try FileManager.default.createDirectory(at: imagesDir, withIntermediateDirectories: true)

        var pageManifests: [PageManifest] = []

        for (index, page) in pages.enumerated() {
            let filename = String(format: "page_%03d.png", index + 1)
            let imageURL = imagesDir.appendingPathComponent(filename)
            try savePNG(page.image, to: imageURL)

            if let finalImage = page.finalImage {
                let translatedFilename = String(format: "page_%03d_translated.png", index + 1)
                let translatedURL = imagesDir.appendingPathComponent(translatedFilename)
                try savePNG(finalImage, to: translatedURL)
            }

            let statusString: String
            switch page.status {
            case .pending: statusString = "pending"
            case .inProgress: statusString = "in_progress"
            case .translated: statusString = "translated"
            }

            pageManifests.append(PageManifest(filename: filename, status: statusString))
        }

        let manifest = ProjectManifest(name: name, pageCount: pages.count, pages: pageManifests)
        try saveManifest(manifest, to: directory)
    }

    func saveManifest(_ manifest: ProjectManifest, to directory: URL) throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let data = try encoder.encode(manifest)
        try data.write(to: directory.appendingPathComponent(manifestFilename))
    }

    func loadManifest(from directory: URL) throws -> ProjectManifest {
        let data = try Data(contentsOf: directory.appendingPathComponent(manifestFilename))
        return try JSONDecoder().decode(ProjectManifest.self, from: data)
    }

    private func savePNG(_ image: CGImage, to url: URL) throws {
        guard let dest = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil) else {
            throw ProjectError.cannotCreateImage
        }
        CGImageDestinationAddImage(dest, image, nil)
        guard CGImageDestinationFinalize(dest) else {
            throw ProjectError.cannotWriteImage
        }
    }
}

enum ProjectError: Error {
    case cannotCreateImage
    case cannotWriteImage
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: Build and test in Xcode (Cmd+U).
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add MangaTranslatorMac/Services/ProjectManager.swift MangaTranslatorMacTests/ProjectManagerTests.swift
git commit -m "feat: add project save/load with JSON manifest and PNG images"
```

---

### Task 19: Export Service

**Files:**
- Create: `MangaTranslatorMac/Services/ExportService.swift`

- [ ] **Step 1: Write failing tests**

```swift
// MangaTranslatorMacTests/ExportServiceTests.swift
import Testing
import Foundation
import CoreGraphics
@testable import MangaTranslatorMac

@Suite("ExportService")
struct ExportServiceTests {

    private func testImage() -> CGImage {
        let colorSpace = CGColorSpaceCreateDeviceRGB()
        let context = CGContext(data: nil, width: 100, height: 100,
                                bitsPerComponent: 8, bytesPerRow: 400,
                                space: colorSpace,
                                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        return context.makeImage()!
    }

    @Test("Exports single page as PNG")
    func exportPNG() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let service = ExportService()
        let outputURL = tempDir.appendingPathComponent("page.png")
        try service.exportPNG(image: testImage(), to: outputURL)

        #expect(FileManager.default.fileExists(atPath: outputURL.path))
    }

    @Test("Exports multiple pages as CBZ archive")
    func exportCBZ() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let service = ExportService()
        let outputURL = tempDir.appendingPathComponent("manga.cbz")
        try service.exportCBZ(images: [testImage(), testImage()], to: outputURL)

        #expect(FileManager.default.fileExists(atPath: outputURL.path))
        let data = try Data(contentsOf: outputURL)
        #expect(data.count > 0)
    }

    @Test("Exports pages as PDF")
    func exportPDF() throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        let service = ExportService()
        let outputURL = tempDir.appendingPathComponent("manga.pdf")
        try service.exportPDF(images: [testImage(), testImage()], to: outputURL)

        #expect(FileManager.default.fileExists(atPath: outputURL.path))
    }
}
```

- [ ] **Step 2: Run test to verify it fails**

Run: Build and test in Xcode (Cmd+U).
Expected: FAIL — `ExportService` not defined.

- [ ] **Step 3: Implement ExportService**

```swift
// MangaTranslatorMac/Services/ExportService.swift
import Foundation
import CoreGraphics
import ImageIO
import Compression

final class ExportService {

    func exportPNG(image: CGImage, to url: URL) throws {
        guard let dest = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil) else {
            throw ExportError.cannotCreateDestination
        }
        CGImageDestinationAddImage(dest, image, nil)
        guard CGImageDestinationFinalize(dest) else {
            throw ExportError.cannotFinalize
        }
    }

    func exportAllPNGs(images: [CGImage], to directory: URL) throws {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        for (index, image) in images.enumerated() {
            let filename = String(format: "page_%03d.png", index + 1)
            try exportPNG(image: image, to: directory.appendingPathComponent(filename))
        }
    }

    func exportCBZ(images: [CGImage], to url: URL) throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        for (index, image) in images.enumerated() {
            let filename = String(format: "page_%03d.png", index + 1)
            try exportPNG(image: image, to: tempDir.appendingPathComponent(filename))
        }

        let coordinator = NSFileCoordinator()
        var error: NSError?
        coordinator.coordinate(readingItemAt: tempDir, options: [.forUploading], error: &error) { zipURL in
            try? FileManager.default.moveItem(at: zipURL, to: url)
        }
        if let error { throw error }
    }

    func exportPDF(images: [CGImage], to url: URL) throws {
        guard let context = CGContext(url as CFURL, mediaBox: nil, nil) else {
            throw ExportError.cannotCreateDestination
        }

        for image in images {
            var mediaBox = CGRect(x: 0, y: 0, width: image.width, height: image.height)
            context.beginPage(mediaBox: &mediaBox)
            context.draw(image, in: mediaBox)
            context.endPage()
        }

        context.closePDF()
    }
}

enum ExportError: Error {
    case cannotCreateDestination
    case cannotFinalize
}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: Build and test in Xcode (Cmd+U).
Expected: All 3 tests PASS.

- [ ] **Step 5: Wire Export button in PipelineToolbar**

Update the Export button in `MangaTranslatorMac/Views/PipelineToolbar.swift`:

```swift
// Replace the Export button with:
Button("Export") {
    exportCurrentPage()
}
.disabled(viewModel.selectedPage?.finalImage == nil)
```

Add this method to `PipelineToolbar`:

```swift
private func exportCurrentPage() {
    guard let page = viewModel.selectedPage,
          let finalImage = page.finalImage else { return }

    let panel = NSSavePanel()
    panel.allowedContentTypes = [.png, .pdf]
    panel.nameFieldStringValue = "translated_page.png"

    if panel.runModal() == .OK, let url = panel.url {
        let service = ExportService()
        do {
            if url.pathExtension == "pdf" {
                try service.exportPDF(images: [finalImage], to: url)
            } else {
                try service.exportPNG(image: finalImage, to: url)
            }
        } catch {
            viewModel.errorMessage = "Export failed: \(error.localizedDescription)"
        }
    }
}
```

- [ ] **Step 6: Build and run — verify export works**

Run: Build and run. Process a page through the full pipeline, click Export, save as PNG.
Expected: File saves successfully and contains the translated image.

- [ ] **Step 7: Commit**

```bash
git add MangaTranslatorMac/Services/ExportService.swift MangaTranslatorMacTests/ExportServiceTests.swift MangaTranslatorMac/Views/PipelineToolbar.swift
git commit -m "feat: add export service — PNG, CBZ, PDF output"
```

---

### Task 20: Settings & Keychain Integration

**Files:**
- Create: `MangaTranslatorMac/Services/KeychainService.swift`
- Modify: `MangaTranslatorMac/Views/SettingsView.swift`
- Modify: `MangaTranslatorMac/Views/MainWorkspaceView.swift`

- [ ] **Step 1: Implement KeychainService**

```swift
// MangaTranslatorMac/Services/KeychainService.swift
import Foundation
import Security

final class KeychainService {
    private let servicePrefix = "com.mangatranslator"

    enum Key: String {
        case deepLApiKey = "deepl-api-key"
        case googleVisionApiKey = "google-vision-api-key"
        case stabilityApiKey = "stability-api-key"
    }

    func save(key: Key, value: String) throws {
        let data = Data(value.utf8)
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: servicePrefix,
            kSecAttrAccount as String: key.rawValue,
            kSecValueData as String: data
        ]

        SecItemDelete(query as CFDictionary)
        let status = SecItemAdd(query as CFDictionary, nil)
        guard status == errSecSuccess else {
            throw KeychainError.saveFailed(status)
        }
    }

    func load(key: Key) -> String? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: servicePrefix,
            kSecAttrAccount as String: key.rawValue,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne
        ]

        var result: AnyObject?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        guard status == errSecSuccess, let data = result as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    func delete(key: Key) {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: servicePrefix,
            kSecAttrAccount as String: key.rawValue
        ]
        SecItemDelete(query as CFDictionary)
    }
}

enum KeychainError: Error {
    case saveFailed(OSStatus)
}
```

- [ ] **Step 2: Implement SettingsView**

```swift
// MangaTranslatorMac/Views/SettingsView.swift
import SwiftUI

struct SettingsView: View {
    @State private var deepLKey: String = ""
    @State private var visionKey: String = ""
    @State private var stabilityKey: String = ""
    @State private var useLocalInpainting = false
    @State private var saved = false

    private let keychain = KeychainService()

    var body: some View {
        TabView {
            apiKeysTab
                .tabItem { Label("API Keys", systemImage: "key") }
            processingTab
                .tabItem { Label("Processing", systemImage: "cpu") }
        }
        .frame(width: 450, height: 300)
        .onAppear { loadKeys() }
    }

    private var apiKeysTab: some View {
        Form {
            SecureField("DeepL API Key", text: $deepLKey)
            SecureField("Google Cloud Vision Key", text: $visionKey)
            SecureField("Stability AI Key", text: $stabilityKey)

            HStack {
                Spacer()
                if saved {
                    Text("Saved!")
                        .foregroundStyle(.green)
                        .font(.caption)
                }
                Button("Save") { saveKeys() }
                    .buttonStyle(.borderedProminent)
            }
        }
        .padding()
    }

    private var processingTab: some View {
        Form {
            Toggle("Use local inpainting (LaMa)", isOn: $useLocalInpainting)
                .onChange(of: useLocalInpainting) { _, newValue in
                    UserDefaults.standard.set(newValue, forKey: "useLocalInpainting")
                }
            Text("Local inpainting requires the LaMa CoreML model to be installed.")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .padding()
        .onAppear {
            useLocalInpainting = UserDefaults.standard.bool(forKey: "useLocalInpainting")
        }
    }

    private func loadKeys() {
        deepLKey = keychain.load(key: .deepLApiKey) ?? ""
        visionKey = keychain.load(key: .googleVisionApiKey) ?? ""
        stabilityKey = keychain.load(key: .stabilityApiKey) ?? ""
    }

    private func saveKeys() {
        try? keychain.save(key: .deepLApiKey, value: deepLKey)
        try? keychain.save(key: .googleVisionApiKey, value: visionKey)
        try? keychain.save(key: .stabilityApiKey, value: stabilityKey)
        saved = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { saved = false }
    }
}
```

- [ ] **Step 3: Update MainWorkspaceView to load API keys from Keychain**

Replace the `configurePipeline()` method in `MangaTranslatorMac/Views/MainWorkspaceView.swift`:

```swift
private func configurePipeline() {
    let keychain = KeychainService()
    let deepLKey = keychain.load(key: .deepLApiKey) ?? ""
    let visionKey = keychain.load(key: .googleVisionApiKey) ?? ""
    let stabilityKey = keychain.load(key: .stabilityApiKey) ?? ""
    let useLocal = UserDefaults.standard.bool(forKey: "useLocalInpainting")

    let cloudDetector = CloudTextDetector(apiKey: visionKey)
    let config = PipelineConfiguration(
        detector: cloudDetector,
        recognizer: CloudTextRecognizer(detector: cloudDetector),
        translator: DeepLTranslator(apiKey: deepLKey),
        inpainter: useLocal ? LocalInpainter() : CloudInpainter(apiKey: stabilityKey),
        typesetter: BubbleTypesetter()
    )
    viewModel.configure(with: MangaTranslationPipeline(configuration: config))
}
```

- [ ] **Step 4: Add Keychain entitlement**

In `MangaTranslatorMac.entitlements`, ensure the app has:
```xml
<key>keychain-access-groups</key>
<array>
    <string>$(AppIdentifierPrefix)com.mangatranslator</string>
</array>
```

- [ ] **Step 5: Build and run — verify Settings window and API key persistence**

Run: Build and run. Open Settings (Cmd+,). Enter API keys, click Save. Quit and relaunch — keys should persist.
Expected: Keys save to Keychain, pipeline reconfigures with real API keys.

- [ ] **Step 6: Commit**

```bash
git add MangaTranslatorMac/Services/KeychainService.swift MangaTranslatorMac/Views/SettingsView.swift MangaTranslatorMac/Views/MainWorkspaceView.swift MangaTranslatorMac/MangaTranslatorMac.entitlements
git commit -m "feat: add settings with Keychain API key storage and processing mode toggle"
```

---

## Phase 5: Integration & Polish

### Task 21: End-to-End Smoke Test

- [ ] **Step 1: Run all package tests**

Run: `cd Packages/TranslationPipeline && swift test`
Expected: All 21 tests PASS.

- [ ] **Step 2: Run all app tests**

Run: Build and test in Xcode (Cmd+U).
Expected: All tests pass (ProjectManagerTests + ExportServiceTests).

- [ ] **Step 3: Manual end-to-end test**

1. Launch the app
2. Open Settings, enter your DeepL API key (and Google Cloud Vision + Stability AI keys)
3. Import a manga page (PNG/JPEG of a Japanese manga panel)
4. Click "Detect" — regions should appear on the canvas
5. Click "OCR" — Japanese text should appear in the inspector
6. Click "Translate" — English translation should appear in the inspector
7. Click "Inpaint" — original text should be removed from the page
8. Click "Typeset" — English text should be placed in the cleaned bubbles
9. Click "Export" — save the result as PNG
10. Open the exported file — verify it looks correct

Document any issues found for follow-up.

- [ ] **Step 4: Final commit**

```bash
git add -A
git commit -m "chore: end-to-end integration verification complete"
```
