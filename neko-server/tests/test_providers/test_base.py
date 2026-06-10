import numpy as np
import pytest
from neko.providers.base import (
    BaseProvider, DetectorProvider, OCRProvider,
    TranslatorProvider, InpainterProvider, RendererProvider,
    SegmenterProvider, FontDetectorProvider,
)
from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion, RegionType, BlockType, RecognizedText, FontHints, DetectionResult


class TestBaseProviderCantInstantiate:
    def test_abstract(self):
        with pytest.raises(TypeError):
            BaseProvider()


class TestDetectorProviderContract:
    def test_must_implement_detect(self):
        class Incomplete(DetectorProvider):
            name = "bad"
            stage = PipelineStage.DETECT
            resource_type = ResourceType.CPU
            async def load(self, progress_callback=None): pass
            async def unload(self): pass
            @property
            def is_loaded(self): return False

        with pytest.raises(TypeError, match="detect"):
            Incomplete()


class TestProviderRole:
    def test_default_role_is_primary(self):
        """Concrete providers that don't set role get 'primary'."""
        class DummyDetector(DetectorProvider):
            name = "dummy"
            stage = PipelineStage.DETECT
            resource_type = ResourceType.CPU
            async def load(self, progress_callback=None): pass
            async def unload(self): pass
            @property
            def is_loaded(self): return False
            async def detect(self, image): return DetectionResult(regions=[])

        d = DummyDetector()
        assert d.role == "primary"


class TestTranslatorProvider:
    def test_abstract_method(self):
        with pytest.raises(TypeError):
            TranslatorProvider()

    def test_concrete_translator(self):
        class DummyTranslator(TranslatorProvider):
            name = "dummy-translator"
            stage = PipelineStage.TRANSLATE
            resource_type = ResourceType.NETWORK
            async def load(self, progress_callback=None): pass
            async def unload(self): pass
            @property
            def is_loaded(self): return False
            async def translate(self, texts, *, image=None, progress=None):
                return []

        t = DummyTranslator()
        assert t.role == "primary"
        assert t.stage == PipelineStage.TRANSLATE


class TestSegmenterProvider:
    def test_abstract_method(self):
        with pytest.raises(TypeError):
            SegmenterProvider()

    def test_concrete_segmenter(self):
        class DummySegmenter(SegmenterProvider):
            name = "dummy-seg"
            stage = PipelineStage.DETECT
            resource_type = ResourceType.GPU
            role = "segmenter"
            async def load(self, progress_callback=None): pass
            async def unload(self): pass
            @property
            def is_loaded(self): return False
            async def segment(self, image):
                return np.zeros((10, 10), dtype=np.uint8)

        seg = DummySegmenter()
        assert seg.role == "segmenter"
        assert seg.stage == PipelineStage.DETECT


class TestFontDetectorProvider:
    def test_abstract_method(self):
        with pytest.raises(TypeError):
            FontDetectorProvider()

    def test_concrete_font_detector(self):
        class DummyFont(FontDetectorProvider):
            name = "dummy-font"
            stage = PipelineStage.DETECT
            resource_type = ResourceType.CPU
            role = "font_detector"
            async def load(self, progress_callback=None): pass
            async def unload(self): pass
            @property
            def is_loaded(self): return False
            async def detect_fonts(self, image, regions):
                return []

        fd = DummyFont()
        assert fd.role == "font_detector"
        assert fd.stage == PipelineStage.DETECT
