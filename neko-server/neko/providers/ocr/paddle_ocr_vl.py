"""PaddleOCR-VL-1.5 OCR provider using a subprocess llama-server."""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import platform
import socket
import unicodedata
from typing import Any

import httpx
from PIL import Image

from neko.core.enums import BlockType, PipelineStage, RegionType, ResourceType
from neko.core.models import RecognizedText, TextRegion
from neko.providers.base import OCRProvider
from neko.runtime.model_manager import ModelManager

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

    Returns -1 (all layers on GPU) on Apple Silicon and on non-macOS
    hosts, 0 (CPU only) on Intel Macs.
    """
    if platform.system() == "Darwin" and platform.machine() != "arm64":
        return 0
    return -1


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


class PaddleOCRVLProvider(OCRProvider):
    name = "paddleocr-vl"
    stage = PipelineStage.OCR
    resource_type = ResourceType.GPU

    HF_REPO_MODEL = "PaddlePaddle/PaddleOCR-VL-1.5-GGUF"
    HF_FILE_MODEL = "PaddleOCR-VL-1.5.gguf"
    HF_FILE_MMPROJ = "PaddleOCR-VL-1.5-mmproj.gguf"

    PROMPT = "OCR:"
    MAX_TOKENS = 512
    CROP_PAD_PX = 4
    MIN_CROP_PX = 8

    SERVER_HOST = "127.0.0.1"
    SERVER_STARTUP_TIMEOUT_S = 60.0
    SERVER_REQUEST_TIMEOUT_S = 60.0

    def __init__(self, model_manager: ModelManager | None) -> None:
        self._model_manager = model_manager
        self._proc: asyncio.subprocess.Process | None = None
        self._client: httpx.AsyncClient | None = None
        self._port: int | None = None

    async def load(self, progress_callback=None) -> None:
        def _progress(frac: float, msg: str) -> None:
            if progress_callback:
                progress_callback(frac, msg)

        _progress(0.0, "Downloading PaddleOCR-VL main model")
        model_path = await self._model_manager.ensure_model(
            self.HF_REPO_MODEL, self.HF_FILE_MODEL,
            progress=lambda f, m: _progress(f * 0.45, m),
        )

        _progress(0.45, "Downloading PaddleOCR-VL mmproj")
        mmproj_path = await self._model_manager.ensure_model(
            self.HF_REPO_MODEL, self.HF_FILE_MMPROJ,
            progress=lambda f, m: _progress(0.45 + f * 0.4, m),
        )

        _progress(0.85, "Starting llama-server")
        port = _pick_free_port(self.SERVER_HOST)
        n_gpu_layers = _default_n_gpu_layers()
        log.info(
            "PaddleOCR-VL: starting llama-server with n_gpu_layers=%d (host: %s %s)",
            n_gpu_layers, platform.system(), platform.machine(),
        )
        argv = [
            "python", "-m", "llama_cpp.server",
            "--model", str(model_path),
            "--clip_model_path", str(mmproj_path),
            "--host", self.SERVER_HOST,
            "--port", str(port),
            "--n_gpu_layers", str(n_gpu_layers),
            "--n_ctx", "4096",
        ]
        # Inherit parent stdio: llama_cpp.server writes model-load progress
        # to stderr. With PIPE we'd have to drain it, or the OS pipe buffer
        # (~64KB on macOS) fills and the subprocess deadlocks before binding
        # the port — which surfaces as ConnectError during the readiness
        # poll. Inheriting stdio also lets the user see llama-server output
        # in the same console as uvicorn, which is invaluable for diagnosing
        # model-load failures.
        try:
            self._proc = await asyncio.create_subprocess_exec(*argv)
        except FileNotFoundError as exc:
            raise RuntimeError(
                "Could not launch llama-server. Run "
                "`python scripts/setup_llama_cpp.py` to install llama-cpp-python "
                "for this host."
            ) from exc
        self._port = port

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
                    # llama_cpp.server has no /health endpoint; /v1/models
                    # responds as soon as FastAPI is up and is the cheapest
                    # liveness probe.
                    resp = await health_client.get("/v1/models")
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
            self._proc = None
            self._port = None
            raise RuntimeError(
                f"llama-server did not become healthy within {self.SERVER_STARTUP_TIMEOUT_S}s"
                + (f": {last_error}" if last_error else "")
            )

        self._client = httpx.AsyncClient(
            base_url=f"http://{self.SERVER_HOST}:{port}",
            timeout=self.SERVER_REQUEST_TIMEOUT_S,
        )

        try:
            import llama_cpp
            if hasattr(llama_cpp, "llama_supports_gpu_offload"):
                if not llama_cpp.llama_supports_gpu_offload():
                    log.info("PaddleOCR-VL running on CPU (no GPU backend compiled in)")
        except Exception:
            pass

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
        return region.block_type == BlockType.TEXT and region.region_type in {
            RegionType.BUBBLE, RegionType.CAPTION,
        }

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
        buf = io.BytesIO()
        crop.save(buf, format="PNG")
        data_uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

        resp = await self._client.post(
            "/v1/chat/completions",
            json={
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
            },
        )
        resp.raise_for_status()
        body = resp.json()
        choice = body["choices"][0]
        raw = choice["message"]["content"] or ""
        text = unicodedata.normalize("NFKC", raw).strip()
        if not text:
            return "", 0.0
        if len(text) > self.MAX_TOKENS * 4:
            log.warning("OCR runaway output (len=%d) at region %s", len(text), bbox)
            return "", 0.0
        return text, _mean_token_prob(choice.get("logprobs"))

    async def recognize(self, image: bytes, regions: list[TextRegion]) -> list[RecognizedText]:
        pil_img = Image.open(io.BytesIO(image)).convert("RGB")
        img_w, img_h = pil_img.size

        results: list[RecognizedText] = []
        for region in regions:
            if not self._should_ocr(region):
                results.append(RecognizedText(region=region, text="", confidence=0.0))
                continue

            crop = self._crop_with_padding(pil_img, region, img_w, img_h)
            if min(crop.size) < self.MIN_CROP_PX:
                results.append(RecognizedText(region=region, text="", confidence=0.0))
                continue

            try:
                text, conf = await self._infer_one(crop, region.bounding_box)
            except Exception as exc:
                log.warning("OCR failed for region %s: %s", region.bounding_box, exc)
                text, conf = "", 0.0

            results.append(RecognizedText(region=region, text=text, confidence=conf))

        return results
