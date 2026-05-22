"""YuzuMarker font detection provider."""
from __future__ import annotations

import asyncio
import io
import logging
import math

import numpy as np
from PIL import Image

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion, FontHints
from neko.providers.base import FontDetectorProvider, ProgressCallback
from neko.runtime.download_manager import DownloadManager
from neko.runtime.perf import phase

log = logging.getLogger(__name__)

FONT_INPUT_SIZE = 512
OUTPUT_DIM = 6162
FONT_CLASSES = 6150
DIRECTION_OFFSET = 6150
REGRESSION_OFFSET = 6152

BLACK_GRAY_THRESH = 60
BLACK_CHROMA_THRESH = 12
WHITE_GRAY_THRESH = 195
WHITE_CHROMA_THRESH = 243
SIMILAR_COLOR_THRESH = 16


def _sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    ex = math.exp(x)
    return ex / (1.0 + ex)


def _clamp_color(color: tuple[int, int, int]) -> tuple[int, int, int]:
    r, g, b = color
    if r <= BLACK_GRAY_THRESH and g <= BLACK_GRAY_THRESH and b <= BLACK_GRAY_THRESH:
        return (0, 0, 0)
    if r >= WHITE_GRAY_THRESH and g >= WHITE_GRAY_THRESH and b >= WHITE_GRAY_THRESH:
        return (255, 255, 255)
    if r <= BLACK_CHROMA_THRESH and g <= BLACK_CHROMA_THRESH and b <= BLACK_CHROMA_THRESH:
        return (0, 0, 0)
    if r >= WHITE_CHROMA_THRESH and g >= WHITE_CHROMA_THRESH and b >= WHITE_CHROMA_THRESH:
        return (255, 255, 255)
    return color


def _decode_regression(
    raw: np.ndarray,
    crop_width: float,
    direction_logits: np.ndarray | None = None,
) -> FontHints:
    vals = [_sigmoid(float(raw[i])) for i in range(10)]

    text_color = _clamp_color((
        int(vals[0] * 255),
        int(vals[1] * 255),
        int(vals[2] * 255),
    ))

    font_size = max(vals[3] * crop_width, 1.0)
    stroke_width = vals[4] * crop_width

    stroke_color = _clamp_color((
        int(vals[5] * 255),
        int(vals[6] * 255),
        int(vals[7] * 255),
    ))

    line_spacing = 1.0 + (vals[8] * crop_width) / font_size if font_size > 0 else 1.0
    angle = (vals[9] - 0.5) * 180.0

    # Disable stroke if colors are too similar
    if stroke_width > 0:
        if all(abs(t - s) <= SIMILAR_COLOR_THRESH for t, s in zip(text_color, stroke_color)):
            stroke_width = 0.0

    direction = "horizontal"
    if direction_logits is not None and len(direction_logits) >= 2:
        if direction_logits[1] > direction_logits[0]:
            direction = "vertical"

    return FontHints(
        text_color=text_color,
        stroke_color=stroke_color,
        stroke_width=float(stroke_width),
        font_size=float(font_size),
        line_spacing=float(line_spacing),
        direction=direction,
        angle=float(angle),
    )


class FontDetector(FontDetectorProvider):
    name = "yuzumarker-font"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.CPU
    role = "font_detector"

    HF_REPO = "ogkalu/yuzumarker-font-detection-onnx"
    HF_FILE = "font-detector.onnx"
    HF_REPOS = [HF_REPO]

    def __init__(self, downloads: DownloadManager | None, onnx_providers: list[str] | None = None):
        self._downloads = downloads
        self._session = None
        self._onnx_providers = onnx_providers

    async def load(self, progress_callback=None) -> None:
        import onnxruntime as ort

        model_path = await self._downloads.ensure(self.HF_REPO, self.HF_FILE)
        providers = self._onnx_providers or ["CPUExecutionProvider"]
        self._session = ort.InferenceSession(
            str(model_path), providers=providers,
        )

    async def unload(self) -> None:
        self._session = None

    @property
    def is_loaded(self) -> bool:
        return self._session is not None

    async def detect_fonts(
        self,
        image: bytes,
        regions: list[TextRegion],
        *,
        progress: ProgressCallback | None = None,
    ) -> list[FontHints]:
        if not regions:
            return []

        async with phase("preprocess"):
            pil_img = Image.open(io.BytesIO(image)).convert("RGB")
            batch, crop_widths = self._preprocess(pil_img, regions)
            input_name = self._session.get_inputs()[0].name
        if progress:
            progress(0.30, "preprocess")

        async with phase("inference"):
            raw_output = await asyncio.to_thread(
                self._session.run, None, {input_name: batch},
            )
            output = raw_output[0]  # (B, 6162)
        if progress:
            progress(0.90, "inference")

        async with phase("postprocess"):
            results: list[FontHints] = []
            for i in range(len(regions)):
                row = output[i]
                direction_logits = row[DIRECTION_OFFSET:REGRESSION_OFFSET]
                regression_raw = row[REGRESSION_OFFSET:]
                hints = _decode_regression(regression_raw, crop_widths[i], direction_logits)
                results.append(hints)
        if progress:
            progress(1.0, "postprocess")

        return results

    def _preprocess(
        self, pil_img: Image.Image, regions: list[TextRegion],
    ) -> tuple[np.ndarray, list[float]]:
        crops: list[np.ndarray] = []
        crop_widths: list[float] = []

        for region in regions:
            x0, y0, x1, y1 = region.bounding_box
            x0 = max(0, int(x0))
            y0 = max(0, int(y0))
            x1 = max(x0 + 1, int(x1))
            y1 = max(y0 + 1, int(y1))

            crop = pil_img.crop((x0, y0, x1, y1))
            crop_widths.append(float(x1 - x0))

            resized = crop.resize((FONT_INPUT_SIZE, FONT_INPUT_SIZE), Image.BICUBIC)
            arr = np.array(resized, dtype=np.float32) / 255.0
            arr = arr.transpose(2, 0, 1)  # HWC -> CHW
            crops.append(arr)

        batch = np.stack(crops, axis=0)
        return batch, crop_widths
