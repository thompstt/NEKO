# Pipeline Completion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finish the INPAINT, TRANSLATE, and RENDER pipeline stages so a manga page can be processed end-to-end into a translated image.

**Architecture:** Three new providers slotting into the existing `ProviderRegistry` — `AOTProvider` (new default inpainter, ports `zyddnys/manga-image-translator`'s AOTGenerator), `DeepLTranslator` + `GoogleTranslator` (REST/SDK clients), and `NekoRenderer` (Pillow-based, koharu-style horizontal-LTR text fitting). No `core/` contract changes; the scheduler, frontend client, and download manager already wire these stages.

**Tech Stack:** Python 3.11+, FastAPI, PyTorch, safetensors, Pillow, httpx, google-cloud-translate v3, pytest + pytest-asyncio.

**Spec:** `docs/superpowers/specs/2026-05-13-pipeline-completion-design.md`

---

## File Map

### Server only — no frontend changes

**New files:**
- `neko-server/neko/providers/inpainting/aot.py` — AOTGenerator architecture + AOTProvider.
- `neko-server/neko/providers/translation/google_translate.py` — GoogleTranslator (v3 service-account).
- `neko-server/neko/providers/rendering/_layout.py` — pure word-wrap + binary-search bubble fitting.
- `neko-server/neko/assets/__init__.py` — empty marker so importlib.resources can find assets.
- `neko-server/neko/assets/fonts/__init__.py` — same.
- `neko-server/neko/assets/fonts/Bangers-Regular.ttf` — bundled OFL font.
- `neko-server/tests/test_providers/test_aot.py`
- `neko-server/tests/test_providers/test_deepl.py`
- `neko-server/tests/test_providers/test_google_translate.py`
- `neko-server/tests/test_providers/test_neko_renderer.py`
- `neko-server/tests/test_providers/test_render_layout.py`

**Modified files:**
- `neko-server/neko/providers/translation/deepl.py` — replace stub with httpx implementation.
- `neko-server/neko/providers/rendering/neko_renderer.py` — replace stub with Pillow implementation.
- `neko-server/neko/runtime/config.py` — add google fields, font_path, flip INPAINT default to `"aot"`.
- `neko-server/neko/main.py` — register new providers, add AOT to model registry, pass config args.
- `neko-server/pyproject.toml` — add `google-cloud-translate>=3.15.0`, package-data globs for fonts.
- `neko-server/tests/test_providers/test_stubs.py` — remove DeepL + NekoRenderer stub-assertion classes (Stability + Google Vision blocks stay).
- `neko-server/tests/test_integration.py` — append one real-provider end-to-end test.

---

## Task 1: Remove stale stub tests

The existing `test_stubs.py` asserts that DeepLTranslator and NekoRenderer raise `NotImplementedError`. Those assertions will break once we implement them. Remove just those two test classes so the test suite stays green between commits.

**Files:**
- Modify: `neko-server/tests/test_providers/test_stubs.py`

- [ ] **Step 1: Delete `TestDeepLTranslator` and `TestNekoRenderer` classes**

In `neko-server/tests/test_providers/test_stubs.py`, delete the entire `class TestDeepLTranslator: ...` block and the entire `class TestNekoRenderer: ...` block. Keep `TestGoogleVisionDetector` and `TestStabilityInpainter`.

- [ ] **Step 2: Run the trimmed test file**

```bash
cd neko-server && pytest tests/test_providers/test_stubs.py -v
```

Expected: passes with only Google Vision and Stability classes remaining (8 tests).

- [ ] **Step 3: Commit**

```bash
git add tests/test_providers/test_stubs.py
git commit -m "test: drop DeepL/NekoRenderer stub-assertion tests pre-implementation"
```

---

## Task 2: ServerConfig fields for Google + font_path

Add three new optional config fields. No default-provider flip yet — that happens once AOT is registered.

**Files:**
- Modify: `neko-server/neko/runtime/config.py`
- Test: `neko-server/tests/test_runtime/test_config.py`

- [ ] **Step 1: Write the failing test**

Append to `neko-server/tests/test_runtime/test_config.py`:

```python
def test_config_has_google_and_font_fields():
    from neko.runtime.config import ServerConfig
    cfg = ServerConfig()
    assert cfg.google_application_credentials is None
    assert cfg.google_project_id is None
    assert cfg.font_path is None


def test_config_reads_google_creds_from_env(monkeypatch):
    from neko.runtime.config import ServerConfig
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/tmp/creds.json")
    monkeypatch.setenv("GOOGLE_PROJECT_ID", "my-project")
    cfg = ServerConfig()
    assert cfg.google_application_credentials == "/tmp/creds.json"
    assert cfg.google_project_id == "my-project"
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd neko-server && pytest tests/test_runtime/test_config.py::test_config_has_google_and_font_fields tests/test_runtime/test_config.py::test_config_reads_google_creds_from_env -v
```

Expected: FAIL — `AttributeError: 'ServerConfig' object has no attribute 'google_application_credentials'`.

- [ ] **Step 3: Add the fields to ServerConfig**

In `neko-server/neko/runtime/config.py`, in the `ServerConfig` class, add these fields beside the existing secrets:

```python
    # --- Secrets (from env / .env) ---
    deepl_api_key: str | None = None
    google_vision_api_key: str | None = None
    stability_api_key: str | None = None
    neko_auth_token: str | None = None
    google_application_credentials: str | None = None
    google_project_id: str | None = None

    # --- Preferences (from TOML) ---
    host: str = "0.0.0.0"
    port: int = 8080
    model_cache_dir: str = "~/.neko/models"
    sessions_dir: str = "~/.neko/sessions"
    font_path: str | None = None
    active_providers: dict[PipelineStage, str] = {}
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd neko-server && pytest tests/test_runtime/test_config.py -v
```

Expected: all config tests pass.

- [ ] **Step 5: Commit**

```bash
git add neko/runtime/config.py tests/test_runtime/test_config.py
git commit -m "config: add google_application_credentials, google_project_id, font_path"
```

---

## Task 3: Real DeepLTranslator

Replace the `NotImplementedError` stub with an httpx-based implementation that batches at 50 inputs per call, routes free vs pro by key suffix, and preserves order around empty strings.

**Files:**
- Modify: `neko-server/neko/providers/translation/deepl.py`
- Test: `neko-server/tests/test_providers/test_deepl.py` (new)

- [ ] **Step 1: Write the failing tests**

Create `neko-server/tests/test_providers/test_deepl.py`:

```python
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import RecognizedText, TextRegion, RegionType, BlockType
from neko.providers.translation.deepl import DeepLTranslator


def _make_text(text: str) -> RecognizedText:
    region = TextRegion(
        bounding_box=(0.0, 0.0, 10.0, 10.0),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )
    return RecognizedText(region=region, text=text, confidence=1.0)


class TestDeepLMetadata:
    def test_class_metadata(self):
        assert DeepLTranslator.name == "deepl"
        assert DeepLTranslator.stage == PipelineStage.TRANSLATE
        assert DeepLTranslator.resource_type == ResourceType.NETWORK


class TestDeepLLoad:
    @pytest.mark.asyncio
    async def test_load_without_key_raises(self):
        p = DeepLTranslator(api_key=None)
        with pytest.raises(RuntimeError, match="DEEPL_API_KEY"):
            await p.load()

    @pytest.mark.asyncio
    async def test_load_with_key_succeeds(self):
        p = DeepLTranslator(api_key="abc:fx")
        await p.load()
        assert p.is_loaded


class TestDeepLEndpointRouting:
    @pytest.mark.asyncio
    async def test_free_key_routes_to_free_endpoint(self):
        captured: list[str] = []

        async def fake_post(self, url, *args, **kwargs):
            captured.append(url)
            resp = MagicMock(spec=httpx.Response)
            resp.status_code = 200
            resp.json = MagicMock(return_value={"translations": [{"text": "Hi"}]})
            return resp

        with patch.object(httpx.AsyncClient, "post", fake_post):
            p = DeepLTranslator(api_key="abc:fx")
            await p.load()
            await p.translate([_make_text("hello")])

        assert captured == ["https://api-free.deepl.com/v2/translate"]

    @pytest.mark.asyncio
    async def test_pro_key_routes_to_pro_endpoint(self):
        captured: list[str] = []

        async def fake_post(self, url, *args, **kwargs):
            captured.append(url)
            resp = MagicMock(spec=httpx.Response)
            resp.status_code = 200
            resp.json = MagicMock(return_value={"translations": [{"text": "Hi"}]})
            return resp

        with patch.object(httpx.AsyncClient, "post", fake_post):
            p = DeepLTranslator(api_key="prokey-without-suffix")
            await p.load()
            await p.translate([_make_text("hello")])

        assert captured == ["https://api.deepl.com/v2/translate"]


class TestDeepLTranslate:
    @pytest.mark.asyncio
    async def test_batches_at_50(self):
        calls: list[int] = []

        async def fake_post(self, url, *args, **kwargs):
            n = len(kwargs["json"]["text"])
            calls.append(n)
            resp = MagicMock(spec=httpx.Response)
            resp.status_code = 200
            resp.json = MagicMock(return_value={"translations": [{"text": "x"}] * n})
            return resp

        with patch.object(httpx.AsyncClient, "post", fake_post):
            p = DeepLTranslator(api_key="abc:fx")
            await p.load()
            inputs = [_make_text(f"t{i}") for i in range(75)]
            await p.translate(inputs)

        assert calls == [50, 25]

    @pytest.mark.asyncio
    async def test_preserves_order_and_empty_strings(self):
        async def fake_post(self, url, *args, **kwargs):
            sent = kwargs["json"]["text"]
            # echo each input prefixed with EN: to make order checkable
            translated = [{"text": f"EN:{t}"} for t in sent]
            resp = MagicMock(spec=httpx.Response)
            resp.status_code = 200
            resp.json = MagicMock(return_value={"translations": translated})
            return resp

        with patch.object(httpx.AsyncClient, "post", fake_post):
            p = DeepLTranslator(api_key="abc:fx")
            await p.load()
            inputs = [
                _make_text("first"),
                _make_text("   "),
                _make_text("second"),
                _make_text(""),
                _make_text("third"),
            ]
            out = await p.translate(inputs)

        assert [t.translated_text for t in out] == ["EN:first", "", "EN:second", "", "EN:third"]
        # original references preserved per position
        assert [t.original.text for t in out] == ["first", "   ", "second", "", "third"]

    @pytest.mark.asyncio
    async def test_propagates_5xx_error(self):
        async def fake_post(self, url, *args, **kwargs):
            resp = MagicMock(spec=httpx.Response)
            resp.status_code = 500
            resp.text = "boom"
            return resp

        with patch.object(httpx.AsyncClient, "post", fake_post):
            p = DeepLTranslator(api_key="abc:fx")
            await p.load()
            with pytest.raises(RuntimeError, match="DeepL"):
                await p.translate([_make_text("hello")])
```

- [ ] **Step 2: Run the tests to verify they fail**

```bash
cd neko-server && pytest tests/test_providers/test_deepl.py -v
```

Expected: most tests fail (existing stub takes no `api_key` kwarg and raises `NotImplementedError`).

- [ ] **Step 3: Replace the deepl.py stub with the real implementation**

Overwrite `neko-server/neko/providers/translation/deepl.py`:

```python
from __future__ import annotations

import asyncio
import logging

import httpx

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import RecognizedText, TranslatedText
from neko.providers.base import TranslatorProvider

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

    async def translate(self, texts: list[RecognizedText]) -> list[TranslatedText]:
        # Index of non-empty inputs; empties pass through as empty translations.
        non_empty_indices = [i for i, t in enumerate(texts) if t.text and t.text.strip()]
        results: list[str] = [""] * len(texts)

        url = self._endpoint()
        headers = {"Authorization": f"DeepL-Auth-Key {self._api_key}"}

        async with httpx.AsyncClient(timeout=30.0) as client:
            for start in range(0, len(non_empty_indices), self.BATCH_SIZE):
                chunk_idx = non_empty_indices[start : start + self.BATCH_SIZE]
                payload = {
                    "text": [texts[i].text for i in chunk_idx],
                    "source_lang": self.SOURCE_LANG,
                    "target_lang": self.TARGET_LANG,
                }
                resp = await self._post_with_retry(client, url, headers, payload)
                if resp.status_code != 200:
                    raise RuntimeError(
                        f"DeepL request failed: {resp.status_code} {getattr(resp, 'text', '')}"
                    )
                translations = resp.json().get("translations", [])
                if len(translations) != len(chunk_idx):
                    raise RuntimeError(
                        f"DeepL returned {len(translations)} translations for {len(chunk_idx)} inputs"
                    )
                for src_idx, tr in zip(chunk_idx, translations):
                    results[src_idx] = tr.get("text", "")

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
        # One retry on 429 / 5xx, then surface the error.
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
        return resp  # unreachable; satisfies type checker
```

- [ ] **Step 4: Run the tests to verify they pass**

```bash
cd neko-server && pytest tests/test_providers/test_deepl.py -v
```

Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add neko/providers/translation/deepl.py tests/test_providers/test_deepl.py
git commit -m "feat(translation): real DeepL provider with batching and tier auto-detect"
```

---

## Task 4: Add google-cloud-translate dependency

Add the SDK dep before writing the Google provider so imports work in test runs.

**Files:**
- Modify: `neko-server/pyproject.toml`

- [ ] **Step 1: Add the dependency**

In `neko-server/pyproject.toml` under `[project] dependencies = [...]`, append the line:

```toml
    "google-cloud-translate>=3.15.0",
```

So the dependencies block ends like:

```toml
    "Pillow",
    "tomli-w",
    "google-cloud-translate>=3.15.0",
]
```

- [ ] **Step 2: Install the new dep**

```bash
cd neko-server && pip install -e ".[dev]"
```

Expected: `google-cloud-translate` installs alongside its grpc/auth deps.

- [ ] **Step 3: Verify the import works**

```bash
cd neko-server && python -c "from google.cloud.translate_v3 import TranslationServiceAsyncClient; print('ok')"
```

Expected: prints `ok`.

- [ ] **Step 4: Commit**

```bash
git add pyproject.toml
git commit -m "deps: add google-cloud-translate for Google translation provider"
```

---

## Task 5: GoogleTranslator (Translation v3 service-account)

New provider that uses the async google-cloud-translate client. Mirrors DeepL's empty-filter and order-preservation behavior with a larger batch size.

**Files:**
- Create: `neko-server/neko/providers/translation/google_translate.py`
- Test: `neko-server/tests/test_providers/test_google_translate.py`

- [ ] **Step 1: Write the failing tests**

Create `neko-server/tests/test_providers/test_google_translate.py`:

```python
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import RecognizedText, TextRegion, RegionType, BlockType
from neko.providers.translation.google_translate import GoogleTranslator


def _make_text(text: str) -> RecognizedText:
    region = TextRegion(
        bounding_box=(0.0, 0.0, 10.0, 10.0),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )
    return RecognizedText(region=region, text=text, confidence=1.0)


def _write_creds(tmp_path: Path, project_id: str) -> Path:
    path = tmp_path / "creds.json"
    path.write_text(json.dumps({
        "type": "service_account",
        "project_id": project_id,
        "client_email": "x@y.iam.gserviceaccount.com",
        "private_key": "-----BEGIN PRIVATE KEY-----\nfake\n-----END PRIVATE KEY-----\n",
        "token_uri": "https://oauth2.googleapis.com/token",
    }))
    return path


class TestGoogleTranslatorMetadata:
    def test_class_metadata(self):
        assert GoogleTranslator.name == "google-translate"
        assert GoogleTranslator.stage == PipelineStage.TRANSLATE
        assert GoogleTranslator.resource_type == ResourceType.NETWORK


class TestGoogleTranslatorLoad:
    @pytest.mark.asyncio
    async def test_load_without_credentials_raises(self):
        p = GoogleTranslator(credentials_path=None, project_id=None)
        with pytest.raises(RuntimeError, match="GOOGLE_APPLICATION_CREDENTIALS"):
            await p.load()

    @pytest.mark.asyncio
    async def test_load_reads_project_id_from_json(self, tmp_path):
        creds = _write_creds(tmp_path, project_id="from-json-id")

        with patch(
            "neko.providers.translation.google_translate.TranslationServiceAsyncClient"
        ) as MockClient, patch(
            "neko.providers.translation.google_translate.service_account.Credentials.from_service_account_file"
        ) as MockCreds:
            MockCreds.return_value = MagicMock()
            MockClient.return_value = MagicMock()

            p = GoogleTranslator(credentials_path=str(creds), project_id=None)
            await p.load()

        assert p._parent == "projects/from-json-id/locations/global"
        assert p.is_loaded


class TestGoogleTranslate:
    @pytest.mark.asyncio
    async def test_batches_at_128(self, tmp_path):
        creds = _write_creds(tmp_path, project_id="proj")
        call_sizes: list[int] = []

        async def fake_translate(request, *args, **kwargs):
            contents = request["contents"]
            call_sizes.append(len(contents))
            response = MagicMock()
            response.translations = [
                MagicMock(translated_text=f"EN:{c}") for c in contents
            ]
            return response

        with patch(
            "neko.providers.translation.google_translate.TranslationServiceAsyncClient"
        ) as MockClient, patch(
            "neko.providers.translation.google_translate.service_account.Credentials.from_service_account_file"
        ):
            instance = MockClient.return_value
            instance.translate_text = AsyncMock(side_effect=fake_translate)

            p = GoogleTranslator(credentials_path=str(creds), project_id=None)
            await p.load()
            inputs = [_make_text(f"t{i}") for i in range(200)]
            await p.translate(inputs)

        assert call_sizes == [128, 72]

    @pytest.mark.asyncio
    async def test_preserves_order_and_empty_strings(self, tmp_path):
        creds = _write_creds(tmp_path, project_id="proj")

        async def fake_translate(request, *args, **kwargs):
            response = MagicMock()
            response.translations = [
                MagicMock(translated_text=f"EN:{c}") for c in request["contents"]
            ]
            return response

        with patch(
            "neko.providers.translation.google_translate.TranslationServiceAsyncClient"
        ) as MockClient, patch(
            "neko.providers.translation.google_translate.service_account.Credentials.from_service_account_file"
        ):
            instance = MockClient.return_value
            instance.translate_text = AsyncMock(side_effect=fake_translate)

            p = GoogleTranslator(credentials_path=str(creds), project_id=None)
            await p.load()
            inputs = [
                _make_text("first"),
                _make_text(""),
                _make_text("second"),
                _make_text("   "),
                _make_text("third"),
            ]
            out = await p.translate(inputs)

        assert [t.translated_text for t in out] == ["EN:first", "", "EN:second", "", "EN:third"]
```

- [ ] **Step 2: Run the tests to verify they fail**

```bash
cd neko-server && pytest tests/test_providers/test_google_translate.py -v
```

Expected: collection error — `google_translate.py` does not exist.

- [ ] **Step 3: Create `google_translate.py`**

Create `neko-server/neko/providers/translation/google_translate.py`:

```python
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
```

- [ ] **Step 4: Adjust the test mock to match the keyword form**

The implementation calls `translate_text(request=request)` (keyword), but the test mock signature uses `(request, *args, **kwargs)`. Confirm the mock can accept it — the test uses `side_effect=fake_translate`, and Python passes `request` positionally because of `request=request`. Check the test fixture:

```bash
cd neko-server && pytest tests/test_providers/test_google_translate.py -v
```

If a test fails with "got unexpected keyword argument 'request'", change the `fake_translate` signature in the test to `async def fake_translate(request=None, *args, **kwargs):`.

- [ ] **Step 5: Run the tests to verify they pass**

```bash
cd neko-server && pytest tests/test_providers/test_google_translate.py -v
```

Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add neko/providers/translation/google_translate.py tests/test_providers/test_google_translate.py
git commit -m "feat(translation): Google Cloud Translation v3 provider with service-account auth"
```

---

## Task 6: Wire translators into main.py

Update `main.py` to pass config args into the provider constructors and register the Google translator.

**Files:**
- Modify: `neko-server/neko/main.py`

- [ ] **Step 1: Update the imports**

In `neko-server/neko/main.py`, in the lifespan block where providers are imported, replace the translation imports section:

```python
        from neko.providers.translation.deepl import DeepLTranslator
        from neko.providers.translation.google_translate import GoogleTranslator
```

- [ ] **Step 2: Update the provider registrations**

In the same file, change the existing translator registration line:

```python
        registry.register(DeepLTranslator())
```

to:

```python
        registry.register(DeepLTranslator(api_key=config.deepl_api_key))
        registry.register(GoogleTranslator(
            credentials_path=config.google_application_credentials,
            project_id=config.google_project_id,
        ))
```

- [ ] **Step 3: Run the existing integration tests**

```bash
cd neko-server && pytest tests/test_integration.py -v
```

Expected: all 7 tests still pass (the mock providers override these registrations in the integration app).

- [ ] **Step 4: Run the full test suite**

```bash
cd neko-server && pytest -v
```

Expected: green (DeepL/Google tests pass; integration mocks unaffected; nothing else regresses).

- [ ] **Step 5: Commit**

```bash
git add neko/main.py
git commit -m "main: register GoogleTranslator and pass api_key/creds into providers"
```

---

## Task 7: AOTGenerator architecture module

Port the `AOTGenerator` and its helper modules from `zyddnys/manga-image-translator`. This is the network alone; the provider class comes in Task 8.

**Files:**
- Create: `neko-server/neko/providers/inpainting/aot.py`

- [ ] **Step 1: Write a smoke test for the architecture**

Create `neko-server/tests/test_providers/test_aot.py` with just this initial class:

```python
from __future__ import annotations

import pytest
import torch

from neko.core.enums import PipelineStage, ResourceType


class TestAOTArchitecture:
    def test_aot_generator_forward_shape(self):
        from neko.providers.inpainting.aot import AOTGenerator

        net = AOTGenerator().eval()
        img = torch.zeros(1, 3, 64, 64)
        mask = torch.zeros(1, 1, 64, 64)
        with torch.no_grad():
            out = net(img, mask)
        assert out.shape == (1, 3, 64, 64)
        # Output is clipped to [-1, 1] in eval mode
        assert out.min().item() >= -1.0
        assert out.max().item() <= 1.0
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd neko-server && pytest tests/test_providers/test_aot.py::TestAOTArchitecture::test_aot_generator_forward_shape -v
```

Expected: collection error — module does not exist.

- [ ] **Step 3: Create the AOT architecture module**

Create `neko-server/neko/providers/inpainting/aot.py` with the architecture (provider class added in Task 8):

```python
"""AOT inpainting model — ported from zyddnys/manga-image-translator.

Architecture: AOTGenerator with gated weight-standardized convolutions and 10
AOTBlocks (dilation rates [2, 4, 8, 16]). Input is the masked RGB image plus
a binary text mask (cat as [mask, img] internally); output is the inpainted
RGB clipped to [-1, 1] in eval mode.
"""
from __future__ import annotations

from typing import List, Optional

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


# ---------------------------------------------------------------------------
# Normalization-free activations (NFNet-style scale factors).
# ---------------------------------------------------------------------------


def _relu_nf(x: torch.Tensor) -> torch.Tensor:
    return F.relu(x) * 1.7139588594436646


class _LambdaLayer(nn.Module):
    def __init__(self, f):
        super().__init__()
        self.f = f

    def forward(self, x):
        return self.f(x)


# ---------------------------------------------------------------------------
# Scaled Weight Standardized convolutions.
# ---------------------------------------------------------------------------


class _ScaledWSConv2d(nn.Conv2d):
    def __init__(
        self, in_channels, out_channels, kernel_size,
        stride=1, padding=0, dilation=1, groups=1, bias=True,
        gain=True, eps=1e-4,
    ):
        nn.Conv2d.__init__(
            self, in_channels, out_channels, kernel_size, stride,
            padding, dilation, groups, bias,
        )
        if gain:
            self.gain = nn.Parameter(torch.ones(self.out_channels, 1, 1, 1))
        else:
            self.gain = None
        self.eps = eps

    def get_weight(self):
        fan_in = np.prod(self.weight.shape[1:])
        var, mean = torch.var_mean(self.weight, dim=(1, 2, 3), keepdims=True)
        scale = torch.rsqrt(torch.max(
            var * fan_in, torch.tensor(self.eps).to(var.device),
        )) * self.gain.view_as(var).to(var.device)
        shift = mean * scale
        return self.weight * scale - shift

    def forward(self, x):
        return F.conv2d(
            x, self.get_weight(), self.bias, self.stride, self.padding,
            self.dilation, self.groups,
        )


class _ScaledWSTransposeConv2d(nn.ConvTranspose2d):
    def __init__(
        self, in_channels: int, out_channels: int, kernel_size,
        stride=1, padding=0, output_padding=0, groups: int = 1,
        bias: bool = True, dilation: int = 1, gain=True, eps=1e-4,
    ):
        nn.ConvTranspose2d.__init__(
            self, in_channels, out_channels, kernel_size, stride,
            padding, output_padding, groups, bias, dilation, "zeros",
        )
        if gain:
            self.gain = nn.Parameter(torch.ones(self.in_channels, 1, 1, 1))
        else:
            self.gain = None
        self.eps = eps

    def get_weight(self):
        fan_in = np.prod(self.weight.shape[1:])
        var, mean = torch.var_mean(self.weight, dim=(1, 2, 3), keepdims=True)
        scale = torch.rsqrt(torch.max(
            var * fan_in, torch.tensor(self.eps).to(var.device),
        )) * self.gain.view_as(var).to(var.device)
        shift = mean * scale
        return self.weight * scale - shift

    def forward(self, x, output_size: Optional[List[int]] = None):
        output_padding = self._output_padding(
            x, output_size, self.stride, self.padding, self.kernel_size, self.dilation,
        )
        return F.conv_transpose2d(
            x, self.get_weight(), self.bias, self.stride, self.padding,
            output_padding, self.groups, self.dilation,
        )


# ---------------------------------------------------------------------------
# Gated convolutions with reflection padding.
# ---------------------------------------------------------------------------


class _GatedWSConvPadded(nn.Module):
    def __init__(self, in_ch, out_ch, ks, stride=1, dilation=1):
        super().__init__()
        self.padding = nn.ReflectionPad2d(((ks - 1) * dilation) // 2)
        self.conv = _ScaledWSConv2d(in_ch, out_ch, kernel_size=ks, stride=stride, dilation=dilation)
        self.conv_gate = _ScaledWSConv2d(in_ch, out_ch, kernel_size=ks, stride=stride, dilation=dilation)

    def forward(self, x):
        x = self.padding(x)
        signal = self.conv(x)
        gate = torch.sigmoid(self.conv_gate(x))
        return signal * gate * 1.8


class _GatedWSTransposeConvPadded(nn.Module):
    def __init__(self, in_ch, out_ch, ks, stride=1):
        super().__init__()
        self.conv = _ScaledWSTransposeConv2d(in_ch, out_ch, kernel_size=ks, stride=stride, padding=(ks - 1) // 2)
        self.conv_gate = _ScaledWSTransposeConv2d(in_ch, out_ch, kernel_size=ks, stride=stride, padding=(ks - 1) // 2)

    def forward(self, x):
        signal = self.conv(x)
        gate = torch.sigmoid(self.conv_gate(x))
        return signal * gate * 1.8


# ---------------------------------------------------------------------------
# AOT block: multi-dilation context mixing with a gated update.
# ---------------------------------------------------------------------------


def _my_layer_norm(feat: torch.Tensor) -> torch.Tensor:
    mean = feat.mean((2, 3), keepdim=True)
    std = feat.std((2, 3), keepdim=True) + 1e-9
    feat = 2 * (feat - mean) / std - 1
    return 5 * feat


class _AOTBlock(nn.Module):
    def __init__(self, dim, rates=(2, 4, 8, 16)):
        super().__init__()
        self.rates = list(rates)
        for i, rate in enumerate(self.rates):
            self.add_module(
                f"block{str(i).zfill(2)}",
                nn.Sequential(
                    nn.ReflectionPad2d(rate),
                    nn.Conv2d(dim, dim // 4, 3, padding=0, dilation=rate),
                    nn.ReLU(True),
                ),
            )
        self.fuse = nn.Sequential(
            nn.ReflectionPad2d(1),
            nn.Conv2d(dim, dim, 3, padding=0, dilation=1),
        )
        self.gate = nn.Sequential(
            nn.ReflectionPad2d(1),
            nn.Conv2d(dim, dim, 3, padding=0, dilation=1),
        )

    def forward(self, x):
        out = [getattr(self, f"block{str(i).zfill(2)}")(x) for i in range(len(self.rates))]
        out = torch.cat(out, 1)
        out = self.fuse(out)
        mask = _my_layer_norm(self.gate(x))
        mask = torch.sigmoid(mask)
        return x * (1 - mask) + out * mask


# ---------------------------------------------------------------------------
# Generator.
# ---------------------------------------------------------------------------


class AOTGenerator(nn.Module):
    def __init__(self, in_ch: int = 4, out_ch: int = 3, ch: int = 32):
        super().__init__()
        self.head = nn.Sequential(
            _GatedWSConvPadded(in_ch, ch, 3, stride=1),
            _LambdaLayer(_relu_nf),
            _GatedWSConvPadded(ch, ch * 2, 4, stride=2),
            _LambdaLayer(_relu_nf),
            _GatedWSConvPadded(ch * 2, ch * 4, 4, stride=2),
        )
        self.body_conv = nn.Sequential(*[_AOTBlock(ch * 4) for _ in range(10)])
        self.tail = nn.Sequential(
            _GatedWSConvPadded(ch * 4, ch * 4, 3, 1),
            _LambdaLayer(_relu_nf),
            _GatedWSConvPadded(ch * 4, ch * 4, 3, 1),
            _LambdaLayer(_relu_nf),
            _GatedWSTransposeConvPadded(ch * 4, ch * 2, 4, 2),
            _LambdaLayer(_relu_nf),
            _GatedWSTransposeConvPadded(ch * 2, ch, 4, 2),
            _LambdaLayer(_relu_nf),
            _GatedWSConvPadded(ch, out_ch, 3, stride=1),
        )

    def forward(self, img: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
        x = torch.cat([mask, img], dim=1)
        x = self.head(x)
        x = self.body_conv(x)
        x = self.tail(x)
        if self.training:
            return x
        return torch.clip(x, -1, 1)
```

- [ ] **Step 4: Run the architecture test**

```bash
cd neko-server && pytest tests/test_providers/test_aot.py -v
```

Expected: `test_aot_generator_forward_shape` passes.

- [ ] **Step 5: Commit**

```bash
git add neko/providers/inpainting/aot.py tests/test_providers/test_aot.py
git commit -m "feat(inpaint): AOTGenerator architecture ported from manga-image-translator"
```

---

## Task 8: AOTProvider

Provider class that wraps `AOTGenerator` with load/inpaint semantics. Tests run against a mocked model so they don't hit real weights or GPU.

**Files:**
- Modify: `neko-server/neko/providers/inpainting/aot.py` (add provider class)
- Modify: `neko-server/tests/test_providers/test_aot.py` (add provider tests)

- [ ] **Step 1: Append the failing provider tests**

Append to `neko-server/tests/test_providers/test_aot.py`:

```python
import io
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
from PIL import Image

from neko.core.models import TextRegion, RegionType, BlockType


def _make_image_bytes(w: int, h: int, color=(200, 200, 200)) -> bytes:
    img = Image.new("RGB", (w, h), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _region(x0, y0, x1, y1):
    return TextRegion(
        bounding_box=(float(x0), float(y0), float(x1), float(y1)),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )


class TestAOTProviderMetadata:
    def test_name_and_stage(self):
        from neko.providers.inpainting.aot import AOTProvider
        assert AOTProvider.name == "aot"
        assert AOTProvider.stage == PipelineStage.INPAINT
        assert AOTProvider.resource_type == ResourceType.GPU
        assert AOTProvider.HF_REPO == "mayocream/aot-inpainting"
        assert AOTProvider.HF_FILE == "model.safetensors"
        assert AOTProvider.MAX_SIDE == 1024
        assert AOTProvider.PAD_MOD == 8

    def test_not_loaded_initially(self):
        from neko.providers.inpainting.aot import AOTProvider
        p = AOTProvider(downloads=None)
        assert not p.is_loaded


class TestAOTProviderInpaint:
    @pytest.mark.asyncio
    async def test_empty_regions_returns_original(self):
        from neko.providers.inpainting.aot import AOTProvider
        p = AOTProvider(downloads=None)
        img_bytes = _make_image_bytes(32, 32, color=(123, 45, 67))
        out_bytes = await p.inpaint(img_bytes, regions=[])
        out_img = np.array(Image.open(io.BytesIO(out_bytes)))
        in_img = np.array(Image.open(io.BytesIO(img_bytes)))
        assert np.array_equal(in_img, out_img)

    @pytest.mark.asyncio
    async def test_mask_only_touches_masked_pixels(self):
        from neko.providers.inpainting.aot import AOTProvider
        p = AOTProvider(downloads=None)
        # Fake the loaded model: returns +1 in [-1, 1] → 255 (white) after denorm.

        def fake_forward(img_t, mask_t):
            return torch.ones_like(img_t)

        fake_model = MagicMock(side_effect=fake_forward)
        p._model = fake_model

        img_bytes = _make_image_bytes(64, 64, color=(50, 50, 50))
        region = _region(20, 20, 40, 40)
        out_bytes = await p.inpaint(img_bytes, regions=[region])

        out = np.array(Image.open(io.BytesIO(out_bytes)))
        # Inside mask → roughly white (255)
        inside = out[25:35, 25:35]
        assert inside.mean() > 240
        # Outside mask → original gray (50)
        outside = out[0:10, 0:10]
        assert abs(outside.mean() - 50) < 5

    @pytest.mark.asyncio
    async def test_downscale_when_above_max_side(self):
        from neko.providers.inpainting.aot import AOTProvider
        p = AOTProvider(downloads=None)

        captured_shape = {}

        def fake_forward(img_t, mask_t):
            captured_shape["hw"] = tuple(img_t.shape[-2:])
            return torch.zeros_like(img_t)

        fake_model = MagicMock(side_effect=fake_forward)
        p._model = fake_model

        img_bytes = _make_image_bytes(2048, 1024, color=(100, 100, 100))
        region = _region(100, 100, 200, 200)
        out_bytes = await p.inpaint(img_bytes, regions=[region])

        # Model saw input downscaled to max side <= 1024 (then padded to /8)
        assert captured_shape["hw"][0] <= 1024 + 8
        assert captured_shape["hw"][1] <= 1024 + 8
        # Output is back to original 2048x1024
        out = np.array(Image.open(io.BytesIO(out_bytes)))
        assert out.shape[:2] == (1024, 2048)
```

- [ ] **Step 2: Run the tests to verify they fail**

```bash
cd neko-server && pytest tests/test_providers/test_aot.py -v
```

Expected: `AttributeError: module ... has no attribute 'AOTProvider'`.

- [ ] **Step 3: Append the provider class to `aot.py`**

Append to `neko-server/neko/providers/inpainting/aot.py`:

```python
# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------

import io
from typing import Any

import cv2
from PIL import Image
from safetensors.torch import load_file

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion
from neko.providers.base import InpainterProvider
from neko.runtime.download_manager import DownloadManager


class AOTProvider(InpainterProvider):
    name = "aot"
    stage = PipelineStage.INPAINT
    resource_type = ResourceType.GPU

    HF_REPO = "mayocream/aot-inpainting"
    HF_FILE = "model.safetensors"
    MAX_SIDE = 1024
    PAD_MOD = 8

    def __init__(self, downloads: DownloadManager | None, device: torch.device | None = None) -> None:
        self._downloads = downloads
        self._device = device or torch.device("cpu")
        self._model: AOTGenerator | None = None

    async def load(self, progress_callback=None) -> None:
        path = await self._downloads.ensure(self.HF_REPO, self.HF_FILE)
        self._model = AOTGenerator()
        weights = load_file(str(path))
        self._model.load_state_dict(weights, strict=False)
        self._model.to(self._device).eval()

    async def unload(self) -> None:
        self._model = None

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    async def inpaint(
        self,
        image: bytes,
        regions: list[TextRegion],
        mask_data: Any = None,
    ) -> bytes:
        pil_img = Image.open(io.BytesIO(image)).convert("RGB")
        img_np = np.array(pil_img)
        h, w = img_np.shape[:2]

        mask_np = np.zeros((h, w), dtype=np.uint8)
        for region in regions:
            x0, y0, x1, y1 = (int(v) for v in region.bounding_box)
            x0 = max(0, x0); y0 = max(0, y0); x1 = min(w, x1); y1 = min(h, y1)
            mask_np[y0:y1, x0:x1] = 255

        if mask_np.max() == 0:
            buf = io.BytesIO()
            pil_img.save(buf, format="PNG")
            return buf.getvalue()

        # 1. Downscale to MAX_SIDE if needed.
        scale = min(1.0, self.MAX_SIDE / max(h, w))
        if scale < 1.0:
            new_w = max(1, int(round(w * scale)))
            new_h = max(1, int(round(h * scale)))
            img_resized = cv2.resize(img_np, (new_w, new_h), interpolation=cv2.INTER_AREA)
            mask_resized = cv2.resize(mask_np, (new_w, new_h), interpolation=cv2.INTER_NEAREST)
        else:
            img_resized = img_np
            mask_resized = mask_np
        h2, w2 = img_resized.shape[:2]

        # 2. Pad bottom/right to multiple of PAD_MOD.
        pad_h = (self.PAD_MOD - (h2 % self.PAD_MOD)) % self.PAD_MOD
        pad_w = (self.PAD_MOD - (w2 % self.PAD_MOD)) % self.PAD_MOD
        if pad_h or pad_w:
            img_padded = cv2.copyMakeBorder(img_resized, 0, pad_h, 0, pad_w, cv2.BORDER_REFLECT)
            mask_padded = cv2.copyMakeBorder(mask_resized, 0, pad_h, 0, pad_w, cv2.BORDER_CONSTANT, value=0)
        else:
            img_padded = img_resized
            mask_padded = mask_resized

        # 3. To tensors. Input image normalized to [-1, 1].
        img_t = torch.from_numpy(img_padded).permute(2, 0, 1).unsqueeze(0).float()
        img_t = img_t / 127.5 - 1.0
        mask_t = torch.from_numpy(mask_padded).unsqueeze(0).unsqueeze(0).float() / 255.0
        mask_t = (mask_t >= 0.5).float()
        img_t = img_t.to(self._device)
        mask_t = mask_t.to(self._device)

        # 4. Mask out text region in input.
        img_masked = img_t * (1 - mask_t)

        # 5. Forward.
        with torch.no_grad():
            pred = self._model(img_masked, mask_t)

        # 6. Denormalize output and unpad.
        pred = pred.to(torch.float32)
        out_np = ((pred.squeeze(0).permute(1, 2, 0).cpu().numpy() + 1.0) * 127.5)
        out_np = np.clip(out_np, 0, 255).astype(np.uint8)
        out_np = out_np[:h2, :w2]

        # 7. Upscale back to original size if we downscaled.
        if scale < 1.0:
            out_np = cv2.resize(out_np, (w, h), interpolation=cv2.INTER_LINEAR)

        # 8. Composite predicted pixels back over the original using the original mask.
        mask_3 = (mask_np > 0)[..., None]
        composite = np.where(mask_3, out_np, img_np)

        result_img = Image.fromarray(composite)
        buf = io.BytesIO()
        result_img.save(buf, format="PNG")
        return buf.getvalue()
```

- [ ] **Step 4: Run the tests to verify they pass**

```bash
cd neko-server && pytest tests/test_providers/test_aot.py -v
```

Expected: all 5 AOT tests pass.

- [ ] **Step 5: Commit**

```bash
git add neko/providers/inpainting/aot.py tests/test_providers/test_aot.py
git commit -m "feat(inpaint): AOTProvider with downscale-and-composite inference"
```

---

## Task 9: Wire AOT into main.py and flip default

Register AOT, add it to the model registry for download support, and make it the default inpainter for fresh installs.

**Files:**
- Modify: `neko-server/neko/runtime/config.py`
- Modify: `neko-server/neko/main.py`

- [ ] **Step 1: Flip the default in `_DEFAULT_PROVIDERS`**

In `neko-server/neko/runtime/config.py`, change:

```python
_DEFAULT_PROVIDERS: dict[PipelineStage, str] = {
    PipelineStage.DETECT: "rtdetr-comic",
    PipelineStage.OCR: "paddleocr-vl",
    PipelineStage.TRANSLATE: "deepl",
    PipelineStage.INPAINT: "lama",
    PipelineStage.RENDER: "neko-renderer",
}
```

to:

```python
_DEFAULT_PROVIDERS: dict[PipelineStage, str] = {
    PipelineStage.DETECT: "rtdetr-comic",
    PipelineStage.OCR: "paddleocr-vl",
    PipelineStage.TRANSLATE: "deepl",
    PipelineStage.INPAINT: "aot",
    PipelineStage.RENDER: "neko-renderer",
}
```

- [ ] **Step 2: Import AOTProvider in main.py**

In `neko-server/neko/main.py`, in the lifespan's provider import block, add:

```python
        from neko.providers.inpainting.aot import AOTProvider
```

Keep the existing `from neko.providers.inpainting.lama import LaMaProvider` line.

- [ ] **Step 3: Register AOT in the model registry**

In the same lifespan, after the LaMa `model_registry.add(...)` call (the one with `repo_id=LaMaProvider.HF_REPO`), add:

```python
        model_registry.add(
            repo_id=AOTProvider.HF_REPO,
            filename=AOTProvider.HF_FILE,
            stage="inpaint",
            builtin=True,
        )
```

- [ ] **Step 4: Register the provider**

In the same lifespan, after the `LaMaProvider(downloads=download_manager)` line, add:

```python
        registry.register(AOTProvider(downloads=download_manager))
```

- [ ] **Step 5: Run the integration tests**

```bash
cd neko-server && pytest tests/test_integration.py -v
```

Expected: all 7 tests pass — mock providers still active for integration; AOT wiring is dormant.

- [ ] **Step 6: Run the full suite**

```bash
cd neko-server && pytest -v
```

Expected: green.

- [ ] **Step 7: Commit**

```bash
git add neko/main.py neko/runtime/config.py
git commit -m "main: register AOTProvider, add to model registry, flip default inpainter"
```

---

## Task 10: Vendor Bangers font and configure package data

Download the OFL Bangers TTF, place it under `neko/assets/fonts/`, and configure setuptools to include it in the wheel.

**Files:**
- Create: `neko-server/neko/assets/__init__.py` (empty)
- Create: `neko-server/neko/assets/fonts/__init__.py` (empty)
- Create: `neko-server/neko/assets/fonts/Bangers-Regular.ttf`
- Create: `neko-server/neko/assets/fonts/OFL.txt` (license)
- Modify: `neko-server/pyproject.toml`

- [ ] **Step 1: Create the assets package skeleton**

```bash
mkdir -p neko-server/neko/assets/fonts
touch neko-server/neko/assets/__init__.py
touch neko-server/neko/assets/fonts/__init__.py
```

- [ ] **Step 2: Download Bangers**

```bash
curl -fL -o neko-server/neko/assets/fonts/Bangers-Regular.ttf \
  https://github.com/google/fonts/raw/main/ofl/bangers/Bangers-Regular.ttf
curl -fL -o neko-server/neko/assets/fonts/OFL.txt \
  https://raw.githubusercontent.com/google/fonts/main/ofl/bangers/OFL.txt
```

Expected: ~78KB TTF and a license text file.

- [ ] **Step 3: Verify the file with PIL**

```bash
cd neko-server && python -c "from PIL import ImageFont; f=ImageFont.truetype('neko/assets/fonts/Bangers-Regular.ttf', 24); print('font loaded:', f.getname())"
```

Expected: `font loaded: ('Bangers', 'Regular')` or similar.

- [ ] **Step 4: Configure setuptools to include font files in the wheel**

In `neko-server/pyproject.toml`, after the `[project.optional-dependencies]` block, add:

```toml
[tool.setuptools.packages.find]
include = ["neko*"]

[tool.setuptools.package-data]
neko = ["assets/fonts/*.ttf", "assets/fonts/*.txt"]
```

If a `[tool.setuptools]` block already exists, merge into it rather than duplicating. (Inspect the file first; current `pyproject.toml` has none.)

- [ ] **Step 5: Verify package data is picked up**

```bash
cd neko-server && pip install -e ".[dev]" 2>&1 | tail -5
cd neko-server && python -c "from importlib.resources import files; p = files('neko') / 'assets' / 'fonts' / 'Bangers-Regular.ttf'; print(p, p.is_file())"
```

Expected: prints the path and `True`.

- [ ] **Step 6: Commit**

```bash
git add neko/assets pyproject.toml
git commit -m "assets: vendor Bangers (OFL) and configure package-data"
```

---

## Task 11: Pure layout module (`_layout.py`)

Word-wrap + binary-search font size, with no PIL coupling beyond the `ImageFont`-shaped duck type passed in. This is the most-tested piece.

**Files:**
- Create: `neko-server/neko/providers/rendering/_layout.py`
- Create: `neko-server/tests/test_providers/test_render_layout.py`

- [ ] **Step 1: Write the failing tests**

Create `neko-server/tests/test_providers/test_render_layout.py`:

```python
from __future__ import annotations

from pathlib import Path

import pytest
from PIL import ImageFont

from neko.providers.rendering._layout import word_wrap, fit_text_to_box, FitResult


FONT_PATH = Path(__file__).resolve().parents[2] / "neko" / "assets" / "fonts" / "Bangers-Regular.ttf"


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_PATH), size)


def _text_width(text: str, font: ImageFont.FreeTypeFont) -> float:
    # Pillow text width helper.
    left, _, right, _ = font.getbbox(text)
    return right - left


class TestWordWrap:
    def test_single_short_line(self):
        font = _font(24)
        lines = word_wrap("hello world", font, max_w=10_000)
        assert lines == ["hello world"]

    def test_wraps_when_too_wide(self):
        font = _font(24)
        # very narrow box — every word ends up on its own line
        lines = word_wrap("alpha beta gamma", font, max_w=10)
        assert lines == ["alpha", "beta", "gamma"]

    def test_single_long_word_overflows(self):
        font = _font(24)
        lines = word_wrap("superlongword", font, max_w=5)
        # Single word too wide → kept on one line (overflow allowed)
        assert lines == ["superlongword"]

    def test_packs_words_per_line(self):
        font = _font(24)
        text = "a b c d e f"
        # Width just big enough for two single-letter words separated by space
        w = _text_width("a b", font) + 1
        lines = word_wrap(text, font, max_w=w)
        # Each line is 2 words at most
        assert all(len(line.split()) <= 2 for line in lines)


class TestFitTextToBox:
    def test_returns_fit_result(self):
        result = fit_text_to_box(
            "hello", bbox=(0.0, 0.0, 200.0, 100.0), hints=None, font_path=FONT_PATH,
        )
        assert isinstance(result, FitResult)
        assert result.font_size >= 8
        assert len(result.lines) >= 1

    def test_binary_search_picks_large_size_for_short_text_big_box(self):
        small = fit_text_to_box(
            "hi", bbox=(0.0, 0.0, 50.0, 50.0), hints=None, font_path=FONT_PATH,
        )
        big = fit_text_to_box(
            "hi", bbox=(0.0, 0.0, 500.0, 500.0), hints=None, font_path=FONT_PATH,
        )
        assert big.font_size > small.font_size

    def test_clamps_to_min_size_without_infinite_loop(self):
        # Tiny box, long text — must return without hanging.
        result = fit_text_to_box(
            "this is way too much text for the available space",
            bbox=(0.0, 0.0, 20.0, 20.0),
            hints=None,
            font_path=FONT_PATH,
        )
        assert result.font_size == 8  # MIN_FONT_SIZE

    def test_respects_padding(self):
        result = fit_text_to_box(
            "fit me", bbox=(0.0, 0.0, 200.0, 200.0), hints=None, font_path=FONT_PATH,
        )
        # Lines were measured against inner_w = box_w - 2*pad, so each line
        # width must be <= 200 - 2*max(2, 200*0.05) = 200 - 20 = 180.
        font = _font(result.font_size)
        for line in result.lines:
            assert _text_width(line, font) <= 180 + 1  # 1px tolerance
```

- [ ] **Step 2: Run the tests to verify they fail**

```bash
cd neko-server && pytest tests/test_providers/test_render_layout.py -v
```

Expected: collection error — `_layout` module missing.

- [ ] **Step 3: Create the layout module**

Create `neko-server/neko/providers/rendering/_layout.py`:

```python
"""Bubble-fit text layout: word wrap + binary-search font sizing.

Pure-ish module — depends only on PIL.ImageFont for text measurement. No
drawing primitives, no provider state. Testable in isolation.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import ImageFont

from neko.core.models import FontHints


PADDING_RATIO = 0.05
MIN_FONT_SIZE = 8


@dataclass(frozen=True)
class FitResult:
    font_size: int
    lines: list[str]
    line_height: float
    ascent: int


def _text_width(text: str, font: ImageFont.FreeTypeFont) -> float:
    left, _, right, _ = font.getbbox(text)
    return right - left


def word_wrap(text: str, font: ImageFont.FreeTypeFont, max_w: float) -> list[str]:
    """Greedy word-fit wrap. Single words wider than max_w are kept on their own line."""
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        trial = current + " " + word
        if _text_width(trial, font) <= max_w:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def fit_text_to_box(
    text: str,
    bbox: tuple[float, float, float, float],
    hints: FontHints | None,
    font_path: Path,
) -> FitResult:
    """Binary-search the largest font size whose wrapped lines fit inside bbox."""
    x0, y0, x1, y1 = bbox
    box_w = max(1.0, x1 - x0)
    box_h = max(1.0, y1 - y0)

    pad = max(2.0, min(box_w, box_h) * PADDING_RATIO)
    inner_w = max(1.0, box_w - 2 * pad)
    inner_h = max(1.0, box_h - 2 * pad)

    line_spacing = hints.line_spacing if hints else 1.1

    start_size = int(hints.font_size) if (hints and hints.font_size > 0) else int(box_h * 0.35)
    start_size = max(MIN_FONT_SIZE, min(start_size, int(inner_h)))
    if start_size < MIN_FONT_SIZE:
        start_size = MIN_FONT_SIZE

    lo, hi = MIN_FONT_SIZE, max(MIN_FONT_SIZE, start_size)
    best = MIN_FONT_SIZE
    best_lines: list[str] = []
    best_metrics: tuple[int, int] = (0, 0)

    while lo <= hi:
        size = (lo + hi) // 2
        font = ImageFont.truetype(str(font_path), size)
        lines = word_wrap(text, font, inner_w)
        ascent, descent = font.getmetrics()
        line_h = (ascent + descent) * line_spacing
        total_h = len(lines) * line_h
        max_line_w = max((_text_width(line, font) for line in lines), default=0)

        if max_line_w <= inner_w and total_h <= inner_h:
            best = size
            best_lines = lines
            best_metrics = (ascent, descent)
            lo = size + 1
        else:
            hi = size - 1

    if not best_lines:
        # Even MIN_FONT_SIZE didn't fit: render anyway at MIN_FONT_SIZE.
        font = ImageFont.truetype(str(font_path), MIN_FONT_SIZE)
        best_lines = word_wrap(text, font, inner_w)
        best_metrics = font.getmetrics()

    ascent, descent = best_metrics
    line_h = (ascent + descent) * line_spacing
    return FitResult(font_size=best, lines=best_lines, line_height=line_h, ascent=ascent)
```

- [ ] **Step 4: Run the tests to verify they pass**

```bash
cd neko-server && pytest tests/test_providers/test_render_layout.py -v
```

Expected: all 7 tests pass.

- [ ] **Step 5: Commit**

```bash
git add neko/providers/rendering/_layout.py tests/test_providers/test_render_layout.py
git commit -m "feat(render): layout module with word-wrap and binary-search bubble fit"
```

---

## Task 12: NekoRenderer

Wire `_layout` to PIL drawing. Provider replaces the existing stub and uses the bundled font when `font_path` is unset.

**Files:**
- Modify: `neko-server/neko/providers/rendering/neko_renderer.py`
- Create: `neko-server/tests/test_providers/test_neko_renderer.py`

- [ ] **Step 1: Write the failing tests**

Create `neko-server/tests/test_providers/test_neko_renderer.py`:

```python
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import (
    BlockType, FontHints, RecognizedText, RegionType,
    TextRegion, TranslatedText,
)
from neko.providers.rendering.neko_renderer import NekoRenderer


def _make_image_bytes(w: int, h: int, color=(255, 255, 255)) -> bytes:
    img = Image.new("RGB", (w, h), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _translation(text: str, bbox=(50.0, 50.0, 350.0, 150.0), hints=None) -> TranslatedText:
    region = TextRegion(
        bounding_box=bbox,
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
        font_hints=hints,
    )
    rt = RecognizedText(region=region, text="日本語", confidence=1.0)
    return TranslatedText(original=rt, translated_text=text)


class TestNekoRendererMetadata:
    def test_class_metadata(self):
        assert NekoRenderer.name == "neko-renderer"
        assert NekoRenderer.stage == PipelineStage.RENDER
        assert NekoRenderer.resource_type == ResourceType.CPU


class TestNekoRendererLoad:
    @pytest.mark.asyncio
    async def test_load_uses_bundled_font_when_no_override(self):
        r = NekoRenderer(font_path=None)
        await r.load()
        assert r.is_loaded
        assert "assets/fonts/Bangers-Regular.ttf" in r._resolved_font_path.as_posix()

    @pytest.mark.asyncio
    async def test_load_uses_override_font_path(self, tmp_path):
        # Copy bundled font to a temp path to use as a stand-in override.
        from importlib.resources import files
        src = files("neko") / "assets" / "fonts" / "Bangers-Regular.ttf"
        dest = tmp_path / "custom.ttf"
        dest.write_bytes(src.read_bytes())

        r = NekoRenderer(font_path=str(dest))
        await r.load()
        assert r._resolved_font_path == dest


class TestNekoRendererRender:
    @pytest.mark.asyncio
    async def test_empty_translations_returns_unchanged_image(self):
        r = NekoRenderer(font_path=None)
        await r.load()
        img_bytes = _make_image_bytes(200, 100, color=(128, 64, 200))
        out_bytes = await r.render(img_bytes, translations=[])
        before = np.array(Image.open(io.BytesIO(img_bytes)))
        after = np.array(Image.open(io.BytesIO(out_bytes)))
        assert np.array_equal(before, after)

    @pytest.mark.asyncio
    async def test_skips_empty_translation_text(self):
        r = NekoRenderer(font_path=None)
        await r.load()
        img_bytes = _make_image_bytes(400, 200, color=(255, 255, 255))
        out_bytes = await r.render(img_bytes, translations=[_translation("   ")])
        before = np.array(Image.open(io.BytesIO(img_bytes)))
        after = np.array(Image.open(io.BytesIO(out_bytes)))
        # Whitespace-only translation should leave the image untouched.
        assert np.array_equal(before, after)

    @pytest.mark.asyncio
    async def test_draws_dark_text_near_bbox_center(self):
        r = NekoRenderer(font_path=None)
        await r.load()
        img_bytes = _make_image_bytes(400, 200, color=(255, 255, 255))
        hints = FontHints(
            text_color=(0, 0, 0),
            stroke_color=(255, 255, 255),
            stroke_width=0.0,
            font_size=0.0,
            line_spacing=1.0,
            direction="horizontal",
            angle=0.0,
        )
        bbox = (50.0, 50.0, 350.0, 150.0)
        out_bytes = await r.render(img_bytes, translations=[_translation("HI", bbox=bbox, hints=hints)])
        after = np.array(Image.open(io.BytesIO(out_bytes)))

        # Compute centroid of dark pixels (the rendered text).
        gray = after.mean(axis=2)
        dark = gray < 100
        assert dark.any(), "no text drawn"
        ys, xs = np.where(dark)
        cx, cy = xs.mean(), ys.mean()
        # bbox center is (200, 100); allow generous tolerance
        assert abs(cx - 200) < 25, f"centroid x={cx} off from 200"
        assert abs(cy - 100) < 25, f"centroid y={cy} off from 100"
```

- [ ] **Step 2: Run the tests to verify they fail**

```bash
cd neko-server && pytest tests/test_providers/test_neko_renderer.py -v
```

Expected: most tests fail — current stub raises `NotImplementedError`.

- [ ] **Step 3: Replace neko_renderer.py with the real implementation**

Overwrite `neko-server/neko/providers/rendering/neko_renderer.py`:

```python
from __future__ import annotations

import io
from importlib.resources import files
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TranslatedText
from neko.providers.base import RendererProvider
from neko.providers.rendering._layout import fit_text_to_box


class NekoRenderer(RendererProvider):
    name = "neko-renderer"
    stage = PipelineStage.RENDER
    resource_type = ResourceType.CPU

    DEFAULT_STROKE_WIDTH = 2

    def __init__(self, font_path: str | None = None) -> None:
        self._font_path = font_path
        self._resolved_font_path: Path | None = None
        self._loaded = False

    async def load(self, progress_callback=None) -> None:
        if self._font_path:
            path = Path(self._font_path).expanduser()
        else:
            ref = files("neko") / "assets" / "fonts" / "Bangers-Regular.ttf"
            path = Path(str(ref))
        if not path.is_file():
            raise RuntimeError(f"Font file not found: {path}")
        # Verify PIL can parse it.
        ImageFont.truetype(str(path), 24)
        self._resolved_font_path = path
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    async def render(self, image: bytes, translations: list[TranslatedText]) -> bytes:
        img = Image.open(io.BytesIO(image)).convert("RGB")
        draw = ImageDraw.Draw(img)

        for t in translations:
            text = (t.translated_text or "").strip()
            if not text:
                continue
            region = t.original.region
            hints = region.font_hints
            bbox = region.bounding_box

            fit = fit_text_to_box(text, bbox, hints, self._resolved_font_path)
            font = ImageFont.truetype(str(self._resolved_font_path), fit.font_size)

            x0, y0, x1, y1 = bbox
            cx = (x0 + x1) / 2
            cy = (y0 + y1) / 2

            total_h = len(fit.lines) * fit.line_height
            y = cy - total_h / 2 + fit.ascent

            text_color = tuple(hints.text_color) if hints else (0, 0, 0)
            if hints and hints.stroke_width > 0:
                stroke_width = int(hints.stroke_width)
            else:
                stroke_width = self.DEFAULT_STROKE_WIDTH
            stroke_fill = tuple(hints.stroke_color) if hints else (255, 255, 255)

            for line in fit.lines:
                left, _, right, _ = font.getbbox(line)
                line_w = right - left
                x = cx - line_w / 2
                draw.text(
                    (x, y),
                    line,
                    font=font,
                    fill=text_color,
                    stroke_width=stroke_width,
                    stroke_fill=stroke_fill,
                )
                y += fit.line_height

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
```

- [ ] **Step 4: Run the renderer tests**

```bash
cd neko-server && pytest tests/test_providers/test_neko_renderer.py -v
```

Expected: all 5 renderer tests pass.

- [ ] **Step 5: Commit**

```bash
git add neko/providers/rendering/neko_renderer.py tests/test_providers/test_neko_renderer.py
git commit -m "feat(render): NekoRenderer with bubble fit and stroked Pillow drawing"
```

---

## Task 13: Wire NekoRenderer constructor in main.py

Pass `font_path` from `ServerConfig` into the renderer.

**Files:**
- Modify: `neko-server/neko/main.py`

- [ ] **Step 1: Update the NekoRenderer registration**

In `neko-server/neko/main.py`, change the existing line:

```python
        registry.register(NekoRenderer())
```

to:

```python
        registry.register(NekoRenderer(font_path=config.font_path))
```

- [ ] **Step 2: Run the full test suite**

```bash
cd neko-server && pytest -v
```

Expected: green across the board.

- [ ] **Step 3: Commit**

```bash
git add neko/main.py
git commit -m "main: pass font_path config into NekoRenderer"
```

---

## Task 14: End-to-end integration test with real providers (mocked internals)

Add one test to `tests/test_integration.py` that proves the scheduler chains AOT + DeepL + NekoRenderer correctly. Heavy internals (model forward, HTTP calls) are mocked so the test stays fast.

**Files:**
- Modify: `neko-server/tests/test_integration.py`

- [ ] **Step 1: Add the new test fixture & test**

Append to `neko-server/tests/test_integration.py`:

```python
# ---------------------------------------------------------------------------
# Test 8: Real provider integration — AOT + DeepL + NekoRenderer with mocked
# internals. Verifies the new wiring (constructor signatures, scheduler dispatch,
# artifact persistence) end-to-end.
# ---------------------------------------------------------------------------

import io
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import numpy as np
import torch
from PIL import Image

from neko.core.models import TextRegion, RegionType, BlockType, DetectionResult
from neko.providers.inpainting.aot import AOTProvider
from neko.providers.translation.deepl import DeepLTranslator
from neko.providers.rendering.neko_renderer import NekoRenderer
from tests.conftest import MockDetector, MockOCR


async def _build_real_provider_app(tmp_path, sample_image_bytes):
    event_bus = EventBus()
    registry = ProviderRegistry(event_bus)
    sessions = SessionManager(tmp_path)

    # Real DETECT + OCR mocks (canned outputs).
    detector = MockDetector()
    ocr = MockOCR()

    # Real DeepL — internals (httpx POST) mocked.
    deepl = DeepLTranslator(api_key="abc:fx")

    # Real AOT — model forward mocked.
    aot = AOTProvider(downloads=None)
    aot._model = MagicMock()
    aot._model.side_effect = lambda img, mask: torch.zeros_like(img)  # neutral output

    # Real NekoRenderer — actually draws (fast on the 1x1 sample).
    renderer = NekoRenderer(font_path=None)

    for p, stage_name in (
        (detector, "mock-detector"),
        (ocr, "mock-ocr"),
        (deepl, "deepl"),
        (aot, "aot"),
        (renderer, "neko-renderer"),
    ):
        registry.register(p)
        await registry.set_active(p.stage, stage_name)
    detector._loaded = True
    ocr._loaded = True
    await deepl.load()
    # aot._model already set; mark loaded by NOT calling load() (load downloads weights)
    await renderer.load()

    scheduler = PipelineScheduler(registry, sessions)

    app = FastAPI(title="NEKO Real-Provider Integration Test")
    app.include_router(pages_router)
    app.include_router(pipeline_router)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

    app.state.event_bus = event_bus
    app.state.registry = registry
    app.state.sessions = sessions
    app.state.scheduler = scheduler
    app.state.config = type("C", (), {"host": "0.0.0.0", "port": 8080})()
    return app


async def test_run_all_with_real_providers_completes(tmp_path, sample_image_bytes):
    """run-all reaches RENDER when wired with real AOT/DeepL/NekoRenderer (internals mocked)."""

    async def fake_post(self, url, *args, **kwargs):
        sent = kwargs["json"]["text"]
        resp = MagicMock(spec=httpx.Response)
        resp.status_code = 200
        resp.json = MagicMock(return_value={"translations": [{"text": f"EN:{t}"} for t in sent]})
        return resp

    app = await _build_real_provider_app(tmp_path, sample_image_bytes)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Upload
        resp = await client.post(
            "/pages",
            files={"file": ("p.png", sample_image_bytes, "image/png")},
        )
        assert resp.status_code == 201
        page_id = resp.json()["page_id"]

        with patch.object(httpx.AsyncClient, "post", fake_post):
            resp = await client.post(f"/pages/{page_id}/run-all")

        assert resp.status_code == 200
        stages = set(resp.json()["completed_stages"])
        assert stages == {"detect", "ocr", "translate", "inpaint", "render"}

        # Render artifact is non-empty PNG bytes
        resp = await client.get(f"/pages/{page_id}/artifacts/render")
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/png"
        assert len(resp.content) > 0
```

- [ ] **Step 2: Run just the new test**

```bash
cd neko-server && pytest tests/test_integration.py::test_run_all_with_real_providers_completes -v
```

Expected: passes. If a fixture import fails, the most likely culprit is the `MockDetector`/`MockOCR` import path; adjust the import to `from neko.tests.conftest import ...` or move the helper inline.

- [ ] **Step 3: Run the full suite**

```bash
cd neko-server && pytest -v
```

Expected: green.

- [ ] **Step 4: Commit**

```bash
git add tests/test_integration.py
git commit -m "test: end-to-end run-all with real AOT/DeepL/NekoRenderer (mocked internals)"
```

---

## Final verification

- [ ] **Step 1: Full test suite + lint**

```bash
cd neko-server && pytest -v 2>&1 | tail -20
```

Expected: all tests pass. Note the count vs the count before this work to confirm no regressions.

- [ ] **Step 2: Quick manual smoke test**

```bash
cd neko-server && uvicorn neko.main:create_app --factory --port 8080 &
sleep 3
curl -s http://localhost:8080/config/providers | python -m json.tool | head -40
kill %1
```

Expected: provider list now includes `aot`, `lama`, `deepl`, `google-translate`, `neko-renderer`.

- [ ] **Step 3 (optional): Run a real pipeline end-to-end**

Set `DEEPL_API_KEY` in `.env`, upload a manga page through the SwiftUI client, hit Run-All. Verify the rendered output PNG has English text in bubbles.

---

## Notes & gotchas

- **AOT weights' channel order:** the spec assumes `[mask, RGB]` cat order per the model card. If the safetensors file fails to load with `strict=False` (lots of `missing_keys`), inspect `state_dict` keys via `python -c "from safetensors.torch import load_file; print(list(load_file('model.safetensors').keys())[:20])"` and compare against `AOTGenerator().state_dict().keys()`. Most likely fix is one rename map applied before `load_state_dict`.
- **PaddleOCR-VL output text:** the existing `MockOCR` returns Japanese `こんにちは`. Real OCR output may differ in shape; both translators handle empty strings, so a real OCR returning empties on a 1×1 test image won't break anything.
- **GPU memory:** AOT is much smaller than LaMa; the existing GPU semaphore of 1 is still sufficient. No concurrency tuning needed.
- **No frontend changes:** the existing `runInpaint`/`runTranslation`/`runRender` client calls were already returning 501 when stages were stubs; they'll start succeeding once the server is updated. The only user-visible change is "stop getting 501" + AOT showing up as a model in Settings.
