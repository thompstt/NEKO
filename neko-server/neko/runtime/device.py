"""Hardware auto-detection for inference backends."""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)


def torch_device() -> "torch.device":
    """Return the best available torch device (CUDA > CPU)."""
    import torch

    if torch.cuda.is_available():
        name = torch.cuda.get_device_name(0)
        log.info("Using CUDA device: %s", name)
        return torch.device("cuda")
    log.info("CUDA not available, using CPU for PyTorch")
    return torch.device("cpu")


def onnx_providers() -> list[str]:
    """Return ONNX Runtime execution providers in priority order."""
    import onnxruntime as ort

    available = set(ort.get_available_providers())
    providers: list[str] = []
    if "CUDAExecutionProvider" in available:
        providers.append("CUDAExecutionProvider")
        log.info("ONNX Runtime: CUDAExecutionProvider available")
    providers.append("CPUExecutionProvider")
    return providers
