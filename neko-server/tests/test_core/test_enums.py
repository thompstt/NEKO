from neko.core.enums import PipelineStage, RegionType, BlockType, ResourceType, ProviderStatus


class TestPipelineStage:
    def test_values(self):
        assert PipelineStage.DETECT == "detect"
        assert PipelineStage.OCR == "ocr"
        assert PipelineStage.TRANSLATE == "translate"
        assert PipelineStage.INPAINT == "inpaint"
        assert PipelineStage.RENDER == "render"

    def test_all_stages(self):
        assert len(PipelineStage) == 5


class TestRegionType:
    def test_values(self):
        assert RegionType.BUBBLE == "bubble"
        assert RegionType.CAPTION == "caption"
        assert RegionType.SFX == "sfx"


class TestBlockType:
    def test_values(self):
        assert BlockType.TEXT == "text"
        assert BlockType.PICTURE == "picture"
        assert BlockType.RULER == "ruler"
        assert BlockType.BARCODE == "barcode"


class TestResourceType:
    def test_values(self):
        assert ResourceType.GPU == "gpu"
        assert ResourceType.CPU == "cpu"
        assert ResourceType.NETWORK == "network"


class TestProviderStatus:
    def test_values(self):
        assert ProviderStatus.NOT_LOADED == "not_loaded"
        assert ProviderStatus.LOADING == "loading"
        assert ProviderStatus.READY == "ready"
        assert ProviderStatus.ERROR == "error"
