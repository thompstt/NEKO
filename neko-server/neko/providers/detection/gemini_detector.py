"""Manga text-region detection via Gemini on Vertex AI.

Returns classified bounding boxes (bubble / caption / sfx) from a single
multimodal call. Returns ``mask=None`` — the CTD auxiliary segmenter keeps
supplying the pixel mask, and the font detector keeps supplying hints; both
run independently of the primary detector in the scheduler's aux dispatch.
"""
from __future__ import annotations

import io
import json
import logging

from PIL import Image
from google.genai import types

from neko.core.enums import BlockType, PipelineStage, RegionType, ResourceType
from neko.core.models import DetectionResult, TextRegion
from neko.providers.base import DetectorProvider
from neko.providers.gcloud import (
    ADC_HELP,
    make_client,
    resolve_project,
    sniff_mime,
    with_retry,
)
from neko.runtime.perf import phase

log = logging.getLogger(__name__)

# Gemini doesn't emit calibrated detection scores; use a fixed confidence.
FIXED_CONFIDENCE = 0.9

# Boxes narrower/shorter than this (in pixels) produce degenerate crops
# downstream in OCR — drop them, mirroring RT-DETR's minimum box size.
MIN_BOX_PX = 2.0

PROMPT = """\
Detect every text region on this Japanese manga page.

Classify each region:
- "bubble": text inside a speech or thought bubble
- "caption": text in rectangular narration/caption boxes
- "sfx": sound-effect lettering drawn over the artwork

Box each region tightly around the text. Return a JSON array of:
{"box_2d": [ymin, xmin, ymax, xmax], "region_type": "<bubble|caption|sfx>"}
with coordinates normalized to 0-1000."""

RESPONSE_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "box_2d": {
                "type": "array",
                "items": {"type": "integer"},
                "minItems": 4,
                "maxItems": 4,
            },
            "region_type": {
                "type": "string",
                "enum": ["bubble", "caption", "sfx"],
            },
        },
        "required": ["box_2d", "region_type"],
    },
}


class GeminiDetector(DetectorProvider):
    name = "gemini-detect"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.NETWORK

    def __init__(self, project: str | None, location: str, model: str) -> None:
        self._project = project
        self._location = location
        self._model = model
        self._client = None

    async def load(self, progress_callback=None) -> None:
        project = resolve_project(self._project)
        if project is None:
            raise RuntimeError(ADC_HELP)
        self._client = make_client(project, self._location)

    async def unload(self) -> None:
        self._client = None

    @property
    def is_loaded(self) -> bool:
        return self._client is not None

    async def detect(
        self,
        image: bytes,
        *,
        progress=None,
    ) -> DetectionResult:
        if not self.is_loaded:
            raise RuntimeError("GeminiDetector.detect() called before load()")

        async with phase("preprocess"):
            with Image.open(io.BytesIO(image)) as pil_img:
                w, h = pil_img.size
            contents = [
                types.Part.from_bytes(data=image, mime_type=sniff_mime(image)),
                PROMPT,
            ]

        if progress:
            progress(0.1, "detecting text regions…")

        async with phase("inference"):
            response = await with_retry(
                lambda: self._client.aio.models.generate_content(
                    model=self._model,
                    contents=contents,
                    config={
                        "response_mime_type": "application/json",
                        "response_json_schema": RESPONSE_SCHEMA,
                    },
                )
            )

        async with phase("postprocess"):
            items = json.loads(response.text)
            regions: list[TextRegion] = []
            for item in items:
                ymin, xmin, ymax, xmax = item["box_2d"]
                x0 = min(max(xmin / 1000.0 * w, 0.0), float(w))
                y0 = min(max(ymin / 1000.0 * h, 0.0), float(h))
                x1 = min(max(xmax / 1000.0 * w, 0.0), float(w))
                y1 = min(max(ymax / 1000.0 * h, 0.0), float(h))
                if (x1 - x0) < MIN_BOX_PX or (y1 - y0) < MIN_BOX_PX:
                    log.debug("gemini-detect: dropping degenerate box %s", item)
                    continue
                try:
                    region_type = RegionType(item["region_type"])
                except ValueError:
                    log.warning(
                        "gemini-detect: unknown region_type %r, skipping",
                        item["region_type"],
                    )
                    continue
                regions.append(
                    TextRegion(
                        bounding_box=(x0, y0, x1, y1),
                        region_type=region_type,
                        block_type=BlockType.TEXT,
                        confidence=FIXED_CONFIDENCE,
                    )
                )
            if progress:
                progress(1.0, "detecting text regions…")
            return DetectionResult(
                regions=regions,
                mask=None,
                metadata={"provider": self.name, "model": self._model},
            )
