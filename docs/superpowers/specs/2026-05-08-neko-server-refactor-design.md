# NEKO Server Architecture Refactor — Design Spec

## Overview

Refactor the NEKO backend from a monolithic `server.py` with three inline endpoints into a professional, layered Python server with clean frontend/backend separation. The server runs cross-platform (Windows primary, macOS for development) and serves any client (Swift macOS app now, Windows client later) via a REST/SSE API.

### Goals

- Clean architecture with strict dependency direction: `core` ← `providers` ← `pipeline` ← `api`
- Provider abstraction so models and services can be swapped without touching routing or scheduling
- Session-based page management — upload once, reference by ID
- Lazy model loading with SSE progress (no preloading at startup)
- Resource-aware parallel pipeline scheduling
- Complete API contract (OpenAPI) even for unimplemented stages (stubbed 501)
- Foundation for upcoming pipeline/model changes and a Rust renderer

### Non-Goals (deferred)

- Implementing detection, translation, or rendering backends (stubbed only)
- Rust renderer binary (provider interface defined, sidecar built later)
- Swift client changes (separate effort against the OpenAPI spec)
- Performance optimization of inference
- Multi-user / multi-tenant support

## Stack

| Component | Choice | Rationale |
|---|---|---|
| Server framework | FastAPI | Async-native, auto OpenAPI, cross-platform |
| Inference runtime | ONNX Runtime | Thread-safe sessions, DirectML (Win) / CoreML (Mac) / CPU fallback |
| Renderer | Rust sidecar (future) | Professional text shaping; provider interface defined now |
| Config (secrets) | Environment variables / `.env` | 12-factor, never in config files |
| Config (preferences) | `neko-config.toml` | Provider selection, server settings, concurrency tuning |
| Model caching | HF Hub (`hf_hub_download`) | Download once to `~/.neko/models/`, checksum verified |

## Package Layout

```
neko-server/
├── neko/
│   ├── core/                    # Shared types, no I/O
│   │   ├── __init__.py
│   │   ├── models.py            # Pydantic data models
│   │   └── enums.py             # Enums (PipelineStage, RegionType, etc.)
│   ├── providers/               # Backend implementations behind ABCs
│   │   ├── __init__.py
│   │   ├── base.py              # ABCs: BaseProvider, DetectorProvider, OCRProvider, etc.
│   │   ├── ocr/
│   │   │   ├── __init__.py
│   │   │   └── manga_ocr.py     # manga-ocr via ONNX (working)
│   │   ├── detection/
│   │   │   ├── __init__.py
│   │   │   ├── yolo_bubbles.py  # YOLOv8-seg via ONNX (working)
│   │   │   └── google_vision.py # Cloud Vision API (stubbed)
│   │   ├── inpainting/
│   │   │   ├── __init__.py
│   │   │   ├── lama.py          # LaMa via ONNX (working)
│   │   │   └── stability.py     # Stability AI (stubbed)
│   │   ├── translation/
│   │   │   ├── __init__.py
│   │   │   └── deepl.py         # DeepL API (stubbed)
│   │   └── rendering/
│   │       ├── __init__.py
│   │       └── neko_renderer.py # Rust sidecar call (stubbed)
│   ├── pipeline/                # Orchestration + state
│   │   ├── __init__.py
│   │   ├── session.py           # PageSession, SessionManager
│   │   └── scheduler.py         # PipelineScheduler, resource semaphores
│   ├── runtime/                 # Model lifecycle + config
│   │   ├── __init__.py
│   │   ├── registry.py          # ProviderRegistry (lazy loading, switching)
│   │   ├── model_manager.py     # HF Hub download, ONNX session loading
│   │   └── config.py            # Pydantic Settings (ServerConfig)
│   ├── api/                     # Thin FastAPI routers
│   │   ├── __init__.py
│   │   ├── pages.py             # Page upload/list/delete/save/load/artifacts
│   │   ├── pipeline.py          # Per-stage + run-all endpoints
│   │   ├── config.py            # Provider settings, health check
│   │   └── events.py            # SSE progress streaming
│   └── main.py                  # App factory, lifespan, middleware, auth
├── neko-config.toml             # Default config file
├── requirements.txt
└── pyproject.toml
```

### Dependency Direction (strict)

```
core  ←  providers  ←  pipeline  ←  api
              ↑
           runtime
```

- `core` depends on nothing (only Pydantic, stdlib)
- `providers` depends on `core` (uses its types)
- `runtime` depends on `core` and `providers` (manages provider lifecycle)
- `pipeline` depends on `core`, `providers`, `runtime` (orchestrates work)
- `api` depends on everything (thin HTTP mapping)

## Layer 1: Core Types (`neko/core/`)

### Enums (`enums.py`)

```python
class PipelineStage(str, Enum):
    DETECT = "detect"
    OCR = "ocr"
    TRANSLATE = "translate"
    INPAINT = "inpaint"
    RENDER = "render"

class RegionType(str, Enum):
    BUBBLE = "bubble"
    CAPTION = "caption"
    SFX = "sfx"

class BlockType(str, Enum):
    TEXT = "text"
    PICTURE = "picture"
    RULER = "ruler"
    BARCODE = "barcode"

class ResourceType(str, Enum):
    GPU = "gpu"
    CPU = "cpu"
    NETWORK = "network"

class ProviderStatus(str, Enum):
    NOT_LOADED = "not_loaded"
    LOADING = "loading"
    READY = "ready"
    ERROR = "error"
```

### Data Models (`models.py`)

All Pydantic `BaseModel` subclasses. Serialize to JSON automatically for API responses.

- **`TextRegion`** — `bounding_box: tuple[float, float, float, float]`, `contour_points: list[tuple[float, float]]`, `region_type: RegionType`, `block_type: BlockType`, `confidence: float`
- **`DetectionResult`** — `regions: list[TextRegion]`, `mask: np.ndarray | None`, `metadata: dict[str, Any]`. Wraps detection output so providers can return auxiliary data (e.g., bubble ID mask) alongside regions.
- **`RecognizedText`** — `region: TextRegion`, `text: str`, `confidence: float`
- **`TranslatedText`** — `original: RecognizedText`, `translated_text: str`
- **`BubbleBox`** — `x: int`, `y: int`, `width: int`, `height: int`
- **`PageSummary`** — `id: str`, `created_at: datetime`, `completed_stages: list[PipelineStage]`
- **`ProviderInfo`** — `name: str`, `stage: PipelineStage`, `resource_type: ResourceType`, `status: ProviderStatus`, `load_progress: float | None`

## Layer 2: Provider Abstractions (`neko/providers/`)

### Base Classes (`base.py`)

```python
class BaseProvider(ABC):
    name: str
    stage: PipelineStage
    resource_type: ResourceType

    @abstractmethod
    async def load(self, progress_callback: Callable[[float, str], None]) -> None:
        """Download/initialize model. Callback receives (progress_0_to_1, message)."""

    @abstractmethod
    async def unload(self) -> None:
        """Release resources."""

    @property
    @abstractmethod
    def is_loaded(self) -> bool: ...
```

Stage-specific ABCs extend `BaseProvider`:

- **`DetectorProvider`** — `async def detect(self, image: bytes) -> DetectionResult`
- **`OCRProvider`** — `async def recognize(self, image: bytes, regions: list[TextRegion]) -> list[RecognizedText]`
- **`TranslatorProvider`** — `async def translate(self, texts: list[RecognizedText]) -> list[TranslatedText]`
- **`InpainterProvider`** — `async def inpaint(self, image: bytes, regions: list[TextRegion], mask_data: Any) -> bytes`
- **`RendererProvider`** — `async def render(self, image: bytes, translations: list[TranslatedText]) -> bytes`

**`DetectionResult`** (defined in `core/models.py`): `regions: list[TextRegion]`, `mask: np.ndarray | None`, `metadata: dict[str, Any]`. The mask field carries the bubble ID mask from `YoloBubbleDetector`; other detectors return `None`. The full `DetectionResult` is stored in the session, so the inpainter can access the mask without any implicit coupling.

### Design Decisions

- **Images as `bytes` everywhere.** Encoding/decoding (base64, multipart) is the API layer's concern. Providers work with raw image bytes.
- **`progress_callback` on `load()`** enables the registry to pipe download/initialization progress to SSE without providers knowing about HTTP.
- **`mask_data: Any` on inpaint** — loosely typed because the mask format will change with upcoming pipeline rework. Concrete `LaMaProvider` knows what it expects internally.
- **`unload()` exists** for future memory management (VRAM pressure eviction) but nothing calls it in the foundation.

### Concrete Providers (foundation scope)

| ABC | Working | Stubbed (501) |
|---|---|---|
| `DetectorProvider` | `YoloBubbleDetector` | `GoogleVisionDetector` |
| `OCRProvider` | `MangaOcrProvider` | — |
| `InpainterProvider` | `LaMaProvider` | `StabilityInpainter` |
| `TranslatorProvider` | — | `DeepLTranslator` |
| `RendererProvider` | — | `NekoRenderer` |

**`YoloBubbleDetector`** produces both regions and a bubble ID mask. The ID mask is returned alongside regions and stored in the page session, so the inpainter can access it. This replaces the class-level cache in the current `BubbleSegmenter`.

## Layer 3: Provider Registry (`neko/runtime/registry.py`)

Central switchboard for provider lifecycle and selection.

```python
class ProviderRegistry:
    _providers: dict[PipelineStage, dict[str, BaseProvider]]  # all registered
    _active: dict[PipelineStage, str]                          # stage → active provider name
    _loading: dict[str, asyncio.Event]                         # deduplicates concurrent loads
    _event_bus: EventBus                                       # SSE progress broadcasting
```

### Registration

At startup, all providers are *registered* but not *loaded*. Registration tells the registry a provider exists — no model download, no ONNX session creation.

```python
registry.register(MangaOcrProvider(model_manager))
registry.register(LaMaProvider(model_manager))
registry.register(YoloBubbleDetector(model_manager))
registry.set_active(PipelineStage.OCR, "manga-ocr")
```

Active provider per stage is read from `ServerConfig.active_providers`.

### Lazy Loading Flow

The registry exposes two methods for getting a provider:

**`get(stage) -> BaseProvider | None`** — returns the active provider if loaded, `None` if not. Non-blocking. The API layer uses this for individual stage endpoints: if `None`, return 202 and trigger loading in the background.

**`get_or_load(stage, progress_callback) -> BaseProvider`** — returns the provider, awaiting its load if necessary. Blocking (async await). The scheduler uses this for `run-all` where it's already streaming SSE.

**Load deduplication:** If multiple requests trigger loading the same provider, the registry tracks in-flight loads via `_loading` dict with `asyncio.Event`. All callers await the same event. No duplicate downloads. Progress broadcasts to the event bus regardless of which caller initiated the load.

### Provider Switching

`PUT /config` changes the active provider for a stage. The registry updates `_active` but does not unload the old provider (stays resident for fast switch-back). `unload()` is available for explicit eviction.

## Layer 4: Model Manager (`neko/runtime/model_manager.py`)

Handles model downloading and ONNX session creation.

```python
class ModelManager:
    _cache_dir: Path                                    # ~/.neko/models/
    _sessions: dict[str, ort.InferenceSession]          # loaded ONNX sessions
```

### Responsibilities

- **`ensure_model(repo_id, filename, progress)`** — downloads from HF Hub if not cached locally. Uses `hf_hub_download` with progress callback. Returns local file path.
- **`load_onnx(model_path, device="auto")`** — creates an ONNX Runtime `InferenceSession`. Auto-selects execution provider: `DirectMLExecutionProvider` (Windows), `CoreMLExecutionProvider` (macOS), `CPUExecutionProvider` (fallback).
- **`get_session(name)`** — retrieves a loaded session by name.

### Design Decisions

- **ONNX export is a prep step, not runtime.** Models are exported from PyTorch to ONNX format before distribution. The manager loads pre-exported `.onnx` files.
- **Device auto-detection** means no user configuration for GPU/CPU. ONNX Runtime probes available providers at startup.
- **Providers call ModelManager**, not HF Hub directly. Provider owns the model identity (repo, filename), manager owns the mechanics.

## Layer 5: Session Management (`neko/pipeline/session.py`)

### PageSession

Per-page state container holding the original image and all intermediate artifacts.

```python
class PageSession:
    id: str                                     # UUID
    created_at: datetime
    image: bytes                                # original upload
    artifacts: dict[PipelineStage, Any]         # stage → output
```

Typed property accessors for common artifacts: `regions`, `recognized_texts`, `bubble_mask`, `cleaned_image`, `translated_texts`.

Artifacts are keyed by `PipelineStage`. Each stage reads prior artifacts from the session — the session is the pipeline's shared memory. The bubble ID mask is stored as part of the detect stage's artifact, solving the implicit coupling between bubble detection and inpainting.

### SessionManager

```python
class SessionManager:
    _sessions: dict[str, PageSession]
```

- **`create(image)`** → new session with UUID
- **`get(page_id)`** → retrieve or raise 404
- **`delete(page_id)`** → remove from memory
- **`save(page_id, path)`** → serialize to disk (image as PNG, artifacts as JSON, numpy arrays as `.npy`)
- **`load(path)`** → restore from disk into a new session
- **`list()`** → summaries of all active sessions

### Lifecycle

Sessions are in-memory by default. No automatic cleanup — sessions live until explicitly deleted or server stops. Save/load endpoints provide optional persistence. A TTL eviction policy can be added later without changing the interface.

## Layer 6: Pipeline Scheduler (`neko/pipeline/scheduler.py`)

Resource-aware async work executor.

```python
class PipelineScheduler:
    _registry: ProviderRegistry
    _sessions: SessionManager
    _gpu_semaphore: asyncio.Semaphore      # default: 1
    _cpu_semaphore: asyncio.Semaphore      # default: 4
    _network_semaphore: asyncio.Semaphore  # default: 8
```

Semaphore counts are configurable via `ServerConfig`.

### Single Stage Execution

`run_stage(page_id, stage, progress_callback)`:

1. Get active provider from registry (triggers lazy load if needed)
2. Get page session from session manager
3. Validate stage dependencies (e.g., OCR requires detect to have run)
4. Acquire semaphore matching `provider.resource_type`
5. Pull required inputs from session artifacts
6. Call provider method
7. Store result in `session.artifacts[stage]`
8. Release semaphore
9. Report completion via progress callback

### Run-All Execution

`run_all(page_id, stages, progress_callback)`:

Executes stages in sequence for a single page, reporting progress per stage. Multi-page parallelism is emergent — concurrent `run_all` calls on different pages hit the semaphores, naturally forming an assembly-line pattern.

### Stage Dependencies

The scheduler enforces that prerequisite stages have artifacts before running:

- `OCR` requires `DETECT`
- `TRANSLATE` requires `OCR`
- `INPAINT` requires `DETECT`
- `RENDER` requires `TRANSLATE` and `INPAINT`

Missing prerequisite → `409 Conflict` with a clear error message.

### What the Scheduler Does NOT Do

- No automatic pipeline ordering — the caller decides which stages to run
- No retry logic — failures return errors, client decides
- No cross-page batching — each call is one page, parallelism is emergent

## Layer 7: API Layer (`neko/api/`)

Thin FastAPI routers. No business logic — just HTTP mapping.

### Pages Router (`pages.py`)

| Method | Path | Description |
|---|---|---|
| `POST` | `/pages` | Upload image (`multipart/form-data`), returns `{ page_id, created_at }` |
| `GET` | `/pages` | List all sessions as `PageSummary[]` |
| `GET` | `/pages/{id}` | Page metadata + completed stages |
| `DELETE` | `/pages/{id}` | Remove session from memory |
| `POST` | `/pages/{id}/save` | Persist session to disk, returns file path |
| `POST` | `/pages/load` | Restore session from disk, returns new page_id |
| `GET` | `/pages/{id}/artifacts/{stage}` | Download intermediate image (binary response) |

### Pipeline Router (`pipeline.py`)

| Method | Path | Description |
|---|---|---|
| `POST` | `/pages/{id}/detect` | Run detection, returns regions JSON |
| `POST` | `/pages/{id}/ocr` | Run OCR, returns recognized texts JSON |
| `POST` | `/pages/{id}/translate` | Run translation, returns translated texts JSON |
| `POST` | `/pages/{id}/inpaint` | Run inpainting, returns `{ artifact_url }` |
| `POST` | `/pages/{id}/render` | Run rendering, returns `{ artifact_url }` |
| `POST` | `/pages/{id}/run-all` | Full pipeline, streams progress via SSE |

**Response patterns:**

- Provider not loaded → `202 Accepted` with `{ status: "loading", model: "<name>" }`. Client listens to SSE (`/events`) for `model_loaded` event, then retries the request.
- Stage dependency missing → `409 Conflict` with `{ error: "Stage 'ocr' requires 'detect'" }`
- Success → stage output (JSON for text data, artifact URL for images)

**Run-all behavior differs:** Since the client is already connected via SSE for progress, the scheduler awaits model loading inline. SSE streams `model_loading` and `model_loaded` events between stage events. The request doesn't return 202 — it blocks (streaming) until the full pipeline completes or errors.

### Config Router (`config.py`)

| Method | Path | Description |
|---|---|---|
| `GET` | `/config` | Current provider settings per stage + server info |
| `PUT` | `/config` | Switch active provider, updates `neko-config.toml` |
| `GET` | `/config/providers` | All registered providers with status |
| `GET` | `/health` | Server health + loaded models summary |

### Events Router (`events.py`)

| Method | Path | Description |
|---|---|---|
| `GET` | `/events` | SSE stream for all server events |
| `GET` | `/events/{page_id}` | SSE stream scoped to a specific page |

Event types: `model_download_progress`, `model_loaded`, `stage_started`, `stage_progress`, `stage_completed`, `stage_error`. Each event is JSON with a `type` field for client filtering.

### Auth

Bearer token middleware in `main.py`. Token set via `NEKO_AUTH_TOKEN` env var. If not set, auth is disabled (local development). All endpoints require the token when configured.

### Image Transfer

- **Upload:** `multipart/form-data` (raw bytes). No base64 over the API.
- **Download:** Direct binary responses with appropriate `Content-Type`.

## App Factory (`neko/main.py`)

```python
async def lifespan(app: FastAPI):
    # Startup
    config = ServerConfig()
    model_manager = ModelManager(config.model_cache_dir)
    registry = ProviderRegistry(config, event_bus)
    sessions = SessionManager()
    scheduler = PipelineScheduler(registry, sessions)

    # Register all providers (not loaded, just registered)
    registry.register(YoloBubbleDetector(model_manager))
    registry.register(MangaOcrProvider(model_manager))
    registry.register(LaMaProvider(model_manager))
    registry.register(GoogleVisionDetector())       # stub
    registry.register(StabilityInpainter())          # stub
    registry.register(DeepLTranslator())             # stub
    registry.register(NekoRenderer())                # stub

    # Set active providers from config
    for stage, name in config.active_providers.items():
        registry.set_active(stage, name)

    # Store in app state for dependency injection
    app.state.registry = registry
    app.state.sessions = sessions
    app.state.scheduler = scheduler

    yield

    # Shutdown — unload all providers
```

Middleware: CORS (configurable origins), bearer token auth (if `NEKO_AUTH_TOKEN` set), request logging.

## Configuration

### Environment (`.env`)

```
DEEPL_API_KEY=...
GOOGLE_VISION_API_KEY=...
STABILITY_API_KEY=...
NEKO_AUTH_TOKEN=...
```

### Preferences (`neko-config.toml`)

```toml
host = "0.0.0.0"
port = 8080
model_cache_dir = "~/.neko/models"

[active_providers]
detect = "yolo-bubbles"
ocr = "manga-ocr"
inpaint = "lama"
translate = "deepl"
render = "neko-renderer"

[concurrency]
gpu = 1
cpu = 4
network = 8
```

`PUT /config` writes back to this file so changes persist across restarts.

## Migration from Current Server

| Current file | Destination | Changes |
|---|---|---|
| `server.py` (endpoints) | `neko/api/` routers | Split into page/pipeline/config/events routers |
| `server.py` (models, startup) | `neko/main.py` | Lifespan manages registration, no eager loading |
| `bubble_segmenter.py` | `neko/providers/detection/yolo_bubbles.py` | Wrap behind `DetectorProvider`, ONNX session, return ID mask as artifact |
| `lama_manga.py` | `neko/providers/inpainting/lama.py` | Wrap behind `InpainterProvider`, ONNX session, read mask from session |
| manga-ocr (PyTorch) | `neko/providers/ocr/manga_ocr.py` | Export to ONNX, wrap behind `OCRProvider` |
| `tools/bubble-detector/` | Removed | Fully superseded by `yolo_bubbles.py` |

## What Gets Removed from Swift

- Entire `Packages/TranslationPipeline/` (~20 source files + tests)
- `KeychainService` for backend API keys (server owns keys now)
- Pipeline configuration in `MainWorkspaceView`
- All cloud API client code
- Pipeline orchestration in `WorkspaceViewModel`

## What Stays in Swift

- All UI: canvas, sidebar, toolbar, tuning panel, settings
- A thin HTTP client service (generated from OpenAPI spec)
- Local UI state: selection, filters, canvas zoom/mode
- Export service (client-side — user picks save location)
- SSE listener for progress updates

## Deliverables

1. Full package layout as specified
2. All core types, enums, and Pydantic models
3. All provider ABCs + working implementations for OCR, bubble detection, inpainting
4. Stubbed providers returning 501 for detection (cloud), translation, rendering, cloud inpainting
5. Provider registry with lazy loading and SSE progress
6. Model manager with HF Hub download and ONNX auto-device selection
7. Session manager with in-memory storage and save/load
8. Pipeline scheduler with resource semaphores and dependency validation
9. All API routes as specified
10. Config system (env + TOML)
11. Auth middleware
12. Auto-generated OpenAPI spec
