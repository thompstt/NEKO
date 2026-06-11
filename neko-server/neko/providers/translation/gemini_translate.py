"""Context-aware manga translation via Gemini on Vertex AI.

Unlike the line-by-line NMT translators (deepl, google-translate), this
provider sends the full page image plus every line in reading order in a
single call, so the model can resolve speakers, tone, and ambiguous
pronouns from visual context.
"""
from __future__ import annotations

import json
import logging

from google.genai import types

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import RecognizedText, TranslatedText
from neko.providers.base import TranslatorProvider
from neko.providers.gcloud import (
    ADC_HELP,
    make_client,
    resolve_project,
    sniff_mime,
    with_retry,
)
from neko.runtime.perf import phase

log = logging.getLogger(__name__)

PROMPT = """\
You are translating Japanese manga dialogue into English.

The attached image is the full manga page, for visual and story context.
Below are the Japanese text lines from that page in reading order, one per
line, prefixed by their index.

Translate each line into natural English dialogue:
- Use the page image to resolve speakers, tone, and ambiguous pronouns.
- Keep each character's voice consistent across lines.
- Keep translations concise enough to fit the original speech bubble.
- Translate sound-effect text into short English onomatopoeia.

Return a JSON array with one object per input line:
{"index": <input line index>, "text": "<English translation>"}.
Every input index must appear exactly once."""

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


class GeminiTranslator(TranslatorProvider):
    name = "gemini-translate"
    stage = PipelineStage.TRANSLATE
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

    async def translate(
        self,
        texts: list[RecognizedText],
        *,
        image: bytes | None = None,
        progress=None,
    ) -> list[TranslatedText]:
        if not self.is_loaded:
            raise RuntimeError("GeminiTranslator.translate() called before load()")

        async with phase("preprocess"):
            non_empty = [i for i, t in enumerate(texts) if t.text and t.text.strip()]
            if not non_empty:
                return [
                    TranslatedText(original=t, translated_text="") for t in texts
                ]
            lines = "\n".join(
                f"{j}: {texts[i].text}" for j, i in enumerate(non_empty)
            )
            contents: list = []
            if image is not None:
                contents.append(
                    types.Part.from_bytes(data=image, mime_type=sniff_mime(image))
                )
            contents.append(f"{PROMPT}\n\nLines:\n{lines}")

        if progress:
            progress(0.1, "translating page…")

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
            try:
                items = json.loads(response.text)
            except (TypeError, json.JSONDecodeError) as exc:
                raise RuntimeError(
                    f"gemini-translate: invalid JSON from model: {exc}"
                ) from exc
            if not isinstance(items, list) or not all(
                isinstance(item, dict) for item in items
            ):
                raise RuntimeError(
                    f"gemini-translate: unexpected response structure: {type(items).__name__}"
                )
            by_index = {item["index"]: item["text"] for item in items}
            expected = set(range(len(non_empty)))
            if set(by_index) != expected:
                raise RuntimeError(
                    f"gemini-translate returned indices {sorted(by_index)} "
                    f"for {len(non_empty)} input lines"
                )
            results = [""] * len(texts)
            for j, i in enumerate(non_empty):
                results[i] = by_index[j]
            if progress:
                progress(1.0, "translating page…")
            return [
                TranslatedText(original=texts[i], translated_text=results[i])
                for i in range(len(texts))
            ]
