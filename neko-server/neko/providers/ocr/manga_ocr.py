"""manga-ocr OCR provider using ONNX runtime via optimum.

A fast, CPU-friendly alternative to PaddleOCR-VL when the input is plain
Japanese manga bubble text. The model is ``kha-white/manga-ocr-base``
(a ~110M-param ViT encoder + GPT-2-style decoder VisionEncoderDecoder,
purpose-built for manga). We use the community-published ONNX export at
``onnx-community/manga-ocr-base-ONNX`` so we don't have to wrestle with
the PyTorch torch.load CVE gate on hosts stuck below torch 2.6.
"""
from __future__ import annotations

import asyncio
import io
import logging
from typing import Any

from PIL import Image

from neko.core.enums import BlockType, PipelineStage, RegionType, ResourceType
from neko.core.models import RecognizedText, TextRegion
from neko.providers.base import OCRProvider
from neko.runtime.download_manager import DownloadManager
from neko.runtime.perf import current_recorder, gpu_peak, phase

log = logging.getLogger(__name__)


class MangaOcrProvider(OCRProvider):
    name = "manga-ocr"
    stage = PipelineStage.OCR
    resource_type = ResourceType.CPU

    # ONNX-exported encoder + decoder (no torch checkpoint involved).
    HF_REPO_ONNX = "onnx-community/manga-ocr-base-ONNX"
    HF_FILE_ENCODER = "onnx/encoder_model.onnx"
    HF_FILE_DECODER = "onnx/decoder_model.onnx"
    HF_FILE_PROCESSOR = "preprocessor_config.json"
    HF_FILE_GEN_CONFIG = "generation_config.json"
    HF_FILE_ONNX_CONFIG = "config.json"

    # Tokenizer + base model card — text-only JSON/vocab files, no torch
    # weights, so safe to fetch regardless of torch version on the host.
    HF_REPO_TOKENIZER = "kha-white/manga-ocr-base"
    HF_FILE_VOCAB = "vocab.txt"
    HF_FILE_TOKENIZER_CFG = "tokenizer_config.json"
    HF_FILE_SPECIAL_TOKENS = "special_tokens_map.json"

    HF_REPOS = [HF_REPO_ONNX, HF_REPO_TOKENIZER]

    CROP_PAD_PX = 4
    MIN_CROP_PX = 8
    MAX_LENGTH = 300  # matches the published generation_config.json default
    BATCH_SIZE = 8

    def __init__(self, downloads: DownloadManager | None, onnx_providers: list[str] | None = None) -> None:
        self._downloads = downloads
        self._onnx_providers = onnx_providers
        self._model: Any = None
        self._tokenizer: Any = None
        self._processor: Any = None

    async def load(self, progress_callback=None) -> None:
        def _progress(frac: float, msg: str) -> None:
            if progress_callback:
                progress_callback(frac, msg)

        # Fetch each required file via DownloadManager so the UI gets SSE
        # progress events alongside the other model downloads. We don't
        # need the returned paths individually — optimum will resolve them
        # by repo id once they're in the HF cache.
        _progress(0.0, "Downloading manga-ocr ONNX encoder")
        encoder_path = await self._downloads.ensure(self.HF_REPO_ONNX, self.HF_FILE_ENCODER)
        _progress(0.35, "Downloading manga-ocr ONNX decoder")
        await self._downloads.ensure(self.HF_REPO_ONNX, self.HF_FILE_DECODER)
        _progress(0.65, "Downloading manga-ocr config files")
        for fn in (self.HF_FILE_PROCESSOR, self.HF_FILE_GEN_CONFIG, self.HF_FILE_ONNX_CONFIG):
            await self._downloads.ensure(self.HF_REPO_ONNX, fn)
        for fn in (self.HF_FILE_VOCAB, self.HF_FILE_TOKENIZER_CFG, self.HF_FILE_SPECIAL_TOKENS):
            await self._downloads.ensure(self.HF_REPO_TOKENIZER, fn)

        _progress(0.85, "Loading manga-ocr ONNX session")
        # Imports are deferred so the worktree's test suite (which doesn't
        # need real OCR) can import this module without optimum installed.
        from optimum.onnxruntime import ORTModelForVision2Seq
        from transformers import AutoTokenizer, AutoImageProcessor

        def _load() -> tuple[Any, Any, Any]:
            providers = self._onnx_providers or ["CPUExecutionProvider"]
            model = ORTModelForVision2Seq.from_pretrained(
                self.HF_REPO_ONNX,
                subfolder="onnx",
                encoder_file_name="encoder_model.onnx",
                decoder_file_name="decoder_model.onnx",
                use_cache=False,
                providers=providers,
            )
            tokenizer = AutoTokenizer.from_pretrained(self.HF_REPO_TOKENIZER)
            processor = AutoImageProcessor.from_pretrained(self.HF_REPO_ONNX)
            return model, tokenizer, processor

        self._model, self._tokenizer, self._processor = await asyncio.to_thread(_load)
        _progress(1.0, "manga-ocr ready")

    async def unload(self) -> None:
        self._model = None
        self._tokenizer = None
        self._processor = None

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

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

    def _infer_batch(self, crops: list[Image.Image]) -> list[str]:
        """Synchronous batched OCR. Caller wraps in asyncio.to_thread."""
        pixel_values = self._processor(images=crops, return_tensors="pt").pixel_values
        ids = self._model.generate(pixel_values=pixel_values, max_length=self.MAX_LENGTH)
        texts = self._tokenizer.batch_decode(ids, skip_special_tokens=True)
        return [t.replace(" ", "").strip() for t in texts]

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
        results: list[RecognizedText] = [
            RecognizedText(region=r, text="", confidence=0.0) for r in regions
        ]

        async with phase("preprocess"):
            crop_indices: list[int] = []
            crops: list[Image.Image] = []
            for i, region in enumerate(regions):
                if not self._should_ocr(region):
                    continue
                crop = self._crop_with_padding(pil_img, region, img_w, img_h)
                if min(crop.size) < self.MIN_CROP_PX:
                    continue
                crop_indices.append(i)
                crops.append(crop)

        if progress:
            progress(0.05, f"reading {len(crops)} regions...")

        if crops:
            all_texts: list[str] = []
            for chunk_start in range(0, len(crops), self.BATCH_SIZE):
                chunk = crops[chunk_start : chunk_start + self.BATCH_SIZE]
                try:
                    async with phase("inference"), gpu_peak():
                        texts = await asyncio.to_thread(self._infer_batch, chunk)
                except Exception as exc:
                    log.warning("manga-ocr batch failed: %s", exc)
                    texts = [""] * len(chunk)
                all_texts.extend(texts)
                if progress:
                    done = min(chunk_start + len(chunk), len(crops))
                    progress(done / len(crops), f"reading text {done} of {len(crops)}")

            async with phase("postprocess"):
                for idx, text in zip(crop_indices, all_texts):
                    confidence = 1.0 if text else 0.0
                    results[idx] = RecognizedText(
                        region=regions[idx], text=text, confidence=confidence,
                    )

        if progress:
            progress(1.0, f"read {len(crops)} regions")

        rec = current_recorder()
        if rec is not None:
            rec.record_extra("regions_processed", len(crops))

        return results
