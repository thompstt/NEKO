import pytest
from neko.core.enums import PipelineStage, ResourceType
from neko.providers.detection.google_vision import GoogleVisionDetector
from neko.providers.inpainting.stability import StabilityInpainter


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
