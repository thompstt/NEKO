# Detect-stage live progress — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Publish weighted, throttled `stage_progress` SSE events from the detect stage and surface them as a live progress bar plus status line in the workspace's `PipelineRunningPanel`.

**Architecture:** A `StageProgressAggregator` on the server holds per-provider fractions, computes a weighted sum, and throttles publication to ~10 Hz. The three detect providers (`rtdetr-comic`, `ctd-segmenter`, `yuzumarker-font`) each accept an optional `progress` callback and emit at natural checkpoints (forward pass start/end for rtdetr, per-tile for ctd, per-K-regions for font). The client `pipelineStore` switches `stageProgress` from a bare number to a `{stage, fraction, message}` object; the `WorkspaceView` SSE handler routes the event in, and `PipelineRunningPanel` renders bar + message on the row whose stage matches.

**Tech Stack:** Python 3.11 + FastAPI + asyncio + sse-starlette + pytest on the server. React 19 + Zustand + Vitest + React Testing Library on the client. Event bus is the existing `neko/runtime/event_bus.py`.

**Reference spec:** `docs/superpowers/specs/2026-05-22-detect-progress-design.md`.

---

## File Structure

**Server (`neko-server/`)**

| File | Action | Responsibility |
|---|---|---|
| `neko/pipeline/stage_progress.py` | **create** | `StageProgressAggregator` class, `DETECT_WEIGHTS`, throttle constants. |
| `neko/providers/base.py` | modify | Extend `DetectorProvider.detect`, `SegmenterProvider.segment`, `FontDetectorProvider.detect_fonts` signatures with `progress: ProgressCallback \| None = None`. |
| `neko/providers/detection/rtdetr_detector.py` | modify | Accept `progress` kwarg; emit 0.05 / 0.40 / 1.0 at three checkpoints. |
| `neko/providers/detection/ctd_segmenter.py` | modify | Accept `progress` kwarg; emit per-tile in tiled path, 0.5/1.0 in single-pass path. |
| `neko/providers/detection/font_detector.py` | modify | Accept `progress` kwarg; emit every K=8 regions and always on the last. |
| `neko/pipeline/scheduler.py` | modify | Build aggregator in `run_stage` when `stage == DETECT`; thread callbacks through `_dispatch` and `_run_detect_auxiliaries`; call `mark_provider_done` on aux exception. |
| `tests/test_pipeline/test_stage_progress.py` | **create** | Unit tests for aggregator. |
| `tests/test_pipeline/test_scheduler.py` | modify | Integration test: end-to-end SSE emission with stub providers. |
| `tests/test_providers/test_rtdetr_detector.py` | modify | Assert progress callback invocations. |
| `tests/test_providers/test_ctd_segmenter.py` | modify | Same. |
| `tests/test_providers/test_font_detector.py` | modify | Same. |

**Client (`neko-web/`)**

| File | Action | Responsibility |
|---|---|---|
| `src/api/types.ts` | modify | Add `runId: string` to `stage_progress` variant. |
| `src/stores/pipelineStore.ts` | modify | `stageProgress` becomes `{stage, fraction, message} \| null`; `setStageProgress` takes the object; `completeStage` clears it when the stage matches. |
| `src/views/WorkspaceView.tsx` | modify | New `stage_progress` branch in the SSE `onEvent` handler. |
| `src/components/workspace/PipelineRunningPanel.tsx` | modify | `stageProgress` prop becomes the object; bar + message render only on the row whose stage matches. |
| `src/stores/__tests__/pipelineStore.test.ts` | modify | Cover new object shape. |
| `src/components/workspace/__tests__/PipelineRunningPanel.test.tsx` | **create** | RTL test for bar + message rendering. |

Provider tests already exist for some files; others may need to be created during the modify step — check before assuming.

---

## Task 1: Add `StageProgressAggregator` (skeleton + weighted aggregation)

**Files:**
- Create: `neko-server/neko/pipeline/stage_progress.py`
- Test: `neko-server/tests/test_pipeline/test_stage_progress.py`

- [ ] **Step 1: Write the failing test for weighted aggregation**

Create `neko-server/tests/test_pipeline/test_stage_progress.py`:

```python
"""Tests for StageProgressAggregator."""
from __future__ import annotations

import asyncio
import pytest

from neko.core.enums import PipelineStage
from neko.pipeline.stage_progress import StageProgressAggregator
from neko.runtime.event_bus import EventBus


@pytest.mark.asyncio
async def test_weighted_aggregation_publishes_sum() -> None:
    bus = EventBus()
    queue = bus.subscribe("stage_progress")

    async with StageProgressAggregator(
        stage=PipelineStage.DETECT,
        page_id="p1",
        run_id="r1",
        weights={"a": 0.5, "b": 0.5},
        event_bus=bus,
    ) as agg:
        cb_a = agg.make_provider_callback("a")
        cb_b = agg.make_provider_callback("b")
        cb_a(0.4, "phase-a")
        cb_b(0.8, "phase-b")
        # Drain throttled events
        await asyncio.sleep(0.2)

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    # At least one event with progress ~= 0.6 should appear.
    assert any(abs(e["progress"] - 0.6) < 1e-6 for e in events), events
```

- [ ] **Step 2: Run test, verify it fails**

```
cd neko-server && pytest tests/test_pipeline/test_stage_progress.py -v
```

Expected: ImportError or ModuleNotFoundError on `neko.pipeline.stage_progress`.

- [ ] **Step 3: Create the aggregator with minimal weighted aggregation**

Create `neko-server/neko/pipeline/stage_progress.py`:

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

THROTTLE_INTERVAL_S: float = 0.1

DETECT_WEIGHTS: dict[str, float] = {
    "rtdetr-comic": 0.33,
    "ctd-segmenter": 0.33,
    "yuzumarker-font": 0.34,
}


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
        event_bus: EventBus,
    ) -> None:
        self._stage = stage
        self._page_id = page_id
        self._run_id = run_id
        # Will be renormalized in a later task; for now, accept as-is.
        self._weights = dict(weights)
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
            asyncio.create_task(self._publish())
        return cb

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
                "message": self._last_message,
            },
        )
```

- [ ] **Step 4: Run test, verify it passes**

```
cd neko-server && pytest tests/test_pipeline/test_stage_progress.py -v
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/pipeline/stage_progress.py neko-server/tests/test_pipeline/test_stage_progress.py
git commit -m "feat(progress): add StageProgressAggregator skeleton with weighted sum"
```

---

## Task 2: Throttle aggregator publishes to 10 Hz

**Files:**
- Modify: `neko-server/neko/pipeline/stage_progress.py`
- Modify: `neko-server/tests/test_pipeline/test_stage_progress.py`

- [ ] **Step 1: Add failing throttle test**

Append to `tests/test_pipeline/test_stage_progress.py`:

```python
@pytest.mark.asyncio
async def test_throttle_coalesces_bursts() -> None:
    bus = EventBus()
    queue = bus.subscribe("stage_progress")

    async with StageProgressAggregator(
        stage=PipelineStage.DETECT,
        page_id="p1",
        run_id="r1",
        weights={"a": 1.0},
        event_bus=bus,
    ) as agg:
        cb = agg.make_provider_callback("a")
        for i in range(50):
            cb(i / 100, "msg")  # 50 rapid-fire calls
        await asyncio.sleep(0.25)  # let trailing publish fire

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    # Head publish + at most one trailing publish in the 250 ms window.
    assert 1 <= len(events) <= 2, f"expected 1-2 events, got {len(events)}"
```

- [ ] **Step 2: Run test, verify it fails**

```
cd neko-server && pytest tests/test_pipeline/test_stage_progress.py::test_throttle_coalesces_bursts -v
```

Expected: FAIL — should produce many events without throttling.

- [ ] **Step 3: Add throttling**

Modify `make_provider_callback` and add throttle logic. Replace the `make_provider_callback` method and `_publish` method in `stage_progress.py`:

```python
    def make_provider_callback(self, provider_name: str) -> ProviderCallback:
        def cb(fraction: float, message: str) -> None:
            if provider_name not in self._fractions:
                return
            self._fractions[provider_name] = max(0.0, min(1.0, fraction))
            self._last_message = message
            self._schedule_publish()
        return cb

    def _schedule_publish(self) -> None:
        now = time.monotonic()
        terminal = self._aggregate() >= 1.0 - 1e-9
        if terminal or now - self._last_emit_at >= THROTTLE_INTERVAL_S:
            # Head publish (immediate) — also cancel any pending trailing publish.
            if self._pending_task is not None and not self._pending_task.done():
                self._pending_task.cancel()
                self._pending_task = None
            self._last_emit_at = now
            asyncio.create_task(self._publish())
        else:
            # Schedule (or replace) the trailing publish.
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
```

- [ ] **Step 4: Run test, verify it passes**

```
cd neko-server && pytest tests/test_pipeline/test_stage_progress.py -v
```

Expected: PASS for both tests.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/pipeline/stage_progress.py neko-server/tests/test_pipeline/test_stage_progress.py
git commit -m "feat(progress): throttle aggregator publishes to 10 Hz with trailing flush"
```

---

## Task 3: Weight renormalization for absent providers

**Files:**
- Modify: `neko-server/neko/pipeline/stage_progress.py`
- Modify: `neko-server/tests/test_pipeline/test_stage_progress.py`

- [ ] **Step 1: Add failing test**

Append to `tests/test_pipeline/test_stage_progress.py`:

```python
@pytest.mark.asyncio
async def test_renormalize_when_provider_absent() -> None:
    """If a weight is declared but no callback is ever registered, the bar
    should still reach 1.0 when the present subset all hit 1.0."""
    bus = EventBus()
    queue = bus.subscribe("stage_progress")

    async with StageProgressAggregator(
        stage=PipelineStage.DETECT,
        page_id="p1",
        run_id="r1",
        weights={"a": 0.33, "b": 0.33, "c": 0.34},
        present_providers={"a", "b"},  # c is absent
        event_bus=bus,
    ) as agg:
        cb_a = agg.make_provider_callback("a")
        cb_b = agg.make_provider_callback("b")
        cb_a(1.0, "a-done")
        cb_b(1.0, "b-done")
        await asyncio.sleep(0.2)

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    assert any(abs(e["progress"] - 1.0) < 1e-6 for e in events), events
```

- [ ] **Step 2: Run test, verify it fails**

```
cd neko-server && pytest tests/test_pipeline/test_stage_progress.py::test_renormalize_when_provider_absent -v
```

Expected: FAIL on the `present_providers` kwarg or because total tops out at ~0.66.

- [ ] **Step 3: Implement renormalization**

Modify `StageProgressAggregator.__init__` in `stage_progress.py`:

```python
    def __init__(
        self,
        *,
        stage: PipelineStage,
        page_id: str,
        run_id: str,
        weights: dict[str, float],
        event_bus: EventBus,
        present_providers: set[str] | None = None,
    ) -> None:
        self._stage = stage
        self._page_id = page_id
        self._run_id = run_id
        # Restrict to providers that are actually present, then renormalize.
        if present_providers is None:
            present_providers = set(weights)
        restricted = {p: w for p, w in weights.items() if p in present_providers}
        total = sum(restricted.values())
        if total <= 0:
            # Edge case: no providers present at all — treat as a no-op publisher.
            self._weights: dict[str, float] = {}
        else:
            self._weights = {p: w / total for p, w in restricted.items()}
        self._event_bus = event_bus
        self._fractions = {p: 0.0 for p in self._weights}
        self._last_message: str = ""
        self._last_emit_at: float = 0.0
        self._pending_task: asyncio.Task | None = None
```

- [ ] **Step 4: Run test, verify it passes**

```
cd neko-server && pytest tests/test_pipeline/test_stage_progress.py -v
```

Expected: all three tests pass.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/pipeline/stage_progress.py neko-server/tests/test_pipeline/test_stage_progress.py
git commit -m "feat(progress): renormalize weights over present-only providers"
```

---

## Task 4: Message progression rule

**Files:**
- Modify: `neko-server/neko/pipeline/stage_progress.py`
- Modify: `neko-server/tests/test_pipeline/test_stage_progress.py`

- [ ] **Step 1: Add failing test**

Append to `tests/test_pipeline/test_stage_progress.py`:

```python
@pytest.mark.asyncio
async def test_message_transitions_from_primary_to_aux() -> None:
    bus = EventBus()
    queue = bus.subscribe("stage_progress")

    async with StageProgressAggregator(
        stage=PipelineStage.DETECT,
        page_id="p1",
        run_id="r1",
        weights={"rtdetr-comic": 0.33, "ctd-segmenter": 0.33, "yuzumarker-font": 0.34},
        event_bus=bus,
    ) as agg:
        cb_p = agg.make_provider_callback("rtdetr-comic")
        cb_s = agg.make_provider_callback("ctd-segmenter")

        cb_p(0.5, "ignored")  # primary in progress; aux still at 0
        await asyncio.sleep(0.15)
        cb_p(1.0, "ignored")  # primary done
        cb_s(0.5, "ignored")  # aux in progress
        await asyncio.sleep(0.15)

    events = list(queue._queue)  # type: ignore[attr-defined]
    msgs = [e["message"] for e in events]
    assert "detecting bubbles…" in msgs, msgs
    assert "segmenting & reading fonts…" in msgs, msgs
```

- [ ] **Step 2: Run test, verify it fails**

```
cd neko-server && pytest tests/test_pipeline/test_stage_progress.py::test_message_transitions_from_primary_to_aux -v
```

Expected: FAIL — messages will be the provider-supplied strings.

- [ ] **Step 3: Override message in the aggregator**

In `stage_progress.py`, replace `_publish` to compute the message:

```python
    def _compute_message(self) -> str:
        primary_done = self._fractions.get("rtdetr-comic", 1.0) >= 1.0 - 1e-9
        aux_active = any(
            0 < self._fractions.get(p, 0.0) < 1.0
            for p in ("ctd-segmenter", "yuzumarker-font")
        )
        if not primary_done:
            return "detecting bubbles…"
        if aux_active:
            return "segmenting & reading fonts…"
        return "segmenting & reading fonts…"  # tail end before terminal

    async def _publish(self) -> None:
        await self._event_bus.publish(
            "stage_progress",
            {
                "stage": self._stage.value,
                "page_id": self._page_id,
                "run_id": self._run_id,
                "progress": self._aggregate(),
                "message": self._compute_message(),
            },
        )
```

The provider-supplied `message` argument to the callback is now ignored by the publisher — keep accepting it so the existing callback signature `(frac, msg)` is unchanged.

- [ ] **Step 4: Run test, verify it passes**

```
cd neko-server && pytest tests/test_pipeline/test_stage_progress.py -v
```

Expected: all four tests pass.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/pipeline/stage_progress.py neko-server/tests/test_pipeline/test_stage_progress.py
git commit -m "feat(progress): aggregator-computed message based on which providers are active"
```

---

## Task 5: `mark_provider_done` for aux failures

**Files:**
- Modify: `neko-server/neko/pipeline/stage_progress.py`
- Modify: `neko-server/tests/test_pipeline/test_stage_progress.py`

- [ ] **Step 1: Add failing test**

Append to `tests/test_pipeline/test_stage_progress.py`:

```python
@pytest.mark.asyncio
async def test_mark_provider_done_forces_terminal() -> None:
    """If an aux raises, scheduler calls mark_provider_done so the bar
    still reaches 1.0 instead of stalling at 0.67."""
    bus = EventBus()
    queue = bus.subscribe("stage_progress")

    async with StageProgressAggregator(
        stage=PipelineStage.DETECT,
        page_id="p1",
        run_id="r1",
        weights={"a": 0.5, "b": 0.5},
        event_bus=bus,
    ) as agg:
        cb_a = agg.make_provider_callback("a")
        cb_a(1.0, "a-done")
        # b never reports; simulate aux failure
        agg.mark_provider_done("b")
        await asyncio.sleep(0.2)

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    assert any(abs(e["progress"] - 1.0) < 1e-6 for e in events), events
```

- [ ] **Step 2: Run test, verify it fails**

```
cd neko-server && pytest tests/test_pipeline/test_stage_progress.py::test_mark_provider_done_forces_terminal -v
```

Expected: FAIL — no such method.

- [ ] **Step 3: Add `mark_provider_done`**

Add to `StageProgressAggregator` in `stage_progress.py`:

```python
    def mark_provider_done(self, provider_name: str) -> None:
        if provider_name not in self._fractions:
            return
        self._fractions[provider_name] = 1.0
        self._schedule_publish()
```

- [ ] **Step 4: Run test, verify it passes**

```
cd neko-server && pytest tests/test_pipeline/test_stage_progress.py -v
```

Expected: all five tests pass.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/pipeline/stage_progress.py neko-server/tests/test_pipeline/test_stage_progress.py
git commit -m "feat(progress): mark_provider_done to advance bar when an aux fails"
```

---

## Task 6: Extend provider base signatures with `progress=None`

**Files:**
- Modify: `neko-server/neko/providers/base.py`

- [ ] **Step 1: Update the three relevant abstract methods**

Modify `neko-server/neko/providers/base.py`. Replace the existing abstract methods to add `progress`:

```python
class DetectorProvider(BaseProvider):
    @abstractmethod
    async def detect(
        self,
        image: bytes,
        *,
        progress: ProgressCallback | None = None,
    ) -> DetectionResult: ...


class SegmenterProvider(BaseProvider):
    @abstractmethod
    async def segment(
        self,
        image: bytes,
        *,
        progress: ProgressCallback | None = None,
    ) -> np.ndarray: ...


class FontDetectorProvider(BaseProvider):
    @abstractmethod
    async def detect_fonts(
        self,
        image: bytes,
        regions: list[TextRegion],
        *,
        progress: ProgressCallback | None = None,
    ) -> list[FontHints]: ...
```

`ProgressCallback` is already declared at line 11 — no new import needed.

- [ ] **Step 2: Run full server test suite**

```
cd neko-server && pytest -x
```

Expected: PASS — adding a keyword-only arg with default doesn't break existing call sites or concrete provider implementations (Python ABCs don't enforce keyword-only signatures).

- [ ] **Step 3: Commit**

```bash
git add neko-server/neko/providers/base.py
git commit -m "refactor(providers): extend detect/segment/detect_fonts with progress kwarg"
```

---

## Task 7: Instrument `rtdetr-comic` with progress checkpoints

**Files:**
- Modify: `neko-server/neko/providers/detection/rtdetr_detector.py`
- Modify: `neko-server/tests/test_providers/test_rtdetr_detector.py` (or create if absent)

**Background:** The existing test file `tests/test_providers/test_rtdetr_detector.py` uses pytest-class style and tests helpers (`_postprocess`, `CLASS_MAP`) without spinning up a real ONNX session. We follow the same pattern: stub `_session` and `_preprocess` so we can drive `detect()` end-to-end through the three checkpoint emissions.

- [ ] **Step 1: Inspect the existing rtdetr detect method**

Read `neko-server/neko/providers/detection/rtdetr_detector.py:69-95` (the `detect` method) to confirm the structure — three `async with phase("preprocess"|"inference"|"postprocess")` blocks. The three progress checkpoints attach to the boundaries of these blocks.

- [ ] **Step 2: Write the failing test**

Append to `neko-server/tests/test_providers/test_rtdetr_detector.py`:

```python
from unittest.mock import MagicMock

import numpy as np
import pytest


class TestRTDETRProgress:
    @pytest.mark.asyncio
    async def test_detect_emits_three_checkpoints(self, monkeypatch):
        detector = RTDETRDetector(downloads=None)

        # Stub preprocess: returns (input_tensor, scale_w, scale_h) — match the
        # actual return shape used by the real _preprocess in the file. Inspect
        # rtdetr_detector.py to see exactly what _preprocess returns and adjust.
        # The point is the test does not depend on real image decoding.
        fake_tensor = np.zeros((1, 3, 640, 640), dtype=np.float32)
        monkeypatch.setattr(detector, "_preprocess", lambda *a, **k: (fake_tensor, 1.0, 1.0))

        # Stub the ONNX session.
        class FakeSession:
            def run(self, outputs, feeds):
                # rtdetr returns boxes, scores, labels — provide zero-result arrays.
                boxes = np.zeros((0, 4), dtype=np.float32)
                scores = np.zeros((0,), dtype=np.float32)
                labels = np.zeros((0,), dtype=np.int64)
                return [boxes, scores, labels]
            def get_inputs(self):
                class _I:
                    name = "input"
                return [_I()]
        detector._session = FakeSession()

        # Patch PIL Image.open so the bytes don't need to be a real PNG.
        from PIL import Image
        monkeypatch.setattr(
            "neko.providers.detection.rtdetr_detector.Image.open",
            lambda *a, **k: Image.new("RGB", (640, 640)),
        )

        cb = MagicMock()
        await detector.detect(b"unused", progress=cb)

        fractions = [c[0][0] for c in cb.call_args_list]
        assert fractions == [pytest.approx(0.05), pytest.approx(0.40), pytest.approx(1.0)], fractions
```

> **Implementer note:** the exact `_preprocess` return shape and the exact list of session outputs (boxes/scores/labels vs. a different ordering) depend on the current implementation. Read `rtdetr_detector.py:69-95` first and adapt the stubs to match what the real `detect` consumes. The key assertion is the three fractions.

- [ ] **Step 3: Run test, verify it fails**

```
cd neko-server && pytest tests/test_providers/test_rtdetr_detector.py -v
```

Expected: FAIL — `progress` kwarg unexpected or callback never invoked.

- [ ] **Step 4: Instrument the detector**

In `neko-server/neko/providers/detection/rtdetr_detector.py`, modify the `detect` method (find it with `grep -n "async def detect" neko-server/neko/providers/detection/rtdetr_detector.py`). Add `progress` to the signature and emit at the three checkpoints. Pseudo-shape:

```python
async def detect(
    self,
    image: bytes,
    *,
    progress: ProgressCallback | None = None,
) -> DetectionResult:
    if progress:
        progress(0.05, "decode")
    # ... existing decode + preprocess code ...

    if progress:
        progress(0.40, "forward")
    # ... existing ONNX forward pass ...

    # ... existing postprocess code ...
    if progress:
        progress(1.0, "postprocess")
    return result
```

Add `from neko.providers.base import ProgressCallback` if not already imported. Place the three `progress(...)` calls at the boundaries of the existing `async with phase(...)` blocks — `0.05` before/inside `preprocess`, `0.40` immediately after the `inference` phase block exits, `1.0` at the end of `postprocess`.

- [ ] **Step 5: Run test, verify it passes**

```
cd neko-server && pytest tests/test_providers/test_rtdetr_detector.py -v
```

Expected: PASS.

- [ ] **Step 6: Run the broader provider test suite to confirm no regression**

```
cd neko-server && pytest tests/test_providers/ -v
```

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add neko-server/neko/providers/detection/rtdetr_detector.py neko-server/tests/test_providers/test_rtdetr_detector.py
git commit -m "feat(detect): rtdetr-comic emits three progress checkpoints"
```

---

## Task 8: Instrument `ctd-segmenter` (tiled + single-pass)

**Files:**
- Modify: `neko-server/neko/providers/detection/ctd_segmenter.py`
- Modify: `neko-server/tests/test_providers/test_ctd_segmenter.py` (or create)

- [ ] **Step 1: Write the failing test for tiled path**

Add to `neko-server/tests/test_providers/test_ctd_segmenter.py`:

```python
"""Progress callback tests for CTDSegmenter."""
from __future__ import annotations

from unittest.mock import MagicMock

import numpy as np
import pytest

from neko.providers.detection.ctd_segmenter import CTDSegmenter


def test_tiled_inference_emits_per_tile_progress(monkeypatch) -> None:
    """Tiled path emits progress(i/N, ...) after each tile."""
    segmenter = CTDSegmenter(downloads=None, tiled=True, tile_overlap=0)

    # Stub the ONNX session so each tile run returns a zero-filled seg map.
    class FakeSession:
        def run(self, outputs, feeds):
            return [np.zeros((1, 1, 1024, 1024), dtype=np.float32)]
        def get_inputs(self):
            class _I:
                name = "input"
            return [_I()]
    segmenter._session = FakeSession()

    from PIL import Image
    pil_img = Image.new("RGB", (2048, 2048), color=(0, 0, 0))

    cb = MagicMock()
    segmenter._tiled_inference(pil_img, "input", progress=cb)

    # 2048x2048 with INPUT_SIZE=1024 and overlap=0 yields 4 tiles.
    fractions = [c[0][0] for c in cb.call_args_list]
    assert fractions == [0.25, 0.5, 0.75, 1.0], fractions
```

- [ ] **Step 2: Run test, verify it fails**

```
cd neko-server && pytest tests/test_providers/test_ctd_segmenter.py::test_tiled_inference_emits_per_tile_progress -v
```

Expected: FAIL — `_tiled_inference` has no `progress` parameter.

- [ ] **Step 3: Instrument the tiled path**

In `neko-server/neko/providers/detection/ctd_segmenter.py`, modify `_tiled_inference` (line 103) to accept and emit progress:

```python
def _tiled_inference(
    self,
    pil_img: Image.Image,
    input_name: str,
    progress: "ProgressCallback | None" = None,
) -> np.ndarray:
    page = np.array(pil_img)
    h, w, _ = page.shape

    xs = _tile_positions(w, INPUT_SIZE, self._tile_overlap)
    ys = _tile_positions(h, INPUT_SIZE, self._tile_overlap)
    n_tiles = len(xs) * len(ys)

    pad_h = max(0, ys[-1] + INPUT_SIZE - h)
    pad_w = max(0, xs[-1] + INPUT_SIZE - w)
    if pad_h or pad_w:
        padded = np.zeros((h + pad_h, w + pad_w, 3), dtype=np.uint8)
        padded[:h, :w] = page
    else:
        padded = page

    prob = np.zeros((h, w), dtype=np.float32)
    i = 0
    for y in ys:
        for x in xs:
            tile = padded[y : y + INPUT_SIZE, x : x + INPUT_SIZE]
            arr = tile.astype(np.float32) / 255.0
            tensor = np.expand_dims(arr.transpose(2, 0, 1), axis=0)
            seg = self._session.run(["seg"], {input_name: tensor})[0][0, 0]
            seg = np.clip(seg, 0.0, 1.0)
            ye = min(y + INPUT_SIZE, h)
            xe = min(x + INPUT_SIZE, w)
            prob[y:ye, x:xe] = np.maximum(prob[y:ye, x:xe], seg[: ye - y, : xe - x])
            i += 1
            if progress:
                progress(i / n_tiles, f"tile {i}/{n_tiles}")

    return (prob * 255).astype(np.uint8)
```

Add `from neko.providers.base import ProgressCallback` at the top if needed (already imported indirectly is fine — use a forward reference string as above to avoid import cycles).

Now thread `progress` through the public `segment` method. Replace the existing `segment` (around line 60) so it accepts the kwarg and passes it down:

```python
async def segment(
    self,
    image: bytes,
    *,
    progress: ProgressCallback | None = None,
) -> np.ndarray:
    # ... existing setup code ...

    if self._tiled:
        async with phase("inference"), gpu_peak():
            prob = await asyncio.to_thread(
                self._tiled_inference, pil_img, input_name, progress,
            )
        async with phase("postprocess"):
            return self._finalize_mask(prob)

    # Single-pass path:
    async with phase("preprocess"):
        # ... existing ...

    async with phase("inference"), gpu_peak():
        # ... existing ...
        if progress:
            progress(0.5, "forward")

    async with phase("postprocess"):
        result = self._postprocess(...)
        if progress:
            progress(1.0, "fused")
        return result
```

(Adjust the exact line positions in the single-pass path to wrap around the existing `_postprocess` call. The two checkpoints are 0.5 immediately after the ONNX `_session.run` returns and 1.0 right before the final `return`.)

- [ ] **Step 4: Run test, verify it passes**

```
cd neko-server && pytest tests/test_providers/test_ctd_segmenter.py -v
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/providers/detection/ctd_segmenter.py neko-server/tests/test_providers/test_ctd_segmenter.py
git commit -m "feat(detect): ctd-segmenter emits per-tile + single-pass progress"
```

---

## Task 9: Instrument `yuzumarker-font` (three checkpoints)

**Background:** `FontDetector.detect_fonts` (in `neko-server/neko/providers/detection/font_detector.py`, line 130) **does not** iterate per region — it builds one batched tensor across all regions and runs the ONNX model once. So per-region progress doesn't fit. The three natural checkpoints are `preprocess` (batch built), `inference` (batched ONNX run done), and `postprocess` (per-row decode loop done).

The class is named `FontDetector` (not `YuzuMarkerFontDetector` despite the docstring) — verify with `grep -n "^class " neko-server/neko/providers/detection/font_detector.py` before writing the test import.

**Files:**
- Modify: `neko-server/neko/providers/detection/font_detector.py`
- Modify: `neko-server/tests/test_providers/test_font_detector.py`

- [ ] **Step 1: Write the failing test**

Append to `neko-server/tests/test_providers/test_font_detector.py` (the file already exists with helper-level tests; add a new test class):

```python
from unittest.mock import MagicMock

import pytest

from neko.providers.detection.font_detector import FontDetector


class TestFontDetectorProgress:
    @pytest.mark.asyncio
    async def test_detect_fonts_emits_three_checkpoints(self, monkeypatch):
        detector = FontDetector(downloads=None)

        # Stub _preprocess so we don't decode real image bytes / require a session.
        fake_batch = np.zeros((2, 3, FONT_INPUT_SIZE, FONT_INPUT_SIZE), dtype=np.float32)
        monkeypatch.setattr(
            detector, "_preprocess",
            lambda pil_img, regions: (fake_batch, [10.0, 20.0]),
        )

        # Stub the session.run to return a (B, OUTPUT_DIM) row of zeros.
        class FakeSession:
            def run(self, outputs, feeds):
                return [np.zeros((2, OUTPUT_DIM), dtype=np.float32)]
            def get_inputs(self):
                class _I:
                    name = "input"
                return [_I()]
        detector._session = FakeSession()

        # Build 2 stub regions (TextRegion construction — match the existing API
        # used by other tests; see e.g. test_postprocess in test_rtdetr_detector.py).
        from neko.core.models import TextRegion
        from neko.core.enums import RegionType, BlockType
        regions = [
            TextRegion(
                bounding_box=(0, 0, 10, 10),
                region_type=RegionType.BUBBLE,
                block_type=BlockType.TEXT,
                confidence=1.0,
            ),
            TextRegion(
                bounding_box=(20, 20, 40, 40),
                region_type=RegionType.BUBBLE,
                block_type=BlockType.TEXT,
                confidence=1.0,
            ),
        ]

        cb = MagicMock()
        # The image bytes are unused once _preprocess is stubbed, but Image.open
        # is still called — patch out PIL.Image.open in font_detector's namespace.
        monkeypatch.setattr(
            "neko.providers.detection.font_detector.Image.open",
            lambda *args, **kwargs: __import__("PIL.Image", fromlist=["Image"]).Image.new("RGB", (1, 1)),
        )

        await detector.detect_fonts(b"unused", regions, progress=cb)

        fractions = [c[0][0] for c in cb.call_args_list]
        assert fractions == [pytest.approx(0.30), pytest.approx(0.90), pytest.approx(1.0)], fractions
```

Add `import numpy as np` at the top of the file if not already there. `FONT_INPUT_SIZE` and `OUTPUT_DIM` are already imported by the existing tests.

> **Implementer note:** the existing test file imports `FontDetector, FONT_INPUT_SIZE, OUTPUT_DIM, _sigmoid, _decode_regression, _clamp_color` from the module. If the import lines need extending, just add `import numpy as np` and a single new `import pytest` import if missing.

- [ ] **Step 2: Run test, verify it fails**

```
cd neko-server && pytest tests/test_providers/test_font_detector.py::TestFontDetectorProgress -v
```

Expected: FAIL — `progress` kwarg unknown.

- [ ] **Step 3: Instrument the three checkpoints**

In `neko-server/neko/providers/detection/font_detector.py`, modify `detect_fonts` (line 130). Replace it with:

```python
async def detect_fonts(
    self,
    image: bytes,
    regions: list[TextRegion],
    *,
    progress: ProgressCallback | None = None,
) -> list[FontHints]:
    if not regions:
        return []

    async with phase("preprocess"):
        pil_img = Image.open(io.BytesIO(image)).convert("RGB")
        batch, crop_widths = self._preprocess(pil_img, regions)
        input_name = self._session.get_inputs()[0].name
    if progress:
        progress(0.30, "preprocess")

    async with phase("inference"):
        raw_output = await asyncio.to_thread(
            self._session.run, None, {input_name: batch},
        )
        output = raw_output[0]  # (B, 6162)
    if progress:
        progress(0.90, "inference")

    async with phase("postprocess"):
        results: list[FontHints] = []
        for i in range(len(regions)):
            row = output[i]
            direction_logits = row[DIRECTION_OFFSET:REGRESSION_OFFSET]
            regression_raw = row[REGRESSION_OFFSET:]
            hints = _decode_regression(regression_raw, crop_widths[i], direction_logits)
            results.append(hints)
    if progress:
        progress(1.0, "postprocess")

    return results
```

Add to the top of the file: `from neko.providers.base import ProgressCallback`.

- [ ] **Step 4: Run test, verify it passes**

```
cd neko-server && pytest tests/test_providers/test_font_detector.py -v
```

Expected: PASS (including all pre-existing tests).

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/providers/detection/font_detector.py neko-server/tests/test_providers/test_font_detector.py
git commit -m "feat(detect): yuzumarker-font emits three progress checkpoints"
```

---

## Task 10: Scheduler wires aggregator into detect

**Files:**
- Modify: `neko-server/neko/pipeline/scheduler.py`
- Modify: `neko-server/tests/test_pipeline/test_scheduler.py`

This task is the integration step that lights up the whole flow.

- [ ] **Step 1: Write the failing integration test**

Add to `neko-server/tests/test_pipeline/test_scheduler.py`:

```python
@pytest.mark.asyncio
async def test_detect_stage_publishes_stage_progress_events(
    scheduler_with_stub_detect_providers,  # fixture: see existing tests for the pattern
):
    """Stub providers emit a few progress values; scheduler.run_stage(DETECT)
    surfaces at least 2 stage_progress events ending at progress=1.0 and a
    terminal stage_completed."""
    sched, bus, page_id = scheduler_with_stub_detect_providers

    queue = bus.subscribe(None)  # subscribe to all events

    await sched.run_stage(page_id, PipelineStage.DETECT)
    await asyncio.sleep(0.2)  # let throttled trailing publish drain

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    progress_events = [e for e in events if e["type"] == "stage_progress"]
    completed_events = [e for e in events if e["type"] == "stage_completed"]

    assert len(progress_events) >= 2, progress_events
    fractions = [e["progress"] for e in progress_events]
    assert fractions == sorted(fractions), "progress should be monotone"
    assert abs(progress_events[-1]["progress"] - 1.0) < 1e-6
    assert len(completed_events) == 1
```

> **Implementer note:** The `scheduler_with_stub_detect_providers` fixture is named to follow the existing test conventions — check `tests/test_pipeline/test_scheduler.py` for the equivalent setup pattern (look for fixtures that build a scheduler with stub providers). If no such fixture exists, build one inline using `MagicMock` providers whose `detect` / `segment` / `detect_fonts` await briefly and call `progress(...)` a couple of times each.

- [ ] **Step 2: Run test, verify it fails**

```
cd neko-server && pytest tests/test_pipeline/test_scheduler.py::test_detect_stage_publishes_stage_progress_events -v
```

Expected: FAIL — no `stage_progress` events emitted.

- [ ] **Step 3: Wire the aggregator into `run_stage`**

In `neko-server/neko/pipeline/scheduler.py`, modify `run_stage` (starting at line 358). At the top of `run_stage`, after the `provider_progress` closure (line 367-369), build the aggregator if the stage is DETECT:

```python
from neko.pipeline.stage_progress import (
    StageProgressAggregator,
    DETECT_WEIGHTS,
)


# inside run_stage, after the existing provider_progress closure:
detect_agg: StageProgressAggregator | None = None
if stage == PipelineStage.DETECT and self._event_bus is not None:
    present = {provider.name}  # primary
    auxiliaries = self._registry.get_auxiliaries(PipelineStage.DETECT)
    for aux in auxiliaries:
        present.add(aux.name)
    detect_agg = StageProgressAggregator(
        stage=stage,
        page_id=page_id,
        run_id=run_id,
        weights=DETECT_WEIGHTS,
        event_bus=self._event_bus,
        present_providers=present,
    )
```

Then wrap the existing semaphore + dispatch + aux-fan-out block in `async with detect_agg or _NullContext():` so cleanup runs. The cleanest shape:

```python
async def _run_stage_body():
    # ... the existing try block contents starting at line 388 ...
    # When `stage == DETECT`, pass the primary callback into _dispatch
    # and the aux callbacks into _run_detect_auxiliaries via aggregator.

if detect_agg is not None:
    async with detect_agg:
        return await _run_stage_body()
else:
    return await _run_stage_body()
```

Implementers can keep the existing imperative shape and call `await detect_agg.__aexit__(None, None, None)` in the `finally` instead — whichever is cleaner. The important thing is that the aggregator's `__aexit__` runs even on error.

Pass the primary callback through `_dispatch` — modify `_dispatch` (around line 264-292) so the DETECT branch calls `provider.detect(image, progress=detect_progress_cb)` when the callback is provided. The cleanest path is to extend `_dispatch`'s signature with `progress: ProgressCallback | None = None` and thread it only into the DETECT branch.

Pass the aux callbacks into `_run_detect_auxiliaries`. Modify `_run_detect_auxiliaries` (line 295) to accept an optional aggregator:

```python
async def _run_detect_auxiliaries(
    self,
    result: DetectionResult,
    image: bytes,
    auxiliaries: list,
    page_id: str,
    aggregator: StageProgressAggregator | None = None,
) -> DetectionResult:
    # ... existing segmenter/font_detector identification ...
    tasks: list[asyncio.Task] = []
    if segmenter:
        cb = aggregator.make_provider_callback(segmenter.name) if aggregator else None
        tasks.append(asyncio.create_task(
            self._run_auxiliary_segment(segmenter, image, page_id, progress=cb)
        ))
    if font_detector:
        cb = aggregator.make_provider_callback(font_detector.name) if aggregator else None
        tasks.append(asyncio.create_task(
            self._run_auxiliary_font(font_detector, image, result.regions, page_id, progress=cb)
        ))
    # ... existing gather and exception handling ...

    # On aux exception, mark the provider done so the bar still reaches 1.0
    for aux_result, aux in zip(aux_results, [segmenter, font_detector]):
        if isinstance(aux_result, Exception):
            log.warning("Auxiliary provider failed: %s", aux_result)
            if aggregator and aux is not None:
                aggregator.mark_provider_done(aux.name)
            continue
        # ... existing mask/regions handling ...
```

Also extend `_run_auxiliary_segment` and `_run_auxiliary_font` (lines 160, 168) to thread the `progress` kwarg into the underlying provider call.

In the call site within `run_stage`, pass the aggregator:

```python
if stage == PipelineStage.DETECT:
    # ... existing code ...
    result = await self._run_detect_auxiliaries(
        result, session.image, auxiliaries, page_id, aggregator=detect_agg,
    )
```

- [ ] **Step 4: Run the test, verify it passes**

```
cd neko-server && pytest tests/test_pipeline/test_scheduler.py::test_detect_stage_publishes_stage_progress_events -v
```

Expected: PASS.

- [ ] **Step 5: Run full server suite, verify no regressions**

```
cd neko-server && pytest -x
```

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/pipeline/scheduler.py neko-server/tests/test_pipeline/test_scheduler.py
git commit -m "feat(progress): wire StageProgressAggregator into detect stage"
```

---

## Task 11: Aux-failure integration test

**Files:**
- Modify: `neko-server/tests/test_pipeline/test_scheduler.py`

- [ ] **Step 1: Write the failing test**

Add to `tests/test_pipeline/test_scheduler.py`:

```python
@pytest.mark.asyncio
async def test_detect_progress_reaches_one_even_when_aux_fails(
    scheduler_with_failing_aux,  # build a scheduler whose font detector raises
):
    sched, bus, page_id = scheduler_with_failing_aux
    queue = bus.subscribe(None)

    await sched.run_stage(page_id, PipelineStage.DETECT)
    await asyncio.sleep(0.2)

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    progress_events = [e for e in events if e["type"] == "stage_progress"]
    assert abs(progress_events[-1]["progress"] - 1.0) < 1e-6, progress_events
    # stage_completed still fires
    assert any(e["type"] == "stage_completed" for e in events)
```

- [ ] **Step 2: Run test, verify it fails or already passes**

```
cd neko-server && pytest tests/test_pipeline/test_scheduler.py::test_detect_progress_reaches_one_even_when_aux_fails -v
```

If the wiring from Task 10 already includes `mark_provider_done` in the aux-exception branch, this may already pass. If it does, skip step 3 and go to step 4.

- [ ] **Step 3: Confirm `mark_provider_done` is called in `_run_detect_auxiliaries`**

Verify the code from Task 10 step 3 — the exception loop calls `aggregator.mark_provider_done(aux.name)` for each failed aux. If missing, add it.

- [ ] **Step 4: Commit**

```bash
git add neko-server/tests/test_pipeline/test_scheduler.py
git commit -m "test(progress): assert bar reaches 1.0 when an aux raises"
```

---

## Task 12: Client — `ServerEvent` type update

**Files:**
- Modify: `neko-web/src/api/types.ts`

- [ ] **Step 1: Locate the existing `stage_progress` variant**

```
grep -n "stage_progress" neko-web/src/api/types.ts
```

Find the variant in the `ServerEvent` discriminated union (around line 205).

- [ ] **Step 2: Update the variant**

Replace the existing `stage_progress` line in the `ServerEvent` union (around line 205) with:

```ts
| { type: "stage_progress"; stage: string; pageId: string; runId: string; progress: number; message: string }
```

Also update the per-page variant declared around line 103 in `ServerPageEvent` if it exists — match the same shape.

- [ ] **Step 3: Type-check the web app**

```
cd neko-web && npx tsc --noEmit
```

Expected: any existing references to `stage_progress` events that fail to type-check are flagged. There shouldn't be any since nothing handles the event today.

- [ ] **Step 4: Commit**

```bash
git add neko-web/src/api/types.ts
git commit -m "feat(progress): add runId + message to stage_progress event type"
```

---

## Task 13: Client store — switch `stageProgress` to object shape

**Files:**
- Modify: `neko-web/src/stores/pipelineStore.ts`
- Modify: `neko-web/src/stores/__tests__/pipelineStore.test.ts`

- [ ] **Step 1: Update the existing test for the new shape**

Read `neko-web/src/stores/__tests__/pipelineStore.test.ts`. Replace any direct `setStageProgress(0.5)` / `stageProgress === 0.5` assertions with the new object shape. Add a new test:

```ts
import { describe, it, expect, beforeEach } from "vitest";
import { usePipelineStore } from "../pipelineStore";

describe("pipelineStore stageProgress", () => {
  beforeEach(() => {
    usePipelineStore.setState(usePipelineStore.getState().getInitialState());
  });

  it("setStageProgress stores the {stage, fraction, message} object", () => {
    usePipelineStore.getState().setStageProgress({
      stage: "detect",
      fraction: 0.42,
      message: "detecting bubbles…",
    });
    expect(usePipelineStore.getState().stageProgress).toEqual({
      stage: "detect",
      fraction: 0.42,
      message: "detecting bubbles…",
    });
  });

  it("completeStage clears stageProgress when stages match", () => {
    usePipelineStore.getState().startStage("detect");
    usePipelineStore.getState().setStageProgress({
      stage: "detect",
      fraction: 0.5,
      message: "x",
    });
    usePipelineStore.getState().completeStage("detect");
    expect(usePipelineStore.getState().stageProgress).toBeNull();
  });
});
```

- [ ] **Step 2: Run tests, verify failure**

```
cd neko-web && npx vitest run src/stores/__tests__/pipelineStore.test.ts
```

Expected: FAIL — `setStageProgress` signature mismatch / `stageProgress` is a number.

- [ ] **Step 3: Update the store**

Replace `neko-web/src/stores/pipelineStore.ts`:

```ts
import { create } from "zustand";
import type { PipelineStage } from "../api/types";

type StageVersions = Record<PipelineStage, number>;

const emptyVersions = (): StageVersions => ({
  detect: 0, ocr: 0, translate: 0, inpaint: 0, render: 0,
});

export type StageProgress = {
  stage: PipelineStage;
  fraction: number;   // 0..1
  message: string;
};

interface PipelineState {
  completedStages: Set<PipelineStage>;
  runningStage: PipelineStage | null;
  loadingModel: string | null;
  error: string | null;
  stageVersions: StageVersions;
  stageProgress: StageProgress | null;

  setCompletedStages: (stages: string[]) => void;
  startStage: (stage: PipelineStage) => void;
  completeStage: (stage: PipelineStage) => void;
  setLoadingModel: (model: string | null) => void;
  setError: (error: string | null) => void;
  setStageProgress: (p: StageProgress | null) => void;
  reset: () => void;
  getInitialState: () => typeof initialState;
}

const initialState = {
  completedStages: new Set<PipelineStage>(),
  runningStage: null as PipelineStage | null,
  loadingModel: null as string | null,
  error: null as string | null,
  stageVersions: emptyVersions(),
  stageProgress: null as StageProgress | null,
};

export const usePipelineStore = create<PipelineState>()((set) => ({
  ...initialState,

  setCompletedStages: (stages) =>
    set({ completedStages: new Set(stages as PipelineStage[]) }),

  startStage: (stage) => set({ runningStage: stage, error: null, stageProgress: null }),

  completeStage: (stage) =>
    set((s) => ({
      completedStages: new Set([...s.completedStages, stage]),
      runningStage: s.runningStage === stage ? null : s.runningStage,
      loadingModel: null,
      stageProgress: s.stageProgress?.stage === stage ? null : s.stageProgress,
      stageVersions: { ...s.stageVersions, [stage]: s.stageVersions[stage] + 1 },
    })),

  setLoadingModel: (model) => set({ loadingModel: model }),
  setError: (error) => set({ error, runningStage: null, loadingModel: null, stageProgress: null }),
  setStageProgress: (p) => set({ stageProgress: p }),
  reset: () => set({ ...initialState, completedStages: new Set(), stageVersions: emptyVersions() }),

  getInitialState: () => ({
    ...initialState,
    completedStages: new Set<PipelineStage>(),
    stageVersions: emptyVersions(),
  }),
}));
```

- [ ] **Step 4: Run tests, verify pass**

```
cd neko-web && npx vitest run src/stores/__tests__/pipelineStore.test.ts
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/stores/pipelineStore.ts neko-web/src/stores/__tests__/pipelineStore.test.ts
git commit -m "feat(progress): pipelineStore.stageProgress becomes {stage, fraction, message}"
```

---

## Task 14: `WorkspaceView` — handle `stage_progress` events

**Files:**
- Modify: `neko-web/src/views/WorkspaceView.tsx`

- [ ] **Step 1: Locate the existing SSE handler**

```
grep -n "stage_completed\|onEvent" neko-web/src/views/WorkspaceView.tsx
```

Find the block around line 162 (the existing `if (event.type === "stage_completed" …)` branch).

- [ ] **Step 2: Add the `stage_progress` branch**

In `neko-web/src/views/WorkspaceView.tsx`, inside the `es.onEvent = (event: ServerEvent) => { … }` body, add a new branch right after the `stage_completed` branch:

```ts
if (event.type === "stage_progress" && "pageId" in event && event.pageId === pageId) {
  const s = usePipelineStore.getState();
  // Drop stale events: if no stage is running, or a different stage now
  // is, the event is from a prior invocation.
  if (s.runningStage !== event.stage) return;
  s.setStageProgress({
    stage: event.stage as PipelineStage,
    fraction: event.progress,
    message: event.message,
  });
}
```

- [ ] **Step 3: Type-check**

```
cd neko-web && npx tsc --noEmit
```

Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add neko-web/src/views/WorkspaceView.tsx
git commit -m "feat(progress): WorkspaceView routes stage_progress events into store"
```

---

## Task 15: `PipelineRunningPanel` — bar + message render

**Files:**
- Modify: `neko-web/src/components/workspace/PipelineRunningPanel.tsx`
- Create: `neko-web/src/components/workspace/__tests__/PipelineRunningPanel.test.tsx`

- [ ] **Step 1: Write the failing render test**

Create `neko-web/src/components/workspace/__tests__/PipelineRunningPanel.test.tsx`:

```tsx
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import PipelineRunningPanel from "../PipelineRunningPanel";

const noop = () => {};

describe("PipelineRunningPanel stage_progress rendering", () => {
  it("renders bar and message on the detect row when stageProgress.stage = detect", () => {
    render(
      <PipelineRunningPanel
        completedStages={[]}
        runningStage="detect"
        loadingModel={null}
        stageProgress={{ stage: "detect", fraction: 0.42, message: "detecting bubbles…" }}
        regions={[]}
        onStageClick={noop}
        onRunAll={noop}
        onCancel={noop}
      />,
    );

    expect(screen.getByText("detecting bubbles…")).toBeInTheDocument();
  });

  it("does not render bar or message on other rows", () => {
    render(
      <PipelineRunningPanel
        completedStages={[]}
        runningStage="detect"
        loadingModel={null}
        stageProgress={{ stage: "detect", fraction: 0.5, message: "x" }}
        regions={[]}
        onStageClick={noop}
        onRunAll={noop}
        onCancel={noop}
      />,
    );

    // OCR row label is rendered (just the label "ocr"), but the message text "x" appears once total.
    const matches = screen.queryAllByText("x");
    expect(matches).toHaveLength(1);
  });
});
```

- [ ] **Step 2: Run, verify failure**

```
cd neko-web && npx vitest run src/components/workspace/__tests__/PipelineRunningPanel.test.tsx
```

Expected: FAIL — prop signature mismatch (`stageProgress` is currently a number) and message text not in DOM.

- [ ] **Step 3: Update the component**

In `neko-web/src/components/workspace/PipelineRunningPanel.tsx`, update the props type and the row rendering. Replace the prop type:

```ts
import type { StageProgress } from "../../stores/pipelineStore";

interface Props {
  completedStages: PipelineStage[];
  runningStage: PipelineStage | null;
  loadingModel: string | null;
  stageProgress: StageProgress | null;
  regions: Array<{
    n: number;
    ja: string;
    state: "queued" | "running" | "done";
    ms?: number;
  }>;
  gpu?: string;
  memory?: string;
  onStageClick: (stage: PipelineStage) => void;
  onRunAll: () => void;
  onCancel: () => void;
}
```

Update the `StageRow` props and the call site so the row receives both `progress` and `message` only for the matching stage:

```tsx
// Inside the existing STAGE_DEFS.map((s) => {...}):
const running = s.id === runningStage;
const matchesProgress = stageProgress?.stage === s.id;
const fraction = matchesProgress ? stageProgress!.fraction : 0;
const message = matchesProgress ? stageProgress!.message : null;
// ...
return (
  <StageRow
    key={s.id}
    stage={s}
    state={state}
    progress={fraction}
    message={message}
    disabled={disabled}
    onClick={() => onStageClick(s.id)}
  />
);
```

Update the `StageRow` function signature and add the message line:

```tsx
function StageRow({
  stage, state, progress, message, disabled, onClick,
}: {
  stage: typeof STAGE_DEFS[number];
  state: "queued" | "running" | "done";
  progress: number;
  message: string | null;
  disabled: boolean;
  onClick: () => void;
}) {
  const filled = state !== "queued";
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="group w-full flex items-center gap-3 py-2 border-b border-ink-3/15 last:border-b-0 text-left cursor-pointer disabled:cursor-default disabled:hover:bg-transparent hover:bg-cream/60 -mx-[6px] px-[6px] rounded-[2px]"
      aria-label={`${state === "done" ? "rerun" : "run"} ${stage.label}`}
    >
      <span
        className={`flex items-center justify-center font-serif-ja font-bold ${state === "running" ? "animate-pulse-soft" : ""}`}
        style={{
          width: 28, height: 28, borderRadius: 3,
          background: filled ? stage.hex : "transparent",
          border: `1.5px solid ${stage.hex}`,
          color: filled ? "var(--color-page)" : "var(--color-ink-3)",
          opacity: state === "queued" ? 0.4 : 1,
          fontSize: 15,
        }}
      >{stage.kanji}</span>
      <div className="flex-1 min-w-0">
        <div className={`font-serif text-[13px] ${state === "queued" ? "text-ink-3" : "text-ink"}`}>{stage.label}</div>
        {state === "running" && (
          <>
            <div className="mt-1.5 h-[3px] bg-rule-soft rounded-full relative overflow-hidden">
              <span className="absolute inset-y-0 left-0 rounded-full" style={{ width: `${progress * 100}%`, background: stage.hex }} />
            </div>
            {message && (
              <div className="mt-1 font-serif italic text-[11px] text-ink-3 truncate">
                {message}
              </div>
            )}
          </>
        )}
      </div>
      <span className="font-serif italic text-[11px] text-ink-3">
        {state === "done" ? "✓" : state === "running" ? "···" : "—"}
      </span>
    </button>
  );
}
```

The existing bar element is preserved — only the `message` line is new, and the bar's `progress` now comes from a per-row computed value (0 for non-matching rows).

- [ ] **Step 4: Run, verify pass**

```
cd neko-web && npx vitest run src/components/workspace/__tests__/PipelineRunningPanel.test.tsx
```

Expected: PASS.

- [ ] **Step 5: Type-check the whole web app**

```
cd neko-web && npx tsc --noEmit
```

Expected: PASS — the caller in `WorkspaceView` already passes the new object shape via the store (verify any prop wiring is consistent).

- [ ] **Step 6: Commit**

```bash
git add neko-web/src/components/workspace/PipelineRunningPanel.tsx neko-web/src/components/workspace/__tests__/PipelineRunningPanel.test.tsx
git commit -m "feat(progress): render bar + message on the live stage row"
```

---

## Task 16: Verify end-to-end in the running app

**Files:** none (manual verification using running services).

- [ ] **Step 1: Start the backend and web dev server**

```
cd neko-server && ./.venv/bin/neko serve --port 8080 > /tmp/neko-server.log 2>&1 &
cd neko-web && npm run dev > /tmp/neko-web.log 2>&1 &
```

Wait for `Listening on http://0.0.0.0:8080` in the server log and `Local: http://localhost:5174/` in the web log.

- [ ] **Step 2: Drive the UI via firefox-devtools MCP**

Use the firefox-devtools MCP to:
- Open `http://localhost:5174/`
- Create a series + chapter
- Upload `raws/jujutsu-kaisen-chapter-267/001.jpg` to the chapter (Upload pages button → file picker; if the picker can't be driven from MCP, upload a single image via curl: `curl -F file=@raws/jujutsu-kaisen-chapter-267/001.jpg http://localhost:8080/api/pages/`)
- Open the workspace for page 1
- Click the detect stage button in the Run progress panel

- [ ] **Step 3: Observe**

Take 2–3 screenshots during the detect run. Confirm:
- The bar on the detect row fills from 0% → 100% across the run.
- The status text under the detect label transitions from `"detecting bubbles…"` to `"segmenting & reading fonts…"`.
- No other row shows a bar or message.

- [ ] **Step 4: Cancel mid-stage and confirm bar disappears**

- Start a new detect run.
- Within ~200 ms, click `cancel run` in the panel footer.
- Confirm the bar disappears within 100 ms and no further events update the row.

- [ ] **Step 5: Stop the servers**

```
lsof -ti:8080 | xargs kill
lsof -ti:5174 | xargs kill
```

- [ ] **Step 6: Document the verification in the commit**

This task produces no code change. If everything looks good, no commit is needed — proceed to closing the task. If you found issues, file them as new tasks and address them as separate commits.
