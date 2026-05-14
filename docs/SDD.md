# NEKO — Software Design Document

**Last updated:** 2026-05-13
**Repository:** `thompstt/NEKO` (private)
**Status:** Active development — pipeline scaffolding complete, three stages still pending implementation (translate, inpaint replacement, render)

---

## 1. Overview

NEKO is a desktop application for translating Japanese manga pages. The user uploads a page; the system detects text bubbles, OCRs the Japanese, translates to English, removes the original text via inpainting, and composites the translation onto the cleaned image.

The system is split across two processes:

- **`neko-server/`** — Python FastAPI backend hosting the ML pipeline.
- **`NEKO/`** — SwiftUI macOS desktop client.

Communication is HTTP + Server-Sent Events. The server is the source of truth for page sessions and pipeline state; the client owns user-facing library organization (series → chapter → pages) and renders the canvas.

```
              ┌────────────────────────────┐
              │   NEKO/ (SwiftUI macOS)    │
              │   Workspace · Canvas · UI  │
              └─────────────┬──────────────┘
                            │ HTTP + SSE
                            ▼
              ┌────────────────────────────┐
              │  neko-server/ (FastAPI)    │
              │  detect → ocr → translate  │
              │  inpaint → render          │
              └────────────────────────────┘
```

---

## 2. Repository layout

```
docs/
  SDD.md                      — this document
  superpowers/
    specs/                    — 13 per-feature design specs (2026-04-24 → 2026-05-11)
    plans/                    — 13 matching implementation plans
NEKO/
  NEKO.xcodeproj/             — Xcode project
  NEKO/                       — Swift sources (37 files)
neko-server/
  neko/                       — Python package (server source)
  tests/                      — pytest suite (19 test files)
  scripts/setup_llama_cpp.py  — platform-aware llama.cpp binary installer
  pyproject.toml              — project + dev deps
  requirements.txt            — pip-installable mirror
  neko-config.toml            — preferences (active providers, dirs, concurrency)
  .env.example                — secrets template
  README.md                   — install + run notes
```

Top-level `.gitignore` excludes macOS junk, Python/Swift build artifacts, `.env`, sample data (`raws/`, `translated/`), local model caches, and editor state.

---

## 3. Backend — `neko-server/`

### 3.1 Architecture & layering

Strict left-to-right import direction. Higher layers depend on lower layers; never the reverse.

```
core  ◄──  providers  ◄──  runtime  ◄──  pipeline  ◄──  api
```

| Layer | Responsibility |
|---|---|
| `core/` | Pydantic models + enums. **API contract source of truth.** |
| `providers/` | Swappable ML backends behind abstract base classes. |
| `runtime/` | Provider registry, model manager, model registry, event bus, config. |
| `pipeline/` | `PageSession` state, atomic disk persistence, scheduler. |
| `api/` | FastAPI routers, dependency injection, auth middleware. |

### 3.2 Core data contract (`core/`)

**Enums** (`enums.py`):

| Enum | Members |
|---|---|
| `PipelineStage` | `DETECT, OCR, TRANSLATE, INPAINT, RENDER` |
| `RegionType` | `BUBBLE, CAPTION, SFX` |
| `BlockType` | `TEXT, PICTURE, RULER, BARCODE` |
| `ResourceType` | `GPU, CPU, NETWORK` |
| `ProviderStatus` | `NOT_LOADED, LOADING, READY, ERROR` |

**Models** (`models.py`):

| Model | Shape | Used by |
|---|---|---|
| `TextRegion` | `bounding_box, contour_points, region_type, block_type, confidence, font_hints?` | DETECT output, OCR input |
| `DetectionResult` | `regions, mask (np.ndarray?), metadata` | DETECT output, INPAINT input |
| `RecognizedText` | `region, text, confidence` | OCR output, TRANSLATE input |
| `TranslatedText` | `original, translated_text` | TRANSLATE output, RENDER input |
| `FontHints` | `text_color, stroke_color, stroke_width, font_size, line_spacing, direction, angle` | RENDER input |
| `PageSummary` | `id, created_at, completed_stages` | `GET /pages` |
| `ProviderInfo` | `name, stage, resource_type, status, load_progress?` | `GET /providers` |

Swift Codable DTOs in `NEKO/NEKO/Client/ServerModels.swift` mirror these one-to-one with `CodingKeys` bridging snake_case ↔ camelCase.

### 3.3 Providers (`providers/`)

Base classes in `providers/base.py`:

```python
BaseProvider          # name, stage, resource_type, role, load/unload/is_loaded
├── DetectorProvider          → detect(image) -> DetectionResult
├── SegmenterProvider         → segment(image) -> np.ndarray         (DETECT aux)
├── FontDetectorProvider      → detect_fonts(image, regions) -> [FontHints]  (DETECT aux)
├── OCRProvider               → recognize(image, regions) -> [RecognizedText]
├── TranslatorProvider        → translate(texts) -> [TranslatedText]
├── InpainterProvider         → inpaint(image, regions, mask_data) -> bytes
└── RendererProvider          → render(image, translations) -> bytes
```

Registered providers (`main.py:79`):

| Stage | Name | Role | Resource | Status |
|---|---|---|---|---|
| DETECT | `rtdetr-comic` | primary | GPU | ✅ implemented (138 lines) |
| DETECT | `ctd-segmenter` | auxiliary | GPU | ✅ implemented (130 lines) |
| DETECT | `yuzumarker-font` | auxiliary | GPU | ✅ implemented (170 lines) |
| DETECT | `google-vision` | alt | Network | ⚠️ stub |
| OCR | `paddleocr-vl` | primary | GPU | ✅ implemented (305 lines) |
| INPAINT | `lama` | primary | GPU | ✅ implemented (421 lines) |
| INPAINT | `stability` | alt | Network | ⚠️ stub |
| TRANSLATE | `deepl` | primary | Network | ⚠️ stub |
| RENDER | `neko-renderer` | primary | CPU | ⚠️ stub |

A stub provider responds `is_loaded == True` after `load()` but raises `NotImplementedError` on its operation method. The scheduler will dispatch successfully and the API surfaces it as `501`.

### 3.4 Runtime (`runtime/`)

#### `ProviderRegistry` (`registry.py`)

- One active provider per stage. `set_active(stage, name)` unloads the previous one if it was loaded.
- `get(stage)` — non-blocking; returns the provider only if `is_loaded`. Used by API to choose between 202 and proceed.
- `get_or_load(stage, progress_cb)` — loads if needed; deduplicates concurrent callers via `asyncio.Event` so `provider.load()` runs once per (stage, name). Emits `model_loading` and `model_loaded` events.
- `start_background_load(stage)` — fire-and-forget task that calls `get_or_load`; emits `model_load_error` on failure.

#### `ModelManager` (`model_manager.py`)

Thin wrapper over `huggingface_hub.hf_hub_download`. Calls run via `asyncio.to_thread` to keep the event loop responsive. Per-chunk progress via a `tqdm_class` subclass that forwards every byte tick to a callback — used by the model registry to drive the Settings download UI.

#### `ModelRegistry` (`model_registry.py`)

UI-facing catalog distinct from `ProviderRegistry`. Tracks `ModelEntry { id, repo_id, filename, stage, builtin, status, download_progress, extra_files }`. Supports bundled-file entries (e.g., PaddleOCR's main GGUF + mmproj sidecar download as one unit), cancellable downloads (`threading.Event` checked by the tqdm callback on the worker thread), and `uncache()` to wipe the on-disk HF cache for a repo.

#### `EventBus` (`event_bus.py`)

Pub/sub powering SSE. Channels: `global` (all events) and per-page (`channel=page_id`).

#### `ServerConfig` (`config.py`)

Pydantic-settings. TOML file (`neko-config.toml`) for preferences; `.env` for secrets. Default `active_providers` shipped here, mergeable with TOML; secrets are env-only:

- `DEEPL_API_KEY`
- `GOOGLE_VISION_API_KEY`
- `STABILITY_API_KEY`
- `NEKO_AUTH_TOKEN`

On startup, providers in `active_providers` whose names aren't registered log a warning rather than failing silently — a lesson learned from the May 2026 OCR debugging session (`manga-ocr` → `paddleocr-vl` rename had been swallowed).

### 3.5 Pipeline (`pipeline/`)

#### `PageSession` (`session.py:27`)

Per-page state container:

```python
PageSession
  id: str (UUID)
  created_at: datetime (UTC)
  image: bytes                              # raw upload
  artifacts: dict[PipelineStage, Any]       # stage → result
```

Convenience accessors: `regions`, `recognized_texts`, `translated_texts`, `bubble_mask`, `cleaned_image`, `final_image`, `completed_stages`.

#### `SessionManager` (`session.py:147`)

Disk-backed at `~/.neko/sessions/<id>/`. Layout per session:

```
~/.neko/sessions/<uuid>/
  image.png            — raw upload
  manifest.json        — { version, id, created_at, stages: [...] }
  detect.json          — regions + metadata
  detect_mask.npy      — optional ndarray sidecar
  ocr.json
  translate.json
  inpaint.png
  render.png
```

All writes go through `_atomic.py` (write `.tmp`, `os.replace`). On startup, `hydrate()` walks the directory, loads each manifest, and rebuilds in-memory state. Corrupt manifests are logged and skipped; orphan `.tmp` files from a crash mid-write are cleaned up.

#### `PipelineScheduler` (`scheduler.py:52`)

The core orchestrator. State:

```python
PipelineScheduler
  registry: ProviderRegistry
  sessions: SessionManager
  semaphores: { GPU: Semaphore(1), CPU: Semaphore(4), NETWORK: Semaphore(8) }
```

Dependency graph (`scheduler.py:23`):

```python
STAGE_DEPENDENCIES = {
    DETECT:    [],
    OCR:       [DETECT],
    TRANSLATE: [OCR],
    INPAINT:   [DETECT],
    RENDER:    [TRANSLATE, INPAINT],
}
```

`run_stage(page_id, stage)` flow:

1. `_check_dependencies` — raises `StageDependencyError` (→ HTTP 409) if a required predecessor isn't in `session.artifacts`.
2. `registry.get_or_load(stage, progress_cb)` — loads the provider if needed, emits events.
3. `async with semaphores[provider.resource_type]:` — acquire concurrency slot.
4. `_dispatch(stage, session)` — call the right method (see §5.6).
5. For DETECT only: fan out auxiliary providers (segmenter, font-detector) **outside** the primary's semaphore — necessary because RT-DETR (GPU primary) and CTD segmenter (GPU aux) share `ResourceType.GPU` and would deadlock on the non-reentrant `asyncio.Semaphore`.
6. `sessions.persist_stage(page_id, stage, result)` — atomic disk write + manifest update.

`run_all(page_id)` walks `STAGE_ORDER` in topological order and runs every stage not yet in `session.artifacts`. OCR and INPAINT are siblings (both depend only on DETECT) and could fan out in parallel — currently they run serially.

### 3.6 API (`api/`)

| Router | Routes |
|---|---|
| `pages` | `POST /pages` (upload), `GET /pages`, `GET /pages/{id}`, `DELETE /pages/{id}`, `POST /pages/{id}/save`, `PATCH /pages/{id}/regions` |
| `pipeline` | `POST /pages/{id}/{detect,ocr,translate,inpaint,render,run-all}`, `GET /pages/{id}/artifacts/{stage}`, `GET /pages/{id}/mask` |
| `config` | `GET /config`, `PATCH /config` |
| `events` | `GET /events` (global SSE), `GET /events/{page_id}` (per-page SSE) |

**202-then-200 pattern.** Every per-stage endpoint passes through `_run_stage()` (`api/pipeline.py:23`):

```
provider not loaded yet → kick off background load → 202 {"status":"loading","model":<name>}
provider loaded         → scheduler.run_stage(...) → 200 with stage-specific JSON
missing dependency      → 409 StageDependencyError
NotImplementedError     → 501
unknown page            → 404
```

Clients poll the same endpoint; the dedup logic in `ProviderRegistry` ensures only one actual `provider.load()` runs even when many polls arrive.

**Auth.** `AuthMiddleware` (`main.py:31`) reads `NEKO_AUTH_TOKEN` from env. If set, every request must carry `Authorization: Bearer <token>` or get 401. If unset, auth is bypassed.

**SSE.** `_event_generator` in `api/events.py` reads from the event bus queue with a 30-second timeout and emits a `keepalive` SSE comment on idle, preventing intermediaries from closing the connection.

### 3.7 Tests (`tests/`)

19 test files across `test_core`, `test_runtime`, `test_providers`, `test_pipeline`, `test_api`, plus an integration suite. `pyproject.toml` configures `asyncio_mode = "auto"` and excludes the `slow` marker by default — slow tests download real models and exercise inference, opt-in via `pytest -m slow`.

### 3.8 Setup tooling

`scripts/setup_llama_cpp.py` detects host OS / CPU arch / GPU vendor and prints the install command for the native `llama.cpp` `llama-server` binary (Homebrew bottle on macOS, GitHub release archives on Linux/Windows). The Python wrapper `llama-cpp-python` is **not** used: its server has no chat handler for PaddleOCR-VL's Ernie-4.5-VL architecture and silently drops image inputs. The install matrix is documented in `neko-server/README.md`.

---

## 4. Frontend — `NEKO/NEKO/`

### 4.1 App shell

`NEKOApp.swift` (`@main`):

- `AppRouter` drives navigation: `.welcome` / `.library` / `.workspace(handle)`.
- Constructs `LibraryStore`, `ServerConnection`, `NEKOClient`, `LibraryViewModel` once at launch.
- Settings scene hosts `SettingsView` (server URL, token, model management).

### 4.2 Client layer (`Client/`)

| File | Purpose |
|---|---|
| `ServerConnection.swift` | Base URL, auth header injection, URLSession config |
| `NEKOClient.swift` (298 lines) | Typed wrappers for every server route |
| `ServerModels.swift` | Codable DTOs mirroring the server's Pydantic models |
| `EventStream.swift` | SSE consumer for `/events` and `/events/{page_id}` |

`NEKOClient` covers: health, upload/list/get/delete/save pages, manual region edits, per-stage runs, run-all, artifact + mask fetches, provider info, config get.

### 4.3 Library model (`Models/LibraryModels.swift`)

```
Series  →  Chapter  →  [server page id]
```

`Series` and `Chapter` carry id, name, languages, timestamps. `Chapter` owns the canonical ordering of `pageIds` (server-issued UUIDs). Summaries, manifests, and `ChapterHandle` are companions for the library UI. Pages live on the server; the client persists only organizational metadata.

### 4.4 Services (`Services/`)

| File | Purpose |
|---|---|
| `LibraryStore.swift` (348 lines) | Disk-backed library: series.json, chapters.json, atomic writes |
| `LibraryMigration.swift` | Migrate older library schemas at launch |
| `ProjectManager.swift` | Project-level operations |
| `WorkspaceStore.swift` | Per-chapter workspace state persistence |
| `ExportService.swift` | Export finished pages |
| `KeychainService.swift` | Secure storage for `NEKO_AUTH_TOKEN` |

### 4.5 ViewModels (`ViewModels/`)

- `AppRouter` — top-level navigation state.
- `LibraryViewModel` — series/chapter CRUD, list state.
- `WorkspaceViewModel` (594 lines) — central per-workspace state machine. Owns the `MangaPage` array (`PageStatus { pending, uploading, inProgress, translated }`), regions, manual regions, recognized texts, translations, cleaned/final images, bubble mask. Manages the SSE subscription, status polling, upload pipeline, and manual region edits.

### 4.6 Views (`Views/`)

| File | Purpose |
|---|---|
| `WelcomeView`, `LibraryView`, `LibrarySheets` | Pre-workspace UI |
| `MainWorkspaceView` | Workspace shell: sidebar + canvas + toolbar |
| `PageListSidebar`, `PageSummaryBadge` | Sidebar with per-page status |
| `CanvasView` (308 lines) | Image rendering with region overlays, canvas modes |
| `PipelineToolbar` | Stage trigger buttons |
| `DetectionTuningPanel` | Adjust detection thresholds |
| `RegionPopoverView` | Manual region edit on canvas |
| `SettingsView` | Server URL, token, model management |

---

## 5. Pipeline deep-dive

### 5.1 Dependency DAG

```
              ┌─────────────────────────────┐
              │      DETECT (no deps)       │
              │   produces: regions + mask  │
              └────────┬────────────────┬───┘
                       │                │
            ┌──────────▼─────────┐  ┌──▼─────────────────────┐
            │  OCR (needs DETECT)│  │ INPAINT (needs DETECT) │
            │  produces: texts   │  │ produces: cleaned img  │
            └──────────┬─────────┘  └──┬─────────────────────┘
                       │                │
            ┌──────────▼─────────────┐  │
            │ TRANSLATE (needs OCR)  │  │
            │ produces: translations │  │
            └──────────┬─────────────┘  │
                       │                │
                       └────────┬───────┘
                                ▼
              ┌───────────────────────────────────────┐
              │ RENDER (needs TRANSLATE + INPAINT)    │
              │ produces: final image                 │
              └───────────────────────────────────────┘
```

OCR and INPAINT are independent siblings; the topological order in `STAGE_ORDER` is conservative and runs them serially today.

### 5.2 Scheduling & dispatch

`run_stage(page_id, stage)`:

```
1. session = sessions.get(page_id)              → 404 if missing
2. _check_dependencies(session, stage)           → 409 if a predecessor is missing
3. provider = registry.get_or_load(stage, cb)    → emits model_loading / model_loaded
4. async with semaphores[provider.resource_type]:
       result = _dispatch(stage, session)
5. if stage == DETECT:                           → fan out auxiliaries OUTSIDE primary semaphore
       run segmenter + font-detector concurrently
       merge: mask + font hints attached to regions
6. sessions.persist_stage(page_id, stage, result)  → atomic write + manifest update
```

### 5.3 Concurrency control

Resource semaphores in the scheduler:

| Resource | Default | Set by |
|---|---|---|
| GPU | 1 | `config.gpu_concurrency` |
| CPU | 4 | `config.cpu_concurrency` |
| NETWORK | 8 | `config.network_concurrency` |

Each provider declares `resource_type`. The scheduler acquires the matching semaphore around `_dispatch`. Two GPU providers (RT-DETR + LaMa) cannot run simultaneously; cloud providers can fan out up to 8.

**DETECT auxiliary fan-out is outside the primary's semaphore.** RT-DETR (GPU primary) and CTD segmenter (GPU aux) share `ResourceType.GPU` and would deadlock on the non-reentrant lock otherwise. Aux failures are logged and swallowed; DETECT still returns the primary result.

### 5.4 Provider loading

- **Lazy.** `provider.load()` runs only when the stage is first requested.
- **Deduplicated.** `ProviderRegistry.get_or_load` uses `asyncio.Event` keyed by `(stage, name)` so concurrent callers wait on the same load.
- **Background.** `start_background_load` is fire-and-forget; called from the API layer when the client first hits a stage whose provider isn't loaded yet. The HTTP request returns 202 immediately; the SSE stream surfaces success (`model_loaded`) or failure (`model_load_error`).

### 5.5 Persistence

| Stage | File on disk | In-memory artifact |
|---|---|---|
| DETECT | `detect.json` + `detect_mask.npy` sidecar (optional) | `DetectionResult` |
| OCR | `ocr.json` | `list[RecognizedText]` |
| TRANSLATE | `translate.json` | `list[TranslatedText]` |
| INPAINT | `inpaint.png` | `bytes` |
| RENDER | `render.png` | `bytes` |

All writes are atomic. `manifest.json` lists completed stages — `hydrate()` reads it on startup and reconstructs `PageSession` instances.

### 5.6 Per-stage breakdown

#### 5.6.1 DETECT
- **Input:** raw page image (PNG bytes)
- **Output:** `DetectionResult { regions, mask?, metadata }`
- **Deps:** none
- **Primary:** `rtdetr-comic` (GPU). RT-DETR ONNX classifying CAPTION/BUBBLE/SFX.
- **Auxiliaries:** `ctd-segmenter` (bubble-ID mask used by LaMa), `yuzumarker-font` (font color, stroke, size, direction per region).
- **Status:** ✅ implemented.

#### 5.6.2 OCR
- **Input:** image + `regions` from DETECT
- **Output:** `list[RecognizedText { region, text, confidence }]`
- **Deps:** DETECT
- **Primary:** `manga-ocr` (CPU). In-process via `optimum.onnxruntime.ORTModelForVision2Seq` against the community ONNX export at `onnx-community/manga-ocr-base-ONNX` (encoder + decoder), tokenizer from `kha-white/manga-ocr-base`. Beam search (`num_beams=4`) baked into the model's `generation_config.json`. Specialized for Japanese manga bubble text, ~110M params, ~0.3 s per region on Intel Mac CPU. Confidence is 1.0 when text is produced and 0.0 otherwise (the model doesn't expose per-token logprobs).
- **Alternative:** `paddleocr-vl` (GPU). Spawns a native `llama-server` subprocess (from `llama.cpp`) with PaddleOCR-VL-1.5 GGUF + mmproj sidecar; routes images through llama.cpp's mtmd multimodal layer. General-purpose document VLM — handles layout, formulas, tables, multi-language — but ~50× slower than manga-ocr on CPU. Pick this when the input isn't pure Japanese manga or layout extraction matters. Confidence = mean per-token probability from logprobs.
- **Switch via:** `[active_providers].ocr` in `neko-config.toml`.
- **Filters:** only `BlockType.TEXT` regions in `{BUBBLE, CAPTION}` are OCR'd; SFX is deferred to manual editing.
- **Status:** ✅ implemented; both providers; manga-ocr is the default.

#### 5.6.3 TRANSLATE
- **Input:** `recognized_texts`
- **Output:** `list[TranslatedText { original, translated_text }]`
- **Deps:** OCR
- **Primary:** `deepl` (Network).
- **Status:** ⚠️ **STUB.** `load()` flips a flag; `translate()` raises `NotImplementedError`. Needs the actual DeepL REST call wired to `DEEPL_API_KEY`.

#### 5.6.4 INPAINT
- **Input:** image + `regions` + `mask` (bubble ID map) from DETECT
- **Output:** `bytes` (cleaned PNG)
- **Deps:** DETECT
- **Current primary:** `lama` (GPU). FFC-based LaMa generator + sophisticated mask pipeline: diamond-kernel glyph close → font-scaled expansion clipped to bubble ID mask → flat-fill fast path for uniform-color bubbles → LaMa inference on remaining pixels with crop-windowing for large images.
- **Status:** ✅ implemented (lama, 421 lines).
- **🎯 Planned change:** replace `lama` with **`aot-inpainting`** (AOT-GAN, *Aggregated Contextual Transformations for High-Resolution Image Inpainting*). Work items: new `providers/inpainting/aot_inpainter.py`, register in `main.py`, swap defaults in `runtime/config.py` and `neko-config.toml`. The mask-building pipeline (diamond close, font-scaled expansion, flat-fill) is reusable; the swap is mainly the model architecture, weights source, and forward pass.

#### 5.6.5 RENDER
- **Input:** cleaned image (or original if INPAINT skipped) + `translated_texts` (each carries its original `TextRegion` and any attached `FontHints`)
- **Output:** `bytes` (final PNG)
- **Deps:** TRANSLATE AND INPAINT
- **Primary:** `neko-renderer` (CPU).
- **Status:** ⚠️ **STUB.** 27 lines, `render()` raises `NotImplementedError`.
- **🎯 To implement:**
  1. Per-region positioning using `TextRegion.bounding_box`, clipping to bubble shape when available
  2. Font selection — system fonts and/or bundled fonts, honoring `FontHints` (color, stroke, size, line spacing, direction h/v)
  3. Text wrapping + auto-shrink to fit the bubble
  4. Drawing — PIL `ImageDraw` (with stroke pass for outline) or Cairo via `cairocffi` for crisper text
  5. PNG bytes back

---

## 6. Current implementation status

| Stage | Active provider | Implementation | Notes |
|---|---|---|---|
| DETECT | `rtdetr-comic` | ✅ Working | + 2 working auxiliaries (segmenter, font-detector) |
| OCR | `paddleocr-vl` | ✅ Working | CPU fallback on Intel Macs |
| TRANSLATE | `deepl` | ⚠️ Stub | `NotImplementedError` |
| INPAINT | `lama` | ✅ Working | Will be replaced by `aot-inpainting` |
| RENDER | `neko-renderer` | ⚠️ Stub | `NotImplementedError` |

**End-to-end run-all is not currently possible** because TRANSLATE and RENDER are stubs. DETECT → OCR → INPAINT can run in isolation.

---

## 7. Open work

Three discrete work items, each its own brainstorm → spec → plan cycle.

### 7.1 `aot-inpainting` provider (replaces `lama`)
- New file `neko-server/neko/providers/inpainting/aot_inpainter.py`.
- Implement `InpainterProvider` with `load()` from HF (model + weights TBD), `inpaint()` doing the AOT-GAN forward pass.
- Reuse the existing mask-building pipeline from `lama.py` (diamond close → font-scaled expansion → flat-fill → model inference on remainder).
- Register in `main.py`; swap defaults in `runtime/config.py` line 22 and `neko-config.toml` line 9.
- Decide LaMa's fate: keep as `alt`, or delete. Likely keep as fallback until AOT is proven.

### 7.2 `neko-renderer` implementation
- Largest design surface. Brainstorm needed on font fallback strategy, fit-to-bubble algorithm, vertical-vs-horizontal handling.
- Implement `RendererProvider.render(image, translations)`.
- Bundle fonts under `neko-server/neko/assets/fonts/` or use system fonts via fontconfig/CoreText bridge.

### 7.3 `deepl` translator implementation
- Smallest piece. Just the REST call to DeepL's API, batching by request size limits, error mapping.
- Validate `DEEPL_API_KEY` presence in `load()` rather than treating any state as loaded — fixes the misleading `is_loaded == True` on a stub.
- Recommended starting point because it unblocks end-to-end run-all once the renderer lands.

### 7.4 Frontend follow-ups (not yet scheduled)
- Render-stage UI: display the final image, allow re-trigger after manual region edits.
- Settings UI for switching active provider per stage at runtime.
- Per-stage progress visualization fed by SSE.

---

## 8. Cross-cutting themes & invariants

1. **Contract-first.** Server Pydantic models in `core/` are the single source of truth; Swift Codable DTOs mirror them. Contract changes pass through `core/` first, then both sides update.
2. **Strict layering.** No upward imports. `api` may import everything; `core` imports nothing.
3. **Lazy + deduplicated provider loading.** Heavy ML models load on first use, exactly once, with all concurrent callers awaiting the same load. The 202-then-200 pattern is the canonical HTTP contract for this.
4. **Atomic disk writes.** All session artifacts are written via `.tmp` + `os.replace`. A `kill -9` mid-stage cannot corrupt session state; `hydrate()` recovers on restart.
5. **Resource-aware concurrency.** GPU=1 prevents OOM, CPU=4 throttles, NETWORK=8 allows cloud-provider parallelism.
6. **DAG-enforced pipeline.** Out-of-order requests return 409 with a clear message naming the missing predecessor.
7. **Platform-aware ML setup.** Apple Silicon uses Metal GPU; Intel Mac falls back to CPU automatically (bf16 Metal kernels are not available on AMD/Intel discrete GPUs).
8. **Silent-failure aversion.** Configuration mismatches that previously failed silently (a default provider name not matching any registered provider) now log warnings — see the `set_active` `KeyError` handler in `main.py`.

---

## 9. Operational notes

### 9.1 Platform support

| Host | OCR provider GPU mode | Notes |
|---|---|---|
| Apple Silicon (M1+) | Metal, all layers offloaded | Recommended; full pipeline speed |
| Intel Mac + AMD GPU | CPU fallback | Functional but slow; bf16 Metal kernels not supported on AMD |
| Intel Mac, CPU only | CPU | Same as above |
| Linux + NVIDIA | CUDA | CUDA prebuilt from llama.cpp releases, or `cmake -DGGML_CUDA=ON` source build |
| Linux + AMD/Intel | Vulkan (optional) | Vulkan prebuilt from llama.cpp releases; requires Vulkan SDK |
| Windows + NVIDIA | CUDA | CUDA prebuilt zip from llama.cpp releases |

### 9.2 Known limitations

- **OCR throughput on CPU** is slow: ~10–30 s per region on Intel Mac. A page with ~18 regions takes several minutes.
- **End-to-end run-all is currently impossible** until TRANSLATE and RENDER are implemented.
- **No retry policy on subprocess crash** — if `llama-server` dies mid-inference, subsequent OCR calls return per-region connection errors until the provider is reloaded.
- **Manual stage re-runs after region edits** are not yet exposed in the UI (the API supports `PATCH /pages/{id}/regions` followed by re-running downstream stages).

### 9.3 Storage layout

```
~/.neko/
  models/                    — HuggingFace cache (rtdetr, paddleocr-vl, lama, font detector, …)
  sessions/<uuid>/           — per-page artifacts (see §3.5)
```

Both directories are configurable via `model_cache_dir` and `sessions_dir` in `neko-config.toml`.

### 9.4 Configuration files

| File | Tracked | Purpose |
|---|---|---|
| `neko-server/neko-config.toml` | ✅ | Server preferences: host/port, cache dirs, concurrency, active providers |
| `neko-server/.env.example` | ✅ | Secret variables template |
| `neko-server/.env` | ❌ | Real secrets (DEEPL/Vision/Stability keys, auth token) |
| `~/.neko/models/`, `~/.neko/sessions/` | ❌ | Runtime caches |

---

## 10. Glossary

| Term | Definition |
|---|---|
| **Stage** | One of DETECT, OCR, TRANSLATE, INPAINT, RENDER. |
| **Provider** | A swappable implementation of a stage (e.g., `rtdetr-comic` for DETECT). |
| **Active provider** | The provider currently selected for a stage, set via config or `PATCH /config`. |
| **Auxiliary provider** | A provider with `role != "primary"` that runs alongside the primary (currently only DETECT has them). |
| **Session** | The complete pipeline state for one uploaded page: image + per-stage artifacts. |
| **Stub provider** | A provider whose `load()` succeeds but whose operation method raises `NotImplementedError`. |
| **202-then-200 pattern** | The HTTP convention where the first call to a stage with an unloaded provider returns 202 and kicks off a background load; subsequent polls return 200 with the result. |
