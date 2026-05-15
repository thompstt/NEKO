"""Hardware auto-detection for inference backends."""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)


def torch_device() -> "torch.device":
    """Return the best available torch device (CUDA > MPS > CPU)."""
    import torch

    if torch.cuda.is_available():
        name = torch.cuda.get_device_name(0)
        log.info("Using CUDA device: %s", name)
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        log.info("Using MPS device (Metal, CPU fallback enabled)")
        return torch.device("mps")
    log.info("No GPU available, using CPU for PyTorch")
    return torch.device("cpu")


def onnx_providers() -> list[str]:
    """Return ONNX Runtime execution providers in priority order."""
    import onnxruntime as ort

    available = set(ort.get_available_providers())
    providers: list[str] = []
    if "CUDAExecutionProvider" in available:
        providers.append("CUDAExecutionProvider")
        log.info("ONNX Runtime: CUDAExecutionProvider available")
    if "CoreMLExecutionProvider" in available:
        # CoreML on Intel Macs with AMD GPUs can load models but fails
        # during inference on many operations.  Only enable on Apple Silicon.
        import platform
        if platform.machine() == "arm64":
            providers.append("CoreMLExecutionProvider")
            log.info("ONNX Runtime: CoreMLExecutionProvider available")
        else:
            log.info("ONNX Runtime: CoreMLExecutionProvider skipped (Intel Mac)")
    providers.append("CPUExecutionProvider")
    return providers
