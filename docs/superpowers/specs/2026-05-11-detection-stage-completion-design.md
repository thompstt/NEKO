# Detection Stage Completion Design

**Goal:** Complete the DETECT pipeline stage by adding text segmentation masking (comic-text-detector UNet) and font detection (YuzuMarker.FontDetection) alongside the existing RT-DETR text/bubble detector. All three models run automatically when detection is triggered.

**Architecture:** Scheduler-level orchestration with separate provider classes. The scheduler runs RT-DETR first, then fans out to the segmenter and font detector in parallel via `asyncio.gather`. Each provider has its own resource semaphore. The registry gains a role-based auxiliary provider concept so multiple providers can serve a single pipeline stage.

---

## 1. Data Model Changes

### New `FontHints` dataclass (`neko/core/models.py`)

```python
@dataclass(frozen=True)
class FontHints:
    text_color: tuple[int, int, int]       # RGB 0-255
    stroke_color: tuple[int, int, int]     # RGB 0-255
    stroke_width: float                     # pixels, 0 = no stroke
    font_size: float                        # pixels
    line_spacing: float                     # ratio, 1.0 = single-spaced
    direction: str                          # "horizontal" or "vertical"
    angle: float                            # degrees, -90 to +90
```

### Extended `TextRegion`

Add one optional field:

```python
@dataclass(frozen=True)
class TextRegion:
    bounding_box: tuple[float, float, float, float]
    contour_points: list[tuple[float, float]] | None = None
    region_type: RegionType = RegionType.BUBBLE
    block_type: BlockType = BlockType.TEXT
    confidence: float = 0.0
    font_hints: FontHints | None = None     # NEW
```

`DetectionResult` is unchanged — its existing `mask` field (currently always `None`) will carry the segmentation mask, and `regions` carry font hints inline.

---

## 2. New Providers

### 2a. CTD Segmenter (`neko/providers/detection/ctd_segmenter.py`)

**Model:** `mayocream/comic-text-detector-onnx` / `comic-text-detector.onnx` (~95MB)

**Base class:** New `SegmenterProvider` in `neko/providers/base.py`:
```python
class SegmenterProvider(BaseProvider, ABC):
    @abstractmethod
    async def segment(self, image: bytes) -> np.ndarray: ...
```

**Provider attributes:**
- `name = "ctd-segmenter"`
- `stage = PipelineStage.DETECT`
- `resource_type = ResourceType.GPU`
- `role = "segmenter"`

**Preprocessing:**
1. Open image as PIL RGB
2. Compute aspect-ratio-preserving resize: longest side = 640
3. Pad right/bottom with zeros to 640x640
4. Convert to float32, divide by 255 (range `[0, 1]`)
5. Transpose to `(1, 3, 640, 640)` NCHW

No ImageNet normalization — just `pixel / 255`.

**Inference:**
- ONNX session with `CPUExecutionProvider`
- Single input tensor `images`
- Single output tensor: `(1, 1, 640, 640)` sigmoid-activated probability mask

**Postprocessing:**
1. Extract `output[0, 0]` → 2D array `(640, 640)`
2. Crop to valid region (remove padding): `mask[:resized_h, :resized_w]`
3. Resize to original image dimensions using nearest-neighbor interpolation
4. Threshold at `60/255 ≈ 0.235` → binary (0 or 255, uint8)
5. Morphological dilation with radius 3 (expands mask edges for clean inpainting)

**Output:** `np.ndarray` shape `(orig_h, orig_w)`, dtype uint8, values 0 or 255.

### 2b. Font Detector (`neko/providers/detection/font_detector.py`)

**Model:** `ogkalu/yuzumarker-font-detection-onnx` / `font-detector.onnx` (~180MB)

**Base class:** New `FontDetectorProvider` in `neko/providers/base.py`:
```python
class FontDetectorProvider(BaseProvider, ABC):
    @abstractmethod
    async def detect_fonts(self, image: bytes, regions: list[TextRegion]) -> list[FontHints]: ...
```

**Provider attributes:**
- `name = "yuzumarker-font"`
- `stage = PipelineStage.DETECT`
- `resource_type = ResourceType.CPU`
- `role = "font_detector"`

**Preprocessing (per text region):**
1. Open source image as PIL RGB
2. For each `TextRegion`, crop bounding box from source image
3. Resize crop to 512x512 (forced square, bicubic interpolation)
4. Convert to float32, divide by 255 (range `[0, 1]`)
5. Transpose to `(3, 512, 512)` CHW
6. Stack all crops into batch: `(B, 3, 512, 512)`

No ImageNet normalization — just `pixel / 255`.

**Inference:**
- ONNX session with `CPUExecutionProvider`
- Single input tensor
- Single output tensor: `(B, 6162)`

**Output tensor layout:**

| Index range | Count | Meaning |
|---|---|---|
| `[0:6150)` | 6150 | Font class logits (unused for now — requires label map) |
| `[6150:6152)` | 2 | Direction logits: `[horizontal, vertical]` |
| `[6152:6162)` | 10 | Regression values (pre-sigmoid) |

**Regression decoding** (after sigmoid):

| Index | Field | Decode |
|---|---|---|
| 0-2 | `text_color` RGB | `sigmoid(x) * 255` → uint8 |
| 3 | `font_size` | `sigmoid(x) * crop_width` (original crop width, not 512) |
| 4 | `stroke_width` | `sigmoid(x) * crop_width` |
| 5-7 | `stroke_color` RGB | `sigmoid(x) * 255` → uint8 |
| 8 | `line_spacing` | `1.0 + (sigmoid(x) * crop_width) / font_size` |
| 9 | `angle` | `(sigmoid(x) - 0.5) * 180.0` degrees |

**Color normalization:**
- Near-black (all channels ≤ 60 gray / ≤ 12 chromatic): snap to `(0, 0, 0)`
- Near-white (all channels ≥ 195 gray / ≥ 243 chromatic): snap to `(255, 255, 255)`
- If stroke enabled and text/stroke colors within 16 per channel: disable stroke (`stroke_width = 0`)

**Output:** `list[FontHints]`, one per input region, same order.

---

## 3. Registry Changes

### Provider Roles

Add a `role` attribute to `BaseProvider`:

```python
class BaseProvider(ABC):
    name: str
    stage: PipelineStage
    resource_type: ResourceType
    role: str = "primary"  # NEW — "primary", "segmenter", or "font_detector"
```

### Registry Methods

The `ProviderRegistry` currently stores providers by stage+name. Extend with:

- `register()` — unchanged, stores provider by `(stage, name)` as before
- `get_active(stage)` — unchanged, returns the primary provider for the stage
- `get_auxiliaries(stage) -> list[BaseProvider]` — NEW, returns all non-primary providers registered for the stage (filtered by `role != "primary"`)

Auxiliary providers are not "active/inactive" switchable — if registered, they run. This keeps the UX simple: the user picks which detector to use (RT-DETR vs Google Vision), but segmentation and font detection always run alongside whichever detector is active.

---

## 4. Scheduler Changes

### DETECT Dispatch

Current `_dispatch()` for DETECT:

```python
result = await provider.detect(session.image)
```

New flow in `_dispatch()`:

```python
# 1. Run primary detector
result = await provider.detect(session.image)

# 2. Get auxiliaries
auxiliaries = self._registry.get_auxiliaries(PipelineStage.DETECT)
segmenter = next((a for a in auxiliaries if a.role == "segmenter"), None)
font_detector = next((a for a in auxiliaries if a.role == "font_detector"), None)

# 3. Run auxiliaries in parallel
tasks = []
if segmenter:
    tasks.append(self._run_auxiliary(segmenter, "segment", session.image))
if font_detector:
    tasks.append(self._run_auxiliary(font_detector, "detect_fonts", session.image, result.regions))

aux_results = await asyncio.gather(*tasks, return_exceptions=True)

# 4. Compose final result
mask = None
enriched_regions = list(result.regions)

for aux_result in aux_results:
    if isinstance(aux_result, Exception):
        continue  # auxiliary failure is non-fatal
    if isinstance(aux_result, np.ndarray):
        mask = aux_result
    elif isinstance(aux_result, list):  # list[FontHints]
        enriched_regions = _attach_font_hints(result.regions, aux_result)

return DetectionResult(regions=enriched_regions, mask=mask, metadata=result.metadata)
```

### `_run_auxiliary` Helper

Handles lazy loading and semaphore acquisition for auxiliary providers, mirroring the existing `run_stage` pattern:

1. Load provider if not loaded (with progress callback)
2. Acquire resource semaphore
3. Call the provider method
4. Release semaphore

### Error Handling

Auxiliary failures are non-fatal. If the segmenter crashes, detection still succeeds with `mask=None`. If font detection fails, regions have `font_hints=None`. Errors are logged but don't block the pipeline.

---

## 5. Model Registration

In `main.py` lifespan, register all three models:

```python
model_registry.add(
    repo_id="ogkalu/comic-text-and-bubble-detector",
    filename="detector.onnx",
    stage="detect",
    builtin=True,
)
model_registry.add(
    repo_id="mayocream/comic-text-detector-onnx",
    filename="comic-text-detector.onnx",
    stage="detect",
    builtin=True,
)
model_registry.add(
    repo_id="ogkalu/yuzumarker-font-detection-onnx",
    filename="font-detector.onnx",
    stage="detect",
    builtin=True,
)
```

Register both new providers:

```python
registry.register(CTDSegmenter(model_manager))
registry.register(FontDetector(model_manager))
```

All three models appear in Settings under the detect stage. Existing cache-aware status logic works for all.

---

## 6. Session Persistence

No new session files needed:

- `detect.json` already serializes regions (including the new `font_hints` field as nested JSON) and metadata
- `detect_mask.npy` already handles the numpy mask — currently always skipped because mask is `None`, now populated by the segmenter

The `_serialize_detection` / `_deserialize_detection` methods in `session.py` need to handle `FontHints` serialization (dataclass → dict → JSON and back). Since `FontHints` is a simple flat dataclass of primitives, `dataclasses.asdict()` handles serialization and `FontHints(**d)` handles deserialization.

---

## 7. Files Changed

| File | Change |
|---|---|
| `neko/core/models.py` | Add `FontHints` dataclass, add `font_hints` field to `TextRegion` |
| `neko/providers/base.py` | Add `role` to `BaseProvider`, add `SegmenterProvider` and `FontDetectorProvider` ABCs |
| `neko/providers/detection/ctd_segmenter.py` | NEW — CTD segmentation provider |
| `neko/providers/detection/font_detector.py` | NEW — YuzuMarker font detection provider |
| `neko/runtime/registry.py` | Add `get_auxiliaries()` method |
| `neko/pipeline/scheduler.py` | Extend DETECT dispatch to run auxiliaries in parallel |
| `neko/pipeline/session.py` | Handle `FontHints` in detection serialization/deserialization |
| `neko/main.py` | Register new providers and models |
| `tests/test_providers/test_ctd_segmenter.py` | NEW — segmenter tests |
| `tests/test_providers/test_font_detector.py` | NEW — font detector tests |
| `tests/test_runtime/test_registry.py` | Test `get_auxiliaries()` |
| `tests/test_pipeline/test_scheduler.py` | Test auxiliary dispatch, parallel execution, error handling |
