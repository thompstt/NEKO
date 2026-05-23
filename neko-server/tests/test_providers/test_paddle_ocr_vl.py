"""Tests for the PaddleOCR-VL OCR provider."""
from __future__ import annotations

import asyncio

import pytest
from PIL import Image

from neko.core.enums import BlockType, PipelineStage, RegionType, ResourceType
from neko.core.models import TextRegion
from neko.providers.ocr.paddle_ocr_vl import PaddleOCRVLProvider


class TestMetadata:
    def test_name(self):
        assert PaddleOCRVLProvider.name == "paddleocr-vl"

    def test_stage(self):
        assert PaddleOCRVLProvider.stage == PipelineStage.OCR

    def test_resource_type(self):
        assert PaddleOCRVLProvider.resource_type == ResourceType.GPU

    def test_repo_constants(self):
        assert PaddleOCRVLProvider.HF_REPO_MODEL == "PaddlePaddle/PaddleOCR-VL-1.5-GGUF"
        assert PaddleOCRVLProvider.HF_FILE_MODEL.endswith(".gguf")
        assert "mmproj" in PaddleOCRVLProvider.HF_FILE_MMPROJ.lower()

    def test_not_loaded_initially(self):
        p = PaddleOCRVLProvider(downloads=None)
        assert not p.is_loaded


class FakeDownloadManager:
    """DownloadManager double that records ensure calls and returns canned paths."""

    def __init__(self):
        self.calls: list[tuple[str, str]] = []
        self.paths: dict[tuple[str, str], str] = {}

    async def ensure(self, repo, filename):
        self.calls.append((repo, filename))
        return self.paths.get((repo, filename), f"/fake/{filename}")


class _FakeStdout:
    """Async stdout stub that returns EOF on first readline()."""

    async def readline(self) -> bytes:
        return b""


class FakeProcess:
    """Stand-in for asyncio.subprocess.Process."""

    def __init__(self):
        self.returncode: int | None = None
        self.terminated = False
        self.killed = False
        self.stdout = _FakeStdout()
        self.stderr = None

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9

    async def wait(self):
        if self.returncode is None:
            self.returncode = 0
        return self.returncode


class _PostResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class _HealthResponse:
    def __init__(self, status: int = 200):
        self.status_code = status

    def raise_for_status(self):
        pass


class FakeAsyncClient:
    """Records posts and returns canned responses."""

    last_instance: "FakeAsyncClient | None" = None

    def __init__(self, **kwargs):
        self.init_kwargs = kwargs
        self.posts: list[tuple[str, dict]] = []
        self.response_payload: dict = {
            "choices": [{
                "message": {"content": "テスト"},
                "logprobs": None,
            }],
        }
        self.health_status = 200
        self.closed = False
        FakeAsyncClient.last_instance = self

    async def get(self, url, *args, **kwargs):
        return _HealthResponse(self.health_status)

    async def post(self, url, json=None, **kwargs):
        self.posts.append((url, json))
        return _PostResponse(self.response_payload)

    async def aclose(self):
        self.closed = True


@pytest.fixture
def patched_subprocess(monkeypatch):
    """Patch asyncio.create_subprocess_exec and httpx.AsyncClient.

    Returns a list that records every argv passed to create_subprocess_exec.
    """
    import neko.providers.ocr.paddle_ocr_vl as m

    spawned_argvs: list[tuple] = []

    async def fake_create_subprocess_exec(*args, **kwargs):
        spawned_argvs.append(args)
        return FakeProcess()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)
    FakeAsyncClient.last_instance = None
    monkeypatch.setattr(m.httpx, "AsyncClient", FakeAsyncClient)
    return spawned_argvs


class TestLoad:
    @pytest.mark.asyncio
    async def test_load_requests_both_files(self, patched_subprocess):
        mm = FakeDownloadManager()
        p = PaddleOCRVLProvider(downloads=mm)
        await p.load()
        assert (p.HF_REPO_MODEL, p.HF_FILE_MODEL) in mm.calls
        assert (p.HF_REPO_MODEL, p.HF_FILE_MMPROJ) in mm.calls

    @pytest.mark.asyncio
    async def test_load_spawns_subprocess_with_correct_argv(self, patched_subprocess):
        mm = FakeDownloadManager()
        p = PaddleOCRVLProvider(downloads=mm)
        await p.load()
        assert len(patched_subprocess) == 1
        argv = patched_subprocess[0]
        joined = " ".join(str(a) for a in argv)
        assert "--model" in joined
        assert "--mmproj" in joined or "--clip_model_path" in joined
        assert "--port" in joined
        assert "--host" in joined
        assert "-1" in joined  # n_gpu_layers

    @pytest.mark.asyncio
    async def test_load_constructs_http_client(self, patched_subprocess):
        mm = FakeDownloadManager()
        p = PaddleOCRVLProvider(downloads=mm)
        await p.load()
        assert FakeAsyncClient.last_instance is not None
        base = FakeAsyncClient.last_instance.init_kwargs.get("base_url")
        assert base and base.startswith("http://")

    @pytest.mark.asyncio
    async def test_load_sets_is_loaded(self, patched_subprocess):
        p = PaddleOCRVLProvider(downloads=FakeDownloadManager())
        assert not p.is_loaded
        await p.load()
        assert p.is_loaded

    @pytest.mark.asyncio
    async def test_load_invokes_progress_callback(self, patched_subprocess):
        p = PaddleOCRVLProvider(downloads=FakeDownloadManager())
        events: list[tuple[float, str]] = []
        await p.load(lambda frac, msg: events.append((frac, msg)))
        assert events  # at least one progress event
        assert events[-1][0] == pytest.approx(1.0)

    @pytest.mark.asyncio
    async def test_unload_terminates_subprocess(self, patched_subprocess):
        p = PaddleOCRVLProvider(downloads=FakeDownloadManager())
        await p.load()
        proc = p._proc
        client = p._client
        await p.unload()
        assert proc.terminated
        assert client.closed
        assert not p.is_loaded


def _region(rt=RegionType.BUBBLE, bt=BlockType.TEXT, bbox=(10, 10, 100, 100)):
    return TextRegion(
        bounding_box=bbox,
        region_type=rt,
        block_type=bt,
        confidence=0.9,
    )


class TestShouldOcr:
    def test_bubble_text_ocrs(self):
        p = PaddleOCRVLProvider(downloads=None)
        assert p._should_ocr(_region(RegionType.BUBBLE, BlockType.TEXT))

    def test_caption_text_ocrs(self):
        p = PaddleOCRVLProvider(downloads=None)
        assert p._should_ocr(_region(RegionType.CAPTION, BlockType.TEXT))

    def test_sfx_text_accepted(self):
        # Region-type routing is the scheduler's job; provider only filters by block_type.
        p = PaddleOCRVLProvider(downloads=None)
        assert p._should_ocr(_region(RegionType.SFX, BlockType.TEXT))

    def test_picture_block_skipped(self):
        p = PaddleOCRVLProvider(downloads=None)
        assert not p._should_ocr(_region(RegionType.BUBBLE, BlockType.PICTURE))


class TestCropWithPadding:
    def _img(self, w=200, h=200):
        return Image.new("RGB", (w, h), "white")

    def test_pads_inside_image(self):
        p = PaddleOCRVLProvider(downloads=None)
        region = _region(bbox=(50, 50, 100, 100))
        crop = p._crop_with_padding(self._img(), region, 200, 200)
        # 50x50 region + 4px pad on each side = 58x58
        assert crop.size == (58, 58)

    def test_clamps_at_top_left(self):
        p = PaddleOCRVLProvider(downloads=None)
        region = _region(bbox=(0, 0, 30, 30))
        crop = p._crop_with_padding(self._img(), region, 200, 200)
        # Cannot pad past 0; pads right/bottom only
        assert crop.size == (34, 34)

    def test_clamps_at_bottom_right(self):
        p = PaddleOCRVLProvider(downloads=None)
        region = _region(bbox=(180, 180, 200, 200))
        crop = p._crop_with_padding(self._img(), region, 200, 200)
        # Cannot pad past edges; pads top/left only
        assert crop.size == (24, 24)


class TestMeanTokenProb:
    def test_none_logprobs_returns_one(self):
        from neko.providers.ocr.paddle_ocr_vl import _mean_token_prob
        assert _mean_token_prob(None) == 1.0

    def test_empty_logprobs_returns_one(self):
        from neko.providers.ocr.paddle_ocr_vl import _mean_token_prob
        assert _mean_token_prob({"content": []}) == 1.0

    def test_mean_of_logprobs(self):
        import math
        from neko.providers.ocr.paddle_ocr_vl import _mean_token_prob
        logprobs = {"content": [
            {"logprob": -0.1},
            {"logprob": -0.3},
        ]}
        result = _mean_token_prob(logprobs)
        # exp(-0.1) and exp(-0.3) averaged
        expected = (math.exp(-0.1) + math.exp(-0.3)) / 2
        assert result == pytest.approx(expected, rel=1e-3)

    def test_clamps_to_unit_interval(self):
        from neko.providers.ocr.paddle_ocr_vl import _mean_token_prob
        # Defensive: positive logprob would yield >1; clamp
        logprobs = {"content": [{"logprob": 0.5}]}
        result = _mean_token_prob(logprobs)
        assert 0.0 <= result <= 1.0


class TestInferOne:
    def _provider_with_fake_client(self, response: dict) -> PaddleOCRVLProvider:
        p = PaddleOCRVLProvider(downloads=None)
        client = FakeAsyncClient()
        client.response_payload = response
        p._client = client
        return p

    @pytest.mark.asyncio
    async def test_returns_normalized_text(self):
        # NFKC normalization: half-width katakana → full-width, trailing whitespace stripped
        response = {"choices": [{"message": {"content": "ｱｲｳ\n"}, "logprobs": None}]}
        p = self._provider_with_fake_client(response)
        text, conf = await p._infer_one(Image.new("RGB", (32, 32), "white"), (0, 0, 32, 32))
        assert text == "アイウ"
        assert conf == 1.0

    @pytest.mark.asyncio
    async def test_passes_image_and_prompt(self):
        response = {"choices": [{"message": {"content": "ok"}, "logprobs": None}]}
        p = self._provider_with_fake_client(response)
        await p._infer_one(Image.new("RGB", (16, 16), "white"), (0, 0, 16, 16))
        url, body = p._client.posts[0]
        assert "/v1/chat/completions" in url
        msg = body["messages"][0]
        assert msg["content"][0]["type"] == "image_url"
        assert msg["content"][0]["image_url"]["url"].startswith("data:image/png;base64,")
        assert msg["content"][1] == {"type": "text", "text": p.PROMPT}
        assert body["temperature"] == 0.0
        assert body["max_tokens"] == p.MAX_TOKENS
        assert body["logprobs"] is True

    @pytest.mark.asyncio
    async def test_empty_response_is_empty_zero(self):
        response = {"choices": [{"message": {"content": "  \n "}, "logprobs": None}]}
        p = self._provider_with_fake_client(response)
        text, conf = await p._infer_one(Image.new("RGB", (16, 16), "white"), (0, 0, 16, 16))
        assert text == ""
        assert conf == 0.0

    @pytest.mark.asyncio
    async def test_runaway_output_is_dropped(self, caplog):
        runaway = "ぬ" * (PaddleOCRVLProvider.MAX_TOKENS * 4 + 10)
        response = {"choices": [{"message": {"content": runaway}, "logprobs": None}]}
        p = self._provider_with_fake_client(response)
        with caplog.at_level("WARNING"):
            text, conf = await p._infer_one(Image.new("RGB", (16, 16), "white"), (1, 2, 3, 4))
        assert text == ""
        assert conf == 0.0
        assert any("runaway" in r.message.lower() for r in caplog.records)

    @pytest.mark.asyncio
    async def test_confidence_from_logprobs(self):
        import math
        response = {
            "choices": [{
                "message": {"content": "test"},
                "logprobs": {"content": [
                    {"logprob": -0.1}, {"logprob": -0.3},
                ]},
            }],
        }
        p = self._provider_with_fake_client(response)
        text, conf = await p._infer_one(Image.new("RGB", (16, 16), "white"), (0, 0, 16, 16))
        assert text == "test"
        expected = (math.exp(-0.1) + math.exp(-0.3)) / 2
        assert conf == pytest.approx(expected, rel=1e-3)


def _png_bytes(w=200, h=200) -> bytes:
    import io as _io
    img = Image.new("RGB", (w, h), "white")
    buf = _io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class _SequencedClient(FakeAsyncClient):
    """FakeAsyncClient that returns canned responses or raises per post."""

    def __init__(self, sequence: list):
        super().__init__()
        self._sequence = list(sequence)

    async def post(self, url, json=None, **kwargs):
        self.posts.append((url, json))
        item = self._sequence.pop(0)
        if isinstance(item, Exception):
            raise item
        return _PostResponse(item)


class TestRecognize:
    @pytest.mark.asyncio
    async def test_alignment_length_matches_input(self):
        p = PaddleOCRVLProvider(downloads=None)
        client = FakeAsyncClient()
        client.response_payload = {"choices": [{"message": {"content": "x"}, "logprobs": None}]}
        p._client = client
        regions = [
            _region(RegionType.BUBBLE),
            _region(RegionType.CAPTION),
            _region(RegionType.BUBBLE),
        ]
        results = await p.recognize(_png_bytes(), regions)
        assert len(results) == 3

    @pytest.mark.asyncio
    async def test_mixed_types_only_skip_non_text_blocks(self):
        # Provider OCRs every TEXT block (incl. SFX). Only non-TEXT blocks skipped.
        p = PaddleOCRVLProvider(downloads=None)
        client = FakeAsyncClient()
        client.response_payload = {"choices": [{"message": {"content": "x"}, "logprobs": None}]}
        p._client = client
        regions = [
            _region(RegionType.BUBBLE, BlockType.TEXT),
            _region(RegionType.SFX, BlockType.TEXT),
            _region(RegionType.CAPTION, BlockType.TEXT),
            _region(RegionType.BUBBLE, BlockType.PICTURE),
        ]
        results = await p.recognize(_png_bytes(), regions)
        assert len(results) == 4
        assert results[0].text == "x"
        assert results[1].text == "x"  # SFX TEXT now OCRd
        assert results[2].text == "x"
        assert results[3].text == "" and results[3].confidence == 0.0  # PICTURE skipped
        # 3 TEXT blocks → 3 inference calls
        assert len(client.posts) == 3

    @pytest.mark.asyncio
    async def test_degenerate_crop_skipped(self):
        p = PaddleOCRVLProvider(downloads=None)
        client = FakeAsyncClient()
        client.response_payload = {"choices": [{"message": {"content": "x"}, "logprobs": None}]}
        p._client = client
        # bbox at corner with 1px size; padding clamps at 0, giving 5x5 crop (<8 MIN_CROP_PX)
        tiny = _region(bbox=(0, 0, 1, 1))
        results = await p.recognize(_png_bytes(), [tiny])
        assert results[0].text == "" and results[0].confidence == 0.0
        assert len(client.posts) == 0

    @pytest.mark.asyncio
    async def test_per_region_exception_isolated(self, caplog):
        p = PaddleOCRVLProvider(downloads=None)
        seq_client = _SequencedClient([
            {"choices": [{"message": {"content": "first"}, "logprobs": None}]},
            RuntimeError("boom"),
            {"choices": [{"message": {"content": "third"}, "logprobs": None}]},
        ])
        p._client = seq_client
        regions = [_region(), _region(), _region()]
        with caplog.at_level("WARNING"):
            results = await p.recognize(_png_bytes(), regions)
        assert results[0].text == "first"
        assert results[1].text == "" and results[1].confidence == 0.0
        assert results[2].text == "third"
        assert any("ocr failed" in r.message.lower() for r in caplog.records)

    @pytest.mark.asyncio
    async def test_progress_emits_per_region_fractions(self):
        p = PaddleOCRVLProvider(downloads=None)
        client = FakeAsyncClient()
        client.response_payload = {"choices": [{"message": {"content": "hi"}, "logprobs": None}]}
        p._client = client

        regions = [
            _region(bbox=(10.0 + i * 100, 10.0, 90.0 + i * 100, 100.0))
            for i in range(3)
        ]
        events: list[tuple[float, str]] = []

        await p.recognize(
            _png_bytes(400, 300),
            regions,
            progress=lambda f, m: events.append((f, m)),
        )

        fractions = [round(f, 6) for f, _ in events]
        assert fractions[-1] == 1.0
        assert fractions == sorted(fractions)
        assert len(events) == 3
        for i, (frac, msg) in enumerate(events):
            assert msg == f"reading text {i + 1} of 3"
