from __future__ import annotations

import io
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PIL import Image

from neko.core.enums import BlockType, PipelineStage, RegionType, ResourceType
from neko.providers.detection.gemini_detector import GeminiDetector


def _make_image(width: int = 1000, height: int = 500) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


class FakeAioModels:
    def __init__(self, payload):
        self._payload = payload
        self.calls: list[dict] = []

    async def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(text=json.dumps(self._payload))


def _make_provider(payload) -> tuple[GeminiDetector, FakeAioModels]:
    provider = GeminiDetector(project="p", location="us-central1", model="gemini-2.5-flash")
    fake = FakeAioModels(payload)
    provider._client = SimpleNamespace(aio=SimpleNamespace(models=fake))
    return provider, fake


class TestMetadata:
    def test_class_metadata(self):
        provider = GeminiDetector(project=None, location="l", model="m")
        assert provider.name == "gemini-detect"
        assert provider.stage == PipelineStage.DETECT
        assert provider.resource_type == ResourceType.NETWORK
        assert provider.HF_REPOS == []

    async def test_load_without_adc_raises(self):
        provider = GeminiDetector(project=None, location="l", model="m")
        with patch("neko.providers.detection.gemini_detector.resolve_project", return_value=None):
            with pytest.raises(RuntimeError, match="gcloud auth application-default login"):
                await provider.load()


class TestDetect:
    async def test_denormalizes_boxes_to_pixels(self):
        # box_2d is [ymin, xmin, ymax, xmax] normalized to 0-1000.
        payload = [
            {"box_2d": [100, 200, 300, 400], "region_type": "bubble"},
        ]
        provider, _ = _make_provider(payload)
        result = await provider.detect(_make_image(1000, 500))

        assert len(result.regions) == 1
        region = result.regions[0]
        # x: 200/1000*1000=200 .. 400/1000*1000=400; y: 100/1000*500=50 .. 300/1000*500=150
        assert region.bounding_box == (200.0, 50.0, 400.0, 150.0)
        assert region.region_type == RegionType.BUBBLE
        assert region.block_type == BlockType.TEXT
        assert region.confidence == 0.9

    async def test_maps_all_region_types(self):
        payload = [
            {"box_2d": [0, 0, 100, 100], "region_type": "bubble"},
            {"box_2d": [200, 200, 300, 300], "region_type": "caption"},
            {"box_2d": [400, 400, 500, 500], "region_type": "sfx"},
        ]
        provider, _ = _make_provider(payload)
        result = await provider.detect(_make_image())
        assert [r.region_type for r in result.regions] == [
            RegionType.BUBBLE, RegionType.CAPTION, RegionType.SFX,
        ]

    async def test_mask_is_none(self):
        # The CTD auxiliary segmenter supplies the pixel mask; this primary
        # must return mask=None so the scheduler's aux merge keeps working.
        provider, _ = _make_provider([])
        result = await provider.detect(_make_image())
        assert result.mask is None
        assert result.regions == []

    async def test_clamps_out_of_range_boxes(self):
        payload = [{"box_2d": [-50, 900, 1200, 1100], "region_type": "bubble"}]
        provider, _ = _make_provider(payload)
        result = await provider.detect(_make_image(1000, 500))
        x0, y0, x1, y1 = result.regions[0].bounding_box
        assert 0 <= x0 < x1 <= 1000
        assert 0 <= y0 < y1 <= 500

    async def test_drops_degenerate_boxes(self):
        payload = [
            {"box_2d": [100, 400, 100, 400], "region_type": "bubble"},  # zero area
            {"box_2d": [0, 0, 100, 100], "region_type": "bubble"},
        ]
        provider, _ = _make_provider(payload)
        result = await provider.detect(_make_image())
        assert len(result.regions) == 1

    async def test_drops_tiny_boxes(self):
        # ~1px wide / 0.5px tall on a 1000x500 image — below MIN_BOX_PX,
        # would produce a degenerate crop downstream in OCR.
        payload = [
            {"box_2d": [100, 400, 101, 401], "region_type": "bubble"},
            {"box_2d": [0, 0, 100, 100], "region_type": "bubble"},
        ]
        provider, _ = _make_provider(payload)
        result = await provider.detect(_make_image())
        assert len(result.regions) == 1

    async def test_skips_unknown_region_type(self):
        # The response schema enum is best-effort — an unknown label must be
        # skipped (like RT-DETR skipping unknown class IDs), not crash the page.
        payload = [{"box_2d": [0, 0, 100, 100], "region_type": "panel"}]
        provider, _ = _make_provider(payload)
        result = await provider.detect(_make_image())
        assert result.regions == []

    async def test_unloaded_raises(self):
        provider = GeminiDetector(project="p", location="l", model="m")
        with pytest.raises(RuntimeError, match="before load"):
            await provider.detect(_make_image())
