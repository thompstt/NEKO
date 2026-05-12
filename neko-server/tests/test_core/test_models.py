import numpy as np
from neko.core.models import (
    TextRegion, DetectionResult, RecognizedText, TranslatedText,
    BubbleBox, PageSummary, ProviderInfo, FontHints,
)
from neko.core.enums import RegionType, BlockType, PipelineStage, ResourceType, ProviderStatus


class TestFontHints:
    def test_create(self):
        fh = FontHints(
            text_color=(0, 0, 0),
            stroke_color=(255, 255, 255),
            stroke_width=2.0,
            font_size=24.0,
            line_spacing=1.2,
            direction="vertical",
            angle=0.0,
        )
        assert fh.text_color == (0, 0, 0)
        assert fh.direction == "vertical"
        assert fh.font_size == 24.0

    def test_json_round_trip(self):
        fh = FontHints(
            text_color=(128, 64, 32),
            stroke_color=(0, 0, 0),
            stroke_width=0.0,
            font_size=16.0,
            line_spacing=1.0,
            direction="horizontal",
            angle=-5.0,
        )
        data = fh.model_dump()
        fh2 = FontHints.model_validate(data)
        assert fh == fh2

    def test_no_stroke(self):
        fh = FontHints(
            text_color=(0, 0, 0),
            stroke_color=(0, 0, 0),
            stroke_width=0.0,
            font_size=12.0,
            line_spacing=1.0,
            direction="horizontal",
            angle=0.0,
        )
        assert fh.stroke_width == 0.0


class TestTextRegion:
    def test_create(self):
        r = TextRegion(
            bounding_box=(10.0, 20.0, 100.0, 50.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.95,
        )
        assert r.bounding_box == (10.0, 20.0, 100.0, 50.0)
        assert r.region_type == RegionType.BUBBLE
        assert r.confidence == 0.95
        assert r.contour_points == []

    def test_with_contour(self):
        r = TextRegion(
            bounding_box=(0, 0, 50, 50),
            region_type=RegionType.SFX,
            block_type=BlockType.TEXT,
            confidence=0.8,
            contour_points=[(0, 0), (50, 0), (50, 50), (0, 50)],
        )
        assert len(r.contour_points) == 4

    def test_json_round_trip(self):
        r = TextRegion(
            bounding_box=(1.0, 2.0, 3.0, 4.0),
            region_type=RegionType.CAPTION,
            block_type=BlockType.TEXT,
            confidence=0.7,
        )
        data = r.model_dump()
        r2 = TextRegion.model_validate(data)
        assert r == r2

    def test_with_font_hints(self):
        fh = FontHints(
            text_color=(0, 0, 0),
            stroke_color=(255, 255, 255),
            stroke_width=1.0,
            font_size=20.0,
            line_spacing=1.1,
            direction="vertical",
            angle=0.0,
        )
        r = TextRegion(
            bounding_box=(10.0, 20.0, 100.0, 50.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.95,
            font_hints=fh,
        )
        assert r.font_hints is not None
        assert r.font_hints.font_size == 20.0

    def test_font_hints_default_none(self):
        r = TextRegion(
            bounding_box=(10.0, 20.0, 100.0, 50.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.95,
        )
        assert r.font_hints is None

    def test_json_round_trip_with_font_hints(self):
        fh = FontHints(
            text_color=(128, 64, 32),
            stroke_color=(0, 0, 0),
            stroke_width=0.0,
            font_size=16.0,
            line_spacing=1.0,
            direction="horizontal",
            angle=-5.0,
        )
        r = TextRegion(
            bounding_box=(1.0, 2.0, 3.0, 4.0),
            region_type=RegionType.CAPTION,
            block_type=BlockType.TEXT,
            confidence=0.7,
            font_hints=fh,
        )
        data = r.model_dump()
        r2 = TextRegion.model_validate(data)
        assert r2.font_hints is not None
        assert r2.font_hints.text_color == (128, 64, 32)


class TestDetectionResult:
    def test_without_mask(self):
        region = TextRegion(
            bounding_box=(0, 0, 10, 10),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.9,
        )
        result = DetectionResult(regions=[region])
        assert len(result.regions) == 1
        assert result.mask is None
        assert result.metadata == {}

    def test_with_mask(self):
        mask = np.zeros((100, 100), dtype=np.uint8)
        result = DetectionResult(regions=[], mask=mask, metadata={"source": "yolo"})
        assert result.mask is not None
        assert result.metadata["source"] == "yolo"


class TestRecognizedText:
    def test_create(self):
        region = TextRegion(
            bounding_box=(0, 0, 10, 10),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.9,
        )
        rt = RecognizedText(region=region, text="テスト", confidence=0.85)
        assert rt.text == "テスト"
        assert rt.confidence == 0.85


class TestTranslatedText:
    def test_create(self):
        region = TextRegion(
            bounding_box=(0, 0, 10, 10),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.9,
        )
        rt = RecognizedText(region=region, text="テスト", confidence=0.85)
        tt = TranslatedText(original=rt, translated_text="Test")
        assert tt.translated_text == "Test"
        assert tt.original.text == "テスト"


class TestBubbleBox:
    def test_create(self):
        b = BubbleBox(x=10, y=20, width=100, height=50)
        assert b.x == 10
        assert b.width == 100


class TestPageSummary:
    def test_create(self):
        from datetime import datetime
        ps = PageSummary(
            id="abc-123",
            created_at=datetime(2026, 1, 1),
            completed_stages=[PipelineStage.DETECT, PipelineStage.OCR],
        )
        assert len(ps.completed_stages) == 2


class TestProviderInfo:
    def test_create(self):
        pi = ProviderInfo(
            name="paddleocr-vl",
            stage=PipelineStage.OCR,
            resource_type=ResourceType.GPU,
            status=ProviderStatus.READY,
        )
        assert pi.load_progress is None
