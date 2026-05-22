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
    _tile_positions,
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
        seg = CTDSegmenter(downloads=None)
        assert not seg.is_loaded


class TestCTDSegmenterPreprocess:
    def test_output_shape(self):
        from PIL import Image
        seg = CTDSegmenter(downloads=None)
        img = Image.new("RGB", (200, 100), color=(128, 128, 128))
        tensor, resized_h, resized_w = seg._preprocess(img)
        assert tensor.shape == (1, 3, INPUT_SIZE, INPUT_SIZE)
        assert tensor.dtype == np.float32

    def test_value_range(self):
        from PIL import Image
        seg = CTDSegmenter(downloads=None)
        img = Image.new("RGB", (200, 100), color=(255, 255, 255))
        tensor, _, _ = seg._preprocess(img)
        assert tensor.min() >= 0.0
        assert tensor.max() <= 1.0

    def test_aspect_ratio_landscape(self):
        from PIL import Image
        seg = CTDSegmenter(downloads=None)
        img = Image.new("RGB", (2 * INPUT_SIZE, INPUT_SIZE), color=(0, 0, 0))
        tensor, resized_h, resized_w = seg._preprocess(img)
        assert resized_w == INPUT_SIZE
        assert resized_h == INPUT_SIZE // 2

    def test_aspect_ratio_portrait(self):
        from PIL import Image
        seg = CTDSegmenter(downloads=None)
        img = Image.new("RGB", (INPUT_SIZE, 2 * INPUT_SIZE), color=(0, 0, 0))
        tensor, resized_h, resized_w = seg._preprocess(img)
        assert resized_h == INPUT_SIZE
        assert resized_w == INPUT_SIZE // 2


class TestCTDSegmenterPostprocess:
    def test_binary_output(self):
        seg = CTDSegmenter(downloads=None)
        raw = np.ones((1, 1, INPUT_SIZE, INPUT_SIZE), dtype=np.float32) * 0.5
        mask = seg._postprocess(raw, resized_h=INPUT_SIZE, resized_w=INPUT_SIZE, orig_h=100, orig_w=200)
        assert mask.dtype == np.uint8
        assert set(np.unique(mask)).issubset({0, 255})

    def test_output_matches_original_dims(self):
        seg = CTDSegmenter(downloads=None)
        raw = np.ones((1, 1, INPUT_SIZE, INPUT_SIZE), dtype=np.float32) * 0.5
        mask = seg._postprocess(raw, resized_h=INPUT_SIZE, resized_w=INPUT_SIZE, orig_h=100, orig_w=200)
        assert mask.shape == (100, 200)

    def test_below_threshold_is_zero(self):
        seg = CTDSegmenter(downloads=None)
        raw = np.ones((1, 1, INPUT_SIZE, INPUT_SIZE), dtype=np.float32) * 0.1
        mask = seg._postprocess(raw, resized_h=INPUT_SIZE, resized_w=INPUT_SIZE, orig_h=100, orig_w=100)
        assert np.all(mask == 0)

    def test_above_threshold_is_255(self):
        seg = CTDSegmenter(downloads=None)
        raw = np.ones((1, 1, INPUT_SIZE, INPUT_SIZE), dtype=np.float32) * 0.9
        mask = seg._postprocess(raw, resized_h=INPUT_SIZE, resized_w=INPUT_SIZE, orig_h=100, orig_w=100)
        assert np.all(mask == 255)

    def test_crops_padding(self):
        seg = CTDSegmenter(downloads=None)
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
        seg = CTDSegmenter(downloads=None)
        seg._session = _FakeORTSession()

        buf = io.BytesIO()
        _Image.new("RGB", (200, 100), color=(255, 255, 255)).save(buf, format="PNG")
        mask = await seg.segment(buf.getvalue())

        assert mask.shape == (100, 200)
        assert mask.dtype == np.uint8
        # seg output is all 0.9 → above threshold → mask should be saturated
        assert np.all(mask == 255)


class TestCTDSegmenterLoadWithProviderOptions:
    """Verify provider_options + a quieted SessionOptions are forwarded
    to ort.InferenceSession when the provider loads."""

    @pytest.mark.asyncio
    async def test_load_forwards_provider_options(self, monkeypatch, tmp_path):
        from neko.providers.detection.ctd_segmenter import CTDSegmenter

        captured = {}

        class _DownloadsStub:
            async def ensure(self, repo, filename):
                p = tmp_path / "model.onnx"
                p.write_bytes(b"x")
                return p

        class _FakeSession:
            def __init__(self, model_path, sess_options=None, providers=None,
                         provider_options=None):
                captured["model_path"] = model_path
                captured["sess_options"] = sess_options
                captured["providers"] = providers
                captured["provider_options"] = provider_options
            def get_inputs(self):
                class _IO:
                    name = "images"
                return [_IO()]

        # Patch onnxruntime BEFORE the provider's load() imports it.
        import onnxruntime as ort
        monkeypatch.setattr(ort, "InferenceSession", _FakeSession)

        seg = CTDSegmenter(
            downloads=_DownloadsStub(),
            onnx_providers=["CoreMLExecutionProvider", "CPUExecutionProvider"],
            provider_options=[{"MLComputeUnits": "CPUAndGPU"}, {}],
        )
        await seg.load()

        assert captured["providers"] == ["CoreMLExecutionProvider", "CPUExecutionProvider"]
        assert captured["provider_options"] == [{"MLComputeUnits": "CPUAndGPU"}, {}]
        # Severity set to 3 (ERROR) on the SessionOptions.
        assert captured["sess_options"].log_severity_level == 3

    @pytest.mark.asyncio
    async def test_load_without_provider_options_still_works(self, monkeypatch, tmp_path):
        from neko.providers.detection.ctd_segmenter import CTDSegmenter

        captured = {}

        class _DownloadsStub:
            async def ensure(self, repo, filename):
                p = tmp_path / "model.onnx"
                p.write_bytes(b"x")
                return p

        class _FakeSession:
            def __init__(self, model_path, sess_options=None, providers=None,
                         provider_options=None):
                captured["provider_options"] = provider_options
                captured["providers"] = providers
            def get_inputs(self):
                class _IO:
                    name = "images"
                return [_IO()]

        import onnxruntime as ort
        monkeypatch.setattr(ort, "InferenceSession", _FakeSession)

        seg = CTDSegmenter(downloads=_DownloadsStub())
        await seg.load()

        assert captured["providers"] == ["CPUExecutionProvider"]
        assert captured["provider_options"] is None


class TestTilePositions:
    def test_dim_smaller_than_tile_returns_origin(self):
        # Page narrower than tile: one tile at x=0; preprocess pads the rest.
        assert _tile_positions(dim=800, tile=1024, overlap=0) == [0]

    def test_dim_equal_to_tile_returns_origin(self):
        assert _tile_positions(dim=1024, tile=1024, overlap=0) == [0]

    def test_two_tiles_no_overlap(self):
        # 2048 = 2x1024, no overlap needed.
        assert _tile_positions(dim=2048, tile=1024, overlap=0) == [0, 1024]

    def test_nonmultiple_dim_gets_flush_tile(self):
        # 1403 needs a flush-right tile after [0]: 1403-1024 = 379.
        assert _tile_positions(dim=1403, tile=1024, overlap=0) == [0, 379]

    def test_overlap_256_steps_768(self):
        # 2048 page, overlap=256, step=768 -> [0, 768] then flush 1024.
        assert _tile_positions(dim=2048, tile=1024, overlap=256) == [0, 768, 1024]

    def test_overlap_at_or_above_tile_raises(self):
        with pytest.raises(ValueError, match="overlap"):
            _tile_positions(dim=2048, tile=1024, overlap=1024)
        with pytest.raises(ValueError, match="overlap"):
            _tile_positions(dim=2048, tile=1024, overlap=2000)


import io

from PIL import Image as _PILImage


class _TiledFakeSession:
    """ORT session stub that returns a known seg map per tile call.

    Each call to ``run`` returns a 1024x1024 seg array where the center
    240x240 region is 1.0 (above threshold) and the rest is 0.0 — so the
    composited page mask should show one bright square per tile placement.
    """

    class _IO:
        def __init__(self, name):
            self.name = name

    def __init__(self):
        self.calls = 0

    def get_inputs(self):
        return [self._IO("images")]

    def get_outputs(self):
        return [self._IO(n) for n in ("blk", "seg", "det")]

    def run(self, output_names, feed):
        self.calls += 1
        import numpy as np
        seg = np.zeros((1, 1, 1024, 1024), dtype=np.float32)
        seg[0, 0, 392:632, 392:632] = 1.0  # center 240x240
        return [seg]


class TestCTDSegmenterTiledMode:
    @pytest.mark.asyncio
    async def test_tiled_runs_one_inference_per_tile(self):
        seg = CTDSegmenter(downloads=None, tiled=True, tile_overlap=0)
        fake = _TiledFakeSession()
        seg._session = fake

        # 1403x2048 page -> _tile_positions gives 2 columns x 2 rows = 4 tiles
        img = _PILImage.new("RGB", (1403, 2048), color=(0, 0, 0))
        buf = io.BytesIO()
        img.save(buf, format="PNG")

        mask = await seg.segment(buf.getvalue())

        assert fake.calls == 4
        assert mask.shape == (2048, 1403)
        assert mask.dtype == np.uint8

    @pytest.mark.asyncio
    async def test_tiled_mask_has_pixels_in_each_tile_center(self):
        seg = CTDSegmenter(downloads=None, tiled=True, tile_overlap=0)
        seg._session = _TiledFakeSession()

        img = _PILImage.new("RGB", (1403, 2048), color=(0, 0, 0))
        buf = io.BytesIO()
        img.save(buf, format="PNG")

        mask = await seg.segment(buf.getvalue())

        # Tile positions: x in [0, 379], y in [0, 1024]. Each tile's center
        # (392..632 inside the tile) projects to known page coordinates.
        # Verify the page-mask is non-zero at each projected center.
        assert mask[392 + 100, 392 + 100] == 255       # tile (0,0)
        assert mask[392 + 100, 379 + 392 + 100] == 255  # tile (1,0)
        assert mask[1024 + 392 + 100, 392 + 100] == 255  # tile (0,1)
        # tile (1,1) is at (379, 1024); its center projects to (771, 1416).
        assert mask[1024 + 392 + 100, 379 + 392 + 100] == 255

    @pytest.mark.asyncio
    async def test_tiled_off_calls_session_once(self):
        seg = CTDSegmenter(downloads=None, tiled=False)
        fake = _TiledFakeSession()
        seg._session = fake

        img = _PILImage.new("RGB", (1403, 2048), color=(0, 0, 0))
        buf = io.BytesIO()
        img.save(buf, format="PNG")

        await seg.segment(buf.getvalue())

        assert fake.calls == 1


from unittest.mock import MagicMock


def test_tiled_inference_emits_per_tile_progress(monkeypatch) -> None:
    """Tiled path emits progress(i/N, ...) after each tile."""
    from PIL import Image
    segmenter = CTDSegmenter(downloads=None, tiled=True, tile_overlap=0)

    # Stub the ONNX session so each tile run returns a zero-filled seg map.
    class FakeSession:
        def run(self, outputs, feeds):
            return [np.zeros((1, 1, 1024, 1024), dtype=np.float32)]
        def get_inputs(self):
            class _I:
                name = "input"
            return [_I()]
    segmenter._session = FakeSession()

    pil_img = Image.new("RGB", (2048, 2048), color=(0, 0, 0))

    cb = MagicMock()
    segmenter._tiled_inference(pil_img, "input", progress=cb)

    # 2048x2048 with INPUT_SIZE=1024 and overlap=0 yields 4 tiles.
    fractions = [c[0][0] for c in cb.call_args_list]
    assert fractions == [0.25, 0.5, 0.75, 1.0], fractions
