# NEKO — Web UI & Server Engineering Reference

> **Scope:** `neko-server` (FastAPI backend) and `neko-web` (React frontend). The `NEKO/` SwiftUI macOS client is **out of scope** and intentionally ignored here.
>
> **Audience:** an engineer (or agent) working on this codebase for the first time. This is a reference/orientation document, not a code review — it describes how things *are*, the contracts that hold the system together, and the non-obvious gotchas you need before touching anything.
>
> **Last generated:** 2026-05-27. Paths are relative to `/Users/thompson/Desktop/game/`. Code references use `file:line`.

---

## Table of contents

1. [What NEKO is](#1-what-neko-is)
2. [System architecture at a glance](#2-system-architecture-at-a-glance)
3. [Running it locally](#3-running-it-locally)
4. [The pipeline — the core mental model](#4-the-pipeline--the-core-mental-model)
5. [Cross-cutting client↔server contracts](#5-cross-cutting-clientserver-contracts)
6. [neko-server reference](#6-neko-server-reference)
7. [neko-web reference](#7-neko-web-reference)
8. [Consolidated gotchas](#8-consolidated-gotchas)
9. [Glossary](#9-glossary)

---

## 1. What NEKO is

NEKO is a **manga translation pipeline**. Given a raw manga page (Japanese), it:

1. **detects** text regions (speech bubbles, captions, SFX),
2. **OCRs** the Japanese text in each region,
3. **translates** it to English,
4. **inpaints** (erases) the original text from the artwork, and
5. **renders** the translated English back into the cleaned bubbles.

The output is a translated page, plus an editor where a human can correct regions, OCR, translations, fonts, and layout before exporting.

Two surfaces consume the same backend:
- **`neko-web`** — the React web client (this doc).
- **`NEKO/`** — a SwiftUI macOS app (out of scope; its existence explains the server's legacy non-`/api` routes).

---

## 2. System architecture at a glance

```
┌─────────────────────────┐         HTTP /api/* (REST)          ┌───────────────────────────┐
│        neko-web          │  ─────────────────────────────────▶ │        neko-server          │
│  React 19 + Vite + TS    │         SSE  /api/events            │   FastAPI + uvicorn          │
│  :5173 (dev)             │  ◀───────────────────────────────── │   :8080                      │
│                          │                                     │                             │
│  • IndexedDB library     │     Vite dev proxy: /api → :8080     │  • ProviderRegistry          │
│  • zustand UI state      │                                     │  • PipelineScheduler         │
│  • react-query server    │                                     │  • SessionManager (disk)     │
│  • Konva canvas editor   │                                     │  • EventBus → SSE            │
└─────────────────────────┘                                     │  • 5-stage pipeline + ML     │
                                                                 └───────────────────────────┘
                                                                       │  models cached at
                                                                       ▼  ~/.neko/models
                                                                  HuggingFace repos +
                                                                  (PaddleOCR-VL only)
                                                                  external `llama-server`
```

- The **server owns the ML pipeline and per-page session state** (persisted to `~/.neko/sessions`). It is keyed by opaque `page_id` session UUIDs and has **no concept of series/chapters**.
- The **web client owns the library hierarchy** (series → chapters → pages) entirely in **IndexedDB**, plus all transient editor UI state. It treats the server's `page_id` as a foreign key (`serverPageId`).
- **Real-time progress** flows server→client over **SSE**; request/response data flows over REST.
- Server speaks **snake_case**, client speaks **camelCase**; a recursive converter bridges every request/response.

---

## 3. Running it locally

### Server (`neko-server/`)

```bash
cd neko-server
python scripts/setup_llama_cpp.py   # only needed for the paddleocr-vl OCR provider
pip install -e ".[dev]"             # registers the `neko` console script
neko serve --reload                 # or: python -m neko.cli serve --reload
```

- Binds `0.0.0.0:8080` by default (from `neko-config.toml`). Flags: `--host`, `--port`, `--reload`, `--verbose/-v`, `--config path/to.toml`.
- Bare uvicorn fallback (no banner): `uvicorn neko.main:create_app --factory --reload --port 8080`.
- The **active OCR provider is `manga-ocr`** (in-process ONNX), so `llama-server` is **not** required unless you switch OCR to `paddleocr-vl`.
- Models download lazily on first use into `~/.neko/models`.

> **Setup gotcha:** if you skip `pip install -e`, `neko` won't be on `PATH` and `pip show neko-server` will be empty. `python -m neko.cli serve` still works **only when run from inside `neko-server/`** (the package is importable from CWD). Prefer the editable install.

### Web UI (`neko-web/`)

```bash
cd neko-web
npm install          # if node_modules is missing
npm run dev          # Vite dev server on :5173, proxies /api → :8080
```

Other scripts: `npm run build` (`tsc -b && vite build`), `npm run preview`, `npm run lint`. **There is no `test` script** — run `npx vitest` (jsdom + `fake-indexeddb`).

Then open **http://localhost:5173**.

> The client's server base URL/token come from **`localStorage`** (`serverUrl`, `authToken`), not env vars. Empty `serverUrl` ⇒ relative `/api` fetches routed by the Vite proxy. Set `localStorage["neko:debug"]="1"` for `[neko:api]`/`[neko:sse]` console logging.

---

## 4. The pipeline — the core mental model

Five ordered stages, each served by a swappable **provider**:

```
detect ──▶ ocr ──▶ translate ──▶ inpaint ──▶ render
```

Dependency graph (`neko/pipeline/scheduler.py:35-49`):

| Stage | Depends on | Input | Output artifact |
|---|---|---|---|
| `detect` | — | original image bytes | `DetectionResult` (regions + optional mask) |
| `ocr` | detect | image + regions | `list[RecognizedText]` |
| `translate` | ocr | recognized texts | `list[TranslatedText]` |
| `inpaint` | detect | image + regions + mask | cleaned image (PNG bytes) |
| `render` | translate, inpaint | cleaned image + translations + edits | final image (PNG bytes) |

Default active providers (`neko-config.toml`): `detect=rtdetr-comic`, `ocr=manga-ocr`, `translate=google-translate`, `inpaint=aot`, `render=neko-renderer`.

### The two contracts that make the pipeline work

1. **Reading-order indexing.** After detect, `regions[i]` is in **reading order** (manga RTL), *not* raw model output order. The scheduler re-sorts via `sort_for_reading` before persisting. **Every downstream artifact is positionally aligned to this list** — `ocr[i]`, `translate[i]`, and `TextOverride.region_index` all index into the same order.

2. **Positional expansion.** OCR/translate only *process* regions that routing allows (see §6.7), but they **re-expand their outputs back to full region length** with empty placeholders for skipped regions. So `len(ocr) == len(translate) == len(regions)` always, regardless of routing. Never return only the filtered subset.

### Region routing

A stage processes a region only if the region's type is in that stage's allow-list (`[routing]` in config), unless a per-region `routing` override says otherwise. The shipped config routes **only `caption`** through ocr/translate/inpaint by default — bubbles and SFX are *detected* but skipped at those stages until opted in. (Project note: bubble-only detection is the validated approach and SFX is deferred to manual editing — see `memory/project_detection_findings.md`.)

---

## 5. Cross-cutting client↔server contracts

These are the seams where the two codebases must agree. Get these wrong and things break silently.

| Contract | Server side | Client side |
|---|---|---|
| **Case** | snake_case JSON | camelCase types; every body→`toApi` (camel→snake), every response→`fromApi` (snake→camel) in `neko-web/src/api/caseConvert.ts` |
| **Dual route mounting** | every router mounted at `/<path>` **and** `/api/<path>` (`neko/main.py:278-291`) | always uses the `/api` prefix |
| **Lazy model load (202)** | if the active provider for a stage isn't loaded, the stage POST returns **HTTP 202** `{status:"loading", model}` and kicks a background load (`neko/api/pipeline.py:40-46`) | `stageRequest` treats 202 as `{loading:true, model}` (not an error); waits for the SSE `model_loaded`, then retries (`neko-web/src/api/client.ts:70-87`) |
| **SSE** | `sse-starlette` EventSource at `/events` (firehose) and `/events/{page_id}` | consumed via `fetch`+ReadableStream (NOT `EventSource`, so it can send the bearer token) in `eventStream.ts`; only `WorkspaceView` subscribes, filtering by `event.pageId` |
| **Reading-order index** | `regions[i]` reading-ordered; outputs index-aligned | `TextOverride.regionIndex`, transcript rows, text layer all index by position |
| **Mask transport** | `DetectionResult.mask` is **never** inline JSON; fetched as PNG via `GET /pages/{id}/mask`; stored on disk as `.npy` | `api.getMask(pageId)` returns a blob |
| **Auth** | optional Bearer; token read from `os.environ["NEKO_AUTH_TOKEN"]` at app build (`neko/main.py:268`) | `Authorization: Bearer <localStorage.authToken>` on every REST + SSE call |

### Known client↔server drift (frontend ahead of backend)

The client declares some shapes/routes the server doesn't fully provide yet; all degrade gracefully:
- `getOriginalImage`, `getThumbnail`, `cancelRun` target routes that may 404 on older servers (client tolerates 404). *(The current server **does** implement `/pages/{id}/image`, `/thumbnail`, and `/cancel` — verify per deployment.)*
- `ConfigResponse` carries many optional fields the server may omit (`gpuConcurrency`, `modelCacheDir`, `detectionThreshold`, …); UI uses `?? default` fallbacks.
- `getSecrets`/`updateSecrets` exist in the client but **no UI tab consumes them**.
- `glossary` and `markedDone` are **IndexedDB stand-ins** living inside the `api` object, awaiting server features.

The SSE event union the client understands (`neko-web/src/api/types.ts`): `model_loading`, `model_loaded`, `model_load_error`, `stage_progress`, `stage_completed`, `stage_error`, `model_download_progress`, `model_download_complete`, `model_download_cancelled`, `model_download_error`, `run_cancelled`.

---

## 6. neko-server reference

FastAPI backend. Layering principle: `core/` is pure (pydantic + numpy only); `runtime/` and `pipeline/` depend on `core/`; `api/` wires everything together in `main.py`. Providers are imported lazily at startup to keep import-time light.

### 6.1 Module map

```
neko/
├── __init__.py            # __version__ = "0.1.0"
├── cli.py                 # `neko serve` entrypoint; banner-wrapped lifespan; --reload factory
├── console.py             # Rich logging handler + banner/shutdown rendering
├── main.py                # create_app() FastAPI factory + lifespan (the heart of startup)
├── api/                   # HTTP routers
│   ├── dependencies.py    # Depends() accessors pulling singletons off app.state
│   ├── pages.py           # session lifecycle + artifact retrieval
│   ├── pipeline.py        # per-stage + run-all execution
│   ├── config.py          # /health, /config, providers, models, secrets
│   ├── events.py          # SSE streams
│   └── fonts.py           # font listing
├── core/                  # pure domain layer
│   ├── enums.py           # PipelineStage, RegionType, BlockType, ResourceType, ProviderStatus
│   └── models.py          # pydantic models (TextRegion, DetectionResult, ...)
├── pipeline/
│   ├── scheduler.py       # PipelineScheduler — dep graph, semaphores, dispatch, run_all
│   ├── session.py         # PageSession + SessionManager (disk-backed)
│   ├── reading_order.py   # geometric RTL reading-order sort
│   ├── stage_progress.py  # StageProgressAggregator — weighted SSE progress
│   └── _atomic.py         # atomic_write_* helpers (tmp + os.replace)
├── runtime/
│   ├── config.py          # ServerConfig (pydantic-settings): TOML + .env + secrets.toml
│   ├── registry.py        # ProviderRegistry — lazy load, fallback chains, "active"
│   ├── model_registry.py  # ModelRegistry / ModelEntry — downloadable HF model catalog
│   ├── download_manager.py# serial download queue w/ SSE progress, resume, cancel
│   ├── event_bus.py       # async pub/sub for SSE
│   ├── perf.py            # PhaseRecorder, ContextVar plumbing, JSONL perf tee
│   ├── device.py          # torch/ONNX device detection, CoreML opt-in
│   ├── hf_resolver.py     # HF URL/blob resolution
│   └── ranged_transfer.py # parallel ranged HTTP fetch
├── providers/             # stage implementations (see §6.6)
│   ├── base.py            # provider ABCs / interface contracts
│   ├── detection/         # rtdetr_detector, ctd_segmenter, font_detector
│   ├── ocr/               # manga_ocr, paddle_ocr_vl
│   ├── translation/       # google_translate, deepl
│   ├── inpainting/        # aot, lama
│   └── rendering/         # neko_renderer, _layout
└── assets/fonts/          # bundled .ttf fonts served via /fonts
```

### 6.2 Startup & app construction (`neko/main.py`)

`create_app(config_path=None, env_file=None) -> FastAPI`. Almost all real work is in the `lifespan` CM (`main.py:63-263`), run once at startup:

1. **Config resolution** (`:70-82`) — find `neko-config.toml` in CWD if not passed; build `ServerConfig`.
2. **Runtime components** (`:85-101`) — `EventBus`, `ProviderRegistry`, `SessionManager` + `sessions.hydrate()` (resume-on-restart), `PipelineScheduler` wired with concurrency limits + routing.
3. **Lazy provider imports** (`:104-113`) — only at startup, not module import.
4. **Model catalog** (`:116-184`) — register all builtin downloadable HF models.
5. **DownloadManager** (`:188-195`) started; `registry.attach_model_registry(...)`.
6. **Hardware detection** (`:202-206`) — torch device, ONNX EPs, CoreML options.
7. **Provider registration** (`:209-224`) — every provider *registered* (not loaded): 3 detect (rtdetr primary + ctd segmenter + font detector aux), 2 ocr, 2 inpaint, 2 translate, 1 renderer.
8. **Activate configured** (`:226-234`) — `set_active(stage, name)` per config; missing name → warning, not fatal.
9. **Eager preload** (`:243-249`) — `preload_with_fallback` per stage/role; failures non-fatal.
10. **app.state** (`:252-258`) — `config`, `event_bus`, `registry`, `sessions`, `scheduler`, `model_registry`, `download_manager`.

**Middleware & routing** (`:265-296`):
- **AuthMiddleware** (`:41-52`) — reads `os.environ["NEKO_AUTH_TOKEN"]` at build time. Unset/empty ⇒ no auth; else every request needs `Authorization: Bearer <token>` or 401. *Note: this reads the env var, **not** `ServerConfig.neko_auth_token`.*
- **CORS** wide open (`*`).
- **Dual mounting** — every router at `/api/<path>` and `/<path>` (legacy Swift paths).
- **Static SPA** — if `../../neko-web/dist` exists, it's served at `/`.

**CLI** (`neko/cli.py`): single `serve` subcommand. Reload path can't pass a live app to uvicorn, so it stashes config in env vars (`NEKO_CONFIG_PATH`, etc.) and points uvicorn at the factory `neko.cli:_reload_factory`. The provider-status banner is rendered by **wrapping the lifespan** (`_wrap_lifespan_with_banner`, `cli.py:49-88`) rather than `@app.on_event`, because Starlette can skip on_event handlers when a lifespan CM is active. Sets `PYTORCH_ENABLE_MPS_FALLBACK=1` before any torch import.

**Logging** (`neko/console.py`): `NekoRichHandler` is the sole root handler. Access-log filtering suppresses `/events` and `/pages/{id}/status` always, and hides GETs unless `--verbose`. `print_banner` shows the per-stage provider table with `● ready`/`○ not loaded`.

### 6.3 API surface

Every path below is also available under `/api/...`. Auth (Bearer) applies globally if `NEKO_AUTH_TOKEN` is set.

| Method | Path | File:line | Purpose |
|---|---|---|---|
| GET | `/health` | config.py:14 | `{status:"ok", version}` |
| GET | `/config` | config.py:20 | active providers, host/port, routing region types |
| PUT | `/config` | config.py:79 | patch active providers / routing; persists TOML; live-updates scheduler |
| GET | `/config/providers` | config.py:38 | `ProviderInfo[]` (status, role, model_ids) |
| POST | `/config/providers/{stage}/{name}/load` | config.py:44 | load provider into memory; primary → also active + persist |
| GET | `/config/models` | config.py:145 | `ModelEntry[]` (status, download_progress, extra_files) |
| POST | `/config/models` | config.py:163 | register custom HF model (201; 409 dup) |
| DELETE | `/config/models/{id}` | config.py:191 | remove user model (204; 403 builtin) |
| POST | `/config/models/{id}/download` | config.py:202 | enqueue download (202 `{position}`) |
| POST | `/config/models/{id}/download/cancel` | config.py:314 | cancel download |
| DELETE | `/config/models/{id}/cache` | config.py:221 | delete cached files (entry preserved) |
| GET | `/config/secrets` | config.py:247 | presence-only booleans (never values) |
| PUT | `/config/secrets` | config.py:261 | set/clear API keys → secrets.toml; rebuilds translators in place |
| POST | `/pages` | pages.py:20 | upload image → create session (201 `{page_id, created_at}`) |
| GET | `/pages` | pages.py:31 | list sessions as `PageSummary[]` |
| GET | `/pages/{id}` | pages.py:37 | metadata + `completed_stages` |
| DELETE | `/pages/{id}` | pages.py:51 | delete session + disk dir |
| DELETE | `/pages/{id}/artifacts` | pages.py:60 | clear artifacts, keep source image |
| POST | `/pages/{id}/save` | pages.py:69 | save session to disk `{path}` |
| POST | `/pages/load` | pages.py:85 | load from path → **assigns a NEW id** |
| GET | `/pages/{id}/image` | pages.py:99 | original bytes (`image/png`) |
| GET | `/pages/{id}/thumbnail` | pages.py:119 | 400px JPEG (on demand) |
| GET | `/pages/{id}/artifacts/{stage}` | pages.py:135 | image bytes, or JSON for detect/ocr/translate |
| GET | `/pages/{id}/mask` | pages.py:183 | detection mask PNG |
| PUT | `/pages/{id}/regions` | pages.py:203 | replace regions (full PUT); preserves mask |
| GET | `/pages/{id}/edits` | pages.py:238 | `PageEdits` |
| PATCH | `/pages/{id}/edits` | pages.py:254 | merge text overrides + layer visibility |
| POST | `/pages/{id}/cancel` | pages.py:109 | cancel in-flight run_all (idempotent) |
| POST | `/pages/{id}/detect` | pipeline.py:64 | run DETECT (or 202 loading) |
| POST | `/pages/{id}/ocr` | pipeline.py:77 | run OCR |
| POST | `/pages/{id}/translate` | pipeline.py:90 | run TRANSLATE |
| POST | `/pages/{id}/inpaint` | pipeline.py:103 | run INPAINT |
| POST | `/pages/{id}/render` | pipeline.py:116 | run RENDER |
| POST | `/pages/{id}/run-all` | pipeline.py:129 | run whole pipeline; skips already-done stages |
| GET | `/events` | events.py:32 | SSE firehose |
| GET | `/events/{page_id}` | events.py:38 | SSE scoped to one page |
| GET | `/fonts` | fonts.py:41 | available font families |

**Single-stage execution** (`_run_stage`, pipeline.py:27): 404 if unknown session; **202 + background load** if the active provider isn't loaded; else `await scheduler.run_stage(...)`. Error mapping: `StageDependencyError`→409, `NotImplementedError`→501, `KeyError`→404, else 500. `run_all` skips stages already in `session.artifacts` (idempotent resume).

### 6.4 Domain models (`neko/core/`)

**Enums** (`enums.py`): `PipelineStage{detect,ocr,translate,inpaint,render}`, `RegionType{bubble,caption,sfx}`, `BlockType{text,picture,ruler,barcode}`, `ResourceType{gpu,cpu,network}` (drives semaphores), `ProviderStatus{not_loaded,loading,ready,error}`.

**Models** (`models.py`, mostly `frozen=True`):

| Model | Key fields | Notes |
|---|---|---|
| `FontHints` | text_color, stroke_color (RGB), stroke_width, font_size, line_spacing, direction, angle | attached by font-detector aux; consumed by renderer |
| `TextRegion` | bounding_box `(x0,y0,x1,y1)`, contour_points, region_type, block_type, confidence, font_hints?, routing? | the atomic unit between stages; `routing` is a partial per-region override |
| `DetectionResult` | regions, mask (`np.ndarray?`), metadata | `arbitrary_types_allowed` for the numpy mask (serialized as `.npy` side-car) |
| `RecognizedText` | region, text, confidence | OCR output |
| `TranslatedText` | original (`RecognizedText`), translated_text | translate output |
| `TextOverride` | region_index + optional text/font/size/color/stroke/alignment/spacing/offsets | user edits keyed by region index |
| `PageEdits` | text_overrides, layer_visibility | persisted as `edits.json` |
| `ProviderInfo` | name, stage, role, resource_type, status, load_progress?, model_ids | for the Settings UI |
| `PageSummary` | id, created_at, completed_stages | from `GET /pages` |

### 6.5 Provider registry & lifecycle (`neko/runtime/registry.py`)

`ProviderRegistry` keyed `dict[stage, dict[name, provider]]` + `_active: dict[stage, name]`.

- **Roles**: `primary` (one active per stage) vs auxiliaries (`segmenter`, `font_detector` — detect only). Auxiliaries aren't in `_active` and have no fallback siblings.
- **Fallback chains** (`FALLBACK_ORDER`, registry.py:23-28): `(OCR,primary)=[manga-ocr,paddleocr-vl]`, `(TRANSLATE,primary)=[deepl,google-translate]`, `(INPAINT,primary)=[aot,lama]`, `(DETECT,primary)=[rtdetr-comic]`.
- `get(stage)` — returns the active provider **only if already loaded** (else `None` → triggers the 202 path).
- `get_or_load` — loads on demand; concurrent callers dedup on a shared `asyncio.Event`; emits `model_loading`/`model_loaded`.
- `set_active` — sets active and **unloads the previously-active primary** if different (frees memory; next run re-pays load latency, mitigated by eager preload).
- `preload_with_fallback` — walks the chain, skips ineligible (cloud translator with no API key — *silently*, no error event), loads the first that works.
- `start_background_load` — fire-and-forget behind the 202 response.
- **No auto-discovery**: providers are wired by hand in `main.py`. Adding one = create class + `register(...)` + optionally add to `FALLBACK_ORDER` and `ModelRegistry` builtins.

**Provider ABCs** (`neko/providers/base.py`): `BaseProvider` declares `name`, `stage`, `resource_type`, `role="primary"`, `HF_REPOS=[]`, abstract `load(progress_callback)`, `unload()`, `is_loaded`. Per-stage subclasses add the verb: `DetectorProvider.detect`, `SegmenterProvider.segment`, `FontDetectorProvider.detect_fonts`, `OCRProvider.recognize`, `TranslatorProvider.translate`, `InpainterProvider.inpaint`, `RendererProvider.render`. All take a `progress: Callable[[float,str],None] | None`.

### 6.6 Provider catalog

| Stage | Provider | Default | Role | Model / repo | Runtime | Resource |
|---|---|---|---|---|---|---|
| detect | **rtdetr-comic** | ✅ | primary | `ogkalu/comic-text-and-bubble-detector` / `detector.onnx` | in-process ONNX (640², ImageNet norm; class 0=bubble,1=caption,2=sfx; conf≥0.5) | GPU |
| detect | **ctd-segmenter** | ✅ aux | segmenter | `mayocream/comic-text-detector-onnx` | in-process ONNX, UNet→binary text mask; tiled 1024 inference | GPU |
| detect | **yuzumarker-font** | ✅ aux | font_detector | `ogkalu/yuzumarker-font-detection-onnx` | in-process ONNX; 512² per-region crops → `FontHints` | CPU |
| ocr | **manga-ocr** | ✅ | primary | `onnx-community/manga-ocr-base-ONNX` + tokenizer `kha-white/manga-ocr-base` | in-process ONNX (`optimum` ORTModelForVision2Seq); ~110M; ~0.3s/region | CPU |
| ocr | **paddleocr-vl** | — | primary | `PaddlePaddle/PaddleOCR-VL-1.5-GGUF` (GGUF + mmproj) | **subprocess** `llama-server` (mtmd); ~700MB; ~50s/region | GPU |
| translate | **google-translate** | ✅ (TOML) | primary | Google Translate v2 Basic | network (httpx); `GOOGLE_API_KEY`; batch 128 | network |
| translate | **deepl** | — (code default) | primary | DeepL v2 | network (httpx); `DEEPL_API_KEY`; `:fx` → free endpoint; batch 50 | network |
| inpaint | **aot** | ✅ | primary | `mayocream/aot-inpainting` / `model.safetensors` | in-process PyTorch (AOTGenerator) | GPU |
| inpaint | **lama** | — | primary | `mayocream/lama-manga` | in-process PyTorch (FFC/LaMa); flat-fill fast path | GPU |
| render | **neko-renderer** | ✅ | primary | bundled TTFs | in-process PIL; word-wrap + binary-search font fit | CPU |

Notes worth knowing:
- **Detect aux fan-out**: after the rtdetr primary, the segmenter + font detector run concurrently **outside the primary semaphore** (so a GPU primary + GPU segmenter don't deadlock under `gpu=1`). The segmenter result becomes `DetectionResult.mask`; font hints are zipped onto regions (only if counts match). The mask is then **cleaned** (`_clean_segmenter_mask`): mask pixels outside the dilated bbox-union of `mask_cleanup_region_types` are zeroed (strips screentone/hair false positives).
- **All sync ML work goes through `asyncio.to_thread`** so the event loop stays responsive to cancel POSTs and SSE writes.
- **paddleocr-vl** needs `llama-server` on `PATH` before `neko serve`; the `llama-cpp-python` wrapper is deliberately avoided (no Ernie-VL chat handler). Its stdout must be drained or the subprocess deadlocks during model load. Forced CPU (`n_gpu_layers=0`) on Intel Macs.
- **Renderer ignores detected stroke/color hints by default** — only direction/size feed layout; visual stroke is recomputed at ~8% of fitted font size unless a `TextOverride` says otherwise.
- **Bundled fonts** (`neko/assets/fonts/`): ComicNeue (default), Bangers, Caveat, IndieFlower, PatrickHand, PermanentMarker, RussoOne, ShadowsIntoLight, SpecialElite, ArchitectsDaughter.

### 6.7 Pipeline orchestration (`neko/pipeline/`)

**Scheduler** (`scheduler.py`): builds three `asyncio.Semaphore`s from `[concurrency]` (gpu=1, cpu=4, network=8 by default), keyed by each provider's `ResourceType`. `_dispatch` wires the per-stage data shapes and applies routing + positional expansion (§4). `_check_dependencies` raises `StageDependencyError`→409 if a predecessor artifact is missing. `run_all` registers `asyncio.current_task()` for cancellation and skips already-completed stages (resume). There is **no global page-level queue** — concurrency is purely per-resource; multiple pages can run concurrently up to the limits.

**Reading order** (`reading_order.py`): `sort_for_reading(regions)` is a pure function: captions first, then bubbles+SFX together; within each tier, banded top-to-bottom then **right-to-left** (manga), band tolerance = `0.5 × median region height`. **Panel-aware ordering is aspirational** — the current sort is purely geometric banded-RTL; no panel detection exists in code despite a design-doc reference (see `docs/superpowers/plans/2026-05-22-panel-aware-reading-order.md`).

**Stage progress** (`stage_progress.py`): `StageProgressAggregator` combines per-provider fractions into one weighted 0..1 value, published throttled (100ms) as `stage_progress` SSE. DETECT weights its three providers `{rtdetr 0.33, ctd 0.33, font 0.34}` with a message that switches mid-stage; other stages weight the primary 1.0.

### 6.8 Configuration (`neko/runtime/config.py`)

`ServerConfig` is pydantic-settings. **Precedence: env / `.env` > `~/.neko/secrets.toml` (secrets only) > TOML file > field defaults.**

`neko-config.toml` sections:
```toml
host, port, model_cache_dir, sessions_dir        # top-level
[active_providers]  detect/ocr/translate/inpaint/render = "<name>"
[concurrency]       gpu / cpu / network
[routing]           ocr / translate / inpaint = ["<region_type>", ...]
[detect.ctd]        tiled, tile_overlap, mask_cleanup_dilation_px, mask_cleanup_region_types
```

- **Secrets**: `deepl_api_key`, `google_api_key`, `neko_auth_token` → env vars `DEEPL_API_KEY`, `GOOGLE_API_KEY`, `NEKO_AUTH_TOKEN`.
- `save()` writes preferences back to `config_path` (only set when a config file was discovered/passed). `save_secrets()` writes keys to `~/.neko/secrets.toml` (chmod 0600) and **rebuilds affected translator providers in place** so a new key takes effect without restart.
- **Drift to watch**: code default `_DEFAULT_PROVIDERS` says `translate=deepl`, while the live TOML says `google-translate`. TOML wins per-stage; the code default only backfills omitted stages.

**CTD tiled segmentation** (`[detect.ctd]`): `tiled=true` splits the page into 1024² tiles, segments each at native scale, max-pool fuses (~3.7× cost but recovers furigana/small text the long-side-1024 resize crushes). `mask_cleanup_dilation_px=32`, `mask_cleanup_region_types=["bubble","caption","sfx"]`. CoreML EP is opt-in for the CTD model only.

### 6.9 Sessions & persistence (`neko/pipeline/session.py`)

The directory at `sessions_dir` (default `~/.neko/sessions`) is the **source of truth**; `_sessions` is a write-through cache guarded by per-page `asyncio.Lock`.

On-disk layout per `<sessions_dir>/<page_id>/`:
```
manifest.json     # {version:1, id, created_at, stages:[...]}
image.png         # original upload
thumbnail.jpg     # 400px JPEG (q75), best-effort
detect.json       # {regions, metadata, has_mask}
detect_mask.npy   # numpy mask side-car (only if mask present)
ocr.json          # list[RecognizedText]
translate.json    # list[TranslatedText]
inpaint.png       # cleaned image bytes
render.png        # final image bytes
edits.json        # PageEdits
```

- **Atomic writes** everywhere (`_atomic.py`): tmp file + `os.replace`. `hydrate()` (startup) cleans orphan `.tmp`/`.tmp.npy`, reloads every subdir, skips corrupt/version-mismatched manifests with a warning (non-fatal). Manifest `version` pinned to **1**.
- **`POST /pages/load` assigns a NEW page id** — loading an archive never collides.
- `clear_artifacts` wipes stage files + edits but keeps the image (the `DELETE /pages/{id}/artifacts` route), so a page can be re-run.

### 6.10 Events, models & caching, concurrency, perf

- **EventBus** (`event_bus.py`): async pub/sub. **The `channel` argument overwrites `event["type"]`.** Most events publish on type-named channels; the scoped `/events/{page_id}` stream only matches events literally published on the page-id channel, so in practice the **global `/events` firehose** is the reliable stream and clients filter by the `page_id` field.
- **Model catalog** (`model_registry.py`): `ModelEntry` carries `extra_files` for bundles (PaddleOCR-VL = GGUF + mmproj, one entry; manga-ocr = two repos, two entries). An entry only reads `READY` when **all** files are cached. `uncache` deletes the whole `models--{org}--{name}` dir and flips siblings sharing the repo back to not-downloaded. Downloads run through a **serial FIFO queue** (`DownloadManager`) with SSE progress, resumable `.part` files, optional sha256, and cancellation.
- **Perf** (`perf.py`): per-phase timings recorded via a `ContextVar` `PhaseRecorder`; `perf.stage`/`perf.run` records are **logs only** (teed to `~/.neko/perf-YYYYMMDD.jsonl`), **not** on the EventBus/SSE.

### 6.11 Tests (`neko-server/tests/`)

Mirrors the package: `test_core/`, `test_pipeline/` (largest: `test_scheduler.py` ~1047 lines — deps, routing/expansion, aux fan-out, mask cleanup, cancellation; plus reading-order, session/edits, stage_progress, atomic), `test_providers/` (one file per provider, mocked; plus two **opt-in** real-model integration files), `test_runtime/`, `test_api/`.

```bash
pytest                          # default, excludes slow
pytest -m slow                  # real-model integration (downloads + runs inference)
pytest tests/test_providers -v  # provider unit tests
```
`asyncio_mode = "auto"`; `addopts = "-m 'not slow'"`.

---

## 7. neko-web reference

React 19 + TypeScript SPA (Vite 8, Tailwind v4, react-router 7, zustand, react-query, idb, konva, jspdf/jszip).

### 7.1 `src/` map

```
src/
├── main.tsx                 bootstrap: createRoot + QueryClientProvider + BrowserRouter
├── App.tsx                  route table + global overlays + ⌘K/? handlers
├── index.css                Tailwind v4 @theme tokens, .bg-desk, @font-face
├── fonts.ts                 FontEntry list + lazy FontFace loader
│
├── api/                     ── SERVER COMMUNICATION ──
│   ├── client.ts            the `api` object: every REST endpoint, ApiError, auth, IndexedDB fallbacks
│   ├── eventStream.ts       EventStream (SSE via fetch+ReadableStream, not EventSource)
│   ├── caseConvert.ts       fromApi (snake→camel) / toApi (camel→snake)
│   └── types.ts             ALL shared domain types, enums, response shapes, SSE event union
│
├── stores/                  ── GLOBAL UI STATE (zustand) ──
│   ├── pipelineStore.ts     pipeline stage machine for the open page
│   ├── editorStore.ts       text overrides, layer visibility, undo/redo, active font
│   ├── workspaceStore.ts    canvas viewport (scale/pan/tool), region selection/filter
│   └── toastStore.ts        transient toasts
│
├── db/libraryDb.ts          IndexedDB schema (series/chapters/pages/glossary/pageFlags)
│
├── hooks/
│   ├── useChapterExport.ts  CBZ/PDF/PNG/JPEG export via jszip+jspdf
│   └── useReconciliation.ts re-sync pipeline state from server on SSE reconnect
│
├── util/
│   ├── stageDef.ts          single source of truth for the 5 stages (kanji, colors, labels)
│   ├── deletePageCascade.ts server delete + IndexedDB cleanup + pageIds/sortOrder repack
│   └── cn.ts                className joiner
│
├── views/                   LibraryView / ChapterView / WorkspaceView / SettingsView
└── components/              library/ overlays/ settings/ shared/ workspace/
```

**State ownership**: `api/` is the only place the server is touched. `stores/` = ephemeral per-session UI. `db/libraryDb.ts` = durable local catalog + image blobs. react-query = server snapshots. `views/` = route screens; `components/` = presentational.

### 7.2 Build & config

- `vite.config.ts` — react + tailwind plugins; `server.port 5173`, proxy `/api → http://localhost:8080`; Vitest `globals: true, environment: "jsdom"`.
- `tsconfig.json` — ES2022, `moduleResolution: "bundler"`, `strict` + `noUnusedLocals/Parameters/noFallthroughCasesInSwitch`. TypeScript `~6.0.2`. `build = tsc -b && vite build`.
- **No env files** — runtime config lives in `localStorage`: `serverUrl`, `authToken`, `neko:debug`.
- **Tailwind v4, no config file** — all theming via the `@theme {}` block in `index.css` (the "Reader's Desk" warm-paper palette, stage hues, serif type, vermillion "hanko" accent `#c8332b`).

### 7.3 API client (`src/api/client.ts`)

`fetch`-based (not axios). Base URL = `localStorage.serverUrl || ""` (empty ⇒ relative `/api`). `authHeaders()` adds `Authorization: Bearer <token>`. Errors → `ApiError {status, detail}`. Every response runs through `fromApi`; every JSON body through `toApi`. Helpers: `apiFetch` (GET/DELETE), `apiJson` (write), `apiFetchRaw` (blobs), and **`stageRequest`** which special-cases **HTTP 202** as `{loading:true, model}` (the lazy-load handshake; see §5).

Client-only "endpoints" backed by IndexedDB (not the server): `markPageDone`/`isPageDone` (`pageFlags`), `getGlossary`/`upsertGlossaryEntry`/`deleteGlossaryEntry` (`glossary`).

**SSE** (`eventStream.ts`): `fetch` + `ReadableStream` + `TextDecoder`, manual `data:` parsing, `fromApi`, exponential reconnect (1s→30s). Only `WorkspaceView` subscribes (global `/api/events`, filtered by `event.pageId`). Settings tabs **poll** instead (1.5s `setInterval` invalidating react-query keys while downloading/loading).

### 7.4 Server state (react-query)

`QueryClient`: `staleTime 30s`, `retry: false`. Keys (inline, no factory): `["health"]`, `["config"]`, `["providers"]`, `["models"]`, `["page", pageId]`. Mutations live in settings tabs and manually `invalidateQueries`. **Pipeline progress is NOT in react-query** — it flows SSE → `pipelineStore` and is reconciled against the server on reconnect (`useReconciliation`).

### 7.5 Global state (zustand) — four stores, none persisted

| Store | Owns | Key bits |
|---|---|---|
| `pipelineStore` | the stage machine for the open page | `completedStages:Set`, `runningStage`, `loadingModel`, `stageProgress`, **`stageVersions`** (counter bumped per completion — drives artifact refetch on re-runs), `error` |
| `editorStore` | per-page editing | `overrides` (by regionIndex), `layers` (original/inpaint/detection/mask/text; mask off by default), undo/redo stacks, `dirty`, active font |
| `workspaceStore` | canvas viewport + selection | `scale` (0.1–8), `position`, `selectedRegionIndex`, `tool`/`drawMode`, `fitRequestId`, `regionFilter`, `regionPinned`, `detectionTuningOpen` |
| `toastStore` | toasts | `show()` auto-dismiss 5s |

### 7.6 Local persistence (IndexedDB / idb)

Database **`neko-library` v3** (`db/libraryDb.ts`).

| Store | keyPath | Value | Indexes |
|---|---|---|---|
| `series` | `id` | name, author?, notes?, langs, timestamps | `by-updated` |
| `chapters` | `id` | seriesId, number, title?, `pageIds: string[]`, timestamps | `by-series` |
| `pages` | `id` | chapterId, **serverPageId**, originalBlob?, thumbnailBlob?, sortOrder | `by-chapter`, `by-pageId` |
| `glossary` | `id` | term, gloss, langs | — |
| `pageFlags` | `pageId` | markedDone | — |

**Why IndexedDB**: the library hierarchy is client-only (server has no series/chapters). `pages.originalBlob` holds the **full uploaded image** so the canvas renders without a server round-trip; `thumbnailBlob` caches the contact-sheet preview. `glossary`/`pageFlags` are stand-ins for absent server features. **`exportLibrary()` strips blobs.**

> **The two-id model is load-bearing**: every page has a local UUID `id` (keyPath) and a `serverPageId`. Routes/SSE/API use `serverPageId`; lookups by it go through the `by-pageId` index. Mixing them is the most likely source of bugs.

### 7.7 Routing & screens (react-router 7)

| Path | View | Notes |
|---|---|---|
| `/` | `LibraryView` | series shelves; entry point |
| `/chapter/:chapterId` | `ChapterView` | page contact-sheet, upload, export |
| `/workspace/:pageId` | `WorkspaceView` | the editor + SSE hub (`pageId` = serverPageId) |
| `/settings/:tab?` | `SettingsView` | tabs: server/models/translation/routing/export/shortcuts |

There is **no NavBar** — navigation is via each view's `DeskHeader` breadcrumbs and the global `CommandPalette` (⌘K). Only ⌘K and `?` are actually bound; the command palette's `run` callbacks are currently stubs.

### 7.8 The Konva canvas editor (`src/components/workspace/Canvas.tsx`)

The heart of the UI. A `react-konva` `<Stage>` with three z-ordered `<Layer>`s:
1. **Image layer** — three stacked `<KImage>` (original / inpaint / mask@0.3), each gated by `editorStore.layers`, all `listening={false}` so clicks fall through.
2. **Detection layer** — one `RegionOverlay` per region (filtered by type + confidence) + the live draw `<Rect>`.
3. **Text layer** (`pixelRatio={1}`, deliberate) — `TextLayer` rendering translated text as Konva `<Text>`.

- **Artifact loading** keyed on `pageId` + `stageVersions[stage]`: original image from **IndexedDB** (not the server); mask/translations/inpaint from the server when the relevant stage completes. Re-running a stage bumps the version counter → refetch.
- **Zoom/pan/fit**: stage `draggable={!drawMode}`; wheel zoom anchored at pointer, clamped `[fitScale, 5]`; "fit" fits vertically capped at 1×. *(Toolbar zoom uses different clamps `[0.1, 8]` and doesn't re-center — a known divergence.)*
- **Drawing** (draw tool): `screenToImg` converts to **absolute image pixels**; >5px drag appends a new `bubble` `TextRegion` and persists via `onRegionsChange`.
- **Coordinate heuristic** (duplicated in `RegionOverlay`, `TextLayer`, `projection.ts`): coords with `x1<=1 && y1<=1` are treated as 0–1 normalized, else absolute pixels.
- **TextLayer** mirrors the server renderer: binary-search font fit (memoized), and **doubles the logical stroke width** for Konva (which centers strokes) to match PIL's outside-only stroke.
- DOM overlays projected over the stage (`projection.ts`): numbered `RegionMark` chips and the tilted `StickyInspector` post-it.

### 7.9 Workspace component tree

```
WorkspaceView
├─ DeskHeader (breadcrumb)
├─ DisconnectBanner (health-gated)
└─ flex row
   ├─ PageStrip (108px)         page cards + ProgressDots + delete
   ├─ <main> canvas column
   │   ├─ Canvas → <Stage> (image / detection / text layers)
   │   ├─ RegionMarkLayer (DOM)
   │   ├─ CanvasToolStrip (DOM: V/D/T, +/−/fit)
   │   └─ StickyInspector (DOM, when selected && !pinned)
   └─ <aside> right rail (380/420px), ONE of:
      ├─ RegionInspector        (regionPinned + selection)
      ├─ DetectionTuningPanel   (detectionTuningOpen)
      └─ PipelineRunningPanel + TranscriptPanel  (default)
```

Right-rail panels:
- **PipelineRunningPanel** — per-stage rows (kanji hanko chips), run buttons, running-stage progress bar + SSE message, cancel/reset.
- **TranscriptPanel** — per-region OCR ja + translated en; click selects the region.
- **RegionInspector** — deep single-region editor (type, OCR edit, translation textarea, style, per-stage routing toggles, delete/revert/save).
- **DetectionTuningPanel** — confidence/min-size/dilation sliders + "rerun detect" → `patchConfig` then `runDetect`. *(Currently has no UI trigger to open it.)*

### 7.10 Key user flows

- **Series/chapter management** (LibraryView/ChapterView dialogs) → IndexedDB writes. Cascade delete walks chapters→pages calling `api.deletePage` (404-tolerant) then local cleanup; `deletePageCascade` repacks `sortOrder` contiguously.
- **Upload** (ChapterView `handleFiles`): per file `api.uploadPage` → store `LibraryPage` row with original blob + locally-made 200px thumbnail + `serverPageId` + `sortOrder`; push id onto `chapter.pageIds`.
- **Run pipeline** (WorkspaceView): `runStage` (single, guarded by `!runningStage`, handles the 202 loading case) or `runAll`. Progress via SSE → `pipelineStore`; `stage_progress` events dropped unless they match `runningStage` (stale guard); reconnect triggers reconciliation.
- **Edit**: region geometry/type/routing persist immediately via `api.updateRegions`; OCR/translation text edits go to `editorStore` (instant on-canvas) and flush to the server on a **3s debounce** via `patchEdits`. Undo/redo exists in the store but no keybinding invokes it.
- **Export** (`useChapterExport`): per page use the **render artifact if `render` is complete, else the original**. PDF via jsPDF (A4, fit-centered); JPEG/CBZ/PNG via JSZip. Cancellable between pages. *(Filename is static `chapter.{ext}`; dialog size/ETA figures are placeholders; CBZ doesn't actually emit comicinfo.xml.)*

### 7.11 Stage/progress UI & styling

Single source of truth: `util/stageDef.ts` (`STAGE_DEFS`: id, label, kanji 検読訳消刷, hue, classes). Surfaced via `ProgressDots` (5-dot per-page), `PipelineStamps` (header hanko stamps), `PipelineRunningPanel` (live bar + message), `DisconnectBanner`, `ConnectionDot`. No raw console/log stream — the closest thing is the per-stage `message` from `stage_progress`.

Styling: **Tailwind v4 `@theme` tokens** (no config file). "Reader's Desk" aesthetic — warm paper, sharp 2–3px corners, serif body (Source Serif 4), vermillion hanko accent, kanji stamps, slight rotations. Shared primitives in `components/shared/` (`InkButton`, `DeskHeader`, `HankoStamp`, `ProgressDots`, …). Stage hues and region-type colors (bubble purple / caption green / sfx vermillion) are consistent across Konva, DOM overlays, and panels.

---

## 8. Consolidated gotchas

**Server**
1. Routes are **double-mounted** at `/<path>` and `/api/<path>`.
2. Auth token comes from **`os.environ`**, not `ServerConfig`.
3. `registry.get(stage)` returns `None` unless already loaded → drives the **202 loading** path; clients must wait for `model_loaded` and retry.
4. `regions[i]` is **reading-order-indexed**; all downstream artifacts align positionally.
5. OCR/translate outputs are **re-expanded to full region length** with empty placeholders.
6. `DetectionResult.mask` is **never inline JSON** — fetch via `/mask`; stored as `.npy`.
7. EventBus **`channel` overwrites `event["type"]`**; the global `/events` firehose is the reliable stream (filter client-side by `page_id`).
8. `run_all` is **resumable**; sessions **rehydrate from disk** on restart.
9. Detect auxiliaries run **outside the primary semaphore** (GPU deadlock avoidance).
10. `set_active` **unloads** the previous primary.
11. Cloud translators without a key are **silently skipped** during preload.
12. **Atomic writes** everywhere; `hydrate` cleans orphan `.tmp`.
13. `POST /pages/load` assigns a **new id**.
14. `config.save()` needs a `config_path` (only set if a TOML was found/passed).
15. Code default (`translate=deepl`) can **drift** from the live TOML (`google-translate`).
16. **Panel-aware reading order is not implemented** — geometric banded-RTL only.
17. paddleocr-vl needs an external `llama-server` and its stdout drained.

**Web**
1. **Two-id model** (local `id` vs `serverPageId`) — use the `by-pageId` index for server-id lookups.
2. **camelCase on the client**; always route bodies through `toApi`/`apiJson`.
3. **202 ≠ error** in `stageRequest`.
4. SSE is **fetch-stream based** (carries the bearer token); only WorkspaceView subscribes, settings poll.
5. **`stageVersions`** (not just `completedStages`) drives artifact refetch on re-runs.
6. zustand has **no persistence** — refresh wipes UI state; durability is IndexedDB; reconciliation re-seeds on reconnect.
7. Original image comes from **IndexedDB**, not the server — canvas won't render if the local blob is missing.
8. Edits save on a **3s debounce**; failures are swallowed (no offline queue).
9. **Many components are built but not mounted/wired**: `EmptyState`, `StageDetailPopover`, `ModelDownloadCard`, `RegionContextMenu`, `GlossarySuggestion`, layer-toggle UI, the per-region ticker (`regions={[]}`), undo/redo keybindings, all CommandPalette `run` callbacks; `DetectionTuningPanel` has no open trigger.
10. CommandPalette/ShortcutsCard advertise shortcuts that **aren't implemented** (only ⌘K and `?` bound).
11. `localStorage` is the config substrate (`serverUrl`, `authToken`, `neko:debug`); changing it requires invalidating react-query caches.
12. Export filename is static and several dialog figures are placeholders; CBZ comicinfo.xml is advertised but not written.
13. `RegionInspector`'s translation textarea reads the **server value**, not the editor override — can lag behind the live canvas.

---

## 9. Glossary

| Term | Meaning |
|---|---|
| **page / session** | one manga page on the server, keyed by `page_id` (UUID); holds the image + per-stage artifacts on disk |
| **serverPageId** | the client's reference to a server `page_id` (the local catalog has its own UUID `id`) |
| **region** | a detected text area (`TextRegion`): bbox + optional contour + type + confidence + font hints |
| **region type** | `bubble` / `caption` / `sfx` |
| **stage** | one of `detect, ocr, translate, inpaint, render` |
| **provider** | a swappable implementation of a stage (e.g. `manga-ocr` for ocr) |
| **role** | `primary` (one active per stage) or auxiliary (`segmenter`, `font_detector`, detect-only) |
| **routing** | which region types flow through ocr/translate/inpaint (`[routing]` config + per-region overrides) |
| **mask** | binary text mask from the CTD segmenter, used by inpaint; a `.npy` side-car |
| **artifact** | a stage's output (regions JSON, OCR/translate JSON, inpaint/render PNG) |
| **override** | a user edit to a region's text/style (`TextOverride`, keyed by `region_index`) |
| **hanko** | the vermillion stamp motif in the UI; also the kanji stage chips (検読訳消刷) |
| **Reader's Desk** | the web UI's warm-paper visual design system |

---

*Generated by exploring `neko-server/` and `neko-web/` (SwiftUI `NEKO/` excluded). For deeper dives, the per-area notes live in the source at the `file:line` references above.*
