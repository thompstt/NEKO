# Bubble Detection Pre-Processing Design

Add speech bubble detection as a pre-processing step before text detection. Detect manga speech bubbles via edge-based contour analysis, crop each bubble, and send individual crops to the Vision API for more accurate text detection. Tunable parameters exposed in the Detection Tuning Panel with live filtering against cached contours.

## Motivation

Google Vision's full-page text detection misses ~5% of text — typically isolated small characters inside speech bubbles ("フン", "しい", "あ"). The full page has too much visual noise (action lines, screentones, art) for the API to find these. Cropping individual bubble interiors gives the API a clean white background with clear text, dramatically improving detection of small/isolated characters.

## Component 1: Bubble Detection Endpoints

Add two endpoints to the existing manga-ocr Python server (`tools/manga-ocr-server/server.py`).

### `POST /detect-bubbles` — Full Detection

Runs the complete pipeline: Canny edge detection → dilate → find inner contours → cache raw contours → apply filters → return bubble bounding boxes.

**Request:**
```json
{
  "image": "<base64 PNG>",
  "canny_low": 50,
  "canny_high": 150,
  "dilate_iterations": 2,
  "min_area": 3000,
  "white_threshold": 200,
  "min_fill_ratio": 0.6,
  "max_aspect_ratio": 6.0,
  "margin": 5
}
```

All parameters optional with defaults shown.

**Response:**
```json
{
  "bubbles": [
    {"x": 543, "y": 544, "width": 97, "height": 146},
    {"x": 849, "y": 605, "width": 95, "height": 124}
  ],
  "raw_count": 23,
  "filtered_count": 18
}
```

**Algorithm (refined from prototype):**
1. Convert to grayscale
2. Canny edge detection with `canny_low`/`canny_high` thresholds
3. Dilate edges with elliptical kernel to close gaps (`dilate_iterations`)
4. Find contours using `RETR_CCOMP` — only keep inner contours (bubble interiors)
5. Cache raw contours + grayscale image in memory
6. Apply filters (see below)
7. Return filtered bubble bounding boxes

**Filters applied to each contour:**
- Area >= `min_area`
- Bounding box width < 50% of image width AND height < 50% of image height
- Aspect ratio (max dim / min dim) <= `max_aspect_ratio`
- Interior mean pixel value >= `white_threshold` (bubble is white inside)
- Fill ratio (white pixels / total pixels in bounding box) >= `min_fill_ratio`
- Solidity (contour area / convex hull area) >= 0.5 (rejects irregular art regions)
- Interior has >= 2% dark pixels (contains text-like content)

### `POST /filter-bubbles` — Live Filter

Applies new filter parameters against cached contours. No edge detection rerun.

**Request:**
```json
{
  "min_area": 3000,
  "white_threshold": 200,
  "min_fill_ratio": 0.6,
  "max_aspect_ratio": 6.0,
  "margin": 5
}
```

**Response:** Same format as `/detect-bubbles`.

Returns 404 if no cached contours exist.

### Server-Side Cache

A single in-memory variable holding:
- Raw contours from the last `/detect-bubbles` call
- Grayscale image (needed for whiteness/fill checks)
- Original image dimensions

Replaced on each new `/detect-bubbles` call. No persistence — cache is lost on server restart.

### Dependencies

Add `opencv-python-headless` to `tools/manga-ocr-server/requirements.txt`.

## Component 2: Pipeline Integration

### Detection Modes

Three modes controlled by a segmented picker in the Detection Tuning Panel:

| Mode | Behavior |
|------|----------|
| Full Page | Existing behavior — send full page to Vision API |
| Bubbles Only | Detect bubbles → crop each → detect text per crop → map back to page coordinates |
| Full Page + Bubbles | Run both, merge results, deduplicate |

### Bubble Detection Flow (in WorkspaceViewModel)

1. Send full page image (base64) to `POST /detect-bubbles` on the manga-ocr server
2. Receive bubble bounding boxes
3. For each bubble, crop that region from the original `CGImage`
4. Send each crop through the configured detector (`CloudTextDetector` or `LocalTextDetector`)
5. Map detected text regions back to page coordinates by adding the bubble's origin (x, y) offset to each region's bounding box
6. Store as raw detected regions (with bubble-only, or merged with full-page results)

### Deduplication (Full Page + Bubbles mode)

When merging full-page and bubble-detected regions:
- For each bubble-detected region, check if it overlaps >50% with any full-page region
- If overlap: keep the bubble-detected region (more precise crop = better detection)
- If no overlap: keep both

### Coordinate Mapping

Bubble crops produce text regions in crop-local coordinates. Map back to page coordinates:
```
pageRegion.x = cropRegion.x + bubble.x
pageRegion.y = cropRegion.y + bubble.y
pageRegion.width = cropRegion.width
pageRegion.height = cropRegion.height
```

## Component 3: Detection Tuning Panel Updates

Add a "Bubble Detection" section to `DetectionTuningPanel.swift`, between API Settings and Live Filters.

### Mode Picker

Segmented picker: "Full Page" | "Bubbles" | "Full Page + Bubbles". Default: "Full Page" (preserves current behavior).

### Bubble Detection Controls

Only visible when mode includes bubbles. Two groups:

**Edge Detection (requires rerun):**
| Control | Type | Range | Default |
|---------|------|-------|---------|
| Canny Low | Slider | 10 – 150 | 50 |
| Canny High | Slider | 50 – 300 | 150 |
| Dilate Iterations | Slider | 1 – 5 | 2 |
| Re-detect Bubbles | Button | — | — |

**Bubble Filters (live — calls `/filter-bubbles`):**
| Control | Type | Range | Default |
|---------|------|-------|---------|
| Min Area | Slider | 500 – 10000 | 3000 |
| White Threshold | Slider | 150 – 255 | 200 |
| Min Fill Ratio | Slider | 0.3 – 1.0 | 0.6 |
| Max Aspect Ratio | Slider | 2 – 10 | 6 |
| Margin | Slider | 0 – 20 | 5 |

**Bubble Stats:**
- Raw contours: N
- After filters: N
- Filtered out: N

### Bubble Overlay on Canvas

Detected bubbles are shown as green dashed rectangles on the canvas (distinct from the blue text detection boxes). This lets the user see what the bubble detector found before running text detection on the crops.

## Files Changed

**Modified files:**
- `tools/manga-ocr-server/server.py` — add `/detect-bubbles` and `/filter-bubbles` endpoints, add OpenCV import
- `tools/manga-ocr-server/requirements.txt` — add `opencv-python-headless`
- `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift` — add detection mode state, bubble detection logic, coordinate mapping, deduplication, bubble overlay data
- `NEKO/NEKO/Views/DetectionTuningPanel.swift` — add bubble detection section with mode picker, sliders, stats
- `NEKO/NEKO/Views/CanvasView.swift` — render bubble overlay rectangles (green dashed)

## Out of Scope

- Bubble shape refinement (oval masking instead of bounding box crops)
- Training a custom bubble detection model
- Automatic optimal parameter selection
- Manual bubble add/edit/delete
