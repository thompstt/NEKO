"""Tests for neko.runtime.registry.ProviderRegistry."""
from __future__ import annotations

import asyncio
import pytest

from neko.core.enums import PipelineStage, ProviderStatus
from neko.runtime.event_bus import EventBus
from neko.runtime.registry import ProviderRegistry


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

@pytest.fixture
def event_bus():
    return EventBus()


@pytest.fixture
def registry(event_bus):
    return ProviderRegistry(event_bus)


# ---------------------------------------------------------------------------
# Register & list
# ---------------------------------------------------------------------------

def test_register_and_list(registry, mock_detector):
    registry.register(mock_detector)
    infos = registry.list_providers()
    assert len(infos) == 1
    info = infos[0]
    assert info.name == "mock-detector"
    assert info.stage == PipelineStage.DETECT
    assert info.status == ProviderStatus.NOT_LOADED


def test_list_multiple_providers(registry, mock_detector, mock_ocr):
    registry.register(mock_detector)
    registry.register(mock_ocr)
    names = {i.name for i in registry.list_providers()}
    assert names == {"mock-detector", "mock-ocr"}


# ---------------------------------------------------------------------------
# set_active
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_set_active_valid(registry, mock_detector):
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    assert registry.get_active_name(PipelineStage.DETECT) == "mock-detector"


@pytest.mark.asyncio
async def test_set_active_invalid_raises(registry, mock_detector):
    registry.register(mock_detector)
    with pytest.raises(KeyError):
        await registry.set_active(PipelineStage.DETECT, "nonexistent")


@pytest.mark.asyncio
async def test_set_active_wrong_stage_raises(registry, mock_detector):
    registry.register(mock_detector)
    with pytest.raises(KeyError):
        await registry.set_active(PipelineStage.OCR, "mock-detector")


@pytest.mark.asyncio
async def test_set_active_unloads_outgoing_provider(registry, mock_detector):
    """Switching active provider unloads the previously-active one."""
    other = type(mock_detector)()
    other.name = "mock-detector-2"
    registry.register(mock_detector)
    registry.register(other)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    await mock_detector.load()
    assert mock_detector.is_loaded

    await registry.set_active(PipelineStage.DETECT, "mock-detector-2")
    assert not mock_detector.is_loaded


@pytest.mark.asyncio
async def test_set_active_same_name_does_not_unload(registry, mock_detector):
    """Setting the same name twice is a no-op (no unload call)."""
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    await mock_detector.load()

    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    assert mock_detector.is_loaded


# ---------------------------------------------------------------------------
# get (synchronous — only returns loaded providers)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_returns_none_when_not_loaded(registry, mock_detector):
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    assert registry.get(PipelineStage.DETECT) is None


def test_get_returns_none_with_no_active(registry):
    assert registry.get(PipelineStage.DETECT) is None


@pytest.mark.asyncio
async def test_get_returns_provider_when_loaded(registry, mock_detector):
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    await registry.get_or_load(PipelineStage.DETECT)
    assert registry.get(PipelineStage.DETECT) is mock_detector


# ---------------------------------------------------------------------------
# get_or_load
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_or_load_triggers_load(registry, mock_detector):
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    assert not mock_detector.is_loaded
    provider = await registry.get_or_load(PipelineStage.DETECT)
    assert provider is mock_detector
    assert mock_detector.is_loaded


@pytest.mark.asyncio
async def test_get_or_load_no_active_raises(registry):
    with pytest.raises(KeyError):
        await registry.get_or_load(PipelineStage.DETECT)


@pytest.mark.asyncio
async def test_get_or_load_publishes_events(registry, mock_detector, event_bus):
    queue = event_bus.subscribe()
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    await registry.get_or_load(PipelineStage.DETECT)

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    event_types = [e["stage"] for e in events]
    assert events[0]["stage"] == "detect"
    # model_loading comes first, model_loaded second
    channels_fired = []
    # Re-subscribe for a fresh test — re-read events already collected
    assert any("detect" in str(e) for e in events)
    assert len(events) == 2  # model_loading + model_loaded


@pytest.mark.asyncio
async def test_get_or_load_deduplicates_concurrent_calls(registry, mock_detector):
    """Concurrent get_or_load for the same stage calls provider.load() once."""
    load_count = 0
    original_load = mock_detector.load

    async def counting_load(progress_callback=None):
        nonlocal load_count
        load_count += 1
        await original_load(progress_callback)

    mock_detector.load = counting_load

    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")

    # Fire 5 concurrent get_or_load calls
    results = await asyncio.gather(
        registry.get_or_load(PipelineStage.DETECT),
        registry.get_or_load(PipelineStage.DETECT),
        registry.get_or_load(PipelineStage.DETECT),
        registry.get_or_load(PipelineStage.DETECT),
        registry.get_or_load(PipelineStage.DETECT),
    )

    assert all(r is mock_detector for r in results)
    assert load_count == 1


@pytest.mark.asyncio
async def test_get_or_load_returns_already_loaded(registry, mock_detector):
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    await mock_detector.load()
    # Should return immediately without loading again
    provider = await registry.get_or_load(PipelineStage.DETECT)
    assert provider is mock_detector


# ---------------------------------------------------------------------------
# start_background_load
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_start_background_load(registry, mock_detector):
    registry.register(mock_detector)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    assert not mock_detector.is_loaded
    registry.start_background_load(PipelineStage.DETECT)
    # Yield control so the background task can run
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert mock_detector.is_loaded


# ---------------------------------------------------------------------------
# list_providers status reflects loading state
# ---------------------------------------------------------------------------

def test_list_providers_shows_ready_after_load(registry, mock_detector):
    registry.register(mock_detector)
    # Manually mark as loaded
    mock_detector._loaded = True
    infos = registry.list_providers()
    assert infos[0].status == ProviderStatus.READY


# ---------------------------------------------------------------------------
# get_auxiliaries
# ---------------------------------------------------------------------------

def test_get_auxiliaries_empty_when_no_auxiliaries(registry, mock_detector):
    registry.register(mock_detector)
    assert registry.get_auxiliaries(PipelineStage.DETECT) == []


def test_get_auxiliaries_returns_segmenter(registry, mock_detector, mock_segmenter):
    registry.register(mock_detector)
    registry.register(mock_segmenter)
    auxs = registry.get_auxiliaries(PipelineStage.DETECT)
    assert len(auxs) == 1
    assert auxs[0].role == "segmenter"


def test_get_auxiliaries_returns_both(registry, mock_detector, mock_segmenter, mock_font_detector):
    registry.register(mock_detector)
    registry.register(mock_segmenter)
    registry.register(mock_font_detector)
    auxs = registry.get_auxiliaries(PipelineStage.DETECT)
    roles = {a.role for a in auxs}
    assert roles == {"segmenter", "font_detector"}


def test_get_auxiliaries_excludes_primary(registry, mock_detector, mock_segmenter):
    registry.register(mock_detector)
    registry.register(mock_segmenter)
    auxs = registry.get_auxiliaries(PipelineStage.DETECT)
    for a in auxs:
        assert a.role != "primary"


def test_get_auxiliaries_wrong_stage_empty(registry, mock_segmenter):
    registry.register(mock_segmenter)
    assert registry.get_auxiliaries(PipelineStage.OCR) == []
