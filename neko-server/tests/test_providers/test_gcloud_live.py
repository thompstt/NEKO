"""Live smoke tests against real Vertex AI — opt-in only.

Run with: NEKO_GCLOUD_LIVE_TESTS=1 .venv/bin/python -m pytest tests/test_providers/test_gcloud_live.py -q
Requires ADC (`gcloud auth application-default login`) and a default project.
Each test costs real money (fractions of a cent for Gemini; a few cents for
Imagen).
"""
from __future__ import annotations

import io
import os

import pytest
from PIL import Image, ImageDraw

from neko.core.enums import BlockType, RegionType
from neko.core.models import RecognizedText, TextRegion

pytestmark = pytest.mark.skipif(
    os.environ.get("NEKO_GCLOUD_LIVE_TESTS") != "1",
    reason="live gcloud tests are opt-in (set NEKO_GCLOUD_LIVE_TESTS=1)",
)

LOCATION = "us-central1"


def _cjk_font(size: int = 36):
    """PIL's built-in bitmap font is latin-1 only — find a CJK system font."""
    from PIL import ImageFont

    candidates = [
        "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    pytest.skip("no CJK-capable system font found for the live test page")


def _test_page() -> bytes:
    """A synthetic 'manga page': grey page, one black-bordered bubble with text."""
    img = Image.new("RGB", (800, 600), (220, 220, 220))
    draw = ImageDraw.Draw(img)
    draw.ellipse([100, 100, 400, 250], fill=(255, 255, 255), outline=(0, 0, 0), width=3)
    draw.text((160, 150), "こんにちは", fill=(0, 0, 0), font=_cjk_font())
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _bubble_region() -> TextRegion:
    return TextRegion(
        bounding_box=(100.0, 100.0, 400.0, 250.0),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )


async def test_gemini_detect_live():
    from neko.providers.detection.gemini_detector import GeminiDetector

    provider = GeminiDetector(project=None, location=LOCATION, model="gemini-2.5-flash")
    await provider.load()
    result = await provider.detect(_test_page())
    assert len(result.regions) >= 1
    assert result.mask is None


async def test_gemini_ocr_live():
    from neko.providers.ocr.gemini_ocr import GeminiOCRProvider

    provider = GeminiOCRProvider(project=None, location=LOCATION, model="gemini-2.5-flash")
    await provider.load()
    results = await provider.recognize(_test_page(), [_bubble_region()])
    assert len(results) == 1
    assert "こんにちは" in results[0].text


async def test_gemini_translate_live():
    from neko.providers.translation.gemini_translate import GeminiTranslator

    provider = GeminiTranslator(project=None, location=LOCATION, model="gemini-2.5-pro")
    await provider.load()
    texts = [RecognizedText(region=_bubble_region(), text="こんにちは", confidence=1.0)]
    results = await provider.translate(texts, image=_test_page())
    assert len(results) == 1
    assert results[0].translated_text.strip()


async def test_imagen_inpaint_live():
    from neko.providers.inpainting.imagen_inpaint import ImagenInpainter

    provider = ImagenInpainter(
        project=None, location=LOCATION, model="imagen-3.0-capability-001"
    )
    await provider.load()
    result = await provider.inpaint(_test_page(), [_bubble_region()], None)
    out = Image.open(io.BytesIO(result))
    assert out.size == (800, 600)
