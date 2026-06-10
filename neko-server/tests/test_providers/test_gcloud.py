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


def test_make_client_passes_vertexai_args():
    with patch("google.genai.Client") as mock_client:
        from neko.providers.gcloud import make_client
        make_client("my-proj", "us-central1")
    mock_client.assert_called_once_with(vertexai=True, project="my-proj", location="us-central1")
