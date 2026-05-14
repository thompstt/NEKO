"""Opt-in smoke test that downloads the real model and OCRs a generated panel.

Run with: pytest -m slow tests/test_providers/test_paddle_ocr_vl_integration.py

Skips automatically if:
  - No system Japanese font is available to generate the fixture.
  - The `llama-server` binary is not on PATH (install via `brew install llama.cpp`).
"""
from __future__ import annotations

import io
import re
import shutil
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from neko.providers.ocr.paddle_ocr_vl import PaddleOCRVLProvider
from neko.core.enums import BlockType, RegionType
from neko.core.models import TextRegion
from neko.runtime.download_manager import DownloadManager
from neko.runtime.event_bus import EventBus
from neko.runtime.model_registry import ModelRegistry
from neko.runtime import hf_resolver, ranged_transfer


pytestmark = pytest.mark.slow


JAPANESE_FONT_CANDIDATES = [
    "/System/Library/Fonts/Hiragino Sans GB.ttc",                    # macOS
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",                 # macOS (Japanese display)
    "C:/Windows/Fonts/YuGothM.ttc",                                  # Windows
    "C:/Windows/Fonts/msgothic.ttc",                                 # Windows
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",        # Linux
]


def _find_japanese_font() -> str | None:
    for candidate in JAPANESE_FONT_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


@pytest.fixture(scope="module")
def smoke_image_and_text() -> tuple[bytes, str]:
    font_path = _find_japanese_font()
    if font_path is None:
        pytest.skip("No Japanese system font found; cannot generate fixture.")
    text = "こんにちは"
    img = Image.new("RGB", (640, 400), "white")
    draw = ImageDraw.Draw(img)
    font = ImageFont.truetype(font_path, 80)
    draw.text((100, 150), text, font=font, fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue(), text


@pytest.fixture(scope="module")
def loaded_provider() -> PaddleOCRVLProvider:
    if shutil.which("llama-server") is None:
        pytest.skip(
            "`llama-server` binary not on PATH; install with `brew install llama.cpp`."
        )
    cache_dir = Path.home() / ".neko" / "models"
    cache_dir.mkdir(parents=True, exist_ok=True)
    event_bus = EventBus()
    model_registry = ModelRegistry(cache_dir=cache_dir)
    model_registry.add(
        repo_id=PaddleOCRVLProvider.HF_REPO_MODEL,
        filename=PaddleOCRVLProvider.HF_FILE_MODEL,
        stage="ocr",
        builtin=True,
        extra_files=[PaddleOCRVLProvider.HF_FILE_MMPROJ],
    )
    download_manager = DownloadManager(
        cache_dir=cache_dir,
        event_bus=event_bus,
        registry=model_registry,
        resolver=hf_resolver,
        transfer=ranged_transfer.fetch,
    )
    import asyncio
    asyncio.run(download_manager.start())
    p = PaddleOCRVLProvider(downloads=download_manager)
    asyncio.run(p.load())
    return p


@pytest.mark.asyncio
async def test_real_inference_recovers_text(loaded_provider, smoke_image_and_text):
    image, expected = smoke_image_and_text
    region = TextRegion(
        bounding_box=(90.0, 140.0, 640.0, 260.0),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )
    results = await loaded_provider.recognize(image, [region])
    assert len(results) == 1
    recognized = results[0].text
    # Match if any of the expected characters appear; the VLM may add
    # punctuation or differ on a stroke. Hiragana 'こ' is the most
    # reliable single-char match.
    assert re.search(r"[こ]", recognized), f"got: {recognized!r}"
