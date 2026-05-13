"""Tests that ProviderRegistry emits model_loading / model_loaded log records."""
from __future__ import annotations

import logging
import pytest

from neko.core.enums import PipelineStage, ResourceType
from neko.providers.base import BaseProvider
from neko.runtime.event_bus import EventBus
from neko.runtime.registry import ProviderRegistry


class _FakeProvider(BaseProvider):
    name = "fake-provider"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.CPU

    def __init__(self) -> None:
        self._loaded = False

    async def load(self, progress_callback=None) -> None:
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded


@pytest.mark.asyncio
async def test_registry_logs_model_loading_and_loaded(caplog):
    bus = EventBus()
    registry = ProviderRegistry(bus)
    provider = _FakeProvider()
    registry.register(provider)
    await registry.set_active(PipelineStage.DETECT, "fake-provider")

    with caplog.at_level(logging.INFO, logger="neko.runtime.registry"):
        await registry.get_or_load(PipelineStage.DETECT)

    types = [getattr(r, "event_type", None) for r in caplog.records]
    assert "model_loading" in types
    assert "model_loaded" in types

    loaded = next(r for r in caplog.records if getattr(r, "event_type", None) == "model_loaded")
    assert loaded.provider == "fake-provider"
    assert loaded.stage == "detect"
    assert loaded.duration_ms >= 0
