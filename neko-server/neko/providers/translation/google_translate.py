from __future__ import annotations

import json
import logging
from pathlib import Path

from google.cloud.translate_v3 import TranslationServiceAsyncClient
from google.oauth2 import service_account

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import RecognizedText, TranslatedText
from neko.providers.base import TranslatorProvider

log = logging.getLogger(__name__)


class GoogleTranslator(TranslatorProvider):
    name = "google-translate"
    stage = PipelineStage.TRANSLATE
    resource_type = ResourceType.NETWORK

    SOURCE_LANG = "ja"
    TARGET_LANG = "en-US"
    BATCH_SIZE = 128

    def __init__(
        self,
        credentials_path: str | None = None,
        project_id: str | None = None,
    ) -> None:
        self._credentials_path = credentials_path
        self._project_id = project_id
        self._client: TranslationServiceAsyncClient | None = None
        self._parent: str | None = None
        self._loaded = False

    async def load(self, progress_callback=None) -> None:
        if not self._credentials_path:
            raise RuntimeError(
                "GOOGLE_APPLICATION_CREDENTIALS not set — configure it in .env "
                "to use the Google translator"
            )
        creds_path = Path(self._credentials_path).expanduser()
        if not creds_path.exists():
            raise RuntimeError(
                f"Google credentials file not found: {creds_path}"
            )

        project_id = self._project_id
        if not project_id:
            with open(creds_path) as f:
                creds_json = json.load(f)
            project_id = creds_json.get("project_id")
            if not project_id:
                raise RuntimeError(
                    "GOOGLE_PROJECT_ID not set and credentials JSON has no project_id"
                )

        credentials = service_account.Credentials.from_service_account_file(str(creds_path))
        self._client = TranslationServiceAsyncClient(credentials=credentials)
        self._parent = f"projects/{project_id}/locations/global"
        self._loaded = True

    async def unload(self) -> None:
        self._client = None
        self._parent = None
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    async def translate(self, texts: list[RecognizedText]) -> list[TranslatedText]:
        if not self._loaded:
            raise RuntimeError("GoogleTranslator.translate() called before load()")
        non_empty_indices = [i for i, t in enumerate(texts) if t.text and t.text.strip()]
        results: list[str] = [""] * len(texts)

        for start in range(0, len(non_empty_indices), self.BATCH_SIZE):
            chunk_idx = non_empty_indices[start : start + self.BATCH_SIZE]
            request = {
                "parent": self._parent,
                "contents": [texts[i].text for i in chunk_idx],
                "mime_type": "text/plain",
                "source_language_code": self.SOURCE_LANG,
                "target_language_code": self.TARGET_LANG,
            }
            try:
                response = await self._client.translate_text(request=request)
            except Exception as exc:
                raise RuntimeError(f"Google translation request failed: {exc}") from exc

            translations = list(response.translations)
            if len(translations) != len(chunk_idx):
                raise RuntimeError(
                    f"Google returned {len(translations)} translations for {len(chunk_idx)} inputs"
                )
            for src_idx, tr in zip(chunk_idx, translations):
                results[src_idx] = tr.translated_text

        return [
            TranslatedText(original=texts[i], translated_text=results[i])
            for i in range(len(texts))
        ]
