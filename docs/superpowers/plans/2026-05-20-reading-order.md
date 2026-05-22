# Reading-Order Labeling Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Number detected regions in the order a reader would actually read them (manga RTL, captions first), so the index displayed in the UI and used everywhere downstream matches the page's reading order instead of the detector's emission order.

**Architecture:** A new pure function `sort_for_reading(regions) -> regions` in `neko/pipeline/reading_order.py`. It does a two-tier banded right-to-left sort (tier 1 = captions, tier 2 = bubbles + SFX). The scheduler calls it in `run_stage` immediately after the auxiliary fan-out and before `persist_stage`, gated on the DETECT stage, so every detection provider gets reading-order numbering with one insertion point. No client-side changes — the existing `regions.map((r, i) => ...)` patterns now produce reading-order labels automatically.

**Tech Stack:** Python 3.10+, `pytest` for tests, `statistics.median` from stdlib for the band-tolerance computation. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-05-20-reading-order-design.md`

---

## File Structure

| Path | Action | Responsibility |
|---|---|---|
| `neko-server/neko/pipeline/reading_order.py` | Create | Pure `sort_for_reading` function. No I/O, no scheduler/session deps. |
| `neko-server/tests/test_pipeline/test_reading_order.py` | Create | Unit tests for `sort_for_reading`. |
| `neko-server/neko/pipeline/scheduler.py` | Modify (insert ~5 lines around line 397) | Call `sort_for_reading` on the DETECT result before `persist_stage`. |
| `neko-server/tests/test_pipeline/test_scheduler.py` | Modify (append one test) | Smoke test that the scheduler applies reading order on the DETECT path. |

Operational step (not a code change): clear `~/.neko/sessions/` after the code lands, so stale `text_overrides` indices don't dangle.

---

## Task 1: Create `sort_for_reading` skeleton with trivial cases

**Files:**
- Create: `neko-server/neko/pipeline/reading_order.py`
- Create: `neko-server/tests/test_pipeline/test_reading_order.py`

- [ ] **Step 1: Write the failing tests for empty + single-region**

Create `neko-server/tests/test_pipeline/test_reading_order.py`:

```python
"""Tests for neko.pipeline.reading_order.sort_for_reading."""
from __future__ import annotations

from neko.core.enums import BlockType, RegionType
from neko.core.models import TextRegion
from neko.pipeline.reading_order import sort_for_reading


def _region(x0: float, y0: float, x1: float, y1: float,
            region_type: RegionType = RegionType.BUBBLE) -> TextRegion:
    """Helper: build a TextRegion with sensible defaults."""
    return TextRegion(
        bounding_box=(x0, y0, x1, y1),
        region_type=region_type,
        block_type=BlockType.TEXT,
        confidence=0.9,
    )


def test_empty_list():
    assert sort_for_reading([]) == []


def test_single_region():
    r = _region(0, 0, 100, 100)
    assert sort_for_reading([r]) == [r]
```

- [ ] **Step 2: Run the tests, verify they fail**

```bash
cd neko-server && pytest tests/test_pipeline/test_reading_order.py -v
```

Expected: collection failure with `ModuleNotFoundError: No module named 'neko.pipeline.reading_order'`.

- [ ] **Step 3: Create the module with the minimal implementation**

Create `neko-server/neko/pipeline/reading_order.py`:

```python
"""Geometric reading-order sort for detected regions.

The detector emits regions in raw model-output order. This module reorders
them so that ``regions[i]`` matches the order a reader would actually read
on the page (manga right-to-left, top-to-bottom). Captions are read first,
followed by bubbles and SFX together. See
``docs/superpowers/specs/2026-05-20-reading-order-design.md`` for the
design rationale.
"""
from __future__ import annotations

from neko.core.models import TextRegion


def sort_for_reading(regions: list[TextRegion]) -> list[TextRegion]:
    """Return ``regions`` reordered into reading order.

    Pure function — does not mutate the input.
    """
    if len(regions) <= 1:
        return list(regions)
    raise NotImplementedError("multi-region sort lands in later tasks")
```

- [ ] **Step 4: Run the tests, verify they pass**

```bash
cd neko-server && pytest tests/test_pipeline/test_reading_order.py -v
```

Expected: `test_empty_list` and `test_single_region` both PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/pipeline/reading_order.py \
        neko-server/tests/test_pipeline/test_reading_order.py
git commit -m "feat(reading-order): scaffold sort_for_reading with trivial cases"
```

---

## Task 2: Banded right-to-left sort within a single tier

This task lands the core band-and-RTL algorithm. Tests use only `BUBBLE` regions so the two-tier split (Task 3) doesn't enter the picture yet.

**Files:**
- Modify: `neko-server/neko/pipeline/reading_order.py`
- Modify: `neko-server/tests/test_pipeline/test_reading_order.py`

- [ ] **Step 1: Add the horizontal-row test**

Append to `test_reading_order.py`:

```python
def test_horizontal_row_rtl():
    """Three bubbles in one visual row sort right-to-left."""
    left = _region(0, 100, 100, 200)
    middle = _region(150, 100, 250, 200)
    right = _region(300, 100, 400, 200)
    out = sort_for_reading([left, middle, right])
    assert out == [right, middle, left]
```

- [ ] **Step 2: Run it, verify it fails with NotImplementedError**

```bash
cd neko-server && pytest tests/test_pipeline/test_reading_order.py::test_horizontal_row_rtl -v
```

Expected: FAIL with `NotImplementedError`.

- [ ] **Step 3: Implement the band-and-RTL algorithm**

Replace the body of `sort_for_reading` in `reading_order.py`:

```python
"""Geometric reading-order sort for detected regions.

The detector emits regions in raw model-output order. This module reorders
them so that ``regions[i]`` matches the order a reader would actually read
on the page (manga right-to-left, top-to-bottom). Captions are read first,
followed by bubbles and SFX together. See
``docs/superpowers/specs/2026-05-20-reading-order-design.md`` for the
design rationale.
"""
from __future__ import annotations

from statistics import median

from neko.core.models import TextRegion


def sort_for_reading(regions: list[TextRegion]) -> list[TextRegion]:
    """Return ``regions`` reordered into reading order.

    Pure function — does not mutate the input.
    """
    if len(regions) <= 1:
        return list(regions)
    return _sort_tier_rtl(regions)


def _sort_tier_rtl(tier: list[TextRegion]) -> list[TextRegion]:
    """Banded right-to-left sort over a single tier of regions."""
    if len(tier) <= 1:
        return list(tier)

    heights = [r.bounding_box[3] - r.bounding_box[1] for r in tier]
    band_tolerance = 0.5 * median(heights)

    # Stable sort ascending by Y-centroid. Stability ensures determinism
    # when two regions share a centroid.
    by_y = sorted(tier, key=_y_centroid)

    bands: list[list[TextRegion]] = []
    band_centroid_sum = 0.0
    band_count = 0
    for region in by_y:
        rc = _y_centroid(region)
        if bands and abs(rc - band_centroid_sum / band_count) <= band_tolerance:
            bands[-1].append(region)
            band_centroid_sum += rc
            band_count += 1
        else:
            bands.append([region])
            band_centroid_sum = rc
            band_count = 1

    out: list[TextRegion] = []
    for band in bands:
        # Within a band, sort by X-centroid descending (right-to-left).
        out.extend(sorted(band, key=_x_centroid, reverse=True))
    return out


def _y_centroid(r: TextRegion) -> float:
    _, y0, _, y1 = r.bounding_box
    return (y0 + y1) / 2.0


def _x_centroid(r: TextRegion) -> float:
    x0, _, x1, _ = r.bounding_box
    return (x0 + x1) / 2.0
```

- [ ] **Step 4: Run the row test, verify it passes**

```bash
cd neko-server && pytest tests/test_pipeline/test_reading_order.py::test_horizontal_row_rtl -v
```

Expected: PASS.

- [ ] **Step 5: Add the vertical-column test**

Append to `test_reading_order.py`:

```python
def test_vertical_column():
    """Three bubbles stacked vertically sort top-to-bottom."""
    top = _region(100, 0, 200, 100)
    middle = _region(100, 200, 200, 300)
    bottom = _region(100, 400, 200, 500)
    out = sort_for_reading([bottom, top, middle])
    assert out == [top, middle, bottom]
```

- [ ] **Step 6: Run it, verify it passes**

```bash
cd neko-server && pytest tests/test_pipeline/test_reading_order.py::test_vertical_column -v
```

Expected: PASS. The band algorithm puts each region in its own band (large Y gaps), and bands are top-to-bottom.

- [ ] **Step 7: Add the 2×2 grid test**

Append to `test_reading_order.py`:

```python
def test_two_by_two_grid():
    """Four bubbles in a 2x2 grid: top-right, top-left, bottom-right, bottom-left."""
    top_left = _region(0, 0, 100, 100)
    top_right = _region(300, 0, 400, 100)
    bottom_left = _region(0, 400, 100, 500)
    bottom_right = _region(300, 400, 400, 500)
    out = sort_for_reading([top_left, top_right, bottom_left, bottom_right])
    assert out == [top_right, top_left, bottom_right, bottom_left]
```

- [ ] **Step 8: Run it, verify it passes**

```bash
cd neko-server && pytest tests/test_pipeline/test_reading_order.py::test_two_by_two_grid -v
```

Expected: PASS.

- [ ] **Step 9: Add the staggered-band tolerance test**

Append to `test_reading_order.py`:

```python
def test_staggered_band_tolerance():
    """Y-centroids within 0.5 * median_h band together; beyond it, separate bands."""
    # Median height in this set is 100. Tolerance = 50.
    # a and b are within 50 of each other in Y-centroid, so they band together.
    # c is 200 below; it forms a new band.
    a = _region(0, 100, 100, 200)        # y-centroid 150
    b = _region(300, 130, 400, 230)      # y-centroid 180 (delta 30 from a)
    c = _region(150, 380, 250, 480)      # y-centroid 430 (delta 250)
    out = sort_for_reading([a, b, c])
    # Band 1: a, b → RTL → [b, a]
    # Band 2: c
    assert out == [b, a, c]
```

- [ ] **Step 10: Run it, verify it passes**

```bash
cd neko-server && pytest tests/test_pipeline/test_reading_order.py::test_staggered_band_tolerance -v
```

Expected: PASS.

- [ ] **Step 11: Add the mixed-heights test**

Append to `test_reading_order.py`:

```python
def test_mixed_heights_same_row():
    """A tall narration alongside short bubbles still sorts RTL within the row."""
    # Median height = 100. Tolerance = 50.
    # Tall region's Y-centroid is at 150; short regions also around 150 — all band together.
    tall = _region(50, 50, 200, 250)         # h=200, y-centroid 150
    short_left = _region(250, 100, 350, 200)   # y-centroid 150
    short_right = _region(400, 100, 500, 200)  # y-centroid 150
    out = sort_for_reading([tall, short_left, short_right])
    assert out == [short_right, short_left, tall]
```

- [ ] **Step 12: Run it, verify it passes**

```bash
cd neko-server && pytest tests/test_pipeline/test_reading_order.py::test_mixed_heights_same_row -v
```

Expected: PASS.

- [ ] **Step 13: Run the whole test file to confirm no regressions**

```bash
cd neko-server && pytest tests/test_pipeline/test_reading_order.py -v
```

Expected: 7 tests PASS (empty, single, row, column, grid, staggered, mixed heights).

- [ ] **Step 14: Commit**

```bash
git add neko-server/neko/pipeline/reading_order.py \
        neko-server/tests/test_pipeline/test_reading_order.py
git commit -m "feat(reading-order): banded right-to-left sort within a tier"
```

---

## Task 3: Two-tier split — captions first, then bubbles + SFX

**Files:**
- Modify: `neko-server/neko/pipeline/reading_order.py`
- Modify: `neko-server/tests/test_pipeline/test_reading_order.py`

- [ ] **Step 1: Add the captions-before-bubbles test**

Append to `test_reading_order.py`:

```python
def test_captions_sort_before_bubbles():
    """A caption near page bottom still comes before a bubble near page top."""
    bubble_top = _region(100, 0, 200, 100, region_type=RegionType.BUBBLE)
    caption_bottom = _region(100, 500, 200, 600, region_type=RegionType.CAPTION)
    out = sort_for_reading([bubble_top, caption_bottom])
    assert out == [caption_bottom, bubble_top]
```

- [ ] **Step 2: Run it, verify it fails**

```bash
cd neko-server && pytest tests/test_pipeline/test_reading_order.py::test_captions_sort_before_bubbles -v
```

Expected: FAIL — the current single-tier sort produces `[bubble_top, caption_bottom]` because bubble_top is higher on the page.

- [ ] **Step 3: Add the two-tier split**

Replace the body of `sort_for_reading` in `reading_order.py`:

```python
def sort_for_reading(regions: list[TextRegion]) -> list[TextRegion]:
    """Return ``regions`` reordered into reading order.

    Pure function — does not mutate the input.
    """
    if len(regions) <= 1:
        return list(regions)

    captions: list[TextRegion] = []
    others: list[TextRegion] = []
    for r in regions:
        if r.region_type is RegionType.CAPTION:
            captions.append(r)
        else:
            others.append(r)

    return _sort_tier_rtl(captions) + _sort_tier_rtl(others)
```

And add the import at the top of `reading_order.py`:

```python
from neko.core.enums import RegionType
from neko.core.models import TextRegion
```

(The existing `from neko.core.models import TextRegion` stays; just add the `RegionType` import above it.)

- [ ] **Step 4: Run the tier test, verify it passes**

```bash
cd neko-server && pytest tests/test_pipeline/test_reading_order.py::test_captions_sort_before_bubbles -v
```

Expected: PASS.

- [ ] **Step 5: Add the SFX-with-bubbles test**

Append to `test_reading_order.py`:

```python
def test_sfx_groups_with_bubbles():
    """SFX and bubbles share tier 2 and interleave by position."""
    bubble = _region(300, 100, 400, 200, region_type=RegionType.BUBBLE)
    sfx = _region(50, 100, 150, 200, region_type=RegionType.SFX)
    out = sort_for_reading([sfx, bubble])
    # Same band; bubble (x-centroid 350) is right of sfx (x-centroid 100).
    assert out == [bubble, sfx]
```

- [ ] **Step 6: Run it, verify it passes**

```bash
cd neko-server && pytest tests/test_pipeline/test_reading_order.py::test_sfx_groups_with_bubbles -v
```

Expected: PASS — SFX is in `others`, sorted with bubbles by position.

- [ ] **Step 7: Add the determinism test**

Append to `test_reading_order.py`:

```python
def test_deterministic():
    """Same input twice produces the same output, even when centroids tie."""
    regions = [
        _region(0, 0, 100, 100),
        _region(100, 0, 200, 100),   # ties on y-centroid with region 0
        _region(200, 0, 300, 100),   # ties on y-centroid with region 0
        _region(0, 200, 100, 300),
    ]
    first = sort_for_reading(regions)
    second = sort_for_reading(regions)
    assert first == second
```

- [ ] **Step 8: Run it, verify it passes**

```bash
cd neko-server && pytest tests/test_pipeline/test_reading_order.py::test_deterministic -v
```

Expected: PASS — Python's `sorted` is stable and we don't iterate sets or dicts.

- [ ] **Step 9: Add the preserves-attributes test**

Append to `test_reading_order.py`:

```python
def test_preserves_attributes():
    """confidence, font_hints, routing survive the sort."""
    hints = FontHints(
        text_color=(0, 0, 0),
        stroke_color=(255, 255, 255),
        stroke_width=2.0,
        font_size=16.0,
        line_spacing=1.2,
        direction="vertical",
        angle=0.0,
    )
    decorated = TextRegion(
        bounding_box=(100, 100, 200, 200),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=0.42,
        font_hints=hints,
        routing={"ocr": True, "translate": False},
    )
    plain = _region(300, 100, 400, 200)
    out = sort_for_reading([decorated, plain])
    # Same band, RTL — plain (x-centroid 350) before decorated (x-centroid 150).
    assert out == [plain, decorated]
    # And the decorated region's attributes are untouched.
    found = next(r for r in out if r.confidence == 0.42)
    assert found.font_hints == hints
    assert found.routing == {"ocr": True, "translate": False}
```

And add the import the test needs at the top of `test_reading_order.py`:

```python
from neko.core.models import FontHints, TextRegion
```

(Replace the existing `from neko.core.models import TextRegion` line.)

- [ ] **Step 10: Run it, verify it passes**

```bash
cd neko-server && pytest tests/test_pipeline/test_reading_order.py::test_preserves_attributes -v
```

Expected: PASS — `TextRegion` is frozen-via-`ConfigDict`, and our sort only reads bounding boxes.

- [ ] **Step 11: Run the whole reading-order test file**

```bash
cd neko-server && pytest tests/test_pipeline/test_reading_order.py -v
```

Expected: 11 tests PASS (empty, single, row, column, grid, staggered, mixed heights, captions, sfx, determinism, attributes).

- [ ] **Step 12: Commit**

```bash
git add neko-server/neko/pipeline/reading_order.py \
        neko-server/tests/test_pipeline/test_reading_order.py
git commit -m "feat(reading-order): two-tier sort — captions before bubbles + sfx"
```

---

## Task 4: Wire `sort_for_reading` into the scheduler

The pure function exists and is well-tested. Now plug it into the pipeline so the DETECT stage's stored `regions` are in reading order before any downstream stage or session-persist sees them.

**Files:**
- Modify: `neko-server/neko/pipeline/scheduler.py` (insert ~5 lines around line 397)
- Modify: `neko-server/tests/test_pipeline/test_scheduler.py` (append one smoke test)

- [ ] **Step 1: Write the scheduler smoke test**

Open `neko-server/tests/test_pipeline/test_scheduler.py`. The existing tests define inline `DetectorProvider` subclasses when they need a custom detection result (e.g., the `CaptionDetector` class around line 542). Follow that pattern — the shared `MockDetector` fixture in `conftest.py` always returns a hardcoded single region and can't be reconfigured.

Append at the bottom of `test_scheduler.py`:

```python
async def test_detect_stage_applies_reading_order(tmp_path, event_bus):
    """After DETECT, regions are in reading order, not the detector's emission order."""
    from neko.providers.base import DetectorProvider

    class ThreeBubbleDetector(DetectorProvider):
        name = "three-bubble-detector"
        stage = PipelineStage.DETECT
        resource_type = ResourceType.CPU

        def __init__(self):
            self._loaded = False

        async def load(self, progress_callback=None):
            self._loaded = True

        async def unload(self):
            self._loaded = False

        @property
        def is_loaded(self):
            return self._loaded

        async def detect(self, image):
            # Three bubbles in one horizontal band, emitted left-to-right
            # (i.e., the WRONG order for manga RTL reading).
            return DetectionResult(
                regions=[
                    TextRegion(bounding_box=(0, 100, 100, 200),
                               region_type=RegionType.BUBBLE,
                               block_type=BlockType.TEXT, confidence=0.9),
                    TextRegion(bounding_box=(150, 100, 250, 200),
                               region_type=RegionType.BUBBLE,
                               block_type=BlockType.TEXT, confidence=0.9),
                    TextRegion(bounding_box=(300, 100, 400, 200),
                               region_type=RegionType.BUBBLE,
                               block_type=BlockType.TEXT, confidence=0.9),
                ],
                mask=None,
                metadata={},
            )

    registry = ProviderRegistry(event_bus)
    detector = ThreeBubbleDetector()
    registry.register(detector)
    await registry.set_active(PipelineStage.DETECT, "three-bubble-detector")

    sm = SessionManager(tmp_path)
    sched = PipelineScheduler(registry, sm)

    session = sm.create(make_image())
    result = await sched.run_stage(session.id, PipelineStage.DETECT)

    assert isinstance(result, DetectionResult)
    x_centroids = [(r.bounding_box[0] + r.bounding_box[2]) / 2 for r in result.regions]
    assert x_centroids == [350.0, 200.0, 50.0], \
        "DETECT should reorder regions right-to-left within the band"

    # Same ordering must be persisted to the session artifact.
    persisted = sm.get(session.id).artifacts[PipelineStage.DETECT]
    persisted_x = [(r.bounding_box[0] + r.bounding_box[2]) / 2 for r in persisted.regions]
    assert persisted_x == [350.0, 200.0, 50.0]
```

Also confirm the top-of-file imports of `test_scheduler.py` include `ResourceType` — they currently import `PipelineStage, RegionType, BlockType` from `neko.core.enums` (line 8). Update that import to also include `ResourceType`:

```python
from neko.core.enums import PipelineStage, RegionType, BlockType, ResourceType
```

- [ ] **Step 2: Run the smoke test, verify it fails**

```bash
cd neko-server && pytest tests/test_pipeline/test_scheduler.py::test_detect_stage_applies_reading_order -v
```

Expected: FAIL — the stored order matches the emission order `[bubble_left, bubble_middle, bubble_right]` because the scheduler doesn't sort yet.

- [ ] **Step 3: Wire `sort_for_reading` into `run_stage`**

Open `neko-server/neko/pipeline/scheduler.py`. Find the block in `run_stage` that ends the auxiliary fan-out and starts the persist step — currently around lines 397–399 in this file. The block looks like this:

```python
                    aux_fan_out_ms = (time.perf_counter() - aux_start) * 1000.0
                    token = set_recorder(recorder)

            persist_start = time.perf_counter()
            await self._sessions.persist_stage(page_id, stage, result)
```

Insert the reading-order sort between the close of the auxiliaries block and `persist_start`, indented to the same level as `persist_start = ...` so it's outside the `if auxiliaries:` block. After the change, that section looks like:

```python
                    aux_fan_out_ms = (time.perf_counter() - aux_start) * 1000.0
                    token = set_recorder(recorder)

            if stage == PipelineStage.DETECT:
                result = DetectionResult(
                    regions=sort_for_reading(result.regions),
                    mask=result.mask,
                    metadata=result.metadata,
                )

            persist_start = time.perf_counter()
            await self._sessions.persist_stage(page_id, stage, result)
```

Then add the import at the top of `scheduler.py`. Find the existing `from neko.pipeline...` imports (the file imports from `neko.pipeline.session`, `_atomic`, etc.) and add:

```python
from neko.pipeline.reading_order import sort_for_reading
```

`DetectionResult` is already imported (line 13). No other import changes needed.

- [ ] **Step 4: Run the smoke test, verify it passes**

```bash
cd neko-server && pytest tests/test_pipeline/test_scheduler.py::test_detect_stage_applies_reading_order -v
```

Expected: PASS — `stored.regions` is `[bubble_right, bubble_middle, bubble_left]`.

- [ ] **Step 5: Run the full scheduler test file to confirm no regressions**

```bash
cd neko-server && pytest tests/test_pipeline/test_scheduler.py -v
```

Expected: all existing tests still PASS (they don't depend on the detector's emission order, since the mock detector returns a fixed list and any prior assertions read attributes, not positions — verify this by reading any failures, not by assumption).

- [ ] **Step 6: Run the full neko-server test suite**

```bash
cd neko-server && pytest
```

Expected: all tests PASS. If a test failure surfaces that depends on the old (model-emission) ordering of regions, that test was making an implicit assumption that's now broken — update the test to match reading order, or assert on attributes rather than positions.

- [ ] **Step 7: Commit**

```bash
git add neko-server/neko/pipeline/scheduler.py \
        neko-server/tests/test_pipeline/test_scheduler.py
git commit -m "feat(reading-order): apply sort_for_reading in scheduler before persist"
```

- [ ] **Step 8: Clear stale local sessions (operational, not committed)**

Per the spec's migration section: we don't write migration code. Just clear the local session store so any saved `text_overrides` from before the change don't dangle at indices that now refer to different regions.

```bash
rm -rf ~/.neko/sessions/*
```

(Skip this command if you are not the local dev — production / CI doesn't have a `~/.neko/sessions/` directory to clear.)

---

## Verification

After all four tasks, verify end-to-end behavior manually:

1. Start `neko serve` and `neko-web` on this branch.
2. Upload a real manga page in the desktop client (e.g., one from `raws/jujutsu-kaisen-chapter-267/`).
3. Run DETECT.
4. Open the transcript panel and the canvas overlay. The numbers on the bubbles should follow reading order: captions first (top-of-page narration), then bubbles + SFX right-to-left, top-to-bottom.

If the labels still look spatially random, run `pytest tests/test_pipeline/test_reading_order.py tests/test_pipeline/test_scheduler.py -v` to confirm the unit and smoke tests are passing — that catches the most likely regressions (sort not wired in, wrong tier split, wrong sort direction).
