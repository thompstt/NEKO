"""RT-DETR ONNX detection provider."""
from __future__ import annotations

import asyncio
import io
import logging

import numpy as np

log = logging.getLogger(__name__)
from PIL import Image

from neko.core.enums import PipelineStage, ResourceType, RegionType, BlockType
from neko.core.models import DetectionResult, TextRegion
from neko.providers.base import DetectorProvider, ProgressCallback
from neko.runtime.download_manager import DownloadManager
from neko.runtime.perf import gpu_peak, phase

CLASS_MAP: dict[int, tuple[RegionType, BlockType]] = {
    0: (RegionType.BUBBLE, BlockType.TEXT),
    1: (RegionType.CAPTION, BlockType.TEXT),
    2: (RegionType.SFX, BlockType.TEXT),
}

INPUT_SIZE = 640
IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
MIN_BOX_SIZE = 5


class RTDETRDetector(DetectorProvider):
    name = "rtdetr-comic"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.GPU

    HF_REPO = "ogkalu/comic-text-and-bubble-detector"
    HF_FILE = "detector.onnx"
    HF_REPOS = [HF_REPO]

    def __init__(
        self,
        downloads: DownloadManager | None,
        confidence: float = 0.5,
        onnx_providers: list[str] | None = None,
    ):
        self._downloads = downloads
        self._session = None
        self._confidence = confidence
        self._onnx_providers = onnx_providers

    async def load(self, progress_callback=None) -> None:
        import onnxruntime as ort

        model_path = await self._downloads.ensure(self.HF_REPO, self.HF_FILE)
        providers = self._onnx_providers or ["CPUExecutionProvider"]

        self._session = ort.InferenceSession(
            str(model_path), providers=providers,
        )
        self._output_names = [o.name for o in self._session.get_outputs()]

    async def unload(self) -> None:
        self._session = None

    @property
    def is_loaded(self) -> bool:
        return self._session is not None

    async def detect(
        self,
        image: bytes,
        *,
        progress: ProgressCallback | None = None,
    ) -> DetectionResult:
        async with phase("preprocess"):
            pil_img = Image.open(io.BytesIO(image)).convert("RGB")
            if progress:
                progress(0.05, "preprocess")
            orig_w, orig_h = pil_img.size
            input_tensor = self._preprocess(pil_img)
            orig_sizes = np.array([[orig_w, orig_h]], dtype=np.int64)

        async with phase("inference"), gpu_peak():
            # Offload the synchronous ONNX inference to a thread so the event
            # loop stays responsive (cancel POSTs, SSE writes, etc.).
            raw_outputs = await asyncio.to_thread(
                self._session.run,
                None,
                {"images": input_tensor, "orig_target_sizes": orig_sizes},
            )
        if progress:
            progress(0.40, "forward")

        async with phase("postprocess"):
            output_map = dict(zip(self._output_names, raw_outputs))
            labels = output_map.get("labels", raw_outputs[0])[0].astype(np.int64)
            boxes = output_map.get("boxes", raw_outputs[1])[0].astype(np.float32)
            scores = output_map.get("scores", raw_outputs[2])[0].astype(np.float32)
            regions = self._postprocess(boxes, scores, labels, orig_w, orig_h)
        if progress:
            progress(1.0, "postprocess")

        return DetectionResult(
            regions=regions,
            mask=None,
            metadata={"model": self.HF_REPO, "raw_count": len(scores)},
        )

    def _preprocess(self, pil_img: Image.Image) -> np.ndarray:
        resized = pil_img.resize((INPUT_SIZE, INPUT_SIZE), Image.BILINEAR)
        arr = np.array(resized, dtype=np.float32) / 255.0
        arr = (arr - IMAGENET_MEAN) / IMAGENET_STD
        arr = arr.transpose(2, 0, 1)
        return np.expand_dims(arr, axis=0)

    def _postprocess(
        self,
        boxes: np.ndarray,
        scores: np.ndarray,
        labels: np.ndarray,
        img_w: int = 0,
        img_h: int = 0,
    ) -> list[TextRegion]:
        regions: list[TextRegion] = []
        for i in range(len(scores)):
            if scores[i] < self._confidence:
                continue

            class_id = int(labels[i])
            mapping = CLASS_MAP.get(class_id)
            if mapping is None:
                continue

            region_type, block_type = mapping
            x0, y0, x1, y1 = boxes[i]

            if img_w > 0 and img_h > 0:
                x0 = max(0.0, min(float(x0), float(img_w)))
                y0 = max(0.0, min(float(y0), float(img_h)))
                x1 = max(0.0, min(float(x1), float(img_w)))
                y1 = max(0.0, min(float(y1), float(img_h)))

            w = x1 - x0
            h = y1 - y0
            if w < MIN_BOX_SIZE or h < MIN_BOX_SIZE:
                continue

            regions.append(TextRegion(
                bounding_box=(
                    float(x0), float(y0), float(x1), float(y1),
                ),
                region_type=region_type,
                block_type=block_type,
                confidence=float(scores[i]),
            ))

        return regions
