# Stage Progress Rollout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend the live progress bar (already shipped for DETECT) to the OCR, TRANSLATE, INPAINT, and RENDER stages.

**Architecture:** Generalize `StageProgressAggregator` to accept a pluggable `message_fn` so it works for any stage. Single-provider stages instantiate with `weights={primary_name: 1.0}`. The scheduler builds an aggregator for every stage (not just DETECT). Each non-DETECT provider grows a `progress` kwarg and emits at meaningful points (per region for OCR/RENDER, per batch for TRANSLATE, phase checkpoints for INPAINT).

**Tech Stack:** Python 3.11+, FastAPI, asyncio, Pydantic v2, pytest-asyncio.

**Spec:** `docs/superpowers/specs/2026-05-22-stage-progress-rollout-design.md`

---

## File Map

**Server core (refactor):**
- Modify `neko-server/neko/pipeline/stage_progress.py` — add `MessageFn`, message functions per stage, `stage_progress_config()` helper, accept `message_fn` in aggregator constructor.
- Modify `neko-server/neko/pipeline/scheduler.py` — generalize aggregator wiring to all stages; rename `detect_progress` → `primary_progress`.
- Modify `neko-server/neko/providers/base.py` — add `progress` kwarg to four abstract methods.
- Modify `neko-server/tests/conftest.py` — update Mock\* providers to accept `progress=None`.

**Server providers (instrumentation):**
- Modify `neko-server/neko/providers/ocr/manga_ocr.py` — per-region progress in `recognize`.
- Modify `neko-server/neko/providers/ocr/paddle_ocr_vl.py` — per-region progress in `recognize`.
- Modify `neko-server/neko/providers/translation/deepl.py` — per-batch progress in `translate`.
- Modify `neko-server/neko/providers/translation/google_translate.py` — per-batch progress in `translate`.
- Modify `neko-server/neko/providers/inpainting/lama.py` — phase checkpoints in `inpaint`.
- Modify `neko-server/neko/providers/inpainting/aot.py` — phase checkpoints in `inpaint`.
- Modify `neko-server/neko/providers/rendering/neko_renderer.py` — per-translation progress in `render`.

**Server tests:**
- Modify `neko-server/tests/test_pipeline/test_stage_progress.py` — update existing tests for the new `message_fn` parameter; add tests for `stage_progress_config`.
- Modify `neko-server/tests/test_pipeline/test_scheduler.py` — add integration tests for non-DETECT stage progress.
- Modify the seven provider test files above to add a `test_progress_emits_fractions` test each.

**Client:** none.

---

## Task 1: Aggregator strategy + stage config

**Files:**
- Modify: `neko-server/neko/pipeline/stage_progress.py`
- Modify: `neko-server/tests/test_pipeline/test_stage_progress.py`

- [ ] **Step 1: Add the failing test for `stage_progress_config`**

Append to `neko-server/tests/test_pipeline/test_stage_progress.py`:

```python
from neko.pipeline.stage_progress import stage_progress_config


def test_stage_progress_config_detect_uses_detect_weights():
    weights, msg_fn = stage_progress_config(PipelineStage.DETECT, "rtdetr-comic")
    assert weights == {"rtdetr-comic": 0.33, "ctd-segmenter": 0.33, "yuzumarker-font": 0.34}
    # DETECT message function ignores last_message and reports detector phase.
    assert msg_fn({"rtdetr-comic": 0.5, "ctd-segmenter": 0.0, "yuzumarker-font": 0.0}, "x") == "detecting bubbles…"
    assert msg_fn({"rtdetr-comic": 1.0, "ctd-segmenter": 0.5, "yuzumarker-font": 0.0}, "x") == "segmenting & reading fonts…"


def test_stage_progress_config_ocr_uses_passthrough_with_default():
    weights, msg_fn = stage_progress_config(PipelineStage.OCR, "manga-ocr")
    assert weights == {"manga-ocr": 1.0}
    assert msg_fn({"manga-ocr": 0.5}, "reading text 3 of 6") == "reading text 3 of 6"
    assert msg_fn({"manga-ocr": 0.0}, "") == "reading text…"


def test_stage_progress_config_translate_default():
    weights, msg_fn = stage_progress_config(PipelineStage.TRANSLATE, "deepl")
    assert weights == {"deepl": 1.0}
    assert msg_fn({"deepl": 0.0}, "") == "translating…"


def test_stage_progress_config_inpaint_default():
    weights, msg_fn = stage_progress_config(PipelineStage.INPAINT, "lama")
    assert weights == {"lama": 1.0}
    assert msg_fn({"lama": 0.0}, "") == "filling background…"


def test_stage_progress_config_render_default():
    weights, msg_fn = stage_progress_config(PipelineStage.RENDER, "neko-renderer")
    assert weights == {"neko-renderer": 1.0}
    assert msg_fn({"neko-renderer": 0.0}, "") == "rendering…"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest neko-server/tests/test_pipeline/test_stage_progress.py -v -k stage_progress_config`
Expected: FAIL with `ImportError: cannot import name 'stage_progress_config'`.

- [ ] **Step 3: Refactor `stage_progress.py` to accept `message_fn` and expose `stage_progress_config`**

Replace the contents of `neko-server/neko/pipeline/stage_progress.py` with:

```python
"""StageProgressAggregator — weighted, throttled stage_progress publisher.

Used by the scheduler to combine per-provider progress fractions into a single
0..1 stage progress value and publish ``stage_progress`` events on the bus.
"""
from __future__ import annotations

import asyncio
import time
from typing import Callable

from neko.core.enums import PipelineStage
from neko.runtime.event_bus import EventBus


ProviderCallback = Callable[[float, str], None]
MessageFn = Callable[[dict[str, float], str], str]

THROTTLE_INTERVAL_S: float = 0.1

DETECT_WEIGHTS: dict[str, float] = {
    "rtdetr-comic": 0.33,
    "ctd-segmenter": 0.33,
    "yuzumarker-font": 0.34,
}


def _detect_message(fractions: dict[str, float], last_message: str) -> str:
    primary_done = fractions.get("rtdetr-comic", 1.0) >= 1.0 - 1e-9
    if not primary_done:
        return "detecting bubbles…"
    return "segmenting & reading fonts…"


def _passthrough(default: str) -> MessageFn:
    def fn(fractions: dict[str, float], last_message: str) -> str:
        return last_message or default
    return fn


_NON_DETECT_DEFAULTS: dict[PipelineStage, str] = {
    PipelineStage.OCR: "reading text…",
    PipelineStage.TRANSLATE: "translating…",
    PipelineStage.INPAINT: "filling background…",
    PipelineStage.RENDER: "rendering…",
}


def stage_progress_config(
    stage: PipelineStage, primary_name: str,
) -> tuple[dict[str, float], MessageFn]:
    """Return (weights, message_fn) for the given stage.

    DETECT uses fixed multi-provider weights and a primary→aux message
    strategy. Other stages weight the primary at 1.0 and pass through the
    provider's own message string (falling back to a stage-default).
    """
    if stage == PipelineStage.DETECT:
        return DETECT_WEIGHTS, _detect_message
    return {primary_name: 1.0}, _passthrough(_NON_DETECT_DEFAULTS[stage])


class StageProgressAggregator:
    """Aggregate per-provider progress for a single stage invocation.

    Use as an ``async with`` context manager so the trailing throttled publish
    task is cancelled cleanly on exit.
    """

    def __init__(
        self,
        *,
        stage: PipelineStage,
        page_id: str,
        run_id: str,
        weights: dict[str, float],
        message_fn: MessageFn,
        event_bus: EventBus,
        present_providers: set[str] | None = None,
    ) -> None:
        self._stage = stage
        self._page_id = page_id
        self._run_id = run_id
        if present_providers is None:
            present_providers = set(weights)
        restricted = {p: w for p, w in weights.items() if p in present_providers}
        total = sum(restricted.values())
        if total <= 0:
            self._weights: dict[str, float] = {}
        else:
            self._weights = {p: w / total for p, w in restricted.items()}
        self._message_fn = message_fn
        self._event_bus = event_bus
        self._fractions: dict[str, float] = {p: 0.0 for p in self._weights}
        self._last_message: str = ""
        self._last_emit_at: float = 0.0
        self._pending_task: asyncio.Task | None = None

    async def __aenter__(self) -> "StageProgressAggregator":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._pending_task is not None and not self._pending_task.done():
            self._pending_task.cancel()

    def make_provider_callback(self, provider_name: str) -> ProviderCallback:
        def cb(fraction: float, message: str) -> None:
            if provider_name not in self._fractions:
                return
            self._fractions[provider_name] = max(0.0, min(1.0, fraction))
            self._last_message = message
            self._schedule_publish()
        return cb

    def mark_provider_done(self, provider_name: str) -> None:
        if provider_name not in self._fractions:
            return
        self._fractions[provider_name] = 1.0
        self._schedule_publish()

    def _schedule_publish(self) -> None:
        now = time.monotonic()
        terminal = self._aggregate() >= 1.0 - 1e-9
        if terminal or now - self._last_emit_at >= THROTTLE_INTERVAL_S:
            if self._pending_task is not None and not self._pending_task.done():
                self._pending_task.cancel()
                self._pending_task = None
            self._last_emit_at = now
            asyncio.create_task(self._publish())
        else:
            if self._pending_task is not None and not self._pending_task.done():
                self._pending_task.cancel()
            delay = THROTTLE_INTERVAL_S - (now - self._last_emit_at)
            self._pending_task = asyncio.create_task(self._trailing_publish(delay))

    async def _trailing_publish(self, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            self._last_emit_at = time.monotonic()
            await self._publish()
        except asyncio.CancelledError:
            return

    def _aggregate(self) -> float:
        return max(0.0, min(1.0, sum(
            self._weights[p] * self._fractions[p] for p in self._weights
        )))

    async def _publish(self) -> None:
        await self._event_bus.publish(
            "stage_progress",
            {
                "stage": self._stage.value,
                "page_id": self._page_id,
                "run_id": self._run_id,
                "progress": self._aggregate(),
                "message": self._message_fn(self._fractions, self._last_message),
            },
        )
```

- [ ] **Step 4: Update existing aggregator tests for the new required `message_fn`**

In `neko-server/tests/test_pipeline/test_stage_progress.py`, every existing `StageProgressAggregator(...)` call must add `message_fn=_detect_message`. Add the import at the top:

```python
from neko.pipeline.stage_progress import (
    StageProgressAggregator,
    _detect_message,
    stage_progress_config,
)
```

Update each existing test's constructor call to include `message_fn=_detect_message,` (alongside `event_bus=bus`). For example:

```python
async with StageProgressAggregator(
    stage=PipelineStage.DETECT,
    page_id="p1",
    run_id="r1",
    weights={"a": 0.5, "b": 0.5},
    message_fn=_detect_message,
    event_bus=bus,
) as agg:
    ...
```

Apply this to all five existing tests in the file (`test_weighted_aggregation_publishes_sum`, `test_throttle_coalesces_bursts`, `test_renormalize_when_provider_absent`, `test_message_transitions_from_primary_to_aux`, `test_mark_provider_done_forces_terminal`).

- [ ] **Step 5: Run the full stage_progress test file**

Run: `pytest neko-server/tests/test_pipeline/test_stage_progress.py -v`
Expected: PASS (all 5 existing + 5 new = 10 tests).

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/pipeline/stage_progress.py neko-server/tests/test_pipeline/test_stage_progress.py
git commit -m "refactor(stage-progress): pluggable message_fn + stage_progress_config helper"
```

---

## Task 2: `progress` kwarg on remaining provider base methods + conftest mocks

**Files:**
- Modify: `neko-server/neko/providers/base.py`
- Modify: `neko-server/tests/conftest.py`

- [ ] **Step 1: Update `base.py` abstract signatures**

Replace the four abstract methods in `neko-server/neko/providers/base.py` to add a keyword-only `progress` parameter:

```python
class OCRProvider(BaseProvider):
    @abstractmethod
    async def recognize(
        self,
        image: bytes,
        regions: list[TextRegion],
        *,
        progress: ProgressCallback | None = None,
    ) -> list[RecognizedText]: ...


class TranslatorProvider(BaseProvider):
    @abstractmethod
    async def translate(
        self,
        texts: list[RecognizedText],
        *,
        progress: ProgressCallback | None = None,
    ) -> list[TranslatedText]: ...


class InpainterProvider(BaseProvider):
    @abstractmethod
    async def inpaint(
        self,
        image: bytes,
        regions: list[TextRegion],
        mask_data: Any = None,
        *,
        progress: ProgressCallback | None = None,
    ) -> bytes: ...


class RendererProvider(BaseProvider):
    @abstractmethod
    async def render(
        self,
        image: bytes,
        translations: list[TranslatedText],
        *,
        progress: ProgressCallback | None = None,
    ) -> bytes: ...
```

Note: the existing `NekoRenderer.render` and any other caller currently uses an `overrides` keyword argument. That's a concrete-class extension and stays on the concrete classes; the abstract base method does not declare it (the scheduler passes `overrides` only when calling the `NekoRenderer` concrete instance).

- [ ] **Step 2: Update conftest mocks to match new signatures**

In `neko-server/tests/conftest.py`, update the four mock methods to accept `progress=None`:

```python
# MockOCR.recognize
async def recognize(
    self, image: bytes, regions: list[TextRegion],
    *, progress=None,
) -> list[RecognizedText]:
    return [RecognizedText(region=r, text="こんにちは", confidence=0.9) for r in regions]

# MockTranslator.translate
async def translate(
    self, texts: list[RecognizedText],
    *, progress=None,
) -> list[TranslatedText]:
    return [TranslatedText(original=t, translated_text="Hello") for t in texts]

# MockInpainter.inpaint
async def inpaint(
    self, image: bytes, regions: list[TextRegion], mask_data=None,
    *, progress=None,
) -> bytes:
    return image

# MockRenderer.render
async def render(
    self,
    image: bytes,
    translations: list[TranslatedText],
    overrides: list | None = None,
    *, progress=None,
) -> bytes:
    return image
```

- [ ] **Step 3: Run existing tests to verify no regression**

Run: `pytest neko-server/tests/ -x --ignore=neko-server/tests/test_providers/test_manga_ocr_integration.py --ignore=neko-server/tests/test_providers/test_paddle_ocr_vl_integration.py -q`
Expected: PASS for all collected tests. (Integration tests touch real models and are skipped here.)

- [ ] **Step 4: Commit**

```bash
git add neko-server/neko/providers/base.py neko-server/tests/conftest.py
git commit -m "refactor(providers): add progress kwarg to OCR/translate/inpaint/render base methods"
```

---

## Task 3: Generalize scheduler aggregator wiring to all stages

**Files:**
- Modify: `neko-server/neko/pipeline/scheduler.py`

- [ ] **Step 1: Update the import in `scheduler.py`**

Change the import line near the top of `neko-server/neko/pipeline/scheduler.py` from:

```python
from neko.pipeline.stage_progress import DETECT_WEIGHTS, StageProgressAggregator
```

to:

```python
from neko.pipeline.stage_progress import StageProgressAggregator, stage_progress_config
```

- [ ] **Step 2: Generalize the aggregator block inside `run_stage`**

In `run_stage`, find the existing `# Build the stage_progress aggregator (DETECT only ...)` block and replace it (lines roughly from `detect_agg: StageProgressAggregator | None = None` through the assignment of `detect_primary_cb`) with:

```python
# Build the stage_progress aggregator for any stage when event_bus is wired.
agg: StageProgressAggregator | None = None
if self._event_bus is not None:
    present = {provider.name}
    if stage == PipelineStage.DETECT:
        for aux in self._registry.get_auxiliaries(PipelineStage.DETECT):
            present.add(aux.name)
    weights, message_fn = stage_progress_config(stage, provider.name)
    agg = StageProgressAggregator(
        stage=stage,
        page_id=page_id,
        run_id=run_id,
        weights=weights,
        message_fn=message_fn,
        event_bus=self._event_bus,
        present_providers=present,
    )
primary_progress = agg.make_provider_callback(provider.name) if agg else None
```

- [ ] **Step 3: Rename `agg_stack` references and use the new `agg` variable**

Within the same `run_stage`, find the `async with AsyncExitStack() as agg_stack:` block and update the `enter_async_context` line and the `_dispatch` call:

```python
async with AsyncExitStack() as agg_stack:
    if agg is not None:
        await agg_stack.enter_async_context(agg)
    try:
        wait_start = time.perf_counter()
        async with semaphore:
            sema_wait_ms = (time.perf_counter() - wait_start) * 1000.0
            hold_start = time.perf_counter()
            result = await self._dispatch(
                stage, session, primary_progress=primary_progress,
            )
            sema_hold_ms = (time.perf_counter() - hold_start) * 1000.0
```

And update the `_run_detect_auxiliaries` call further down to pass `aggregator=agg`:

```python
result = await self._run_detect_auxiliaries(
    result, session.image, auxiliaries, page_id,
    aggregator=agg,
)
```

- [ ] **Step 4: Update `_dispatch` to accept `primary_progress` and route it per stage**

Replace the entire `_dispatch` method body in `neko-server/neko/pipeline/scheduler.py` with:

```python
async def _dispatch(
    self,
    stage: PipelineStage,
    session,
    primary_progress: ProgressCallback | None = None,
) -> Any:
    """Call the already-loaded primary provider method for *stage*.

    Auxiliary dispatch (for DETECT) is handled separately in ``run_stage``.
    """
    provider = self._registry.get(stage)
    if provider is None:
        raise RuntimeError(f"Provider for stage '{stage.value}' is not loaded")

    if stage == PipelineStage.DETECT:
        return await provider.detect(session.image, progress=primary_progress)

    if stage == PipelineStage.OCR:
        detection: DetectionResult = session.artifacts[PipelineStage.DETECT]
        all_regions = detection.regions
        defaults = set(self._default_types_for(PipelineStage.OCR))
        mask = [_is_routed(r, "ocr", defaults) for r in all_regions]
        filtered = [r for r, m in zip(all_regions, mask) if m]
        log.info("OCR: %d/%d regions (default types: %s)", len(filtered), len(all_regions), self._ocr_region_types)

        ocr_results = await provider.recognize(session.image, filtered, progress=primary_progress)

        result_iter = iter(ocr_results)
        expanded: list[RecognizedText] = []
        for region, routed in zip(all_regions, mask):
            if routed:
                expanded.append(next(result_iter))
            else:
                expanded.append(RecognizedText(region=region, text="", confidence=0.0))
        return expanded

    if stage == PipelineStage.TRANSLATE:
        from neko.core.models import TranslatedText
        recognized = session.recognized_texts
        defaults = set(self._default_types_for(PipelineStage.TRANSLATE))
        mask = [_is_routed(r.region, "translate", defaults) for r in recognized]
        to_translate = [r for r, m in zip(recognized, mask) if m]
        log.info("Translate: %d/%d regions (default types: %s)", len(to_translate), len(recognized), self._translate_region_types)

        results = await provider.translate(to_translate, progress=primary_progress)

        result_iter = iter(results)
        expanded_t: list[TranslatedText] = []
        for r, routed in zip(recognized, mask):
            if routed:
                expanded_t.append(next(result_iter))
            else:
                expanded_t.append(TranslatedText(original=r, translated_text=""))
        return expanded_t

    if stage == PipelineStage.INPAINT:
        detection = session.artifacts[PipelineStage.DETECT]
        filtered = _filter_regions_for_stage(
            detection.regions, "inpaint", self._default_types_for(PipelineStage.INPAINT)
        )
        log.info("Inpaint: %d/%d regions (default types: %s)", len(filtered), len(detection.regions), self._inpaint_region_types)
        return await provider.inpaint(
            session.image, filtered, detection.mask, progress=primary_progress,
        )

    if stage == PipelineStage.RENDER:
        image = session.cleaned_image or session.image
        edits = self._sessions.load_edits(session.id)
        overrides = edits.text_overrides if edits else None
        return await provider.render(
            image, session.translated_texts, overrides=overrides,
            progress=primary_progress,
        )

    raise ValueError(f"Unknown stage: {stage}")  # pragma: no cover
```

- [ ] **Step 5: Run scheduler tests to confirm the refactor compiles and the existing flow still works**

Run: `pytest neko-server/tests/test_pipeline/test_scheduler.py -v`
Expected: PASS for all tests.

Run: `pytest neko-server/tests/ -x --ignore=neko-server/tests/test_providers/test_manga_ocr_integration.py --ignore=neko-server/tests/test_providers/test_paddle_ocr_vl_integration.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/pipeline/scheduler.py
git commit -m "refactor(scheduler): build stage_progress aggregator for every stage"
```

---

## Task 4: manga-ocr per-region progress

**Files:**
- Modify: `neko-server/neko/providers/ocr/manga_ocr.py`
- Modify: `neko-server/tests/test_providers/test_manga_ocr.py`

- [ ] **Step 1: Write the failing progress test**

Append to `TestRecognize` class in `neko-server/tests/test_providers/test_manga_ocr.py`:

```python
    @pytest.mark.asyncio
    async def test_progress_emits_per_region_fractions(self):
        p = _make_loaded_provider(canned_text="hi")
        image = _png_bytes()
        regions = [_region(x0=10.0 + i * 100, x1=90.0 + i * 100) for i in range(3)]
        events: list[tuple[float, str]] = []

        await p.recognize(
            image, regions,
            progress=lambda f, m: events.append((f, m)),
        )

        fractions = [round(f, 6) for f, _ in events]
        # Should hit each n/3 checkpoint at least once, ending at 1.0.
        assert fractions[-1] == 1.0
        assert fractions == sorted(fractions)
        assert len(events) == 3
        for i, (frac, msg) in enumerate(events):
            assert msg == f"reading text {i + 1} of 3"
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `pytest neko-server/tests/test_providers/test_manga_ocr.py::TestRecognize::test_progress_emits_per_region_fractions -v`
Expected: FAIL with `TypeError: recognize() got an unexpected keyword argument 'progress'`.

- [ ] **Step 3: Add per-region progress to `MangaOcrProvider.recognize`**

Replace the `recognize` method in `neko-server/neko/providers/ocr/manga_ocr.py` with:

```python
async def recognize(
    self,
    image: bytes,
    regions: list[TextRegion],
    *,
    progress=None,
) -> list[RecognizedText]:
    pil_img = Image.open(io.BytesIO(image)).convert("RGB")
    img_w, img_h = pil_img.size

    total = len(regions)
    regions_processed = 0
    results: list[RecognizedText] = []
    for i, region in enumerate(regions):
        if not self._should_ocr(region):
            results.append(RecognizedText(region=region, text="", confidence=0.0))
            if progress and total:
                progress((i + 1) / total, f"reading text {i + 1} of {total}")
            continue

        async with phase("preprocess"):
            crop = self._crop_with_padding(pil_img, region, img_w, img_h)
            too_small = min(crop.size) < self.MIN_CROP_PX
        if too_small:
            results.append(RecognizedText(region=region, text="", confidence=0.0))
            if progress and total:
                progress((i + 1) / total, f"reading text {i + 1} of {total}")
            continue

        try:
            async with phase("inference"), gpu_peak():
                text = await asyncio.to_thread(self._infer_one, crop)
            regions_processed += 1
        except Exception as exc:
            log.warning("manga-ocr failed for region %s: %s", region.bounding_box, exc)
            text = ""

        async with phase("postprocess"):
            confidence = 1.0 if text else 0.0
            results.append(RecognizedText(region=region, text=text, confidence=confidence))

        if progress and total:
            progress((i + 1) / total, f"reading text {i + 1} of {total}")

    rec = current_recorder()
    if rec is not None:
        rec.record_extra("regions_processed", regions_processed)

    return results
```

- [ ] **Step 4: Run the new test and the full manga-ocr suite**

Run: `pytest neko-server/tests/test_providers/test_manga_ocr.py -v`
Expected: PASS for all tests including the new progress test.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/providers/ocr/manga_ocr.py neko-server/tests/test_providers/test_manga_ocr.py
git commit -m "feat(manga-ocr): emit per-region progress callbacks"
```

---

## Task 5: paddleocr-vl per-region progress

**Files:**
- Modify: `neko-server/neko/providers/ocr/paddle_ocr_vl.py`
- Modify: `neko-server/tests/test_providers/test_paddle_ocr_vl.py`

- [ ] **Step 1: Inspect the existing PaddleOCR-VL test file to find a "loaded provider" helper**

Run: `grep -n "_make_loaded\|class TestRecognize\|_infer_one" neko-server/tests/test_providers/test_paddle_ocr_vl.py`

The file follows the same pattern as `test_manga_ocr.py`: it has a helper that constructs a provider with `_infer_one` stubbed and tests that call `recognize` directly.

- [ ] **Step 2: Append the failing progress test**

Find the existing `TestRecognize` (or equivalent) class in `neko-server/tests/test_providers/test_paddle_ocr_vl.py` and append a new test method using whichever helper the file already uses (e.g. `_make_loaded_provider`). If the file has `_make_loaded_provider`, add this method to the class:

```python
    @pytest.mark.asyncio
    async def test_progress_emits_per_region_fractions(self):
        from PIL import Image
        import io as _io

        p = _make_loaded_provider()  # whatever helper this file uses

        async def _fake_infer(crop, bbox):
            return "hi", 1.0
        p._infer_one = _fake_infer

        img = Image.new("RGB", (400, 300), "white")
        buf = _io.BytesIO(); img.save(buf, format="PNG")
        image = buf.getvalue()
        regions = [_region(x0=10.0 + i * 100, x1=90.0 + i * 100) for i in range(3)]
        events: list[tuple[float, str]] = []

        await p.recognize(
            image, regions,
            progress=lambda f, m: events.append((f, m)),
        )

        fractions = [round(f, 6) for f, _ in events]
        assert fractions[-1] == 1.0
        assert fractions == sorted(fractions)
        assert len(events) == 3
        for i, (frac, msg) in enumerate(events):
            assert msg == f"reading text {i + 1} of 3"
```

If the file uses a different helper name or signature for constructing a loaded provider, substitute it; the test logic stays identical. If the file has no `_region` helper, define one locally as in `test_manga_ocr.py`:

```python
def _region(x0=10.0, y0=10.0, x1=110.0, y1=110.0):
    from neko.core.enums import BlockType, RegionType
    from neko.core.models import TextRegion
    return TextRegion(
        bounding_box=(x0, y0, x1, y1),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=0.9,
    )
```

- [ ] **Step 3: Run the test to verify it fails**

Run: `pytest neko-server/tests/test_providers/test_paddle_ocr_vl.py -v -k progress_emits_per_region`
Expected: FAIL with `TypeError: recognize() got an unexpected keyword argument 'progress'`.

- [ ] **Step 4: Add per-region progress to `PaddleOCRVLProvider.recognize`**

Replace the `recognize` method in `neko-server/neko/providers/ocr/paddle_ocr_vl.py` with:

```python
async def recognize(
    self,
    image: bytes,
    regions: list[TextRegion],
    *,
    progress=None,
) -> list[RecognizedText]:
    pil_img = Image.open(io.BytesIO(image)).convert("RGB")
    img_w, img_h = pil_img.size

    total = len(regions)
    regions_processed = 0
    results: list[RecognizedText] = []
    for i, region in enumerate(regions):
        if not self._should_ocr(region):
            results.append(RecognizedText(region=region, text="", confidence=0.0))
            if progress and total:
                progress((i + 1) / total, f"reading text {i + 1} of {total}")
            continue

        crop = self._crop_with_padding(pil_img, region, img_w, img_h)
        if min(crop.size) < self.MIN_CROP_PX:
            results.append(RecognizedText(region=region, text="", confidence=0.0))
            if progress and total:
                progress((i + 1) / total, f"reading text {i + 1} of {total}")
            continue

        try:
            text, conf = await self._infer_one(crop, region.bounding_box)
            regions_processed += 1
        except Exception as exc:
            log.warning("OCR failed for region %s: %s", region.bounding_box, exc)
            text, conf = "", 0.0

        results.append(RecognizedText(region=region, text=text, confidence=conf))

        if progress and total:
            progress((i + 1) / total, f"reading text {i + 1} of {total}")

    rec = current_recorder()
    if rec is not None:
        rec.record_extra("regions_processed", regions_processed)

    return results
```

- [ ] **Step 5: Run the full paddle-ocr test suite**

Run: `pytest neko-server/tests/test_providers/test_paddle_ocr_vl.py -v`
Expected: PASS for all tests.

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/providers/ocr/paddle_ocr_vl.py neko-server/tests/test_providers/test_paddle_ocr_vl.py
git commit -m "feat(paddleocr-vl): emit per-region progress callbacks"
```

---

## Task 6: DeepL per-batch progress

**Files:**
- Modify: `neko-server/neko/providers/translation/deepl.py`
- Modify: `neko-server/tests/test_providers/test_deepl.py`

- [ ] **Step 1: Inspect the existing DeepL test file**

Run: `grep -n "class\|async def test_\|MagicMock\|httpx" neko-server/tests/test_providers/test_deepl.py`

The DeepL tests mock the `httpx.AsyncClient.post` to return canned JSON responses. The pattern: construct a provider with `_api_key="key:fx"`, set `_loaded=True`, mock the HTTP call, then call `translate` directly.

- [ ] **Step 2: Append the failing progress test**

Append to the existing test class (or top-level if not class-based) in `neko-server/tests/test_providers/test_deepl.py`:

```python
@pytest.mark.asyncio
async def test_progress_emits_per_batch_fractions(monkeypatch):
    from neko.providers.translation.deepl import DeepLTranslator
    from neko.core.models import RecognizedText, TextRegion
    from neko.core.enums import BlockType, RegionType

    p = DeepLTranslator(api_key="abc:fx")
    p._loaded = True

    # Force BATCH_SIZE=2 so 5 texts → 3 batches.
    monkeypatch.setattr(DeepLTranslator, "BATCH_SIZE", 2)

    region = TextRegion(
        bounding_box=(0.0, 0.0, 10.0, 10.0),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )
    texts = [RecognizedText(region=region, text=f"t{i}", confidence=1.0) for i in range(5)]

    class _Resp:
        status_code = 200
        def json(self_inner):
            return {"translations": [{"text": "x"} for _ in range(2 if call_count[0] < 3 else 1)]}

    call_count = [0]
    async def _fake_post(self_client, url, headers=None, json=None):
        call_count[0] += 1
        n = len(json["text"])
        class R:
            status_code = 200
            def json(self_r):
                return {"translations": [{"text": "x"} for _ in range(n)]}
        return R()

    monkeypatch.setattr("httpx.AsyncClient.post", _fake_post)

    events: list[tuple[float, str]] = []
    await p.translate(texts, progress=lambda f, m: events.append((f, m)))

    fractions = [round(f, 6) for f, _ in events]
    assert len(events) == 3  # 3 batches
    assert fractions[-1] == 1.0
    assert fractions == sorted(fractions)
    for i, (frac, msg) in enumerate(events):
        assert msg == f"translating batch {i + 1} of 3"
```

- [ ] **Step 3: Run the test to verify it fails**

Run: `pytest neko-server/tests/test_providers/test_deepl.py -v -k progress_emits_per_batch`
Expected: FAIL with `TypeError: translate() got an unexpected keyword argument 'progress'`.

- [ ] **Step 4: Add per-batch progress to `DeepLTranslator.translate`**

Replace the `translate` method in `neko-server/neko/providers/translation/deepl.py` with:

```python
async def translate(
    self,
    texts: list[RecognizedText],
    *,
    progress=None,
) -> list[TranslatedText]:
    if not self._loaded:
        raise RuntimeError("DeepLTranslator.translate() called before load()")

    async with phase("preprocess"):
        non_empty_indices = [i for i, t in enumerate(texts) if t.text and t.text.strip()]
        if not non_empty_indices:
            return [
                TranslatedText(original=texts[i], translated_text="")
                for i in range(len(texts))
            ]
        results: list[str] = [""] * len(texts)
        url = self._endpoint()
        headers = {"Authorization": f"DeepL-Auth-Key {self._api_key}"}
        batch_count = 0
        total_batches = (len(non_empty_indices) + self.BATCH_SIZE - 1) // self.BATCH_SIZE

    async with httpx.AsyncClient(timeout=30.0) as client:
        for start in range(0, len(non_empty_indices), self.BATCH_SIZE):
            async with phase("inference"):
                chunk_idx = non_empty_indices[start : start + self.BATCH_SIZE]
                payload = {
                    "text": [texts[i].text for i in chunk_idx],
                    "source_lang": self.SOURCE_LANG,
                    "target_lang": self.TARGET_LANG,
                }
                http_start = time.perf_counter()
                resp = await self._post_with_retry(client, url, headers, payload)
                http_ms = (time.perf_counter() - http_start) * 1000.0
                rec = current_recorder()
                if rec is not None:
                    rec.extras["http_ms"] = rec.extras.get("http_ms", 0.0) + http_ms
                batch_count += 1
            if resp.status_code != 200:
                raise RuntimeError(
                    f"DeepL request failed: {resp.status_code} {getattr(resp, 'text', '')}"
                )
            async with phase("postprocess"):
                translations = resp.json().get("translations", [])
                if len(translations) != len(chunk_idx):
                    raise RuntimeError(
                        f"DeepL returned {len(translations)} translations for {len(chunk_idx)} inputs"
                    )
                for src_idx, tr in zip(chunk_idx, translations):
                    results[src_idx] = tr.get("text", "")
            if progress and total_batches:
                progress(batch_count / total_batches, f"translating batch {batch_count} of {total_batches}")

    async with phase("postprocess"):
        rec = current_recorder()
        if rec is not None:
            rec.record_extra("batches", batch_count)
        return [
            TranslatedText(original=texts[i], translated_text=results[i])
            for i in range(len(texts))
        ]
```

- [ ] **Step 5: Run the full deepl test suite**

Run: `pytest neko-server/tests/test_providers/test_deepl.py -v`
Expected: PASS for all tests.

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/providers/translation/deepl.py neko-server/tests/test_providers/test_deepl.py
git commit -m "feat(deepl): emit per-batch progress callbacks"
```

---

## Task 7: Google Translate per-batch progress

**Files:**
- Modify: `neko-server/neko/providers/translation/google_translate.py`
- Modify: `neko-server/tests/test_providers/test_google_translate.py`

- [ ] **Step 1: Append the failing progress test**

Append to `neko-server/tests/test_providers/test_google_translate.py`:

```python
@pytest.mark.asyncio
async def test_progress_emits_per_batch_fractions(monkeypatch):
    from neko.providers.translation.google_translate import GoogleTranslator
    from neko.core.models import RecognizedText, TextRegion
    from neko.core.enums import BlockType, RegionType

    p = GoogleTranslator(api_key="abc")
    p._loaded = True

    monkeypatch.setattr(GoogleTranslator, "BATCH_SIZE", 2)

    region = TextRegion(
        bounding_box=(0.0, 0.0, 10.0, 10.0),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )
    texts = [RecognizedText(region=region, text=f"t{i}", confidence=1.0) for i in range(5)]

    async def _fake_post(self_client, url, params=None, json=None):
        n = len(json["q"])
        class R:
            status_code = 200
            def json(self_r):
                return {"data": {"translations": [{"translatedText": "x"} for _ in range(n)]}}
        return R()

    monkeypatch.setattr("httpx.AsyncClient.post", _fake_post)

    events: list[tuple[float, str]] = []
    await p.translate(texts, progress=lambda f, m: events.append((f, m)))

    fractions = [round(f, 6) for f, _ in events]
    assert len(events) == 3
    assert fractions[-1] == 1.0
    assert fractions == sorted(fractions)
    for i, (frac, msg) in enumerate(events):
        assert msg == f"translating batch {i + 1} of 3"
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `pytest neko-server/tests/test_providers/test_google_translate.py -v -k progress_emits_per_batch`
Expected: FAIL with `TypeError: translate() got an unexpected keyword argument 'progress'`.

- [ ] **Step 3: Add per-batch progress to `GoogleTranslator.translate`**

Replace the `translate` method in `neko-server/neko/providers/translation/google_translate.py` with:

```python
async def translate(
    self,
    texts: list[RecognizedText],
    *,
    progress=None,
) -> list[TranslatedText]:
    if not self._loaded:
        raise RuntimeError("GoogleTranslator.translate() called before load()")

    async with phase("preprocess"):
        non_empty_indices = [i for i, t in enumerate(texts) if t.text and t.text.strip()]
        if not non_empty_indices:
            return [
                TranslatedText(original=texts[i], translated_text="")
                for i in range(len(texts))
            ]
        results: list[str] = [""] * len(texts)
        batch_count = 0
        total_batches = (len(non_empty_indices) + self.BATCH_SIZE - 1) // self.BATCH_SIZE

    async with httpx.AsyncClient(timeout=30.0) as client:
        for start in range(0, len(non_empty_indices), self.BATCH_SIZE):
            async with phase("inference"):
                chunk_idx = non_empty_indices[start : start + self.BATCH_SIZE]
                payload = {
                    "q": [texts[i].text for i in chunk_idx],
                    "source": self.SOURCE_LANG,
                    "target": self.TARGET_LANG,
                    "format": "text",
                }
                http_start = time.perf_counter()
                resp = await self._post_with_retry(client, payload)
                http_ms = (time.perf_counter() - http_start) * 1000.0
                rec = current_recorder()
                if rec is not None:
                    rec.extras["http_ms"] = rec.extras.get("http_ms", 0.0) + http_ms
                batch_count += 1
            if resp.status_code != 200:
                raise RuntimeError(
                    f"Google translation request failed: {resp.status_code} "
                    f"{getattr(resp, 'text', '')}"
                )
            async with phase("postprocess"):
                translations = resp.json().get("data", {}).get("translations", [])
                if len(translations) != len(chunk_idx):
                    raise RuntimeError(
                        f"Google returned {len(translations)} translations "
                        f"for {len(chunk_idx)} inputs"
                    )
                for src_idx, tr in zip(chunk_idx, translations):
                    results[src_idx] = tr.get("translatedText", "")
            if progress and total_batches:
                progress(batch_count / total_batches, f"translating batch {batch_count} of {total_batches}")

    async with phase("postprocess"):
        rec = current_recorder()
        if rec is not None:
            rec.record_extra("batches", batch_count)
        return [
            TranslatedText(original=texts[i], translated_text=results[i])
            for i in range(len(texts))
        ]
```

- [ ] **Step 4: Run the full google-translate suite**

Run: `pytest neko-server/tests/test_providers/test_google_translate.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/providers/translation/google_translate.py neko-server/tests/test_providers/test_google_translate.py
git commit -m "feat(google-translate): emit per-batch progress callbacks"
```

---

## Task 8: LaMa phase-checkpoint progress

**Files:**
- Modify: `neko-server/neko/providers/inpainting/lama.py`
- Modify: `neko-server/tests/test_providers/test_lama.py`

- [ ] **Step 1: Append the failing progress test**

Append to `neko-server/tests/test_providers/test_lama.py` (currently small; if it has no helpers, define them inline):

```python
import io
from unittest.mock import MagicMock

import pytest
import numpy as np
from PIL import Image

from neko.providers.inpainting.lama import LaMaProvider
from neko.core.models import TextRegion
from neko.core.enums import BlockType, RegionType


def _png(size=(120, 120), color="white"):
    img = Image.new("RGB", size, color)
    buf = io.BytesIO(); img.save(buf, format="PNG")
    return buf.getvalue()


def _region(x0=10.0, y0=10.0, x1=60.0, y1=60.0):
    return TextRegion(
        bounding_box=(x0, y0, x1, y1),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )


@pytest.mark.asyncio
async def test_progress_emits_phase_checkpoints():
    p = LaMaProvider(downloads=None)
    # Stub model + bypass real inference: _run_lama returns input unchanged.
    p._model = MagicMock()
    p._run_lama = lambda img_np, mask_np: img_np

    events: list[tuple[float, str]] = []
    await p.inpaint(
        _png(),
        [_region()],
        mask_data=None,
        progress=lambda f, m: events.append((f, m)),
    )

    fractions = [round(f, 4) for f, _ in events]
    messages = [m for _, m in events]
    assert fractions[0] == 0.0
    assert fractions[-1] == 1.0
    assert fractions == sorted(fractions)
    assert "preparing mask…" in messages
    assert "filling background…" in messages
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `pytest neko-server/tests/test_providers/test_lama.py::test_progress_emits_phase_checkpoints -v`
Expected: FAIL with `TypeError: inpaint() got an unexpected keyword argument 'progress'`.

- [ ] **Step 3: Add phase checkpoints to `LaMaProvider.inpaint`**

Replace the `inpaint` method in `neko-server/neko/providers/inpainting/lama.py` with:

```python
async def inpaint(
    self,
    image: bytes,
    regions: list[TextRegion],
    mask_data: Any = None,
    *,
    progress=None,
) -> bytes:
    if progress:
        progress(0.0, "preparing mask…")

    async with phase("preprocess"):
        pil_img = Image.open(io.BytesIO(image)).convert("RGB")
        img_np = np.array(pil_img)
        h, w = img_np.shape[:2]

        seg_mask: np.ndarray | None = None
        if isinstance(mask_data, np.ndarray) and mask_data.shape == (h, w):
            seg_mask = mask_data

        mask_np = np.zeros((h, w), dtype=np.uint8)
        for region in regions:
            x0, y0, x1, y1 = (int(v) for v in region.bounding_box)
            bx0 = max(0, x0 - 3)
            by0 = max(0, y0 - 3)
            bx1 = min(w, x1 + 3)
            by1 = min(h, y1 + 3)
            if seg_mask is not None:
                mask_np[by0:by1, bx0:bx1] = np.where(
                    seg_mask[by0:by1, bx0:bx1] > 127, 255, mask_np[by0:by1, bx0:bx1]
                )
            else:
                mask_np[by0:by1, bx0:bx1] = 255

        if np.count_nonzero(mask_np) == 0:
            buf = io.BytesIO()
            pil_img.save(buf, format="PNG")
            if progress:
                progress(1.0, "filling background…")
            return buf.getvalue()

        diamond_kernel = cv2.getStructuringElement(cv2.MORPH_CROSS, (5, 5))
        mask_np = cv2.dilate(mask_np, diamond_kernel, iterations=1)

        gray = cv2.cvtColor(img_np, cv2.COLOR_RGB2GRAY)
        white_zone = (gray > 200).astype(np.uint8) * 255
        expand_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        expanded = mask_np.copy()
        for _ in range(5):
            dilated = cv2.dilate(expanded, expand_kernel)
            expanded = cv2.bitwise_and(dilated, white_zone)
            expanded = cv2.bitwise_or(expanded, mask_np)
        mask_np = expanded

        for region in regions:
            rx0, ry0, rx1, ry1 = (int(v) for v in region.bounding_box)
            rx0 = max(0, rx0); ry0 = max(0, ry0)
            rx1 = min(w, rx1); ry1 = min(h, ry1)
            roi_mask = mask_np[ry0:ry1, rx0:rx1]
            masked_pixels = roi_mask > 0
            unmasked_pixels_idx = ~masked_pixels
            if np.count_nonzero(unmasked_pixels_idx) < 10:
                continue
            roi_img = img_np[ry0:ry1, rx0:rx1]
            bg_pixels = roi_img[unmasked_pixels_idx]
            stddevs = bg_pixels.astype(float).std(axis=0)
            if stddevs.max() < 10:
                median_color = np.median(bg_pixels, axis=0).astype(np.uint8)
                img_np[ry0:ry1, rx0:rx1][masked_pixels] = median_color
                mask_np[ry0:ry1, rx0:rx1][masked_pixels] = 0

        remaining = int(np.count_nonzero(mask_np))

    if progress:
        progress(0.05, "preparing mask…")

    if remaining > 0:
        if progress:
            progress(0.5, "filling background…")
        async with phase("inference"), gpu_peak():
            img_np = await asyncio.to_thread(self._run_lama, img_np, mask_np)

    async with phase("postprocess"):
        result_img = Image.fromarray(img_np)
        buf = io.BytesIO()
        result_img.save(buf, format="PNG")
        if progress:
            progress(1.0, "filling background…")
        return buf.getvalue()
```

- [ ] **Step 4: Run the full lama test file**

Run: `pytest neko-server/tests/test_providers/test_lama.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/providers/inpainting/lama.py neko-server/tests/test_providers/test_lama.py
git commit -m "feat(lama): emit phase-checkpoint progress callbacks"
```

---

## Task 9: AOT phase-checkpoint progress

**Files:**
- Modify: `neko-server/neko/providers/inpainting/aot.py`
- Modify: `neko-server/tests/test_providers/test_aot.py`

- [ ] **Step 1: Append the failing progress test**

Append to `neko-server/tests/test_providers/test_aot.py`:

```python
@pytest.mark.asyncio
async def test_progress_emits_phase_checkpoints():
    import io as _io
    from unittest.mock import MagicMock
    import numpy as np
    from PIL import Image
    import torch

    from neko.providers.inpainting.aot import AOTProvider
    from neko.core.models import TextRegion
    from neko.core.enums import BlockType, RegionType

    p = AOTProvider(downloads=None)
    # Stub _model with a forward that returns the input image tensor untouched.
    def _fake_forward(img_t, mask_t):
        return img_t
    p._model = MagicMock(side_effect=_fake_forward)
    p._model.__call__ = _fake_forward

    region = TextRegion(
        bounding_box=(20.0, 20.0, 80.0, 80.0),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )
    img = Image.new("RGB", (200, 200), "white")
    buf = _io.BytesIO(); img.save(buf, format="PNG")

    events: list[tuple[float, str]] = []
    await p.inpaint(
        buf.getvalue(),
        [region],
        mask_data=None,
        progress=lambda f, m: events.append((f, m)),
    )

    fractions = [round(f, 4) for f, _ in events]
    messages = [m for _, m in events]
    assert fractions[0] == 0.0
    assert fractions[-1] == 1.0
    assert fractions == sorted(fractions)
    assert "preparing mask…" in messages
    assert "filling background…" in messages
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `pytest neko-server/tests/test_providers/test_aot.py::test_progress_emits_phase_checkpoints -v`
Expected: FAIL with `TypeError: inpaint() got an unexpected keyword argument 'progress'`.

- [ ] **Step 3: Add phase checkpoints to `AOTProvider.inpaint`**

Replace the `inpaint` method in `neko-server/neko/providers/inpainting/aot.py` with:

```python
async def inpaint(
    self,
    image: bytes,
    regions: list[TextRegion],
    mask_data: Any = None,
    *,
    progress=None,
) -> bytes:
    if progress:
        progress(0.0, "preparing mask…")

    async with phase("preprocess"):
        pil_img = Image.open(io.BytesIO(image)).convert("RGB")
        img_np = np.array(pil_img)
        h, w = img_np.shape[:2]

        seg_mask = mask_data if isinstance(mask_data, np.ndarray) and mask_data.shape == (h, w) else None

        mask_np = np.zeros((h, w), dtype=np.uint8)
        for region in regions:
            x0, y0, x1, y1 = (int(v) for v in region.bounding_box)
            x0 = max(0, x0); y0 = max(0, y0); x1 = min(w, x1); y1 = min(h, y1)
            if seg_mask is not None:
                mask_np[y0:y1, x0:x1] = np.where(seg_mask[y0:y1, x0:x1] > 127, 255, mask_np[y0:y1, x0:x1])
            else:
                mask_np[y0:y1, x0:x1] = 255

        if seg_mask is not None and np.count_nonzero(mask_np) > 0:
            kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
            mask_np = cv2.dilate(mask_np, kernel, iterations=2)

        if mask_np.max() == 0:
            buf = io.BytesIO()
            pil_img.save(buf, format="PNG")
            if progress:
                progress(1.0, "filling background…")
            return buf.getvalue()

        scale = min(1.0, self.MAX_SIDE / max(h, w))
        if scale < 1.0:
            new_w = max(1, int(round(w * scale)))
            new_h = max(1, int(round(h * scale)))
            img_resized = cv2.resize(img_np, (new_w, new_h), interpolation=cv2.INTER_AREA)
            mask_resized = cv2.resize(mask_np, (new_w, new_h), interpolation=cv2.INTER_NEAREST)
        else:
            img_resized = img_np
            mask_resized = mask_np
        h2, w2 = img_resized.shape[:2]

        pad_h = (self.PAD_MOD - (h2 % self.PAD_MOD)) % self.PAD_MOD
        pad_w = (self.PAD_MOD - (w2 % self.PAD_MOD)) % self.PAD_MOD
        if pad_h or pad_w:
            img_padded = cv2.copyMakeBorder(img_resized, 0, pad_h, 0, pad_w, cv2.BORDER_REFLECT)
            mask_padded = cv2.copyMakeBorder(mask_resized, 0, pad_h, 0, pad_w, cv2.BORDER_CONSTANT, value=0)
        else:
            img_padded = img_resized
            mask_padded = mask_resized

        if min(img_padded.shape[:2]) <= 64:
            raise ValueError(
                f"AOTProvider input too small after downscaling: "
                f"shape={img_padded.shape[:2]}; need min spatial dim > 64"
            )

        img_t = torch.from_numpy(img_padded).permute(2, 0, 1).unsqueeze(0).float()
        img_t = img_t / 127.5 - 1.0
        mask_t = torch.from_numpy(mask_padded).unsqueeze(0).unsqueeze(0).float() / 255.0
        mask_t = (mask_t >= 0.5).float()
        img_t = img_t.to(self._device)
        mask_t = mask_t.to(self._device)

        img_masked = img_t * (1 - mask_t)

    rec = current_recorder()
    if rec is not None:
        rec.record_extra("downscale_ratio", float(scale))

    if progress:
        progress(0.05, "preparing mask…")

    if progress:
        progress(0.5, "filling background…")
    async with phase("inference"), gpu_peak():
        def _forward() -> "torch.Tensor":
            with torch.no_grad():
                return self._model(img_masked, mask_t)
        pred = await asyncio.to_thread(_forward)

    async with phase("postprocess"):
        pred = pred.to(torch.float32)
        out_np = ((pred.squeeze(0).permute(1, 2, 0).cpu().numpy() + 1.0) * 127.5)
        out_np = np.clip(out_np, 0, 255).astype(np.uint8)
        out_np = out_np[:h2, :w2]

        if scale < 1.0:
            out_np = cv2.resize(out_np, (w, h), interpolation=cv2.INTER_LINEAR)

        mask_3 = (mask_np > 0)[..., None]
        composite = np.where(mask_3, out_np, img_np)

        result_img = Image.fromarray(composite)
        buf = io.BytesIO()
        result_img.save(buf, format="PNG")
        if progress:
            progress(1.0, "filling background…")
        return buf.getvalue()
```

- [ ] **Step 4: Run the full aot test file**

Run: `pytest neko-server/tests/test_providers/test_aot.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/providers/inpainting/aot.py neko-server/tests/test_providers/test_aot.py
git commit -m "feat(aot): emit phase-checkpoint progress callbacks"
```

---

## Task 10: NekoRenderer per-translation progress

**Files:**
- Modify: `neko-server/neko/providers/rendering/neko_renderer.py`
- Modify: `neko-server/tests/test_providers/test_neko_renderer.py`

- [ ] **Step 1: Append the failing progress test**

Append to `neko-server/tests/test_providers/test_neko_renderer.py`:

```python
@pytest.mark.asyncio
async def test_progress_emits_per_translation_fractions():
    import io as _io
    from PIL import Image
    from neko.providers.rendering.neko_renderer import NekoRenderer
    from neko.core.models import RecognizedText, TextRegion, TranslatedText
    from neko.core.enums import BlockType, RegionType

    r = NekoRenderer()
    await r.load()

    img = Image.new("RGB", (400, 300), "white")
    buf = _io.BytesIO(); img.save(buf, format="PNG")

    def _t(i):
        region = TextRegion(
            bounding_box=(10.0 + i * 80, 10.0, 80.0 + i * 80, 80.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=1.0,
        )
        return TranslatedText(
            original=RecognizedText(region=region, text="ja", confidence=1.0),
            translated_text=f"hi{i}",
        )

    translations = [_t(i) for i in range(3)]
    events: list[tuple[float, str]] = []

    await r.render(
        buf.getvalue(), translations,
        progress=lambda f, m: events.append((f, m)),
    )

    fractions = [round(f, 6) for f, _ in events]
    assert fractions[-1] == 1.0
    assert fractions == sorted(fractions)
    assert len(events) == 3
    for i, (frac, msg) in enumerate(events):
        assert msg == f"rendering text {i + 1} of 3"
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `pytest neko-server/tests/test_providers/test_neko_renderer.py::test_progress_emits_per_translation_fractions -v`
Expected: FAIL with `TypeError: render() got an unexpected keyword argument 'progress'`.

- [ ] **Step 3: Add per-translation progress to `NekoRenderer.render`**

Replace the `render` method in `neko-server/neko/providers/rendering/neko_renderer.py` with:

```python
async def render(
    self,
    image: bytes,
    translations: list[TranslatedText],
    overrides: list | None = None,
    *,
    progress=None,
) -> bytes:
    from neko.api.fonts import resolve_font_path
    from neko.core.models import TextOverride

    async with phase("preprocess"):
        override_map: dict[int, TextOverride] = {}
        if overrides:
            for o in overrides:
                if isinstance(o, TextOverride):
                    override_map[o.region_index] = o
                elif isinstance(o, dict):
                    override_map[o["region_index"]] = TextOverride(**o)

        img = Image.open(io.BytesIO(image)).convert("RGB")
        draw = ImageDraw.Draw(img)

    total = len(translations)
    async with phase("inference"):
        for i, t in enumerate(translations):
            override = override_map.get(i)
            text = (override.text if override and override.text is not None
                    else (t.translated_text or "")).strip()
            if not text:
                if progress and total:
                    progress((i + 1) / total, f"rendering text {i + 1} of {total}")
                continue
            region = t.original.region
            hints = region.font_hints
            bbox = region.bounding_box

            if override and override.font_family:
                font_path = resolve_font_path(override.font_family)
            else:
                font_path = self._resolved_font_path

            x0, y0, x1, y1 = bbox
            if override and override.offset_x:
                x0 += override.offset_x
                x1 += override.offset_x
            if override and override.offset_y:
                y0 += override.offset_y
                y1 += override.offset_y

            alignment = "center"
            if override and override.alignment:
                alignment = override.alignment

            if hints and hints.direction != "vertical":
                line_spacing_val = hints.line_spacing
            else:
                line_spacing_val = 1.1
            if override and override.line_spacing is not None:
                line_spacing_val = override.line_spacing

            fit = fit_text_to_box(
                text, (x0, y0, x1, y1), hints, font_path,
                font_size_override=override.font_size if override else None,
                line_spacing_override=line_spacing_val,
                alignment=alignment,
            )
            font = ImageFont.truetype(str(font_path), fit.font_size)

            cx = (x0 + x1) / 2
            cy = (y0 + y1) / 2

            total_h = len(fit.lines) * fit.line_height
            y = cy - total_h / 2

            if override and override.font_color:
                text_color = _hex_to_rgb(override.font_color)
            else:
                text_color = (0, 0, 0)

            stroke_width = max(1, int(round(fit.font_size * 0.08)))
            stroke_fill = (255, 255, 255)

            if override and override.stroke_color:
                stroke_fill = _hex_to_rgb(override.stroke_color)
            if override and override.stroke_width is not None:
                stroke_width = max(0, int(round(override.stroke_width)))

            for line in fit.lines:
                left, _, right, _ = font.getbbox(line)
                line_w = right - left

                if alignment == "left":
                    lx = x0 + max(2.0, min(x1 - x0, y1 - y0) * 0.05)
                elif alignment == "right":
                    lx = x1 - line_w - max(2.0, min(x1 - x0, y1 - y0) * 0.05)
                else:
                    lx = cx - line_w / 2

                draw.text(
                    (lx, y),
                    line,
                    font=font,
                    fill=text_color,
                    stroke_width=stroke_width,
                    stroke_fill=stroke_fill,
                )
                y += fit.line_height

            if progress and total:
                progress((i + 1) / total, f"rendering text {i + 1} of {total}")

    async with phase("postprocess"):
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
```

- [ ] **Step 4: Run the full neko-renderer test file**

Run: `pytest neko-server/tests/test_providers/test_neko_renderer.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/providers/rendering/neko_renderer.py neko-server/tests/test_providers/test_neko_renderer.py
git commit -m "feat(neko-renderer): emit per-translation progress callbacks"
```

---

## Task 11: Scheduler integration tests for non-DETECT stages

**Files:**
- Modify: `neko-server/tests/test_pipeline/test_scheduler.py`

- [ ] **Step 1: Inspect the existing scheduler test setup**

Run: `grep -n "MockOCR\|MockInpainter\|MockRenderer\|MockTranslator\|run_stage\|def test_detect_emits" neko-server/tests/test_pipeline/test_scheduler.py | head -30`

The existing detect-stage integration tests pattern is: build a `ProviderRegistry` populated with mocks from `conftest.py`, build a `PipelineScheduler` with an `EventBus`, subscribe to `stage_progress`, call `run_stage(page_id, stage)`, drain the queue. Re-use that exact setup; only the mock that emits progress changes per test.

- [ ] **Step 2: Add an OCR per-region integration test**

Append to `neko-server/tests/test_pipeline/test_scheduler.py` (use the file's existing helpers for building a populated session + scheduler — match whatever fixture name DETECT tests use; below assumes `_make_scheduler_with_session`):

```python
@pytest.mark.asyncio
async def test_run_stage_ocr_publishes_per_region_progress(monkeypatch):
    """OCR provider emits per-region progress → aggregator forwards as
    stage_progress events on the bus."""
    # Build the same scheduler/session fixture used by the DETECT tests in
    # this file. Replace MockOCR.recognize with a version that emits two
    # progress checkpoints.
    from neko.core.models import RecognizedText
    from tests.conftest import MockOCR

    async def _emit(self, image, regions, *, progress=None):
        if progress:
            progress(0.5, "reading text 1 of 2")
            progress(1.0, "reading text 2 of 2")
        return [RecognizedText(region=r, text="hi", confidence=1.0) for r in regions]

    monkeypatch.setattr(MockOCR, "recognize", _emit)

    scheduler, session, bus = _make_scheduler_with_session(stages_done=["detect"])
    queue = bus.subscribe("stage_progress")

    await scheduler.run_stage(session.id, PipelineStage.OCR)

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    fractions = [e["progress"] for e in events]
    messages = [e["message"] for e in events]
    assert any(abs(f - 0.5) < 1e-6 for f in fractions), events
    assert any(abs(f - 1.0) < 1e-6 for f in fractions), events
    assert "reading text 1 of 2" in messages
    assert "reading text 2 of 2" in messages
```

If the file's actual fixture has a different name (e.g. `_build_scheduler` or a `pytest.fixture` named `scheduler`), substitute it; the test body otherwise stands. The fixture must produce a `PipelineScheduler` with `event_bus` wired and a session whose `artifacts[PipelineStage.DETECT]` is populated.

- [ ] **Step 3: Add an INPAINT phase-checkpoint integration test**

Append:

```python
@pytest.mark.asyncio
async def test_run_stage_inpaint_publishes_phase_checkpoints(monkeypatch):
    from tests.conftest import MockInpainter

    async def _emit(self, image, regions, mask_data=None, *, progress=None):
        if progress:
            progress(0.0, "preparing mask…")
            progress(0.5, "filling background…")
            progress(1.0, "filling background…")
        return image

    monkeypatch.setattr(MockInpainter, "inpaint", _emit)

    scheduler, session, bus = _make_scheduler_with_session(stages_done=["detect"])
    queue = bus.subscribe("stage_progress")

    await scheduler.run_stage(session.id, PipelineStage.INPAINT)

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    messages = [e["message"] for e in events]
    fractions = [e["progress"] for e in events]
    assert "preparing mask…" in messages
    assert "filling background…" in messages
    assert any(abs(f - 1.0) < 1e-6 for f in fractions), events
```

- [ ] **Step 4: Run the full scheduler test file**

Run: `pytest neko-server/tests/test_pipeline/test_scheduler.py -v`
Expected: PASS. (If a fixture name needs adjusting, fix it and re-run.)

- [ ] **Step 5: Run the full server test suite to verify no regressions**

Run: `pytest neko-server/tests/ --ignore=neko-server/tests/test_providers/test_manga_ocr_integration.py --ignore=neko-server/tests/test_providers/test_paddle_ocr_vl_integration.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add neko-server/tests/test_pipeline/test_scheduler.py
git commit -m "test(scheduler): integration coverage for non-DETECT stage progress"
```

---

## Self-Review

**Spec coverage check:**
- Architecture (reuse aggregator, single-provider weights, scheduler builds for every stage) → Tasks 1 & 3. ✓
- Per-stage hook strategy table → Tasks 4-10. ✓
- No new types, abstract method signature change → Task 2. ✓
- Scheduler rename `detect_progress` → `primary_progress` → Task 3. ✓
- Message functions for OCR/TRANSLATE/INPAINT/RENDER → Task 1. ✓
- Testing: per-provider tests + scheduler integration → Tasks 4-11. ✓
- File map matches plan files. ✓
- Non-goals (no LaMa per-window, no artificial sub-batching, no frontend changes) → respected; tasks 8 & 11 explicitly use phase checkpoints. ✓

**Placeholder scan:** No "TBD"/"TODO"/vague handling clauses. Step 1 of Task 5 and Task 11 acknowledge fixture-name variation but give explicit substitution guidance.

**Type consistency:**
- `progress: ProgressCallback | None = None` used consistently (Task 2 base.py; matches Task 4-10 concrete impls — though concrete impls use `progress=None` without the type alias annotation, which is the existing project pattern shown in `manga_ocr.py:61`).
- `message_fn: MessageFn` consistent in Tasks 1 & 3.
- `stage_progress_config(stage, primary_name)` signature consistent in Tasks 1 & 3.
- `aggregator=agg` keyword in Task 3 matches existing `_run_detect_auxiliaries` signature.
- Aggregator constructor keyword `message_fn=` consistent in Task 1 (test updates) and Task 3 (scheduler call).
