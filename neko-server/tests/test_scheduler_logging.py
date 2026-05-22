"""Tests that scheduler emits stage.complete / page.complete log records."""
from __future__ import annotations

import logging
from unittest.mock import AsyncMock, MagicMock

import pytest

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import DetectionResult
from neko.pipeline.scheduler import PipelineScheduler


class _FakeSession:
    def __init__(self, page_id: str) -> None:
        self.page_id = page_id
        self.image = b"\x89PNG\r\n\x1a\n"  # not real, scheduler doesn't decode
        self.artifacts: dict = {}
        self.recognized_texts: list = []
        self.translated_texts: list = []
        self.cleaned_image: bytes | None = None


class _FakeSessionManager:
    def __init__(self, session: _FakeSession) -> None:
        self._session = session

    def get(self, page_id):
        return self._session

    async def persist_stage(self, page_id, stage, result):
        self._session.artifacts[stage] = result


class _FakeProvider:
    def __init__(self) -> None:
        self.is_loaded = True
        self.resource_type = ResourceType.CPU
        self.stage = PipelineStage.DETECT
        self.name = "fake-detector"
        self.role = "primary"

    async def detect(self, image, *, progress=None):
        return DetectionResult(regions=[], mask=None, metadata={})


@pytest.mark.asyncio
async def test_stage_complete_log_record(caplog):
    session = _FakeSession("page_a83fbc12-9999")
    sessions = _FakeSessionManager(session)

    registry = MagicMock()
    registry.get_or_load = AsyncMock(return_value=_FakeProvider())
    registry.get = MagicMock(return_value=_FakeProvider())
    registry.get_auxiliaries = MagicMock(return_value=[])

    scheduler = PipelineScheduler(registry, sessions)

    with caplog.at_level(logging.INFO, logger="neko.pipeline.scheduler"):
        await scheduler.run_stage("page_a83fbc12-9999", PipelineStage.DETECT)

    matches = [r for r in caplog.records if getattr(r, "event_type", None) == "stage.complete"]
    assert len(matches) == 1
    rec = matches[0]
    assert rec.stage == "detect"
    assert rec.page_id == "page_a83fbc12-9999"
    assert rec.duration_ms >= 0


@pytest.mark.asyncio
async def test_page_complete_log_record(caplog):
    session = _FakeSession("page_a83fbc12-9999")
    # Pre-populate artifacts so run_all skips work and emits page.complete fast.
    session.artifacts = {
        PipelineStage.DETECT: DetectionResult(regions=[], mask=None, metadata={}),
        PipelineStage.OCR: [],
        PipelineStage.TRANSLATE: [],
        PipelineStage.INPAINT: b"",
        PipelineStage.RENDER: b"",
    }
    sessions = _FakeSessionManager(session)
    registry = MagicMock()
    scheduler = PipelineScheduler(registry, sessions)

    with caplog.at_level(logging.INFO, logger="neko.pipeline.scheduler"):
        await scheduler.run_all("page_a83fbc12-9999")

    matches = [r for r in caplog.records if getattr(r, "event_type", None) == "page.complete"]
    assert len(matches) == 1
    rec = matches[0]
    assert rec.page_id == "page_a83fbc12-9999"
    assert rec.duration_ms >= 0
