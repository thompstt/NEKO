# Bubble Instance Segmentation + Two-Stage Mask Refinement Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace Canny-based bubble detection with YOLOv8-seg instance segmentation, add two-stage mask dilation clipped to bubble boundaries, a flat-fill fast path for uniform bubbles, and text-block-aware crop windows for LaMa.

**Architecture:** The Python server gains a bubble segmentation model (loaded at startup). `/detect-bubbles` switches from Canny to model inference, caching a per-bubble ID mask. `/inpaint` uses the cached mask for clipped dilation, flat-fill, and cropped LaMa inference. Swift client simplifies to fewer parameters, same response shapes.

**Tech Stack:** ultralytics (YOLOv8-seg), PyTorch, FastAPI, SwiftUI

**Spec:** `docs/superpowers/specs/2026-05-06-bubble-segmentation-inpainting-design.md`

---

## File Map

| Action | File | Responsibility |
|--------|------|---------------|
| Create | `tools/manga-ocr-server/bubble_segmenter.py` | YOLOv8-seg model loading, inference, ID mask painting |
| Modify | `tools/manga-ocr-server/server.py` | Replace `/detect-bubbles`, remove `/filter-bubbles`, rework `/inpaint` |
| Modify | `tools/manga-ocr-server/requirements.txt` | Add `ultralytics` dependency |
| Modify | `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift` | Remove Canny properties, simplify `detectBubbles()`, remove `filterBubblesLive()` |
| Modify | `NEKO/NEKO/Views/DetectionTuningPanel.swift` | Replace bubble detection UI section, remove filters/stats |

---

### Task 1: Add ultralytics dependency and bubble segmenter module

**Files:**
- Modify: `tools/manga-ocr-server/requirements.txt`
- Create: `tools/manga-ocr-server/bubble_segmenter.py`

- [ ] **Step 1: Add ultralytics to requirements.txt**

Replace the contents of `tools/manga-ocr-server/requirements.txt` with:

```
manga-ocr
fastapi
uvicorn[standard]
numpy<2
transformers<4.46
opencv-python-headless
simple-lama-inpainting
ultralytics
```

- [ ] **Step 2: Install the new dependency**

Run: `cd /Users/thompson/Desktop/game/tools/manga-ocr-server && pip install ultralytics`

- [ ] **Step 3: Create `bubble_segmenter.py`**

Create `tools/manga-ocr-server/bubble_segmenter.py` with the full bubble segmentation module:

```python
import numpy as np
from huggingface_hub import hf_hub_download
from ultralytics import YOLO
from PIL import Image


class BubbleSegmenter:
    def __init__(self):
        path = hf_hub_download("mayocream/speech-bubble-segmentation", "model.pt")
        self.model = YOLO(path)
        print("[bubble-seg] loaded YOLOv8-seg model")
        self._cached_id_mask: np.ndarray | None = None

    @property
    def cached_id_mask(self) -> np.ndarray | None:
        return self._cached_id_mask

    def detect(
        self, image: Image.Image, confidence: float = 0.5, min_area: int = 3000, margin: int = 5
    ) -> list[dict]:
        w, h = image.size
        results = self.model(image, conf=confidence, verbose=False)[0]

        instances = []
        if results.masks is not None:
            for i, mask_tensor in enumerate(results.masks.data):
                mask_np = mask_tensor.cpu().numpy()
                mask_resized = np.array(
                    Image.fromarray((mask_np * 255).astype(np.uint8)).resize((w, h), Image.NEAREST)
                )
                bbox = results.boxes[i].xyxy[0].cpu().numpy().astype(int)
                area = int((bbox[2] - bbox[0]) * (bbox[3] - bbox[1]))
                if area < min_area:
                    continue
                instances.append({"mask": mask_resized, "bbox": bbox, "area": area})

        instances.sort(key=lambda x: x["area"], reverse=True)

        id_mask = np.zeros((h, w), dtype=np.uint8)
        bubbles = []
        for idx, inst in enumerate(instances[:255]):
            bubble_id = idx + 1
            id_mask[inst["mask"] > 127] = bubble_id

            x0, y0, x1, y1 = inst["bbox"]
            bx = max(0, int(x0) - margin)
            by = max(0, int(y0) - margin)
            bw = min(w, int(x1) + margin) - bx
            bh = min(h, int(y1) + margin) - by
            bubbles.append({"x": bx, "y": by, "width": bw, "height": bh})

        self._cached_id_mask = id_mask
        print(f"[bubble-seg] detected {len(bubbles)} bubbles, ID mask cached")
        return bubbles
```

- [ ] **Step 4: Verify the module loads**

Run: `cd /Users/thompson/Desktop/game/tools/manga-ocr-server && python -c "from bubble_segmenter import BubbleSegmenter; print('import ok')"`

Expected: `import ok` (model download may happen on first run)

- [ ] **Step 5: Commit**

```bash
git add tools/manga-ocr-server/requirements.txt tools/manga-ocr-server/bubble_segmenter.py
git commit -m "feat: add YOLOv8-seg bubble segmenter module"
```

---

### Task 2: Replace `/detect-bubbles` and remove `/filter-bubbles` in server.py

**Files:**
- Modify: `tools/manga-ocr-server/server.py:1-215`

This task replaces the Canny-based detection endpoint with the new model, removes the filter endpoint and all supporting code (`BubbleCache`, `filter_contours`, `BubbleFilterRequest`).

- [ ] **Step 1: Update imports and model loading**

At the top of `server.py`, add the bubble segmenter import and instantiate it at startup. Replace:

```python
from lama_manga import MangaInpainter
import base64
```

with:

```python
from lama_manga import MangaInpainter
from bubble_segmenter import BubbleSegmenter
import base64
```

After `lama = MangaInpainter()`, add:

```python
bubble_seg = BubbleSegmenter()
```

- [ ] **Step 2: Replace `BubbleDetectRequest` model**

Replace the existing `BubbleDetectRequest` class (currently has `canny_low`, `canny_high`, `dilate_iterations`, `min_area`, `white_threshold`, `min_fill_ratio`, `max_aspect_ratio`, `margin` fields) with:

```python
class BubbleDetectRequest(BaseModel):
    image: str
    confidence: float = 0.5
    min_area: int = 3000
    margin: int = 5
```

- [ ] **Step 3: Remove old detection code**

Delete these blocks entirely from `server.py`:
- The `BubbleFilterRequest` class
- The `BubbleCache` class and the `bubble_cache = BubbleCache()` instance
- The `filter_contours()` function (the large function with contour filtering logic)
- The `/filter-bubbles` endpoint (`async def filter_bubbles_endpoint`)

- [ ] **Step 4: Replace `/detect-bubbles` endpoint**

Replace the existing `detect_bubbles` function with:

```python
@app.post("/detect-bubbles", response_model=BubbleResponse)
async def detect_bubbles(request: BubbleDetectRequest):
    img_bytes = base64.b64decode(request.image)
    pil_img = Image.open(io.BytesIO(img_bytes)).convert("RGB")

    bubbles = bubble_seg.detect(
        pil_img,
        confidence=request.confidence,
        min_area=request.min_area,
        margin=request.margin,
    )

    return BubbleResponse(
        bubbles=[BubbleBox(**b) for b in bubbles],
        raw_count=len(bubbles),
        filtered_count=len(bubbles),
    )
```

Add `io` to the imports at the top if not already present (it is — used by the inpaint endpoint).

- [ ] **Step 5: Verify server starts**

Run: `cd /Users/thompson/Desktop/game/tools/manga-ocr-server && python -c "import server; print('server imports ok')"`

- [ ] **Step 6: Commit**

```bash
git add tools/manga-ocr-server/server.py
git commit -m "feat: replace Canny bubble detection with YOLOv8-seg model"
```

---

### Task 3: Rework `/inpaint` endpoint with two-stage dilation, bubble clipping, flat-fill, and crop strategy

**Files:**
- Modify: `tools/manga-ocr-server/server.py:236-293`

This is the core inpainting logic rewrite. The `/inpaint` endpoint gains four new behaviors: stage-1 glyph-edge closing, stage-2 font-scaled expansion clipped to bubble boundaries, flat-fill fast path, and text-block-aware crop windows.

- [ ] **Step 1: Replace the inpaint endpoint**

Replace the entire `inpaint_endpoint` function (from `@app.post("/inpaint"` through the end of the function) with:

```python
@app.post("/inpaint", response_model=InpaintResponse)
async def inpaint_endpoint(request: InpaintRequest):
    img_bytes = base64.b64decode(request.image)
    pil_img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    img_np = np.array(pil_img)
    h, w = img_np.shape[:2]

    print(f"[inpaint] {len(request.regions)} regions, dilate={request.dilate_size}")

    bubble_mask = bubble_seg.cached_id_mask
    max_expand = request.dilate_size

    # --- Build initial mask from text regions (3px base padding) ---
    mask_np = np.zeros((h, w), dtype=np.uint8)
    for region in request.regions:
        x0 = max(0, region.x - 3)
        y0 = max(0, region.y - 3)
        x1 = min(w, region.x + region.width + 3)
        y1 = min(h, region.y + region.height + 3)
        mask_np[y0:y1, x0:x1] = 255

    if np.count_nonzero(mask_np) == 0:
        buf = io.BytesIO()
        pil_img.save(buf, format="PNG")
        return InpaintResponse(image=base64.b64encode(buf.getvalue()).decode())

    # --- Stage 1: Close glyph edges (2px L1 diamond dilate) ---
    diamond_kernel = cv2.getStructuringElement(cv2.MORPH_CROSS, (5, 5))
    mask_np = cv2.dilate(mask_np, diamond_kernel, iterations=1)
    print(f"  stage 1: glyph-edge close done")

    # --- Stage 2: Font-scaled expansion clipped to bubble boundary ---
    if bubble_mask is not None and bubble_mask.shape == (h, w):
        expanded = mask_np.copy()
        expand_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        gray = cv2.cvtColor(img_np, cv2.COLOR_RGB2GRAY)
        white_zone = (gray > 200).astype(np.uint8) * 255

        for region in request.regions:
            rx0 = max(0, region.x)
            ry0 = max(0, region.y)
            rx1 = min(w, region.x + region.width)
            ry1 = min(h, region.y + region.height)

            roi_bubble = bubble_mask[ry0:ry1, rx0:rx1]
            nonzero_ids = roi_bubble[roi_bubble > 0]
            if len(nonzero_ids) == 0:
                # Non-bubble text: fall back to white-pixel dilation
                region_mask = np.zeros((h, w), dtype=np.uint8)
                region_mask[ry0:ry1, rx0:rx1] = mask_np[ry0:ry1, rx0:rx1]
                for _ in range(min(max_expand, 8)):
                    dilated = cv2.dilate(region_mask, expand_kernel)
                    region_mask = cv2.bitwise_and(dilated, white_zone)
                    region_mask = cv2.bitwise_or(region_mask, mask_np)
                expanded = cv2.bitwise_or(expanded, region_mask)
                continue

            dominant_id = int(np.bincount(nonzero_ids).argmax())

            font_size = region.height
            radius = max(2, min(8, int(font_size * 0.16)))
            radius = min(radius, max_expand)

            bubble_zone = (bubble_mask == dominant_id).astype(np.uint8) * 255

            region_mask = np.zeros((h, w), dtype=np.uint8)
            region_mask[ry0:ry1, rx0:rx1] = mask_np[ry0:ry1, rx0:rx1]

            for _ in range(radius):
                dilated = cv2.dilate(region_mask, expand_kernel)
                dilated = cv2.bitwise_and(dilated, bubble_zone)
                region_mask = cv2.bitwise_or(region_mask, dilated)

            expanded = cv2.bitwise_or(expanded, region_mask)

        mask_np = expanded
        print(f"  stage 2: bubble-clipped expansion done")
    else:
        # No bubble mask cached: fall back to white-pixel dilation
        if max_expand > 0:
            gray = cv2.cvtColor(img_np, cv2.COLOR_RGB2GRAY)
            white_zone = (gray > 200).astype(np.uint8) * 255
            expand_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
            expanded = mask_np.copy()
            for _ in range(max_expand):
                dilated = cv2.dilate(expanded, expand_kernel)
                expanded = cv2.bitwise_and(dilated, white_zone)
                expanded = cv2.bitwise_or(expanded, mask_np)
            mask_np = expanded
        print(f"  stage 2: fallback white-pixel dilation (no bubble mask)")

    mask_pixels = int(np.count_nonzero(mask_np))
    print(f"  mask: {mask_pixels} pixels after expansion")

    # Debug saves
    Image.fromarray(mask_np).save("/tmp/lama_debug_mask.png")
    pil_img.save("/tmp/lama_debug_input.png")

    # --- Flat-fill fast path ---
    flat_filled = 0
    if bubble_mask is not None and bubble_mask.shape == (h, w):
        bubble_ids_in_mask = np.unique(bubble_mask[mask_np > 0])
        bubble_ids_in_mask = bubble_ids_in_mask[bubble_ids_in_mask > 0]

        for bid in bubble_ids_in_mask:
            bid = int(bid)
            bubble_zone = bubble_mask == bid
            masked_in_bubble = (mask_np > 0) & bubble_zone
            unmasked_in_bubble = (~(mask_np > 0)) & bubble_zone

            unmasked_pixels = img_np[unmasked_in_bubble]
            if len(unmasked_pixels) < 10:
                continue

            stddevs = unmasked_pixels.astype(float).std(axis=0)
            if stddevs.max() < 10:
                median_color = np.median(unmasked_pixels, axis=0).astype(np.uint8)
                img_np[masked_in_bubble] = median_color
                mask_np[masked_in_bubble] = 0
                flat_filled += int(masked_in_bubble.sum())

    if flat_filled > 0:
        print(f"  flat-fill: {flat_filled} pixels filled, skipping LaMa for those")

    # --- LaMa inference on remaining masked pixels ---
    remaining = int(np.count_nonzero(mask_np))
    if remaining == 0:
        print(f"  all pixels flat-filled, skipping LaMa entirely")
        result_img = Image.fromarray(img_np)
    else:
        print(f"  running LaMa on {remaining} remaining pixels")

        # Build crop windows from text regions (1.7x enlarge)
        crop_windows = []
        for region in request.regions:
            cx = region.x + region.width / 2
            cy = region.y + region.height / 2
            cw = region.width * 1.7
            ch = region.height * 1.7
            cx0 = max(0, int(cx - cw / 2))
            cy0 = max(0, int(cy - ch / 2))
            cx1 = min(w, int(cx + cw / 2))
            cy1 = min(h, int(cy + ch / 2))
            # Only include if this crop has remaining mask pixels
            if np.count_nonzero(mask_np[cy0:cy1, cx0:cx1]) > 0:
                crop_windows.append((cx0, cy0, cx1, cy1))

        if not crop_windows:
            # Fallback: contour-based crops
            contours, _ = cv2.findContours(mask_np, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for cnt in contours:
                x, y, bw, bh = cv2.boundingRect(cnt)
                crop_windows.append((x, y, x + bw, y + bh))

        # Merge overlapping windows
        crop_windows = _merge_crop_windows(crop_windows)

        result_np = img_np.copy()
        mask_pil = Image.fromarray(mask_np)
        result_img_pil = Image.fromarray(img_np)

        for cx0, cy0, cx1, cy1 in crop_windows:
            lama._forward_crop(result_np, mask_np, cx0, cy0, cx1, cy1)

        result_img = Image.fromarray(result_np)

    result_img.save("/tmp/lama_debug_output.png")
    print(f"  done")

    buf = io.BytesIO()
    result_img.save(buf, format="PNG")
    return InpaintResponse(image=base64.b64encode(buf.getvalue()).decode())
```

- [ ] **Step 2: Add the crop window merge helper**

Add this function above the inpaint endpoint (after the `InpaintResponse` class):

```python
def _merge_crop_windows(windows: list[tuple]) -> list[tuple]:
    if not windows:
        return []
    windows = sorted(windows, key=lambda w: (w[1], w[0]))
    merged = [list(windows[0])]
    for x0, y0, x1, y1 in windows[1:]:
        prev = merged[-1]
        if x0 <= prev[2] and y0 <= prev[3]:
            prev[2] = max(prev[2], x1)
            prev[3] = max(prev[3], y1)
        else:
            merged.append([x0, y0, x1, y1])
    return [tuple(m) for m in merged]
```

- [ ] **Step 3: Start the server and verify it launches**

Run: `cd /Users/thompson/Desktop/game/tools/manga-ocr-server && python server.py`

Expected: Server starts, loads all three models (manga-ocr, lama-manga, bubble-seg), listens on port 8080.

- [ ] **Step 4: Commit**

```bash
git add tools/manga-ocr-server/server.py
git commit -m "feat: rework inpaint endpoint with two-stage dilation, bubble clipping, flat-fill, and crop strategy"
```

---

### Task 4: Simplify WorkspaceViewModel — remove Canny properties and simplify detectBubbles()

**Files:**
- Modify: `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift:67-80, 259-313`

- [ ] **Step 1: Remove Canny-related properties and add bubbleConfidence**

In `WorkspaceViewModel.swift`, find and remove these property declarations (around lines 67-80):

```swift
    var bubbleCannyLow: Double = 50
    var bubbleCannyHigh: Double = 150
    var bubbleDilateIterations: Double = 2
```

And remove these filter properties:

```swift
    var bubbleWhiteThreshold: Double = 200
    var bubbleMinFillRatio: Double = 0.6
    var bubbleMaxAspectRatio: Double = 6
```

Keep `bubbleMinArea`, `bubbleMargin`, `bubbleRawCount`, `bubbleFilteredCount`.

Add a new property near the kept bubble properties:

```swift
    var bubbleConfidence: Double = 0.5
```

- [ ] **Step 2: Simplify detectBubbles()**

Replace the `detectBubbles()` function (around lines 259-291) with:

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
                "confidence": bubbleConfidence,
                "min_area": Int(bubbleMinArea),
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
```

- [ ] **Step 3: Remove filterBubblesLive()**

Delete the entire `filterBubblesLive()` function (around lines 293-313):

```swift
    func filterBubblesLive() async {
        // ... entire function
    }
```

- [ ] **Step 4: Verify it compiles**

Run: `cd /Users/thompson/Desktop/game && xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO -destination 'platform=macOS' build 2>&1 | tail -20`

Expected: Build may fail due to `DetectionTuningPanel.swift` referencing removed properties — that's expected and fixed in Task 5.

- [ ] **Step 5: Commit**

```bash
git add NEKO/NEKO/ViewModels/WorkspaceViewModel.swift
git commit -m "refactor: simplify WorkspaceViewModel — remove Canny properties, add bubbleConfidence"
```

---

### Task 5: Simplify DetectionTuningPanel — replace bubble detection UI

**Files:**
- Modify: `NEKO/NEKO/Views/DetectionTuningPanel.swift:102-161`

- [ ] **Step 1: Replace the bubbleDetectionSection**

Replace the entire `bubbleDetectionSection` computed property (lines 102-161) with:

```swift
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
                Task { await viewModel.detectBubbles() }
            } label: {
                Label("Re-detect Bubbles", systemImage: "arrow.clockwise")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)
            .disabled(viewModel.isProcessing || viewModel.selectedPage == nil)

            LabeledContent("Detected") {
                Text("\(viewModel.bubbleFilteredCount)")
                    .font(.caption.monospaced())
                    .foregroundStyle(.green)
            }
            .font(.caption)
        }
    }
```

- [ ] **Step 2: Remove references to deleted slider helpers**

Search for any remaining references to `bubbleCannyLow`, `bubbleCannyHigh`, `bubbleDilateIterations`, `bubbleWhiteThreshold`, `bubbleMinFillRatio`, `bubbleMaxAspectRatio`, or `filterBubblesLive` in `DetectionTuningPanel.swift`. The old `bubbleDetectionSection` used `bubbleSlider` and `bubbleLiveSlider` helper functions. Check if those helpers are still used by anything else. If `bubbleSlider` is now unused, delete it. If `bubbleLiveSlider` is now unused, delete it.

Looking at the current code: `bubbleSlider` was used only for Canny Low, Canny High, and Dilate Iterations. `bubbleLiveSlider` was used only for the bubble filter sliders. Both are now unused.

Delete the `bubbleSlider` function (around lines 163-175):

```swift
    private func bubbleSlider(_ label: String, value: Binding<Double>, range: ClosedRange<Double>, step: Double, format: String) -> some View {
        // ... entire function
    }
```

Delete the `bubbleLiveSlider` function (around lines 177-195):

```swift
    private func bubbleLiveSlider(_ label: String, value: Binding<Double>, range: ClosedRange<Double>, step: Double, format: String) -> some View {
        // ... entire function
    }
```

- [ ] **Step 3: Verify it compiles**

Run: `cd /Users/thompson/Desktop/game && xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO -destination 'platform=macOS' build 2>&1 | tail -20`

Expected: BUILD SUCCEEDED

- [ ] **Step 4: Commit**

```bash
git add NEKO/NEKO/Views/DetectionTuningPanel.swift
git commit -m "refactor: simplify bubble detection UI — model confidence replaces Canny tuning sliders"
```

---

### Task 6: End-to-end integration test

**Files:** None (manual testing)

- [ ] **Step 1: Start the Python server**

Run: `cd /Users/thompson/Desktop/game/tools/manga-ocr-server && python server.py`

Verify output shows all three models loading:
```
[manga-ocr] ...
[lama-manga] loaded model on cpu
[bubble-seg] loaded YOLOv8-seg model
```

- [ ] **Step 2: Test bubble detection endpoint**

With the server running, test with a sample manga page. Use any base64-encoded manga page image:

```bash
curl -s -X POST http://localhost:8080/detect-bubbles \
  -H "Content-Type: application/json" \
  -d '{"image": "<base64>", "confidence": 0.5}' | python -m json.tool | head -20
```

Verify response has `bubbles` array with `x`, `y`, `width`, `height` entries, plus `raw_count` and `filtered_count`.

- [ ] **Step 3: Test inpainting with bubble-clipped dilation**

Run a manga page through detect-bubbles first (to cache the bubble mask), then call `/inpaint` with text regions. Check `/tmp/lama_debug_mask.png` to verify the mask is clipped to bubble boundaries.

- [ ] **Step 4: Build and run NEKO app**

Open `NEKO/NEKO.xcodeproj` in Xcode, build and run. Verify:
1. Detection Tuning panel shows "Bubble Detection" with Confidence slider and Re-detect button
2. Old Canny sliders, Bubble Filters, and Bubble Stats sections are gone
3. "Inpainting (LaMa)" section with Mask Padding slider is still present
4. Load a manga page, run detection in "Bubbles" mode — bubbles should be detected
5. Run inpainting — text should be removed with bubble-clipped masks

- [ ] **Step 5: Commit (if any fixes were needed)**

```bash
git add -A
git commit -m "fix: integration test fixes for bubble segmentation pipeline"
```
