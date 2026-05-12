# Bubble Detection Pre-Processing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add speech bubble detection as a pre-processing step that crops manga speech bubbles and sends individual crops to the Vision API for more accurate text detection, with tunable parameters in the Detection Tuning Panel.

**Architecture:** A `/detect-bubbles` endpoint on the manga-ocr Python server uses OpenCV edge detection + contour analysis to find speech bubbles. A `/filter-bubbles` endpoint re-filters cached contours live. The Swift app calls these endpoints, crops each bubble from the source image, sends each crop through the text detector, and maps results back to page coordinates. Three detection modes (Full Page / Bubbles / Full Page + Bubbles) are selectable in the Detection Tuning Panel.

**Tech Stack:** Python (FastAPI, OpenCV), Swift (SwiftUI, macOS 14+), TranslationPipeline package

**Spec:** `docs/superpowers/specs/2026-05-06-bubble-detection-design.md`

---

## File Structure

**Modified files:**
| File | Change |
|------|--------|
| `tools/manga-ocr-server/server.py` | Add `/detect-bubbles` and `/filter-bubbles` endpoints with OpenCV contour analysis and caching |
| `tools/manga-ocr-server/requirements.txt` | Add `opencv-python-headless` |
| `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift` | Add detection mode enum, bubble detection state, bubble-based detection flow, coordinate mapping, deduplication |
| `NEKO/NEKO/Views/DetectionTuningPanel.swift` | Add bubble detection section with mode picker, edge detection sliders, bubble filter sliders, bubble stats |
| `NEKO/NEKO/Views/CanvasView.swift` | Render bubble overlay rectangles (green dashed) |

---

### Task 1: Server — Bubble Detection Endpoints

**Files:**
- Modify: `tools/manga-ocr-server/server.py`
- Modify: `tools/manga-ocr-server/requirements.txt`

- [ ] **Step 1: Add opencv-python-headless to requirements.txt**

Replace contents of `tools/manga-ocr-server/requirements.txt`:

```
manga-ocr
fastapi
uvicorn[standard]
numpy<2
transformers<4.46
opencv-python-headless
```

- [ ] **Step 2: Add bubble detection endpoints to server.py**

Replace contents of `tools/manga-ocr-server/server.py`:

```python
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from manga_ocr import MangaOcr
import base64
from PIL import Image
import io
import os
import cv2
import numpy as np
from typing import Optional

os.environ["PYTORCH_ENABLE_MPS_FALLBACK"] = "0"

app = FastAPI()
mocr = MangaOcr(force_cpu=True)


class OCRRequest(BaseModel):
    image: str


class OCRResponse(BaseModel):
    text: str


class BubbleBox(BaseModel):
    x: int
    y: int
    width: int
    height: int


class BubbleDetectRequest(BaseModel):
    image: str
    canny_low: int = 50
    canny_high: int = 150
    dilate_iterations: int = 2
    min_area: int = 3000
    white_threshold: int = 200
    min_fill_ratio: float = 0.6
    max_aspect_ratio: float = 6.0
    margin: int = 5


class BubbleFilterRequest(BaseModel):
    min_area: int = 3000
    white_threshold: int = 200
    min_fill_ratio: float = 0.6
    max_aspect_ratio: float = 6.0
    margin: int = 5


class BubbleResponse(BaseModel):
    bubbles: list[BubbleBox]
    raw_count: int
    filtered_count: int


class BubbleCache:
    def __init__(self):
        self.contours = None
        self.hierarchy = None
        self.gray = None
        self.img_width = 0
        self.img_height = 0

    def is_valid(self):
        return self.contours is not None and self.gray is not None


bubble_cache = BubbleCache()


def filter_contours(
    contours,
    hierarchy,
    gray: np.ndarray,
    img_width: int,
    img_height: int,
    min_area: int,
    white_threshold: int,
    min_fill_ratio: float,
    max_aspect_ratio: float,
    margin: int,
) -> list[dict]:
    bubbles = []

    for i, contour in enumerate(contours):
        if hierarchy[0][i][3] == -1:
            continue

        area = cv2.contourArea(contour)
        if area < min_area:
            continue

        x, y, bw, bh = cv2.boundingRect(contour)

        if bw > img_width * 0.5 or bh > img_height * 0.5:
            continue

        aspect = max(bw, bh) / max(min(bw, bh), 1)
        if aspect > max_aspect_ratio:
            continue

        hull = cv2.convexHull(contour)
        hull_area = cv2.contourArea(hull)
        solidity = area / max(hull_area, 1)
        if solidity < 0.5:
            continue

        roi_gray = gray[y:y+bh, x:x+bw]

        _, roi_binary = cv2.threshold(roi_gray, white_threshold, 255, cv2.THRESH_BINARY)
        fill_ratio = np.count_nonzero(roi_binary) / max(roi_binary.size, 1)
        if fill_ratio < min_fill_ratio:
            continue

        mean_val = roi_gray.mean()
        if mean_val < white_threshold * 0.8:
            continue

        dark_pixels = np.count_nonzero(roi_gray < 100)
        dark_ratio = dark_pixels / max(roi_gray.size, 1)
        if dark_ratio < 0.02:
            continue

        fx = max(0, x - margin)
        fy = max(0, y - margin)
        fw = min(img_width - fx, bw + 2 * margin)
        fh = min(img_height - fy, bh + 2 * margin)

        bubbles.append({"x": fx, "y": fy, "width": fw, "height": fh})

    bubbles.sort(key=lambda b: (b["y"] // 100, -b["x"]))
    return bubbles


@app.post("/ocr", response_model=OCRResponse)
async def ocr(request: OCRRequest):
    img_bytes = base64.b64decode(request.image)
    img = Image.open(io.BytesIO(img_bytes))
    text = mocr(img)
    return OCRResponse(text=text)


@app.post("/detect-bubbles", response_model=BubbleResponse)
async def detect_bubbles(request: BubbleDetectRequest):
    img_bytes = base64.b64decode(request.image)
    img_array = np.frombuffer(img_bytes, dtype=np.uint8)
    img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(status_code=400, detail="Could not decode image")

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape

    edges = cv2.Canny(gray, request.canny_low, request.canny_high)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    dilated = cv2.dilate(edges, kernel, iterations=request.dilate_iterations)

    contours, hierarchy = cv2.findContours(dilated, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)

    if hierarchy is None:
        return BubbleResponse(bubbles=[], raw_count=0, filtered_count=0)

    bubble_cache.contours = contours
    bubble_cache.hierarchy = hierarchy
    bubble_cache.gray = gray
    bubble_cache.img_width = w
    bubble_cache.img_height = h

    raw_count = sum(1 for i in range(len(contours)) if hierarchy[0][i][3] != -1)

    bubbles = filter_contours(
        contours, hierarchy, gray, w, h,
        request.min_area, request.white_threshold,
        request.min_fill_ratio, request.max_aspect_ratio,
        request.margin,
    )

    return BubbleResponse(
        bubbles=[BubbleBox(**b) for b in bubbles],
        raw_count=raw_count,
        filtered_count=len(bubbles),
    )


@app.post("/filter-bubbles", response_model=BubbleResponse)
async def filter_bubbles_endpoint(request: BubbleFilterRequest):
    if not bubble_cache.is_valid():
        raise HTTPException(status_code=404, detail="No cached contours. Call /detect-bubbles first.")

    raw_count = sum(
        1 for i in range(len(bubble_cache.contours))
        if bubble_cache.hierarchy[0][i][3] != -1
    )

    bubbles = filter_contours(
        bubble_cache.contours, bubble_cache.hierarchy,
        bubble_cache.gray, bubble_cache.img_width, bubble_cache.img_height,
        request.min_area, request.white_threshold,
        request.min_fill_ratio, request.max_aspect_ratio,
        request.margin,
    )

    return BubbleResponse(
        bubbles=[BubbleBox(**b) for b in bubbles],
        raw_count=raw_count,
        filtered_count=len(bubbles),
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8080)
```

- [ ] **Step 3: Test the endpoints manually**

Start the server and test with curl:
```bash
cd tools/manga-ocr-server && source .venv/bin/activate
pip install -q opencv-python-headless
python server.py &

# Test detect-bubbles
IMAGE_B64=$(base64 < /path/to/manga/page.png)
curl -s -X POST http://localhost:8080/detect-bubbles \
  -H "Content-Type: application/json" \
  -d "{\"image\": \"$IMAGE_B64\"}" | python -m json.tool

# Test filter-bubbles (uses cached contours from above)
curl -s -X POST http://localhost:8080/filter-bubbles \
  -H "Content-Type: application/json" \
  -d '{"min_area": 2000, "white_threshold": 190}' | python -m json.tool
```

- [ ] **Step 4: Commit**

```bash
git -C /Users/thompson/Desktop/game add tools/manga-ocr-server/server.py tools/manga-ocr-server/requirements.txt
git -C /Users/thompson/Desktop/game commit -m "feat: add bubble detection and filter endpoints to manga-ocr server"
```

---

### Task 2: WorkspaceViewModel — Detection Modes and Bubble Flow

**Files:**
- Modify: `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift`

- [ ] **Step 1: Add DetectionMode enum and bubble state**

Add after the `PipelineStep` enum (around line 35):

```swift
enum DetectionMode: String, CaseIterable {
    case fullPage = "Full Page"
    case bubblesOnly = "Bubbles"
    case fullPageAndBubbles = "Full Page + Bubbles"
}
```

Add to `MangaPage` struct:

```swift
struct MangaPage: Identifiable {
    let id = UUID()
    let image: CGImage
    var status: PageStatus = .pending
    var rawDetectedRegions: [TextRegion] = []
    var regions: [TextRegion] = []
    var detectedBubbles: [CGRect] = []
    var recognizedTexts: [RecognizedText] = []
    var translatedTexts: [TranslatedText] = []
    var cleanedImage: CGImage?
    var finalImage: CGImage?
}
```

Add to `WorkspaceViewModel` properties:

```swift
var detectionMode: DetectionMode = .fullPage

// Bubble detection parameters (edge detection — require rerun)
var bubbleCannyLow: Double = 50
var bubbleCannyHigh: Double = 150
var bubbleDilateIterations: Double = 2

// Bubble filter parameters (live — use /filter-bubbles)
var bubbleMinArea: Double = 3000
var bubbleWhiteThreshold: Double = 200
var bubbleMinFillRatio: Double = 0.6
var bubbleMaxAspectRatio: Double = 6
var bubbleMargin: Double = 5

// Bubble stats
var bubbleRawCount: Int = 0
var bubbleFilteredCount: Int = 0

private let bubbleServerURL = URL(string: "http://localhost:8080")!
```

- [ ] **Step 2: Add bubble detection methods**

Add to `WorkspaceViewModel`:

```swift
func detectBubbles() async {
    guard let pageIndex = selectedPageIndex,
          pages.indices.contains(pageIndex) else { return }

    isProcessing = true
    errorMessage = nil

    do {
        let image = pages[pageIndex].image
        let base64Image = encodeImageToBase64(image)

        let body: [String: Any] = [
            "image": base64Image,
            "canny_low": Int(bubbleCannyLow),
            "canny_high": Int(bubbleCannyHigh),
            "dilate_iterations": Int(bubbleDilateIterations),
            "min_area": Int(bubbleMinArea),
            "white_threshold": Int(bubbleWhiteThreshold),
            "min_fill_ratio": bubbleMinFillRatio,
            "max_aspect_ratio": bubbleMaxAspectRatio,
            "margin": Int(bubbleMargin)
        ]

        let bubbles = try await callBubbleEndpoint(path: "/detect-bubbles", body: body)
        pages[pageIndex].detectedBubbles = bubbles.boxes
        bubbleRawCount = bubbles.rawCount
        bubbleFilteredCount = bubbles.filteredCount
    } catch {
        errorMessage = "Bubble detection: \(error.localizedDescription)"
    }

    isProcessing = false
}

func filterBubblesLive() async {
    guard let pageIndex = selectedPageIndex,
          pages.indices.contains(pageIndex) else { return }

    do {
        let body: [String: Any] = [
            "min_area": Int(bubbleMinArea),
            "white_threshold": Int(bubbleWhiteThreshold),
            "min_fill_ratio": bubbleMinFillRatio,
            "max_aspect_ratio": bubbleMaxAspectRatio,
            "margin": Int(bubbleMargin)
        ]

        let bubbles = try await callBubbleEndpoint(path: "/filter-bubbles", body: body)
        pages[pageIndex].detectedBubbles = bubbles.boxes
        bubbleRawCount = bubbles.rawCount
        bubbleFilteredCount = bubbles.filteredCount
    } catch {
        errorMessage = "Bubble filter: \(error.localizedDescription)"
    }
}

private struct BubbleResult {
    let boxes: [CGRect]
    let rawCount: Int
    let filteredCount: Int
}

private func callBubbleEndpoint(path: String, body: [String: Any]) async throws -> BubbleResult {
    let url = bubbleServerURL.appendingPathComponent(path)
    var request = URLRequest(url: url)
    request.httpMethod = "POST"
    request.setValue("application/json", forHTTPHeaderField: "Content-Type")
    request.httpBody = try JSONSerialization.data(withJSONObject: body)

    let (data, response) = try await URLSession.shared.data(for: request)

    if let httpResponse = response as? HTTPURLResponse, httpResponse.statusCode != 200 {
        throw NSError(domain: "BubbleDetection", code: httpResponse.statusCode,
                      userInfo: [NSLocalizedDescriptionKey: "Server returned \(httpResponse.statusCode)"])
    }

    let json = try JSONSerialization.jsonObject(with: data) as? [String: Any] ?? [:]
    let rawCount = json["raw_count"] as? Int ?? 0
    let filteredCount = json["filtered_count"] as? Int ?? 0
    let bubblesArray = json["bubbles"] as? [[String: Any]] ?? []

    let boxes = bubblesArray.map { b in
        CGRect(
            x: b["x"] as? Int ?? 0,
            y: b["y"] as? Int ?? 0,
            width: b["width"] as? Int ?? 0,
            height: b["height"] as? Int ?? 0
        )
    }

    return BubbleResult(boxes: boxes, rawCount: rawCount, filteredCount: filteredCount)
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
```

- [ ] **Step 3: Add bubble-based text detection and deduplication**

Add to `WorkspaceViewModel`:

```swift
func detectTextInBubbles() async {
    guard let pageIndex = selectedPageIndex,
          pages.indices.contains(pageIndex),
          let pipeline = pipeline else { return }

    let image = pages[pageIndex].image
    let bubbles = pages[pageIndex].detectedBubbles
    var allRegions: [TextRegion] = []

    for bubble in bubbles {
        guard let cropped = image.cropping(to: bubble) else { continue }

        do {
            let cropRegions = try await pipeline.configuration.detector.detect(in: cropped)
            let mapped = cropRegions.map { region in
                TextRegion(
                    boundingBox: CGRect(
                        x: region.boundingBox.origin.x + bubble.origin.x,
                        y: region.boundingBox.origin.y + bubble.origin.y,
                        width: region.boundingBox.width,
                        height: region.boundingBox.height
                    ),
                    contour: region.contour.map { CGPoint(x: $0.x + bubble.origin.x, y: $0.y + bubble.origin.y) },
                    type: region.type,
                    blockType: region.blockType,
                    confidence: region.confidence
                )
            }
            allRegions.append(contentsOf: mapped)
        } catch {
            continue
        }
    }

    return allRegions
}

private func deduplicateRegions(fullPage: [TextRegion], bubbles: [TextRegion]) -> [TextRegion] {
    var result = bubbles

    for fpRegion in fullPage {
        let dominated = bubbles.contains { bRegion in
            let intersection = fpRegion.boundingBox.intersection(bRegion.boundingBox)
            guard !intersection.isNull else { return false }
            let overlapArea = intersection.width * intersection.height
            let fpArea = fpRegion.boundingBox.width * fpRegion.boundingBox.height
            return overlapArea / fpArea > 0.5
        }
        if !dominated {
            result.append(fpRegion)
        }
    }

    return result
}
```

- [ ] **Step 4: Update runStep(.detect) to use detection modes**

Replace the `.detect` case in `runStep`:

```swift
case .detect:
    let image = pages[pageIndex].image

    switch detectionMode {
    case .fullPage:
        let regions = try await pipeline.configuration.detector.detect(in: image)
        pages[pageIndex].rawDetectedRegions = regions
        applyFilters()

    case .bubblesOnly:
        await detectBubbles()
        let bubbleRegions = await detectTextInBubbles()
        pages[pageIndex].rawDetectedRegions = bubbleRegions
        applyFilters()

    case .fullPageAndBubbles:
        let fullPageRegions = try await pipeline.configuration.detector.detect(in: image)
        await detectBubbles()
        let bubbleRegions = await detectTextInBubbles()
        let merged = deduplicateRegions(fullPage: fullPageRegions, bubbles: bubbleRegions)
        pages[pageIndex].rawDetectedRegions = merged
        applyFilters()
    }
```

Note: `detectTextInBubbles()` needs to return `[TextRegion]`. Change its signature from `func detectTextInBubbles() async` to `func detectTextInBubbles() async -> [TextRegion]` and at the end return `allRegions`.

- [ ] **Step 5: Add import for ImageIO**

Add `import ImageIO` at the top of the file (needed for `CGImageDestinationCreateWithData`).

- [ ] **Step 6: Build to verify compilation**

Run: `cd /Users/thompson/Desktop/game && xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO build 2>&1 | tail -5`

Expected: BUILD SUCCEEDED.

- [ ] **Step 7: Commit**

```bash
git -C /Users/thompson/Desktop/game add NEKO/NEKO/ViewModels/WorkspaceViewModel.swift
git -C /Users/thompson/Desktop/game commit -m "feat: add detection modes, bubble detection flow, and deduplication to WorkspaceViewModel"
```

---

### Task 3: DetectionTuningPanel — Bubble Detection Section

**Files:**
- Modify: `NEKO/NEKO/Views/DetectionTuningPanel.swift`

- [ ] **Step 1: Add bubble detection section to the panel**

Insert a `bubbleDetectionSection` between the existing `apiSettingsSection` / `modeSection` and `liveFiltersSection` in the body's ScrollView VStack. Also add a detection mode picker at the top.

Replace the body's ScrollView content:

```swift
ScrollView {
    VStack(alignment: .leading, spacing: 16) {
        modeSection
        detectionModeSection
        if useCloudDetection {
            apiSettingsSection
        }
        if viewModel.detectionMode != .fullPage {
            bubbleDetectionSection
        }
        liveFiltersSection
        statsSection
    }
    .padding(12)
}
```

Add the new sections:

```swift
private var detectionModeSection: some View {
    VStack(alignment: .leading, spacing: 4) {
        Text("Detection Mode")
            .font(.caption.bold())
            .foregroundStyle(.secondary)
        Picker("Mode", selection: $viewModel.detectionMode) {
            ForEach(DetectionMode.allCases, id: \.self) { mode in
                Text(mode.rawValue).tag(mode)
            }
        }
        .pickerStyle(.segmented)
        .labelsHidden()
    }
}

private var bubbleDetectionSection: some View {
    VStack(alignment: .leading, spacing: 10) {
        Label("Bubble Detection", systemImage: "bubble.left")
            .font(.caption.bold())
            .foregroundStyle(.secondary)

        Text("Edge Detection")
            .font(.caption)
            .foregroundStyle(.tertiary)

        bubbleSlider("Canny Low", value: $viewModel.bubbleCannyLow, range: 10...150, step: 5, format: "%.0f")
        bubbleSlider("Canny High", value: $viewModel.bubbleCannyHigh, range: 50...300, step: 10, format: "%.0f")
        bubbleSlider("Dilate Iterations", value: $viewModel.bubbleDilateIterations, range: 1...5, step: 1, format: "%.0f")

        Button {
            Task { await viewModel.detectBubbles() }
        } label: {
            Label("Re-detect Bubbles", systemImage: "arrow.clockwise")
                .frame(maxWidth: .infinity)
        }
        .buttonStyle(.bordered)
        .disabled(viewModel.isProcessing || viewModel.selectedPage == nil)

        Text("Bubble Filters")
            .font(.caption)
            .foregroundStyle(.tertiary)

        bubbleLiveSlider("Min Area", value: $viewModel.bubbleMinArea, range: 500...10000, step: 100, format: "%.0f")
        bubbleLiveSlider("White Threshold", value: $viewModel.bubbleWhiteThreshold, range: 150...255, step: 5, format: "%.0f")
        bubbleLiveSlider("Fill Ratio", value: $viewModel.bubbleMinFillRatio, range: 0.3...1.0, step: 0.05, format: "%.2f")
        bubbleLiveSlider("Max Aspect", value: $viewModel.bubbleMaxAspectRatio, range: 2...10, step: 0.5, format: "%.1f")
        bubbleLiveSlider("Margin", value: $viewModel.bubbleMargin, range: 0...20, step: 1, format: "%.0fpx")

        VStack(alignment: .leading, spacing: 4) {
            Label("Bubble Stats", systemImage: "chart.bar")
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            LabeledContent("Raw contours") {
                Text("\(viewModel.bubbleRawCount)")
                    .font(.caption.monospaced())
            }
            .font(.caption)

            LabeledContent("After filters") {
                Text("\(viewModel.bubbleFilteredCount)")
                    .font(.caption.monospaced())
                    .foregroundStyle(.green)
            }
            .font(.caption)

            LabeledContent("Filtered out") {
                Text("\(viewModel.bubbleRawCount - viewModel.bubbleFilteredCount)")
                    .font(.caption.monospaced())
                    .foregroundStyle(.red)
            }
            .font(.caption)
        }
    }
}

private func bubbleSlider(_ label: String, value: Binding<Double>, range: ClosedRange<Double>, step: Double, format: String) -> some View {
    VStack(alignment: .leading, spacing: 2) {
        HStack {
            Text(label)
                .font(.caption)
            Spacer()
            Text(String(format: format, value.wrappedValue))
                .font(.caption.monospaced())
                .foregroundStyle(.secondary)
        }
        Slider(value: value, in: range, step: step)
    }
}

private func bubbleLiveSlider(_ label: String, value: Binding<Double>, range: ClosedRange<Double>, step: Double, format: String) -> some View {
    VStack(alignment: .leading, spacing: 2) {
        HStack {
            Text(label)
                .font(.caption)
            Spacer()
            Text(String(format: format, value.wrappedValue))
                .font(.caption.monospaced())
                .foregroundStyle(.secondary)
        }
        Slider(value: Binding(
            get: { value.wrappedValue },
            set: { newVal in
                value.wrappedValue = newVal
                Task { await viewModel.filterBubblesLive() }
            }
        ), in: range, step: step)
    }
}
```

- [ ] **Step 2: Build to verify compilation**

Run: `cd /Users/thompson/Desktop/game && xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO build 2>&1 | tail -5`

Expected: BUILD SUCCEEDED.

- [ ] **Step 3: Commit**

```bash
git -C /Users/thompson/Desktop/game add NEKO/NEKO/Views/DetectionTuningPanel.swift
git -C /Users/thompson/Desktop/game commit -m "feat: add bubble detection section to DetectionTuningPanel"
```

---

### Task 4: CanvasView — Bubble Overlay

**Files:**
- Modify: `NEKO/NEKO/Views/CanvasView.swift`

- [ ] **Step 1: Add bubble overlay rendering**

In `CanvasView.swift`, inside the `GeometryReader { imageGeometry in` block, after the `ForEach` that renders text detection boxes and before the `if let selectedIndex` popover block, add bubble overlay rendering:

```swift
ForEach(Array(page.detectedBubbles.enumerated()), id: \.offset) { _, bubble in
    let rect = CGRect(
        x: bubble.origin.x * scaleX + offsetX,
        y: bubble.origin.y * scaleY + offsetY,
        width: bubble.width * scaleX,
        height: bubble.height * scaleY
    )

    Rectangle()
        .stroke(.green, style: StrokeStyle(lineWidth: 1.5, dash: [6, 4]))
        .frame(width: rect.width, height: rect.height)
        .position(x: rect.midX, y: rect.midY)
        .allowsHitTesting(false)
}
```

- [ ] **Step 2: Build to verify compilation**

Run: `cd /Users/thompson/Desktop/game && xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO build 2>&1 | tail -5`

Expected: BUILD SUCCEEDED.

- [ ] **Step 3: Commit**

```bash
git -C /Users/thompson/Desktop/game add NEKO/NEKO/Views/CanvasView.swift
git -C /Users/thompson/Desktop/game commit -m "feat: render bubble detection overlay as green dashed rectangles on canvas"
```
