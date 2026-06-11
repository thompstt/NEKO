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

    async def test_malformed_response_structure_raises(self):
        provider, _ = _make_provider(["not-a-dict"])
        with pytest.raises(RuntimeError, match="unexpected response structure"):
            await provider.translate([_make_text("a")])

    async def test_index_mismatch_raises(self):
        provider, _ = _make_provider([{"index": 0, "text": "Hi"}, {"index": 5, "text": "??"}])
        with pytest.raises(RuntimeError, match="indices"):
            await provider.translate([_make_text("a"), _make_text("b")])

    async def test_unloaded_raises(self):
        provider = GeminiTranslator(project="p", location="l", model="m")
        with pytest.raises(RuntimeError, match="before load"):
            await provider.translate([_make_text("a")])
