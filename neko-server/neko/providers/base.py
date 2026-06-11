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
    # HuggingFace repo IDs this provider needs. The ModelRegistry resolves
    # these to model IDs at /config/providers query time so the UI can drive
    # download / load / delete actions. Empty for providers with no local
    # model files (cloud APIs).
    HF_REPOS: list[str] = []

    @abstractmethod
    async def load(self, progress_callback: ProgressCallback | None = None) -> None: ...

    @abstractmethod
    async def unload(self) -> None: ...

    @property
    @abstractmethod
    def is_loaded(self) -> bool: ...


class DetectorProvider(BaseProvider):
    @abstractmethod
    async def detect(
        self,
        image: bytes,
        *,
        progress: ProgressCallback | None = None,
    ) -> DetectionResult: ...


class SegmenterProvider(BaseProvider):
    @abstractmethod
    async def segment(
        self,
        image: bytes,
        *,
        progress: ProgressCallback | None = None,
    ) -> np.ndarray: ...


class FontDetectorProvider(BaseProvider):
    @abstractmethod
    async def detect_fonts(
        self,
        image: bytes,
        regions: list[TextRegion],
        *,
        progress: ProgressCallback | None = None,
    ) -> list[FontHints]: ...


class OCRProvider(BaseProvider):
    @abstractmethod
    async def recognize(
        self,
        image: bytes,
        regions: list[TextRegion],
        *,
        progress: ProgressCallback | None = None,
    ) -> list[RecognizedText]: ...


class TranslatorProvider(BaseProvider):
    @abstractmethod
    async def translate(
        self,
        texts: list[RecognizedText],
        *,
        image: bytes | None = None,
        progress: ProgressCallback | None = None,
    ) -> list[TranslatedText]: ...


class InpainterProvider(BaseProvider):
    @abstractmethod
    async def inpaint(
        self,
        image: bytes,
        regions: list[TextRegion],
        mask_data: Any = None,
        *,
        progress: ProgressCallback | None = None,
    ) -> bytes: ...


class RendererProvider(BaseProvider):
    @abstractmethod
    async def render(
        self,
        image: bytes,
        translations: list[TranslatedText],
        *,
        progress: ProgressCallback | None = None,
    ) -> bytes: ...
