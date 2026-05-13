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

    @pytest.mark.asyncio
    async def test_propagates_api_error(self, tmp_path):
        creds = _write_creds(tmp_path, project_id="proj")

        async def fail(*_, **__):
            raise Exception("quota exceeded")

        with patch(
            "neko.providers.translation.google_translate.TranslationServiceAsyncClient"
        ) as MockClient, patch(
            "neko.providers.translation.google_translate.service_account.Credentials.from_service_account_file"
        ):
            instance = MockClient.return_value
            instance.translate_text = AsyncMock(side_effect=fail)

            p = GoogleTranslator(credentials_path=str(creds), project_id=None)
            await p.load()
            with pytest.raises(RuntimeError, match="Google translation request failed"):
                await p.translate([_make_text("hello")])

    @pytest.mark.asyncio
    async def test_empty_input_list_returns_empty_without_api_call(self, tmp_path):
        creds = _write_creds(tmp_path, project_id="proj")
        called = {"n": 0}

        async def fake_translate(*_, **__):
            called["n"] += 1
            return MagicMock(translations=[])

        with patch(
            "neko.providers.translation.google_translate.TranslationServiceAsyncClient"
        ) as MockClient, patch(
            "neko.providers.translation.google_translate.service_account.Credentials.from_service_account_file"
        ):
            instance = MockClient.return_value
            instance.translate_text = AsyncMock(side_effect=fake_translate)

            p = GoogleTranslator(credentials_path=str(creds), project_id=None)
            await p.load()
            out = await p.translate([])

        assert out == []
        assert called["n"] == 0

    @pytest.mark.asyncio
    async def test_all_whitespace_inputs_skip_api_call(self, tmp_path):
        creds = _write_creds(tmp_path, project_id="proj")
        called = {"n": 0}

        async def fake_translate(*_, **__):
            called["n"] += 1
            return MagicMock(translations=[])

        with patch(
            "neko.providers.translation.google_translate.TranslationServiceAsyncClient"
        ) as MockClient, patch(
            "neko.providers.translation.google_translate.service_account.Credentials.from_service_account_file"
        ):
            instance = MockClient.return_value
            instance.translate_text = AsyncMock(side_effect=fake_translate)

            p = GoogleTranslator(credentials_path=str(creds), project_id=None)
            await p.load()
            out = await p.translate([_make_text(""), _make_text("   ")])

        assert called["n"] == 0
        assert [t.translated_text for t in out] == ["", ""]
