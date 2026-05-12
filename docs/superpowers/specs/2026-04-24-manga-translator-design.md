# Manga Translator — Design Spec

A macOS desktop application for translating Japanese manga pages into English. The app detects text regions, extracts Japanese text via OCR, translates it, cleans the original text from the image, and typesets the English translation back onto the page seamlessly. Comparable in goal to Torii Image Translator.

## Platform & Framework

- **macOS app** built with **SwiftUI**
- **iOS port planned** — architecture designed to maximize code reuse
- **Swift Package** contains the entire translation pipeline; macOS and iOS apps are thin UI shells on top

## Architecture: Swift Package Pipeline + Thin UI Shells

```
MangaTranslator/
├── Packages/
│   └── TranslationPipeline/
│       ├── Sources/
│       │   ├── Pipeline/          # Core orchestrator
│       │   ├── Detection/         # Text region detection
│       │   ├── OCR/               # Japanese text recognition
│       │   ├── Translation/       # DeepL API client
│       │   ├── Inpainting/        # Image cleanup (local + cloud)
│       │   └── Typesetting/       # Text placement and rendering
│       ├── Models/                # CoreML model files
│       └── Tests/
├── MangaTranslatorMac/            # macOS SwiftUI app
└── MangaTranslatorIOS/            # iOS SwiftUI app (future)
```

Each pipeline step is defined by a protocol with swappable implementations (local CoreML vs cloud API). The apps wire up which implementation to use per step.

## Translation Pipeline

Five sequential steps, with steps 3 and 4 running in parallel:

```
Input Image → Detect → OCR → ┬→ Translate ─┬→ Typeset → Output Image
                              └→ Inpaint ───┘
```

### Step 1: Text Detection

Locate all text regions on the manga page — speech bubbles, captions, and sound effects.

```swift
protocol TextDetector {
    func detect(in image: CGImage) async throws -> [TextRegion]
}
```

**Local implementation:** comic-text-detector (open-source, manga-trained) converted to CoreML.
**Cloud implementation:** Google Cloud Vision API.

### Step 2: OCR

Extract Japanese characters from detected regions.

```swift
protocol TextRecognizer {
    func recognize(regions: [TextRegion], in image: CGImage) async throws -> [RecognizedText]
}
```

**Local implementation:** Manga OCR (Hugging Face, Japanese manga-specialized) converted to CoreML.
**Cloud implementation:** Google Cloud Vision API. In cloud mode, detection and OCR share a single Vision API call internally — the `CloudDetector` caches the full response so `CloudOCR` reuses it without a redundant request, while both still conform to their separate protocols.

### Step 3: Translation

Translate extracted Japanese text to English.

```swift
protocol TextTranslator {
    func translate(texts: [RecognizedText]) async throws -> [TranslatedText]
}
```

**Implementation:** DeepL API (cloud only, always).

### Step 4: Inpainting

Remove original Japanese text from the page, filling in the background seamlessly.

```swift
protocol ImageInpainter {
    func inpaint(image: CGImage, regions: [TextRegion]) async throws -> CGImage
}
```

**Local implementation:** LaMa model converted to CoreML. ~200-500MB model, hardware-accelerated on Apple Silicon, CPU/GPU fallback on Intel.
**Cloud implementation:** Stability AI or equivalent inpainting API.

User chooses local or cloud. Runs in parallel with translation since they are independent.

### Step 5: Typesetting

Place translated English text onto the cleaned image.

```swift
protocol TextTypesetter {
    func typeset(texts: [TranslatedText], onto image: CGImage, regions: [TextRegion]) async throws -> CGImage
}
```

**Implementation:** Custom logic, always local. No ML model needed.

- Auto-select font based on region type (dialogue, narration, SFX)
- Binary search for largest font size that fits within the bubble contour with padding
- White fill with black stroke outline for bubble text (manga standard)
- Horizontal layout for English even when original was vertical (standard manga translation practice)
- Flag regions where translation can't fit at readable size for user review

## Data Models

```swift
struct TextRegion {
    let boundingBox: CGRect
    let contour: [CGPoint]       // exact bubble/region shape for typesetting
    let type: RegionType
}

enum RegionType {
    case bubble      // speech/thought bubbles
    case caption     // narrator boxes
    case sfx         // sound effects embedded in art
}

struct RecognizedText {
    let region: TextRegion
    let japaneseText: String
    let confidence: Float
}

struct TranslatedText {
    let original: RecognizedText
    let englishText: String
}

struct TranslatedPage {
    let original: CGImage
    let translated: CGImage
    let regions: [TextRegion]
    let texts: [TranslatedText]
}
```

## Pipeline Orchestrator

```swift
struct PipelineConfiguration {
    var detector: any TextDetector
    var recognizer: any TextRecognizer
    var translator: any TextTranslator
    var inpainter: any ImageInpainter
    var typesetter: any TextTypesetter
}

class TranslationPipeline {
    func process(page: CGImage) async throws -> TranslatedPage {
        let regions = try await detector.detect(in: page)
        let recognized = try await recognizer.recognize(regions: regions, in: page)

        async let translated = translator.translate(texts: recognized)
        async let cleaned = inpainter.inpaint(image: page, regions: regions)

        let result = try await typesetter.typeset(
            texts: translated, onto: cleaned, regions: regions
        )
        return TranslatedPage(original: page, translated: result,
                              regions: regions, texts: translated)
    }
}
```

## macOS UI: Manual-Assist Workspace

Three-panel layout:

### Left Sidebar — Page List
- Thumbnails of all imported pages
- Status per page: pending, in progress, translated
- Drag-and-drop import of single images or folders

### Center — Canvas
- Displays the manga page with detected text regions overlaid
- Blue borders for bubbles/captions, orange dashed borders for SFX
- Click a region to select it for inspection/editing
- Zoom and pan controls

### Top Toolbar — Pipeline Steps
- Five step buttons (Detect, OCR, Translate, Inpaint, Typeset) shown as a progress bar
- Click a step to run it individually, review results, then proceed
- "Run All" button executes the full pipeline end-to-end
- "Export" button for final output

### Right Sidebar — Region Inspector
- Shows selected region details: Japanese source text, English translation (editable), confidence score
- Typeset options: font selection, size (auto or manual), style (normal/bold/italic)
- User can edit translations before typesetting
- Add/remove regions manually if detection missed or hallucinated

### Workflow Modes
- **Manual-assist (initial):** user steps through each pipeline stage, reviews, edits, proceeds
- **Automatic (future):** "Run All" processes pages end-to-end with no intervention

## Bundled Fonts

- **Dialogue:** CC Wild Words or equivalent manga dialogue font
- **Narration:** CC Astro City or equivalent caption font
- **SFX:** Bold/impact font for sound effects
- Auto-selected by region type, user-overridable per region

## Typesetting Algorithm

1. Get the bubble contour (not just bounding box) from detection
2. Binary search for the largest font size where translated text fits within contour with padding
3. Line-break for readability within the shape
4. Render with white fill + black stroke outline (standard manga lettering)
5. Center vertically and horizontally within region
6. For SFX: adapt stroke weight/color to approximate original style

Edge cases:
- Long translations that can't fit — flag for user review with suggestion to shorten
- Overlapping regions — detect and warn
- Very small regions — minimum readable font size threshold

## File Handling

### Input
- PNG, JPEG, WEBP
- Single pages or folder batch import
- Right-to-left page ordering by default (standard manga reading direction)

### Project Persistence
- Each job saved as a project directory bundle with JSON manifest + image assets
- Stores: original images, detected regions, translations, typeset settings
- Reopen and resume from any point in the pipeline

### Output
- Individual translated pages as PNG
- CBZ archive (standard for manga reader apps)
- PDF compilation
- Optional side-by-side export (original + translated)

## Settings & Security

- API keys (DeepL, Google Cloud Vision, inpainting service) stored in macOS Keychain
- Processing mode preference (local vs cloud per step) in UserDefaults
- Font preferences and default export format in UserDefaults

## Model Integration

- comic-text-detector, Manga OCR, and LaMa converted from PyTorch to CoreML format (`.mlpackage`) during development using `coremltools`
- Converted models ship inside the Swift Package's `Models/` directory
- CoreML dispatches to Neural Engine (Apple Silicon) or CPU/GPU (Intel) automatically
- Combined model size: ~300-400MB for detection + OCR, ~200-500MB for LaMa
- For iOS: models downloaded on first launch rather than bundled to reduce App Store download size

## iOS Port Strategy

- The `TranslationPipeline` Swift Package is shared directly — same protocols, same implementations
- iOS app is a new SwiftUI UI shell only
- Initial iOS version: cloud-only mode (Google Cloud Vision + DeepL + cloud inpainting)
- Future iOS version: local CoreML models for on-device processing (Apple Silicon iPhones handle this well)
- Models downloaded on-demand, stored in app's documents directory

## Cloud API Summary

| API | Purpose | Required |
|-----|---------|----------|
| DeepL | Translation (JP → EN) | Yes, always |
| Google Cloud Vision | Detection + OCR (cloud mode) | Only in cloud mode |
| Stability AI (or equivalent) | Inpainting (cloud mode) | Only if user selects cloud inpainting |

## Scope Boundaries

**In scope for v1 (macOS):**
- Full 5-step pipeline with manual-assist workflow
- Local + cloud implementations per step
- Project save/resume
- PNG, CBZ, PDF export
- Japanese → English only

**Out of scope for v1:**
- iOS app (future)
- Full automation mode (future, built on the same pipeline)
- Additional language pairs
- User accounts, cloud sync, social features
- Batch processing UI (import a folder and walk away) — the pipeline supports it but the UI won't optimize for it in v1
