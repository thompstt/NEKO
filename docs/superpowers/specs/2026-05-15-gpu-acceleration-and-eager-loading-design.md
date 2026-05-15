# GPU Acceleration & Eager Provider Loading — Design

**Date:** 2026-05-15
**Status:** Draft
**Hardware target (primary):** 2019 MacBook Pro, Intel i9 + AMD Radeon Pro 5500M (8 GB), macOS 26.4.1

## Goals

1. Cut per-page wall time on the 2019 Intel MBP by moving CTD-segmenter inference off the CPU and onto the AMD GPU via CoreML.
2. Eliminate first-call lazy-load latency by preloading every stage's primary (and detection auxiliaries) at server startup, with automatic per-stage fallback to siblings if the active provider fails to load.
3. Surface load failures clearly to the UI (toast) without crashing the server — users can download or fix the failing model and the rest of the pipeline stays usable.
4. Quiet the CoreML provider's chatty native warnings so logs stay readable, while keeping anything actionable.

## Non-goals

- Re-enabling CoreML for any model other than CTD-segmenter. Empirical measurement (see "Diagnostics" below) shows CoreML is broken for rtdetr, slower than CPU for the manga-ocr ViT (3.2×), and dramatically slower for the autoregressive manga-ocr decoder (11.5× per-token). They stay on CPU.
- Refactoring the PyTorch / MPS code path for inpainting. LaMa on MPS is already in place and is not the bottleneck.
- Suppressing Apple's native `NSLog` "Context leak detected, CoreAnalytics returned false" lines. Doing so requires `os.dup2` on fd 2, which is invasive enough to defer.
- Configurable fallback ordering. The order is hard-coded; users still pick the *active* provider via `config.active_providers`.

## Diagnostic findings that drove this design

Real numbers from `~/.neko/perf-20260515.jsonl` plus a controlled CoreML compute-units probe.

### Where wall time goes today (per page, single-page run)

| Stage / role | Provider | Inference (ms) | Notes |
|---|---|---|---|
| detect / primary | rtdetr-comic | 1,100 | CPU; cheap |
| detect / segmenter | ctd-segmenter | 30,000 | CPU; **dominates** |
| detect / font_detector | yuzumarker-font | 5,200 | CPU |
| ocr | manga-ocr | 4,000 | CPU (ViT encoder + autoreg decoder) |
| inpaint | lama | 9,200 | PyTorch MPS |
| translate | google | 500 | network |

Aggregate per page ≈ 50 s; CTD-segmenter alone is ~60 % of the budget.

### CoreML compute-unit probe on CTD (5-iteration medians, real manga page)

| Config | Median | vs CPU |
|---|---|---|
| ORT CPU only | 29,190 ms | 1.0× |
| **CoreML default (ALL)** | **4,329 ms** | **6.7× faster** |
| CoreML CPUOnly | 26,887 ms | 1.1× |
| **CoreML CPUAndGPU** | **4,321 ms** | **6.8× faster** |
| CoreML CPUAndNeuralEngine | 26,479 ms | 1.1× |

Conclusion: the speedup comes from the AMD GPU via Metal (the 2019 Intel MBP has no Apple Neural Engine; ANE-only CoreML degrades to CPU). Explicitly setting `MLComputeUnits=CPUAndGPU` matches `ALL` and skips the no-op ANE probe.

### CoreML per-model survey (the rest)

| Model | CPU | CoreML+CPU | Decision |
|---|---|---|---|
| rtdetr-comic | 450 ms | inference error | stay CPU |
| yuzumarker-font | 119 ms | 31 ms | stay CPU (3.9× of a tiny number; not worth the complexity) |
| manga-ocr encoder | 112 ms | 363 ms | stay CPU |
| manga-ocr decoder (30 tok) | 273 ms | 3,129 ms | stay CPU (autoregressive ↛ CoreML) |

### Scheduler clarifications uncovered

- The `aux_fan_out_ms` field in `perf.stage` rows is the wall time of the parallel auxiliary fan-out (ctd + font detector) launched after the primary releases its semaphore. It's already accounted for. There is no "39s mystery gap" in the rtdetr row — that field is just included in `stage_total_ms`.
- ctd-segmenter declares `ResourceType.GPU` (`ctd_segmenter.py:25`) but, today, runs on CPU. With CoreML enabled it will actually use the GPU, so the resource_type stays correct. No change needed there.
- Detection auxiliaries (ctd, font_detector) are loaded *lazily on first detect call* via `_run_auxiliary_segment` → `_load_if_needed`. This makes the very first page run pay 5–35 s of model-load latency. Eager preload removes that cliff.

## Architecture

Three workstreams. They share files but are independent enough to land sequentially.

### Workstream A — CoreML for CTD-segmenter

**Per-model gating, not global.** The current `device.py:onnx_providers()` returns one provider list applied to every ONNX provider in `main.py:189-194`. We narrow that:

```python
# neko/runtime/device.py

def onnx_providers(want_coreml: bool = False) -> list[str]:
    """Return ONNX Runtime execution providers in priority order.

    `want_coreml` opts a single provider into CoreML EP. Defaults to off
    because most ONNX models in this app either fail under CoreML
    (rtdetr) or are slower than CPU (manga-ocr).
    """
    ...

def coreml_options(model_label: str) -> list[dict]:
    """Provider options aligned with `onnx_providers(want_coreml=True)`.

    Pins CPUAndGPU (Intel Macs have no ANE) and persists the compiled
    .mlmodelc cache under <models>/coreml-cache/<model_label>/ so that
    server restarts skip the ~2.5 s CoreML compile step.
    """
    cache_dir = Path("~/.neko/models/coreml-cache").expanduser() / model_label
    cache_dir.mkdir(parents=True, exist_ok=True)
    return [
        {"MLComputeUnits": "CPUAndGPU", "ModelCacheDirectory": str(cache_dir)},
        {},  # CPU EP options (none)
    ]
```

`CTDSegmenter.__init__` and `load()` accept `provider_options: list[dict] | None` and pass it through to `ort.InferenceSession`. No other ONNX provider's signature changes.

`main.py` registration becomes:

```python
ort_providers_cpu = onnx_providers()              # CPU only
ort_providers_ctd = onnx_providers(want_coreml=True)
ctd_options = coreml_options("ctd")
...
registry.register(CTDSegmenter(
    downloads=download_manager,
    onnx_providers=ort_providers_ctd,
    provider_options=ctd_options,
))
# rtdetr, font_detector, manga_ocr keep ort_providers_cpu (status quo)
```

**Coexistence with PyTorch MPS (LaMa).** Both use Metal on the same physical AMD device. The existing `gpu=1` semaphore serializes them, so no concurrent-Metal hazards. No change to scheduler concurrency.

### Workstream B — Eager preload with per-stage, per-role fallback

**Goal.** When the server finishes its lifespan startup, every stage has its provider loaded (or has cleanly published `model_load_error` for the user to act on). No pipeline run pays a load cost.

#### Fallback chains

| Stage / role | Active (configurable) | Fallback order | If all fail |
|---|---|---|---|
| detect / primary | rtdetr-comic *or* google-vision | other DetectorProviders that have credentials | error event, stage unusable |
| detect / segmenter | ctd-segmenter | (no siblings) | error event, stage continues without segmentation mask |
| detect / font_detector | yuzumarker-font | (no siblings) | error event, stage continues without font hints |
| ocr | manga-ocr *or* paddle-ocr-vl | other OCRProviders | error event, stage unusable |
| translate | deepl *or* google-translate | other TranslatorProviders with valid keys | error event, stage unusable |
| inpaint | active (e.g. lama) | **AOT → LaMa → Stability** (skip Stability if `inpaint()` is the stub) | error event, stage unusable |
| render | neko_renderer | (no siblings) | error event |

Server startup is **non-fatal** for any single failure. The frontend already consumes `model_load_error` and surfaces a toast; users can download or re-download via the existing Models settings tab. Detection auxiliaries failing in particular must not block startup — the segmenter mask and font hints are nice-to-have, not required for the rest of the pipeline.

#### Implementation

`ProviderRegistry` gains:

```python
def iter_role_chain(self, stage: PipelineStage, role: str) -> Iterable[BaseProvider]:
    """Yield providers for (stage, role) in fallback order: active first,
    then siblings of the same role per FALLBACK_ORDER. Eligibility (e.g.,
    API providers without credentials) is the caller's responsibility.
    """
```

Where `FALLBACK_ORDER` is a hard-coded module-level dict, e.g.:

```python
FALLBACK_ORDER: dict[tuple[PipelineStage, str], list[str]] = {
    (PipelineStage.INPAINT, "primary"): ["aot", "lama", "stability"],
    (PipelineStage.DETECT,  "primary"): ["rtdetr-comic", "google-vision"],
    (PipelineStage.OCR,     "primary"): ["manga-ocr", "paddle-ocr-vl"],
    (PipelineStage.TRANSLATE, "primary"): ["deepl", "google-translate"],
    # Single-occupant roles intentionally omitted; the active provider is the only candidate.
}
```

Eligibility filters (kept simple). `iter_role_chain` yields the FALLBACK_ORDER list in order, but `preload_with_fallback` skips ineligible entries:

- DeepL: skip if no `api_key`.
- Google Translate / Google Vision: skip if no `api_key`.
- Stability: skip — `inpaint()` is `NotImplementedError` (this provider is a stub today). It still appears in `FALLBACK_ORDER` so the moment it gains a real implementation, removing the skip rule is a one-line change.

A new orchestrator on the registry handles preload + swap:

```python
async def preload_with_fallback(self, stage: PipelineStage, role: str) -> BaseProvider | None:
    """Try the (stage, role) chain in order. Set _active to the first one
    that loads successfully. Emit model_loaded for that one and
    model_load_error for any that failed in front of it. Return the
    loaded provider, or None if every candidate failed."""
```

`main.py`'s lifespan replaces the existing `for stage in config.preload_stages` loop with a single `preload_all_stages()` call that walks every (stage, role) we care about:

```python
await registry.preload_with_fallback(PipelineStage.DETECT, "primary")
await registry.preload_with_fallback(PipelineStage.DETECT, "segmenter")
await registry.preload_with_fallback(PipelineStage.DETECT, "font_detector")
await registry.preload_with_fallback(PipelineStage.OCR, "primary")
await registry.preload_with_fallback(PipelineStage.TRANSLATE, "primary")
await registry.preload_with_fallback(PipelineStage.INPAINT, "primary")
await registry.preload_with_fallback(PipelineStage.RENDER, "primary")
```

These run **sequentially** (not in parallel). With CTD's CoreML compile (~2.5 s, one-time) and LaMa's MPS warmup (~5 s), parallel loading risks transient memory pressure on the 8 GB AMD card. Sequential keeps it predictable; total startup cost is bounded by the sum, ~12–15 s on a cold start.

`config.preload_stages` is dropped from `ServerConfig` and silently ignored if present in an existing TOML (no migration needed; it's a list, default empty).

**Auxiliary handling.** `_load_if_needed` in `scheduler.py` becomes a safety net for hot-swap config changes; in normal flow, the eager preload has already loaded everything.

**Lazy-load codepath stays.** `get_or_load` is unchanged — it remains the path used after a runtime config change (e.g., user switches active OCR provider). Eager preload simply guarantees first-page latency doesn't pay it.

### Workstream C — Quiet CoreML log noise

CoreML EP emits three kinds of stderr noise during partition planning:

1. `[W:onnxruntime: helper.cc:78 IsInputSupported] CoreML does not support shapes with dimension values of 0. Input: …` — one line per affected slice op. Repetitive and not actionable.
2. `[W:onnxruntime: coreml_execution_provider.cc:113 GetCapability] CoreMLExecutionProvider::GetCapability, number of partitions supported by CoreML: N number of nodes in the graph: M` — useful for debugging once, noisy in a normal log.
3. `[E:onnxruntime: sequential_executor.cc:572 ExecuteKernel] Non-zero status code …` — actual inference failure, surfaces as a Python exception too. **Keep.**

**Approach.** Set ORT's default logger severity to ERROR (3) globally in `device.py` initialization, plus per-session `SessionOptions.log_severity_level = 3` for sessions that include CoreML. This kills (1) and (2). Class (3) still flows because it's emitted at ERROR severity. Any verbose mode (`--verbose` / `LOG_LEVEL=debug`) restores the warnings.

```python
# in device.py, called once at module init or from main.py before model load
def quiet_ort_logging(severity: int = 3) -> None:
    import onnxruntime as ort
    ort.set_default_logger_severity(severity)

# in ctd_segmenter.py load()
sess_opts = ort.SessionOptions()
sess_opts.log_severity_level = 3
self._session = ort.InferenceSession(
    str(model_path),
    sess_options=sess_opts,
    providers=providers,
    provider_options=self._provider_options,
)
```

The Apple `NSLog` `Context leak detected, CoreAnalytics returned false` line is left alone, with a comment in `device.py` explaining why (would require `os.dup2` redirection on fd 2).

## Data flow

No API contract changes. No new endpoints. No new SSE event types — `model_loading` / `model_loaded` / `model_load_error` (already handled in `WorkspaceView.tsx:104-117` and `EventStream.swift:122-132`) cover everything we need.

## File map

### Server (`neko-server/`)

| File | Change |
|---|---|
| `neko/runtime/device.py` | Add `want_coreml` to `onnx_providers()`. Add `coreml_options(model_label)`. Add `quiet_ort_logging()`. Drop the global Intel-Mac CoreML disable comment block. |
| `neko/runtime/registry.py` | Add `FALLBACK_ORDER` table, `iter_role_chain()`, `preload_with_fallback()`. |
| `neko/providers/detection/ctd_segmenter.py` | Accept `provider_options`. Pass `SessionOptions(log_severity_level=3)` and `provider_options` to `ort.InferenceSession`. |
| `neko/main.py` | Use `onnx_providers(want_coreml=True)` + `coreml_options("ctd")` for CTD only. Replace the `preload_stages` loop with sequential `preload_with_fallback()` calls. Call `quiet_ort_logging()` once. |
| `neko/runtime/config.py` | Remove `preload_stages` field; tolerate it in legacy TOML by ignoring. |

### Tests (`neko-server/tests/`)

| File | Change |
|---|---|
| `tests/test_runtime/test_device.py` (new) | Cover `onnx_providers(want_coreml=True/False)` returns the expected list given mocked `ort.get_available_providers()`. Cover `coreml_options()` returns the expected list shape with the cache dir resolved. |
| `tests/test_runtime/test_registry.py` | Add tests for `iter_role_chain` ordering, `preload_with_fallback` (active loads OK), (active fails → fallback loads → `_active` swapped), (all fail → both `model_load_error` events emitted, returns None), and (Stability is skipped because of stub). Use fakes for providers, no real ORT. |
| `tests/test_providers/test_ctd_segmenter.py` | One additional case: provider_options is forwarded to the (mocked) `InferenceSession` constructor. |

### Client

No changes. Frontend toast and Swift error display already handle `model_load_error`.

## Error handling and observability

- Every failed load attempt emits `model_load_error` with `{stage, provider, error}`. The frontend toasts each one; users see "Model load failed: AOTProvider — FileNotFoundError: detector.onnx".
- Successful fallback also emits `model_loaded` for the provider that *won* the chain, so the UI's "loading" state clears correctly.
- Server logs at INFO each preload attempt and the final winner per (stage, role). At WARNING when fallback is taken. At ERROR only when every candidate in a chain fails.
- `perf.stage` JSONL rows are unchanged — still capture per-phase timings exactly as today.

## Performance expectations

Per page on the 2019 MBP, after this work lands:

| Stage | Today | After |
|---|---|---|
| detect total (rtdetr + ctd + font, after sema serialization) | ~41 s | **~12–15 s** (CTD: 4 s on GPU; font: 5 s; rtdetr: 1.5 s; running concurrently capped by GPU semaphore) |
| ocr | ~4 s | unchanged |
| inpaint | ~9.5 s | unchanged |
| translate | ~0.5 s | unchanged |
| **per-page wall** | **~55 s** | **~26–30 s** |

Plus: first page after server start no longer pays 5–35 s of lazy model loading.

Server cold-start time grows by ~12–15 s for the eager preload. Subsequent restarts skip the CoreML compile thanks to the persistent `mlmodelc` cache, dropping ctd's load to ~300 ms.

## Risks and open questions

- **`ModelCacheDirectory` invalidation.** If we update the ctd ONNX file, the cached `.mlmodelc` may become stale. Per-model-hash subdirectory is overkill; we'll just version the cache dir name (`coreml-cache/ctd-v1`) and bump on model change.
- **CoreML behaviour drift across macOS releases.** Apple's CoreML compiler changes between macOS versions. We've validated on 26.4.1; future major macOS updates may need re-validation. Out of scope here.
- **Eager preload OOM.** CTD on CoreML allocates GPU memory; LaMa on MPS allocates GPU memory. Sequential loading + 8 GB VRAM should fit, but we'll monitor `gpu_peak_alloc_mb` once perf telemetry tracks it on Metal too (it's CUDA-only today; future work).
- **Stability provider.** Currently a stub. We're explicitly excluding it from the inpaint fallback chain. If/when it gains a real implementation, add it back to `FALLBACK_ORDER`.
- **PaddleOCR-VL bundle.** Loading requires both the LM GGUF and the mmproj sidecar. If only one is present, the load will fail and we fall back to manga-ocr. Acceptable.

## Migration

None for users. Internal rollout:

1. Land Workstream A (CTD CoreML) — small, isolated, immediate per-page win on the target hardware.
2. Land Workstream C (log quieting) — trivial.
3. Land Workstream B (eager + fallback) — largest surface, most test work.

A→B→C or A→C→B both work; B last lets us keep the lazy path as a safety net while validating the new flow in the wild.
