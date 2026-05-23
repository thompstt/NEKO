from __future__ import annotations

import asyncio
import io
from typing import Any

import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from PIL import Image
from safetensors.torch import load_file

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion
from neko.providers.base import InpainterProvider
from neko.runtime.download_manager import DownloadManager
from neko.runtime.perf import current_recorder, gpu_peak, phase


# ---------------------------------------------------------------------------
# LaMa model architecture (copied from lama_manga.py)
# ---------------------------------------------------------------------------

class FourierUnit(nn.Module):
    def __init__(self, channels):
        super().__init__()
        self.conv_layer = nn.Conv2d(channels * 2, channels * 2, 1, bias=False)
        self.bn = nn.BatchNorm2d(channels * 2)

    def forward(self, x):
        B, C, H, W = x.shape
        ffted = torch.fft.rfft2(x, norm="ortho")
        ffted = torch.stack([ffted.real, ffted.imag], dim=-1)
        ffted = ffted.permute(0, 1, 4, 2, 3).contiguous().view(B, C * 2, H, -1)
        ffted = F.relu(self.bn(self.conv_layer(ffted)), inplace=True)
        C2 = ffted.shape[1] // 2
        ffted = ffted.view(B, C2, 2, H, -1).permute(0, 1, 3, 4, 2).contiguous()
        ffted = torch.complex(ffted[..., 0], ffted[..., 1])
        return torch.fft.irfft2(ffted, s=(H, W), norm="ortho")


class SpectralTransform(nn.Module):
    def __init__(self, channels):
        super().__init__()
        half = channels // 2
        self.conv1 = nn.Sequential(
            nn.Conv2d(channels, half, 1, bias=False),
            nn.BatchNorm2d(half),
            nn.ReLU(inplace=True),
        )
        self.fu = FourierUnit(half)
        self.conv2 = nn.Conv2d(half, channels, 1, bias=False)

    def forward(self, x):
        return self.conv2(self.fu(self.conv1(x)))


class FFC(nn.Module):
    def __init__(self, in_ch, out_ch, kernel_size, ratio_gin, ratio_gout,
                 stride=1, padding=0):
        super().__init__()
        in_cg = int(in_ch * ratio_gin)
        in_cl = in_ch - in_cg
        out_cg = int(out_ch * ratio_gout)
        out_cl = out_ch - out_cg
        self.ratio_gin = ratio_gin
        self.ratio_gout = ratio_gout

        if in_cl > 0 and out_cl > 0:
            self.convl2l = nn.Conv2d(in_cl, out_cl, kernel_size, stride, padding, bias=False)
        if in_cl > 0 and out_cg > 0:
            self.convl2g = nn.Conv2d(in_cl, out_cg, kernel_size, stride, padding, bias=False)
        if in_cg > 0 and out_cl > 0:
            self.convg2l = nn.Conv2d(in_cg, out_cl, kernel_size, stride, padding, bias=False)
        if in_cg > 0 and out_cg > 0:
            self.convg2g = SpectralTransform(out_cg)

    def forward(self, x):
        x_l = x if self.ratio_gin == 0 else x[0]
        x_g = None if self.ratio_gin == 0 else x[1]

        out_xl = self.convl2l(x_l) if hasattr(self, "convl2l") else 0
        if hasattr(self, "convg2l") and x_g is not None:
            out_xl = out_xl + self.convg2l(x_g)
        out_xg = self.convl2g(x_l) if hasattr(self, "convl2g") else 0
        if hasattr(self, "convg2g") and x_g is not None:
            out_xg = out_xg + self.convg2g(x_g)

        if self.ratio_gout == 0:
            return out_xl
        return out_xl, out_xg


class FFCBnAct(nn.Module):
    def __init__(self, in_ch, out_ch, kernel_size,
                 ratio_gin=0, ratio_gout=0, stride=1, padding=0, relu=True):
        super().__init__()
        out_cl = out_ch - int(out_ch * ratio_gout)
        out_cg = int(out_ch * ratio_gout)
        self.ffc = FFC(in_ch, out_ch, kernel_size, ratio_gin, ratio_gout, stride, padding)
        self.ratio_gout = ratio_gout
        self.use_relu = relu
        if out_cl > 0:
            self.bn_l = nn.BatchNorm2d(out_cl)
        if out_cg > 0:
            self.bn_g = nn.BatchNorm2d(out_cg)

    def forward(self, x):
        if self.ratio_gout == 0:
            x_l = self.bn_l(self.ffc(x))
            return F.relu(x_l, inplace=True) if self.use_relu else x_l
        x_l, x_g = self.ffc(x)
        x_l = self.bn_l(x_l)
        x_g = self.bn_g(x_g)
        if self.use_relu:
            x_l = F.relu(x_l, inplace=True)
            x_g = F.relu(x_g, inplace=True)
        return x_l, x_g


class FFCResBlock(nn.Module):
    def __init__(self, channels, ratio=0.75):
        super().__init__()
        self.conv1 = FFCBnAct(channels, channels, 3, ratio, ratio, padding=1)
        self.conv2 = FFCBnAct(channels, channels, 3, ratio, ratio, padding=1)

    def forward(self, x):
        x_l, x_g = x
        h_l, h_g = self.conv1(x)
        h_l, h_g = self.conv2((h_l, h_g))
        return x_l + h_l, x_g + h_g


class LaMaMangaGenerator(nn.Module):
    def __init__(self):
        super().__init__()
        layers = [nn.Identity()] * 35

        layers[1] = FFCBnAct(4, 64, 7, 0, 0, stride=1, padding=0)
        layers[2] = FFCBnAct(64, 128, 3, 0, 0, stride=2, padding=1)
        layers[3] = FFCBnAct(128, 256, 3, 0, 0, stride=2, padding=1)
        layers[4] = FFCBnAct(256, 512, 3, 0, 0.75, stride=2, padding=1)
        for i in range(18):
            layers[5 + i] = FFCResBlock(512, 0.75)
        layers[24] = nn.ConvTranspose2d(512, 256, 3, 2, 1, output_padding=1)
        layers[25] = nn.BatchNorm2d(256)
        layers[27] = nn.ConvTranspose2d(256, 128, 3, 2, 1, output_padding=1)
        layers[28] = nn.BatchNorm2d(128)
        layers[30] = nn.ConvTranspose2d(128, 64, 3, 2, 1, output_padding=1)
        layers[31] = nn.BatchNorm2d(64)
        layers[34] = nn.Conv2d(64, 3, 7)

        self.model = nn.ModuleList(layers)

    def forward(self, x):
        x = F.pad(x, [3, 3, 3, 3], mode="reflect")
        x = self.model[1](x)
        x = self.model[2](x)
        x = self.model[3](x)
        x = self.model[4](x)
        for i in range(18):
            x = self.model[5 + i](x)
        x_l, x_g = x
        x = torch.cat([x_l, x_g], dim=1)
        x = F.relu(self.model[25](self.model[24](x)), inplace=True)
        x = F.relu(self.model[28](self.model[27](x)), inplace=True)
        x = F.relu(self.model[31](self.model[30](x)), inplace=True)
        x = F.pad(x, [3, 3, 3, 3], mode="reflect")
        return torch.sigmoid(self.model[34](x))


def _pad_to_mod(img, mask, mod=8):
    h, w = img.shape[2], img.shape[3]
    ph = (mod - h % mod) % mod
    pw = (mod - w % mod) % mod
    if ph == 0 and pw == 0:
        return img, mask, h, w
    img = F.pad(img, [0, pw, 0, ph], mode="reflect")
    mask = F.pad(mask, [0, pw, 0, ph], mode="constant", value=0)
    return img, mask, h, w


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------

class LaMaProvider(InpainterProvider):
    name = "lama"
    stage = PipelineStage.INPAINT
    resource_type = ResourceType.GPU

    HF_REPO = "mayocream/lama-manga"
    HF_FILE = "lama-manga.safetensors"
    HF_REPOS = [HF_REPO]
    CROP_MARGIN = 256
    CROP_TRIGGER = 4096
    PAD_MOD = 8

    def __init__(self, downloads: DownloadManager | None, device=None):
        self._downloads = downloads
        self._device = device or torch.device("cpu")
        self._model = None

    async def load(self, progress_callback=None) -> None:
        path = await self._downloads.ensure(self.HF_REPO, self.HF_FILE)
        self._model = LaMaMangaGenerator()
        weights = load_file(str(path))
        self._model.load_state_dict(weights, strict=False)
        self._model.to(self._device).eval()

    async def unload(self) -> None:
        self._model = None

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    # ------------------------------------------------------------------
    # Internal LaMa inference helpers (from lama_manga.py MangaInpainter)
    # ------------------------------------------------------------------

    def _forward_crop(self, img_np: np.ndarray, mask_np: np.ndarray,
                      x0: int, y0: int, x1: int, y1: int) -> None:
        h_img, w_img = img_np.shape[:2]
        cx0 = max(0, x0 - self.CROP_MARGIN)
        cy0 = max(0, y0 - self.CROP_MARGIN)
        cx1 = min(w_img, x1 + self.CROP_MARGIN)
        cy1 = min(h_img, y1 + self.CROP_MARGIN)

        crop_img = img_np[cy0:cy1, cx0:cx1].copy()
        crop_mask = mask_np[cy0:cy1, cx0:cx1].copy()

        if np.count_nonzero(crop_mask) == 0:
            return

        img_t = (
            torch.from_numpy(crop_img).permute(2, 0, 1).unsqueeze(0).float().to(self._device)
            / 255.0
        )
        mask_t = (
            torch.from_numpy(crop_mask).unsqueeze(0).unsqueeze(0).float().to(self._device)
            / 255.0
        )
        mask_t = (mask_t > 0.5).float()

        img_t, mask_t, orig_h, orig_w = _pad_to_mod(img_t, mask_t, self.PAD_MOD)
        masked_img = img_t * (1 - mask_t)
        inp = torch.cat([masked_img, mask_t], dim=1)

        with torch.no_grad():
            out = self._model(inp)

        out = out[:, :, :orig_h, :orig_w]
        mask_t = mask_t[:, :, :orig_h, :orig_w]

        result = out * mask_t + img_t[:, :, :orig_h, :orig_w] * (1 - mask_t)
        result = (result.squeeze(0).permute(1, 2, 0).cpu().numpy() * 255).clip(0, 255).astype(np.uint8)

        m = crop_mask > 0
        img_np[cy0:cy1, cx0:cx1][m] = result[m]

    def _merge_windows(self, windows):
        if not windows:
            return []
        merged = []
        windows = sorted(windows, key=lambda w: (w[1], w[0]))
        current = list(windows[0])
        for x0, y0, x1, y1 in windows[1:]:
            if x0 <= current[2] and y0 <= current[3]:
                current[2] = max(current[2], x1)
                current[3] = max(current[3], y1)
            else:
                merged.append(tuple(current))
                current = [x0, y0, x1, y1]
        merged.append(tuple(current))
        return merged

    def _run_lama(self, img_np: np.ndarray, mask_np: np.ndarray) -> np.ndarray:
        """Run LaMa inference on img_np with the given binary mask (0/255)."""
        if np.count_nonzero(mask_np) == 0:
            return img_np

        h, w = img_np.shape[:2]

        if max(h, w) <= self.CROP_TRIGGER:
            self._forward_crop(img_np, mask_np, 0, 0, w, h)
            windows_count = 1
        else:
            contours, _ = cv2.findContours(mask_np, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            windows = []
            for cnt in contours:
                x, y, bw, bh = cv2.boundingRect(cnt)
                windows.append((x, y, x + bw, y + bh))
            windows = self._merge_windows(windows)
            for x0, y0, x1, y1 in windows:
                self._forward_crop(img_np, mask_np, x0, y0, x1, y1)
            windows_count = len(windows)

        rec = current_recorder()
        if rec is not None:
            rec.record_extra("lama_windows", windows_count)

        return img_np

    # ------------------------------------------------------------------
    # Public inpaint method — mask pipeline from server.py (lines 96-236)
    # ------------------------------------------------------------------

    async def inpaint(
        self,
        image: bytes,
        regions: list[TextRegion],
        mask_data: Any = None,
        *,
        progress=None,
    ) -> bytes:
        if progress:
            progress(0.0, "preparing mask…")

        async with phase("preprocess"):
            pil_img = Image.open(io.BytesIO(image)).convert("RGB")
            img_np = np.array(pil_img)
            h, w = img_np.shape[:2]

            seg_mask: np.ndarray | None = None
            if isinstance(mask_data, np.ndarray) and mask_data.shape == (h, w):
                seg_mask = mask_data

            # --- Build initial mask from text regions ---
            mask_np = np.zeros((h, w), dtype=np.uint8)
            for region in regions:
                x0, y0, x1, y1 = (int(v) for v in region.bounding_box)
                bx0 = max(0, x0 - 3)
                by0 = max(0, y0 - 3)
                bx1 = min(w, x1 + 3)
                by1 = min(h, y1 + 3)
                if seg_mask is not None:
                    mask_np[by0:by1, bx0:bx1] = np.where(
                        seg_mask[by0:by1, bx0:bx1] > 127, 255, mask_np[by0:by1, bx0:bx1]
                    )
                else:
                    mask_np[by0:by1, bx0:bx1] = 255

            if np.count_nonzero(mask_np) == 0:
                buf = io.BytesIO()
                pil_img.save(buf, format="PNG")
                if progress:
                    progress(1.0, "filling background…")
                return buf.getvalue()

            # --- Stage 1: Close glyph edges (diamond kernel dilation) ---
            diamond_kernel = cv2.getStructuringElement(cv2.MORPH_CROSS, (5, 5))
            mask_np = cv2.dilate(mask_np, diamond_kernel, iterations=1)

            # --- Stage 2: White-pixel-bounded expansion ---
            gray = cv2.cvtColor(img_np, cv2.COLOR_RGB2GRAY)
            white_zone = (gray > 200).astype(np.uint8) * 255
            expand_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
            expanded = mask_np.copy()
            for _ in range(5):
                dilated = cv2.dilate(expanded, expand_kernel)
                expanded = cv2.bitwise_and(dilated, white_zone)
                expanded = cv2.bitwise_or(expanded, mask_np)
            mask_np = expanded

            # --- Flat-fill fast path for uniform-color regions ---
            for region in regions:
                rx0, ry0, rx1, ry1 = (int(v) for v in region.bounding_box)
                rx0 = max(0, rx0); ry0 = max(0, ry0)
                rx1 = min(w, rx1); ry1 = min(h, ry1)
                roi_mask = mask_np[ry0:ry1, rx0:rx1]
                masked_pixels = roi_mask > 0
                unmasked_pixels_idx = ~masked_pixels
                if np.count_nonzero(unmasked_pixels_idx) < 10:
                    continue
                roi_img = img_np[ry0:ry1, rx0:rx1]
                bg_pixels = roi_img[unmasked_pixels_idx]
                stddevs = bg_pixels.astype(float).std(axis=0)
                if stddevs.max() < 10:
                    median_color = np.median(bg_pixels, axis=0).astype(np.uint8)
                    img_np[ry0:ry1, rx0:rx1][masked_pixels] = median_color
                    mask_np[ry0:ry1, rx0:rx1][masked_pixels] = 0

            remaining = int(np.count_nonzero(mask_np))

        if progress:
            progress(0.05, "preparing mask…")

        # --- LaMa inference on remaining masked pixels ---
        if remaining > 0:
            if progress:
                progress(0.5, "filling background…")
            async with phase("inference"), gpu_peak():
                # Offload sync PyTorch inference so the event loop can still
                # process cancel POSTs and SSE writes mid-stage.
                img_np = await asyncio.to_thread(self._run_lama, img_np, mask_np)

        async with phase("postprocess"):
            result_img = Image.fromarray(img_np)
            buf = io.BytesIO()
            result_img.save(buf, format="PNG")
            if progress:
                progress(1.0, "filling background…")
            return buf.getvalue()
