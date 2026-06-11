"""Google Translation v2 Basic — REST-only, API-key auth.

We deliberately use v2 instead of v3 because:
- v2 accepts a simple API key, v3 requires service-account JWT + OAuth exchange.
- The features we'd lose moving from v3 to v2 (glossary, AutoML custom models,
  adaptive translation, document translation, long-running batch jobs) are not
  used today. If you need any of them, switch this provider back to v3 and
  reintroduce ``google-auth`` for token handling.
"""
from __future__ import annotations

import asyncio
import logging
import time

import httpx

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import RecognizedText, TranslatedText
from neko.providers.base import TranslatorProvider
from neko.runtime.perf import current_recorder, phase

log = logging.getLogger(__name__)


class GoogleTranslator(TranslatorProvider):
    name = "google-translate"
    stage = PipelineStage.TRANSLATE
    resource_type = ResourceType.NETWORK

    SOURCE_LANG = "ja"
    TARGET_LANG = "en"
    BATCH_SIZE = 128
    URL = "https://translation.googleapis.com/language/translate/v2"

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key
        self._loaded = False

    async def load(self, progress_callback=None) -> None:
        if not self._api_key:
            raise RuntimeError(
                "GOOGLE_API_KEY not set — configure it in .env or in Settings "
                "to use the Google translator"
            )
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    async def translate(
        self,
        texts: list[RecognizedText],
        *,
        image: bytes | None = None,
        progress=None,
    ) -> list[TranslatedText]:
        if not self._loaded:
            raise RuntimeError("GoogleTranslator.translate() called before load()")

        async with phase("preprocess"):
            non_empty_indices = [i for i, t in enumerate(texts) if t.text and t.text.strip()]
            if not non_empty_indices:
                return [
                    TranslatedText(original=texts[i], translated_text="")
                    for i in range(len(texts))
                ]
            results: list[str] = [""] * len(texts)
            batch_count = 0
            total_batches = (len(non_empty_indices) + self.BATCH_SIZE - 1) // self.BATCH_SIZE

        async with httpx.AsyncClient(timeout=30.0) as client:
            for start in range(0, len(non_empty_indices), self.BATCH_SIZE):
                async with phase("inference"):
                    chunk_idx = non_empty_indices[start : start + self.BATCH_SIZE]
                    payload = {
                        "q": [texts[i].text for i in chunk_idx],
                        "source": self.SOURCE_LANG,
                        "target": self.TARGET_LANG,
                        "format": "text",
                    }
                    http_start = time.perf_counter()
                    resp = await self._post_with_retry(client, payload)
                    http_ms = (time.perf_counter() - http_start) * 1000.0
                    rec = current_recorder()
                    if rec is not None:
                        rec.extras["http_ms"] = rec.extras.get("http_ms", 0.0) + http_ms
                    batch_count += 1
                if resp.status_code != 200:
                    raise RuntimeError(
                        f"Google translation request failed: {resp.status_code} "
                        f"{getattr(resp, 'text', '')}"
                    )
                async with phase("postprocess"):
                    translations = resp.json().get("data", {}).get("translations", [])
                    if len(translations) != len(chunk_idx):
                        raise RuntimeError(
                            f"Google returned {len(translations)} translations "
                            f"for {len(chunk_idx)} inputs"
                        )
                    for src_idx, tr in zip(chunk_idx, translations):
                        results[src_idx] = tr.get("translatedText", "")
                if progress and total_batches:
                    progress(batch_count / total_batches, f"translating batch {batch_count} of {total_batches}")

        async with phase("postprocess"):
            rec = current_recorder()
            if rec is not None:
                rec.record_extra("batches", batch_count)
            return [
                TranslatedText(original=texts[i], translated_text=results[i])
                for i in range(len(texts))
            ]

    async def _post_with_retry(
        self,
        client: httpx.AsyncClient,
        payload: dict,
    ) -> httpx.Response:
        params = {"key": self._api_key}
        for attempt in (0, 1):
            try:
                resp = await client.post(self.URL, params=params, json=payload)
            except httpx.HTTPError as exc:
                if attempt == 0:
                    await asyncio.sleep(1.0)
                    continue
                raise RuntimeError(f"Google translation request failed: {exc}") from exc

            if resp.status_code < 500 and resp.status_code != 429:
                return resp
            if attempt == 0:
                await asyncio.sleep(1.0)
                continue
            return resp
        return resp
