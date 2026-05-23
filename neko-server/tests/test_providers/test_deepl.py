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
    async def test_translate_without_load_raises(self):
        p = DeepLTranslator(api_key="abc:fx")
        with pytest.raises(RuntimeError, match="called before load"):
            await p.translate([_make_text("hello")])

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

    @pytest.mark.asyncio
    async def test_retries_once_on_429_then_succeeds(self):
        call_count = {"n": 0}

        async def fake_post(self, url, *args, **kwargs):
            call_count["n"] += 1
            resp = MagicMock(spec=httpx.Response)
            if call_count["n"] == 1:
                resp.status_code = 429
                resp.text = "rate limited"
                return resp
            sent = kwargs["json"]["text"]
            resp.status_code = 200
            resp.json = MagicMock(return_value={"translations": [{"text": f"EN:{t}"} for t in sent]})
            return resp

        with patch.object(httpx.AsyncClient, "post", fake_post), patch("asyncio.sleep", AsyncMock()):
            p = DeepLTranslator(api_key="abc:fx")
            await p.load()
            out = await p.translate([_make_text("hello")])

        assert call_count["n"] == 2
        assert out[0].translated_text == "EN:hello"

    @pytest.mark.asyncio
    async def test_retries_once_on_httpx_error_then_succeeds(self):
        call_count = {"n": 0}

        async def fake_post(self, url, *args, **kwargs):
            call_count["n"] += 1
            if call_count["n"] == 1:
                raise httpx.ConnectError("boom")
            sent = kwargs["json"]["text"]
            resp = MagicMock(spec=httpx.Response)
            resp.status_code = 200
            resp.json = MagicMock(return_value={"translations": [{"text": f"EN:{t}"} for t in sent]})
            return resp

        with patch.object(httpx.AsyncClient, "post", fake_post), patch("asyncio.sleep", AsyncMock()):
            p = DeepLTranslator(api_key="abc:fx")
            await p.load()
            out = await p.translate([_make_text("hello")])

        assert call_count["n"] == 2
        assert out[0].translated_text == "EN:hello"

    @pytest.mark.asyncio
    async def test_empty_input_list_returns_empty_without_http(self):
        called = {"n": 0}

        async def fake_post(self, url, *args, **kwargs):
            called["n"] += 1
            resp = MagicMock(spec=httpx.Response)
            resp.status_code = 200
            resp.json = MagicMock(return_value={"translations": []})
            return resp

        with patch.object(httpx.AsyncClient, "post", fake_post):
            p = DeepLTranslator(api_key="abc:fx")
            await p.load()
            out = await p.translate([])

        assert out == []
        assert called["n"] == 0

    @pytest.mark.asyncio
    async def test_all_whitespace_inputs_skip_http(self):
        called = {"n": 0}

        async def fake_post(self, url, *args, **kwargs):
            called["n"] += 1
            return MagicMock(spec=httpx.Response)

        with patch.object(httpx.AsyncClient, "post", fake_post):
            p = DeepLTranslator(api_key="abc:fx")
            await p.load()
            out = await p.translate([_make_text(""), _make_text("   ")])

        assert called["n"] == 0
        assert [t.translated_text for t in out] == ["", ""]


@pytest.mark.asyncio
async def test_progress_emits_per_batch_fractions(monkeypatch):
    from neko.providers.translation.deepl import DeepLTranslator
    from neko.core.models import RecognizedText, TextRegion
    from neko.core.enums import BlockType, RegionType

    p = DeepLTranslator(api_key="abc:fx")
    p._loaded = True

    # Force BATCH_SIZE=2 so 5 texts → 3 batches.
    monkeypatch.setattr(DeepLTranslator, "BATCH_SIZE", 2)

    region = TextRegion(
        bounding_box=(0.0, 0.0, 10.0, 10.0),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )
    texts = [RecognizedText(region=region, text=f"t{i}", confidence=1.0) for i in range(5)]

    async def _fake_post(self_client, url, headers=None, json=None):
        n = len(json["text"])
        class R:
            status_code = 200
            def json(self_r):
                return {"translations": [{"text": "x"} for _ in range(n)]}
        return R()

    monkeypatch.setattr("httpx.AsyncClient.post", _fake_post)

    events: list[tuple[float, str]] = []
    await p.translate(texts, progress=lambda f, m: events.append((f, m)))

    fractions = [round(f, 6) for f, _ in events]
    assert len(events) == 3  # 3 batches
    assert fractions[-1] == 1.0
    assert fractions == sorted(fractions)
    for i, (frac, msg) in enumerate(events):
        assert msg == f"translating batch {i + 1} of 3"
