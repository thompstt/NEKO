from __future__ import annotations

import io
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image

from neko.core.enums import BlockType, PipelineStage, RegionType, ResourceType
from neko.core.models import TextRegion
from neko.providers.inpainting.imagen_inpaint import ImagenInpainter


def _png(width: int, height: int, color=(255, 255, 255)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _region(x0, y0, x1, y1) -> TextRegion:
    return TextRegion(
        bounding_box=(x0, y0, x1, y1),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )


class FakeAioModels:
    def __init__(self, response):
        self._response = response
        self.calls: list[dict] = []

    async def edit_image(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self._response, Exception):
            raise self._response
        return self._response


def _edit_response(image_bytes: bytes):
    return SimpleNamespace(
        generated_images=[
            SimpleNamespace(image=SimpleNamespace(image_bytes=image_bytes))
        ]
    )


def _make_provider(response) -> tuple[ImagenInpainter, FakeAioModels]:
    provider = ImagenInpainter(
        project="p", location="us-central1", model="imagen-3.0-capability-001"
    )
    fake = FakeAioModels(response)
    provider._client = SimpleNamespace(aio=SimpleNamespace(models=fake))
    return provider, fake


class TestMetadata:
    def test_class_metadata(self):
        provider = ImagenInpainter(project=None, location="l", model="m")
        assert provider.name == "imagen-inpaint"
        assert provider.stage == PipelineStage.INPAINT
        assert provider.resource_type == ResourceType.NETWORK
        assert provider.HF_REPOS == []

    async def test_load_without_adc_raises(self):
        provider = ImagenInpainter(project=None, location="l", model="m")
        with patch("neko.providers.inpainting.imagen_inpaint.resolve_project", return_value=None):
            with pytest.raises(RuntimeError, match="gcloud auth application-default login"):
                await provider.load()


class TestInpaint:
    async def test_composites_edited_pixels_inside_mask_only(self):
        # Original is white; Imagen "returns" all-black. Only masked pixels
        # (the region box) may change.
        provider, fake = _make_provider(_edit_response(_png(100, 80, (0, 0, 0))))
        result = await provider.inpaint(
            _png(100, 80), [_region(10, 10, 30, 30)], None
        )
        out = np.array(Image.open(io.BytesIO(result)).convert("RGB"))
        assert tuple(out[20, 20]) == (0, 0, 0)      # inside mask: edited
        assert tuple(out[60, 70]) == (255, 255, 255)  # outside mask: untouched
        assert len(fake.calls) == 1
        config = fake.calls[0]["config"]
        assert config.edit_mode == "EDIT_MODE_INPAINT_REMOVAL"

    async def test_resizes_response_back_to_source_dimensions(self):
        # Imagen returns a different resolution; output must match input.
        provider, _ = _make_provider(_edit_response(_png(512, 512, (0, 0, 0))))
        result = await provider.inpaint(_png(100, 80), [_region(10, 10, 30, 30)], None)
        out = Image.open(io.BytesIO(result))
        assert out.size == (100, 80)

    async def test_empty_mask_returns_original_without_api_call(self):
        provider, fake = _make_provider(_edit_response(_png(100, 80)))
        original = _png(100, 80)
        result = await provider.inpaint(original, [], None)
        out = np.array(Image.open(io.BytesIO(result)).convert("RGB"))
        assert (out == 255).all()
        assert fake.calls == []

    async def test_no_generated_images_raises_with_safety_hint(self):
        provider, _ = _make_provider(SimpleNamespace(generated_images=[]))
        with pytest.raises(RuntimeError, match="safety"):
            await provider.inpaint(_png(100, 80), [_region(10, 10, 30, 30)], None)

    async def test_null_image_with_rai_reason_raises_with_safety_hint(self):
        provider, _ = _make_provider(SimpleNamespace(
            generated_images=[SimpleNamespace(image=None, rai_filtered_reason="VIOLENCE")]
        ))
        with pytest.raises(RuntimeError, match="VIOLENCE"):
            await provider.inpaint(_png(100, 80), [_region(10, 10, 30, 30)], None)

    async def test_empty_image_bytes_raises_with_safety_hint(self):
        # A filtered edit returns a non-null image object with empty bytes;
        # this must surface the hint, not a cryptic PIL "cannot identify" error.
        provider, _ = _make_provider(SimpleNamespace(
            generated_images=[SimpleNamespace(
                image=SimpleNamespace(image_bytes=b""),
                rai_filtered_reason="CHILD",
            )]
        ))
        with pytest.raises(RuntimeError, match="safety"):
            await provider.inpaint(_png(100, 80), [_region(10, 10, 30, 30)], None)

    async def test_webp_page_is_sent_to_vertex_as_png(self):
        # Pages may be WebP (e.g. hitomi.la downloads); Imagen editing only
        # ingests PNG/JPEG, so the raw reference must be re-encoded to PNG.
        provider, fake = _make_provider(_edit_response(_png(100, 80, (0, 0, 0))))
        buf = io.BytesIO()
        Image.new("RGB", (100, 80), (255, 255, 255)).save(buf, format="WEBP")
        webp_page = buf.getvalue()
        assert webp_page[:4] == b"RIFF"

        await provider.inpaint(webp_page, [_region(10, 10, 30, 30)], None)

        raw_ref = fake.calls[0]["reference_images"][0]
        sent = raw_ref.reference_image.image_bytes
        assert Image.open(io.BytesIO(sent)).format == "PNG"
        assert raw_ref.reference_image.mime_type == "image/png"

    async def test_unloaded_raises(self):
        provider = ImagenInpainter(project="p", location="l", model="m")
        with pytest.raises(RuntimeError, match="before load"):
            await provider.inpaint(_png(10, 10), [_region(0, 0, 5, 5)], None)
