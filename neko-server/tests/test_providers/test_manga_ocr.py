"""Tests for the manga-ocr OCR provider."""
from __future__ import annotations

import io
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from neko.core.enums import BlockType, PipelineStage, RegionType, ResourceType
from neko.core.models import TextRegion
from neko.providers.ocr.manga_ocr import MangaOcrProvider


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------


class TestMetadata:
    def test_name(self):
        assert MangaOcrProvider.name == "manga-ocr"

    def test_stage(self):
        assert MangaOcrProvider.stage == PipelineStage.OCR

    def test_resource_type(self):
        # manga-ocr ONNX is CPU-friendly; the model is small enough that
        # GPU offload wouldn't materially help on the targets we care about.
        assert MangaOcrProvider.resource_type == ResourceType.CPU

    def test_onnx_repo_constants(self):
        assert MangaOcrProvider.HF_REPO_ONNX == "onnx-community/manga-ocr-base-ONNX"
        assert MangaOcrProvider.HF_FILE_ENCODER.endswith("encoder_model.onnx")
        assert MangaOcrProvider.HF_FILE_DECODER.endswith("decoder_model.onnx")

    def test_tokenizer_repo_constants(self):
        assert MangaOcrProvider.HF_REPO_TOKENIZER == "kha-white/manga-ocr-base"
        assert MangaOcrProvider.HF_FILE_VOCAB == "vocab.txt"

    def test_not_loaded_initially(self):
        p = MangaOcrProvider(downloads=None)
        assert not p.is_loaded


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class FakeDownloadManager:
    """DownloadManager double that records ensure calls."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    async def ensure(self, repo, filename):
        self.calls.append((repo, filename))
        return f"/fake/{repo}/{filename}"


def _png_bytes(size=(400, 300), color="white") -> bytes:
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _region(x0=10.0, y0=10.0, x1=110.0, y1=110.0,
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT) -> TextRegion:
    return TextRegion(
        bounding_box=(x0, y0, x1, y1),
        region_type=region_type,
        block_type=block_type,
        confidence=0.9,
    )


# ---------------------------------------------------------------------------
# _should_ocr filtering
# ---------------------------------------------------------------------------


class TestShouldOcr:
    def setup_method(self):
        self.p = MangaOcrProvider(downloads=None)

    def test_bubble_text_is_ocrd(self):
        r = _region(region_type=RegionType.BUBBLE, block_type=BlockType.TEXT)
        assert self.p._should_ocr(r)

    def test_caption_text_is_ocrd(self):
        r = _region(region_type=RegionType.CAPTION, block_type=BlockType.TEXT)
        assert self.p._should_ocr(r)

    def test_sfx_text_is_accepted(self):
        # Region-type routing is the scheduler's responsibility; the provider
        # only filters by block_type.
        r = _region(region_type=RegionType.SFX, block_type=BlockType.TEXT)
        assert self.p._should_ocr(r)

    def test_non_text_block_is_skipped(self):
        r = _region(region_type=RegionType.BUBBLE, block_type=BlockType.PICTURE)
        assert not self.p._should_ocr(r)


# ---------------------------------------------------------------------------
# load() — verify DownloadManager calls + lazy import of optimum
# ---------------------------------------------------------------------------


class TestLoad:
    @pytest.mark.asyncio
    async def test_load_fetches_onnx_and_tokenizer_bundles(self):
        downloads = FakeDownloadManager()
        provider = MangaOcrProvider(downloads=downloads)

        # Patch the optimum + transformers imports inside load() so we don't
        # touch HF or any real model loading.
        with patch.dict(
            "sys.modules",
            {
                "optimum.onnxruntime": MagicMock(
                    ORTModelForVision2Seq=MagicMock(
                        from_pretrained=MagicMock(return_value=MagicMock(name="model"))
                    ),
                ),
                "transformers": MagicMock(
                    AutoTokenizer=MagicMock(
                        from_pretrained=MagicMock(return_value=MagicMock(name="tokenizer"))
                    ),
                    AutoImageProcessor=MagicMock(
                        from_pretrained=MagicMock(return_value=MagicMock(name="processor"))
                    ),
                ),
            },
        ):
            await provider.load()

        repos_touched = {repo for repo, _ in downloads.calls}
        assert MangaOcrProvider.HF_REPO_ONNX in repos_touched
        assert MangaOcrProvider.HF_REPO_TOKENIZER in repos_touched

        encoder_files = [f for r, f in downloads.calls if r == MangaOcrProvider.HF_REPO_ONNX]
        assert MangaOcrProvider.HF_FILE_ENCODER in encoder_files
        assert MangaOcrProvider.HF_FILE_DECODER in encoder_files

        tokenizer_files = [f for r, f in downloads.calls if r == MangaOcrProvider.HF_REPO_TOKENIZER]
        assert MangaOcrProvider.HF_FILE_VOCAB in tokenizer_files

        assert provider.is_loaded

    @pytest.mark.asyncio
    async def test_load_emits_progress(self):
        downloads = FakeDownloadManager()
        provider = MangaOcrProvider(downloads=downloads)
        events: list[tuple[float, str]] = []

        with patch.dict(
            "sys.modules",
            {
                "optimum.onnxruntime": MagicMock(
                    ORTModelForVision2Seq=MagicMock(from_pretrained=MagicMock(return_value=MagicMock())),
                ),
                "transformers": MagicMock(
                    AutoTokenizer=MagicMock(from_pretrained=MagicMock(return_value=MagicMock())),
                    AutoImageProcessor=MagicMock(from_pretrained=MagicMock(return_value=MagicMock())),
                ),
            },
        ):
            await provider.load(progress_callback=lambda frac, msg: events.append((frac, msg)))

        # Should reach 0.0 -> 1.0 monotonically.
        fractions = [f for f, _ in events]
        assert fractions[0] == 0.0
        assert fractions[-1] == 1.0
        assert fractions == sorted(fractions)


# ---------------------------------------------------------------------------
# recognize() with a pre-loaded fake model
# ---------------------------------------------------------------------------


def _make_loaded_provider(canned_text: str = "テスト"):
    """Return a MangaOcrProvider with the internals stubbed to return `canned_text`."""
    p = MangaOcrProvider(downloads=None)

    # Stub model.generate -> returns a fake token id tensor; tokenizer.batch_decode
    # ignores it and just returns the canned string.
    p._model = MagicMock(generate=MagicMock(return_value=[[0]]))
    p._tokenizer = MagicMock(batch_decode=MagicMock(return_value=[canned_text]))

    fake_proc_output = MagicMock(pixel_values="fake-tensor")
    p._processor = MagicMock(return_value=fake_proc_output)
    return p


class TestRecognize:
    @pytest.mark.asyncio
    async def test_text_for_bubble_region(self):
        p = _make_loaded_provider(canned_text="こんにちは")
        image = _png_bytes()
        region = _region(region_type=RegionType.BUBBLE, block_type=BlockType.TEXT)
        results = await p.recognize(image, [region])

        assert len(results) == 1
        assert results[0].region == region
        assert results[0].text == "こんにちは"
        assert results[0].confidence == 1.0

    @pytest.mark.asyncio
    async def test_sfx_region_is_recognized(self):
        # Scheduler decides whether SFX reaches the provider; if it does,
        # the provider must OCR it like any other text block.
        p = _make_loaded_provider(canned_text="ドカン")
        image = _png_bytes()
        region = _region(region_type=RegionType.SFX, block_type=BlockType.TEXT)
        results = await p.recognize(image, [region])

        assert len(results) == 1
        assert results[0].text == "ドカン"
        assert results[0].confidence == 1.0

    @pytest.mark.asyncio
    async def test_collapses_inter_character_spaces(self):
        """tokenizer.batch_decode emits spaces between WordPiece tokens — strip them."""
        p = _make_loaded_provider(canned_text="こ ん に ち は")
        image = _png_bytes()
        region = _region()
        results = await p.recognize(image, [region])
        assert results[0].text == "こんにちは"

    @pytest.mark.asyncio
    async def test_tiny_crop_is_skipped(self):
        """Crops smaller than MIN_CROP_PX bypass inference and return empty.

        With CROP_PAD_PX=4 the post-pad crop dim is ``(x1 - max(0, x0-4)) + 4``,
        so to land below MIN_CROP_PX=8 we need a corner region with x1 < 4.
        """
        p = _make_loaded_provider()
        image = _png_bytes(size=(400, 300))
        region = _region(x0=0.0, y0=0.0, x1=2.0, y1=2.0)  # padded → 6×6, skipped
        results = await p.recognize(image, [region])
        assert results[0].text == ""
        assert results[0].confidence == 0.0
        p._model.generate.assert_not_called()

    @pytest.mark.asyncio
    async def test_inference_failure_returns_empty_not_raise(self):
        """A model.generate exception should surface as empty text, not crash the stage."""
        p = _make_loaded_provider()
        p._model.generate.side_effect = RuntimeError("ONNX boom")

        image = _png_bytes()
        region = _region()
        results = await p.recognize(image, [region])

        assert len(results) == 1
        assert results[0].text == ""
        assert results[0].confidence == 0.0

    @pytest.mark.asyncio
    async def test_multiple_regions_preserves_order_and_block_filtering(self):
        # Provider OCRs every TEXT block regardless of region_type; only
        # non-TEXT blocks (e.g. PICTURE) are skipped at the provider level.
        p = _make_loaded_provider(canned_text="hi")
        image = _png_bytes()
        regions = [
            _region(region_type=RegionType.BUBBLE, block_type=BlockType.TEXT),
            _region(region_type=RegionType.SFX, block_type=BlockType.TEXT),
            _region(region_type=RegionType.BUBBLE, block_type=BlockType.PICTURE),
            _region(region_type=RegionType.CAPTION, block_type=BlockType.TEXT),
        ]
        results = await p.recognize(image, regions)
        assert len(results) == 4
        assert results[0].text == "hi"
        assert results[1].text == "hi"  # SFX TEXT is no longer skipped
        assert results[2].text == ""    # non-TEXT block stays skipped
        assert results[3].text == "hi"

    @pytest.mark.asyncio
    async def test_progress_emits_per_region_fractions(self):
        p = _make_loaded_provider(canned_text="hi")
        image = _png_bytes()
        regions = [_region(x0=10.0 + i * 100, x1=90.0 + i * 100) for i in range(3)]
        events: list[tuple[float, str]] = []

        await p.recognize(
            image, regions,
            progress=lambda f, m: events.append((f, m)),
        )

        fractions = [round(f, 6) for f, _ in events]
        # Should hit each n/3 checkpoint at least once, ending at 1.0.
        assert fractions[-1] == 1.0
        assert fractions == sorted(fractions)
        assert len(events) == 3
        for i, (frac, msg) in enumerate(events):
            assert msg == f"reading text {i + 1} of 3"


# ---------------------------------------------------------------------------
# unload()
# ---------------------------------------------------------------------------


class TestUnload:
    @pytest.mark.asyncio
    async def test_unload_drops_references(self):
        p = _make_loaded_provider()
        assert p.is_loaded
        await p.unload()
        assert not p.is_loaded
        assert p._model is None
        assert p._tokenizer is None
        assert p._processor is None
