# ML Performance Logging — Design

## Goal

Add structured performance logging to the neko-server pipeline so the upcoming parallel-scheduler work has a concrete cost map to optimize against. After a single `run_all` invocation, the operator should be able to answer:

1. Where each stage's wall-clock time went (preprocess vs. model inference vs. postprocess).
2. How long each stage waited on a resource semaphore vs. actually working (contention signal).
3. Peak GPU memory per inference (headroom signal for multi-page concurrency).
4. A Gantt-style replay of every event in a pipeline run, loaded from disk.

Logging only. No scheduler or provider behavior change.

## Non-goals

- Changes to the scheduler's concurrency model. Designing the parallel scheduler is a separate effort that consumes this logging.
- Per-region / per-window inner-loop timing (per-bubble OCR, per-window LaMa). Deferred — re-open if a stage turns out to be inner-loop-bound.
- Surfacing perf data in the web UI. Operator reads the terminal or the JSONL file.
- Replacing the existing `stage.complete` / `page.complete` events. The new `perf.*` events are additive.
- Histograms / aggregate summaries. The JSONL feeds external tooling (pandas, Perfetto).
- Log rotation by size. Rotate by UTC date only; a huge daily file is itself a signal.

## Parallelism axes the operator wants to unlock

The instrumentation has to give signal for all three. This frames which fields matter.

| Axis | Primary signal |
|---|---|
| Multi-page concurrency | `sema_wait_ms`, `gpu.peak_alloc_mb`, `stage_total_ms` across overlapping pages with the same `run_id` group |
| Cross-stage overlap on one page | start/end timestamps per `perf.stage` event, all under one `run_id` |
| Whole-pipeline throughput | `phases.{preprocess,inference,postprocess}_ms` to identify the dominant cost |

## Architecture

```
        provider method (.detect / .recognize / .inpaint / ...)
                │
                │  async with phase("preprocess"):  ...
                │  async with phase("inference"), gpu_peak():  ...
                │  async with phase("postprocess"):  ...
                │
                ▼
        PhaseRecorder (lives in a contextvars.ContextVar)
                │
                ▼
        scheduler reads recorder after dispatch, merges
        with scheduler-measured sema_wait/sema_hold/persist
                │
                ▼
        log.info("perf.stage", extra={...})
                │
                ├─► NekoRichHandler  → one row on the terminal
                └─► JsonlPerfHandler → one line in ~/.neko/perf-YYYYMMDD.jsonl
```

The provider doesn't know about Rich, JSONL, or the scheduler's existence — it just opens phase blocks. The scheduler doesn't know what's inside the provider's phases — it just reads the populated recorder and emits one event. Two clean boundaries.

## File map

### Server (added)

- `neko-server/neko/runtime/perf.py` — `PhaseRecorder`, `phase()` async context manager, `gpu_peak()` async context manager, `JsonlPerfHandler` logging handler, `new_run_id()` helper. The whole module is self-contained and importable without side effects.
- `neko-server/tests/test_runtime/test_perf.py` — unit tests for the perf module (see Testing).

### Server (modified)

- `neko-server/neko/pipeline/scheduler.py` — wrap primary dispatch and auxiliary fan-out with `PhaseRecorder` setup; time `sema_wait_ms` / `sema_hold_ms` / `aux_fan_out_ms` / `persist_ms`; thread a `run_id` through `run_stage` and `run_all`; emit one `perf.stage` event per provider call and one `perf.run` event per `run_all`.
- `neko-server/neko/console.py` — two changes: (1) add `_render_event` branches for `perf.stage` and `perf.run`, add icons, format the phases / wait / gpu columns described under Visual design; (2) extend `install_logging` to attach a `JsonlPerfHandler` (directory: `~/.neko/`) to the root logger alongside the Rich handler. The JSONL handler is installed unconditionally — perf capture is always on. `cli.py` is not touched; its existing `install_logging(verbose=...)` call picks up the new handler automatically.
- `neko-server/neko/providers/detection/rtdetr_detector.py` — wrap preprocess / inference / postprocess blocks in `phase(...)`; wrap inference in `gpu_peak()`.
- `neko-server/neko/providers/detection/ctd_segmenter.py` — same shape.
- `neko-server/neko/providers/detection/font_detector.py` — same shape (CPU-only, no `gpu_peak`).
- `neko-server/neko/providers/ocr/paddle_ocr_vl.py` — wrap preprocess (image crop / base64 encode), inference (HTTP round-trip), postprocess (NFKC + logprob mean) per region; aggregated across the region loop.
- `neko-server/neko/providers/ocr/manga_ocr.py` — same shape, with `gpu_peak()` around the model.generate call.
- `neko-server/neko/providers/inpainting/lama.py` — wrap mask-build (preprocess), LaMa forward (inference, `gpu_peak`), mask compositing (postprocess); record `lama_windows` count in extras.
- `neko-server/neko/providers/inpainting/aot.py` — same shape with `gpu_peak()`.
- `neko-server/neko/providers/inpainting/stability.py` — preprocess / network (inference) / postprocess; resource type is NETWORK.
- `neko-server/neko/providers/translation/deepl.py` — preprocess (chunking), inference (HTTP POST loop, aggregated `http_ms` extra), postprocess (re-zip into TranslatedText).
- `neko-server/neko/providers/translation/google_translate.py` — same shape.
- `neko-server/neko/providers/detection/google_vision.py` — same shape (NETWORK).
- `neko-server/neko/providers/rendering/neko_renderer.py` — preprocess (font resolution + image decode), inference (the draw loop), postprocess (PNG encode).

About 3–6 lines added per provider; existing logic unchanged.

### Web

No changes.

## perf module API

`neko-server/neko/runtime/perf.py` exports:

```python
def new_run_id() -> str: ...

@asynccontextmanager
async def phase(name: str) -> AsyncIterator[None]: ...

@asynccontextmanager
async def gpu_peak() -> AsyncIterator[None]: ...

class PhaseRecorder:
    phases: dict[str, float]           # name -> milliseconds
    gpu_peak_alloc_mb: float | None
    gpu_peak_reserved_mb: float | None
    extras: dict[str, Any]             # provider-set extras (http_ms, lama_windows, ...)

    def record_extra(self, key: str, value: Any) -> None: ...

def set_recorder(recorder: PhaseRecorder | None) -> Token: ...
def reset_recorder(token: Token) -> None: ...
def current_recorder() -> PhaseRecorder | None: ...

class JsonlPerfHandler(logging.Handler):
    def __init__(self, directory: pathlib.Path) -> None: ...
    # emits records whose event_type starts with "perf." into
    # <directory>/perf-YYYYMMDD.jsonl (UTC date in the filename).
```

`phase("name")` and `gpu_peak()` resolve the active `PhaseRecorder` from a `contextvars.ContextVar` exposed via `current_recorder()`. If no recorder is set (provider called outside a scheduler context — e.g., from a unit test) both become no-ops. This keeps existing tests green without modification.

`set_recorder` / `reset_recorder` are the contextvar `set` / `reset` pair. The scheduler is the only caller. Repeat `phase("preprocess")` calls inside the same recorder accumulate into the same key (so per-region loops sum naturally).

`gpu_peak()` is a no-op when `torch.cuda.is_available()` is False. When available, it calls `torch.cuda.reset_peak_memory_stats()` on entry and `torch.cuda.max_memory_allocated()` / `max_memory_reserved()` on exit, taking the max with any prior value already on the recorder so a provider that uses `gpu_peak()` multiple times records the overall peak.

## Scheduler integration

`PipelineScheduler.run_stage` is restructured (logic preserved):

```python
async def run_stage(self, page_id, stage, progress=None):
    run_id = self._current_run_id or new_run_id()
    recorder = PhaseRecorder()
    token = set_recorder(recorder)
    stage_start = time.perf_counter()
    try:
        ... # existing dependency check, provider load
        wait_start = time.perf_counter()
        async with semaphore:
            sema_wait_ms = (time.perf_counter() - wait_start) * 1000
            hold_start = time.perf_counter()
            result = await self._dispatch(stage, session)
            sema_hold_ms = (time.perf_counter() - hold_start) * 1000

        aux_fan_out_ms = 0.0
        if stage == PipelineStage.DETECT:
            aux_start = time.perf_counter()
            result = await self._run_detect_auxiliaries(...)
            aux_fan_out_ms = (time.perf_counter() - aux_start) * 1000

        persist_start = time.perf_counter()
        await self._sessions.persist_stage(...)
        persist_ms = (time.perf_counter() - persist_start) * 1000

        stage_total_ms = (time.perf_counter() - stage_start) * 1000
        log.info("perf.stage", extra={
            "event_type": "perf.stage",
            "run_id": run_id,
            "page_id": page_id,
            "stage": stage.value,
            "provider": provider.name,
            "role": "primary",
            "sema_wait_ms": sema_wait_ms,
            "sema_hold_ms": sema_hold_ms,
            "aux_fan_out_ms": aux_fan_out_ms,
            "persist_ms": persist_ms,
            "stage_total_ms": stage_total_ms,
            "phases": recorder.phases,
            "gpu": {"peak_alloc_mb": recorder.gpu_peak_alloc_mb,
                    "peak_reserved_mb": recorder.gpu_peak_reserved_mb},
            "extras": recorder.extras,
        })
    finally:
        reset_recorder(token)
```

`stage_total_ms` is the wall-clock from entering `run_stage` to after the `perf.stage` event is built. It will always be ≥ `sema_wait_ms + sema_hold_ms + aux_fan_out_ms + persist_ms`; the small remainder is provider lookup + recorder bookkeeping. Auxiliary `perf.stage` events report `aux_fan_out_ms=0.0` and `persist_ms=0.0` — those phases don't apply (auxiliaries are merged into the primary's `DetectionResult` before persist runs).

`run_all` generates one `run_id` at the top of the call and stores it on `self._current_run_id` for the duration of the call so each child `run_stage` reuses it instead of generating its own. After the stage loop, `run_all` emits one `perf.run` event with start_ts / end_ts / page_id / total_ms / stages list, then clears `_current_run_id`.

Each detect-stage auxiliary (CTD segmenter, font detector) gets its own recorder + its own `perf.stage` event with `role="segmenter"` or `role="font_detector"`. The recorder is created inside `_run_auxiliary_segment` / `_run_auxiliary_font`, each acquires its own semaphore (its own `sema_wait_ms` / `sema_hold_ms`), and the event is emitted after the provider call returns.

## Event schema

### `perf.stage`

```json
{
  "ts": 1731612421.402,
  "event_type": "perf.stage",
  "run_id": "r_8fab2c1e",
  "page_id": "page_a83fbc12-...",
  "stage": "detect",
  "provider": "rtdetr-comic",
  "role": "primary",
  "sema_wait_ms": 4.1,
  "sema_hold_ms": 142.3,
  "aux_fan_out_ms": 61.0,
  "persist_ms": 3.7,
  "stage_total_ms": 211.0,
  "phases": {
    "preprocess_ms": 18.2,
    "inference_ms": 98.4,
    "postprocess_ms": 25.6
  },
  "gpu": {
    "peak_alloc_mb": 1820.0,
    "peak_reserved_mb": 2148.0
  },
  "extras": {}
}
```

Field-level invariants:

- `ts` is `time.time()` at event emission, seconds since epoch, float.
- `run_id` groups events from one `run_stage` or `run_all` invocation. UUID4 hex prefix, eight chars, prefixed `r_`.
- `role` is `primary`, `segmenter`, or `font_detector` — matches the existing `provider.role` attribute.
- All `_ms` fields are floats, milliseconds.
- `gpu.peak_alloc_mb` and `gpu.peak_reserved_mb` are floats in MiB, or null on CPU-only providers / when CUDA isn't available.
- `extras` is provider-defined; documented per provider below.

### `perf.run`

```json
{
  "ts": 1731612421.402,
  "event_type": "perf.run",
  "run_id": "r_8fab2c1e",
  "page_id": "page_a83fbc12-...",
  "start_ts": 1731612420.180,
  "end_ts": 1731612421.402,
  "total_ms": 1222.4,
  "stages": ["detect", "ocr", "translate", "inpaint", "render"]
}
```

Emitted by `run_all` after the stage loop. `stages` is the list of stages actually executed (skipped stages — already cached — are not in the list).

### Provider `extras` keys

| Provider | extras key | meaning |
|---|---|---|
| `paddleocr-vl` | `http_ms` | sum of HTTP round-trip times across regions |
| `paddleocr-vl` | `regions_processed` | count of regions that were actually inferred (skipped low-confidence / wrong-type regions excluded) |
| `manga-ocr` | `regions_processed` | same |
| `lama` | `lama_windows` | count of crop windows passed to `_forward_crop` |
| `aot` | `downscale_ratio` | actual scale factor applied (1.0 if no downscale) |
| `deepl` | `http_ms` | sum of POST round-trip times across batches |
| `deepl` | `batches` | count of batches sent |
| `google-translate` | `http_ms` | same |

The list is informative — `extras` is open-ended; providers add keys without needing schema changes.

## Visual design (Rich console)

One new event icon, distinct from `stage.complete`'s `▶`:

```
⏱  perf.stage    ⌛  perf.run
```

Default `perf.stage` row:

```
⏱  DETECT       page_a83f             211 ms    pre 18 · inf 98 · post 26  wait 4   gpu 1.8/2.1 GB
⏱  OCR          page_a83f            3.1 s     pre 41 · inf 2980 · post 79  wait 12  gpu 5.2/6.1 GB
⏱  TRANSLATE    page_a83f             412 ms    pre 2 · inf 408 · post 2    wait 0
⏱  INPAINT      page_a83f            2.0 s     pre 240 · inf 1620 · post 140  wait 9  gpu 6.0/6.4 GB
⏱  RENDER       page_a83f             180 ms    pre 4 · inf 168 · post 8
```

Column rules:

- The first four columns reuse the existing `_compose_columns` shape: `icon · type · subject · duration`.
- After the existing duration column we append free text formatted as:
  - `pre <ms> · inf <ms> · post <ms>` — phases. Missing phases are omitted (e.g., a translator with no postprocess block prints `pre 2 · inf 408`).
  - `wait <ms>` — only printed when `sema_wait_ms >= 1.0`. Sub-millisecond waits aren't interesting and would clutter every line.
  - `gpu <alloc>/<reserved> GB` — only printed when `gpu.peak_alloc_mb` is non-null. Formatted in GB to one decimal (1820 MB → 1.8). Reserved is shown alongside because it's the actual headroom-eater for multi-page concurrency.
- The whole trailing block renders in dim style — the eye-catching columns stay the same as today.

`perf.run` row:

```
⌛  page_a83f run complete       6.0 s    detect→ocr→translate→inpaint→render
```

One line per pipeline invocation, after the existing `page.complete` line. Skipped stages aren't in the arrow chain.

## JSONL output

`JsonlPerfHandler` writes to `~/.neko/perf-YYYYMMDD.jsonl` (UTC date). Rotation happens lazily on the next emit after the date rolls over: the handler reopens with the new filename. No background timer; no rotation-on-size.

One JSON object per line. `json.dumps` with `ensure_ascii=False` and no indentation. The handler matches records via `getattr(record, "event_type", "").startswith("perf.")` so adding new perf event types in the future doesn't require handler changes.

If the file open fails (disk full, permission denied), the handler logs one warning through the root logger and switches to a no-op state — the rest of the run completes without perf capture rather than crashing.

The JSONL is unconditional: no `--no-perf` flag. The cost is negligible (one fsync-free append per stage) and the value is high (post-mortem is always available).

## Provider phase taxonomy

Documenting which code goes inside which phase, per provider, so there's a clear contract.

### `rtdetr-comic`

- `preprocess`: `_preprocess(pil_img)` — open image, resize, normalize, transpose, expand dims.
- `inference`: `self._session.run(...)` — single ONNX call.
- `postprocess`: `_postprocess(boxes, scores, labels, ...)` — filtering by confidence, building `TextRegion` list.

### `ctd-segmenter`

- `preprocess`: `_preprocess(pil_img)` — resize, pad, normalize.
- `inference`: `self._session.run(["seg"], ...)`.
- `postprocess`: `_postprocess(...)` — crop padding, resize to original, binary threshold, morphological dilation.

### `yuzumarker-font`

- `preprocess`: `_preprocess(pil_img, regions)` — per-region crop + resize + batch stack.
- `inference`: `self._session.run(...)`.
- `postprocess`: per-row `_decode_regression` loop.

### `paddleocr-vl`

The per-region loop is itself a sequence of pre/inf/post; we aggregate across regions, not per region. Inside the loop body:

- `preprocess`: image crop + PNG encode + base64 (aggregated time across all regions).
- `inference`: HTTP POST to `llama-server` (aggregated; same time also written to `extras.http_ms`).
- `postprocess`: NFKC + logprob mean (aggregated).

`extras.regions_processed` records how many regions actually ran (skipped non-bubble / non-caption regions excluded).

### `manga-ocr`

Same per-region aggregation:

- `preprocess`: crop.
- `inference`: `self._processor(...)` + `self._model.generate(...)` (inside `asyncio.to_thread`). `gpu_peak()` wraps this.
- `postprocess`: `tokenizer.batch_decode` + space-collapse.

### `lama`

- `preprocess`: mask construction (the three-stage dilation pipeline lines 314-388 in `lama.py`).
- `inference`: the LaMa forward pass loop in `_run_lama` / `_forward_crop`. `gpu_peak()` wraps this.
- `postprocess`: flat-fill fast path + final PNG encode.

`extras.lama_windows` records the number of windows passed to `_forward_crop`. Important for multi-page tuning: each window is a separate GPU call.

### `aot`

- `preprocess`: mask build + downscale + pad-to-mod.
- `inference`: `self._model(img_masked, mask_t)`. `gpu_peak()` wraps this.
- `postprocess`: denormalize + unpad + upscale + composite + PNG encode.

`extras.downscale_ratio` records the scale factor applied (always ≤ 1.0).

### `stability`

- `preprocess`: payload assembly (image to base64, mask to base64).
- `inference`: HTTP POST.
- `postprocess`: decode response, return bytes.

### `deepl`, `google-translate`

- `preprocess`: chunking the input list into batches.
- `inference`: the batched POST loop. `extras.http_ms` totals network time across batches; `extras.batches` counts batches.
- `postprocess`: rezipping translations into `TranslatedText` objects.

### `google-vision`

- `preprocess`: base64 encode the image.
- `inference`: HTTP POST.
- `postprocess`: parse response → `TextRegion` list.

### `neko-renderer`

- `preprocess`: image decode + font path resolution per override.
- `inference`: the per-translation draw loop (calling `fit_text_to_box` + `draw.text`).
- `postprocess`: PNG encode.

## Testing

`neko-server/tests/test_runtime/test_perf.py`:

- `phase()` records elapsed time into the active recorder.
- Multiple sibling `phase("preprocess")` calls accumulate into one key (so per-region loops sum correctly).
- `gpu_peak()` is a no-op when CUDA isn't available (asserts no crash, recorder fields stay None).
- `phase()` outside a `_set_recorder` context is a no-op (asserts no crash; recorder is None).
- Two coroutines with separate recorders don't cross-pollute (asyncio.gather, each opens phase blocks, each recorder has only its own phases).
- `JsonlPerfHandler` writes one valid JSON object per line; rotates filename when the UTC date changes (test patches `datetime.utcnow`).
- `JsonlPerfHandler` filters: a record without `event_type` is dropped; a record with `event_type="stage.complete"` is dropped; only `event_type="perf.*"` is written.
- `JsonlPerfHandler` survives `OSError` on file open by switching to no-op and logging one warning.
- `new_run_id()` returns the `r_` prefix and is unique across calls.

`neko-server/tests/test_pipeline/test_scheduler.py` (additions):

- A fake provider that sleeps inside `phase("inference")` produces a `perf.stage` event whose `phases.inference_ms` is close to the slept duration.
- A scheduler with two concurrent `run_stage` calls on the same GPU semaphore produces non-zero `sema_wait_ms` on the second one.
- `run_all` emits exactly one `perf.run` event with the `run_id` matching each child `perf.stage`.
- The DETECT auxiliaries emit one `perf.stage` each with `role="segmenter"` / `role="font_detector"`.

Provider tests stay green without modification — `phase()` is a no-op when there's no active recorder, and `gpu_peak()` is a no-op when CUDA is unavailable.

## Performance impact

Per phase block: one `time.perf_counter()` pair, one dict update. The cost is in the low microseconds; the test asserts no phase records measurable overhead on a 1 ms sleep.

`JsonlPerfHandler`: one `json.dumps` + `file.write` + line-flush per event. ~5 events per stage + 1 per run; ~30 events for a five-stage page. At ~150 bytes each, ~4.5 KB per page. No fsync.

`gpu_peak()`: one `torch.cuda.reset_peak_memory_stats()` + one read on exit. Negligible.

Total overhead per stage: well under 1 ms. The instrumentation will not skew the very measurements it's trying to capture.

## Open questions

None. All design choices resolved during brainstorming.

## Out of scope (future)

- Per-region OCR timing breakdown (deferred; revisit after seeing dominant cost on real pages).
- Per-window LaMa timing.
- Aggregate summary table on shutdown ("p50/p95 detect = X/Y ms over N pages").
- Surfacing perf data in the web UI.
- Prometheus / OpenTelemetry export.
- A `--no-perf` flag (re-open if file growth or overhead becomes a real concern).
