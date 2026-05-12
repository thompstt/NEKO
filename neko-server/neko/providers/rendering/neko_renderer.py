from __future__ import annotations

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TranslatedText
from neko.providers.base import RendererProvider


class NekoRenderer(RendererProvider):
    name = "neko-renderer"
    stage = PipelineStage.RENDER
    resource_type = ResourceType.CPU

    def __init__(self):
        self._loaded = False

    async def load(self, progress_callback=None) -> None:
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    async def render(self, image: bytes, translations: list[TranslatedText]) -> bytes:
        raise NotImplementedError("Neko renderer not yet implemented")
