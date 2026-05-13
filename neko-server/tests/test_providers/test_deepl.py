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
