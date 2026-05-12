from neko.core.enums import PipelineStage, ResourceType
from neko.providers.inpainting.lama import LaMaProvider


class TestLaMaProviderMetadata:
    def test_name(self):
        assert LaMaProvider.name == "lama"

    def test_stage(self):
        assert LaMaProvider.stage == PipelineStage.INPAINT

    def test_resource_type(self):
        assert LaMaProvider.resource_type == ResourceType.GPU

    def test_not_loaded_initially(self):
        provider = LaMaProvider(model_manager=None)
        assert not provider.is_loaded
