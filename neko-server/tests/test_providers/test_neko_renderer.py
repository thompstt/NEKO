from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import (
    BlockType, FontHints, RecognizedText, RegionType,
    TextRegion, TranslatedText,
)
from neko.providers.rendering.neko_renderer import NekoRenderer


def _make_image_bytes(w: int, h: int, color=(255, 255, 255)) -> bytes:
    img = Image.new("RGB", (w, h), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _translation(text: str, bbox=(50.0, 50.0, 350.0, 150.0), hints=None) -> TranslatedText:
    region = TextRegion(
        bounding_box=bbox,
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
        font_hints=hints,
    )
    rt = RecognizedText(region=region, text="日本語", confidence=1.0)
    return TranslatedText(original=rt, translated_text=text)


class TestNekoRendererMetadata:
    def test_class_metadata(self):
        assert NekoRenderer.name == "neko-renderer"
        assert NekoRenderer.stage == PipelineStage.RENDER
        assert NekoRenderer.resource_type == ResourceType.CPU


class TestNekoRendererLoad:
    @pytest.mark.asyncio
    async def test_load_uses_bundled_font_when_no_override(self):
        r = NekoRenderer(font_path=None)
        await r.load()
        assert r.is_loaded
        assert "assets/fonts/ComicNeue-Regular.ttf" in r._resolved_font_path.as_posix()

    @pytest.mark.asyncio
    async def test_load_uses_override_font_path(self, tmp_path):
        from importlib.resources import files
        src = files("neko") / "assets" / "fonts" / "Bangers-Regular.ttf"
        dest = tmp_path / "custom.ttf"
        dest.write_bytes(src.read_bytes())

        r = NekoRenderer(font_path=str(dest))
        await r.load()
        assert r._resolved_font_path == dest


class TestNekoRendererRender:
    @pytest.mark.asyncio
    async def test_empty_translations_returns_unchanged_image(self):
        r = NekoRenderer(font_path=None)
        await r.load()
        img_bytes = _make_image_bytes(200, 100, color=(128, 64, 200))
        out_bytes = await r.render(img_bytes, translations=[])
        before = np.array(Image.open(io.BytesIO(img_bytes)))
        after = np.array(Image.open(io.BytesIO(out_bytes)))
        assert np.array_equal(before, after)

    @pytest.mark.asyncio
    async def test_skips_empty_translation_text(self):
        r = NekoRenderer(font_path=None)
        await r.load()
        img_bytes = _make_image_bytes(400, 200, color=(255, 255, 255))
        out_bytes = await r.render(img_bytes, translations=[_translation("   ")])
        before = np.array(Image.open(io.BytesIO(img_bytes)))
        after = np.array(Image.open(io.BytesIO(out_bytes)))
        assert np.array_equal(before, after)

    @pytest.mark.asyncio
    async def test_draws_dark_text_near_bbox_center(self):
        r = NekoRenderer(font_path=None)
        await r.load()
        img_bytes = _make_image_bytes(400, 200, color=(255, 255, 255))
        hints = FontHints(
            text_color=(0, 0, 0),
            stroke_color=(255, 255, 255),
            stroke_width=0.0,
            font_size=0.0,
            line_spacing=1.0,
            direction="horizontal",
            angle=0.0,
        )
        bbox = (50.0, 50.0, 350.0, 150.0)
        out_bytes = await r.render(img_bytes, translations=[_translation("HI", bbox=bbox, hints=hints)])
        after = np.array(Image.open(io.BytesIO(out_bytes)))

        gray = after.mean(axis=2)
        dark = gray < 100
        assert dark.any(), "no text drawn"
        ys, xs = np.where(dark)
        cx, cy = xs.mean(), ys.mean()
        assert abs(cx - 200) < 25, f"centroid x={cx} off from 200"
        assert abs(cy - 100) < 25, f"centroid y={cy} off from 100"


@pytest.mark.asyncio
async def test_progress_emits_per_translation_fractions():
    import io as _io
    from PIL import Image
    from neko.providers.rendering.neko_renderer import NekoRenderer
    from neko.core.models import RecognizedText, TextRegion, TranslatedText
    from neko.core.enums import BlockType, RegionType

    r = NekoRenderer()
    await r.load()

    img = Image.new("RGB", (400, 300), "white")
    buf = _io.BytesIO(); img.save(buf, format="PNG")

    def _t(i):
        region = TextRegion(
            bounding_box=(10.0 + i * 80, 10.0, 80.0 + i * 80, 80.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=1.0,
        )
        return TranslatedText(
            original=RecognizedText(region=region, text="ja", confidence=1.0),
            translated_text=f"hi{i}",
        )

    translations = [_t(i) for i in range(3)]
    events: list[tuple[float, str]] = []

    await r.render(
        buf.getvalue(), translations,
        progress=lambda f, m: events.append((f, m)),
    )

    fractions = [round(f, 6) for f, _ in events]
    assert fractions[-1] == 1.0
    assert fractions == sorted(fractions)
    assert len(events) == 3
    for i, (frac, msg) in enumerate(events):
        assert msg == f"rendering text {i + 1} of 3"
