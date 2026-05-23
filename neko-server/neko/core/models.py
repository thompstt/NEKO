from __future__ import annotations
from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict
import numpy as np
from neko.core.enums import RegionType, BlockType, PipelineStage, ResourceType, ProviderStatus


class FontHints(BaseModel):
    model_config = ConfigDict(frozen=True)

    text_color: tuple[int, int, int]
    stroke_color: tuple[int, int, int]
    stroke_width: float
    font_size: float
    line_spacing: float
    direction: str
    angle: float


class TextRegion(BaseModel):
    model_config = ConfigDict(frozen=True)

    bounding_box: tuple[float, float, float, float]
    contour_points: list[tuple[float, float]] = []
    region_type: RegionType
    block_type: BlockType
    confidence: float
    font_hints: FontHints | None = None
    # Partial per-region routing override. Keys: "ocr", "translate", "inpaint".
    # Present key with bool wins; missing key falls back to type defaults.
    routing: dict[str, bool] | None = None


class DetectionResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    regions: list[TextRegion]
    mask: np.ndarray | None = None
    metadata: dict[str, Any] = {}


class RecognizedText(BaseModel):
    region: TextRegion
    text: str
    confidence: float


class TranslatedText(BaseModel):
    original: RecognizedText
    translated_text: str


class BubbleBox(BaseModel):
    x: int
    y: int
    width: int
    height: int


class PageSummary(BaseModel):
    id: str
    created_at: datetime
    completed_stages: list[PipelineStage]


class ProviderInfo(BaseModel):
    name: str
    stage: PipelineStage
    role: str = "primary"
    resource_type: ResourceType
    status: ProviderStatus
    load_progress: float | None = None
    # Model registry IDs this provider depends on. Empty for cloud APIs
    # (DeepL, Google Translate, etc.) — those have nothing to download.
    # Populated by the ProviderRegistry when a ModelRegistry is attached.
    model_ids: list[str] = []


class TextOverride(BaseModel):
    region_index: int
    text: str | None = None
    font_family: str | None = None
    font_size: int | None = None
    font_weight: str | None = None
    font_color: str | None = None
    stroke_color: str | None = None
    stroke_width: float | None = None
    alignment: str | None = None
    line_spacing: float | None = None
    offset_x: float | None = None
    offset_y: float | None = None


class PageEdits(BaseModel):
    text_overrides: list[TextOverride] = []
    layer_visibility: dict[str, bool] = {}
