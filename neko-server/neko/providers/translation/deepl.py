from __future__ import annotations

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import RecognizedText, TranslatedText
from neko.providers.base import TranslatorProvider


class DeepLTranslator(TranslatorProvider):
    name = "deepl"
    stage = PipelineStage.TRANSLATE
    resource_type = ResourceType.NETWORK

    def __init__(self):
        self._loaded = False

    async def load(self, progress_callback=None) -> None:
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    async def translate(self, texts: list[RecognizedText]) -> list[TranslatedText]:
        raise NotImplementedError("DeepL translator not yet implemented")
