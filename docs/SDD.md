# NEKO — Software Design Document

**Last updated:** 2026-05-27
**Repository:** `thompstt/NEKO` (private)
**Status:** Active development — full pipeline (detect → ocr → translate → inpaint → render) implemented end-to-end; web client functional with a manual editing surface.
**Scope:** This SDD covers the **`neko-server`** backend and the **`neko-web`** web client. A SwiftUI macOS client also lives in the repo at `NEKO/` but is **out of scope** for this document. For an exhaustive, code-referenced reference of both web + server, see [`docs/codebase-reference-webui-server.md`](./codebase-reference-webui-server.md).

---

## 1. Overview

NEKO is an application for translating Japanese manga pages. The user uploads a page; the system **detects** text bubbles, **OCRs** the Japanese, **translates** to English, **inpaints** out the original text, and **renders** the translation onto the cleaned image. A canvas editor lets the user correct regions, OCR, translations, and text styling before exporting.

The system is two processes:

- **`neko-server/`** — Python FastAPI backend hosting the ML pipeline and per-page session state.
- **`neko-web/`** — React 19 + TypeScript single-page web client.

Communication is HTTP (REST) + Server-Sent Events. The server is the source of truth for page sessions and pipeline state; the web client owns user-facing library organization (series → chapter → pages) in the browser's IndexedDB and renders the editing canvas.

```
              ┌────────────────────────────────┐
              │   neko-web/ (React + Vite)     │
              │   Library · Workspace · Canvas │
              │   IndexedDB · zustand · RQuery │
              └─────────────────┬──────────────┘
                                │ HTTP /api/*  +  SSE /api/events
                                ▼
              ┌────────────────────────────────┐
              │     neko-server/ (FastAPI)     │
              │  detect → ocr → translate →    │
              │  inpaint → render              │
              └─────────────────┬──────────────┘
                                │ HuggingFace model cache (~/.neko/models)
                                ▼  + (paddleocr-vl only) external llama-server
```

---

## 2. Repository layout

```
docs/
  SDD.md                              — this document
  codebase-reference-webui-server.md  — exhaustive web+server reference
  superpowers/
    specs/                            — per-feature design specs
    plans/                            — matching implementation plans
neko-server/
  neko/                               — Python package (server source)
  tests/                              — pytest suite
  scripts/setup_llama_cpp.py          — platform-aware llama.cpp binary installer
  pyproject.toml                      — project + dev deps
  requirements.txt                    — pip-installable mirror
  neko-config.toml                    — preferences (active providers, dirs, concurrency, routing, CTD)
  .env.example                        — secrets template
neko-web/
  src/                                — React/TS source (api, stores, db, views, components)
  public/                             — favicon, icons, render fonts
  index.html, vite.config.ts, tsconfig.json, package.json
NEKO/                                 — SwiftUI macOS client (out of scope for this SDD)
```

Top-level `.gitignore` excludes macOS junk, Python/Swift/Node build artifacts, `.env`, sample data (`raws/`, `translated/`), local model caches, and editor state.

---

## 3. Backend — `neko-server/`

### 3.1 Architecture & layering

Strict left-to-right import direction. Higher layers depend on lower; never the reverse.

```
core  ◄──  providers  ◄──  runtime  ◄──  pipeline  ◄──  api
```

| Layer | Responsibility |
|---|---|
| `core/` | Pydantic models + enums. **API contract source of truth** (pure: pydantic + numpy only). |
| `providers/` | Swappable ML backends behind abstract base classes. |
| `runtime/` | Provider registry, model registry, download manager, event bus, config, perf, device. |
| `pipeline/` | `PageSession` state, atomic disk persistence, scheduler, reading-order, progress aggregation. |
| `api/` | FastAPI routers, dependency injection, auth + CORS middleware. |

Providers are **imported lazily inside the lifespan** (not at module import) to keep import-time light and avoid loading torch/onnx until startup.

### 3.2 Core data contract (`core/`)

**Enums** (`enums.py`):

| Enum | Members |
|---|---|
| `PipelineStage` | `detect, ocr, translate, inpaint, render` |
| `RegionType` | `bubble, caption, sfx` |
| `BlockType` | `text, picture, ruler, barcode` |
| `ResourceType` | `gpu, cpu, network` (drives concurrency semaphores) |
| `ProviderStatus` | `not_loaded, loading, ready, error` |

**Models** (`models.py`, mostly `frozen=True`):

| Model | Shape | Used by |
|---|---|---|
| `TextRegion` | `bounding_box, contour_points, region_type, block_type, confidence, font_hints?, routing?` | DETECT output; OCR/INPAINT input |
| `DetectionResult` | `regions, mask (np.ndarray?), metadata` | DETECT output; INPAINT input |
| `RecognizedText` | `region, text, confidence` | OCR output; TRANSLATE input |
| `TranslatedText` | `original, translated_text` | TRANSLATE output; RENDER input |
| `FontHints` | `text_color, stroke_color, stroke_width, font_size, line_spacing, direction, angle` | RENDER input |
| `TextOverride` / `PageEdits` | per-region user edits (text/font/color/offset…) + layer visibility | RENDER; persisted as `edits.json` |
| `PageSummary` | `id, created_at, completed_stages` | `GET /pages` |
| `ProviderInfo` | `name, stage, role, resource_type, status, load_progress?, model_ids` | `GET /config/providers` |

The web client mirrors these as **camelCase** TypeScript types; a recursive case converter bridges snake_case ↔ camelCase at the wire (see §5).

> **Contract: the `routing` field** on `TextRegion` is an optional per-region partial override (`{ocr|translate|inpaint: bool}`) that wins over the server-wide routing defaults (§3.5).

### 3.3 Providers (`providers/`)

Base classes in `providers/base.py`:

```python
BaseProvider          # name, stage, resource_type, role, HF_REPOS, load/unload/is_loaded
├── DetectorProvider          → detect(image) -> DetectionResult
├── SegmenterProvider         → segment(image) -> np.ndarray                 (DETECT aux)
├── FontDetectorProvider      → detect_fonts(image, regions) -> [FontHints]  (DETECT aux)
├── OCRProvider               → recognize(image, regions) -> [RecognizedText]
├── TranslatorProvider        → translate(texts) -> [TranslatedText]
├── InpainterProvider         → inpaint(image, regions, mask_data) -> bytes
└── RendererProvider          → render(image, translations) -> bytes
```

There is **no decorator/auto-discovery** — providers are instantiated and `registry.register(...)`'d by hand in `main.py`. Registered providers:

| Stage | Name | Default | Role | Resource | Model / runtime |
|---|---|---|---|---|---|
| DETECT | `rtdetr-comic` | ✅ | primary | GPU | RT-DETR ONNX; classes bubble/caption/sfx |
| DETECT | `ctd-segmenter` | ✅ | segmenter (aux) | GPU | comic-text-detector ONNX → text mask; tiled 1024 inference |
| DETECT | `yuzumarker-font` | ✅ | font_detector (aux) | CPU | per-region font/color/stroke regression → `FontHints` |
| OCR | `manga-ocr` | ✅ | primary | CPU | in-process ONNX (`optimum` ORTModelForVision2Seq), ~110M, ~0.3 s/region |
| OCR | `paddleocr-vl` | — | primary | GPU | subprocess `llama-server` (mtmd VLM), general docs, ~50 s/region |
| TRANSLATE | `google-translate` | ✅ | primary | network | Google Translate v2 Basic (`GOOGLE_API_KEY`) |
| TRANSLATE | `deepl` | — | primary | network | DeepL v2 (`DEEPL_API_KEY`; `:fx` → free endpoint) |
| INPAINT | `aot` | ✅ | primary | GPU | AOT-GAN generator (safetensors) |
| INPAINT | `lama` | — | primary | GPU | FFC/LaMa; flat-fill fast path |
| RENDER | `neko-renderer` | ✅ | primary | CPU | PIL; word-wrap + binary-search font fit; bundled TTFs |
| DETECT | `gemini-detect` | — | primary | network | Gemini box detection + bubble/caption/sfx classification (Vertex AI, ADC) |
| OCR | `gemini-ocr` | — | primary | network | Gemini multimodal transcription of region crops (Vertex AI, ADC) |
| TRANSLATE | `gemini-translate` | — | primary | network | Gemini full-page context translation (Vertex AI, ADC) |
| INPAINT | `imagen-inpaint` | — | primary | network | Imagen mask-based text removal (Vertex AI, ADC) |

> **History:** the `google-vision` (detect alt) and `stability` (inpaint alt) providers documented in earlier revisions were **removed** in commit `2ec6d09`. All five stages are now implemented — there are **no stub providers**.

### 3.4 Runtime (`runtime/`)

#### `ProviderRegistry` (`registry.py`)
- One **active** primary per stage; auxiliaries (`segmenter`, `font_detector`) run alongside DETECT and are not in the active map.
- `get(stage)` — non-blocking; returns the provider **only if `is_loaded`**. The API uses this to choose between a 202 (loading) and proceeding.
- `get_or_load(stage, cb)` — loads if needed; **deduplicates** concurrent callers via an `asyncio.Event` keyed by `(stage, name)`; emits `model_loading`/`model_loaded`.
- `set_active(stage, name)` — sets active and **unloads the previously-active primary** if different (frees memory).
- **Fallback chains** (`FALLBACK_ORDER`): per `(stage, role)` candidate lists, e.g. `OCR=[manga-ocr, paddleocr-vl]`, `TRANSLATE=[deepl, google-translate]`, `INPAINT=[aot, lama]`. `preload_with_fallback` walks the chain at startup, **silently skipping** cloud translators with no API key (config state, not an error), and adopts the first that loads.
- `start_background_load(stage)` — fire-and-forget behind the 202 response; emits `model_load_error` on failure.

#### `ModelRegistry` (`model_registry.py`)
UI-facing catalog distinct from `ProviderRegistry`. Tracks `ModelEntry { id, repo_id, filename, stage, builtin, status, download_progress, extra_files }`. Bundles (PaddleOCR-VL's GGUF + mmproj sidecar; manga-ocr's two repos) register `extra_files` and only read `READY` when **all** files are cached. Supports custom user models, `uncache()` (wipe the on-disk HF cache for a repo), and refuses to remove builtins.

#### `DownloadManager` (`download_manager.py`)
**Serial FIFO** download queue with SSE progress (`model_download_*` events), resumable `.part` files, optional sha256 verification, and cancellation. `ensure(model_id)` returns the cached path or enqueues + awaits. Backed by `hf_resolver` + `ranged_transfer` (parallel ranged HTTP).

#### `EventBus` (`event_bus.py`)
Async pub/sub powering SSE. `publish(channel, event)` tags the event with `type == channel` (**the channel name overwrites `event["type"]`**). The global `/events` stream receives everything; clients filter by the `page_id` field in the payload.

#### `ServerConfig` (`config.py`)
pydantic-settings. **Precedence: env / `.env` > `~/.neko/secrets.toml` (secrets only) > `neko-config.toml` > field defaults.** Secrets (env-mapped): `DEEPL_API_KEY`, `GOOGLE_API_KEY`, `NEKO_AUTH_TOKEN`. `save()` persists preferences back to the TOML (only when a config path was discovered/passed); `save_secrets()` writes keys to `~/.neko/secrets.toml` (chmod 0600) and **rebuilds affected translator providers in place** so a new key takes effect without restart. Active-provider names that don't match a registered provider log a warning rather than failing — a lesson from the May 2026 OCR-rename debugging session.

#### `perf.py` / `device.py`
`PhaseRecorder` (a `ContextVar`) records per-phase timings; `perf.stage`/`perf.run` records are **logs only** (teed to `~/.neko/perf-YYYYMMDD.jsonl`), not on the SSE bus. `device.py` picks the torch device (CUDA > MPS > CPU) and ONNX execution providers, with **CoreML opt-in for the CTD segmenter only**.

### 3.5 Pipeline (`pipeline/`)

#### `PageSession` (`session.py`)
Per-page state: `id` (UUID), `created_at` (UTC), `image` (raw bytes), `artifacts: dict[PipelineStage, Any]`. Convenience accessors: `regions`, `recognized_texts`, `translated_texts`, `bubble_mask`, `cleaned_image`, `final_image`, `completed_stages`.

#### `SessionManager` (`session.py`)
Disk-backed; the directory at `sessions_dir` (default `~/.neko/sessions`) is the **source of truth**, with a write-through in-memory cache guarded by per-page `asyncio.Lock`. Layout per session:

```
~/.neko/sessions/<uuid>/
  manifest.json     — { version:1, id, created_at, stages:[...] }
  image.png         — raw upload
  thumbnail.jpg     — 400px JPEG preview (best-effort)
  detect.json       — regions + metadata + has_mask
  detect_mask.npy   — optional ndarray sidecar
  ocr.json          — list[RecognizedText]
  translate.json    — list[TranslatedText]
  inpaint.png       — cleaned image bytes
  render.png        — final image bytes
  edits.json        — PageEdits (text overrides + layer visibility)
```

All writes go through `_atomic.py` (write `.tmp`, `os.replace`). On startup `hydrate()` cleans orphan `.tmp`/`.tmp.npy` files, reloads every session, and skips corrupt/version-mismatched manifests with a warning (non-fatal). `clear_artifacts` wipes stage outputs but keeps the source image so a page can be re-run; `POST /pages/load` registers a loaded archive under a **new id**.

#### `PipelineScheduler` (`scheduler.py`)
The orchestrator. Holds the registry, sessions, and three `asyncio.Semaphore`s (GPU=1, CPU=4, NETWORK=8 by default).

Dependency graph:

```python
STAGE_DEPENDENCIES = {
    DETECT:    [],
    OCR:       [DETECT],
    TRANSLATE: [OCR],
    INPAINT:   [DETECT],
    RENDER:    [TRANSLATE, INPAINT],
}
STAGE_ORDER = [detect, ocr, translate, inpaint, render]
```

`run_stage(page_id, stage)`:
1. `_check_dependencies` → `StageDependencyError` (HTTP 409) if a predecessor artifact is missing.
2. acquire `semaphores[provider.resource_type]` around `_dispatch`.
3. `_dispatch` calls the stage method with **region routing** applied (below).
4. For DETECT only: fan out auxiliaries (segmenter + font detector) **outside the primary semaphore** (RT-DETR and CTD both `ResourceType.GPU` would deadlock on the non-reentrant lock); merge the segmenter mask + font hints; then **re-sort regions into reading order** (§5.4) and **clean the mask** (§5.3).
5. `sessions.persist_stage(...)` — atomic write + manifest update.

`run_all(page_id)` walks `STAGE_ORDER`, **skipping any stage already in `session.artifacts`** (resume), and registers its task for cancellation (`POST /pages/{id}/cancel` → `run_cancelled` SSE).

#### Two load-bearing pipeline contracts
1. **Reading-order indexing.** After DETECT, `regions[i]` is in manga reading order (not raw model order). Every downstream artifact — `ocr[i]`, `translate[i]`, `TextOverride.region_index` — aligns positionally to this list.
2. **Positional expansion.** OCR/translate only *process* regions allowed by routing, but **re-expand their outputs to full region length** with empty placeholders for skipped regions, so `len(ocr) == len(translate) == len(regions)` always.

#### Region routing (`[routing]`)
A stage processes a region only if its `region_type` is in that stage's allow-list (`[routing]` config), unless the region's `routing` override says otherwise. The shipped config routes **only `caption`** through ocr/translate/inpaint by default — bubbles and SFX are *detected* but skipped at those stages until opted in (per-region override or a config change via `PUT /config`). Project decision: bubble-only detection is the validated default and **SFX is deferred to manual editing**.

### 3.6 API (`api/`)

Every router is **mounted twice** — under `/api/<path>` and at root `/<path>` (the latter is legacy for the SwiftUI client). The web client always uses `/api`.

| Router | Representative routes |
|---|---|
| `pages` | `POST /pages` (upload), `GET /pages`, `GET /pages/{id}`, `DELETE /pages/{id}`, `DELETE /pages/{id}/artifacts`, `POST /pages/{id}/save`, `POST /pages/load`, `GET /pages/{id}/{image,thumbnail,mask}`, `GET /pages/{id}/artifacts/{stage}`, `PUT /pages/{id}/regions`, `GET|PATCH /pages/{id}/edits`, `POST /pages/{id}/cancel` |
| `pipeline` | `POST /pages/{id}/{detect,ocr,translate,inpaint,render,run-all}` |
| `config` | `GET /health`, `GET|PUT /config`, `GET /config/providers`, `POST /config/providers/{stage}/{name}/load`, `GET|POST /config/models`, `DELETE /config/models/{id}`, `POST /config/models/{id}/download[/cancel]`, `DELETE /config/models/{id}/cache`, `GET|PUT /config/secrets` |
| `events` | `GET /events` (global SSE), `GET /events/{page_id}` (scoped SSE) |
| `fonts` | `GET /fonts` |

(Full route table with request/response shapes: [reference doc §6.3](./codebase-reference-webui-server.md#63-api-surface).)

**202-then-200 pattern.** Every per-stage endpoint passes through `_run_stage()`:

```
provider not loaded yet → kick off background load → 202 {"status":"loading","model":<name>}
provider loaded         → scheduler.run_stage(...)   → 200 with stage-specific JSON
missing dependency      → 409 StageDependencyError
NotImplementedError     → 501
unknown page            → 404
```

Clients wait for the `model_loaded` SSE then retry; `get_or_load` dedup ensures one actual load even under many retries.

**Auth.** `AuthMiddleware` reads `NEKO_AUTH_TOKEN` **from `os.environ`** at app-build time (not from `ServerConfig`). If set, every request needs `Authorization: Bearer <token>` or 401; if unset, auth is bypassed. CORS is wide-open.

**SSE.** `_event_generator` (sse-starlette) subscribes a queue on the `EventBus`, JSON-encodes each event, and unsubscribes on disconnect. The built-in periodic ping keeps the connection alive.

### 3.7 Tests (`tests/`)

Mirrors the package: `test_core/`, `test_pipeline/` (largest: `test_scheduler.py` ~1k lines — deps, routing/expansion, aux fan-out, mask cleanup, cancellation; plus reading-order, session/edits, stage-progress, atomic), `test_providers/` (one file per provider, mocked; plus opt-in real-model integration), `test_runtime/`, `test_api/`. `asyncio_mode = "auto"`; `addopts = "-m 'not slow'"`.

```bash
pytest                          # default, excludes slow
pytest -m slow                  # real-model integration (downloads + runs inference)
pytest tests/test_providers -v
```

### 3.8 Setup tooling

`scripts/setup_llama_cpp.py` detects host OS / CPU arch / GPU vendor and prints the install command for the native `llama.cpp` `llama-server` binary — needed **only** for the optional `paddleocr-vl` OCR provider. The Python wrapper `llama-cpp-python` is **not** used: its server has no chat handler for PaddleOCR-VL's Ernie-VL architecture and silently drops image inputs.

---

## 4. Frontend — `neko-web/`

React 19 + TypeScript SPA built with Vite 8. Stack: Tailwind v4 (theme-in-CSS, no config file), react-router 7, **zustand** (UI state), **@tanstack/react-query** (server state), **idb** (IndexedDB), **konva/react-konva** (canvas editor), **jspdf + jszip** (export). Dev server on `:5173` proxies `/api` → `:8080`.

### 4.1 App shell & routing

`main.tsx` mounts `App` inside `QueryClientProvider` + `BrowserRouter`. There is **no NavBar** — navigation is via each view's `DeskHeader` and a global `CommandPalette` (⌘K). Routes:

| Path | View | Purpose |
|---|---|---|
| `/` | `LibraryView` | Series shelves (entry point) |
| `/chapter/:chapterId` | `ChapterView` | Page contact-sheet, upload, export |
| `/workspace/:pageId` | `WorkspaceView` | The canvas editor + SSE hub (`pageId` = serverPageId) |
| `/settings/:tab?` | `SettingsView` | server / models / translation / routing / export / shortcuts |

### 4.2 State architecture (the three-way split)

| Concern | Owner | Notes |
|---|---|---|
| **Server snapshots** | react-query | `["health"]`, `["config"]`, `["providers"]`, `["models"]`, `["page", id]`. `staleTime 30s`, `retry false`. |
| **Ephemeral UI state** | zustand (4 stores) | `pipelineStore` (stage machine + `stageVersions` counter driving artifact refetch), `editorStore` (overrides, layer visibility, undo/redo), `workspaceStore` (canvas viewport, selection, tool), `toastStore`. **No persistence middleware.** |
| **Durable local data** | IndexedDB (`neko-library` v3) | the entire library catalog + page image blobs (the server has no series/chapter concept). |

**Pipeline progress is not in react-query** — it flows over SSE into `pipelineStore` and is reconciled against the server on reconnect (`useReconciliation`).

### 4.3 Library model & the two-id contract

```
Series  →  Chapter  →  Page
```

The hierarchy lives entirely in IndexedDB (object stores `series`, `chapters`, `pages`, `glossary`, `pageFlags`). **Every page has two ids:** a local UUID `id` (the IndexedDB keyPath) and a `serverPageId` (the server's session UUID). Routes/SSE/API speak `serverPageId`; server-id lookups go through the `by-pageId` index. `pages.originalBlob` holds the full uploaded image so the canvas renders without a server round-trip; `thumbnailBlob` caches the contact-sheet preview. `glossary`/`pageFlags` are local stand-ins for not-yet-built server features.

### 4.4 API client & SSE (`src/api/`)

`fetch`-based (`client.ts`). Base URL and bearer token come from **`localStorage`** (`serverUrl`, `authToken`). Every request body is camel→snake via `toApi`; every response snake→camel via `fromApi` (`caseConvert.ts`). `stageRequest` treats **HTTP 202 as `{loading:true, model}`** (the lazy-load handshake), not an error. SSE (`eventStream.ts`) is **fetch + ReadableStream** (not `EventSource`, so it can send the bearer token), with exponential reconnect; only `WorkspaceView` subscribes (settings tabs poll instead).

### 4.5 The canvas editor (`components/workspace/Canvas.tsx`)

A `react-konva` `<Stage>` with three z-ordered layers: **image** (original / inpaint / mask `<KImage>`, each gated by `editorStore.layers`), **detection** (`RegionOverlay` per region + live draw rect), and **text** (`pixelRatio=1`, translated text as `<Text>`). Artifacts load keyed on `pageId` + `stageVersions[stage]` (the original image from IndexedDB; mask/translations/inpaint from the server). Supports pan, pointer-anchored wheel zoom, fit, draw-new-region (absolute image pixels), and selection. DOM overlays (numbered `RegionMark` chips, the `StickyInspector` post-it) are projected over the stage via the shared `projection.ts`.

The right rail shows one of: `RegionInspector` (pinned region editor), `DetectionTuningPanel`, or the default `PipelineRunningPanel` + `TranscriptPanel`.

### 4.6 Editing & export

Region geometry/type/routing edits persist immediately (`PUT /pages/{id}/regions`); OCR/translation text edits go to `editorStore` (instant on-canvas) and flush to the server on a **3 s debounce** (`PATCH /pages/{id}/edits`). Export (`useChapterExport`) uses the render artifact if `render` is complete, else the original image; produces PDF (jsPDF) or ZIP/CBZ/JPEG (JSZip), cancellable between pages.

### 4.7 Styling

Tailwind v4 with the entire theme defined via `@theme` tokens in `index.css` — a "Reader's Desk" aesthetic (warm paper palette, sharp 2–3 px corners, serif body type, vermillion "hanko" accent, kanji stage stamps 検読訳消刷). Shared primitives in `components/shared/`. Stage hues and region-type colors (bubble purple / caption green / sfx vermillion) are consistent across Konva, DOM overlays, and panels.

---

## 5. Cross-cutting design contracts

These seams hold the two codebases together; the [reference doc §5](./codebase-reference-webui-server.md#5-cross-cutting-clientserver-contracts) tabulates them in full.

### 5.1 Wire conventions
- **Case:** server snake_case ↔ client camelCase, bridged by `caseConvert`.
- **Dual mounting:** every route at `/api/<path>` and `/<path>`.
- **Auth:** optional Bearer; token from `os.environ["NEKO_AUTH_TOKEN"]`.

### 5.2 Lazy + deduplicated provider loading (202-then-200)
Heavy ML models load on first use, exactly once, with concurrent callers awaiting the same load. The first stage request to an unloaded provider returns 202 + a background load; the SSE stream surfaces `model_loaded`/`model_load_error`; the client retries.

### 5.3 Detection mask handling
`DetectionResult.mask` is **never inline JSON** — fetched as PNG via `GET /pages/{id}/mask`, stored as a `.npy` sidecar. After DETECT, the segmenter mask is **cleaned** (`mask_cleanup_*` config): pixels outside the dilated bbox-union of `mask_cleanup_region_types` are zeroed, stripping screentone/hair false positives.

### 5.4 Reading order
`sort_for_reading(regions)` (pure function): captions first, then bubbles+SFX together; within each tier, banded top-to-bottom then **right-to-left** (manga), band tolerance = `0.5 × median region height`. **Panel-aware ordering is aspirational** — the current sort is purely geometric; no panel detection exists in code yet (see the panel-aware plan in `docs/superpowers/plans/`).

### 5.5 Resource-aware concurrency
GPU=1 prevents OOM; CPU=4 throttles; NETWORK=8 allows cloud-provider parallelism. DETECT auxiliaries fan out **outside** the primary semaphore to avoid GPU-vs-GPU deadlock.

### 5.6 Atomic disk persistence
All session artifacts are written `.tmp` + `os.replace`. A `kill -9` mid-stage cannot corrupt session state; `hydrate()` recovers (and `run_all` resumes) on restart.

---

## 6. Current implementation status

| Stage | Default provider | Status | Notes |
|---|---|---|---|
| DETECT | `rtdetr-comic` | ✅ Working | + 2 working auxiliaries (CTD segmenter, font detector); CTD tiled inference |
| OCR | `manga-ocr` | ✅ Working | in-process ONNX; `paddleocr-vl` available as an alternative |
| TRANSLATE | `google-translate` | ✅ Working | `deepl` available as an alternative |
| INPAINT | `aot` | ✅ Working | AOT-GAN; `lama` available as an alternative |
| RENDER | `neko-renderer` | ✅ Working | PIL word-wrap + binary-search font fit |

**End-to-end `run-all` works.** All five providers load and report `ready` at startup. (Earlier SDD revisions marked TRANSLATE/RENDER as stubs and INPAINT as `lama` — that is no longer accurate.)

---

## 7. Open work

### 7.1 Server
- **Panel-aware reading order** — implement the parked panel-detection hook (kumiko-based) per `docs/superpowers/plans/2026-05-22-panel-aware-reading-order.md`; today's sort is geometric banded-RTL only.
- **Robustness** — no retry policy if the `paddleocr-vl` `llama-server` subprocess crashes mid-inference.

### 7.2 Web client (built-but-unwired surface)
Several components exist but aren't mounted/wired yet and represent the near-term frontend backlog: the `CommandPalette` actions (currently no-op), undo/redo keybindings, a trigger to open `DetectionTuningPanel`, `ModelDownloadCard`, `StageDetailPopover`, `RegionContextMenu`, `GlossarySuggestion`, the layer-toggle UI, and the per-region progress ticker. Export figures (size/ETA) and the CBZ `comicinfo.xml` are placeholders. `getSecrets`/`updateSecrets` exist in the client but no Settings tab consumes them.

### 7.3 Client↔server drift to reconcile
`ConfigResponse` carries optional fields the server may not return (`gpuConcurrency`, `modelCacheDir`, `detectionThreshold`, …); the UI uses fallbacks. A glossary store and a per-page `markedDone` flag currently live in IndexedDB awaiting server endpoints.

---

## 8. Cross-cutting themes & invariants

1. **Contract-first.** Server Pydantic models in `core/` are the single source of truth; the web client mirrors them in camelCase via `caseConvert`.
2. **Strict layering.** No upward imports. `api` may import everything; `core` imports nothing but pydantic + numpy.
3. **Lazy + deduplicated provider loading**, surfaced over HTTP via the 202-then-200 pattern.
4. **Atomic disk writes** for all session artifacts; crash-safe; `hydrate()` + `run_all` resume on restart.
5. **Resource-aware concurrency** (GPU=1 / CPU=4 / NETWORK=8); aux fan-out outside the primary semaphore.
6. **DAG-enforced pipeline.** Out-of-order requests return 409 naming the missing predecessor.
7. **Index alignment is sacred** — reading-order indexing + positional expansion keep all per-region artifacts aligned by position.
8. **Silent-failure aversion** — config mismatches (a default provider name not registered) log warnings; cloud providers missing a key are skipped, not errored.
9. **Platform-aware ML** — Apple Silicon uses Metal/MPS; Intel Macs fall back to CPU (and force CPU for paddleocr-vl); CoreML is opt-in for the CTD segmenter only.

---

## 9. Operational notes

### 9.1 Platform support (paddleocr-vl GPU mode)

| Host | Mode | Notes |
|---|---|---|
| Apple Silicon (M1+) | Metal, all layers offloaded | Recommended |
| Intel Mac | CPU fallback | bf16 Metal kernels not supported on AMD/Intel GPUs; paddleocr-vl forced to CPU |
| Linux + NVIDIA | CUDA | prebuilt from llama.cpp releases, or `-DGGML_CUDA=ON` |
| Linux + AMD/Intel | Vulkan (optional) | prebuilt from llama.cpp releases |
| Windows + NVIDIA | CUDA | prebuilt zip from llama.cpp releases |

The **default** OCR provider `manga-ocr` is in-process ONNX and needs none of the above; the table applies only when switching OCR to `paddleocr-vl`.

### 9.2 Storage layout

```
~/.neko/
  models/                    — HuggingFace model cache (rtdetr, ctd, font, manga-ocr, aot, …)
  sessions/<uuid>/           — per-page artifacts (see §3.5)
  secrets.toml               — API keys written via PUT /config/secrets (chmod 0600)
  perf-YYYYMMDD.jsonl        — per-run perf records (when verbose/perf logging on)
```

Both `models/` and `sessions/` are configurable via `model_cache_dir` / `sessions_dir` in `neko-config.toml`.

### 9.3 Configuration files

| File | Tracked | Purpose |
|---|---|---|
| `neko-server/neko-config.toml` | ✅ | host/port, cache dirs, concurrency, active providers, routing, CTD params |
| `neko-server/.env.example` | ✅ | secret variables template |
| `neko-server/.env` | ❌ | real secrets (`DEEPL_API_KEY`, `GOOGLE_API_KEY`, `NEKO_AUTH_TOKEN`) |
| `~/.neko/secrets.toml` | ❌ | keys set at runtime via the Settings UI |
| `~/.neko/models/`, `~/.neko/sessions/` | ❌ | runtime caches |
| `neko-web` server URL / auth token | ❌ | stored in browser `localStorage` (`serverUrl`, `authToken`) |

---

## 10. Glossary

| Term | Definition |
|---|---|
| **Stage** | One of detect, ocr, translate, inpaint, render. |
| **Provider** | A swappable implementation of a stage (e.g. `manga-ocr` for ocr). |
| **Active provider** | The provider currently selected for a stage, set via config or `PUT /config`. |
| **Auxiliary provider** | A `role != "primary"` provider that runs alongside the primary (only DETECT has them: segmenter, font detector). |
| **Session / page** | The complete pipeline state for one uploaded page: image + per-stage artifacts. |
| **serverPageId** | The web client's reference to a server page UUID (the local catalog has its own UUID `id`). |
| **Routing** | Which region types flow through ocr/translate/inpaint (`[routing]` config + per-region overrides). |
| **202-then-200 pattern** | First call to a stage with an unloaded provider returns 202 and kicks a background load; the client retries after the `model_loaded` SSE. |
| **Positional expansion** | OCR/translate re-expand their outputs to full region length with empty placeholders so indices stay aligned with `regions`. |
| **hanko** | The vermillion stamp motif in the web UI; also the kanji stage chips (検読訳消刷). |
