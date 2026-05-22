"""Scheduler-side tests for the perf.* event emission contract."""
from __future__ import annotations

import asyncio
import logging

import pytest

from neko.core.enums import BlockType, PipelineStage, RegionType, ResourceType
from neko.core.models import DetectionResult, TextRegion
from neko.pipeline.scheduler import PipelineScheduler
from neko.pipeline.session import SessionManager
from neko.providers.base import DetectorProvider
from neko.runtime.event_bus import EventBus
from neko.runtime.perf import gpu_peak, phase
from neko.runtime.registry import ProviderRegistry


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_image() -> bytes:
    import struct, zlib
    raw = b"\x00\xff\xff\xff"
    compressed = zlib.compress(raw)
    def chunk(ctype, data):
        c = ctype + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xffffffff)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", compressed)
        + chunk(b"IEND", b"")
    )


class _PhasedDetector(DetectorProvider):
    name = "phased-detector"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.CPU

    def __init__(self, inference_sleep_s: float = 0.01) -> None:
        self._loaded = False
        self._sleep = inference_sleep_s

    async def load(self, progress_callback=None) -> None:
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    async def detect(self, image: bytes, *, progress=None) -> DetectionResult:
        async with phase("preprocess"):
            await asyncio.sleep(0.002)
        async with phase("inference"), gpu_peak():
            await asyncio.sleep(self._sleep)
        async with phase("postprocess"):
            await asyncio.sleep(0.001)
        return DetectionResult(
            regions=[
                TextRegion(
                    bounding_box=(0.0, 0.0, 10.0, 10.0),
                    region_type=RegionType.BUBBLE,
                    block_type=BlockType.TEXT,
                    confidence=0.9,
                )
            ],
            mask=None,
            metadata={},
        )


@pytest.fixture
def registry():
    return ProviderRegistry(EventBus())


@pytest.fixture
def session_manager(tmp_path):
    return SessionManager(tmp_path)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_perf_stage_record_emitted_with_phases(
    caplog, registry, session_manager,
):
    detector = _PhasedDetector(inference_sleep_s=0.01)
    registry.register(detector)
    await registry.set_active(PipelineStage.DETECT, "phased-detector")

    sched = PipelineScheduler(registry, session_manager)
    session = session_manager.create(_make_image())

    with caplog.at_level(logging.INFO, logger="neko.pipeline.scheduler"):
        await sched.run_stage(session.id, PipelineStage.DETECT)

    perf_records = [r for r in caplog.records if getattr(r, "event_type", None) == "perf.stage"]
    assert len(perf_records) == 1
    rec = perf_records[0]

    assert rec.stage == "detect"
    assert rec.provider == "phased-detector"
    assert rec.role == "primary"
    assert rec.run_id.startswith("r_")
    assert rec.page_id == session.id
    assert "preprocess_ms" in rec.phases
    assert "inference_ms" in rec.phases
    assert "postprocess_ms" in rec.phases
    assert rec.phases["inference_ms"] >= 9.0
    assert rec.stage_total_ms >= rec.phases["inference_ms"]
    assert rec.sema_wait_ms >= 0.0
    assert rec.persist_ms >= 0.0


@pytest.mark.asyncio
async def test_concurrent_stage_dispatch_records_sema_wait(
    caplog, registry, session_manager,
):
    """Second of two concurrent same-semaphore stages must record non-zero sema_wait_ms."""
    detector = _PhasedDetector(inference_sleep_s=0.05)
    registry.register(detector)
    await registry.set_active(PipelineStage.DETECT, "phased-detector")

    # gpu=1 / cpu=1 ensures the second dispatch waits for the first.
    sched = PipelineScheduler(registry, session_manager, gpu=1, cpu=1, network=1)

    s1 = session_manager.create(_make_image())
    s2 = session_manager.create(_make_image())

    with caplog.at_level(logging.INFO, logger="neko.pipeline.scheduler"):
        await asyncio.gather(
            sched.run_stage(s1.id, PipelineStage.DETECT),
            sched.run_stage(s2.id, PipelineStage.DETECT),
        )

    perf_records = [r for r in caplog.records if getattr(r, "event_type", None) == "perf.stage"]
    assert len(perf_records) == 2

    waits = sorted(r.sema_wait_ms for r in perf_records)
    # At least one of the two must have waited measurably — the contention signal we need.
    assert waits[1] >= 10.0


@pytest.mark.asyncio
async def test_run_all_emits_perf_run_with_shared_run_id(
    caplog, registry, session_manager,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    for provider in [mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer]:
        registry.register(provider)
        await registry.set_active(provider.stage, provider.name)

    sched = PipelineScheduler(registry, session_manager)
    session = session_manager.create(_make_image())

    with caplog.at_level(logging.INFO, logger="neko.pipeline.scheduler"):
        await sched.run_all(session.id)

    runs = [r for r in caplog.records if getattr(r, "event_type", None) == "perf.run"]
    stages = [r for r in caplog.records if getattr(r, "event_type", None) == "perf.stage"]

    assert len(runs) == 1
    run_id = runs[0].run_id
    assert run_id.startswith("r_")
    assert runs[0].page_id == session.id
    assert runs[0].total_ms >= 0
    assert set(runs[0].stages) == {"detect", "ocr", "translate", "inpaint", "render"}

    # Every child perf.stage shares the same run_id.
    assert len(stages) == 5
    assert {r.run_id for r in stages} == {run_id}


@pytest.mark.asyncio
async def test_detect_auxiliaries_emit_their_own_perf_stage(
    caplog, registry, session_manager,
    mock_detector, mock_segmenter, mock_font_detector,
):
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    registry.register(mock_segmenter)
    registry.register(mock_font_detector)

    sched = PipelineScheduler(registry, session_manager)
    session = session_manager.create(_make_image())

    with caplog.at_level(logging.INFO, logger="neko.pipeline.scheduler"):
        await sched.run_stage(session.id, PipelineStage.DETECT)

    perf_records = [r for r in caplog.records if getattr(r, "event_type", None) == "perf.stage"]
    roles = sorted(r.role for r in perf_records)
    assert roles == ["font_detector", "primary", "segmenter"]

    # Auxiliaries don't have aux fan-out / persist of their own.
    for r in perf_records:
        if r.role != "primary":
            assert r.aux_fan_out_ms == 0.0
            assert r.persist_ms == 0.0
