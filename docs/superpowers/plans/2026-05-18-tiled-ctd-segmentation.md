# Tiled CTD Segmentation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace single-pass CTD segmentation with native-resolution tiled inference + RT-DETR bbox cleanup so the text-pixel mask captures furigana, small bubbles, and SFX glyphs that the current 1024-long-side resize crushes — at a cost of ~3.7× inference time.

**Architecture:** `CTDSegmenter` gains an optional tiled-inference path: split the page into adjacent 1024×1024 tiles (with zero-pad for the bottom/right strip), run ONNX seg once per tile, fuse with max-pool into a page-sized probability map, then threshold/dilate as today. The scheduler's existing `_run_detect_auxiliaries` gains a post-merge step that intersects the segmenter mask with a dilated union of RT-DETR region bboxes (filtered by configurable region types) — strips the screentone/hair false positives that native-res inference reveals. Both knobs (tiled on/off, region types for cleanup) are TOML-configurable; defaults make tiled the new production behavior.

**Tech Stack:** Python 3.11, FastAPI, ONNX Runtime (CoreML/CUDA/CPU), Pydantic v2 BaseSettings, NumPy, PIL, pytest + pytest-asyncio.

---

## Empirical basis (already validated in `neko-server/scripts/eval_crop_segmenter.py`)

Tested on JJK ch267 pages 001, 003, 004:
- Tiled (overlap=0, 4 tiles for 1403×2048) recovers furigana and small bubbles the baseline drops, with IoU 0.999 vs higher-overlap variants on narrative pages.
- Bbox intersection at 32px dilation removes ~27% of the raw tiled mask as false positives outside any RT-DETR region.
- Restricting cleanup to CAPTION+SFX bboxes (vs all regions) drops only 1.5% extra mask on JJK 003 — meaningful insurance that costs nothing.
- Final cost: 4.9s baseline → 17.5s tiled on CoreML/CPU (3.7×).

## File map

| File | Role | Action |
|---|---|---|
| `neko-server/neko/providers/detection/ctd_segmenter.py` | CTD provider | Modify: add tiled path, accept `tiled` + `tile_overlap` ctor args |
| `neko-server/neko/pipeline/scheduler.py` | Stage orchestration | Modify: apply bbox cleanup to segmenter mask in `_run_detect_auxiliaries` |
| `neko-server/neko/runtime/config.py` | TOML/env config | Modify: add 4 `ServerConfig` fields + TOML loader merge |
| `neko-server/neko-config.toml` | Default preferences | Modify: add `[detect.ctd]` section |
| `neko-server/neko/main.py` | App wiring | Modify: pass `tiled`/`tile_overlap` to `CTDSegmenter`, pass cleanup config to scheduler |
| `neko-server/neko/pipeline/scheduler.py` (constructor) | Scheduler config | Modify: accept `mask_cleanup_dilation_px` + `mask_cleanup_region_types` ctor args |
| `neko-server/tests/test_providers/test_ctd_segmenter.py` | Provider tests | Modify: add tiled-mode tests |
| `neko-server/tests/test_pipeline/test_scheduler.py` | Scheduler tests | Modify: add bbox-cleanup test |
| `neko-server/tests/test_runtime/test_config.py` | Config tests | Modify: add TOML-load tests for new fields |
| `neko-server/scripts/eval_crop_segmenter.py` | Eval harness | Delete (purpose served; production code replaces it) |

---

## Task 1: Tile-position helper in CTDSegmenter

**Why this task first:** Foundation for the tiled path. Pure function, easiest to test in isolation.

**Files:**
- Modify: `neko-server/neko/providers/detection/ctd_segmenter.py`
- Test: `neko-server/tests/test_providers/test_ctd_segmenter.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_providers/test_ctd_segmenter.py`:

```python
from neko.providers.detection.ctd_segmenter import _tile_positions


class TestTilePositions:
    def test_dim_smaller_than_tile_returns_origin(self):
        # Page narrower than tile: one tile at x=0; preprocess pads the rest.
        assert _tile_positions(dim=800, tile=1024, overlap=0) == [0]

    def test_dim_equal_to_tile_returns_origin(self):
        assert _tile_positions(dim=1024, tile=1024, overlap=0) == [0]

    def test_two_tiles_no_overlap(self):
        # 2048 = 2x1024, no overlap needed.
        assert _tile_positions(dim=2048, tile=1024, overlap=0) == [0, 1024]

    def test_overlap_appends_flush_tile(self):
        # 1403 needs a flush-right tile after [0]: 1403-1024 = 379.
        assert _tile_positions(dim=1403, tile=1024, overlap=0) == [0, 379]

    def test_overlap_256_steps_768(self):
        # 2048 page, overlap=256, step=768 -> [0, 768] then flush 1024.
        assert _tile_positions(dim=2048, tile=1024, overlap=256) == [0, 768, 1024]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && pytest tests/test_providers/test_ctd_segmenter.py::TestTilePositions -v`

Expected: All four tests fail with `ImportError: cannot import name '_tile_positions'`.

- [ ] **Step 3: Implement `_tile_positions`**

Add to the bottom of `neko-server/neko/providers/detection/ctd_segmenter.py` (module-level, before or after the class):

```python
def _tile_positions(dim: int, tile: int, overlap: int) -> list[int]:
    """Return 1D tile starting positions covering ``dim`` with tiles of width
    ``tile`` and at least ``overlap`` shared pixels between adjacent tiles.

    The final tile is always flush against the far edge so the page is fully
    covered without zero-padding bias bleeding into edge content.
    """
    if dim <= tile:
        return [0]
    step = tile - overlap
    positions = list(range(0, dim - tile + 1, step))
    if positions[-1] + tile < dim:
        positions.append(dim - tile)
    return positions
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-server && pytest tests/test_providers/test_ctd_segmenter.py::TestTilePositions -v`

Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
cd neko-server
git add neko/providers/detection/ctd_segmenter.py tests/test_providers/test_ctd_segmenter.py
git commit -m "feat(ctd): add _tile_positions helper for tiled inference"
```

---

## Task 2: Tiled segment path in CTDSegmenter

**Files:**
- Modify: `neko-server/neko/providers/detection/ctd_segmenter.py`
- Test: `neko-server/tests/test_providers/test_ctd_segmenter.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_providers/test_ctd_segmenter.py`:

```python
import io
from unittest.mock import MagicMock

from PIL import Image as _PILImage


class _TiledFakeSession:
    """ORT session stub that returns a known seg map per tile call.

    Each call to ``run`` returns a 1024x1024 seg array where the center
    240x240 region is 1.0 (above threshold) and the rest is 0.0 — so the
    composited page mask should show one bright square per tile placement.
    """

    class _IO:
        def __init__(self, name):
            self.name = name

    def __init__(self):
        self.calls = 0

    def get_inputs(self):
        return [self._IO("images")]

    def get_outputs(self):
        return [self._IO(n) for n in ("blk", "seg", "det")]

    def run(self, output_names, feed):
        self.calls += 1
        import numpy as np
        seg = np.zeros((1, 1, 1024, 1024), dtype=np.float32)
        seg[0, 0, 392:632, 392:632] = 1.0  # center 240x240
        return [seg]


class TestCTDSegmenterTiledMode:
    @pytest.mark.asyncio
    async def test_tiled_runs_one_inference_per_tile(self):
        seg = CTDSegmenter(downloads=None, tiled=True, tile_overlap=0)
        fake = _TiledFakeSession()
        seg._session = fake

        # 1403x2048 page -> _tile_positions gives 2 columns x 2 rows = 4 tiles
        img = _PILImage.new("RGB", (1403, 2048), color=(0, 0, 0))
        buf = io.BytesIO()
        img.save(buf, format="PNG")

        mask = await seg.segment(buf.getvalue())

        assert fake.calls == 4
        assert mask.shape == (2048, 1403)
        assert mask.dtype == np.uint8

    @pytest.mark.asyncio
    async def test_tiled_mask_has_pixels_in_each_tile_center(self):
        seg = CTDSegmenter(downloads=None, tiled=True, tile_overlap=0)
        seg._session = _TiledFakeSession()

        img = _PILImage.new("RGB", (1403, 2048), color=(0, 0, 0))
        buf = io.BytesIO()
        img.save(buf, format="PNG")

        mask = await seg.segment(buf.getvalue())

        # Tile positions: x in [0, 379], y in [0, 1024]. Each tile's center
        # (392..632 inside the tile) projects to known page coordinates.
        # Verify the page-mask is non-zero at each projected center.
        assert mask[392 + 100, 392 + 100] == 255       # tile (0,0)
        assert mask[392 + 100, 379 + 392 + 100] == 255  # tile (1,0)
        assert mask[1024 + 392 + 100, 392 + 100] == 255  # tile (0,1)
        # tile (1,1) is at (379, 1024); its center projects to (771, 1416).
        assert mask[1024 + 392 + 100, 379 + 392 + 100] == 255

    @pytest.mark.asyncio
    async def test_tiled_off_calls_session_once(self):
        seg = CTDSegmenter(downloads=None, tiled=False)
        fake = _TiledFakeSession()
        seg._session = fake

        img = _PILImage.new("RGB", (1403, 2048), color=(0, 0, 0))
        buf = io.BytesIO()
        img.save(buf, format="PNG")

        await seg.segment(buf.getvalue())

        assert fake.calls == 1
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd neko-server && pytest tests/test_providers/test_ctd_segmenter.py::TestCTDSegmenterTiledMode -v`

Expected: failures referencing `tiled` keyword arg not accepted by `CTDSegmenter.__init__`.

- [ ] **Step 3: Extend CTDSegmenter with tiled mode**

In `neko-server/neko/providers/detection/ctd_segmenter.py`, modify the constructor and add the tiled path:

```python
class CTDSegmenter(SegmenterProvider):
    name = "ctd-segmenter"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.GPU
    role = "segmenter"

    HF_REPO = "mayocream/comic-text-detector-onnx"
    HF_FILE = "comic-text-detector.onnx"

    def __init__(
        self,
        downloads: DownloadManager | None,
        onnx_providers: list[str] | None = None,
        provider_options: list[dict] | None = None,
        tiled: bool = False,
        tile_overlap: int = 0,
    ):
        self._downloads = downloads
        self._session = None
        self._onnx_providers = onnx_providers
        self._provider_options = provider_options
        self._tiled = tiled
        self._tile_overlap = tile_overlap
```

Replace the existing `segment` method with:

```python
    async def segment(self, image: bytes) -> np.ndarray:
        async with phase("preprocess"):
            pil_img = Image.open(io.BytesIO(image)).convert("RGB")
            orig_w, orig_h = pil_img.size
            input_name = self._session.get_inputs()[0].name

        if self._tiled:
            async with phase("inference"), gpu_peak():
                prob = self._tiled_inference(pil_img, input_name)
            async with phase("postprocess"):
                return self._finalize_mask(prob)

        async with phase("preprocess"):
            input_tensor, resized_h, resized_w = self._preprocess(pil_img)

        async with phase("inference"), gpu_peak():
            seg_output = self._session.run(["seg"], {input_name: input_tensor})[0]

        async with phase("postprocess"):
            return self._postprocess(seg_output, resized_h, resized_w, orig_h, orig_w)

    def _tiled_inference(self, pil_img: Image.Image, input_name: str) -> np.ndarray:
        """Run CTD on overlapping native-resolution 1024 tiles; max-pool fuse.

        Returns a page-sized uint8 probability map (0..255) ready for
        thresholding by ``_finalize_mask``.
        """
        page = np.array(pil_img)
        h, w, _ = page.shape

        xs = _tile_positions(w, INPUT_SIZE, self._tile_overlap)
        ys = _tile_positions(h, INPUT_SIZE, self._tile_overlap)

        # Pad the page to (last_y + INPUT_SIZE) x (last_x + INPUT_SIZE) so
        # every tile is exactly INPUT_SIZE x INPUT_SIZE without bounds checks.
        pad_h = max(0, ys[-1] + INPUT_SIZE - h)
        pad_w = max(0, xs[-1] + INPUT_SIZE - w)
        if pad_h or pad_w:
            padded = np.zeros((h + pad_h, w + pad_w, 3), dtype=np.uint8)
            padded[:h, :w] = page
        else:
            padded = page

        prob = np.zeros((h, w), dtype=np.float32)
        for y in ys:
            for x in xs:
                tile = padded[y : y + INPUT_SIZE, x : x + INPUT_SIZE]
                arr = tile.astype(np.float32) / 255.0
                tensor = np.expand_dims(arr.transpose(2, 0, 1), axis=0)
                seg = self._session.run(["seg"], {input_name: tensor})[0][0, 0]
                seg = np.clip(seg, 0.0, 1.0)
                # Max-pool over overlaps: a glyph that's confident text in
                # any one tile should win at that pixel.
                ye = min(y + INPUT_SIZE, h)
                xe = min(x + INPUT_SIZE, w)
                prob[y:ye, x:xe] = np.maximum(
                    prob[y:ye, x:xe], seg[: ye - y, : xe - x],
                )

        return (prob * 255).astype(np.uint8)

    def _finalize_mask(self, prob_u8: np.ndarray) -> np.ndarray:
        """Apply threshold + dilation to a page-sized uint8 probability map."""
        result = np.where(prob_u8 > BINARY_THRESHOLD, np.uint8(255), np.uint8(0))
        if DILATION_RADIUS > 0:
            result = self._dilate(result, DILATION_RADIUS)
        return result
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd neko-server && pytest tests/test_providers/test_ctd_segmenter.py -v`

Expected: all tests pass (including the existing ones — single-pass path is unchanged behaviorally when `tiled=False`).

- [ ] **Step 5: Commit**

```bash
cd neko-server
git add neko/providers/detection/ctd_segmenter.py tests/test_providers/test_ctd_segmenter.py
git commit -m "feat(ctd): add tiled native-resolution inference mode

Splits the page into overlapping 1024x1024 tiles, runs CTD on each,
max-pool fuses the seg outputs into a page-sized probability map. Opt-in
via tiled=True; single-pass behavior unchanged when off."
```

---

## Task 3: Bbox cleanup helper + scheduler integration

**Files:**
- Modify: `neko-server/neko/pipeline/scheduler.py`
- Test: `neko-server/tests/test_pipeline/test_scheduler.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_pipeline/test_scheduler.py` (near the other `_attach_font_hints`-style tests at module level if there are any, else in a new test class):

```python
import numpy as np
import pytest

from neko.core.enums import RegionType, BlockType
from neko.core.models import TextRegion
from neko.pipeline.scheduler import _clean_segmenter_mask


def _region(bbox, region_type):
    return TextRegion(
        bounding_box=bbox,
        contour_points=[],
        region_type=region_type,
        block_type=BlockType.TEXT,
        confidence=0.9,
    )


class TestCleanSegmenterMask:
    def test_pixels_outside_bbox_union_are_zeroed(self):
        mask = np.full((100, 100), 255, dtype=np.uint8)
        regions = [_region((10.0, 10.0, 40.0, 40.0), RegionType.CAPTION)]

        cleaned = _clean_segmenter_mask(
            mask, regions, dilation_px=0, region_types=("caption", "sfx"),
        )

        # Inside the bbox: kept; outside: zeroed.
        assert cleaned[20, 20] == 255
        assert cleaned[60, 60] == 0

    def test_dilation_expands_kept_area(self):
        mask = np.full((100, 100), 255, dtype=np.uint8)
        regions = [_region((40.0, 40.0, 60.0, 60.0), RegionType.CAPTION)]

        cleaned = _clean_segmenter_mask(
            mask, regions, dilation_px=10, region_types=("caption", "sfx"),
        )

        # Dilation pulls the kept window out to (30, 30, 70, 70).
        assert cleaned[35, 35] == 255
        assert cleaned[25, 25] == 0

    def test_excluded_region_type_does_not_protect_pixels(self):
        mask = np.full((100, 100), 255, dtype=np.uint8)
        regions = [
            _region((10.0, 10.0, 40.0, 40.0), RegionType.BUBBLE),
            _region((60.0, 60.0, 90.0, 90.0), RegionType.CAPTION),
        ]

        cleaned = _clean_segmenter_mask(
            mask, regions, dilation_px=0, region_types=("caption", "sfx"),
        )

        # Bubble region: stripped. Caption region: kept.
        assert cleaned[20, 20] == 0
        assert cleaned[70, 70] == 255

    def test_empty_region_list_zeroes_everything(self):
        mask = np.full((50, 50), 255, dtype=np.uint8)
        cleaned = _clean_segmenter_mask(
            mask, regions=[], dilation_px=8, region_types=("caption", "sfx"),
        )
        assert cleaned.sum() == 0

    def test_no_matching_region_types_zeroes_everything(self):
        mask = np.full((50, 50), 255, dtype=np.uint8)
        regions = [_region((0.0, 0.0, 50.0, 50.0), RegionType.BUBBLE)]
        cleaned = _clean_segmenter_mask(
            mask, regions, dilation_px=0, region_types=("caption", "sfx"),
        )
        assert cleaned.sum() == 0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd neko-server && pytest tests/test_pipeline/test_scheduler.py::TestCleanSegmenterMask -v`

Expected: ImportError for `_clean_segmenter_mask`.

- [ ] **Step 3: Implement `_clean_segmenter_mask` helper**

Add to `neko-server/neko/pipeline/scheduler.py`, alongside the existing `_attach_font_hints` module-level function (around line 409):

```python
def _clean_segmenter_mask(
    mask: np.ndarray,
    regions: list[TextRegion],
    dilation_px: int,
    region_types: tuple[str, ...] | list[str],
) -> np.ndarray:
    """Zero every mask pixel that falls outside any matching region's bbox.

    ``region_types`` are matched case-insensitively against ``RegionType``
    values. ``dilation_px`` extends each bbox outward in all directions, so
    text the detector slightly mis-framed still survives the intersection.
    """
    if mask is None:
        return mask

    types = {t.lower() for t in region_types}
    h, w = mask.shape
    union = np.zeros((h, w), dtype=bool)
    for region in regions:
        if region.region_type.value.lower() not in types:
            continue
        x0, y0, x1, y1 = region.bounding_box
        bx0 = max(0, int(x0) - dilation_px)
        by0 = max(0, int(y0) - dilation_px)
        bx1 = min(w, int(x1) + dilation_px)
        by1 = min(h, int(y1) + dilation_px)
        union[by0:by1, bx0:bx1] = True

    return np.where(union, mask, np.uint8(0))
```

- [ ] **Step 4: Run unit tests to verify they pass**

Run: `cd neko-server && pytest tests/test_pipeline/test_scheduler.py::TestCleanSegmenterMask -v`

Expected: 5 passed.

- [ ] **Step 5: Wire the cleanup into the scheduler**

In `PipelineScheduler.__init__`, add two new constructor parameters with defaults that preserve current behavior if unset:

```python
    def __init__(
        self,
        sessions: SessionManager,
        registry: ProviderRegistry,
        semaphores: dict[ResourceType, asyncio.Semaphore],
        ocr_region_types: list[str] | None = None,
        translate_region_types: list[str] | None = None,
        inpaint_region_types: list[str] | None = None,
        mask_cleanup_region_types: list[str] | None = None,
        mask_cleanup_dilation_px: int = 32,
    ) -> None:
        self._sessions = sessions
        self._registry = registry
        self._semaphores = semaphores
        self._ocr_region_types = ocr_region_types or ["caption"]
        self._translate_region_types = translate_region_types or ["caption"]
        self._inpaint_region_types = inpaint_region_types or ["caption"]
        # None = cleanup disabled. Pass an empty list to suppress all mask;
        # pass a non-empty list to keep only mask pixels under those types.
        self._mask_cleanup_region_types = mask_cleanup_region_types
        self._mask_cleanup_dilation_px = mask_cleanup_dilation_px
        self._current_run_id: str | None = None
```

Note: keep the existing signature compatible (other constructor args may exist in the file — preserve them, just add the two new ones with defaults).

Then in `_run_detect_auxiliaries`, after the existing `for aux_result in aux_results:` loop that folds the segmenter mask, intersect it with the bbox union. Locate the block that currently looks like:

```python
        for aux_result in aux_results:
            if isinstance(aux_result, Exception):
                log.warning("Auxiliary provider failed: %s", aux_result)
                continue
            if isinstance(aux_result, np.ndarray):
                mask = aux_result
            elif isinstance(aux_result, list):
                enriched_regions = _attach_font_hints(result.regions, aux_result)
```

Add cleanup immediately after that loop, before constructing the new `DetectionResult`:

```python
        if (
            mask is not None
            and self._mask_cleanup_region_types is not None
        ):
            mask = _clean_segmenter_mask(
                mask,
                enriched_regions,
                dilation_px=self._mask_cleanup_dilation_px,
                region_types=self._mask_cleanup_region_types,
            )
```

- [ ] **Step 6: Write an integration test for cleanup-wired scheduler**

Append to `tests/test_pipeline/test_scheduler.py`:

```python
@pytest.mark.asyncio
async def test_detect_aux_segmenter_mask_is_cleaned_by_bbox(
    sessions, registry, semaphores,
):
    """End-to-end check: when mask_cleanup_region_types is set, the scheduler
    intersects the segmenter mask with the dilated RT-DETR bbox union of the
    configured types."""
    # Use the existing test fixtures' page setup. The detector should return
    # a known TextRegion at a known location, and a stub segmenter returns
    # an all-255 mask. After cleanup, only pixels inside the dilated region
    # bbox should remain.
    # (Defer concrete fixture wiring to the implementer — pattern after
    # existing test_detect_runs_auxiliaries.)
    ...
```

The implementer should pattern this after the existing `test_detect_runs_auxiliaries` (around line 267 in `tests/test_pipeline/test_scheduler.py`) — same fixture setup, stub segmenter returns a known mask, stub detector returns one CAPTION region, assert the post-cleanup mask is zero outside that region's dilated bbox.

- [ ] **Step 7: Run tests**

Run: `cd neko-server && pytest tests/test_pipeline/test_scheduler.py -v`

Expected: all pass, including the new wired-up integration test.

- [ ] **Step 8: Commit**

```bash
cd neko-server
git add neko/pipeline/scheduler.py tests/test_pipeline/test_scheduler.py
git commit -m "feat(scheduler): bbox-intersect segmenter mask in detect auxiliaries

Adds _clean_segmenter_mask helper and threads mask_cleanup_region_types
+ mask_cleanup_dilation_px through the scheduler. When configured, the
detect stage zeroes mask pixels outside dilated bbox union of matching
RT-DETR regions — strips screentone/hair false positives that survive
native-res tiled inference."
```

---

## Task 4: Config plumbing

**Files:**
- Modify: `neko-server/neko/runtime/config.py`
- Test: `neko-server/tests/test_runtime/test_config.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_runtime/test_config.py`:

```python
class TestServerConfigCTDDetect:
    def test_default_ctd_tiled_is_true(self):
        cfg = ServerConfig()
        assert cfg.ctd_tiled is True

    def test_default_ctd_tile_overlap_is_zero(self):
        cfg = ServerConfig()
        assert cfg.ctd_tile_overlap == 0

    def test_default_mask_cleanup_dilation_is_32(self):
        cfg = ServerConfig()
        assert cfg.mask_cleanup_dilation_px == 32

    def test_default_mask_cleanup_region_types_is_all_three(self):
        cfg = ServerConfig()
        assert set(cfg.mask_cleanup_region_types) == {"bubble", "caption", "sfx"}

    def test_reads_ctd_section_from_toml(self, tmp_path):
        cfg_path = tmp_path / "neko-config.toml"
        cfg_path.write_text(
            "[detect.ctd]\n"
            "tiled = false\n"
            "tile_overlap = 128\n"
            "mask_cleanup_dilation_px = 16\n"
            'mask_cleanup_region_types = ["caption", "sfx"]\n'
        )
        cfg = ServerConfig(config_path=cfg_path)
        assert cfg.ctd_tiled is False
        assert cfg.ctd_tile_overlap == 128
        assert cfg.mask_cleanup_dilation_px == 16
        assert cfg.mask_cleanup_region_types == ["caption", "sfx"]

    def test_partial_toml_keeps_other_defaults(self, tmp_path):
        cfg_path = tmp_path / "neko-config.toml"
        cfg_path.write_text("[detect.ctd]\ntiled = false\n")
        cfg = ServerConfig(config_path=cfg_path)
        assert cfg.ctd_tiled is False
        assert cfg.ctd_tile_overlap == 0  # default
        assert cfg.mask_cleanup_dilation_px == 32  # default
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd neko-server && pytest tests/test_runtime/test_config.py::TestServerConfigCTDDetect -v`

Expected: failures referencing missing attributes on `ServerConfig`.

- [ ] **Step 3: Add fields to `ServerConfig`**

In `neko-server/neko/runtime/config.py`, in the "Preferences (from TOML)" block (around line 49-60), add:

```python
    # --- CTD segmenter preferences (from [detect.ctd] in TOML) ---
    ctd_tiled: bool = True
    ctd_tile_overlap: int = 0
    mask_cleanup_dilation_px: int = 32
    mask_cleanup_region_types: list[str] = ["bubble", "caption", "sfx"]
```

- [ ] **Step 4: Extend the TOML loader in `_load_toml`**

In the same file, find the `_load_toml` model_validator (around line 65). After the `concurrency` section block (around line 105-111), insert:

```python
        # CTD detect section
        detect = toml_data.get("detect", {})
        ctd = detect.get("ctd", {}) if isinstance(detect, dict) else {}
        if isinstance(ctd, dict):
            if "tiled" in ctd and "ctd_tiled" not in data:
                data["ctd_tiled"] = ctd["tiled"]
            if "tile_overlap" in ctd and "ctd_tile_overlap" not in data:
                data["ctd_tile_overlap"] = ctd["tile_overlap"]
            if "mask_cleanup_dilation_px" in ctd and "mask_cleanup_dilation_px" not in data:
                data["mask_cleanup_dilation_px"] = ctd["mask_cleanup_dilation_px"]
            if "mask_cleanup_region_types" in ctd and "mask_cleanup_region_types" not in data:
                data["mask_cleanup_region_types"] = ctd["mask_cleanup_region_types"]
```

- [ ] **Step 5: Extend `ServerConfig.save` to round-trip these**

In the `save` method (around line 130), after the existing `data["concurrency"] = {...}` block, add:

```python
        data["detect"] = {
            "ctd": {
                "tiled": self.ctd_tiled,
                "tile_overlap": self.ctd_tile_overlap,
                "mask_cleanup_dilation_px": self.mask_cleanup_dilation_px,
                "mask_cleanup_region_types": list(self.mask_cleanup_region_types),
            },
        }
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd neko-server && pytest tests/test_runtime/test_config.py -v`

Expected: all tests pass, including pre-existing ones (defaults haven't broken anything).

- [ ] **Step 7: Add a round-trip save test**

Append to `tests/test_runtime/test_config.py` in the existing `TestServerConfigSave` class (around line 143):

```python
    def test_save_round_trips_ctd_section(self, tmp_path):
        cfg_path = tmp_path / "neko-config.toml"
        cfg = ServerConfig(config_path=cfg_path)
        cfg.ctd_tiled = False
        cfg.ctd_tile_overlap = 128
        cfg.mask_cleanup_region_types = ["caption", "sfx"]
        cfg.save()

        reloaded = ServerConfig(config_path=cfg_path)
        assert reloaded.ctd_tiled is False
        assert reloaded.ctd_tile_overlap == 128
        assert reloaded.mask_cleanup_region_types == ["caption", "sfx"]
```

- [ ] **Step 8: Run the save test**

Run: `cd neko-server && pytest tests/test_runtime/test_config.py::TestServerConfigSave::test_save_round_trips_ctd_section -v`

Expected: PASS.

- [ ] **Step 9: Commit**

```bash
cd neko-server
git add neko/runtime/config.py tests/test_runtime/test_config.py
git commit -m "feat(config): add CTD tiled + mask cleanup config fields

Adds ctd_tiled (default True), ctd_tile_overlap (default 0),
mask_cleanup_dilation_px (default 32), and mask_cleanup_region_types
(default all three) to ServerConfig, with [detect.ctd] TOML section
and round-trip save support."
```

---

## Task 5: TOML defaults + main.py wiring

**Files:**
- Modify: `neko-server/neko-config.toml`
- Modify: `neko-server/neko/main.py`

- [ ] **Step 1: Add the section to `neko-server/neko-config.toml`**

Append (or insert near the other sections):

```toml
[detect.ctd]
# Tiled native-resolution inference: split the page into 1024x1024 tiles,
# segment each at training scale, fuse via max-pool. ~3.7x baseline cost
# but recovers furigana and small bubble text that the 1024-long-side
# resize crushes.
tiled = true
tile_overlap = 0

# Mask cleanup: after segmentation, zero any mask pixel outside the
# dilated bbox union of matching RT-DETR regions. Strips screentone /
# hair false positives that survive tiled inference.
mask_cleanup_dilation_px = 32
mask_cleanup_region_types = ["bubble", "caption", "sfx"]
```

- [ ] **Step 2: Wire the config into `main.py`**

In `neko-server/neko/main.py`, find the `CTDSegmenter` registration (around line 195):

```python
        registry.register(CTDSegmenter(
            downloads=download_manager,
            onnx_providers=ort_providers_ctd,
            provider_options=ctd_provider_options,
        ))
```

Replace with:

```python
        registry.register(CTDSegmenter(
            downloads=download_manager,
            onnx_providers=ort_providers_ctd,
            provider_options=ctd_provider_options,
            tiled=config.ctd_tiled,
            tile_overlap=config.ctd_tile_overlap,
        ))
```

- [ ] **Step 3: Wire the config into the `PipelineScheduler` constructor**

Find the `PipelineScheduler(...)` instantiation in `main.py` (it's near where the registry is built). Pass the cleanup config:

```python
        scheduler = PipelineScheduler(
            sessions=sessions,
            registry=registry,
            semaphores=semaphores,
            ocr_region_types=config.ocr_region_types,
            translate_region_types=config.translate_region_types,
            inpaint_region_types=config.inpaint_region_types,
            mask_cleanup_region_types=config.mask_cleanup_region_types,
            mask_cleanup_dilation_px=config.mask_cleanup_dilation_px,
        )
```

(Preserve the existing constructor args verbatim — just add the two new ones at the end.)

- [ ] **Step 4: Run the full backend test suite**

Run: `cd neko-server && pytest`

Expected: all green. If any test fails due to scheduler constructor signature, it's because that test passes positional args — update those tests to use kwargs.

- [ ] **Step 5: Smoke test by starting the server**

Run: `cd neko-server && uvicorn neko.main:create_app --factory --port 8081 &`

Then in another shell:

```bash
curl -s localhost:8081/healthz | jq .
```

Expected: 200 with `{"status": "ok"}` (or whatever the existing healthz returns). Kill the server when done.

- [ ] **Step 6: Commit**

```bash
cd neko-server
git add neko-config.toml neko/main.py
git commit -m "feat(detect): default CTD to tiled inference with bbox cleanup

Wires ctd_tiled, ctd_tile_overlap, mask_cleanup_dilation_px, and
mask_cleanup_region_types from config into CTDSegmenter + scheduler.
Production default is tiled=true with bbox-union cleanup over all
three region types; users can opt back to single-pass or narrow the
cleanup set in [detect.ctd] in neko-config.toml."
```

---

## Task 6: End-to-end manual verification

**Files:** None modified — runtime verification only.

- [ ] **Step 1: Confirm both the old and new behavior work via config toggle**

With `tiled = true` (default), start the server and upload `~/Desktop/game/raws/jujutsu-kaisen-chapter-267/003.jpg`:

```bash
cd neko-server && uvicorn neko.main:create_app --factory --port 8081
```

In another shell:

```bash
# Adjust to match your actual upload endpoint
curl -s -F "file=@/Users/thompson/Desktop/game/raws/jujutsu-kaisen-chapter-267/003.jpg" \
  localhost:8081/pages | tee /tmp/upload.json
PAGE_ID=$(jq -r .id /tmp/upload.json)
curl -s -X POST "localhost:8081/pipeline/$PAGE_ID/run?stage=detect" | jq .
curl -s "localhost:8081/pages/$PAGE_ID/mask" -o /tmp/mask_tiled.png
```

Expected: `/tmp/mask_tiled.png` is non-empty and visually resembles the eval's `003_cleaned_all.png` reference (recovered furigana, no screentone hallucinations).

- [ ] **Step 2: Flip `tiled = false` and confirm legacy behavior**

Stop the server. Edit `neko-server/neko-config.toml`, set `tiled = false`. Restart, repeat the upload+detect, save to `/tmp/mask_single.png`. The mask should match the pre-change production output (fragmented glyphs, missing furigana). Restore `tiled = true` after verifying.

- [ ] **Step 3: No commit — this is verification only**

---

## Task 7: Remove the eval harness

**Files:**
- Delete: `neko-server/scripts/eval_crop_segmenter.py`

- [ ] **Step 1: Delete the eval script**

```bash
cd neko-server
git rm scripts/eval_crop_segmenter.py
```

- [ ] **Step 2: Confirm `scripts/` still has the other entries**

Run: `ls scripts/`

Expected: `setup_llama_cpp.py` (and any other non-eval scripts) remain.

- [ ] **Step 3: Commit**

```bash
git commit -m "chore: remove eval_crop_segmenter.py

Purpose served — the eval drove the design decisions baked into the
tiled CTD pipeline and bbox-union cleanup. Production code now lives
in providers/detection/ctd_segmenter.py + pipeline/scheduler.py."
```

---

## Self-review notes (run before handing this off)

- **Coverage:** Every spec item (tiled mode, bbox cleanup, region-type filter override, opt-out flag, configurable overlap) maps to Tasks 2-5. ✅
- **Placeholders:** Task 3 Step 6 leaves the integration test pattern explicit but doesn't paste a literal fixture — that's because it depends on existing fixtures in `test_scheduler.py` that the implementer must reuse. This is fine as long as the implementer follows the named existing test. ⚠️ Flag for executor.
- **Type/signature consistency:** `_clean_segmenter_mask` signature (`mask, regions, dilation_px, region_types`) is used identically in the test and the scheduler call site. `CTDSegmenter.__init__` adds `tiled` and `tile_overlap` kwargs only — existing positional callers (`main.py`) still work. `PipelineScheduler.__init__` adds two new kwargs at the end with defaults — existing callers in tests work unchanged. ✅
- **Commit cadence:** 6 commits across the implementation, one per logical chunk. ✅
