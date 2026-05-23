# Stage Progress Rollout — Design

**Status:** Design  
**Date:** 2026-05-22  
**Companion to:** `2026-05-22-detect-progress-design.md` (which defined the pattern)

## Goal

Extend the live progress bar shipped for the DETECT stage to the remaining four pipeline stages — OCR, TRANSLATE, INPAINT, RENDER — so each shows a fraction-filled bar and a short status line while running.

## Non-goals

- No per-window LaMa progress (would need a thread-safe callback through `asyncio.to_thread`; not worth the plumbing for a stage that usually finishes in 1–3 s).
- No artificial sub-batching of translate requests for finer-grained progress (default batch sizes cover typical pages in one batch).
- No new client work. The frontend `stage_progress` handler and `PipelineRunningPanel` are already stage-agnostic.
- No new SSE event shape. Same `stage_progress` event the DETECT rollout introduced.

## Architecture

Reuse `StageProgressAggregator` for every stage. DETECT keeps its weighted multi-provider aggregation; the four other stages each have one primary provider, so we instantiate the aggregator with `weights={provider.name: 1.0}`.

The current `StageProgressAggregator._compute_message` is hardcoded to DETECT's primary→aux transition. Lift this into a pluggable strategy: the aggregator accepts a `message_fn: Callable[[dict[str, float]], str]` that takes the current per-provider fractions and returns a status string. DETECT supplies the existing primary→aux logic; the other four stages supply simpler functions (often constant or single-template).

The scheduler's existing DETECT-only aggregator block becomes a per-stage table — every stage gets an aggregator instance, but only the providers that have been instrumented will call into it. Stages with no instrumentation hook still see a 0% bar that jumps to 100% on completion (acceptable for fast stages).

## Per-stage hook strategy

| Stage | Provider(s) | Hook | Message |
|---|---|---|---|
| OCR | manga-ocr, paddleocr-vl | Per region: `progress(n/total, …)` after each region's `recognize` body | `"reading text {n} of {total}"` |
| TRANSLATE | deepl, google-translate | Per batch: `progress(batches_done/total_batches, …)` after each batch returns | `"translating…"` (single message) |
| INPAINT | lama, aot | Phase checkpoints: 0.05 after mask build, 0.50 entering inference, 1.0 done | `"preparing mask…"` → `"filling background…"` → constant tail |
| RENDER | neko-renderer | Per translation: `progress(n/total, …)` after each `draw.text` | `"rendering…"` (single message) |

The aggregator throttles to 10 Hz, so per-region OCR/RENDER loops can call freely without flooding the event bus.

## Data model & API contract

No new types. The existing `stage_progress` SSE event continues to carry:

```
{ stage, page_id, run_id, progress: 0..1, message }
```

`providers/base.py` abstract methods grow a keyword-only `progress: ProgressCallback | None = None` parameter on:
- `OCRProvider.recognize`
- `TranslatorProvider.translate`
- `InpainterProvider.inpaint`
- `RendererProvider.render`

`ProgressCallback` already exists (`Callable[[float, str], None]`).

## Scheduler changes

`scheduler.py` currently builds the aggregator only when `stage == PipelineStage.DETECT`. Generalize:

- Move per-stage weight tables and message-fn factories into `stage_progress.py`.
- `run_stage` always builds an aggregator when `event_bus` is wired (regardless of stage), using the table.
- `_dispatch` drops the DETECT-specific `detect_progress` kwarg in favor of a generic `primary_progress` kwarg, then dispatches to the right provider method.
- DETECT-only auxiliary fan-out (`_run_detect_auxiliaries`) is unchanged.

## Message functions

```
detect_message(fractions) -> "detecting bubbles…" | "segmenting & reading fonts…"   # existing
ocr_message(fractions) -> "reading text {n} of {total}"                              # derived from caller
translate_message(fractions) -> "translating…"                                       # constant
inpaint_message(fractions) -> "preparing mask…" | "filling background…"              # phase transition
render_message(fractions) -> "rendering…"                                            # constant
```

OCR's `{n} of {total}` cannot be derived from the aggregator's fraction alone (the aggregator doesn't know the total). Two options:

1. Provider passes the full message string (e.g. `"reading text 7 of 12"`) to its callback, aggregator's `message_fn` returns whatever provider last said. This keeps the aggregator dumb.
2. Aggregator hardcodes templates per stage.

Pick **option 1**: the aggregator records the most recent `message` argument from any provider callback (already does this via `_last_message`), and stage `message_fn` returns it verbatim when present, falling back to a template. This matches the existing DETECT behavior (where `_compute_message` already ignores the provider's message and computes its own); we just generalize so the strategy can choose to pass the provider message through.

Concretely: refactor so the `message_fn` signature is `Callable[[StageProgressState], str]` where `StageProgressState` carries both the per-provider fractions dict and the last message string. DETECT ignores the message and computes from fractions. OCR/TRANSLATE/INPAINT/RENDER return the last provider message if non-empty, else their template.

## Error handling

Unchanged from DETECT rollout. Aggregator publishes via `event_bus`; provider exceptions surface through the existing `stage_error` path. `mark_provider_done` remains available for the DETECT aux-failure case but is not used by the new single-provider stages (their failure aborts the stage outright, never leaving the bar stuck).

## Testing

Per provider (6 new tests, one per concrete provider):
- Assert the provider calls its `progress` callback at the expected fractions when given a tiny synthetic input.
- Verify nothing breaks when `progress=None` is passed (existing call-site behavior).

Scheduler integration (2 new tests):
- Per-item flow: stub OCR provider that emits `progress(0.5, …)` then `progress(1.0, …)` — assert `stage_progress` events with both fractions land on the bus during `run_stage(OCR)`.
- Phase flow: stub INPAINT provider that emits phase checkpoints — assert message transitions land.

Existing tests for `StageProgressAggregator` itself still pass after the `message_fn` refactor (DETECT message logic preserved).

## File map

**Server:**
- `neko-server/neko/providers/base.py` — add `progress` kwarg to four abstract methods.
- `neko-server/neko/pipeline/stage_progress.py` — refactor `_compute_message` into pluggable strategy; add `OCR_WEIGHTS`/`TRANSLATE_WEIGHTS`/`INPAINT_WEIGHTS`/`RENDER_WEIGHTS` (each `{name: 1.0}`-style, populated dynamically from registry) and message functions for each stage; add a `stage_progress_config(stage, registry) -> (weights, message_fn)` helper.
- `neko-server/neko/pipeline/scheduler.py` — generalize aggregator wiring to all stages; rename `detect_progress` to `primary_progress`.
- `neko-server/neko/providers/ocr/manga_ocr.py` — per-region progress.
- `neko-server/neko/providers/ocr/paddle_ocr_vl.py` — per-region progress.
- `neko-server/neko/providers/translation/deepl.py` — per-batch progress.
- `neko-server/neko/providers/translation/google_translate.py` — per-batch progress.
- `neko-server/neko/providers/inpainting/lama.py` — phase checkpoints around mask build / inference.
- `neko-server/neko/providers/inpainting/aot.py` — phase checkpoints.
- `neko-server/neko/providers/rendering/neko_renderer.py` — per-translation progress.
- `neko-server/tests/test_pipeline/test_stage_progress.py` — keep existing tests; verify DETECT behavior unchanged after refactor.
- `neko-server/tests/test_pipeline/test_scheduler.py` — two integration tests (per-item + phase).
- `neko-server/tests/test_providers/` — six provider-level tests (one per concrete provider).
- `neko-server/tests/conftest.py` — stub OCR / translate / inpaint / render mocks accept `progress=None`.

**Client:** none.

## Rollout

Single PR. No flag — the new events are additive and the frontend already routes them. If a stage's provider hook is buggy, the worst case is a bar that doesn't move; the `stage_completed` event still terminates the row.
