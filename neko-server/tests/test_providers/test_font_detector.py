"""Tests for the YuzuMarker font detection provider."""
from __future__ import annotations

import numpy as np
import pytest

from neko.core.enums import PipelineStage, ResourceType, RegionType, BlockType
from neko.core.models import TextRegion, FontHints
from neko.providers.detection.font_detector import (
    FontDetector,
    FONT_INPUT_SIZE,
    OUTPUT_DIM,
    _sigmoid,
    _decode_regression,
    _clamp_color,
)


class TestFontDetectorMetadata:
    def test_name(self):
        assert FontDetector.name == "yuzumarker-font"

    def test_stage(self):
        assert FontDetector.stage == PipelineStage.DETECT

    def test_resource_type(self):
        assert FontDetector.resource_type == ResourceType.CPU

    def test_role(self):
        assert FontDetector.role == "font_detector"

    def test_not_loaded_initially(self):
        fd = FontDetector(downloads=None)
        assert not fd.is_loaded


class TestSigmoid:
    def test_zero(self):
        assert _sigmoid(0.0) == pytest.approx(0.5)

    def test_large_positive(self):
        assert _sigmoid(100.0) == pytest.approx(1.0, abs=1e-6)

    def test_large_negative(self):
        assert _sigmoid(-100.0) == pytest.approx(0.0, abs=1e-6)


class TestClampColor:
    def test_near_black_snaps(self):
        assert _clamp_color((10, 5, 8)) == (0, 0, 0)

    def test_near_white_snaps(self):
        assert _clamp_color((250, 248, 252)) == (255, 255, 255)

    def test_midrange_unchanged(self):
        assert _clamp_color((128, 64, 200)) == (128, 64, 200)

    def test_edge_black_threshold(self):
        # All <= 60 for gray check
        assert _clamp_color((60, 60, 60)) == (0, 0, 0)

    def test_edge_white_threshold(self):
        # All >= 195 for gray check
        assert _clamp_color((195, 195, 195)) == (255, 255, 255)


class TestDecodeRegression:
    def test_basic_decode(self):
        # 10 raw values, all zero -> sigmoid = 0.5
        raw = np.zeros(10, dtype=np.float32)
        crop_w = 100.0
        hints = _decode_regression(raw, crop_w)
        assert isinstance(hints, FontHints)
        # text_color: sigmoid(0)*255 = 127.5 -> 127 or 128
        assert 127 <= hints.text_color[0] <= 128
        # font_size: sigmoid(0)*100 = 50
        assert hints.font_size == pytest.approx(50.0, abs=1)
        # angle: (0.5 - 0.5) * 180 = 0
        assert hints.angle == pytest.approx(0.0, abs=0.1)

    def test_direction_horizontal(self):
        raw = np.zeros(10, dtype=np.float32)
        hints = _decode_regression(raw, 100.0, direction_logits=np.array([1.0, -1.0]))
        assert hints.direction == "horizontal"

    def test_direction_vertical(self):
        raw = np.zeros(10, dtype=np.float32)
        hints = _decode_regression(raw, 100.0, direction_logits=np.array([-1.0, 1.0]))
        assert hints.direction == "vertical"

    def test_similar_colors_disable_stroke(self):
        # Craft raw values so text_color ≈ stroke_color, stroke_width > 0
        raw = np.zeros(10, dtype=np.float32)
        # Set text and stroke color to same value (sigmoid(0) = 0.5 for both)
        # Set stroke_width high (sigmoid(5) ≈ 1.0, * crop_w = 100)
        raw[4] = 5.0  # stroke_width
        hints = _decode_regression(raw, 100.0)
        # Text and stroke colors are identical, so stroke should be disabled
        assert hints.stroke_width == 0.0


class TestFontDetectorPreprocess:
    def test_output_shape_single_region(self):
        from PIL import Image
        fd = FontDetector(downloads=None)
        img = Image.new("RGB", (200, 100), color=(128, 128, 128))
        region = TextRegion(
            bounding_box=(10.0, 10.0, 100.0, 80.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.9,
        )
        batch, crop_widths = fd._preprocess(img, [region])
        assert batch.shape == (1, 3, FONT_INPUT_SIZE, FONT_INPUT_SIZE)
        assert len(crop_widths) == 1
        assert crop_widths[0] == pytest.approx(90.0, abs=1)

    def test_output_shape_multiple_regions(self):
        from PIL import Image
        fd = FontDetector(downloads=None)
        img = Image.new("RGB", (200, 100), color=(128, 128, 128))
        regions = [
            TextRegion(
                bounding_box=(0.0, 0.0, 50.0, 50.0),
                region_type=RegionType.BUBBLE,
                block_type=BlockType.TEXT,
                confidence=0.9,
            ),
            TextRegion(
                bounding_box=(60.0, 10.0, 180.0, 90.0),
                region_type=RegionType.SFX,
                block_type=BlockType.TEXT,
                confidence=0.8,
            ),
        ]
        batch, crop_widths = fd._preprocess(img, regions)
        assert batch.shape == (2, 3, FONT_INPUT_SIZE, FONT_INPUT_SIZE)
        assert len(crop_widths) == 2

    def test_value_range(self):
        from PIL import Image
        fd = FontDetector(downloads=None)
        img = Image.new("RGB", (200, 100), color=(255, 255, 255))
        region = TextRegion(
            bounding_box=(0.0, 0.0, 200.0, 100.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.9,
        )
        batch, _ = fd._preprocess(img, [region])
        assert batch.min() >= 0.0
        assert batch.max() <= 1.0


class TestFontDetectorProgress:
    @pytest.mark.asyncio
    async def test_detect_fonts_emits_three_checkpoints(self, monkeypatch):
        from unittest.mock import MagicMock
        from PIL import Image

        detector = FontDetector(downloads=None)

        # Stub the session.run to return a (B, OUTPUT_DIM) row of zeros.
        class FakeSession:
            def run(self, outputs, feeds):
                return [np.zeros((2, OUTPUT_DIM), dtype=np.float32)]
            def get_inputs(self):
                class _I:
                    name = "input"
                return [_I()]
        detector._session = FakeSession()

        # Build 2 stub regions.
        regions = [
            TextRegion(
                bounding_box=(0, 0, 10, 10),
                region_type=RegionType.BUBBLE,
                block_type=BlockType.TEXT,
                confidence=1.0,
            ),
            TextRegion(
                bounding_box=(20, 20, 40, 40),
                region_type=RegionType.BUBBLE,
                block_type=BlockType.TEXT,
                confidence=1.0,
            ),
        ]

        # Patch Image.open so we don't decode real bytes.
        monkeypatch.setattr(
            "neko.providers.detection.font_detector.Image.open",
            lambda *args, **kwargs: Image.new("RGB", (100, 100)),
        )

        cb = MagicMock()
        await detector.detect_fonts(b"unused", regions, progress=cb)

        fractions = [c[0][0] for c in cb.call_args_list]
        assert fractions == [pytest.approx(0.30), pytest.approx(0.90), pytest.approx(1.0)], fractions
