# Model Management — Server Registry + Client Settings

**Date:** 2026-05-08
**Status:** Approved
**Depends on:** [NEKO Frontend Refactor](2026-05-08-neko-frontend-refactor-design.md)

## Overview

Add model selection and HuggingFace downloading to the NEKO system. The server maintains a registry of known models (built-in + user-added) with download management. The client provides a Settings UI for browsing models, triggering downloads, and selecting the active provider per pipeline stage. The first model is `ogkalu/comic-text-and-bubble-detector` (RT-DETR-v2, ONNX format), replacing the YOLO-based detector entirely.

### Design Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Download location | Server downloads, client triggers | Inference runs server-side; server already has ModelManager + HuggingFace hub |
| Model list | Config-driven server registry | Supports user-added custom HuggingFace models without code changes |
| YOLO detector | Replace entirely | Clean break; RT-DETR + ONNX Runtime replaces ultralytics dependency |
| Model list source | Server is authority | Client fetches via API; server persists to neko-config.toml |

## Server Model Registry

### Config Format

Models stored in `neko-config.toml`:

```toml
[[models]]
id = "ogkalu-comic-detector"
repo_id = "ogkalu/comic-text-and-bubble-detector"
filename = "detector.onnx"
stage = "detect"
builtin = true
```

Built-in models ship with default config. User-added models are appended via the API and persisted.

### ModelRegistry Class

New file: `neko/runtime/model_registry.py`

Responsibilities:
- Load model definitions from server config
- Track download status per model: `not_downloaded`, `downloading`, `ready`
- Check local cache to determine initial status on startup
- Use existing `ModelManager` for HuggingFace downloads
- Publish `model_download_progress` and `model_download_complete` events to EventBus
- Generate model IDs for user-added models (slugified from repo_id)

### API Endpoints

**`GET /config/models`** — List all registered models with download status.

Response:
```json
[
  {
    "id": "ogkalu-comic-detector",
    "repo_id": "ogkalu/comic-text-and-bubble-detector",
    "filename": "detector.onnx",
    "stage": "detect",
    "builtin": true,
    "status": "ready",
    "download_progress": null
  }
]
```

**`POST /config/models`** — Add a custom model.

Request body:
```json
{
  "repo_id": "user/custom-detector",
  "filename": "model.onnx",
  "stage": "detect"
}
```

Returns 201 with the created model info. Saves to config. Returns 409 if a model with the same repo_id + filename already exists.

**`DELETE /config/models/{id}`** — Remove a user-added model. Returns 204. Returns 403 for built-in models. Returns 404 for unknown ID.

**`POST /config/models/{id}/download`** — Trigger download from HuggingFace. Returns 202. Download progress streamed via SSE. Returns 404 for unknown ID. Returns 409 if already downloading or ready.

### SSE Events

```json
{"type": "model_download_progress", "model_id": "ogkalu-comic-detector", "progress": 0.45}
{"type": "model_download_complete", "model_id": "ogkalu-comic-detector"}
{"type": "model_download_error", "model_id": "ogkalu-comic-detector", "error": "Repository not found"}
```

## RT-DETR Detection Provider

### New Provider

New file: `neko/providers/detection/rtdetr_detector.py`

Replaces `yolo_bubbles.py`. Uses ONNX Runtime directly.

- `name = "rtdetr-comic"`
- `stage = PipelineStage.DETECT`
- `resource_type = ResourceType.GPU`
- Loads `detector.onnx` via ModelManager
- Creates `onnxruntime.InferenceSession` with platform-appropriate execution providers

### Inference Pipeline

1. **Pre-process:** Load image as PIL RGB → resize to 640x640 (bilinear, no aspect ratio preservation — direct resize per preprocessor_config.json with `do_pad=false`) → rescale to [0, 1] (factor 1/255) → no ImageNet normalization (`do_normalize=false` in config) → NCHW float32 tensor
2. **Inference:** Run ONNX session with input tensor
3. **Post-process:** Extract bounding boxes, class IDs, and confidence scores. Filter by confidence threshold. Scale boxes back to original image dimensions.

### Class Mapping

| RT-DETR Class ID | RT-DETR Label | RegionType | BlockType |
|---|---|---|---|
| 0 | `bubble` | `bubble` | `text` |
| 1 | `text_bubble` | `bubble` | `text` |
| 2 | `text_free` | `sfx` | `text` |

### Output

Returns `DetectionResult` with:
- `regions`: list of `TextRegion` with bounding boxes mapped to original image coordinates
- `mask`: `None` (RT-DETR is box-only, no segmentation)
- `metadata`: `{"model": "ogkalu/comic-text-and-bubble-detector", "raw_count": N}`

### Impact on Inpainting

The LaMa inpainter's two-stage mask pipeline uses `detection.mask` for bubble-aware masking. With `mask=None`, it falls back to bounding-box-based masks. This is functional but less precise. Segmentation-quality masks can be added later (e.g., SAM post-processing).

### Deletions

- Remove `neko/providers/detection/yolo_bubbles.py`
- Remove `ultralytics` from `pyproject.toml` and `requirements.txt`
- Update `neko/main.py` lifespan to register `RTDETRDetector` instead of `YoloBubbleDetector`
- Update `neko/runtime/config.py` default provider for detect stage
- Add `onnxruntime` to dependencies
- Update tests referencing `YoloBubbleDetector`

## Client Settings UI

### Models Tab

New tab in `SettingsView` alongside the existing "Server" tab.

Layout:
- Grouped by pipeline stage (Detection, OCR, Translate, Inpaint, Render)
- Each model row shows: name, repo ID (truncated), status badge, action buttons
- Status badges: "Not Downloaded" (gray), "Downloading X%" (blue + progress), "Ready" (green)
- Action buttons: "Download" (when not downloaded), "Set Active" (when ready but not active), "Active" (checkmark, when active)
- "+ Add Model" button at the bottom opens a sheet

### Add Model Sheet

Fields:
- HuggingFace Repo ID (text field, e.g. `user/model-name`)
- Filename (text field, e.g. `model.onnx`)
- Stage (picker: Detect, OCR, Translate, Inpaint, Render)
- Add button → `POST /config/models`

### Download Progress

When user taps Download:
1. `POST /config/models/{id}/download` → 202
2. EventStream receives `model_download_progress` events
3. Row updates with progress percentage
4. On `model_download_complete`, status changes to "Ready"
5. On `model_download_error`, show error alert

### Client Types and Methods

**New ServerModels type:**
```swift
struct ServerModelInfo: Codable, Identifiable {
    let id: String
    let repoId: String
    let filename: String
    let stage: String
    let builtin: Bool
    let status: String
    let downloadProgress: Double?

    enum CodingKeys: String, CodingKey {
        case id, filename, stage, builtin, status
        case repoId = "repo_id"
        case downloadProgress = "download_progress"
    }
}
```

**New NEKOClient methods:**
- `getModels() async throws -> [ServerModelInfo]`
- `addModel(repoId: String, filename: String, stage: String) async throws -> ServerModelInfo`
- `deleteModel(_ id: String) async throws`
- `downloadModel(_ id: String) async throws` (expects 202)

**New EventStream events:**
```swift
case modelDownloadProgress(modelId: String, progress: Float)
case modelDownloadComplete(modelId: String)
case modelDownloadError(modelId: String, error: String)
```

## Data Flow

### First Launch

1. Server starts with `ogkalu-comic-detector` registered (builtin)
2. ModelRegistry checks cache → status is `not_downloaded`
3. Client opens Settings → Models → `GET /config/models` → shows "Not Downloaded"
4. User clicks Download → `POST /config/models/ogkalu-comic-detector/download` → 202
5. Server downloads via `hf_hub_download`, publishes progress events
6. Client shows progress bar → "Ready" on complete
7. Model is default active provider for detect stage

### Detection Round-Trip

1. User imports page → clicks Detect
2. `POST /pages/{id}/detect` → provider loads ONNX model → runs inference
3. Returns `{"regions": [...]}` → client caches and displays

### Adding Custom Model

1. User clicks "+ Add Model" in Settings
2. Fills in repo ID, filename, stage → `POST /config/models` → 201
3. Server validates, saves to config, returns model info
4. Model appears in list as "Not Downloaded"
5. User downloads, then sets active via `PUT /config` with active_providers update

### Error Cases

- Download fails (network, invalid repo) → SSE error event → client shows error, status stays "Not Downloaded"
- Incompatible model file → detected at provider load time → error surfaced when running detect
- Delete builtin model → 403 Forbidden
- Duplicate model → 409 Conflict on add

## Testing

- **ModelRegistry:** Unit tests for add/remove/list, status tracking, duplicate detection
- **RT-DETR Provider:** Mock ONNX session, verify pre/post-processing, class mapping, confidence filtering
- **API endpoints:** Test all 4 model endpoints with mock registry
- **Client SettingsView:** Manual verification of model list, download flow, add model sheet
