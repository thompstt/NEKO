"""Tests for neko.pipeline.scheduler.PipelineScheduler."""
from __future__ import annotations

import asyncio
import numpy as np
import pytest

from neko.core.enums import PipelineStage, RegionType, BlockType, ResourceType
from neko.core.models import DetectionResult, FontHints, TextRegion
from neko.pipeline.scheduler import (
    PipelineScheduler,
    StageDependencyError,
    STAGE_ORDER,
    _clean_segmenter_mask,
)
from neko.pipeline.session import SessionManager
from neko.runtime.event_bus import EventBus
from neko.runtime.registry import ProviderRegistry


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def event_bus():
    return EventBus()


@pytest.fixture
def registry(event_bus):
    return ProviderRegistry(event_bus)


@pytest.fixture
def session_manager(tmp_path):
    return SessionManager(tmp_path)


@pytest.fixture
def scheduler(registry, session_manager):
    return PipelineScheduler(registry, session_manager)


async def _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer):
    """Register and activate all five mock providers."""
    for provider in [mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer]:
        registry.register(provider)
        await registry.set_active(provider.stage, provider.name)


def make_image():
    import struct, zlib
    raw = b'\x00\xff\xff\xff'
    compressed = zlib.compress(raw)
    def chunk(ctype, data):
        c = ctype + data
        return struct.pack('>I', len(data)) + c + struct.pack('>I', zlib.crc32(c) & 0xffffffff)
    return (
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
        + chunk(b'IDAT', compressed)
        + chunk(b'IEND', b'')
    )


# ---------------------------------------------------------------------------
# run_stage — happy-path
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_run_stage_detect(
    scheduler, session_manager, registry, mock_detector
):
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")

    session = session_manager.create(make_image())
    result = await scheduler.run_stage(session.id, PipelineStage.DETECT)

    assert isinstance(result, DetectionResult)
    assert PipelineStage.DETECT in session.artifacts


@pytest.mark.asyncio
async def test_run_stage_ocr_after_detect(
    scheduler, session_manager, registry, mock_detector, mock_ocr
):
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    registry.register(mock_ocr)
    await registry.set_active(PipelineStage.OCR, "mock-ocr")

    session = session_manager.create(make_image())
    await scheduler.run_stage(session.id, PipelineStage.DETECT)
    await scheduler.run_stage(session.id, PipelineStage.OCR)

    assert PipelineStage.OCR in session.artifacts
    assert len(session.recognized_texts) > 0


# ---------------------------------------------------------------------------
# run_stage — dependency errors
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_ocr_without_detect_raises(
    scheduler, session_manager, registry, mock_ocr
):
    registry.register(mock_ocr)
    await registry.set_active(PipelineStage.OCR, "mock-ocr")

    session = session_manager.create(make_image())
    with pytest.raises(StageDependencyError):
        await scheduler.run_stage(session.id, PipelineStage.OCR)


@pytest.mark.asyncio
async def test_translate_without_ocr_raises(
    scheduler, session_manager, registry, mock_detector, mock_translator
):
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    registry.register(mock_translator)
    await registry.set_active(PipelineStage.TRANSLATE, "mock-translator")

    session = session_manager.create(make_image())
    # DETECT done, but OCR missing
    await scheduler.run_stage(session.id, PipelineStage.DETECT)
    with pytest.raises(StageDependencyError):
        await scheduler.run_stage(session.id, PipelineStage.TRANSLATE)


@pytest.mark.asyncio
async def test_render_requires_translate_and_inpaint(
    scheduler, session_manager, registry,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    await _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)

    session = session_manager.create(make_image())

    # Run detect + ocr + translate (no inpaint)
    for stage in [PipelineStage.DETECT, PipelineStage.OCR, PipelineStage.TRANSLATE]:
        await scheduler.run_stage(session.id, stage)

    with pytest.raises(StageDependencyError):
        await scheduler.run_stage(session.id, PipelineStage.RENDER)


@pytest.mark.asyncio
async def test_render_requires_translate_missing_raises(
    scheduler, session_manager, registry,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    await _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)

    session = session_manager.create(make_image())

    # Run detect + inpaint (no ocr/translate)
    await scheduler.run_stage(session.id, PipelineStage.DETECT)
    await scheduler.run_stage(session.id, PipelineStage.INPAINT)

    with pytest.raises(StageDependencyError):
        await scheduler.run_stage(session.id, PipelineStage.RENDER)


# ---------------------------------------------------------------------------
# run_all
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_run_all_completes_all_stages(
    scheduler, session_manager, registry,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    await _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)

    session = session_manager.create(make_image())
    await scheduler.run_all(session.id)

    for stage in STAGE_ORDER:
        assert stage in session.artifacts, f"Missing artifact for {stage}"


@pytest.mark.asyncio
async def test_run_stage_detect_progress_callback_called(
    session_manager, registry, event_bus,
    mock_detector,
):
    """Progress callback is forwarded during provider load."""
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")

    sched = PipelineScheduler(registry, session_manager)
    session = session_manager.create(make_image())
    called: list[tuple] = []

    def progress(stage: PipelineStage, frac: float, msg: str):
        called.append((stage, frac, msg))

    # Provider is not yet loaded — load fires progress callbacks
    await sched.run_stage(session.id, PipelineStage.DETECT, progress=progress)

    # MockDetector fires progress_callback at 0.5 and 1.0 during load
    assert any(stage == PipelineStage.DETECT for stage, _, _ in called)
    fracs = [frac for _, frac, _ in called]
    assert 1.0 in fracs


# ---------------------------------------------------------------------------
# Concurrency — semaphore does not deadlock across pages
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_concurrent_pages_do_not_deadlock(
    session_manager, registry, event_bus,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    """Two pages processed concurrently both complete without deadlock."""
    await _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)

    # Use a scheduler with gpu=1 to confirm the semaphore doesn't serialize across stages
    sched = PipelineScheduler(registry, session_manager, gpu=1, cpu=4, network=8)

    s1 = session_manager.create(make_image())
    s2 = session_manager.create(make_image())

    await asyncio.gather(
        sched.run_all(s1.id),
        sched.run_all(s2.id),
    )

    for stage in STAGE_ORDER:
        assert stage in s1.artifacts
        assert stage in s2.artifacts


@pytest.mark.asyncio
async def test_concurrent_run_all_two_pages(
    registry, session_manager, event_bus,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    await _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)
    scheduler = PipelineScheduler(registry, session_manager, event_bus=event_bus)

    s1 = session_manager.create(make_image())
    s2 = session_manager.create(make_image())

    await asyncio.gather(
        scheduler.run_all(s1.id),
        scheduler.run_all(s2.id),
    )

    assert PipelineStage.RENDER in s1.artifacts
    assert PipelineStage.RENDER in s2.artifacts


# ---------------------------------------------------------------------------
# Persistence — run_stage writes artifact to disk
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_run_stage_persists_artifact_to_disk(
    tmp_path, registry, mock_detector,
):
    """After run_stage, the artifact file exists on disk in the session directory."""
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    sm = SessionManager(tmp_path)
    sched = PipelineScheduler(registry, sm)

    session = sm.create(make_image())
    await sched.run_stage(session.id, PipelineStage.DETECT)

    assert (tmp_path / session.id / "detect.json").exists()


# ---------------------------------------------------------------------------
# run_all — idempotent (skips already-completed stages)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Auxiliary dispatch
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_detect_runs_auxiliaries(
    session_manager, registry, event_bus,
    mock_detector, mock_segmenter, mock_font_detector,
):
    """DETECT dispatch runs segmenter and font detector alongside primary."""
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    registry.register(mock_segmenter)
    registry.register(mock_font_detector)

    sched = PipelineScheduler(registry, session_manager)
    session = session_manager.create(make_image())
    result = await sched.run_stage(session.id, PipelineStage.DETECT)

    assert isinstance(result, DetectionResult)
    # Segmenter produces a mask
    assert result.mask is not None
    assert isinstance(result.mask, np.ndarray)
    # Font detector annotates regions
    assert len(result.regions) > 0
    assert result.regions[0].font_hints is not None


@pytest.mark.asyncio
async def test_detect_works_without_auxiliaries(
    scheduler, session_manager, registry, mock_detector,
):
    """DETECT works normally when no auxiliaries are registered."""
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")

    session = session_manager.create(make_image())
    result = await scheduler.run_stage(session.id, PipelineStage.DETECT)

    assert isinstance(result, DetectionResult)
    assert result.mask is None
    assert result.regions[0].font_hints is None


@pytest.mark.asyncio
async def test_detect_auxiliary_failure_is_nonfatal(
    session_manager, registry, event_bus,
    mock_detector, mock_segmenter,
):
    """If an auxiliary raises, detection still succeeds."""
    async def failing_segment(image, *, progress=None):
        raise RuntimeError("segmenter exploded")

    mock_segmenter.segment = failing_segment

    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    registry.register(mock_segmenter)

    sched = PipelineScheduler(registry, session_manager)
    session = session_manager.create(make_image())
    result = await sched.run_stage(session.id, PipelineStage.DETECT)

    assert isinstance(result, DetectionResult)
    assert result.mask is None  # segmenter failed, mask stays None
    assert len(result.regions) > 0


@pytest.mark.asyncio
async def test_detect_segmenter_only(
    session_manager, registry, event_bus,
    mock_detector, mock_segmenter,
):
    """Segmenter runs without font detector."""
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    registry.register(mock_segmenter)

    sched = PipelineScheduler(registry, session_manager)
    session = session_manager.create(make_image())
    result = await sched.run_stage(session.id, PipelineStage.DETECT)

    assert result.mask is not None
    assert result.regions[0].font_hints is None


@pytest.mark.asyncio
async def test_detect_font_detector_only(
    session_manager, registry, event_bus,
    mock_detector, mock_font_detector,
):
    """Font detector runs without segmenter."""
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    registry.register(mock_font_detector)

    sched = PipelineScheduler(registry, session_manager)
    session = session_manager.create(make_image())
    result = await sched.run_stage(session.id, PipelineStage.DETECT)

    assert result.mask is None
    assert result.regions[0].font_hints is not None


@pytest.mark.asyncio
async def test_detect_no_deadlock_when_primary_shares_resource_with_segmenter(
    session_manager, registry, event_bus, mock_segmenter,
):
    """Regression: GPU primary + GPU segmenter must not deadlock on the shared semaphore.

    The auxiliary dispatch must not hold the primary's resource semaphore while waiting
    for auxiliaries to acquire the same semaphore. RT-DETR (GPU) + CTDSegmenter (GPU)
    in production previously hung the /detect endpoint indefinitely.
    """
    from neko.core.enums import ResourceType, RegionType, BlockType
    from neko.core.models import TextRegion
    from neko.providers.base import DetectorProvider

    class GpuMockDetector(DetectorProvider):
        name = "gpu-mock-detector"
        stage = PipelineStage.DETECT
        resource_type = ResourceType.GPU  # same as the segmenter
        def __init__(self):
            self._loaded = False
        async def load(self, progress_callback=None):
            self._loaded = True
        async def unload(self):
            self._loaded = False
        @property
        def is_loaded(self):
            return self._loaded
        async def detect(self, image, *, progress=None):
            return DetectionResult(regions=[TextRegion(
                bounding_box=(0.0, 0.0, 10.0, 10.0),
                region_type=RegionType.BUBBLE,
                block_type=BlockType.TEXT,
                confidence=0.9,
            )])

    detector = GpuMockDetector()
    registry.register(detector)
    await registry.set_active(PipelineStage.DETECT, "gpu-mock-detector")
    registry.register(mock_segmenter)  # also GPU

    sched = PipelineScheduler(registry, session_manager)
    session = session_manager.create(make_image())

    result = await asyncio.wait_for(
        sched.run_stage(session.id, PipelineStage.DETECT),
        timeout=2.0,
    )
    assert result.mask is not None


@pytest.mark.asyncio
async def test_run_all_skips_completed_stages(
    tmp_path, registry, event_bus,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    """When some stages already have artifacts, run_all dispatches only the missing ones."""
    await _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)
    sm = SessionManager(tmp_path)
    sched = PipelineScheduler(registry, sm)

    session = sm.create(make_image())

    # Pre-populate DETECT and OCR by running them once.
    await sched.run_stage(session.id, PipelineStage.DETECT)
    await sched.run_stage(session.id, PipelineStage.OCR)

    # Wrap providers to count calls.
    detect_calls = 0
    ocr_calls = 0
    original_detect = mock_detector.detect
    original_ocr = mock_ocr.recognize

    async def counting_detect(image, *, progress=None):
        nonlocal detect_calls
        detect_calls += 1
        return await original_detect(image)

    async def counting_ocr(image, regions):
        nonlocal ocr_calls
        ocr_calls += 1
        return await original_ocr(image, regions)

    mock_detector.detect = counting_detect
    mock_ocr.recognize = counting_ocr

    await sched.run_all(session.id)

    # DETECT and OCR should NOT have been re-dispatched.
    assert detect_calls == 0
    assert ocr_calls == 0
    # All stages present after run_all.
    for stage in STAGE_ORDER:
        assert stage in session.artifacts


# ---------------------------------------------------------------------------
# _clean_segmenter_mask unit tests
# ---------------------------------------------------------------------------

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

        assert cleaned[20, 20] == 255
        assert cleaned[60, 60] == 0

    def test_dilation_expands_kept_area(self):
        mask = np.full((100, 100), 255, dtype=np.uint8)
        regions = [_region((40.0, 40.0, 60.0, 60.0), RegionType.CAPTION)]

        cleaned = _clean_segmenter_mask(
            mask, regions, dilation_px=10, region_types=("caption", "sfx"),
        )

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


# ---------------------------------------------------------------------------
# Integration: scheduler wires mask cleanup through detect auxiliaries
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_detect_aux_segmenter_mask_is_cleaned_by_bbox(
    tmp_path, event_bus,
):
    """End-to-end: when mask_cleanup_region_types is set, scheduler zeroes
    mask pixels outside dilated bbox union of configured types."""
    from neko.core.enums import ResourceType
    from neko.providers.base import DetectorProvider, SegmenterProvider

    class CaptionDetector(DetectorProvider):
        name = "caption-detector"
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

        async def detect(self, image, *, progress=None):
            region = TextRegion(
                bounding_box=(10.0, 10.0, 50.0, 50.0),
                region_type=RegionType.CAPTION,
                block_type=BlockType.TEXT,
                confidence=0.9,
            )
            return DetectionResult(regions=[region])

    class FullMaskSegmenter(SegmenterProvider):
        name = "full-mask-segmenter"
        stage = PipelineStage.DETECT
        resource_type = ResourceType.CPU
        role = "segmenter"

        def __init__(self):
            self._loaded = False

        async def load(self, progress_callback=None):
            self._loaded = True

        async def unload(self):
            self._loaded = False

        @property
        def is_loaded(self):
            return self._loaded

        async def segment(self, image, *, progress=None):
            return np.full((100, 100), 255, dtype=np.uint8)

    registry = ProviderRegistry(event_bus)
    detector = CaptionDetector()
    segmenter = FullMaskSegmenter()
    registry.register(detector)
    await registry.set_active(PipelineStage.DETECT, "caption-detector")
    registry.register(segmenter)

    sm = SessionManager(tmp_path)
    sched = PipelineScheduler(
        registry,
        sm,
        mask_cleanup_region_types=["caption", "sfx"],
        mask_cleanup_dilation_px=0,
    )

    session = sm.create(make_image())
    result = await sched.run_stage(session.id, PipelineStage.DETECT)

    assert isinstance(result, DetectionResult)
    assert result.mask is not None
    # Pixel inside the CAPTION bbox (10,10)-(50,50) should be preserved
    assert result.mask[20, 20] == 255
    # Pixel far outside the bbox should be zeroed
    assert result.mask[80, 80] == 0

    # Persisted artifact must reflect the same cleanup
    persisted = sm.get(session.id).artifacts[PipelineStage.DETECT]
    assert persisted.mask[20, 20] == 255
    assert persisted.mask[80, 80] == 0


@pytest.mark.asyncio
async def test_detect_aux_segmenter_mask_unchanged_when_cleanup_disabled(
    tmp_path, event_bus,
):
    """End-to-end: when mask_cleanup_region_types is None, the persisted
    DetectionResult's mask is the unmodified segmenter output."""
    from neko.core.enums import ResourceType
    from neko.providers.base import DetectorProvider, SegmenterProvider

    class CaptionDetector(DetectorProvider):
        name = "caption-detector-nodisable"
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

        async def detect(self, image, *, progress=None):
            region = TextRegion(
                bounding_box=(10.0, 10.0, 50.0, 50.0),
                region_type=RegionType.CAPTION,
                block_type=BlockType.TEXT,
                confidence=0.9,
            )
            return DetectionResult(regions=[region])

    class FullMaskSegmenter(SegmenterProvider):
        name = "full-mask-segmenter-nodisable"
        stage = PipelineStage.DETECT
        resource_type = ResourceType.CPU
        role = "segmenter"

        def __init__(self):
            self._loaded = False

        async def load(self, progress_callback=None):
            self._loaded = True

        async def unload(self):
            self._loaded = False

        @property
        def is_loaded(self):
            return self._loaded

        async def segment(self, image, *, progress=None):
            return np.full((100, 100), 255, dtype=np.uint8)

    registry = ProviderRegistry(event_bus)
    detector = CaptionDetector()
    segmenter = FullMaskSegmenter()
    registry.register(detector)
    await registry.set_active(PipelineStage.DETECT, "caption-detector-nodisable")
    registry.register(segmenter)

    sm = SessionManager(tmp_path)
    sched = PipelineScheduler(
        registry,
        sm,
        mask_cleanup_region_types=None,
        mask_cleanup_dilation_px=0,
    )

    session = sm.create(make_image())
    result = await sched.run_stage(session.id, PipelineStage.DETECT)

    assert isinstance(result, DetectionResult)
    assert result.mask is not None
    # No cleanup ran — all-255 stub mask must be fully intact
    assert result.mask[80, 80] == 255

    # Persisted artifact must also reflect the unmodified mask
    persisted = sm.get(session.id).artifacts[PipelineStage.DETECT]
    assert persisted.mask[80, 80] == 255


# ---------------------------------------------------------------------------
# cancel_current_run
# ---------------------------------------------------------------------------


async def test_cancel_current_run_returns_false_when_idle(scheduler):
    assert scheduler.cancel_current_run("any-page-id") is False


async def test_cancel_current_run_cancels_in_flight(
    session_manager, registry, event_bus,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
    sample_image_bytes,
):
    sched = PipelineScheduler(registry, session_manager, event_bus=event_bus)
    await _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)
    page_id = session_manager.create(sample_image_bytes).id

    # Replace one provider's call with a slow one so we have time to cancel.
    original = mock_translator.translate

    async def slow_translate(*args, **kwargs):
        await asyncio.sleep(10)
        return await original(*args, **kwargs)

    mock_translator.translate = slow_translate

    task = asyncio.create_task(sched.run_all(page_id))
    # Yield so the scheduler reaches the slow stage.
    for _ in range(20):
        await asyncio.sleep(0.05)
        if sched._active_runs.get(page_id) is not None:
            break

    assert sched._active_runs.get(page_id) is not None, "scheduler did not start tracking the page run"
    assert sched.cancel_current_run(page_id) is True

    with pytest.raises(asyncio.CancelledError):
        await task

    assert sched._active_runs.get(page_id) is None


# ---------------------------------------------------------------------------
# Reading order: DETECT stage sorts regions before persist
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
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

        async def detect(self, image, *, progress=None):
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


# ---------------------------------------------------------------------------
# StageProgressAggregator integration: detect stage publishes stage_progress
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_detect_stage_publishes_stage_progress_events(
    session_manager, registry, event_bus,
    mock_detector, mock_segmenter, mock_font_detector,
):
    """Stub providers emit a few progress values; scheduler.run_stage(DETECT)
    surfaces at least 2 stage_progress events ending at progress=1.0 and a
    terminal stage_completed."""
    # Make the mocks emit progress on call.
    original_detect = mock_detector.detect
    async def detect_with_progress(image, *, progress=None):
        if progress:
            progress(0.05, "preprocess")
            progress(0.40, "forward")
            progress(1.0, "postprocess")
        return await original_detect(image)
    mock_detector.detect = detect_with_progress

    original_segment = mock_segmenter.segment
    async def segment_with_progress(image, *, progress=None):
        if progress:
            progress(0.5, "tile-1")
            progress(1.0, "tile-2")
        return await original_segment(image)
    mock_segmenter.segment = segment_with_progress

    original_fonts = mock_font_detector.detect_fonts
    async def detect_fonts_with_progress(image, regions, *, progress=None):
        if progress:
            progress(0.3, "preprocess")
            progress(0.9, "inference")
            progress(1.0, "postprocess")
        return await original_fonts(image, regions)
    mock_font_detector.detect_fonts = detect_fonts_with_progress

    # Match aggregator's expected provider names:
    mock_detector.name = "rtdetr-comic"
    mock_segmenter.name = "ctd-segmenter"
    mock_font_detector.name = "yuzumarker-font"

    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "rtdetr-comic")
    registry.register(mock_segmenter)
    registry.register(mock_font_detector)

    sched = PipelineScheduler(registry, session_manager, event_bus=event_bus)
    session = session_manager.create(make_image())

    queue = event_bus.subscribe(None)  # subscribe to all events

    await sched.run_stage(session.id, PipelineStage.DETECT)
    await asyncio.sleep(0.2)  # let trailing publish drain

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    progress_events = [e for e in events if e["type"] == "stage_progress"]
    completed_events = [e for e in events if e["type"] == "stage_completed"]

    assert len(progress_events) >= 2, f"expected >=2 progress events, got {len(progress_events)}: {progress_events}"
    fractions = [e["progress"] for e in progress_events]
    assert fractions == sorted(fractions), f"progress should be monotone, got {fractions}"
    assert abs(progress_events[-1]["progress"] - 1.0) < 1e-6, f"final={progress_events[-1]['progress']}"
    assert len(completed_events) == 1


@pytest.mark.asyncio
async def test_run_stage_ocr_publishes_per_region_progress(
    monkeypatch, session_manager, registry, event_bus,
    mock_detector, mock_ocr,
):
    """OCR provider emits per-region progress → aggregator forwards as
    stage_progress events on the bus."""
    from neko.core.models import RecognizedText
    from tests.conftest import MockOCR

    async def _emit(self, image, regions, *, progress=None):
        if progress:
            progress(0.5, "reading text 1 of 2")
            # Yield so the head publish task gets a chance to run before
            # the terminal emit overwrites the aggregator's fraction state.
            await asyncio.sleep(0)
            progress(1.0, "reading text 2 of 2")
        return [RecognizedText(region=r, text="hi", confidence=1.0) for r in regions]

    monkeypatch.setattr(MockOCR, "recognize", _emit)

    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    registry.register(mock_ocr)
    await registry.set_active(PipelineStage.OCR, "mock-ocr")

    sched = PipelineScheduler(registry, session_manager, event_bus=event_bus)
    session = session_manager.create(make_image())

    # DETECT first so OCR has its dependency satisfied.
    await sched.run_stage(session.id, PipelineStage.DETECT)

    queue = event_bus.subscribe("stage_progress")

    await sched.run_stage(session.id, PipelineStage.OCR)
    await asyncio.sleep(0.2)  # let trailing publish drain

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    fractions = [e["progress"] for e in events]
    messages = [e["message"] for e in events]
    assert any(abs(f - 0.5) < 1e-6 for f in fractions), events
    assert any(abs(f - 1.0) < 1e-6 for f in fractions), events
    assert "reading text 1 of 2" in messages, messages
    assert "reading text 2 of 2" in messages, messages


@pytest.mark.asyncio
async def test_run_stage_inpaint_publishes_phase_checkpoints(
    monkeypatch, session_manager, registry, event_bus,
    mock_detector, mock_inpainter,
):
    """INPAINT provider emits phase-checkpoint progress → aggregator forwards
    as stage_progress events on the bus."""
    from tests.conftest import MockInpainter

    async def _emit(self, image, regions, mask_data=None, *, progress=None):
        if progress:
            progress(0.0, "preparing mask…")
            # Yield so the head publish task gets a chance to run before
            # the terminal emit overwrites the aggregator's fraction state.
            await asyncio.sleep(0)
            progress(0.5, "filling background…")
            # Yield so the head publish task gets a chance to run before
            # the terminal emit overwrites the aggregator's fraction state.
            await asyncio.sleep(0)
            progress(1.0, "filling background…")
        return image

    monkeypatch.setattr(MockInpainter, "inpaint", _emit)

    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    registry.register(mock_inpainter)
    await registry.set_active(PipelineStage.INPAINT, "mock-inpainter")

    sched = PipelineScheduler(registry, session_manager, event_bus=event_bus)
    session = session_manager.create(make_image())

    # DETECT first so INPAINT has its dependency satisfied.
    await sched.run_stage(session.id, PipelineStage.DETECT)

    queue = event_bus.subscribe("stage_progress")

    await sched.run_stage(session.id, PipelineStage.INPAINT)
    await asyncio.sleep(0.2)  # let trailing publish drain

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    messages = [e["message"] for e in events]
    fractions = [e["progress"] for e in events]
    assert "preparing mask…" in messages, messages
    assert "filling background…" in messages, messages
    assert any(abs(f - 1.0) < 1e-6 for f in fractions), events


@pytest.mark.asyncio
async def test_detect_progress_reaches_one_even_when_aux_fails(
    session_manager, registry, event_bus,
    mock_detector, mock_segmenter, mock_font_detector,
):
    """If an aux raises, the scheduler calls aggregator.mark_provider_done
    so the bar still reaches 1.0 instead of stalling at 0.67."""
    # Primary emits 1.0 normally.
    original_detect = mock_detector.detect
    async def detect_with_progress(image, *, progress=None):
        if progress:
            progress(0.05, "preprocess")
            progress(1.0, "postprocess")
        return await original_detect(image)
    mock_detector.detect = detect_with_progress

    # Segmenter succeeds and emits 1.0.
    original_segment = mock_segmenter.segment
    async def segment_with_progress(image, *, progress=None):
        if progress:
            progress(1.0, "fused")
        return await original_segment(image)
    mock_segmenter.segment = segment_with_progress

    # Font detector raises — scheduler should mark_provider_done.
    async def font_raises(image, regions, *, progress=None):
        raise RuntimeError("font detector exploded")
    mock_font_detector.detect_fonts = font_raises

    # Match aggregator's expected provider names:
    mock_detector.name = "rtdetr-comic"
    mock_segmenter.name = "ctd-segmenter"
    mock_font_detector.name = "yuzumarker-font"

    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "rtdetr-comic")
    registry.register(mock_segmenter)
    registry.register(mock_font_detector)

    sched = PipelineScheduler(registry, session_manager, event_bus=event_bus)
    session = session_manager.create(make_image())
    queue = event_bus.subscribe(None)

    await sched.run_stage(session.id, PipelineStage.DETECT)
    await asyncio.sleep(0.2)

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    progress_events = [e for e in events if e["type"] == "stage_progress"]
    assert progress_events, f"no stage_progress events emitted: {events}"
    assert abs(progress_events[-1]["progress"] - 1.0) < 1e-6, \
        f"bar should reach 1.0 even with aux failure, got {progress_events[-1]['progress']}"
    # stage_completed still fires
    assert any(e["type"] == "stage_completed" for e in events)


# ---------------------------------------------------------------------------
# run_batch
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_batch_completes_all_pages(
    registry, session_manager, event_bus,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    await _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)
    scheduler = PipelineScheduler(registry, session_manager, event_bus=event_bus)

    pages = [session_manager.create(make_image()) for _ in range(3)]
    page_ids = [p.id for p in pages]

    results = await scheduler.run_batch(page_ids)

    for pid in page_ids:
        assert pid in results
        assert "error" not in results[pid]
    for p in pages:
        assert PipelineStage.RENDER in p.artifacts


@pytest.mark.asyncio
async def test_run_batch_one_page_error_others_continue(
    registry, session_manager, event_bus,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    await _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)
    scheduler = PipelineScheduler(registry, session_manager, event_bus=event_bus)

    good = session_manager.create(make_image())
    bad_id = "nonexistent-page-id"

    results = await scheduler.run_batch([bad_id, good.id])

    assert "error" in results[bad_id]
    assert PipelineStage.RENDER in good.artifacts


@pytest.mark.asyncio
async def test_run_batch_cancel_stops_all(
    registry, session_manager, event_bus,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    await _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)

    original_detect = mock_detector.detect
    async def slow_detect(image, progress=None):
        await asyncio.sleep(5)
        return await original_detect(image, progress=progress)
    mock_detector.detect = slow_detect

    scheduler = PipelineScheduler(registry, session_manager, event_bus=event_bus)
    pages = [session_manager.create(make_image()) for _ in range(3)]
    page_ids = [p.id for p in pages]

    task = asyncio.create_task(scheduler.run_batch(page_ids))
    await asyncio.sleep(0.1)
    scheduler.cancel_batch()
    with pytest.raises(asyncio.CancelledError):
        await task


@pytest.mark.asyncio
async def test_translate_receives_page_image(
    scheduler, registry, session_manager,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    """The scheduler must pass the session's page image to translate()."""
    captured: dict = {}

    original_translate = mock_translator.translate

    async def capturing_translate(texts, *, image=None, progress=None):
        captured["image"] = image
        return await original_translate(texts, image=image, progress=progress)

    # Assigning a bare function to the instance attribute intentionally shadows the bound method (no `self`).
    mock_translator.translate = capturing_translate

    await _register_all(
        registry, mock_detector, mock_ocr, mock_translator,
        mock_inpainter, mock_renderer,
    )
    image = make_image()
    session = session_manager.create(image)
    await scheduler.run_stage(session.id, PipelineStage.DETECT)
    await scheduler.run_stage(session.id, PipelineStage.OCR)
    await scheduler.run_stage(session.id, PipelineStage.TRANSLATE)

    assert captured["image"] == image
