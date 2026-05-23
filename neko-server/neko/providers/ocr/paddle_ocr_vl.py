"""PaddleOCR-VL-1.5 OCR provider using a subprocess llama-server."""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import platform
import socket
import time
import unicodedata
from typing import Any

import httpx
from PIL import Image

from neko.core.enums import BlockType, PipelineStage, RegionType, ResourceType
from neko.core.models import RecognizedText, TextRegion
from neko.providers.base import OCRProvider
from neko.runtime.download_manager import DownloadManager
from neko.runtime.perf import current_recorder, phase

log = logging.getLogger(__name__)


def _mean_token_prob(logprobs: dict | None) -> float:
    """Mean per-token probability from a chat-completion logprobs payload.

    Returns 1.0 if logprobs are missing or empty so callers don't accidentally
    flag a fine response as zero-confidence.
    """
    if not logprobs:
        return 1.0
    tokens = logprobs.get("content") or []
    if not tokens:
        return 1.0
    import math
    values = [math.exp(t["logprob"]) for t in tokens if "logprob" in t]
    if not values:
        return 1.0
    mean = sum(values) / len(values)
    return max(0.0, min(1.0, mean))


def _default_n_gpu_layers() -> int:
    """Choose how many transformer layers to offload to GPU.

    PaddleOCR-VL-1.5 weights are bf16. On macOS, the Metal backend's bf16
    matrix-vector kernels (e.g. kernel_mul_mv_bf16_f32_4) require GPU
    `simdgroup matrix mul` support, which only Apple Silicon GPUs have.
    On Intel Macs with AMD/Intel GPUs the kernel fails to compile and
    the llama-server subprocess crashes on the first inference call.
    Force CPU on those hosts.

    Returns 999 (all layers on GPU) on Apple Silicon and on non-macOS
    hosts, 0 (CPU only) on Intel Macs. ``llama-server`` treats any value
    >= n_layers as "offload everything"; 999 is the idiomatic sentinel.
    """
    if platform.system() == "Darwin" and platform.machine() != "arm64":
        return 0
    return 999


def _pick_free_port(host: str) -> int:
    """Ask the kernel for a free TCP port on *host*, then release it.

    Race-tolerant in practice: the port may be claimed by another process
    between this call and llama-server's bind. On a single-host deployment
    that's rare; if it happens the subprocess will fail loudly to bind and
    load() surfaces the failure as RuntimeError.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return s.getsockname()[1]


async def _drain_subprocess(proc: asyncio.subprocess.Process, *, label: str) -> None:
    """Continuously read proc.stdout to prevent the OS pipe buffer (~64KB on
    macOS) from filling and deadlocking the subprocess. Each line is logged
    at DEBUG to ``neko.subprocess.<label>`` — filtered out in default mode
    by the Rich handler, surfaced in verbose mode.
    """
    sublog = logging.getLogger(f"neko.subprocess.{label}")
    assert proc.stdout is not None
    while True:
        raw = await proc.stdout.readline()
        if not raw:
            break
        line = raw.decode("utf-8", errors="replace").rstrip()
        if line:
            sublog.debug("[%s] %s", label, line)


class PaddleOCRVLProvider(OCRProvider):
    name = "paddleocr-vl"
    stage = PipelineStage.OCR
    resource_type = ResourceType.GPU

    HF_REPO_MODEL = "PaddlePaddle/PaddleOCR-VL-1.5-GGUF"
    HF_FILE_MODEL = "PaddleOCR-VL-1.5.gguf"
    HF_FILE_MMPROJ = "PaddleOCR-VL-1.5-mmproj.gguf"
    HF_REPOS = [HF_REPO_MODEL]

    PROMPT = "OCR:"
    MAX_TOKENS = 512
    CROP_PAD_PX = 4
    MIN_CROP_PX = 8

    SERVER_HOST = "127.0.0.1"
    SERVER_STARTUP_TIMEOUT_S = 60.0
    SERVER_REQUEST_TIMEOUT_S = 60.0

    def __init__(self, downloads: DownloadManager | None) -> None:
        self._downloads = downloads
        self._proc: asyncio.subprocess.Process | None = None
        self._client: httpx.AsyncClient | None = None
        self._port: int | None = None
        self._drain_task: asyncio.Task | None = None

    async def load(self, progress_callback=None) -> None:
        def _progress(frac: float, msg: str) -> None:
            if progress_callback:
                progress_callback(frac, msg)

        _progress(0.0, "Downloading PaddleOCR-VL main model")
        model_path = await self._downloads.ensure(self.HF_REPO_MODEL, self.HF_FILE_MODEL)

        _progress(0.45, "Downloading PaddleOCR-VL mmproj")
        mmproj_path = await self._downloads.ensure(self.HF_REPO_MODEL, self.HF_FILE_MMPROJ)

        _progress(0.85, "Starting llama-server")
        port = _pick_free_port(self.SERVER_HOST)
        n_gpu_layers = _default_n_gpu_layers()
        log.info(
            "PaddleOCR-VL: starting llama-server with n_gpu_layers=%d (host: %s %s)",
            n_gpu_layers, platform.system(), platform.machine(),
        )
        argv = [
            "llama-server",
            "--model", str(model_path),
            "--mmproj", str(mmproj_path),
            "--host", self.SERVER_HOST,
            "--port", str(port),
            "-ngl", str(n_gpu_layers),
            "-c", "4096",
            # Single inference slot. ``llama-server`` defaults to 4 parallel
            # slots and splits the ``-c`` budget across them — each slot would
            # only see 1024 tokens, not enough for image (~900 tokens) + prompt
            # + output. We issue one request at a time anyway; future
            # ``asyncio.gather`` would bump this alongside ``-c``.
            "-np", "1",
        ]
        # Pipe stdout/stderr and continuously drain via _drain_subprocess.
        # llama-server writes model-load progress to stderr, and the OS pipe
        # buffer (~64KB on macOS) fills quickly during model load — without
        # an active reader the subprocess deadlocks before binding the port.
        # The drain task forwards each line to a ``neko.subprocess.<label>``
        # logger at DEBUG so the Rich handler can filter it out by default
        # and surface it in verbose mode.
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(
                "Could not launch llama-server. On macOS run `brew install llama.cpp`. "
                "For other platforms see `python scripts/setup_llama_cpp.py`."
            ) from exc
        self._port = port
        self._drain_task = asyncio.create_task(
            _drain_subprocess(self._proc, label="ocr-server")
        )

        health_client = httpx.AsyncClient(
            base_url=f"http://{self.SERVER_HOST}:{port}",
            timeout=5.0,
        )
        deadline = asyncio.get_event_loop().time() + self.SERVER_STARTUP_TIMEOUT_S
        ready = False
        last_error: str | None = None
        try:
            while asyncio.get_event_loop().time() < deadline:
                if self._proc.returncode is not None:
                    last_error = f"llama-server exited early (code={self._proc.returncode})"
                    break
                try:
                    # llama-server returns {"status":"ok"} on /health as soon
                    # as the model + mmproj are fully loaded — earliest
                    # reliable liveness signal.
                    resp = await health_client.get("/health")
                    if resp.status_code == 200:
                        ready = True
                        break
                except Exception as exc:
                    last_error = repr(exc)
                await asyncio.sleep(0.25)
        finally:
            await health_client.aclose()

        if not ready:
            if self._proc and self._proc.returncode is None:
                self._proc.terminate()
                try:
                    await asyncio.wait_for(self._proc.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    self._proc.kill()
                    await self._proc.wait()
            if self._drain_task is not None:
                try:
                    await asyncio.wait_for(self._drain_task, timeout=2.0)
                except asyncio.TimeoutError:
                    self._drain_task.cancel()
                    try:
                        await self._drain_task
                    except (asyncio.CancelledError, Exception):
                        pass
                self._drain_task = None
            self._proc = None
            self._port = None
            raise RuntimeError(
                f"llama-server did not become healthy within {self.SERVER_STARTUP_TIMEOUT_S}s"
                + (f": {last_error}" if last_error else "")
            )

        log.info("ocr-server ready (port=%d)", port)
        self._client = httpx.AsyncClient(
            base_url=f"http://{self.SERVER_HOST}:{port}",
            timeout=self.SERVER_REQUEST_TIMEOUT_S,
        )

        _progress(1.0, "PaddleOCR-VL ready")

    async def unload(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        if self._proc is not None and self._proc.returncode is None:
            self._proc.terminate()
            try:
                await asyncio.wait_for(self._proc.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                self._proc.kill()
                await self._proc.wait()
        if self._drain_task is not None:
            try:
                await asyncio.wait_for(self._drain_task, timeout=2.0)
            except asyncio.TimeoutError:
                self._drain_task.cancel()
                try:
                    await self._drain_task
                except (asyncio.CancelledError, Exception):
                    pass
            self._drain_task = None
        self._proc = None
        self._port = None

    @property
    def is_loaded(self) -> bool:
        return (
            self._proc is not None
            and self._proc.returncode is None
            and self._client is not None
        )

    def _should_ocr(self, region: TextRegion) -> bool:
        # Region-type routing is the scheduler's job. Here we only sanity-check
        # that the block is text content (not e.g. PICTURE / RULER).
        return region.block_type == BlockType.TEXT

    def _crop_with_padding(
        self,
        pil_img: Image.Image,
        region: TextRegion,
        img_w: int,
        img_h: int,
    ) -> Image.Image:
        x0, y0, x1, y1 = region.bounding_box
        pad = self.CROP_PAD_PX
        x0 = max(0, int(x0) - pad)
        y0 = max(0, int(y0) - pad)
        x1 = min(img_w, int(x1) + pad)
        y1 = min(img_h, int(y1) + pad)
        return pil_img.crop((x0, y0, x1, y1))

    async def _infer_one(
        self,
        crop: Image.Image,
        bbox: tuple[float, float, float, float],
    ) -> tuple[str, float]:
        async with phase("preprocess"):
            buf = io.BytesIO()
            crop.save(buf, format="PNG")
            data_uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
            payload = {
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": data_uri}},
                        {"type": "text", "text": self.PROMPT},
                    ],
                }],
                "temperature": 0.0,
                "max_tokens": self.MAX_TOKENS,
                "logprobs": True,
            }

        async with phase("inference"):
            http_start = time.perf_counter()
            resp = await self._client.post("/v1/chat/completions", json=payload)
            resp.raise_for_status()
            http_ms = (time.perf_counter() - http_start) * 1000.0
            rec = current_recorder()
            if rec is not None:
                rec.extras["http_ms"] = rec.extras.get("http_ms", 0.0) + http_ms
            body = resp.json()

        async with phase("postprocess"):
            choice = body["choices"][0]
            raw = choice["message"]["content"] or ""
            text = unicodedata.normalize("NFKC", raw).strip()
            if not text:
                return "", 0.0
            if len(text) > self.MAX_TOKENS * 4:
                log.warning("OCR runaway output (len=%d) at region %s", len(text), bbox)
                return "", 0.0
            return text, _mean_token_prob(choice.get("logprobs"))

    async def recognize(
        self,
        image: bytes,
        regions: list[TextRegion],
        *,
        progress=None,
    ) -> list[RecognizedText]:
        pil_img = Image.open(io.BytesIO(image)).convert("RGB")
        img_w, img_h = pil_img.size

        total = len(regions)
        regions_processed = 0
        results: list[RecognizedText] = []
        for i, region in enumerate(regions):
            if not self._should_ocr(region):
                results.append(RecognizedText(region=region, text="", confidence=0.0))
                if progress and total:
                    progress((i + 1) / total, f"reading text {i + 1} of {total}")
                continue

            crop = self._crop_with_padding(pil_img, region, img_w, img_h)
            if min(crop.size) < self.MIN_CROP_PX:
                results.append(RecognizedText(region=region, text="", confidence=0.0))
                if progress and total:
                    progress((i + 1) / total, f"reading text {i + 1} of {total}")
                continue

            try:
                text, conf = await self._infer_one(crop, region.bounding_box)
                regions_processed += 1
            except Exception as exc:
                log.warning("OCR failed for region %s: %s", region.bounding_box, exc)
                text, conf = "", 0.0

            results.append(RecognizedText(region=region, text=text, confidence=conf))

            if progress and total:
                progress((i + 1) / total, f"reading text {i + 1} of {total}")

        rec = current_recorder()
        if rec is not None:
            rec.record_extra("regions_processed", regions_processed)

        return results
