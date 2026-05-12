import pytest
from neko.core.enums import PipelineStage, ResourceType
from neko.providers.detection.google_vision import GoogleVisionDetector
from neko.providers.inpainting.stability import StabilityInpainter
from neko.providers.translation.deepl import DeepLTranslator
from neko.providers.rendering.neko_renderer import NekoRenderer


class TestGoogleVisionDetector:
    def test_metadata(self):
        p = GoogleVisionDetector()
        assert p.name == "google-vision"
        assert p.stage == PipelineStage.DETECT
        assert p.resource_type == ResourceType.NETWORK

    @pytest.mark.asyncio
    async def test_not_loaded_initially(self):
        p = GoogleVisionDetector()
        assert not p.is_loaded

    @pytest.mark.asyncio
    async def test_load_unload(self):
        p = GoogleVisionDetector()
        await p.load()
        assert p.is_loaded
        await p.unload()
        assert not p.is_loaded

    @pytest.mark.asyncio
    async def test_detect_raises_not_implemented(self):
        p = GoogleVisionDetector()
        await p.load()
        with pytest.raises(NotImplementedError, match="Google Vision detector not yet implemented"):
            await p.detect(b"fake image data")


class TestStabilityInpainter:
    def test_metadata(self):
        p = StabilityInpainter()
        assert p.name == "stability"
        assert p.stage == PipelineStage.INPAINT
        assert p.resource_type == ResourceType.NETWORK

    @pytest.mark.asyncio
    async def test_not_loaded_initially(self):
        p = StabilityInpainter()
        assert not p.is_loaded

    @pytest.mark.asyncio
    async def test_load_unload(self):
        p = StabilityInpainter()
        await p.load()
        assert p.is_loaded
        await p.unload()
        assert not p.is_loaded

    @pytest.mark.asyncio
    async def test_inpaint_raises_not_implemented(self):
        p = StabilityInpainter()
        await p.load()
        with pytest.raises(NotImplementedError, match="Stability AI inpainter not yet implemented"):
            await p.inpaint(b"fake image data", [])


class TestDeepLTranslator:
    def test_metadata(self):
        p = DeepLTranslator()
        assert p.name == "deepl"
        assert p.stage == PipelineStage.TRANSLATE
        assert p.resource_type == ResourceType.NETWORK

    @pytest.mark.asyncio
    async def test_not_loaded_initially(self):
        p = DeepLTranslator()
        assert not p.is_loaded

    @pytest.mark.asyncio
    async def test_load_unload(self):
        p = DeepLTranslator()
        await p.load()
        assert p.is_loaded
        await p.unload()
        assert not p.is_loaded

    @pytest.mark.asyncio
    async def test_translate_raises_not_implemented(self):
        p = DeepLTranslator()
        await p.load()
        with pytest.raises(NotImplementedError, match="DeepL translator not yet implemented"):
            await p.translate([])


class TestNekoRenderer:
    def test_metadata(self):
        p = NekoRenderer()
        assert p.name == "neko-renderer"
        assert p.stage == PipelineStage.RENDER
        assert p.resource_type == ResourceType.CPU

    @pytest.mark.asyncio
    async def test_not_loaded_initially(self):
        p = NekoRenderer()
        assert not p.is_loaded

    @pytest.mark.asyncio
    async def test_load_unload(self):
        p = NekoRenderer()
        await p.load()
        assert p.is_loaded
        await p.unload()
        assert not p.is_loaded

    @pytest.mark.asyncio
    async def test_render_raises_not_implemented(self):
        p = NekoRenderer()
        await p.load()
        with pytest.raises(NotImplementedError, match="Neko renderer not yet implemented"):
            await p.render(b"fake image data", [])
