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


class DeepLTranslator(TranslatorProvider):
    name = "deepl"
    stage = PipelineStage.TRANSLATE
    resource_type = ResourceType.NETWORK

    SOURCE_LANG = "JA"
    TARGET_LANG = "EN-US"
    BATCH_SIZE = 50
    FREE_URL = "https://api-free.deepl.com/v2/translate"
    PRO_URL = "https://api.deepl.com/v2/translate"

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key
        self._loaded = False

    async def load(self, progress_callback=None) -> None:
        if not self._api_key:
            raise RuntimeError(
                "DEEPL_API_KEY not set — configure it in .env to use the DeepL translator"
            )
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    def _endpoint(self) -> str:
        return self.FREE_URL if self._api_key.endswith(":fx") else self.PRO_URL

    async def translate(
        self,
        texts: list[RecognizedText],
        *,
        image: bytes | None = None,
        progress=None,
    ) -> list[TranslatedText]:
        if not self._loaded:
            raise RuntimeError("DeepLTranslator.translate() called before load()")

        async with phase("preprocess"):
            non_empty_indices = [i for i, t in enumerate(texts) if t.text and t.text.strip()]
            if not non_empty_indices:
                return [
                    TranslatedText(original=texts[i], translated_text="")
                    for i in range(len(texts))
                ]
            results: list[str] = [""] * len(texts)
            url = self._endpoint()
            headers = {"Authorization": f"DeepL-Auth-Key {self._api_key}"}
            batch_count = 0
            total_batches = (len(non_empty_indices) + self.BATCH_SIZE - 1) // self.BATCH_SIZE

        async with httpx.AsyncClient(timeout=30.0) as client:
            for start in range(0, len(non_empty_indices), self.BATCH_SIZE):
                async with phase("inference"):
                    chunk_idx = non_empty_indices[start : start + self.BATCH_SIZE]
                    payload = {
                        "text": [texts[i].text for i in chunk_idx],
                        "source_lang": self.SOURCE_LANG,
                        "target_lang": self.TARGET_LANG,
                    }
                    http_start = time.perf_counter()
                    resp = await self._post_with_retry(client, url, headers, payload)
                    http_ms = (time.perf_counter() - http_start) * 1000.0
                    rec = current_recorder()
                    if rec is not None:
                        rec.extras["http_ms"] = rec.extras.get("http_ms", 0.0) + http_ms
                    batch_count += 1
                if resp.status_code != 200:
                    raise RuntimeError(
                        f"DeepL request failed: {resp.status_code} {getattr(resp, 'text', '')}"
                    )
                async with phase("postprocess"):
                    translations = resp.json().get("translations", [])
                    if len(translations) != len(chunk_idx):
                        raise RuntimeError(
                            f"DeepL returned {len(translations)} translations for {len(chunk_idx)} inputs"
                        )
                    for src_idx, tr in zip(chunk_idx, translations):
                        results[src_idx] = tr.get("text", "")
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
        url: str,
        headers: dict[str, str],
        payload: dict,
    ) -> httpx.Response:
        for attempt in (0, 1):
            try:
                resp = await client.post(url, headers=headers, json=payload)
            except httpx.HTTPError as exc:
                if attempt == 0:
                    await asyncio.sleep(1.0)
                    continue
                raise RuntimeError(f"DeepL request failed: {exc}") from exc

            if resp.status_code < 500 and resp.status_code != 429:
                return resp
            if attempt == 0:
                await asyncio.sleep(1.0)
                continue
            return resp
        return resp
