from __future__ import annotations

import io
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PIL import Image

from neko.core.enums import BlockType, PipelineStage, RegionType, ResourceType
from neko.core.models import TextRegion
from neko.providers.ocr.gemini_ocr import GeminiOCRProvider


def _make_image(width: int = 200, height: int = 100) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


def _make_region(x0: float, y0: float, x1: float, y1: float) -> TextRegion:
    return TextRegion(
        bounding_box=(x0, y0, x1, y1),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )


class FakeAioModels:
    def __init__(self, payload):
        self._payload = payload
        self.calls: list[dict] = []

    async def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(text=json.dumps(self._payload))


def _make_provider(payload) -> tuple[GeminiOCRProvider, FakeAioModels]:
    provider = GeminiOCRProvider(project="p", location="us-central1", model="gemini-2.5-flash")
    fake = FakeAioModels(payload)
    provider._client = SimpleNamespace(aio=SimpleNamespace(models=fake))
    return provider, fake


class TestMetadata:
    def test_class_metadata(self):
        provider = GeminiOCRProvider(project=None, location="l", model="m")
        assert provider.name == "gemini-ocr"
        assert provider.stage == PipelineStage.OCR
        assert provider.resource_type == ResourceType.NETWORK
        assert provider.HF_REPOS == []

    async def test_load_without_adc_raises(self):
        provider = GeminiOCRProvider(project=None, location="l", model="m")
        with patch("neko.providers.ocr.gemini_ocr.resolve_project", return_value=None):
            with pytest.raises(RuntimeError, match="gcloud auth application-default login"):
                await provider.load()


class TestRecognize:
    async def test_recognizes_regions_in_order(self):
        payload = [
            {"index": 0, "text": "こんにちは"},
            {"index": 1, "text": "さようなら"},
        ]
        provider, fake = _make_provider(payload)
        regions = [_make_region(0, 0, 50, 50), _make_region(100, 0, 150, 50)]

        results = await provider.recognize(_make_image(), regions)

        assert [r.text for r in results] == ["こんにちは", "さようなら"]
        assert results[0].region is regions[0]
        assert all(r.confidence == 1.0 for r in results)
        # One API call total: prompt text + one image part per region.
        assert len(fake.calls) == 1
        assert len(fake.calls[0]["contents"]) == 3

    async def test_empty_regions_skips_api(self):
        provider, fake = _make_provider([])
        assert await provider.recognize(_make_image(), []) == []
        assert fake.calls == []

    async def test_index_mismatch_raises(self):
        provider, _ = _make_provider([{"index": 7, "text": "x"}])
        with pytest.raises(RuntimeError, match="indices"):
            await provider.recognize(_make_image(), [_make_region(0, 0, 50, 50)])

    async def test_duplicate_indices_raise(self):
        payload = [
            {"index": 0, "text": "a"},
            {"index": 0, "text": "b"},
            {"index": 1, "text": "c"},
        ]
        provider, _ = _make_provider(payload)
        regions = [_make_region(0, 0, 50, 50), _make_region(100, 0, 150, 50)]
        with pytest.raises(RuntimeError, match="duplicate"):
            await provider.recognize(_make_image(), regions)

    async def test_empty_response_text_raises(self):
        provider, _ = _make_provider([])

        class FakeEmptyModels:
            async def generate_content(self, **kwargs):
                return SimpleNamespace(text=None)

        provider._client = SimpleNamespace(aio=SimpleNamespace(models=FakeEmptyModels()))
        with pytest.raises(RuntimeError, match="empty response"):
            await provider.recognize(_make_image(), [_make_region(0, 0, 50, 50)])

    async def test_clamps_region_crops_to_image_bounds(self):
        # Region extends past the right/bottom edge — crop must not error.
        provider, fake = _make_provider([{"index": 0, "text": "ok"}])
        results = await provider.recognize(
            _make_image(200, 100), [_make_region(150, 50, 400, 300)]
        )
        assert results[0].text == "ok"

    async def test_unloaded_raises(self):
        provider = GeminiOCRProvider(project="p", location="l", model="m")
        with pytest.raises(RuntimeError, match="before load"):
            await provider.recognize(_make_image(), [_make_region(0, 0, 10, 10)])
