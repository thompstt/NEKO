"""AOT inpainting model — ported from zyddnys/manga-image-translator.

Architecture: AOTGenerator with gated weight-standardized convolutions and 10
AOTBlocks (dilation rates [2, 4, 8, 16]). Input is the masked RGB image plus
a binary text mask (cat as [mask, img] internally); output is the inpainted
RGB clipped to [-1, 1] in eval mode.
"""
from __future__ import annotations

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
