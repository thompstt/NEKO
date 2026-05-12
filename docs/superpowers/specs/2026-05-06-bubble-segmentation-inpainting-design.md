# Bubble Instance Segmentation + Two-Stage Mask Refinement

**Goal:** Replace Canny-based bubble detection with YOLOv8-seg instance segmentation, and rework the inpainting mask pipeline with two-stage dilation, bubble-clipped expansion, flat-fill fast path, and text-block-aware crop windows.

**Architecture:** The Python server gains a third model (speech-bubble-segmentation) loaded at startup. Bubble detection switches from Canny edges to a single model inference. The inpaint endpoint uses the cached per-bubble ID mask to constrain dilation and skip LaMa on uniform bubbles. The Swift client simplifies — fewer parameters sent, same response shapes.

**Tech Stack:** ultralytics (YOLOv8-seg inference), existing PyTorch/LaMa stack, existing Swift/SwiftUI client.

---

## 1. New Model: Speech Bubble Segmentation

**Model:** `mayocream/speech-bubble-segmentation` — YOLOv8-seg instance segmentation trained on manga speech bubbles.

**Loading:** Downloaded from HuggingFace via `huggingface_hub.hf_hub_download` at startup, loaded with `ultralytics.YOLO`. Sits alongside manga-ocr and lama-manga as the third server-resident model.

**Output:** Per-instance contour masks with bounding boxes and confidence scores. The server paints these into a single grayscale ID mask (1–255), largest bubbles first so smaller overlapping bubbles retain their own ID.

## 2. Revised `/detect-bubbles` Endpoint

**Replaces:** The current Canny edge detection + contour filtering pipeline, the `/filter-bubbles` endpoint, and the `BubbleCache` class.

**New request schema:**
- `image`: base64 PNG (required)
- `confidence`: float 0.0–1.0, default 0.5 (model confidence threshold)
- `min_area`: int, default 3000 (post-filter on detected bubble area)
- `margin`: int, default 5 (bbox expansion in pixels)

**Dropped parameters:** `canny_low`, `canny_high`, `dilate_iterations`, `white_threshold`, `min_fill_ratio`, `max_aspect_ratio`.

**Processing:**
1. Decode image, run YOLOv8-seg inference with the confidence threshold.
2. Sort detected instances by area descending (largest first).
3. Paint per-instance contour masks into a grayscale ID image: bubble 0 gets ID=1, bubble 1 gets ID=2, ..., capped at 255.
4. Cache the ID mask server-side, keyed to the image dimensions + hash (or simply overwrite a single cached slot — only one image is processed at a time in NEKO's workflow).
5. Extract bounding boxes from each instance, apply margin expansion.

**Response:** Same `BubbleResponse` shape — `bubbles: list[BubbleBox]`, `raw_count`, `filtered_count`. Client code doesn't change.

**Removed:** `/filter-bubbles` endpoint. The model's confidence threshold replaces the manual filter chain.

## 3. Revised `/inpaint` Endpoint

The inpaint endpoint gains four new behaviors. The request schema stays the same (`image`, `regions`, `dilate_size`).

### 3a. Stage 1 — Close Glyph Edges

Before any expansion, dilate the initial text-region mask by 2px using L1 (diamond) structuring element. This closes anti-aliased glyph edges and thin strokes that bounding boxes might clip tightly.

### 3b. Stage 2 — Font-Scaled Expansion Clipped to Bubble Boundary

For each text region:
1. Estimate font size from bounding box height: `font_size = region.height`.
2. Compute expansion radius: `radius = int(font_size * 0.16)`, clamped to [2, 8] pixels.
3. Iteratively dilate region's mask area by `radius` pixels.
4. At each iteration, AND with the cached bubble ID mask — the region's dominant bubble ID is the most common non-zero ID within the region's bounding box (mode of nonzero pixels). If no bubble ID is found (region is outside all bubbles), treat as non-bubble text (see below). Expansion pixels that would enter a different bubble ID (or no bubble) are rejected.

For text regions whose center falls outside any bubble (SFX, narration, sound effects), fall back to the current white-pixel-constrained dilation using `dilate_size` as the iteration cap. This preserves existing behavior for non-bubble text.

The `dilate_size` parameter from the request serves as a global max cap on expansion iterations, applied on top of the font-scaled radius.

### 3c. Flat-Fill Fast Path

Before running LaMa, iterate over each bubble ID present in the final mask:
1. Find all pixels within that bubble ID that are NOT masked (the unmasked interior).
2. Compute per-channel stddev of those pixels.
3. If max(stddev_r, stddev_g, stddev_b) < 10, the bubble interior is uniform. Fill all masked pixels within this bubble ID with the median RGB color. Remove these pixels from the mask.

Bubbles that pass the stddev check skip LaMa entirely.

### 3d. Text-Block-Aware Crop Strategy

For remaining mask pixels that need LaMa inference (after flat-fill):
1. Build crop windows from text region bounding boxes: enlarge each by 1.7x (centered on the region).
2. Merge overlapping crop windows.
3. Clamp to image bounds, pad to mod-8.
4. Run LaMa on each crop independently, composite results back.

This replaces the current "full image if under CROP_TRIGGER" approach. Each crop gives LaMa focused semantic context around the text region rather than processing the entire page.

If no text regions produced mask pixels (edge case), fall back to contour-based crop windows from the mask itself.

## 4. Swift Client Changes

### `WorkspaceViewModel`

- `detectBubbles()`: Simplify request body — send only `image`, `confidence`, `min_area`, `margin`. Drop Canny parameters.
- Remove properties: `bubbleCannyLow`, `bubbleCannyHigh`, `bubbleDilateIterations`, `bubbleWhiteThreshold`, `bubbleMinFillRatio`, `bubbleMaxAspectRatio`.
- Add property: `bubbleConfidence: Double = 0.5`.
- Keep: `bubbleMinArea`, `bubbleMargin` (still useful as post-filters).
- The `detectTextInBubbles()` flow is unchanged — it uses the bounding boxes from the response, which have the same shape.

### `DetectionTuningPanel`

- **Remove** the "Edge Detection" subsection (Canny Low, Canny High, Dilate Iterations sliders + Re-detect Bubbles button).
- **Remove** the "Bubble Filters" subsection (Min Area, White Threshold, Fill Ratio, Max Aspect, Margin sliders).
- **Remove** the "Bubble Stats" subsection (raw contours / after filters / filtered out counters).
- **Add** a "Bubble Detection" section with:
  - Confidence slider (0.0–1.0, default 0.5)
  - A Re-detect button
  - Detected count display
- **Keep** the "Inpainting (LaMa)" section with the Mask Padding slider (controls global max expansion cap).

### `LocalInpainter`

No changes. Already sends `image + regions + dilate_size`. Server handles bubble mask internally.

### `BubbleDetectRequest` (server-side model)

New schema with `image`, `confidence`, `min_area`, `margin`. The `BubbleResponse` shape is unchanged.

## 5. Server-Side Caching

The bubble ID mask is stored as a single numpy array on the server. It's overwritten each time `/detect-bubbles` is called. When `/inpaint` is called, it reads the cached mask. If no cached mask exists (e.g., server restarted between detect and inpaint), the inpaint endpoint falls back to the current unconstrained dilation behavior — no crash, just degraded quality.

## 6. Dependencies

- `ultralytics` pip package added to `requirements.txt`
- Model `mayocream/speech-bubble-segmentation` auto-downloads from HuggingFace on first server startup (same pattern as lama-manga via `hf_hub_download`)

## 7. What Does NOT Change

- manga-ocr model and `/ocr` endpoint
- LaMa model (`lama_manga.py`) and `MangaInpainter` class internals
- `ImageInpainter` protocol
- `CloudInpainter`
- OCR and translation pipeline flow
- Three detection modes (fullPage, bubblesOnly, fullPageAndBubbles)
- Debug image saving to `/tmp/` (cleanup is a separate concern)

## 8. Removed Code

- `BubbleCache` class and its `contours`, `hierarchy`, `gray`, `img_color` fields
- `/filter-bubbles` endpoint and `BubbleFilterRequest` model
- `filter_contours()` function and all Canny/contour filtering logic
- Canny-related properties in `WorkspaceViewModel` (`bubbleCannyLow`, `bubbleCannyHigh`, `bubbleDilateIterations`, `bubbleWhiteThreshold`, `bubbleMinFillRatio`, `bubbleMaxAspectRatio`)
- Bubble Stats UI section in `DetectionTuningPanel`
- Bubble Filters UI section in `DetectionTuningPanel`
- Edge Detection UI section in `DetectionTuningPanel`

## 9. Future Concerns and Ideas

Items from the Koharu pipeline analysis that are not in scope for this implementation but worth revisiting:

### Tier 3: Glyph-Level Text Mask Segmentation
Koharu uses a dedicated text segmentation model (`manga-text-segmentation-2025` or CTD's UNet side-output) to produce a per-pixel probability map of text glyphs. This is AND-gated with text block bounding boxes via `refine_segmentation_mask` (pixel survives iff prob > 60 AND inside a text block, then dilate by L1 radius 2, then re-clip to bounds). The result is a precise glyph-level mask instead of our bounding-box rectangles. This would improve mask precision, reduce unnecessary inpainting of clean bubble interior, and make the flat-fill fast path more effective. Highest-impact quality improvement after bubble segmentation.

### Text Detection Model Replacement
Koharu uses `comic-text-detector` — a three-network ensemble (YOLOv5 for text-block bboxes, UNet for semantic segmentation, DBNet for per-line polygon detection). This provides font size estimates (used for dilation radius scaling), line-level polygons (for OCR on rotated text), and the segmentation map (see above). Replacing Apple/Google Vision with this would give us native font size instead of our bbox-height approximation, and would unlock the segmentation mask pathway. Trade-off: adds another model to load, and Vision works well enough for bounding boxes.

### Incremental Inpainting Compositing
Koharu composites onto the previous `Inpainted` image rather than always re-processing from source. When the user re-runs inpainting on a single region (repair brush), only that region is re-inpainted — clean areas aren't touched. This prevents quality degradation from redundant LaMa passes and enables efficient manual touch-ups. Relevant once manual region editing is implemented.

### Repair Brush Mode
Koharu's `PipelineRunOptions::region` lets the user paint a freeform region. The inpainter clips both segment and bubble masks to that region and composites onto the previous inpainted image. Combined with incremental compositing, this gives a Photoshop-like "heal brush" workflow for manual cleanup.

### AOT Inpainting Model
Koharu uses AOT (Aggregated Contextual Transformations) as their default inpainter, with LaMa as a fallback. AOT may produce better results for certain mask shapes. Worth evaluating as an alternative or complement to LaMa once the mask pipeline is solid.

### Renderer Bubble-Aware Layout
Koharu's renderer uses the bubble ID mask to determine text layout boxes — translated text fills the actual bubble interior contour, not just the original text bounding box. This produces more natural-looking typeset results. Relevant when improving the typesetting stage.

### Font Prediction Model
Koharu uses `yuzumarker-font-detection` (multi-label CNN) to predict the source font family and text color per block. The renderer uses this to match styling. Could improve typeset quality if added alongside renderer improvements.

### Engine DAG Architecture
Koharu's pipeline uses an artifact-based dependency graph (`needs`/`produces` declarations per engine) with topological sort for execution order. This enables automatic parallelism (e.g., OCR and inpainting run concurrently since neither depends on the other) and partial re-runs (only re-execute what's invalidated). Worth considering if NEKO's pipeline grows to 5+ stages, but over-engineering for the current 3-stage setup.

### Remove Debug Image Saving
The `/inpaint` endpoint currently saves debug images to `/tmp/lama_debug_*.png`. Should be removed or gated behind a debug flag before shipping.
