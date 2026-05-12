from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Any, Callable

import numpy as np

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion, DetectionResult, RecognizedText, TranslatedText, FontHints


ProgressCallback = Callable[[float, str], None]


class BaseProvider(ABC):
    name: str
    stage: PipelineStage
    resource_type: ResourceType
    role: str = "primary"

    @abstractmethod
    async def load(self, progress_callback: ProgressCallback | None = None) -> None: ...

    @abstractmethod
    async def unload(self) -> None: ...

    @property
    @abstractmethod
    def is_loaded(self) -> bool: ...


class DetectorProvider(BaseProvider):
    @abstractmethod
    async def detect(self, image: bytes) -> DetectionResult: ...


class SegmenterProvider(BaseProvider):
    @abstractmethod
    async def segment(self, image: bytes) -> np.ndarray: ...


class FontDetectorProvider(BaseProvider):
    @abstractmethod
    async def detect_fonts(self, image: bytes, regions: list[TextRegion]) -> list[FontHints]: ...


class OCRProvider(BaseProvider):
    @abstractmethod
    async def recognize(self, image: bytes, regions: list[TextRegion]) -> list[RecognizedText]: ...


class TranslatorProvider(BaseProvider):
    @abstractmethod
    async def translate(self, texts: list[RecognizedText]) -> list[TranslatedText]: ...


class InpainterProvider(BaseProvider):
    @abstractmethod
    async def inpaint(self, image: bytes, regions: list[TextRegion], mask_data: Any = None) -> bytes: ...


class RendererProvider(BaseProvider):
    @abstractmethod
    async def render(self, image: bytes, translations: list[TranslatedText]) -> bytes: ...
