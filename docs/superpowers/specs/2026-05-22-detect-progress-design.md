# Live progress for the detect stage

**Status:** design
**Date:** 2026-05-22
**Scope:** Live progress reporting for the DETECT pipeline stage only. End-to-end: server emits `stage_progress` SSE events; the workspace `Run progress` panel renders a single bar plus a one-line status under the detect row.

## Goal

Replace the "completed checkmark only" feedback on the detect row of `PipelineRunningPanel` with a live bar that fills as the three detect models (`rtdetr-comic`, `ctd-segmenter`, `yuzumarker-font`) make progress, plus a status line that names what's currently happening. The SSE event type `stage_progress` is already declared on both sides of the wire (`ServerEvent` union in `neko-web/src/api/types.ts:103,205`; `pipelineStore.ts:19,37,59` has the `stageProgress` slot) but no event is ever published and no handler consumes one. This spec closes that loop for DETECT.

## Non-goals

- Progress for the other four stages (OCR, TRANSLATE, INPAINT, RENDER). The aggregator and event contract are designed to extend to them, but the providers are not instrumented here.
- The chapter-view stage strip (`ChapterView.tsx:190`). It stays driven by the persisted `completedStages` aggregate.
- Per-provider sub-bars in the UI. One bar plus status text only.
- Auto-tuned weights between providers. Static weights with a renormalization step when a provider is absent.
- A general "any provider, any stage" progress framework. The scheduler wiring is keyed on `stage == DETECT` for now.

## Background

The detect stage today (`neko-server/neko/pipeline/scheduler.py:358-461`) runs:

1. **Primary** `rtdetr-comic` (`providers/detection/rtdetr_detector.py`) inside the GPU semaphore — single ONNX forward pass, returns `DetectionResult(regions, mask)`.
2. **Auxiliaries**, outside the semaphore, fanned out in parallel via `asyncio.gather` in `_run_detect_auxiliaries` (`scheduler.py:295-352`):
   - `ctd-segmenter` (`providers/detection/ctd_segmenter.py`) — when `tiled=True`, runs N independent 1024×1024 ONNX passes (typically 1–9 tiles per page) and max-pool fuses them; non-tiled mode is a single pass.
   - `yuzumarker-font` (`providers/detection/font_detector.py`) — per-region inference; one call per detected text region.

The scheduler already accepts `progress: StageProgressCallback | None` on `run_stage` (line 362) and defines `provider_progress(frac, msg)` as a closure that fans the call out to that parameter. Today the only consumer of that signature is the registry's model-loading progress; nothing wires it through to the event bus to publish `stage_progress`.

The event bus (`neko/runtime/event_bus.py`) publishes by channel name, with the SSE router in `api/events.py` re-tagging `event["type"]` from the channel. We can publish on channel `"stage_progress"` and the client receives `{ type: "stage_progress", … }` automatically.

## Design

### Architecture

```
┌──────────────────────────── server ─────────────────────────────┐
│                                                                  │
│  rtdetr.detect(image, progress=cb_a)                             │
│  ctd.segment(image, progress=cb_b)        ──► StageProgressAggregator
│  font.detect_fonts(image, regions, progress=cb_c)                │   weights {a:.33, b:.33, c:.34}
│                                                                  │   throttle ~10 Hz, 100 ms trailing
│                                                                  │              │
│                                                                  │              ▼
│                                                                  │   EventBus.publish(
│                                                                  │     "stage_progress",
│                                                                  │     { stage, page_id, run_id,
│                                                                  │       progress, message })
└──────────────────────────────────────────────────────────────────┘              │ SSE
                                                                                  │
┌──────────────────────────── client ─────────────────────────────┐               │
│                                                                  │               │
│  EventStream.onEvent ──► WorkspaceView SSE handler ──► pipelineStore.setStageProgress(
│                                                                stage, fraction, message, runId)
│                                                                  ▼
│                                                       PipelineRunningPanel
│                                                       └─ detect row: bar 0..100% + status line
└──────────────────────────────────────────────────────────────────┘
```

### Components

**`StageProgressAggregator`** — new pure-Python helper at `neko-server/neko/pipeline/stage_progress.py`. Constructed once per stage invocation by the scheduler. Owns weights, holds latest per-provider fraction, throttles publishing.

```python
class StageProgressAggregator:
    def __init__(
        self,
        stage: PipelineStage,
        page_id: str,
        run_id: str,
        weights: dict[str, float],
        event_bus: EventBus,
    ): ...

    async def __aenter__(self) -> "StageProgressAggregator": ...
    async def __aexit__(self, *exc) -> None: ...  # cancels pending trailing task

    def make_provider_callback(self, provider_name: str) -> Callable[[float, str], None]:
        """Return a closure the provider invokes as cb(frac, msg)."""

    def mark_provider_done(self, provider_name: str) -> None:
        """Set a provider slot to 1.0 and trigger a flush. Used when an aux raised."""
```

Internal state:

```
_fractions:    dict[str, float]      # initialized to 0.0 per weighted+present provider
_weights:      dict[str, float]      # renormalized to sum to 1.0 over present providers
_last_message: str
_last_emit_at: float                 # monotonic seconds
_pending_task: asyncio.Task | None   # trailing debounce
```

**Aggregation:** `stage_frac = sum(self._weights[p] * self._fractions[p] for p in self._weights)`, clamped `[0, 1]`.

**Message rule:**
- Only the `rtdetr-comic` slot has advanced; aux slots are still `0.0` → `"detecting bubbles…"`.
- `rtdetr-comic` slot is `>= 1.0` and at least one aux slot is in `(0, 1)` → `"segmenting & reading fonts…"`.
- All slots `>= 1.0` → terminal publish at `progress=1.0` with the most recent message; no further events from this aggregator.

**Throttle:**
- First event in a quiet window publishes immediately ("head").
- Subsequent events within 100 ms schedule a trailing publish 100 ms after the latest one, replacing any pending task.
- Reaching `progress=1.0` always publishes immediately and cancels any pending task.

**Scheduler wiring** — `neko-server/neko/pipeline/scheduler.py`. Inside `run_stage` (around line 388), when `stage == PipelineStage.DETECT`:

1. Determine which detect providers are present from the registry (primary + auxiliaries).
2. Construct `agg = StageProgressAggregator(DETECT, page_id, run_id, DETECT_WEIGHTS, self._event_bus)` under `async with`.
3. Build callbacks: `cb_primary = agg.make_provider_callback("rtdetr-comic")`.
4. Pass `cb_primary` into `self._dispatch(stage, session)` — this requires `_dispatch` to thread a `progress=` kwarg into `provider.detect(...)`. For non-DETECT stages `_dispatch` passes `progress=None`.
5. In `_run_detect_auxiliaries`, build `cb_seg = agg.make_provider_callback("ctd-segmenter")` and `cb_font = agg.make_provider_callback("yuzumarker-font")`. The methods `_run_auxiliary_segment` and `_run_auxiliary_font` thread these into the provider calls.
6. In the `asyncio.gather(..., return_exceptions=True)` result loop (`scheduler.py:328`), when an aux returns an `Exception`, call `agg.mark_provider_done(provider_name)` so the bar still reaches 1.0.

For non-DETECT stages, this commit is a no-op: no aggregator is constructed.

**Provider instrumentation** — each gains one optional kwarg.

`rtdetr_detector.RTDETRDetector.detect(image_bytes, *, progress=None)`:
- Call `progress(0.05, "decode")` after PIL decode and resize-pad.
- Call `progress(0.40, "forward")` after the ONNX forward pass completes (before post-processing).
- Call `progress(1.0, "postprocess")` after region extraction and class mapping.
- Three events per detect run. No throttling needed at this layer.

`ctd_segmenter.CTDSegmenter.segment(image_bytes, *, progress=None)`:
- Tiled path: inside `_tiled_inference`, after each tile's ONNX inference completes, call `progress((i + 1) / N, "tile {i+1}/{N}")`.
- Non-tiled path: `progress(0.5, "forward")` after the single forward pass, `progress(1.0, "fused")` after fuse.
- Up to ~9 events for a typical page.

`font_detector.FontDetector.detect_fonts(image_bytes, regions, *, progress=None)`:
- `progress(0.30, "preprocess")` after the batch tensor + crop widths are built.
- `progress(0.90, "inference")` after the batched ONNX `session.run` returns.
- `progress(1.0, "postprocess")` after per-row decode completes.
- Three events per call. The earlier "every K=8 regions" idea doesn't apply because the implementation batches all regions into one ONNX call rather than iterating per region — emitting from the per-row postprocess loop would be sub-millisecond noise.

All three honor `progress=None` as a no-op for back-compat.

**API layer** — `neko-server/neko/api/pipeline.py`. The helper `_run_stage` and `run_all` already inject `event_bus` via `Depends(get_event_bus)`. The aggregator is built inside `scheduler.run_stage` using `self._event_bus` (the scheduler already holds the bus reference from its constructor at `scheduler.py:97`). No new wiring through the API surface.

### Client

**`pipelineStore`** — `neko-web/src/stores/pipelineStore.ts`. Replace:

```ts
stageProgress: number | null;
setStageProgress: (v: number | null) => void;
```

with:

```ts
type StageProgress = {
  stage: PipelineStage;
  fraction: number;   // 0..1
  message: string;
};

stageProgress: StageProgress | null;

setStageProgress: (p: StageProgress) => void;
// startStage and completeStage signatures unchanged.
// completeStage now also clears stageProgress when the cleared stage matches.
```

**WorkspaceView SSE handler** — `views/WorkspaceView.tsx:162-176`. Add the branch:

```ts
if (event.type === "stage_progress"
    && "pageId" in event
    && event.pageId === pageId) {
  const s = usePipelineStore.getState();
  // Drop events when no stage is running (e.g. just cancelled) or when
  // a different stage is now active — both signal the event is stale.
  if (s.runningStage !== event.stage) return;
  s.setStageProgress({
    stage: event.stage as PipelineStage,
    fraction: event.progress,
    message: event.message,
  });
}
```

The existing `stage_completed` branch already calls `completeStage`, which is updated to clear `stageProgress` if the cleared stage matches.

**`PipelineRunningPanel`** — `components/workspace/PipelineRunningPanel.tsx`. The panel reads `stageProgress` (either via prop from `WorkspaceView` or directly from the store). For each of the 5 stage rows:

- If `stageProgress?.stage === row.stage`: render a thin 80×4 px progress bar right-aligned in the row, width `100% * stageProgress.fraction`. Render `stageProgress.message` as a one-line italic ink-3 sub-text under the row label, truncated with ellipsis.
- Otherwise: render the row exactly as today (idle, checkmark, or dash).

The bar uses the same ink-1 fill as the rest of the panel for visual consistency.

### Wire format

```json
{
  "type": "stage_progress",
  "stage": "detect",
  "page_id": "p_abc123",
  "run_id": "r_xyz789",
  "progress": 0.42,
  "message": "segmenting & reading fonts…"
}
```

The `type` field is overwritten by the SSE router from the channel name `"stage_progress"`. The aggregator publishes the rest as a plain dict on the event bus — there is no typed `StageProgressEvent` model server-side today, and this spec does not add one. Validation is at the aggregator boundary only.

Update `neko-web/src/api/types.ts:205` to add `runId: string` and `message: string` to the `stage_progress` variant of `ServerEvent` (the `message` field is already there; `runId` is the only new addition for forward-compat).

### Data flow

```
client                                       server
  │ POST /api/pages/{id}/detect               │
  │ ────────────────────────────────────────► │
  │                                           │ run_stage → async with StageProgressAggregator(DETECT, page_id, run_id):
  │                                           │   _dispatch(DETECT, session) with progress=cb_primary
  │ SSE: stage_progress {0.02, "detecting…"}  │     rtdetr: progress(0.05) → publish head
  │ ◄──────────────────────────────────────── │
  │ SSE: stage_progress {0.13, "detecting…"}  │     rtdetr: progress(0.40)
  │ ◄──────────────────────────────────────── │
  │ SSE: stage_progress {0.33, "seg & font…"} │     rtdetr: progress(1.0) → primary done, fan-out starts
  │ ◄──────────────────────────────────────── │
  │ SSE: stage_progress {0.46, "seg & font…"} │     ctd tile 1/8; font 8/26 → trailing publish 100 ms later
  │ ◄──────────────────────────────────────── │
  │ … coalesced events …                      │
  │ SSE: stage_progress {1.00, "seg & font…"} │     all slots reach 1.0
  │ ◄──────────────────────────────────────── │
  │ SSE: stage_completed {detect, page_id}    │ existing scheduler.py:455 publish
  │ ◄──────────────────────────────────────── │
```

### Error handling

**Primary raises** — existing `except Exception` at `scheduler.py:437` publishes `stage_error` and re-raises. Aggregator's `__aexit__` cancels the trailing task. Client's `stage_error` handler already clears the panel. No change.

**Aux raises** — `_run_detect_auxiliaries` already swallows aux exceptions in the gather loop. The scheduler calls `agg.mark_provider_done(provider_name)` for the failed aux so the bar reaches 1.0 honestly. The stage still completes successfully (the failure is logged, not fatal).

**Cancellation** — `asyncio.CancelledError` propagates through the provider call into the scheduler. The `async with` block's `__aexit__` cancels any pending trailing publish. The existing `scheduler.py:428` publishes `run_cancelled` on the cancellation path. Client's existing handler clears `stageProgress`. No new code.

**Stale events** — every `stage_progress` carries `run_id` for forward-compat / server-side debugging. Today the client doesn't track its own run_id (no API surface for it), so it drops events when `pipelineStore.runningStage !== event.stage`. That catches the realistic race (user cancels and the SSE event was already in flight) without threading run_id through the API. A stricter run_id-based filter can be added later if multi-client / multi-tab use cases need it.

**Provider not present** — `DETECT_WEIGHTS` may reference a provider that isn't in the active registry set (e.g., user disabled `yuzumarker-font`). The aggregator inspects the present provider set at construction time and renormalizes weights to sum to 1.0 over only the present subset. A single active provider → weight 1.0.

**Throttle dropping the final value** — if the SSE disconnects right after a coalesced burst, the trailing publish may never reach the wire. The terminal `stage_completed` event still arrives and clears the UI. Worst case the bar reads 0.94 for ~100 ms before completion — acceptable.

### Constants

```python
# neko-server/neko/pipeline/stage_progress.py
DETECT_WEIGHTS: dict[str, float] = {
    "rtdetr-comic": 0.33,
    "ctd-segmenter": 0.33,
    "yuzumarker-font": 0.34,
}

THROTTLE_INTERVAL_S: float = 0.1   # 100 ms
```

## Testing

**Server unit tests** — new file `neko-server/tests/test_pipeline/test_stage_progress.py`:

1. Weighted aggregation: `{a:0.5, b:0.5}` → `cb_a(0.4); cb_b(0.8)` → published `progress=0.6`. Drive both to 1.0 → published `progress=1.0`.
2. Weight renormalization: `{a:0.33, b:0.33, c:0.34}` constructed with only `a` and `b` present → drive both to 1.0 → published `progress=1.0`.
3. Throttling: 50 calls in tight succession with patched `time.monotonic` → at most 2 events published (head + one trailing); advance time past 100 ms, drive once more → one more event.
4. Terminal flush: driving all slots to 1.0 publishes immediately, no debounce wait.
5. `mark_provider_done`: slot jumps to 1.0 and flushes.
6. Context-manager cleanup: pending trailing task is cancelled on exit; no further publishes.
7. Message progression: rtdetr-only active → `"detecting bubbles…"`; rtdetr done + aux in flight → `"segmenting & reading fonts…"`.

**Provider instrumentation tests** — extend existing tests under `neko-server/tests/test_providers/`:

8. `test_rtdetr_detector.py`: pass `MagicMock`; assert called `(0.05, …), (0.40, …), (1.0, …)` in order.
9. `test_ctd_segmenter.py` tiled path: 4-tile image → 4 monotone-increasing calls ending at 1.0.
10. `test_font_detector.py`: stub session + preprocess; assert three checkpoint calls `(0.30, "preprocess"), (0.90, "inference"), (1.0, "postprocess")`.
11. All three pass cleanly with `progress=None` (back-compat).

**Scheduler integration test** — extend `tests/test_pipeline/test_scheduler.py`:

12. End-to-end: stub providers emit a few `progress` values; subscribe to event bus; run `run_stage(DETECT)`; assert ≥ 2 `stage_progress` events with monotone-nondecreasing progress and a terminal `stage_completed`.
13. Aux failure: stub `yuzumarker-font` raises; assert bar reaches 1.0 (via `mark_provider_done`) and `stage_completed` fires.

**Client tests**:

14. `pipelineStore` unit: `setStageProgress({...})` updates the slot; `completeStage("detect")` clears it when stage matches.
15. `WorkspaceView` SSE branch: feed a `stage_progress` event through the EventStream mock when `runningStage === "detect"`; assert store updates. Feed another with `runningStage === null` (post-cancel); assert the store does not update.
16. `PipelineRunningPanel` RTL test: render with `stageProgress = { stage: "detect", fraction: 0.5, message: "…" }`; assert a bar ~50% wide and the message text appear on the detect row only; other rows render idle.

**Manual verification** (verify skill):

- Upload `raws/jujutsu-kaisen-chapter-267/001.jpg` in the workspace.
- Click detect.
- Observe the bar in the Run progress panel filling smoothly; status text transitions from `"detecting bubbles…"` to `"segmenting & reading fonts…"`.
- Cancel mid-stage; confirm the bar disappears within 100 ms.

## File map

**Server (neko-server/)**

- `neko/pipeline/stage_progress.py` — new: `StageProgressAggregator`, `DETECT_WEIGHTS`, throttle constant.
- `neko/pipeline/scheduler.py` — wire aggregator into `run_stage` for DETECT; thread provider callbacks into `_dispatch` and `_run_detect_auxiliaries`; call `mark_provider_done` on aux exception.
- `neko/providers/detection/rtdetr_detector.py` — add `progress=None` kwarg to `detect`; emit 3 checkpoints.
- `neko/providers/detection/ctd_segmenter.py` — add `progress=None` kwarg to `segment`; emit per-tile in tiled path, two checkpoints in single-pass path.
- `neko/providers/detection/font_detector.py` — add `progress=None` kwarg to `detect_fonts`; emit every K regions.
- `tests/test_pipeline/test_stage_progress.py` — new.
- `tests/test_pipeline/test_scheduler.py` — extend.
- `tests/test_providers/test_rtdetr_detector.py`, `test_ctd_segmenter.py`, `test_font_detector.py` — extend with progress assertions.

**Client (neko-web/)**

- `src/api/types.ts` — add `runId: string` to `stage_progress` variant of `ServerEvent`.
- `src/stores/pipelineStore.ts` — switch `stageProgress` to the richer object shape; add `runId` slot; update `setStageProgress`, `startStage`, `completeStage` signatures.
- `src/views/WorkspaceView.tsx` — add `stage_progress` branch in SSE handler with `runId` staleness check; update `startStage` call sites to pass a `runId`.
- `src/components/workspace/PipelineRunningPanel.tsx` — render bar + message on the row matching `stageProgress.stage`.
- `src/api/__tests__/eventStream.test.ts` and new store/panel tests — see Testing section.
