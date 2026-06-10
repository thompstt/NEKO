"""Manga OCR via Gemini on Vertex AI.

Sends every routed region crop in a single multimodal call. Gemini handles
vertical text, furigana, and stylized lettering better than classic OCR.
"""
from __future__ import annotations

import io
import json
import logging

from PIL import Image
from google.genai import types

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import RecognizedText, TextRegion
from neko.providers.base import OCRProvider
from neko.providers.gcloud import ADC_HELP, make_client, resolve_project, with_retry
from neko.runtime.perf import current_recorder, phase

log = logging.getLogger(__name__)

PROMPT = """\
Each attached image is a cropped text region from a Japanese manga page, in
order: image 0 first, image 1 second, and so on.

Transcribe the Japanese text in each image exactly as written. Do not
translate, do not add commentary, do not normalize characters. If an image
contains no legible text, use an empty string.

Return a JSON array with one object per image:
{"index": <image position>, "text": "<exact Japanese transcription>"}.
Every image index must appear exactly once."""

RESPONSE_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "index": {"type": "integer"},
            "text": {"type": "string"},
        },
        "required": ["index", "text"],
    },
}


class GeminiOCRProvider(OCRProvider):
    name = "gemini-ocr"
    stage = PipelineStage.OCR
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

    async def recognize(
        self,
        image: bytes,
        regions: list[TextRegion],
        *,
        progress=None,
    ) -> list[RecognizedText]:
        if not self.is_loaded:
            raise RuntimeError("GeminiOCRProvider.recognize() called before load()")
        if not regions:
            return []

        async with phase("preprocess"):
            pil_img = Image.open(io.BytesIO(image)).convert("RGB")
            w, h = pil_img.size
            contents: list = [PROMPT]
            for region in regions:
                x0, y0, x1, y1 = (int(v) for v in region.bounding_box)
                x0 = max(0, min(x0, w - 1))
                y0 = max(0, min(y0, h - 1))
                x1 = max(x0 + 1, min(x1, w))
                y1 = max(y0 + 1, min(y1, h))
                crop = pil_img.crop((x0, y0, x1, y1))
                buf = io.BytesIO()
                crop.save(buf, format="PNG")
                contents.append(
                    types.Part.from_bytes(data=buf.getvalue(), mime_type="image/png")
                )

        if progress:
            progress(0.1, f"reading {len(regions)} regions…")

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
            raw = response.text
            if not raw:
                raise RuntimeError(
                    "gemini-ocr: empty response from model (possible safety filter)"
                )
            items = json.loads(raw)
            by_index = {item["index"]: item["text"] for item in items}
            if len(items) != len(by_index):
                raise RuntimeError(
                    f"gemini-ocr returned {len(items)} items with duplicate indices "
                    f"for {len(regions)} regions"
                )
            expected = set(range(len(regions)))
            if set(by_index) != expected:
                raise RuntimeError(
                    f"gemini-ocr returned indices {sorted(by_index)} "
                    f"for {len(regions)} regions"
                )
            if progress:
                progress(1.0, f"reading {len(regions)} regions…")
            rec = current_recorder()
            if rec is not None:
                rec.record_extra("regions_processed", len(regions))
            return [
                RecognizedText(region=region, text=by_index[i], confidence=1.0)
                for i, region in enumerate(regions)
            ]
