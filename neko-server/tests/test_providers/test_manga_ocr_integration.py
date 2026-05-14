"""Opt-in smoke test that downloads the real manga-ocr ONNX bundle and OCRs a generated panel.

Run with: pytest -m slow tests/test_providers/test_manga_ocr_integration.py

Skips automatically if:
  - No system Japanese font is available to generate the fixture.
  - `optimum` (with the onnxruntime extras) isn't installed.
"""
from __future__ import annotations

import asyncio
import io
import re
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from neko.core.enums import BlockType, RegionType
from neko.core.models import TextRegion
from neko.providers.ocr.manga_ocr import MangaOcrProvider
from neko.runtime import hf_resolver, ranged_transfer
from neko.runtime.download_manager import DownloadManager
from neko.runtime.event_bus import EventBus
from neko.runtime.model_registry import ModelRegistry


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
def loaded_provider() -> MangaOcrProvider:
    try:
        import optimum.onnxruntime  # noqa: F401
    except ImportError:
        pytest.skip("optimum[onnxruntime] not installed.")

    cache_dir = Path.home() / ".neko" / "models"
    cache_dir.mkdir(parents=True, exist_ok=True)

    event_bus = EventBus()
    model_registry = ModelRegistry(cache_dir=cache_dir)
    # Register both repos so DownloadManager.ensure works for either.
    model_registry.add(
        repo_id=MangaOcrProvider.HF_REPO_ONNX,
        filename=MangaOcrProvider.HF_FILE_ENCODER,
        stage="ocr",
        builtin=True,
        extra_files=[
            MangaOcrProvider.HF_FILE_DECODER,
            MangaOcrProvider.HF_FILE_PROCESSOR,
            MangaOcrProvider.HF_FILE_GEN_CONFIG,
            MangaOcrProvider.HF_FILE_ONNX_CONFIG,
        ],
    )
    model_registry.add(
        repo_id=MangaOcrProvider.HF_REPO_TOKENIZER,
        filename=MangaOcrProvider.HF_FILE_VOCAB,
        stage="ocr",
        builtin=True,
        extra_files=[
            MangaOcrProvider.HF_FILE_TOKENIZER_CFG,
            MangaOcrProvider.HF_FILE_SPECIAL_TOKENS,
        ],
    )

    download_manager = DownloadManager(
        cache_dir=cache_dir,
        event_bus=event_bus,
        registry=model_registry,
        resolver=hf_resolver,
        transfer=ranged_transfer.fetch,
    )
    asyncio.run(download_manager.start())

    p = MangaOcrProvider(downloads=download_manager)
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
    # Match if 'こ' appears — same loose check as the PaddleOCR-VL integration
    # test. The model can differ on a stroke or punctuation but hiragana 'こ'
    # is a reliable single-char anchor when the source is "こんにちは".
    assert re.search(r"[こ]", recognized), f"got: {recognized!r}"
