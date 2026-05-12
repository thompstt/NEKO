from __future__ import annotations

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import DetectionResult
from neko.providers.base import DetectorProvider


class GoogleVisionDetector(DetectorProvider):
    name = "google-vision"
    stage = PipelineStage.DETECT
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

    async def detect(self, image: bytes) -> DetectionResult:
        raise NotImplementedError("Google Vision detector not yet implemented")
