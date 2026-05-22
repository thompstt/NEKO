"""Comic Text Detector segmentation provider (UNet mask)."""
from __future__ import annotations

import asyncio
import io
import logging

import numpy as np
from PIL import Image

from neko.core.enums import PipelineStage, ResourceType
from neko.providers.base import SegmenterProvider, ProgressCallback
from neko.runtime.download_manager import DownloadManager
from neko.runtime.perf import gpu_peak, phase

log = logging.getLogger(__name__)

INPUT_SIZE = 1024
BINARY_THRESHOLD = 60  # out of 255; ~0.235 probability
DILATION_RADIUS = 3


class CTDSegmenter(SegmenterProvider):
    name = "ctd-segmenter"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.GPU
    role = "segmenter"

    HF_REPO = "mayocream/comic-text-detector-onnx"
    HF_FILE = "comic-text-detector.onnx"
    HF_REPOS = [HF_REPO]

    def __init__(
        self,
        downloads: DownloadManager | None,
        onnx_providers: list[str] | None = None,
        provider_options: list[dict] | None = None,
        tiled: bool = False,
        tile_overlap: int = 0,
    ):
        self._downloads = downloads
        self._session = None
        self._onnx_providers = onnx_providers
        self._provider_options = provider_options
        self._tiled = tiled
        self._tile_overlap = tile_overlap

    async def load(self, progress_callback=None) -> None:
        import onnxruntime as ort

        model_path = await self._downloads.ensure(self.HF_REPO, self.HF_FILE)
        providers = self._onnx_providers or ["CPUExecutionProvider"]
        sess_options = ort.SessionOptions()
        # CoreML EP emits chatty native warnings during graph partitioning;
        # quiet them at the session level. Inference errors stay visible
        # because they're at ERROR severity.
        sess_options.log_severity_level = 3
        self._session = ort.InferenceSession(
            str(model_path),
            sess_options=sess_options,
            providers=providers,
            provider_options=self._provider_options,
        )

    async def unload(self) -> None:
        self._session = None

    @property
    def is_loaded(self) -> bool:
        return self._session is not None

    async def segment(
        self,
        image: bytes,
        *,
        progress: ProgressCallback | None = None,
    ) -> np.ndarray:
        async with phase("preprocess"):
            pil_img = Image.open(io.BytesIO(image)).convert("RGB")
            input_name = self._session.get_inputs()[0].name

        if self._tiled:
            async with phase("inference"), gpu_peak():
                # Tiled inference runs many synchronous ONNX calls back-to-back.
                # Offload to a worker thread so cancel POSTs and SSE traffic
                # aren't starved while the loop iterates.
                prob = await asyncio.to_thread(
                    self._tiled_inference, pil_img, input_name, progress,
                )
            async with phase("postprocess"):
                return self._finalize_mask(prob)

        async with phase("preprocess"):
            orig_w, orig_h = pil_img.size
            input_tensor, resized_h, resized_w = self._preprocess(pil_img)

        async with phase("inference"), gpu_peak():
            # The model has 3 outputs (blk, seg, det); we only need 'seg' — the
            # text/bubble segmentation mask. Asking for it by name keeps us robust
            # to output ordering and ignores the irrelevant detections.
            seg_output = (await asyncio.to_thread(
                self._session.run, ["seg"], {input_name: input_tensor},
            ))[0]
        if progress:
            progress(0.5, "forward")

        async with phase("postprocess"):
            result = self._postprocess(seg_output, resized_h, resized_w, orig_h, orig_w)
        if progress:
            progress(1.0, "fused")
        return result

    def _tiled_inference(
        self,
        pil_img: Image.Image,
        input_name: str,
        progress: ProgressCallback | None = None,
    ) -> np.ndarray:
        """Run CTD on overlapping native-resolution 1024 tiles; max-pool fuse.

        Returns a page-sized uint8 probability map (0..255) ready for
        thresholding by ``_finalize_mask``.
        """
        page = np.array(pil_img)
        h, w, _ = page.shape

        xs = _tile_positions(w, INPUT_SIZE, self._tile_overlap)
        ys = _tile_positions(h, INPUT_SIZE, self._tile_overlap)
        n_tiles = len(xs) * len(ys)

        # Pad the page to (last_y + INPUT_SIZE) x (last_x + INPUT_SIZE) so
        # every tile is exactly INPUT_SIZE x INPUT_SIZE without bounds checks.
        pad_h = max(0, ys[-1] + INPUT_SIZE - h)
        pad_w = max(0, xs[-1] + INPUT_SIZE - w)
        if pad_h or pad_w:
            padded = np.zeros((h + pad_h, w + pad_w, 3), dtype=np.uint8)
            padded[:h, :w] = page
        else:
            padded = page

        prob = np.zeros((h, w), dtype=np.float32)
        i = 0
        for y in ys:
            for x in xs:
                tile = padded[y : y + INPUT_SIZE, x : x + INPUT_SIZE]
                arr = tile.astype(np.float32) / 255.0
                tensor = np.expand_dims(arr.transpose(2, 0, 1), axis=0)
                seg = self._session.run(["seg"], {input_name: tensor})[0][0, 0]
                seg = np.clip(seg, 0.0, 1.0)
                # Max-pool over overlaps: a glyph that's confident text in
                # any one tile should win at that pixel.
                ye = min(y + INPUT_SIZE, h)
                xe = min(x + INPUT_SIZE, w)
                prob[y:ye, x:xe] = np.maximum(
                    prob[y:ye, x:xe], seg[: ye - y, : xe - x],
                )
                i += 1
                if progress:
                    progress(i / n_tiles, f"tile {i}/{n_tiles}")

        return (prob * 255).astype(np.uint8)

    def _finalize_mask(self, prob_u8: np.ndarray) -> np.ndarray:
        """Apply threshold + dilation to a page-sized uint8 probability map."""
        result = np.where(prob_u8 > BINARY_THRESHOLD, np.uint8(255), np.uint8(0))
        if DILATION_RADIUS > 0:
            result = self._dilate(result, DILATION_RADIUS)
        return result

    def _preprocess(self, pil_img: Image.Image) -> tuple[np.ndarray, int, int]:
        orig_w, orig_h = pil_img.size

        if orig_w >= orig_h:
            resized_w = INPUT_SIZE
            resized_h = int(INPUT_SIZE * orig_h / orig_w)
        else:
            resized_h = INPUT_SIZE
            resized_w = int(INPUT_SIZE * orig_w / orig_h)

        resized = pil_img.resize((resized_w, resized_h), Image.BILINEAR)
        arr = np.array(resized, dtype=np.float32) / 255.0
        arr = arr.transpose(2, 0, 1)  # HWC -> CHW

        padded = np.zeros((3, INPUT_SIZE, INPUT_SIZE), dtype=np.float32)
        padded[:, :resized_h, :resized_w] = arr

        return np.expand_dims(padded, axis=0), resized_h, resized_w

    def _postprocess(
        self,
        raw: np.ndarray,
        resized_h: int,
        resized_w: int,
        orig_h: int,
        orig_w: int,
    ) -> np.ndarray:
        mask = raw[0, 0]  # (INPUT_SIZE, INPUT_SIZE)

        # Crop padding
        mask = mask[:resized_h, :resized_w]

        # Resize to original dimensions
        mask_img = Image.fromarray((np.clip(mask, 0, 1) * 255).astype(np.uint8), mode="L")
        mask_img = mask_img.resize((orig_w, orig_h), Image.NEAREST)
        result = np.array(mask_img)

        return self._finalize_mask(result)

    @staticmethod
    def _dilate(mask: np.ndarray, radius: int) -> np.ndarray:
        h, w = mask.shape
        output = mask.copy()
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                if abs(dy) + abs(dx) > radius:
                    continue
                shifted = np.zeros_like(mask)
                src_y0 = max(0, -dy)
                src_y1 = min(h, h - dy)
                dst_y0 = max(0, dy)
                dst_y1 = min(h, h + dy)
                src_x0 = max(0, -dx)
                src_x1 = min(w, w - dx)
                dst_x0 = max(0, dx)
                dst_x1 = min(w, w + dx)
                shifted[dst_y0:dst_y1, dst_x0:dst_x1] = mask[src_y0:src_y1, src_x0:src_x1]
                output = np.maximum(output, shifted)
        return output


def _tile_positions(dim: int, tile: int, overlap: int) -> list[int]:
    """Return 1D tile starting positions covering ``dim`` with tiles of width
    ``tile`` and at least ``overlap`` shared pixels between adjacent tiles.

    The final tile is always flush against the far edge so the page is fully
    covered without zero-padding bias bleeding into edge content.
    """
    if overlap >= tile:
        raise ValueError(
            f"overlap ({overlap}) must be less than tile ({tile})"
        )
    if dim <= tile:
        return [0]
    step = tile - overlap
    positions = list(range(0, dim - tile + 1, step))
    if positions[-1] + tile < dim:
        positions.append(dim - tile)
    return positions
