"""AOT inpainting model — ported from zyddnys/manga-image-translator.

Architecture: AOTGenerator with gated weight-standardized convolutions and 10
AOTBlocks (dilation rates [2, 4, 8, 16]). Input is the masked RGB image plus
a binary text mask (cat as [mask, img] internally); output is the inpainted
RGB clipped to [-1, 1] in eval mode.
"""
from __future__ import annotations

import asyncio
from typing import List, Optional

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


# ---------------------------------------------------------------------------
# Normalization-free activations (NFNet-style scale factors).
# ---------------------------------------------------------------------------


def _relu_nf(x: torch.Tensor) -> torch.Tensor:
    return F.relu(x) * 1.7139588594436646


class _LambdaLayer(nn.Module):
    def __init__(self, f):
        super().__init__()
        self.f = f

    def forward(self, x):
        return self.f(x)


# ---------------------------------------------------------------------------
# Scaled Weight Standardized convolutions.
# ---------------------------------------------------------------------------


class _ScaledWSConv2d(nn.Conv2d):
    def __init__(
        self, in_channels, out_channels, kernel_size,
        stride=1, padding=0, dilation=1, groups=1, bias=True,
        gain=True, eps=1e-4,
    ):
        nn.Conv2d.__init__(
            self, in_channels, out_channels, kernel_size, stride,
            padding, dilation, groups, bias,
        )
        if gain:
            self.gain = nn.Parameter(torch.ones(self.out_channels, 1, 1, 1))
        else:
            self.gain = None
        self.eps = eps

    def get_weight(self):
        fan_in = np.prod(self.weight.shape[1:])
        var, mean = torch.var_mean(self.weight, dim=(1, 2, 3), keepdims=True)
        scale = torch.rsqrt(torch.max(
            var * fan_in, torch.tensor(self.eps).to(var.device),
        )) * self.gain.view_as(var).to(var.device)
        shift = mean * scale
        return self.weight * scale - shift

    def forward(self, x):
        return F.conv2d(
            x, self.get_weight(), self.bias, self.stride, self.padding,
            self.dilation, self.groups,
        )


class _ScaledWSTransposeConv2d(nn.ConvTranspose2d):
    def __init__(
        self, in_channels: int, out_channels: int, kernel_size,
        stride=1, padding=0, output_padding=0, groups: int = 1,
        bias: bool = True, dilation: int = 1, gain=True, eps=1e-4,
    ):
        nn.ConvTranspose2d.__init__(
            self, in_channels, out_channels, kernel_size, stride,
            padding, output_padding, groups, bias, dilation, "zeros",
        )
        if gain:
            self.gain = nn.Parameter(torch.ones(self.in_channels, 1, 1, 1))
        else:
            self.gain = None
        self.eps = eps

    def get_weight(self):
        fan_in = np.prod(self.weight.shape[1:])
        var, mean = torch.var_mean(self.weight, dim=(1, 2, 3), keepdims=True)
        scale = torch.rsqrt(torch.max(
            var * fan_in, torch.tensor(self.eps).to(var.device),
        )) * self.gain.view_as(var).to(var.device)
        shift = mean * scale
        return self.weight * scale - shift

    def forward(self, x, output_size: Optional[List[int]] = None):
        output_padding = self._output_padding(
            x, output_size, self.stride, self.padding, self.kernel_size, self.dilation,
        )
        return F.conv_transpose2d(
            x, self.get_weight(), self.bias, self.stride, self.padding,
            output_padding, self.groups, self.dilation,
        )


# ---------------------------------------------------------------------------
# Gated convolutions with reflection padding.
# ---------------------------------------------------------------------------


class _GatedWSConvPadded(nn.Module):
    def __init__(self, in_ch, out_ch, ks, stride=1, dilation=1):
        super().__init__()
        self.padding = nn.ReflectionPad2d(((ks - 1) * dilation) // 2)
        self.conv = _ScaledWSConv2d(in_ch, out_ch, kernel_size=ks, stride=stride, dilation=dilation)
        self.conv_gate = _ScaledWSConv2d(in_ch, out_ch, kernel_size=ks, stride=stride, dilation=dilation)

    def forward(self, x):
        x = self.padding(x)
        signal = self.conv(x)
        gate = torch.sigmoid(self.conv_gate(x))
        return signal * gate * 1.8


class _GatedWSTransposeConvPadded(nn.Module):
    def __init__(self, in_ch, out_ch, ks, stride=1):
        super().__init__()
        self.conv = _ScaledWSTransposeConv2d(in_ch, out_ch, kernel_size=ks, stride=stride, padding=(ks - 1) // 2)
        self.conv_gate = _ScaledWSTransposeConv2d(in_ch, out_ch, kernel_size=ks, stride=stride, padding=(ks - 1) // 2)

    def forward(self, x):
        signal = self.conv(x)
        gate = torch.sigmoid(self.conv_gate(x))
        return signal * gate * 1.8


# ---------------------------------------------------------------------------
# AOT block: multi-dilation context mixing with a gated update.
# ---------------------------------------------------------------------------


def _my_layer_norm(feat: torch.Tensor) -> torch.Tensor:
    mean = feat.mean((2, 3), keepdim=True)
    std = feat.std((2, 3), keepdim=True) + 1e-9
    feat = 2 * (feat - mean) / std - 1
    return 5 * feat


class _AOTBlock(nn.Module):
    def __init__(self, dim, rates=(2, 4, 8, 16)):
        super().__init__()
        self.rates = list(rates)
        for i, rate in enumerate(self.rates):
            self.add_module(
                f"block{str(i).zfill(2)}",
                nn.Sequential(
                    nn.ReflectionPad2d(rate),
                    nn.Conv2d(dim, dim // 4, 3, padding=0, dilation=rate),
                    nn.ReLU(True),
                ),
            )
        self.fuse = nn.Sequential(
            nn.ReflectionPad2d(1),
            nn.Conv2d(dim, dim, 3, padding=0, dilation=1),
        )
        self.gate = nn.Sequential(
            nn.ReflectionPad2d(1),
            nn.Conv2d(dim, dim, 3, padding=0, dilation=1),
        )

    def forward(self, x):
        out = [getattr(self, f"block{str(i).zfill(2)}")(x) for i in range(len(self.rates))]
        out = torch.cat(out, 1)
        out = self.fuse(out)
        mask = _my_layer_norm(self.gate(x))
        mask = torch.sigmoid(mask)
        return x * (1 - mask) + out * mask


# ---------------------------------------------------------------------------
# Generator.
# ---------------------------------------------------------------------------


class AOTGenerator(nn.Module):
    def __init__(self, in_ch: int = 4, out_ch: int = 3, ch: int = 32):
        super().__init__()
        self.head = nn.Sequential(
            _GatedWSConvPadded(in_ch, ch, 3, stride=1),
            _LambdaLayer(_relu_nf),
            _GatedWSConvPadded(ch, ch * 2, 4, stride=2),
            _LambdaLayer(_relu_nf),
            _GatedWSConvPadded(ch * 2, ch * 4, 4, stride=2),
        )
        self.body_conv = nn.Sequential(*[_AOTBlock(ch * 4) for _ in range(10)])
        self.tail = nn.Sequential(
            _GatedWSConvPadded(ch * 4, ch * 4, 3, 1),
            _LambdaLayer(_relu_nf),
            _GatedWSConvPadded(ch * 4, ch * 4, 3, 1),
            _LambdaLayer(_relu_nf),
            _GatedWSTransposeConvPadded(ch * 4, ch * 2, 4, 2),
            _LambdaLayer(_relu_nf),
            _GatedWSTransposeConvPadded(ch * 2, ch, 4, 2),
            _LambdaLayer(_relu_nf),
            _GatedWSConvPadded(ch, out_ch, 3, stride=1),
        )

    def forward(self, img: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
        x = torch.cat([mask, img], dim=1)
        x = self.head(x)
        x = self.body_conv(x)
        x = self.tail(x)
        if self.training:
            return x
        return torch.clip(x, -1, 1)


# ---------------------------------------------------------------------------
# Provider
# ---------------------------------------------------------------------------

import io
from typing import Any

import cv2
from PIL import Image
from safetensors.torch import load_file

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion
from neko.providers.base import InpainterProvider
from neko.runtime.download_manager import DownloadManager
from neko.runtime.perf import current_recorder, gpu_peak, phase


class AOTProvider(InpainterProvider):
    name = "aot"
    stage = PipelineStage.INPAINT
    resource_type = ResourceType.GPU

    HF_REPO = "mayocream/aot-inpainting"
    HF_FILE = "model.safetensors"
    HF_REPOS = [HF_REPO]
    MAX_SIDE = 1024
    PAD_MOD = 8

    def __init__(self, downloads: DownloadManager | None, device: torch.device | None = None) -> None:
        self._downloads = downloads
        self._device = device or torch.device("cpu")
        self._model: AOTGenerator | None = None

    async def load(self, progress_callback=None) -> None:
        path = await self._downloads.ensure(self.HF_REPO, self.HF_FILE)
        self._model = AOTGenerator()
        weights = load_file(str(path))
        self._model.load_state_dict(weights, strict=False)
        self._model.to(self._device).eval()

    async def unload(self) -> None:
        self._model = None

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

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

            seg_mask = mask_data if isinstance(mask_data, np.ndarray) and mask_data.shape == (h, w) else None

            mask_np = np.zeros((h, w), dtype=np.uint8)
            for region in regions:
                x0, y0, x1, y1 = (int(v) for v in region.bounding_box)
                x0 = max(0, x0); y0 = max(0, y0); x1 = min(w, x1); y1 = min(h, y1)
                if seg_mask is not None:
                    mask_np[y0:y1, x0:x1] = np.where(seg_mask[y0:y1, x0:x1] > 127, 255, mask_np[y0:y1, x0:x1])
                else:
                    mask_np[y0:y1, x0:x1] = 255

            if seg_mask is not None and np.count_nonzero(mask_np) > 0:
                kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
                mask_np = cv2.dilate(mask_np, kernel, iterations=2)

            if mask_np.max() == 0:
                buf = io.BytesIO()
                pil_img.save(buf, format="PNG")
                if progress:
                    progress(1.0, "filling background…")
                return buf.getvalue()

            # 1. Downscale to MAX_SIDE if needed.
            scale = min(1.0, self.MAX_SIDE / max(h, w))
            if scale < 1.0:
                new_w = max(1, int(round(w * scale)))
                new_h = max(1, int(round(h * scale)))
                img_resized = cv2.resize(img_np, (new_w, new_h), interpolation=cv2.INTER_AREA)
                mask_resized = cv2.resize(mask_np, (new_w, new_h), interpolation=cv2.INTER_NEAREST)
            else:
                img_resized = img_np
                mask_resized = mask_np
            h2, w2 = img_resized.shape[:2]

            # 2. Pad bottom/right to multiple of PAD_MOD.
            pad_h = (self.PAD_MOD - (h2 % self.PAD_MOD)) % self.PAD_MOD
            pad_w = (self.PAD_MOD - (w2 % self.PAD_MOD)) % self.PAD_MOD
            if pad_h or pad_w:
                img_padded = cv2.copyMakeBorder(img_resized, 0, pad_h, 0, pad_w, cv2.BORDER_REFLECT)
                mask_padded = cv2.copyMakeBorder(mask_resized, 0, pad_h, 0, pad_w, cv2.BORDER_CONSTANT, value=0)
            else:
                img_padded = img_resized
                mask_padded = mask_resized

            # AOTGenerator requires min spatial dim > 64 (head downsamples 4x, AOTBlock uses
            # ReflectionPad2d(16) at the bottleneck which requires latent_dim > 16). Manga
            # pages are always larger than this in practice; if we ever see a tiny input,
            # surface a clear error rather than a cryptic torch padding RuntimeError.
            if min(img_padded.shape[:2]) <= 64:
                raise ValueError(
                    f"AOTProvider input too small after downscaling: "
                    f"shape={img_padded.shape[:2]}; need min spatial dim > 64"
                )

            # 3. To tensors. Input image normalized to [-1, 1].
            img_t = torch.from_numpy(img_padded).permute(2, 0, 1).unsqueeze(0).float()
            img_t = img_t / 127.5 - 1.0
            mask_t = torch.from_numpy(mask_padded).unsqueeze(0).unsqueeze(0).float() / 255.0
            mask_t = (mask_t >= 0.5).float()
            img_t = img_t.to(self._device)
            mask_t = mask_t.to(self._device)

            # 4. Mask out text region in input.
            img_masked = img_t * (1 - mask_t)

        rec = current_recorder()
        if rec is not None:
            rec.record_extra("downscale_ratio", float(scale))

        if progress:
            progress(0.05, "preparing mask…")

        if progress:
            progress(0.5, "filling background…")
        # 5. Forward.
        async with phase("inference"), gpu_peak():
            # Offload sync PyTorch inference so the event loop can still process
            # cancel POSTs and SSE writes mid-stage.
            def _forward() -> "torch.Tensor":
                with torch.no_grad():
                    return self._model(img_masked, mask_t)
            pred = await asyncio.to_thread(_forward)

        async with phase("postprocess"):
            # 6. Denormalize output and unpad.
            pred = pred.to(torch.float32)
            out_np = ((pred.squeeze(0).permute(1, 2, 0).cpu().numpy() + 1.0) * 127.5)
            out_np = np.clip(out_np, 0, 255).astype(np.uint8)
            out_np = out_np[:h2, :w2]

            # 7. Upscale back to original size if we downscaled.
            if scale < 1.0:
                out_np = cv2.resize(out_np, (w, h), interpolation=cv2.INTER_LINEAR)

            # 8. Composite predicted pixels back over the original using the original mask.
            mask_3 = (mask_np > 0)[..., None]
            composite = np.where(mask_3, out_np, img_np)

            result_img = Image.fromarray(composite)
            buf = io.BytesIO()
            result_img.save(buf, format="PNG")
            if progress:
                progress(1.0, "filling background…")
            return buf.getvalue()
