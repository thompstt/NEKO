# Manga OCR Integration Design

Replace Google Vision OCR with manga-ocr for Japanese text recognition, add Apple Vision framework for local text detection, and provide independent cloud/local toggles for detection and OCR.

## Motivation

Google Vision's OCR is general-purpose. manga-ocr is specifically trained on manga text and handles stylized fonts, vertical text, and SFX better. The goal is improved recognition accuracy for Japanese manga.

## Architecture Overview

Three new components, slotting into the existing protocol-driven pipeline:

```
Detection (TextDetector)          OCR (TextRecognizer)
┌──────────────────────┐          ┌───────────────────────┐
│ Cloud: Google Vision │──toggle──│ Cloud: Google Vision   │
│ Local: Apple Vision  │          │ Local: manga-ocr HTTP  │
└──────────────────────┘          └───────────────────────┘
         │                                   │
         └──── [TextRegion] ─────────────────┘
                                             │
                                    [RecognizedText]
                                             │
                              ┌──────────────┴──────────────┐
                              │ Translation    │ Inpainting  │
                              │ (DeepL)        │ (cloud/local)│
                              └──────────────┬──────────────┘
                                             │
                                        Typesetting
                                             │
                                      TranslatedPage
```

All toggles are independent. Any combination of cloud/local detection + cloud/local OCR is valid.

## Component 1: manga-ocr HTTP Server

A Python FastAPI server wrapping the manga-ocr library. Loads the model once at startup, serves recognition requests.

**Location:** `tools/manga-ocr-server/`

**Files:**
- `server.py` — FastAPI app with single endpoint
- `requirements.txt` — manga-ocr, fastapi, uvicorn
- `README.md` — setup and usage instructions

**Endpoint:**

```
POST /ocr
Content-Type: application/json

Request:  { "image": "<base64 PNG>" }
Response: { "text": "recognized text" }
```

**Lifecycle:** Started manually by the user (`python server.py` or `uvicorn`). Runs on `localhost:8080`. The Swift app surfaces a clear error if the server is unreachable when local OCR is selected.

## Component 2: LocalTextDetector (Apple Vision Framework)

Replace the stub `LocalTextDetector` with a real implementation.

**Approach:**
- Uses `VNRecognizeTextRequest` with `.accurate` recognition level
- Configured with Japanese (`ja`) language hint
- Extracts bounding boxes from text observations (spatial data only, not recognized text)
- Converts Vision's normalized coordinates (0-1, bottom-left origin) to pixel coordinates (top-left origin)

**Region merging:** Vision returns per-line bounding boxes. Nearby regions that likely belong to the same bubble are merged using a proximity heuristic — boxes that overlap or are within a small vertical threshold are combined into a single `TextRegion`.

**Trade-offs vs Google Vision:**
- May produce slightly different region boundaries
- Won't detect stylized SFX as reliably
- Fully offline, no API key needed

## Component 3: LocalTextRecognizer (manga-ocr HTTP Client)

Replace the stub `LocalTextRecognizer` with an HTTP client.

**Flow per region:**
1. Crop the `TextRegion` from the source `CGImage`
2. Encode cropped image as base64 PNG
3. POST to manga-ocr server
4. Parse response text into `RecognizedText` (confidence hardcoded to 1.0 — manga-ocr is a seq2seq model without native confidence scores, matching the current `CloudTextRecognizer` behavior)

**Concurrency:** Regions processed concurrently via `TaskGroup` with a limit of 4 simultaneous requests.

**Error handling:**
- Server unreachable: throws descriptive error with startup instructions
- Individual region failure: returns empty text with 0.0 confidence (does not fail the whole page)

**Configuration:** Takes a `baseURL` parameter (defaults to `http://localhost:8080`).

**Testability:** Uses the existing `NetworkClient` protocol, compatible with `MockNetworkClient`.

## Component 4: Settings UI & Pipeline Configuration

### Settings — Processing Tab

Three independent toggles:

| Toggle | UserDefaults key | Default |
|--------|-----------------|---------|
| Use cloud text detection (Google Vision) | `useCloudDetection` | `false` |
| Use cloud OCR (Google Vision) | `useCloudOCR` | `false` |
| Use cloud inpainting (Stability AI) | `useCloudInpainting` | `false` |

Each toggle has a caption explaining the local alternative.

### Pipeline Configuration

`MainWorkspaceView.configurePipeline()` reads the three toggles and assembles:

- **Detection:** `useCloudDetection` → `CloudTextDetector(apiKey:)` or `LocalTextDetector()`
- **OCR:** `useCloudOCR` → `CloudTextRecognizer(detector:)` or `LocalTextRecognizer(baseURL:)`
- **Inpainting:** existing `useCloudInpainting` logic unchanged

When using cloud detection + cloud OCR, the existing coupled behavior (cached annotations) is preserved. All other combinations work through the protocol boundary — detector returns `[TextRegion]`, recognizer reads those regions independently.

## Testing

### Unit Tests

- **`LocalTextDetectorTests`**: Test with known image, verify bounding boxes. Test region merging heuristic with synthetic data.
- **`LocalTextRecognizerTests`**: Mock server responses via `MockNetworkClient`. Cover: success, server unreachable, partial region failure, concurrent processing.
- **`MangaOCRClientTests`**: Base64 encoding, request format, response parsing, configurable base URL.

### Pipeline Tests

Extend `PipelineTests` to cover component combinations:
- Local detection + local OCR
- Cloud detection + local OCR
- Local detection + cloud OCR

Verify `TranslatedPage` output regardless of component mix.

### Mock Implementations

Add `MockTextDetector` and `MockTextRecognizer` to `MockImplementations.swift` if not already present.

### Manual Testing

manga-ocr server tested manually via curl. Documented in server README.

## Files Changed

**New files:**
- `tools/manga-ocr-server/server.py`
- `tools/manga-ocr-server/requirements.txt`
- `tools/manga-ocr-server/README.md`

**Modified files:**
- `Packages/TranslationPipeline/Sources/TranslationPipeline/Detection/LocalTextDetector.swift` — real Apple Vision implementation
- `Packages/TranslationPipeline/Sources/TranslationPipeline/OCR/LocalTextRecognizer.swift` — manga-ocr HTTP client
- `NEKO/NEKO/Views/SettingsView.swift` — add detection and OCR toggles
- `NEKO/NEKO/Views/MainWorkspaceView.swift` — update `configurePipeline()` for toggle-driven assembly
- `Packages/TranslationPipeline/Tests/TranslationPipelineTests/` — new and updated tests

## Out of Scope

- CoreML conversion of manga-ocr model
- Python-based text detection (comic-text-detector)
- Auto-launching the manga-ocr server from the Swift app
- Changes to translation, inpainting, or typesetting components
