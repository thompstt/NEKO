"""Tests for the CTD segmentation provider."""
from __future__ import annotations

import numpy as np
import pytest

from neko.core.enums import PipelineStage, ResourceType
from neko.providers.detection.ctd_segmenter import (
    CTDSegmenter,
    INPUT_SIZE,
    BINARY_THRESHOLD,
    DILATION_RADIUS,
)


class TestCTDSegmenterMetadata:
    def test_name(self):
        assert CTDSegmenter.name == "ctd-segmenter"

    def test_stage(self):
        assert CTDSegmenter.stage == PipelineStage.DETECT

    def test_resource_type(self):
        assert CTDSegmenter.resource_type == ResourceType.GPU

    def test_role(self):
        assert CTDSegmenter.role == "segmenter"

    def test_not_loaded_initially(self):
        seg = CTDSegmenter(model_manager=None)
        assert not seg.is_loaded


class TestCTDSegmenterPreprocess:
    def test_output_shape(self):
        from PIL import Image
        seg = CTDSegmenter(model_manager=None)
        img = Image.new("RGB", (200, 100), color=(128, 128, 128))
        tensor, resized_h, resized_w = seg._preprocess(img)
        assert tensor.shape == (1, 3, INPUT_SIZE, INPUT_SIZE)
        assert tensor.dtype == np.float32

    def test_value_range(self):
        from PIL import Image
        seg = CTDSegmenter(model_manager=None)
        img = Image.new("RGB", (200, 100), color=(255, 255, 255))
        tensor, _, _ = seg._preprocess(img)
        assert tensor.min() >= 0.0
        assert tensor.max() <= 1.0

    def test_aspect_ratio_landscape(self):
        from PIL import Image
        seg = CTDSegmenter(model_manager=None)
        img = Image.new("RGB", (2 * INPUT_SIZE, INPUT_SIZE), color=(0, 0, 0))
        tensor, resized_h, resized_w = seg._preprocess(img)
        assert resized_w == INPUT_SIZE
        assert resized_h == INPUT_SIZE // 2

    def test_aspect_ratio_portrait(self):
        from PIL import Image
        seg = CTDSegmenter(model_manager=None)
        img = Image.new("RGB", (INPUT_SIZE, 2 * INPUT_SIZE), color=(0, 0, 0))
        tensor, resized_h, resized_w = seg._preprocess(img)
        assert resized_h == INPUT_SIZE
        assert resized_w == INPUT_SIZE // 2


class TestCTDSegmenterPostprocess:
    def test_binary_output(self):
        seg = CTDSegmenter(model_manager=None)
        raw = np.ones((1, 1, INPUT_SIZE, INPUT_SIZE), dtype=np.float32) * 0.5
        mask = seg._postprocess(raw, resized_h=INPUT_SIZE, resized_w=INPUT_SIZE, orig_h=100, orig_w=200)
        assert mask.dtype == np.uint8
        assert set(np.unique(mask)).issubset({0, 255})

    def test_output_matches_original_dims(self):
        seg = CTDSegmenter(model_manager=None)
        raw = np.ones((1, 1, INPUT_SIZE, INPUT_SIZE), dtype=np.float32) * 0.5
        mask = seg._postprocess(raw, resized_h=INPUT_SIZE, resized_w=INPUT_SIZE, orig_h=100, orig_w=200)
        assert mask.shape == (100, 200)

    def test_below_threshold_is_zero(self):
        seg = CTDSegmenter(model_manager=None)
        raw = np.ones((1, 1, INPUT_SIZE, INPUT_SIZE), dtype=np.float32) * 0.1
        mask = seg._postprocess(raw, resized_h=INPUT_SIZE, resized_w=INPUT_SIZE, orig_h=100, orig_w=100)
        assert np.all(mask == 0)

    def test_above_threshold_is_255(self):
        seg = CTDSegmenter(model_manager=None)
        raw = np.ones((1, 1, INPUT_SIZE, INPUT_SIZE), dtype=np.float32) * 0.9
        mask = seg._postprocess(raw, resized_h=INPUT_SIZE, resized_w=INPUT_SIZE, orig_h=100, orig_w=100)
        assert np.all(mask == 255)

    def test_crops_padding(self):
        seg = CTDSegmenter(model_manager=None)
        raw = np.zeros((1, 1, INPUT_SIZE, INPUT_SIZE), dtype=np.float32)
        raw[0, 0, :320, :INPUT_SIZE] = 0.9
        mask = seg._postprocess(raw, resized_h=320, resized_w=INPUT_SIZE, orig_h=320, orig_w=640)
        assert mask.shape == (320, 640)


class _FakeORTSession:
    """Stand-in for ort.InferenceSession that mimics the real CTD model's
    multi-output interface: ['blk' (1,64512,7), 'seg' (1,1,N,N), 'det' (1,2,N,N)].
    Returns only the outputs requested by name.
    """

    class _IO:
        def __init__(self, name): self.name = name

    def __init__(self):
        self._input_name = "images"
        self._outputs = {
            "blk": np.zeros((1, 64512, 7), dtype=np.float32),
            "seg": np.ones((1, 1, INPUT_SIZE, INPUT_SIZE), dtype=np.float32) * 0.9,
            "det": np.zeros((1, 2, INPUT_SIZE, INPUT_SIZE), dtype=np.float32),
        }

    def get_inputs(self): return [self._IO(self._input_name)]
    def get_outputs(self): return [self._IO(n) for n in ("blk", "seg", "det")]

    def run(self, output_names, feed):
        names = output_names if output_names else ("blk", "seg", "det")
        return [self._outputs[n] for n in names]


class TestCTDSegmenterSegmentSelectsSegOutput:
    """Regression: the model has 3 outputs; we must pick 'seg', not output[0]."""

    @pytest.mark.asyncio
    async def test_segment_returns_mask_from_seg_output(self):
        import io
        from PIL import Image as _Image
        seg = CTDSegmenter(model_manager=None)
        seg._session = _FakeORTSession()

        buf = io.BytesIO()
        _Image.new("RGB", (200, 100), color=(255, 255, 255)).save(buf, format="PNG")
        mask = await seg.segment(buf.getvalue())

        assert mask.shape == (100, 200)
        assert mask.dtype == np.uint8
        # seg output is all 0.9 → above threshold → mask should be saturated
        assert np.all(mask == 255)
