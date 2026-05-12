from __future__ import annotations
from typing import Any

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion
from neko.providers.base import InpainterProvider


class StabilityInpainter(InpainterProvider):
    name = "stability"
    stage = PipelineStage.INPAINT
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

    async def inpaint(self, image: bytes, regions: list[TextRegion], mask_data: Any = None) -> bytes:
        raise NotImplementedError("Stability AI inpainter not yet implemented")
