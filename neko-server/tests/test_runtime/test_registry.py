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


# ---------------------------------------------------------------------------
# iter_role_chain
# ---------------------------------------------------------------------------

from neko.providers.base import (
    DetectorProvider, OCRProvider, TranslatorProvider, InpainterProvider,
    SegmenterProvider, FontDetectorProvider, RendererProvider,
)


def _make_named_provider(base_cls, name, stage, role="primary",
                          resource_type=None):
    from neko.core.enums import ResourceType
    rt = resource_type or ResourceType.CPU

    class _P(base_cls):
        def __init__(self):
            self._loaded = False
        async def load(self, progress_callback=None): self._loaded = True
        async def unload(self): self._loaded = False
        @property
        def is_loaded(self): return self._loaded
        async def detect(self, image): return None
        async def recognize(self, image, regions): return []
        async def translate(self, texts): return []
        async def inpaint(self, image, regions, mask_data=None): return image
        async def segment(self, image): return None
        async def detect_fonts(self, image, regions): return []
        async def render(self, image, translations): return image

    p = _P()
    p.name = name
    p.stage = stage
    p.role = role
    p.resource_type = rt
    return p


class TestIterRoleChain:
    def test_active_first_then_other_primaries_in_fallback_order(self, registry):
        aot = _make_named_provider(InpainterProvider, "aot", PipelineStage.INPAINT)
        lama = _make_named_provider(InpainterProvider, "lama", PipelineStage.INPAINT)
        registry.register(aot)
        registry.register(lama)
        registry._active[PipelineStage.INPAINT] = "lama"

        chain = list(registry.iter_role_chain(PipelineStage.INPAINT, "primary"))
        names = [p.name for p in chain]
        assert names == ["lama", "aot"]

    def test_inpaint_default_order_is_aot_lama(self, registry):
        aot = _make_named_provider(InpainterProvider, "aot", PipelineStage.INPAINT)
        lama = _make_named_provider(InpainterProvider, "lama", PipelineStage.INPAINT)
        registry.register(aot); registry.register(lama)
        # No active set → chain follows the FALLBACK_ORDER list directly.
        chain = list(registry.iter_role_chain(PipelineStage.INPAINT, "primary"))
        assert [p.name for p in chain] == ["aot", "lama"]

    def test_skips_providers_with_wrong_role(self, registry):
        primary = _make_named_provider(DetectorProvider, "rtdetr-comic", PipelineStage.DETECT)
        seg = _make_named_provider(SegmenterProvider, "ctd-segmenter",
                                    PipelineStage.DETECT, role="segmenter")
        registry.register(primary); registry.register(seg)
        chain = list(registry.iter_role_chain(PipelineStage.DETECT, "primary"))
        assert [p.name for p in chain] == ["rtdetr-comic"]

    def test_role_with_no_fallback_yields_active_only(self, registry):
        seg = _make_named_provider(SegmenterProvider, "ctd-segmenter",
                                    PipelineStage.DETECT, role="segmenter")
        registry.register(seg)
        chain = list(registry.iter_role_chain(PipelineStage.DETECT, "segmenter"))
        assert [p.name for p in chain] == ["ctd-segmenter"]

    def test_unknown_active_provider_still_yields_fallback_siblings(self, registry):
        aot = _make_named_provider(InpainterProvider, "aot", PipelineStage.INPAINT)
        lama = _make_named_provider(InpainterProvider, "lama", PipelineStage.INPAINT)
        registry.register(aot); registry.register(lama)
        registry._active[PipelineStage.INPAINT] = "nonexistent"
        chain = list(registry.iter_role_chain(PipelineStage.INPAINT, "primary"))
        # Active is unknown → skipped; remaining items in FALLBACK_ORDER yielded in order.
        assert [p.name for p in chain] == ["aot", "lama"]

    def test_active_provider_with_non_matching_role_is_skipped(self, registry):
        # Reproduces the production case: active is the primary detector,
        # but iter_role_chain is asked for the segmenter role. The active
        # must be skipped and the iterator must fall through to the
        # else-branch (no FALLBACK_ORDER entry for segmenter).
        rtdetr = _make_named_provider(DetectorProvider, "rtdetr-comic", PipelineStage.DETECT)
        seg = _make_named_provider(SegmenterProvider, "ctd-segmenter",
                                    PipelineStage.DETECT, role="segmenter")
        registry.register(rtdetr)
        registry.register(seg)
        registry._active[PipelineStage.DETECT] = "rtdetr-comic"

        chain = list(registry.iter_role_chain(PipelineStage.DETECT, "segmenter"))
        assert [p.name for p in chain] == ["ctd-segmenter"]


# ---------------------------------------------------------------------------
# preload_with_fallback
# ---------------------------------------------------------------------------

class _CapturingBus:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []
    async def publish(self, event_type, payload):
        self.events.append((event_type, payload))


@pytest.fixture
def capturing_bus():
    return _CapturingBus()


@pytest.fixture
def registry_with_bus(capturing_bus):
    return ProviderRegistry(capturing_bus)


class _FailingOCR(OCRProvider):
    """Failing OCR provider whose name appears first in the OCR fallback chain."""
    name = "paddleocr-vl"
    stage = PipelineStage.OCR
    role = "primary"
    def __init__(self):
        from neko.core.enums import ResourceType
        self.resource_type = ResourceType.GPU
        self._loaded = False
    async def load(self, progress_callback=None):
        raise RuntimeError("model file missing")
    async def unload(self): self._loaded = False
    @property
    def is_loaded(self): return self._loaded
    async def recognize(self, image, regions): return []


class TestPreloadWithFallbackSuccessPath:
    @pytest.mark.asyncio
    async def test_active_loads_successfully_returns_active(self, registry_with_bus, capturing_bus):
        rtdetr = _make_named_provider(DetectorProvider, "rtdetr-comic", PipelineStage.DETECT)
        registry_with_bus.register(rtdetr)
        registry_with_bus._active[PipelineStage.DETECT] = "rtdetr-comic"

        result = await registry_with_bus.preload_with_fallback(PipelineStage.DETECT, "primary")
        assert result is rtdetr
        assert rtdetr.is_loaded
        # Exactly one model_loaded event, no model_load_error events.
        types = [e[0] for e in capturing_bus.events]
        assert "model_loaded" in types
        assert "model_load_error" not in types

    @pytest.mark.asyncio
    async def test_already_loaded_provider_returns_without_reloading(
        self, registry_with_bus, capturing_bus
    ):
        # If a provider is already loaded (e.g., from a prior preload),
        # preload_with_fallback returns it WITHOUT calling load() again
        # and WITHOUT emitting a redundant model_loaded event.
        rtdetr = _make_named_provider(DetectorProvider, "rtdetr-comic", PipelineStage.DETECT)
        registry_with_bus.register(rtdetr)
        registry_with_bus._active[PipelineStage.DETECT] = "rtdetr-comic"

        # Pre-load via direct flag flip (bypasses load() entirely so we'd
        # detect a re-load by seeing a model_loaded event we didn't expect).
        rtdetr._loaded = True
        load_calls = []
        original_load = rtdetr.load
        async def _tracking_load(*args, **kwargs):
            load_calls.append(1)
            await original_load(*args, **kwargs)
        rtdetr.load = _tracking_load

        result = await registry_with_bus.preload_with_fallback(PipelineStage.DETECT, "primary")
        assert result is rtdetr
        assert load_calls == []  # load() was never called
        # No model_loaded event because the provider was already loaded.
        types = [e[0] for e in capturing_bus.events]
        assert "model_loaded" not in types
        assert "model_load_error" not in types


class TestPreloadWithFallbackFallsBack:
    @pytest.mark.asyncio
    async def test_active_fails_fallback_loads_active_swapped(
        self, registry_with_bus, capturing_bus
    ):
        # Use OCR stage: fallback chain is ["manga-ocr", "paddleocr-vl"],
        # neither is in the eligibility skip list. The active is set to
        # "paddleocr-vl" so iter_role_chain yields it first regardless of
        # FALLBACK_ORDER position.
        paddle = _FailingOCR()
        manga = _make_named_provider(OCRProvider, "manga-ocr", PipelineStage.OCR)
        registry_with_bus.register(paddle)
        registry_with_bus.register(manga)
        registry_with_bus._active[PipelineStage.OCR] = "paddleocr-vl"

        result = await registry_with_bus.preload_with_fallback(PipelineStage.OCR, "primary")
        assert result is manga
        # _active swapped to the one that loaded.
        assert registry_with_bus.get_active_name(PipelineStage.OCR) == "manga-ocr"
        # One error for paddleocr-vl, one success for manga-ocr.
        types = [e[0] for e in capturing_bus.events]
        assert "model_load_error" in types
        assert "model_loaded" in types


class TestPreloadWithFallbackAllFail:
    @pytest.mark.asyncio
    async def test_all_fail_returns_none_emits_error_per_attempt(
        self, registry_with_bus, capturing_bus
    ):
        # Use OCR stage: fallback chain is ["manga-ocr", "paddleocr-vl"],
        # neither is in the eligibility skip list. The active is set to
        # "paddleocr-vl" so iter_role_chain yields it first regardless of
        # FALLBACK_ORDER position.
        paddle = _FailingOCR()

        class _AlsoFailingOCR(OCRProvider):
            name = "manga-ocr"
            stage = PipelineStage.OCR
            role = "primary"
            def __init__(self):
                from neko.core.enums import ResourceType
                self.resource_type = ResourceType.CPU
                self._loaded = False
            async def load(self, progress_callback=None):
                raise RuntimeError("model file missing")
            async def unload(self): pass
            @property
            def is_loaded(self): return self._loaded
            async def recognize(self, image, regions): return []

        registry_with_bus.register(paddle)
        registry_with_bus.register(_AlsoFailingOCR())
        registry_with_bus._active[PipelineStage.OCR] = "paddleocr-vl"

        result = await registry_with_bus.preload_with_fallback(PipelineStage.OCR, "primary")
        assert result is None
        # Two model_load_error events, no model_loaded.
        types = [e[0] for e in capturing_bus.events]
        assert types.count("model_load_error") == 2
        assert "model_loaded" not in types


class TestPreloadWithFallbackEligibility:
    @pytest.mark.asyncio
    async def test_deepl_without_api_key_is_skipped(
        self, registry_with_bus, capturing_bus
    ):
        from neko.providers.translation.deepl import DeepLTranslator
        from neko.providers.translation.google_translate import GoogleTranslator
        deepl = DeepLTranslator(api_key=None)
        gt = GoogleTranslator(api_key="fake-key")
        registry_with_bus.register(deepl)
        registry_with_bus.register(gt)
        registry_with_bus._active[PipelineStage.TRANSLATE] = "deepl"

        result = await registry_with_bus.preload_with_fallback(PipelineStage.TRANSLATE, "primary")
        assert result is gt
        # No model_load_error for DeepL — it was skipped, not attempted.
        for evt_type, payload in capturing_bus.events:
            if evt_type == "model_load_error":
                assert payload["provider"] != "deepl"


# ---------------------------------------------------------------------------
# Gcloud / Vertex AI eligibility and fallback chains
# ---------------------------------------------------------------------------

class TestGcloudEligibility:
    def _provider(self, name: str):
        from types import SimpleNamespace
        return SimpleNamespace(name=name, _project=None)

    def test_gcloud_provider_ineligible_without_adc(self):
        from unittest.mock import patch
        from neko.runtime.registry import _provider_eligible
        with patch("neko.providers.gcloud.vertex_eligible", return_value=(False, "Google Cloud ADC not configured")):
            for name in ("gemini-detect", "gemini-ocr", "gemini-translate", "imagen-inpaint"):
                eligible, reason = _provider_eligible(self._provider(name))
                assert eligible is False
                assert "ADC" in reason

    def test_gcloud_provider_eligible_with_adc(self):
        from unittest.mock import patch
        from neko.runtime.registry import _provider_eligible
        with patch("neko.providers.gcloud.vertex_eligible", return_value=(True, None)):
            eligible, reason = _provider_eligible(self._provider("gemini-translate"))
            assert eligible is True
            assert reason is None

    def test_fallback_chains_keep_local_first(self):
        from neko.core.enums import PipelineStage
        from neko.runtime.registry import FALLBACK_ORDER
        assert FALLBACK_ORDER[(PipelineStage.DETECT, "primary")] == [
            "rtdetr-comic", "gemini-detect",
        ]
        assert FALLBACK_ORDER[(PipelineStage.OCR, "primary")] == [
            "manga-ocr", "paddleocr-vl", "gemini-ocr",
        ]
        assert FALLBACK_ORDER[(PipelineStage.TRANSLATE, "primary")] == [
            "deepl", "google-translate", "gemini-translate",
        ]
        assert FALLBACK_ORDER[(PipelineStage.INPAINT, "primary")] == [
            "aot", "lama", "imagen-inpaint",
        ]
