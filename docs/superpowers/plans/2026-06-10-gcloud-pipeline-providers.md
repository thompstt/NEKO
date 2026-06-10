# Google Cloud (Vertex AI) Pipeline Providers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add four Vertex AI-backed providers (`gemini-detect`, `gemini-ocr`, `gemini-translate`, `imagen-inpaint`) to the NEKO pipeline, selectable per stage alongside the existing local providers.

**Architecture:** All four providers use the `google-genai` SDK with Application Default Credentials (`genai.Client(vertexai=True, project=..., location=...)`). A shared helper module (`neko/providers/gcloud.py`) owns client construction, ADC eligibility checks, retry, and mime sniffing. The only cross-cutting contract change is an optional `image` kwarg on `TranslatorProvider.translate()` so Gemini can translate with full-page context. Spec: `docs/superpowers/specs/2026-06-10-gcloud-pipeline-providers-design.md`.

**Tech Stack:** Python 3.11, FastAPI server in `neko-server/`, `google-genai` SDK, pytest (+`pytest-asyncio`, `asyncio_mode=auto`), Pillow/numpy/cv2 for image handling.

**Working directory:** All commands run from `neko-server/` inside the worktree. The venv is `.venv` — use `.venv/bin/python -m pytest`. Use `uv pip install` for dependency changes.

**Conventions used throughout:**
- Provider constructor signature for all four new providers: `__init__(self, project: str | None, location: str, model: str)`.
- Provider names: `gemini-detect`, `gemini-ocr`, `gemini-translate`, `imagen-inpaint`.
- All four are `ResourceType.NETWORK`, `role = "primary"` (default), `HF_REPOS = []` (default).
- Tests mock the genai client by assigning `provider._client = FakeClient(...)` directly (the `is_loaded` property is `self._client is not None`), never by real network calls.

---

### Task 1: Add the `google-genai` dependency

**Files:**
- Modify: `pyproject.toml` (dependencies list, after `"huggingface-hub>=0.20",`)

- [ ] **Step 1: Add the dependency**

In `pyproject.toml`, append to the `dependencies` list:

```toml
    # --- Google Cloud (Vertex AI) providers ---
    "google-genai>=1.0",
```

- [ ] **Step 2: Install and verify import**

Run: `uv pip install -e ".[dev]" && .venv/bin/python -c "from google import genai; from google.genai import types; print(genai.__name__, 'ok')"`
Expected: prints `google.genai ok` with no ImportError.

- [ ] **Step 3: Commit**

```bash
git add pyproject.toml
git commit -m "build(server): add google-genai dependency for Vertex AI providers"
```

---

### Task 2: `[gcloud]` config section in ServerConfig

**Files:**
- Modify: `neko/runtime/config.py` (fields ~line 65, `_load_toml` ~line 140, `save()` ~line 190)
- Test: `tests/test_runtime/test_config.py` (append)

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_runtime/test_config.py`:

```python
class TestGcloudConfig:
    def test_defaults_without_toml(self):
        config = ServerConfig()
        assert config.gcloud_project is None
        assert config.gcloud_location == "us-central1"
        assert config.gcloud_detect_model == "gemini-2.5-flash"
        assert config.gcloud_ocr_model == "gemini-2.5-flash"
        assert config.gcloud_translate_model == "gemini-2.5-pro"
        assert config.gcloud_inpaint_model == "imagen-3.0-capability-001"

    def test_loads_gcloud_section_from_toml(self, tmp_path):
        config_file = tmp_path / "neko-config.toml"
        config_file.write_text(
            '[gcloud]\n'
            'project = "my-proj"\n'
            'location = "europe-west4"\n'
            'translate_model = "gemini-2.5-flash"\n'
        )
        config = ServerConfig(config_path=config_file)
        assert config.gcloud_project == "my-proj"
        assert config.gcloud_location == "europe-west4"
        assert config.gcloud_translate_model == "gemini-2.5-flash"
        # Unspecified keys keep defaults
        assert config.gcloud_detect_model == "gemini-2.5-flash"
        assert config.gcloud_inpaint_model == "imagen-3.0-capability-001"

    def test_save_round_trips_gcloud_section(self, tmp_path):
        config_file = tmp_path / "neko-config.toml"
        config = ServerConfig(config_path=config_file)
        config.gcloud_project = "round-trip-proj"
        config.gcloud_location = "asia-northeast1"
        config.save()

        reloaded = ServerConfig(config_path=config_file)
        assert reloaded.gcloud_project == "round-trip-proj"
        assert reloaded.gcloud_location == "asia-northeast1"

    def test_save_omits_unset_project(self, tmp_path):
        config_file = tmp_path / "neko-config.toml"
        config = ServerConfig(config_path=config_file)
        assert config.gcloud_project is None
        config.save()  # must not crash on None (tomli_w rejects None values)
        reloaded = ServerConfig(config_path=config_file)
        assert reloaded.gcloud_project is None
```

(`ServerConfig` is already imported at the top of this test file.)

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_runtime/test_config.py -q -k Gcloud`
Expected: 4 failures with `AttributeError: 'ServerConfig' object has no attribute 'gcloud_project'` (or pydantic validation errors).

- [ ] **Step 3: Implement the config fields**

In `neko/runtime/config.py`, after the CTD preferences block (after the `mask_cleanup_region_types` field, ~line 65), add:

```python
    # --- Google Cloud / Vertex AI preferences (from [gcloud] in TOML) ---
    gcloud_project: str | None = None
    gcloud_location: str = "us-central1"
    gcloud_detect_model: str = "gemini-2.5-flash"
    gcloud_ocr_model: str = "gemini-2.5-flash"
    gcloud_translate_model: str = "gemini-2.5-pro"
    gcloud_inpaint_model: str = "imagen-3.0-capability-001"
```

In `_load_toml`, after the routing block (~line 140, before the "Active providers section" comment), add:

```python
        # Google Cloud / Vertex AI section
        gcloud = toml_data.get("gcloud", {})
        if isinstance(gcloud, dict):
            for toml_key, field in (
                ("project", "gcloud_project"),
                ("location", "gcloud_location"),
                ("detect_model", "gcloud_detect_model"),
                ("ocr_model", "gcloud_ocr_model"),
                ("translate_model", "gcloud_translate_model"),
                ("inpaint_model", "gcloud_inpaint_model"),
            ):
                if toml_key in gcloud and field not in data:
                    data[field] = gcloud[toml_key]
```

In `save()`, after the `"detect"` entry of the `data` dict (~line 190), add a `"gcloud"` entry. `tomli_w` rejects `None` values, so `project` is conditional:

```python
        gcloud_data: dict[str, Any] = {
            "location": self.gcloud_location,
            "detect_model": self.gcloud_detect_model,
            "ocr_model": self.gcloud_ocr_model,
            "translate_model": self.gcloud_translate_model,
            "inpaint_model": self.gcloud_inpaint_model,
        }
        if self.gcloud_project is not None:
            gcloud_data["project"] = self.gcloud_project
        data["gcloud"] = gcloud_data
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_runtime/test_config.py -q`
Expected: all pass (new and pre-existing).

- [ ] **Step 5: Commit**

```bash
git add neko/runtime/config.py tests/test_runtime/test_config.py
git commit -m "feat(config): add [gcloud] section for Vertex AI providers"
```

---

### Task 3: Shared gcloud helper module

**Files:**
- Create: `neko/providers/gcloud.py`
- Test: `tests/test_providers/test_gcloud.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_providers/test_gcloud.py`:

```python
from __future__ import annotations

import pytest
from unittest.mock import patch

from google.genai import errors

from neko.providers.gcloud import (
    ADC_HELP,
    resolve_project,
    sniff_mime,
    vertex_eligible,
    with_retry,
)


class TestResolveProject:
    def test_configured_project_wins(self):
        # Must not even touch google.auth when a project is configured.
        assert resolve_project("explicit-proj") == "explicit-proj"

    def test_falls_back_to_adc_project(self):
        with patch("google.auth.default", return_value=(object(), "adc-proj")):
            assert resolve_project(None) == "adc-proj"

    def test_returns_none_without_adc(self):
        with patch("google.auth.default", side_effect=Exception("no creds")):
            assert resolve_project(None) is None


class TestVertexEligible:
    def test_eligible_with_adc_and_project(self):
        with patch("google.auth.default", return_value=(object(), "adc-proj")):
            ok, reason = vertex_eligible(None)
        assert ok is True
        assert reason is None

    def test_ineligible_without_adc(self):
        with patch("google.auth.default", side_effect=Exception("no creds")):
            ok, reason = vertex_eligible(None)
        assert ok is False
        assert "ADC" in reason

    def test_ineligible_without_project(self):
        with patch("google.auth.default", return_value=(object(), None)):
            ok, reason = vertex_eligible(None)
        assert ok is False
        assert "project" in reason.lower()


class TestSniffMime:
    def test_jpeg(self):
        assert sniff_mime(b"\xff\xd8\xff\xe0rest") == "image/jpeg"

    def test_png_default(self):
        assert sniff_mime(b"\x89PNG\r\n\x1a\nrest") == "image/png"


def _api_error(code: int) -> errors.APIError:
    return errors.APIError(code, {"error": {"message": "boom", "status": "X"}})


class TestWithRetry:
    async def test_returns_result_first_try(self):
        async def fn():
            return "ok"
        assert await with_retry(fn) == "ok"

    async def test_retries_on_429_then_succeeds(self):
        calls = {"n": 0}
        async def fn():
            calls["n"] += 1
            if calls["n"] < 3:
                raise _api_error(429)
            return "ok"
        assert await with_retry(fn, base_delay=0.0) == "ok"
        assert calls["n"] == 3

    async def test_gives_up_after_attempts(self):
        async def fn():
            raise _api_error(503)
        with pytest.raises(errors.APIError):
            await with_retry(fn, attempts=2, base_delay=0.0)

    async def test_no_retry_on_4xx_non_429(self):
        calls = {"n": 0}
        async def fn():
            calls["n"] += 1
            raise _api_error(400)
        with pytest.raises(errors.APIError):
            await with_retry(fn, base_delay=0.0)
        assert calls["n"] == 1


def test_adc_help_mentions_gcloud_command():
    assert "gcloud auth application-default login" in ADC_HELP
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_providers/test_gcloud.py -q`
Expected: collection error — `ModuleNotFoundError: No module named 'neko.providers.gcloud'`.

- [ ] **Step 3: Implement the module**

Create `neko/providers/gcloud.py`:

```python
"""Shared helpers for Google Cloud (Vertex AI) providers.

All gcloud providers authenticate via Application Default Credentials —
``gcloud auth application-default login`` — not API keys. The project is
taken from ``[gcloud].project`` in neko-config.toml, falling back to the
ADC default project.
"""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from google import genai
from google.genai import errors

ADC_HELP = (
    "Google Cloud credentials not available — run "
    "`gcloud auth application-default login` and set [gcloud].project "
    "in neko-config.toml (or rely on the ADC default project)"
)

RETRYABLE_CODES = {429, 500, 503, 504}


def resolve_project(configured: str | None) -> str | None:
    """Return the GCP project to use: explicit config first, ADC default second."""
    if configured:
        return configured
    try:
        import google.auth

        _, project = google.auth.default()
        return project
    except Exception:
        return None


def vertex_eligible(configured_project: str | None) -> tuple[bool, str | None]:
    """Return (eligible, skip_reason) for preload eligibility checks."""
    try:
        import google.auth

        _, adc_project = google.auth.default()
    except Exception:
        return False, "Google Cloud ADC not configured"
    if not (configured_project or adc_project):
        return False, "No Google Cloud project configured"
    return True, None


def make_client(project: str, location: str) -> genai.Client:
    return genai.Client(vertexai=True, project=project, location=location)


def sniff_mime(data: bytes) -> str:
    """JPEG or PNG — the only formats page sessions store."""
    return "image/jpeg" if data[:3] == b"\xff\xd8\xff" else "image/png"


async def with_retry(
    fn: Callable[[], Awaitable[Any]],
    *,
    attempts: int = 3,
    base_delay: float = 1.0,
) -> Any:
    """Await ``fn()``, retrying transient API errors with exponential backoff."""
    for attempt in range(attempts):
        try:
            return await fn()
        except errors.APIError as exc:
            if exc.code not in RETRYABLE_CODES or attempt == attempts - 1:
                raise
            await asyncio.sleep(base_delay * (2**attempt))
    raise RuntimeError("unreachable")  # pragma: no cover
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_providers/test_gcloud.py -q`
Expected: all pass. If `errors.APIError(code, {...})` raises a constructor TypeError, check the installed SDK signature with `.venv/bin/python -c "import inspect; from google.genai import errors; print(inspect.signature(errors.APIError.__init__))"` and adjust the `_api_error` helper in the test (not the module) to match.

- [ ] **Step 5: Commit**

```bash
git add neko/providers/gcloud.py tests/test_providers/test_gcloud.py
git commit -m "feat(providers): shared gcloud helper (ADC, retry, client factory)"
```

---

### Task 4: Add optional `image` kwarg to the translate contract

**Files:**
- Modify: `neko/providers/base.py:78-85` (TranslatorProvider)
- Modify: `neko/providers/translation/deepl.py:49` (signature only)
- Modify: `neko/providers/translation/google_translate.py:55-60` (signature only)
- Modify: `neko/pipeline/scheduler.py:269` (call site)
- Modify: `tests/conftest.py:69-73` (MockTranslator signature)
- Test: `tests/test_pipeline/test_scheduler.py` (append)

- [ ] **Step 1: Write the failing test**

Append to `tests/test_pipeline/test_scheduler.py`:

```python
async def test_translate_receives_page_image(
    scheduler, registry, session_manager,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    """The scheduler must pass the session's page image to translate()."""
    captured: dict = {}

    original_translate = mock_translator.translate

    async def capturing_translate(texts, *, image=None, progress=None):
        captured["image"] = image
        return await original_translate(texts, image=image, progress=progress)

    mock_translator.translate = capturing_translate

    await _register_all(
        registry, mock_detector, mock_ocr, mock_translator,
        mock_inpainter, mock_renderer,
    )
    image = make_image()
    session = session_manager.create(image)
    await scheduler.run_stage(session.id, PipelineStage.DETECT)
    await scheduler.run_stage(session.id, PipelineStage.OCR)
    await scheduler.run_stage(session.id, PipelineStage.TRANSLATE)

    assert captured["image"] == image
```

Note: this test calls `original_translate(..., image=...)`, so it fails until MockTranslator accepts the kwarg — that's the point.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_pipeline/test_scheduler.py::test_translate_receives_page_image -q`
Expected: FAIL — either `captured["image"]` is None (scheduler doesn't pass it) or `TypeError: translate() got an unexpected keyword argument 'image'`.

- [ ] **Step 3: Update the contract and all implementors**

In `neko/providers/base.py`, change `TranslatorProvider.translate` to:

```python
class TranslatorProvider(BaseProvider):
    @abstractmethod
    async def translate(
        self,
        texts: list[RecognizedText],
        *,
        image: bytes | None = None,
        progress: ProgressCallback | None = None,
    ) -> list[TranslatedText]: ...
```

In `neko/providers/translation/google_translate.py:55-60`, change the signature (body unchanged — the image is intentionally ignored):

```python
    async def translate(
        self,
        texts: list[RecognizedText],
        *,
        image: bytes | None = None,
        progress=None,
    ) -> list[TranslatedText]:
```

In `neko/providers/translation/deepl.py:49`, make the same signature change (add `image: bytes | None = None,` as the first keyword-only parameter; body unchanged).

In `tests/conftest.py` (MockTranslator, lines 69-73), change the signature the same way:

```python
    async def translate(
        self, texts: list[RecognizedText],
        *, image: bytes | None = None, progress=None,
    ) -> list[TranslatedText]:
        return [TranslatedText(original=t, translated_text="Hello") for t in texts]
```

In `neko/pipeline/scheduler.py:269`, change the call to:

```python
            results = await provider.translate(
                to_translate, image=session.image, progress=primary_progress,
            )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_pipeline/ tests/test_providers/test_deepl.py tests/test_providers/test_google_translate.py -q`
Expected: all pass, including the new test.

- [ ] **Step 5: Commit**

```bash
git add neko/providers/base.py neko/providers/translation/deepl.py neko/providers/translation/google_translate.py neko/pipeline/scheduler.py tests/conftest.py tests/test_pipeline/test_scheduler.py
git commit -m "feat(translate): pass page image to translators for context-aware translation"
```

---

### Task 5: `gemini-translate` provider

**Files:**
- Create: `neko/providers/translation/gemini_translate.py`
- Test: `tests/test_providers/test_gemini_translate.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_providers/test_gemini_translate.py`:

```python
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from neko.core.enums import BlockType, PipelineStage, RegionType, ResourceType
from neko.core.models import RecognizedText, TextRegion
from neko.providers.translation.gemini_translate import GeminiTranslator


def _make_text(text: str) -> RecognizedText:
    region = TextRegion(
        bounding_box=(0.0, 0.0, 10.0, 10.0),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )
    return RecognizedText(region=region, text=text, confidence=1.0)


class FakeAioModels:
    def __init__(self, payload):
        self._payload = payload
        self.calls: list[dict] = []

    async def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(text=json.dumps(self._payload))


def _make_provider(payload) -> tuple[GeminiTranslator, FakeAioModels]:
    provider = GeminiTranslator(project="p", location="us-central1", model="gemini-2.5-pro")
    fake = FakeAioModels(payload)
    provider._client = SimpleNamespace(aio=SimpleNamespace(models=fake))
    return provider, fake


class TestMetadata:
    def test_class_metadata(self):
        provider = GeminiTranslator(project=None, location="us-central1", model="m")
        assert provider.name == "gemini-translate"
        assert provider.stage == PipelineStage.TRANSLATE
        assert provider.resource_type == ResourceType.NETWORK
        assert provider.role == "primary"
        assert provider.HF_REPOS == []
        assert not provider.is_loaded


class TestLoad:
    async def test_load_without_adc_raises_actionable_error(self):
        provider = GeminiTranslator(project=None, location="us-central1", model="m")
        with patch("neko.providers.translation.gemini_translate.resolve_project", return_value=None):
            with pytest.raises(RuntimeError, match="gcloud auth application-default login"):
                await provider.load()

    async def test_load_builds_client(self):
        provider = GeminiTranslator(project="p", location="us-central1", model="m")
        with patch("neko.providers.translation.gemini_translate.make_client", return_value=object()) as mc:
            await provider.load()
        mc.assert_called_once_with("p", "us-central1")
        assert provider.is_loaded
        await provider.unload()
        assert not provider.is_loaded


class TestTranslate:
    async def test_translates_with_page_image_context(self):
        payload = [{"index": 0, "text": "Hello"}, {"index": 1, "text": "Goodbye"}]
        provider, fake = _make_provider(payload)
        texts = [_make_text("こんにちは"), _make_text("さようなら")]

        results = await provider.translate(texts, image=b"\x89PNG\r\n\x1a\nfake")

        assert [r.translated_text for r in results] == ["Hello", "Goodbye"]
        assert results[0].original is texts[0]
        call = fake.calls[0]
        assert call["model"] == "gemini-2.5-pro"
        # First content part is the page image, second the prompt+lines text.
        assert len(call["contents"]) == 2
        assert "こんにちは" in call["contents"][1]
        assert call["config"]["response_mime_type"] == "application/json"

    async def test_works_without_image(self):
        provider, fake = _make_provider([{"index": 0, "text": "Hi"}])
        results = await provider.translate([_make_text("やあ")])
        assert results[0].translated_text == "Hi"
        assert len(fake.calls[0]["contents"]) == 1  # no image part

    async def test_preserves_empty_lines_without_api_call_for_them(self):
        # Only non-empty lines are sent; empties come back as "".
        provider, fake = _make_provider([{"index": 0, "text": "Hi"}])
        texts = [_make_text(""), _make_text("やあ"), _make_text("   ")]
        results = await provider.translate(texts)
        assert [r.translated_text for r in results] == ["", "Hi", ""]

    async def test_all_empty_skips_api_entirely(self):
        provider, fake = _make_provider([])
        results = await provider.translate([_make_text(""), _make_text("  ")])
        assert [r.translated_text for r in results] == ["", ""]
        assert fake.calls == []

    async def test_index_mismatch_raises(self):
        provider, _ = _make_provider([{"index": 0, "text": "Hi"}, {"index": 5, "text": "??"}])
        with pytest.raises(RuntimeError, match="indices"):
            await provider.translate([_make_text("a"), _make_text("b")])

    async def test_unloaded_raises(self):
        provider = GeminiTranslator(project="p", location="l", model="m")
        with pytest.raises(RuntimeError, match="before load"):
            await provider.translate([_make_text("a")])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_providers/test_gemini_translate.py -q`
Expected: collection error — `ModuleNotFoundError: No module named 'neko.providers.translation.gemini_translate'`.

- [ ] **Step 3: Implement the provider**

Create `neko/providers/translation/gemini_translate.py`:

```python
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
            items = json.loads(response.text)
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_providers/test_gemini_translate.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add neko/providers/translation/gemini_translate.py tests/test_providers/test_gemini_translate.py
git commit -m "feat(translate): gemini-translate provider with full-page context"
```

---

### Task 6: `gemini-ocr` provider

**Files:**
- Create: `neko/providers/ocr/gemini_ocr.py`
- Test: `tests/test_providers/test_gemini_ocr.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_providers/test_gemini_ocr.py`:

```python
from __future__ import annotations

import io
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PIL import Image

from neko.core.enums import BlockType, PipelineStage, RegionType, ResourceType
from neko.core.models import TextRegion
from neko.providers.ocr.gemini_ocr import GeminiOCRProvider


def _make_image(width: int = 200, height: int = 100) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


def _make_region(x0: float, y0: float, x1: float, y1: float) -> TextRegion:
    return TextRegion(
        bounding_box=(x0, y0, x1, y1),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )


class FakeAioModels:
    def __init__(self, payload):
        self._payload = payload
        self.calls: list[dict] = []

    async def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(text=json.dumps(self._payload))


def _make_provider(payload) -> tuple[GeminiOCRProvider, FakeAioModels]:
    provider = GeminiOCRProvider(project="p", location="us-central1", model="gemini-2.5-flash")
    fake = FakeAioModels(payload)
    provider._client = SimpleNamespace(aio=SimpleNamespace(models=fake))
    return provider, fake


class TestMetadata:
    def test_class_metadata(self):
        provider = GeminiOCRProvider(project=None, location="l", model="m")
        assert provider.name == "gemini-ocr"
        assert provider.stage == PipelineStage.OCR
        assert provider.resource_type == ResourceType.NETWORK
        assert provider.HF_REPOS == []

    async def test_load_without_adc_raises(self):
        provider = GeminiOCRProvider(project=None, location="l", model="m")
        with patch("neko.providers.ocr.gemini_ocr.resolve_project", return_value=None):
            with pytest.raises(RuntimeError, match="gcloud auth application-default login"):
                await provider.load()


class TestRecognize:
    async def test_recognizes_regions_in_order(self):
        payload = [
            {"index": 0, "text": "こんにちは"},
            {"index": 1, "text": "さようなら"},
        ]
        provider, fake = _make_provider(payload)
        regions = [_make_region(0, 0, 50, 50), _make_region(100, 0, 150, 50)]

        results = await provider.recognize(_make_image(), regions)

        assert [r.text for r in results] == ["こんにちは", "さようなら"]
        assert results[0].region is regions[0]
        assert all(r.confidence == 1.0 for r in results)
        # One API call total: prompt text + one image part per region.
        assert len(fake.calls) == 1
        assert len(fake.calls[0]["contents"]) == 3

    async def test_empty_regions_skips_api(self):
        provider, fake = _make_provider([])
        assert await provider.recognize(_make_image(), []) == []
        assert fake.calls == []

    async def test_index_mismatch_raises(self):
        provider, _ = _make_provider([{"index": 7, "text": "x"}])
        with pytest.raises(RuntimeError, match="indices"):
            await provider.recognize(_make_image(), [_make_region(0, 0, 50, 50)])

    async def test_clamps_region_crops_to_image_bounds(self):
        # Region extends past the right/bottom edge — crop must not error.
        provider, fake = _make_provider([{"index": 0, "text": "ok"}])
        results = await provider.recognize(
            _make_image(200, 100), [_make_region(150, 50, 400, 300)]
        )
        assert results[0].text == "ok"

    async def test_unloaded_raises(self):
        provider = GeminiOCRProvider(project="p", location="l", model="m")
        with pytest.raises(RuntimeError, match="before load"):
            await provider.recognize(_make_image(), [_make_region(0, 0, 10, 10)])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_providers/test_gemini_ocr.py -q`
Expected: `ModuleNotFoundError: No module named 'neko.providers.ocr.gemini_ocr'`.

- [ ] **Step 3: Implement the provider**

Create `neko/providers/ocr/gemini_ocr.py`:

```python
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
from neko.runtime.perf import phase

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
            items = json.loads(response.text)
            by_index = {item["index"]: item["text"] for item in items}
            expected = set(range(len(regions)))
            if set(by_index) != expected:
                raise RuntimeError(
                    f"gemini-ocr returned indices {sorted(by_index)} "
                    f"for {len(regions)} regions"
                )
            if progress:
                progress(1.0, f"reading {len(regions)} regions…")
            return [
                RecognizedText(region=region, text=by_index[i], confidence=1.0)
                for i, region in enumerate(regions)
            ]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_providers/test_gemini_ocr.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add neko/providers/ocr/gemini_ocr.py tests/test_providers/test_gemini_ocr.py
git commit -m "feat(ocr): gemini-ocr provider via Vertex AI"
```

---

### Task 7: `gemini-detect` provider

**Files:**
- Create: `neko/providers/detection/gemini_detector.py`
- Test: `tests/test_providers/test_gemini_detector.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_providers/test_gemini_detector.py`:

```python
from __future__ import annotations

import io
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PIL import Image

from neko.core.enums import BlockType, PipelineStage, RegionType, ResourceType
from neko.providers.detection.gemini_detector import GeminiDetector


def _make_image(width: int = 1000, height: int = 500) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


class FakeAioModels:
    def __init__(self, payload):
        self._payload = payload
        self.calls: list[dict] = []

    async def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(text=json.dumps(self._payload))


def _make_provider(payload) -> tuple[GeminiDetector, FakeAioModels]:
    provider = GeminiDetector(project="p", location="us-central1", model="gemini-2.5-flash")
    fake = FakeAioModels(payload)
    provider._client = SimpleNamespace(aio=SimpleNamespace(models=fake))
    return provider, fake


class TestMetadata:
    def test_class_metadata(self):
        provider = GeminiDetector(project=None, location="l", model="m")
        assert provider.name == "gemini-detect"
        assert provider.stage == PipelineStage.DETECT
        assert provider.resource_type == ResourceType.NETWORK
        assert provider.HF_REPOS == []

    async def test_load_without_adc_raises(self):
        provider = GeminiDetector(project=None, location="l", model="m")
        with patch("neko.providers.detection.gemini_detector.resolve_project", return_value=None):
            with pytest.raises(RuntimeError, match="gcloud auth application-default login"):
                await provider.load()


class TestDetect:
    async def test_denormalizes_boxes_to_pixels(self):
        # box_2d is [ymin, xmin, ymax, xmax] normalized to 0-1000.
        payload = [
            {"box_2d": [100, 200, 300, 400], "region_type": "bubble"},
        ]
        provider, _ = _make_provider(payload)
        result = await provider.detect(_make_image(1000, 500))

        assert len(result.regions) == 1
        region = result.regions[0]
        # x: 200/1000*1000=200 .. 400/1000*1000=400; y: 100/1000*500=50 .. 300/1000*500=150
        assert region.bounding_box == (200.0, 50.0, 400.0, 150.0)
        assert region.region_type == RegionType.BUBBLE
        assert region.block_type == BlockType.TEXT
        assert region.confidence == 0.9

    async def test_maps_all_region_types(self):
        payload = [
            {"box_2d": [0, 0, 100, 100], "region_type": "bubble"},
            {"box_2d": [200, 200, 300, 300], "region_type": "caption"},
            {"box_2d": [400, 400, 500, 500], "region_type": "sfx"},
        ]
        provider, _ = _make_provider(payload)
        result = await provider.detect(_make_image())
        assert [r.region_type for r in result.regions] == [
            RegionType.BUBBLE, RegionType.CAPTION, RegionType.SFX,
        ]

    async def test_mask_is_none(self):
        # The CTD auxiliary segmenter supplies the pixel mask; this primary
        # must return mask=None so the scheduler's aux merge keeps working.
        provider, _ = _make_provider([])
        result = await provider.detect(_make_image())
        assert result.mask is None
        assert result.regions == []

    async def test_clamps_out_of_range_boxes(self):
        payload = [{"box_2d": [-50, 900, 1200, 1100], "region_type": "bubble"}]
        provider, _ = _make_provider(payload)
        result = await provider.detect(_make_image(1000, 500))
        x0, y0, x1, y1 = result.regions[0].bounding_box
        assert 0 <= x0 < x1 <= 1000
        assert 0 <= y0 < y1 <= 500

    async def test_drops_degenerate_boxes(self):
        payload = [
            {"box_2d": [100, 400, 100, 400], "region_type": "bubble"},  # zero area
            {"box_2d": [0, 0, 100, 100], "region_type": "bubble"},
        ]
        provider, _ = _make_provider(payload)
        result = await provider.detect(_make_image())
        assert len(result.regions) == 1

    async def test_unloaded_raises(self):
        provider = GeminiDetector(project="p", location="l", model="m")
        with pytest.raises(RuntimeError, match="before load"):
            await provider.detect(_make_image())
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_providers/test_gemini_detector.py -q`
Expected: `ModuleNotFoundError: No module named 'neko.providers.detection.gemini_detector'`.

- [ ] **Step 3: Implement the provider**

Create `neko/providers/detection/gemini_detector.py`:

```python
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
                if x1 <= x0 or y1 <= y0:
                    log.debug("gemini-detect: dropping degenerate box %s", item)
                    continue
                regions.append(
                    TextRegion(
                        bounding_box=(x0, y0, x1, y1),
                        region_type=RegionType(item["region_type"]),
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_providers/test_gemini_detector.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add neko/providers/detection/gemini_detector.py tests/test_providers/test_gemini_detector.py
git commit -m "feat(detect): gemini-detect provider via Vertex AI"
```

---

### Task 8: Extract shared text-mask helper (used by AOT and imagen-inpaint)

**Files:**
- Create: `neko/providers/inpainting/mask_utils.py`
- Modify: `neko/providers/inpainting/aot.py:280-298` (replace inline mask block)
- Test: `tests/test_providers/test_mask_utils.py`

LaMa keeps its own specialized mask pipeline (glyph-edge dilation, white-zone-bounded expansion) — do NOT touch `lama.py`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_providers/test_mask_utils.py`:

```python
from __future__ import annotations

import numpy as np

from neko.core.enums import BlockType, RegionType
from neko.core.models import TextRegion
from neko.providers.inpainting.mask_utils import build_text_mask


def _region(x0, y0, x1, y1) -> TextRegion:
    return TextRegion(
        bounding_box=(x0, y0, x1, y1),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )


def test_boxes_fill_without_seg_mask():
    mask = build_text_mask(100, 200, [_region(10, 20, 30, 40)], None)
    assert mask.shape == (100, 200)
    assert mask.dtype == np.uint8
    assert mask[30, 20] == 255      # inside box
    assert mask[10, 10] == 0        # outside box

def test_seg_mask_gates_box_interior():
    seg = np.zeros((100, 200), dtype=np.uint8)
    seg[25:35, 15:25] = 255  # only a sub-area of the region is text
    mask = build_text_mask(100, 200, [_region(10, 20, 50, 60)], seg)
    assert mask[30, 20] == 255      # in seg mask AND in box (pre-dilation)
    # Far corner of the box, not in seg mask and beyond dilation reach:
    assert mask[58, 48] == 0

def test_seg_mask_with_wrong_shape_is_ignored():
    seg = np.full((10, 10), 255, dtype=np.uint8)  # wrong shape
    mask = build_text_mask(100, 200, [_region(10, 20, 30, 40)], seg)
    assert mask[30, 20] == 255      # falls back to box fill

def test_clamps_regions_to_bounds():
    mask = build_text_mask(50, 50, [_region(-10, -10, 100, 100)], None)
    assert mask.shape == (50, 50)
    assert mask.max() == 255

def test_empty_regions_gives_empty_mask():
    mask = build_text_mask(50, 50, [], None)
    assert mask.max() == 0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_providers/test_mask_utils.py -q`
Expected: `ModuleNotFoundError: No module named 'neko.providers.inpainting.mask_utils'`.

- [ ] **Step 3: Implement the helper (extracted verbatim from AOTProvider.inpaint)**

Create `neko/providers/inpainting/mask_utils.py`:

```python
"""Text-mask construction shared by inpainting providers (AOT, imagen).

LaMa intentionally does not use this — it has its own multi-stage mask
pipeline (glyph-edge dilation + white-zone-bounded expansion).
"""
from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from neko.core.models import TextRegion


def build_text_mask(
    height: int,
    width: int,
    regions: list[TextRegion],
    mask_data: Any = None,
) -> np.ndarray:
    """Build a uint8 {0,255} text mask from region boxes.

    When *mask_data* is a (height, width) segmenter mask, box interiors are
    gated by it (only segmenter-positive pixels are masked) and the result
    is dilated to close glyph edges. Otherwise boxes are filled solid.
    """
    seg_mask = (
        mask_data
        if isinstance(mask_data, np.ndarray) and mask_data.shape == (height, width)
        else None
    )

    mask_np = np.zeros((height, width), dtype=np.uint8)
    for region in regions:
        x0, y0, x1, y1 = (int(v) for v in region.bounding_box)
        x0 = max(0, x0); y0 = max(0, y0); x1 = min(width, x1); y1 = min(height, y1)
        if seg_mask is not None:
            mask_np[y0:y1, x0:x1] = np.where(
                seg_mask[y0:y1, x0:x1] > 127, 255, mask_np[y0:y1, x0:x1]
            )
        else:
            mask_np[y0:y1, x0:x1] = 255

    if seg_mask is not None and np.count_nonzero(mask_np) > 0:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        mask_np = cv2.dilate(mask_np, kernel, iterations=2)

    return mask_np
```

- [ ] **Step 4: Refactor AOTProvider to use it**

In `neko/providers/inpainting/aot.py`, add to the provider-section imports (after `from neko.providers.base import InpainterProvider`):

```python
from neko.providers.inpainting.mask_utils import build_text_mask
```

Then replace the inline mask block inside `inpaint()` (lines 285-298 — from `seg_mask = mask_data if isinstance(...)` through the `mask_np = cv2.dilate(...)` block inclusive) with:

```python
            mask_np = build_text_mask(h, w, regions, mask_data)
```

(The `if mask_np.max() == 0:` early-return and everything after stays unchanged.)

- [ ] **Step 5: Run tests to verify everything passes**

Run: `.venv/bin/python -m pytest tests/test_providers/test_mask_utils.py tests/test_providers/test_aot.py -q`
Expected: all pass — the AOT tests prove the refactor is behavior-preserving.

- [ ] **Step 6: Commit**

```bash
git add neko/providers/inpainting/mask_utils.py neko/providers/inpainting/aot.py tests/test_providers/test_mask_utils.py
git commit -m "refactor(inpaint): extract build_text_mask helper from AOT"
```

---

### Task 9: `imagen-inpaint` provider

**Files:**
- Create: `neko/providers/inpainting/imagen_inpaint.py`
- Test: `tests/test_providers/test_imagen_inpaint.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_providers/test_imagen_inpaint.py`:

```python
from __future__ import annotations

import io
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image

from neko.core.enums import BlockType, PipelineStage, RegionType, ResourceType
from neko.core.models import TextRegion
from neko.providers.inpainting.imagen_inpaint import ImagenInpainter


def _png(width: int, height: int, color=(255, 255, 255)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


def _region(x0, y0, x1, y1) -> TextRegion:
    return TextRegion(
        bounding_box=(x0, y0, x1, y1),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )


class FakeAioModels:
    def __init__(self, response):
        self._response = response
        self.calls: list[dict] = []

    async def edit_image(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self._response, Exception):
            raise self._response
        return self._response


def _edit_response(image_bytes: bytes):
    return SimpleNamespace(
        generated_images=[
            SimpleNamespace(image=SimpleNamespace(image_bytes=image_bytes))
        ]
    )


def _make_provider(response) -> tuple[ImagenInpainter, FakeAioModels]:
    provider = ImagenInpainter(
        project="p", location="us-central1", model="imagen-3.0-capability-001"
    )
    fake = FakeAioModels(response)
    provider._client = SimpleNamespace(aio=SimpleNamespace(models=fake))
    return provider, fake


class TestMetadata:
    def test_class_metadata(self):
        provider = ImagenInpainter(project=None, location="l", model="m")
        assert provider.name == "imagen-inpaint"
        assert provider.stage == PipelineStage.INPAINT
        assert provider.resource_type == ResourceType.NETWORK
        assert provider.HF_REPOS == []

    async def test_load_without_adc_raises(self):
        provider = ImagenInpainter(project=None, location="l", model="m")
        with patch("neko.providers.inpainting.imagen_inpaint.resolve_project", return_value=None):
            with pytest.raises(RuntimeError, match="gcloud auth application-default login"):
                await provider.load()


class TestInpaint:
    async def test_composites_edited_pixels_inside_mask_only(self):
        # Original is white; Imagen "returns" all-black. Only masked pixels
        # (the region box) may change.
        provider, fake = _make_provider(_edit_response(_png(100, 80, (0, 0, 0))))
        result = await provider.inpaint(
            _png(100, 80), [_region(10, 10, 30, 30)], None
        )
        out = np.array(Image.open(io.BytesIO(result)).convert("RGB"))
        assert tuple(out[20, 20]) == (0, 0, 0)      # inside mask: edited
        assert tuple(out[60, 70]) == (255, 255, 255)  # outside mask: untouched
        assert len(fake.calls) == 1
        config = fake.calls[0]["config"]
        assert config.edit_mode == "EDIT_MODE_INPAINT_REMOVAL"

    async def test_resizes_response_back_to_source_dimensions(self):
        # Imagen returns a different resolution; output must match input.
        provider, _ = _make_provider(_edit_response(_png(512, 512, (0, 0, 0))))
        result = await provider.inpaint(_png(100, 80), [_region(10, 10, 30, 30)], None)
        out = Image.open(io.BytesIO(result))
        assert out.size == (100, 80)

    async def test_empty_mask_returns_original_without_api_call(self):
        provider, fake = _make_provider(_edit_response(_png(100, 80)))
        original = _png(100, 80)
        result = await provider.inpaint(original, [], None)
        out = np.array(Image.open(io.BytesIO(result)).convert("RGB"))
        assert (out == 255).all()
        assert fake.calls == []

    async def test_no_generated_images_raises_with_safety_hint(self):
        provider, _ = _make_provider(SimpleNamespace(generated_images=[]))
        with pytest.raises(RuntimeError, match="safety"):
            await provider.inpaint(_png(100, 80), [_region(10, 10, 30, 30)], None)

    async def test_unloaded_raises(self):
        provider = ImagenInpainter(project="p", location="l", model="m")
        with pytest.raises(RuntimeError, match="before load"):
            await provider.inpaint(_png(10, 10), [_region(0, 0, 5, 5)], None)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_providers/test_imagen_inpaint.py -q`
Expected: `ModuleNotFoundError: No module named 'neko.providers.inpainting.imagen_inpaint'`.

- [ ] **Step 3: Implement the provider**

Create `neko/providers/inpainting/imagen_inpaint.py`:

```python
"""Text removal via Imagen mask-based editing on Vertex AI.

Sends the page plus a user-provided text mask with
EDIT_MODE_INPAINT_REMOVAL. Because generative editing can subtly redraw
art anywhere, the result is composited back over the original so only
masked pixels change.
"""
from __future__ import annotations

import io
import logging
from typing import Any

import numpy as np
from PIL import Image
from google.genai import types
from google.genai.types import MaskReferenceImage, RawReferenceImage

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion
from neko.providers.base import InpainterProvider
from neko.providers.gcloud import ADC_HELP, make_client, resolve_project, with_retry
from neko.providers.inpainting.mask_utils import build_text_mask
from neko.runtime.perf import phase

log = logging.getLogger(__name__)

PROMPT = "clean empty background, original artwork without any text or lettering"


class ImagenInpainter(InpainterProvider):
    name = "imagen-inpaint"
    stage = PipelineStage.INPAINT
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

    async def inpaint(
        self,
        image: bytes,
        regions: list[TextRegion],
        mask_data: Any = None,
        *,
        progress=None,
    ) -> bytes:
        if not self.is_loaded:
            raise RuntimeError("ImagenInpainter.inpaint() called before load()")
        if progress:
            progress(0.0, "preparing mask…")

        async with phase("preprocess"):
            pil_img = Image.open(io.BytesIO(image)).convert("RGB")
            img_np = np.array(pil_img)
            h, w = img_np.shape[:2]

            mask_np = build_text_mask(h, w, regions, mask_data)
            if mask_np.max() == 0:
                buf = io.BytesIO()
                pil_img.save(buf, format="PNG")
                if progress:
                    progress(1.0, "filling background…")
                return buf.getvalue()

            mask_buf = io.BytesIO()
            Image.fromarray(mask_np).save(mask_buf, format="PNG")

            raw_ref = RawReferenceImage(
                reference_id=1,
                reference_image=types.Image(image_bytes=image),
            )
            mask_ref = MaskReferenceImage(
                reference_id=2,
                reference_image=types.Image(image_bytes=mask_buf.getvalue()),
                config=types.MaskReferenceConfig(
                    mask_mode="MASK_MODE_USER_PROVIDED",
                    mask_dilation=0.0,
                ),
            )

        if progress:
            progress(0.3, "filling background…")

        async with phase("inference"):
            response = await with_retry(
                lambda: self._client.aio.models.edit_image(
                    model=self._model,
                    prompt=PROMPT,
                    reference_images=[raw_ref, mask_ref],
                    config=types.EditImageConfig(
                        edit_mode="EDIT_MODE_INPAINT_REMOVAL",
                        number_of_images=1,
                        include_rai_reason=True,
                        output_mime_type="image/png",
                    ),
                )
            )

        async with phase("postprocess"):
            generated = getattr(response, "generated_images", None) or []
            if not generated:
                rai = getattr(response, "rai_filtered_reason", None)
                raise RuntimeError(
                    "imagen-inpaint returned no image — likely blocked by a "
                    f"safety filter (reason: {rai}). Switch the inpaint stage "
                    "to 'lama' or 'aot' for this page."
                )
            out_bytes = generated[0].image.image_bytes
            out_img = Image.open(io.BytesIO(out_bytes)).convert("RGB")
            if out_img.size != (w, h):
                log.info(
                    "imagen-inpaint: resizing response %s back to %s",
                    out_img.size, (w, h),
                )
                out_img = out_img.resize((w, h), Image.LANCZOS)
            out_np = np.array(out_img)

            # Composite: only masked pixels take the edited result.
            mask_3 = (mask_np > 0)[..., None]
            composite = np.where(mask_3, out_np, img_np)

            buf = io.BytesIO()
            Image.fromarray(composite).save(buf, format="PNG")
            if progress:
                progress(1.0, "filling background…")
            return buf.getvalue()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_providers/test_imagen_inpaint.py -q`
Expected: all pass. If `RawReferenceImage(reference_image=types.Image(image_bytes=...))` fails pydantic validation in the installed SDK version, check `.venv/bin/python -c "from google.genai import types; print(types.Image.model_fields.keys())"` and adjust the field name in the module.

- [ ] **Step 5: Commit**

```bash
git add neko/providers/inpainting/imagen_inpaint.py tests/test_providers/test_imagen_inpaint.py
git commit -m "feat(inpaint): imagen-inpaint provider via Vertex AI mask editing"
```

---

### Task 10: Registry eligibility, fallback chains, and main.py wiring

**Files:**
- Modify: `neko/runtime/registry.py:23-44` (FALLBACK_ORDER + `_provider_eligible`)
- Modify: `neko/main.py:103-113` (imports) and `:209-224` (registration)
- Test: `tests/test_runtime/test_registry.py` (append)

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_runtime/test_registry.py`:

```python
class TestGcloudEligibility:
    def _provider(self, name: str):
        from types import SimpleNamespace
        return SimpleNamespace(name=name, _project=None)

    def test_gcloud_provider_ineligible_without_adc(self):
        from unittest.mock import patch
        from neko.runtime.registry import _provider_eligible
        with patch("neko.providers.gcloud.vertex_eligible", return_value=(False, "Google Cloud ADC not configured")):
            for name in ("gemini-detect", "gemini-ocr", "gemini-translate", "imagen-inpaint"):
                eligible, reason = _provider_eligible(self._provider(name))
                assert eligible is False
                assert "ADC" in reason

    def test_gcloud_provider_eligible_with_adc(self):
        from unittest.mock import patch
        from neko.runtime.registry import _provider_eligible
        with patch("neko.providers.gcloud.vertex_eligible", return_value=(True, None)):
            eligible, reason = _provider_eligible(self._provider("gemini-translate"))
            assert eligible is True
            assert reason is None

    def test_fallback_chains_keep_local_first(self):
        from neko.core.enums import PipelineStage
        from neko.runtime.registry import FALLBACK_ORDER
        assert FALLBACK_ORDER[(PipelineStage.DETECT, "primary")] == [
            "rtdetr-comic", "gemini-detect",
        ]
        assert FALLBACK_ORDER[(PipelineStage.OCR, "primary")] == [
            "manga-ocr", "paddleocr-vl", "gemini-ocr",
        ]
        assert FALLBACK_ORDER[(PipelineStage.TRANSLATE, "primary")] == [
            "deepl", "google-translate", "gemini-translate",
        ]
        assert FALLBACK_ORDER[(PipelineStage.INPAINT, "primary")] == [
            "aot", "lama", "imagen-inpaint",
        ]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_runtime/test_registry.py -q -k Gcloud`
Expected: failures — fallback lists don't match; eligibility returns True for gcloud names without consulting `vertex_eligible`.

- [ ] **Step 3: Update FALLBACK_ORDER and `_provider_eligible`**

In `neko/runtime/registry.py`, replace lines 23-44 (the `FALLBACK_ORDER` dict and `_provider_eligible` function) with:

```python
FALLBACK_ORDER: dict[tuple[PipelineStage, str], list[str]] = {
    (PipelineStage.DETECT, "primary"): ["rtdetr-comic", "gemini-detect"],
    (PipelineStage.OCR, "primary"): ["manga-ocr", "paddleocr-vl", "gemini-ocr"],
    (PipelineStage.TRANSLATE, "primary"): ["deepl", "google-translate", "gemini-translate"],
    (PipelineStage.INPAINT, "primary"): ["aot", "lama", "imagen-inpaint"],
}

# Vertex AI providers share one eligibility rule: ADC + a resolvable project.
_GCLOUD_PROVIDER_NAMES = {
    "gemini-detect", "gemini-ocr", "gemini-translate", "imagen-inpaint",
}


def _provider_eligible(provider) -> tuple[bool, str | None]:
    """Return (eligible, skip_reason) for a fallback candidate.

    Cloud providers without credentials are skipped silently —
    `preload_with_fallback` doesn't emit a model_load_error for "no
    credentials" since that's a config issue, not a load failure worth
    toasting. Anything else is eligible.
    """
    name = getattr(provider, "name", "")
    if name == "deepl" and not getattr(provider, "_api_key", None):
        return False, "DEEPL_API_KEY not configured"
    if name == "google-translate" and not getattr(provider, "_api_key", None):
        return False, "GOOGLE_API_KEY not configured"
    if name in _GCLOUD_PROVIDER_NAMES:
        from neko.providers.gcloud import vertex_eligible

        return vertex_eligible(getattr(provider, "_project", None))
    return True, None
```

(The import is deliberately local so importing the registry module never pulls in the genai SDK.)

- [ ] **Step 4: Register the providers in main.py**

In `neko/main.py`, extend the provider imports block (after line 113, `from neko.providers.rendering.neko_renderer import NekoRenderer`):

```python
        from neko.providers.detection.gemini_detector import GeminiDetector
        from neko.providers.ocr.gemini_ocr import GeminiOCRProvider
        from neko.providers.translation.gemini_translate import GeminiTranslator
        from neko.providers.inpainting.imagen_inpaint import ImagenInpainter
```

After `registry.register(NekoRenderer(font_path=config.font_path))` (line 224), add:

```python
        # Google Cloud (Vertex AI) providers — ADC-authenticated, eligible
        # only when `gcloud auth application-default login` has been run.
        registry.register(GeminiDetector(
            project=config.gcloud_project,
            location=config.gcloud_location,
            model=config.gcloud_detect_model,
        ))
        registry.register(GeminiOCRProvider(
            project=config.gcloud_project,
            location=config.gcloud_location,
            model=config.gcloud_ocr_model,
        ))
        registry.register(GeminiTranslator(
            project=config.gcloud_project,
            location=config.gcloud_location,
            model=config.gcloud_translate_model,
        ))
        registry.register(ImagenInpainter(
            project=config.gcloud_project,
            location=config.gcloud_location,
            model=config.gcloud_inpaint_model,
        ))
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_runtime/test_registry.py tests/test_api/ -q && .venv/bin/python -c "from neko.main import app; print('app imports ok')"`
Expected: all tests pass and `app imports ok` prints (the API tests use mock-provider fixtures, so the import check is what exercises the new main.py wiring; `GET /config/providers` picks the providers up automatically from the registry, no web changes needed).

- [ ] **Step 6: Commit**

```bash
git add neko/runtime/registry.py neko/main.py tests/test_runtime/test_registry.py
git commit -m "feat(registry): wire Vertex AI providers with ADC eligibility + fallback"
```

---

### Task 11: Opt-in live smoke tests, docs, and full verification

**Files:**
- Create: `tests/test_providers/test_gcloud_live.py`
- Modify: `docs/SDD.md` (§3.3 provider table — repo root `docs/`, one level above `neko-server/`)
- Modify: `neko-server/README.md` (provider setup note)

- [ ] **Step 1: Write the opt-in live smoke tests**

Create `tests/test_providers/test_gcloud_live.py`:

```python
"""Live smoke tests against real Vertex AI — opt-in only.

Run with: NEKO_GCLOUD_LIVE_TESTS=1 .venv/bin/python -m pytest tests/test_providers/test_gcloud_live.py -q
Requires ADC (`gcloud auth application-default login`) and a default project.
Each test costs real money (fractions of a cent for Gemini; a few cents for
Imagen).
"""
from __future__ import annotations

import io
import os

import pytest
from PIL import Image, ImageDraw

from neko.core.enums import BlockType, RegionType
from neko.core.models import RecognizedText, TextRegion

pytestmark = pytest.mark.skipif(
    os.environ.get("NEKO_GCLOUD_LIVE_TESTS") != "1",
    reason="live gcloud tests are opt-in (set NEKO_GCLOUD_LIVE_TESTS=1)",
)

LOCATION = "us-central1"


def _cjk_font(size: int = 36):
    """PIL's built-in bitmap font is latin-1 only — find a CJK system font."""
    from PIL import ImageFont

    candidates = [
        "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    pytest.skip("no CJK-capable system font found for the live test page")


def _test_page() -> bytes:
    """A synthetic 'manga page': grey page, one black-bordered bubble with text."""
    img = Image.new("RGB", (800, 600), (220, 220, 220))
    draw = ImageDraw.Draw(img)
    draw.ellipse([100, 100, 400, 250], fill=(255, 255, 255), outline=(0, 0, 0), width=3)
    draw.text((160, 150), "こんにちは", fill=(0, 0, 0), font=_cjk_font())
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _bubble_region() -> TextRegion:
    return TextRegion(
        bounding_box=(100.0, 100.0, 400.0, 250.0),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )


async def test_gemini_detect_live():
    from neko.providers.detection.gemini_detector import GeminiDetector

    provider = GeminiDetector(project=None, location=LOCATION, model="gemini-2.5-flash")
    await provider.load()
    result = await provider.detect(_test_page())
    assert len(result.regions) >= 1
    assert result.mask is None


async def test_gemini_ocr_live():
    from neko.providers.ocr.gemini_ocr import GeminiOCRProvider

    provider = GeminiOCRProvider(project=None, location=LOCATION, model="gemini-2.5-flash")
    await provider.load()
    results = await provider.recognize(_test_page(), [_bubble_region()])
    assert len(results) == 1
    assert "こんにちは" in results[0].text


async def test_gemini_translate_live():
    from neko.providers.translation.gemini_translate import GeminiTranslator

    provider = GeminiTranslator(project=None, location=LOCATION, model="gemini-2.5-pro")
    await provider.load()
    texts = [RecognizedText(region=_bubble_region(), text="こんにちは", confidence=1.0)]
    results = await provider.translate(texts, image=_test_page())
    assert len(results) == 1
    assert results[0].translated_text.strip()


async def test_imagen_inpaint_live():
    from neko.providers.inpainting.imagen_inpaint import ImagenInpainter

    provider = ImagenInpainter(
        project=None, location=LOCATION, model="imagen-3.0-capability-001"
    )
    await provider.load()
    result = await provider.inpaint(_test_page(), [_bubble_region()], None)
    out = Image.open(io.BytesIO(result))
    assert out.size == (800, 600)
```

- [ ] **Step 2: Verify the gate works (tests skip without the env var)**

Run: `.venv/bin/python -m pytest tests/test_providers/test_gcloud_live.py -q`
Expected: `4 skipped`.

- [ ] **Step 3: Run the live tests once (ADC is configured on this machine)**

Run: `NEKO_GCLOUD_LIVE_TESTS=1 .venv/bin/python -m pytest tests/test_providers/test_gcloud_live.py -q -x`
Expected: 4 passed (network latency: expect 10-60s total). If a test fails on a model-name 404, the configured default model name has rotated — check available models with `gcloud ai models list` guidance or the Vertex model garden, update the default in `neko/runtime/config.py`, and re-run. If Imagen returns a safety block on the synthetic page, adjust `_test_page()` to a plainer drawing and re-run.

- [ ] **Step 4: Update docs**

In `../docs/SDD.md` §3.3 (the provider table), add four rows matching the existing table format:

```markdown
| `gemini-detect` | detect | primary | network | Gemini box detection + bubble/caption/sfx classification (Vertex AI, ADC) |
| `gemini-ocr` | ocr | primary | network | Gemini multimodal transcription of region crops (Vertex AI, ADC) |
| `gemini-translate` | translate | primary | network | Gemini full-page context translation (Vertex AI, ADC) |
| `imagen-inpaint` | inpaint | primary | network | Imagen mask-based text removal (Vertex AI, ADC) |
```

(Adapt column order/count to the existing table header — keep the descriptions.)

In `neko-server/README.md`, add a short section after the existing optional-provider setup:

```markdown
### Optional: Google Cloud (Vertex AI) providers

`gemini-detect`, `gemini-ocr`, `gemini-translate`, and `imagen-inpaint` run the
pipeline stages on Vertex AI. They authenticate with Application Default
Credentials — no API key:

```bash
gcloud auth application-default login
```

Optionally set the project and models in `neko-config.toml`:

```toml
[gcloud]
project = "my-project-id"     # falls back to the ADC default project
location = "us-central1"
translate_model = "gemini-2.5-pro"
```

Then pick the providers per stage in Settings (or `[active_providers]`).
Without ADC the providers stay registered but are skipped at startup.
```

- [ ] **Step 5: Full suite + verification**

Run: `.venv/bin/python -m pytest -q`
Expected: everything passes except the 1 pre-existing failure on `main` (`tests/test_integration.py::test_full_pipeline_step_by_step` — OCR routing config leak, documented in the plan's baseline; do NOT fix it in this branch).

Run: `.venv/bin/python -c "from neko.main import app; print('app imports ok')"`
Expected: `app imports ok`.

- [ ] **Step 6: Commit**

```bash
git add tests/test_providers/test_gcloud_live.py ../docs/SDD.md README.md
git commit -m "test(gcloud): opt-in live smoke tests + docs for Vertex AI providers"
```

---

## Manual verification (after all tasks)

1. `cd neko-server && .venv/bin/neko serve --verbose` — startup banner should list the four new providers (as not-loaded/skipped if no ADC; ready to load with ADC).
2. In the web client Settings → Models: the four NETWORK providers appear with no download step. Switch translate to `gemini-translate`, run a page, compare against `google-translate` output.
3. Switch detect/ocr/inpaint to the gcloud providers one at a time and run the pipeline; verify CTD mask still drives inpaint when `gemini-detect` is primary.

## Baseline note

The worktree baseline is 568 passed / 1 pre-existing failure (`test_full_pipeline_step_by_step`, OCR `routing` config leak from the committed `neko-config.toml`). That failure is out of scope for this branch.
