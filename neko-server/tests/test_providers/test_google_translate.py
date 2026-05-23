from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx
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


def _fake_response(translations: list[str], status_code: int = 200) -> MagicMock:
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status_code
    resp.json = MagicMock(return_value={
        "data": {"translations": [{"translatedText": t} for t in translations]}
    })
    return resp


class TestGoogleTranslatorMetadata:
    def test_class_metadata(self):
        assert GoogleTranslator.name == "google-translate"
        assert GoogleTranslator.stage == PipelineStage.TRANSLATE
        assert GoogleTranslator.resource_type == ResourceType.NETWORK


class TestGoogleTranslatorLoad:
    @pytest.mark.asyncio
    async def test_load_without_key_raises(self):
        p = GoogleTranslator(api_key=None)
        with pytest.raises(RuntimeError, match="GOOGLE_API_KEY"):
            await p.load()

    @pytest.mark.asyncio
    async def test_load_with_key_succeeds(self):
        p = GoogleTranslator(api_key="abc123")
        await p.load()
        assert p.is_loaded


class TestGoogleTranslate:
    @pytest.mark.asyncio
    async def test_batches_at_128(self):
        call_sizes: list[int] = []

        async def fake_post(self, url, *args, **kwargs):
            payload = kwargs.get("json") or {}
            call_sizes.append(len(payload.get("q", [])))
            return _fake_response([f"EN:{q}" for q in payload["q"]])

        with patch.object(httpx.AsyncClient, "post", fake_post):
            p = GoogleTranslator(api_key="abc123")
            await p.load()
            inputs = [_make_text(f"t{i}") for i in range(200)]
            await p.translate(inputs)

        assert call_sizes == [128, 72]

    @pytest.mark.asyncio
    async def test_preserves_order_and_empty_strings(self):
        async def fake_post(self, url, *args, **kwargs):
            payload = kwargs.get("json") or {}
            return _fake_response([f"EN:{q}" for q in payload["q"]])

        with patch.object(httpx.AsyncClient, "post", fake_post):
            p = GoogleTranslator(api_key="abc123")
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

    @pytest.mark.asyncio
    async def test_propagates_api_error(self):
        async def fake_post(self, url, *args, **kwargs):
            resp = MagicMock(spec=httpx.Response)
            resp.status_code = 403
            resp.text = "quota exceeded"
            return resp

        with patch.object(httpx.AsyncClient, "post", fake_post):
            p = GoogleTranslator(api_key="abc123")
            await p.load()
            with pytest.raises(RuntimeError, match="Google translation request failed"):
                await p.translate([_make_text("hello")])

    @pytest.mark.asyncio
    async def test_empty_input_list_returns_empty_without_api_call(self):
        called = {"n": 0}

        async def fake_post(self, url, *args, **kwargs):
            called["n"] += 1
            return _fake_response([])

        with patch.object(httpx.AsyncClient, "post", fake_post):
            p = GoogleTranslator(api_key="abc123")
            await p.load()
            out = await p.translate([])

        assert out == []
        assert called["n"] == 0

    @pytest.mark.asyncio
    async def test_all_whitespace_inputs_skip_api_call(self):
        called = {"n": 0}

        async def fake_post(self, url, *args, **kwargs):
            called["n"] += 1
            return _fake_response([])

        with patch.object(httpx.AsyncClient, "post", fake_post):
            p = GoogleTranslator(api_key="abc123")
            await p.load()
            out = await p.translate([_make_text(""), _make_text("   ")])

        assert called["n"] == 0
        assert [t.translated_text for t in out] == ["", ""]

    @pytest.mark.asyncio
    async def test_api_key_is_sent_as_query_param(self):
        captured: list[dict] = []

        async def fake_post(self, url, *args, **kwargs):
            captured.append(kwargs.get("params") or {})
            payload = kwargs.get("json") or {}
            return _fake_response([f"EN:{q}" for q in payload["q"]])

        with patch.object(httpx.AsyncClient, "post", fake_post):
            p = GoogleTranslator(api_key="my-secret-key")
            await p.load()
            await p.translate([_make_text("hello")])

        assert captured[0] == {"key": "my-secret-key"}


@pytest.mark.asyncio
async def test_progress_emits_per_batch_fractions(monkeypatch):
    from neko.providers.translation.google_translate import GoogleTranslator
    from neko.core.models import RecognizedText, TextRegion
    from neko.core.enums import BlockType, RegionType

    p = GoogleTranslator(api_key="abc")
    p._loaded = True

    monkeypatch.setattr(GoogleTranslator, "BATCH_SIZE", 2)

    region = TextRegion(
        bounding_box=(0.0, 0.0, 10.0, 10.0),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )
    texts = [RecognizedText(region=region, text=f"t{i}", confidence=1.0) for i in range(5)]

    async def _fake_post(self_client, url, params=None, json=None):
        n = len(json["q"])
        class R:
            status_code = 200
            def json(self_r):
                return {"data": {"translations": [{"translatedText": "x"} for _ in range(n)]}}
        return R()

    monkeypatch.setattr("httpx.AsyncClient.post", _fake_post)

    events: list[tuple[float, str]] = []
    await p.translate(texts, progress=lambda f, m: events.append((f, m)))

    fractions = [round(f, 6) for f, _ in events]
    assert len(events) == 3
    assert fractions[-1] == 1.0
    assert fractions == sorted(fractions)
    for i, (frac, msg) in enumerate(events):
        assert msg == f"translating batch {i + 1} of 3"
