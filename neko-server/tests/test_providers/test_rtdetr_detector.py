"""Tests for the RT-DETR ONNX detection provider."""
from __future__ import annotations

import numpy as np
import pytest

from neko.core.enums import PipelineStage, ResourceType, RegionType, BlockType
from neko.providers.detection.rtdetr_detector import RTDETRDetector, CLASS_MAP


class TestRTDETRMetadata:
    def test_name(self):
        assert RTDETRDetector.name == "rtdetr-comic"

    def test_stage(self):
        assert RTDETRDetector.stage == PipelineStage.DETECT

    def test_resource_type(self):
        assert RTDETRDetector.resource_type == ResourceType.GPU

    def test_not_loaded_initially(self):
        detector = RTDETRDetector(downloads=None)
        assert not detector.is_loaded


class TestClassMap:
    def test_bubble_class(self):
        assert CLASS_MAP[0] == (RegionType.BUBBLE, BlockType.TEXT)

    def test_caption_class(self):
        assert CLASS_MAP[1] == (RegionType.CAPTION, BlockType.TEXT)

    def test_text_free_class(self):
        assert CLASS_MAP[2] == (RegionType.SFX, BlockType.TEXT)


class TestRTDETRPostProcess:
    def test_postprocess_filters_by_confidence(self):
        detector = RTDETRDetector(downloads=None, confidence=0.5)

        boxes = np.array([[10, 20, 100, 200], [50, 60, 150, 250]], dtype=np.float32)
        scores = np.array([0.9, 0.3], dtype=np.float32)
        labels = np.array([0, 1], dtype=np.int64)

        regions = detector._postprocess(boxes, scores, labels)
        assert len(regions) == 1
        assert regions[0].confidence == pytest.approx(0.9, abs=0.01)

    def test_postprocess_preserves_box_coordinates(self):
        detector = RTDETRDetector(downloads=None, confidence=0.1)

        boxes = np.array([[128, 128, 640, 640]], dtype=np.float32)
        scores = np.array([0.95], dtype=np.float32)
        labels = np.array([0], dtype=np.int64)

        regions = detector._postprocess(boxes, scores, labels)
        assert len(regions) == 1
        bb = regions[0].bounding_box
        assert bb[0] == pytest.approx(128.0, abs=1)
        assert bb[1] == pytest.approx(128.0, abs=1)
        assert bb[2] == pytest.approx(640.0, abs=1)
        assert bb[3] == pytest.approx(640.0, abs=1)

    def test_postprocess_maps_classes(self):
        detector = RTDETRDetector(downloads=None, confidence=0.1)

        boxes = np.array([[0, 0, 10, 10], [0, 0, 10, 10], [0, 0, 10, 10]], dtype=np.float32)
        scores = np.array([0.9, 0.9, 0.9], dtype=np.float32)
        labels = np.array([0, 1, 2], dtype=np.int64)

        regions = detector._postprocess(boxes, scores, labels)
        assert regions[0].region_type == RegionType.BUBBLE
        assert regions[1].region_type == RegionType.CAPTION
        assert regions[2].region_type == RegionType.SFX

    def test_postprocess_skips_unknown_classes(self):
        detector = RTDETRDetector(downloads=None, confidence=0.1)

        boxes = np.array([[0, 0, 10, 10]], dtype=np.float32)
        scores = np.array([0.9], dtype=np.float32)
        labels = np.array([99], dtype=np.int64)

        regions = detector._postprocess(boxes, scores, labels)
        assert len(regions) == 0

    def test_postprocess_empty_input(self):
        detector = RTDETRDetector(downloads=None, confidence=0.5)

        boxes = np.array([], dtype=np.float32).reshape(0, 4)
        scores = np.array([], dtype=np.float32)
        labels = np.array([], dtype=np.int64)

        regions = detector._postprocess(boxes, scores, labels)
        assert len(regions) == 0


from unittest.mock import MagicMock


class TestRTDETRProgress:
    @pytest.mark.asyncio
    async def test_detect_emits_three_checkpoints(self, monkeypatch):
        detector = RTDETRDetector(downloads=None)

        # Stub the ONNX session (real session has two inputs: "images" and
        # "orig_target_sizes" — we just need .run() to return the (labels,
        # boxes, scores) triplet).
        class FakeSession:
            def run(self, outputs, feeds):
                labels = np.zeros((1, 0), dtype=np.int64)
                boxes = np.zeros((1, 0, 4), dtype=np.float32)
                scores = np.zeros((1, 0), dtype=np.float32)
                return [labels, boxes, scores]
        detector._session = FakeSession()
        detector._output_names = ["labels", "boxes", "scores"]

        # Patch PIL Image.open so the bytes don't need to be a real PNG.
        from PIL import Image
        monkeypatch.setattr(
            "neko.providers.detection.rtdetr_detector.Image.open",
            lambda *a, **k: Image.new("RGB", (640, 640)),
        )

        cb = MagicMock()
        await detector.detect(b"unused", progress=cb)

        fractions = [c[0][0] for c in cb.call_args_list]
        assert fractions == [pytest.approx(0.05), pytest.approx(0.40), pytest.approx(1.0)], fractions
