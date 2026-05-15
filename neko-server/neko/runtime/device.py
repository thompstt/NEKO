"""Hardware auto-detection for inference backends."""
from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger(__name__)


_COREML_CACHE_ROOT = Path("~/.neko/models/coreml-cache").expanduser()


def _coreml_cache_root() -> Path:
    """Return the root directory under which per-model CoreML caches live.

    Indirection so tests can monkeypatch the root.
    """
    return _COREML_CACHE_ROOT


def _available_ort_providers() -> set[str]:
    """Return the set of execution providers ORT discovered in this build.

    Indirection so tests can monkeypatch without importing onnxruntime.
    """
    import onnxruntime as ort
    return set(ort.get_available_providers())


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


def onnx_providers(want_coreml: bool = False) -> list[str]:
    """Return ONNX Runtime execution providers in priority order.

    `want_coreml=True` opts a single model into CoreML EP. We default to
    off because most ONNX models in this app either fail under CoreML
    (rtdetr-comic) or run slower than CPU (manga-ocr ViT encoder/decoder).
    Only CTD-segmenter actually benefits.
    """
    available = _available_ort_providers()
    providers: list[str] = []
    if want_coreml and "CoreMLExecutionProvider" in available:
        providers.append("CoreMLExecutionProvider")
        log.info("ONNX Runtime: CoreMLExecutionProvider enabled (per-model opt-in)")
    elif want_coreml:
        log.info("ONNX Runtime: CoreMLExecutionProvider requested but unavailable; falling back to CPU")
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


def coreml_options(model_label: str) -> list[dict]:
    """Provider options for a CoreML+CPU provider list.

    Pins MLComputeUnits to CPUAndGPU because the 2019 Intel MBP has no
    Apple Neural Engine and CoreML's ANE-only path silently degrades to
    CPU there. Persists the compiled .mlmodelc under
    `<cache_root>/<model_label>/` so server restarts skip the ~2.5 s
    CoreML compile.

    The returned list is positional: index 0 aligns with
    CoreMLExecutionProvider, index 1 with CPUExecutionProvider.
    """
    cache_dir = _coreml_cache_root() / model_label
    cache_dir.mkdir(parents=True, exist_ok=True)
    return [
        {"MLComputeUnits": "CPUAndGPU", "ModelCacheDirectory": str(cache_dir)},
        {},
    ]


def _set_ort_default_severity(level: int) -> None:
    """Indirection over ort.set_default_logger_severity for testability."""
    import onnxruntime as ort
    ort.set_default_logger_severity(level)


def quiet_ort_logging(severity: int = 3) -> None:
    """Lower ORT's default logger severity to silence CoreML EP noise.

    ORT severity scale: 0=VERBOSE, 1=INFO, 2=WARNING, 3=ERROR, 4=FATAL.
    Default 3 keeps actionable messages (kernel execution failures) and
    suppresses the IsInputSupported / GetCapability warnings that the
    CoreML EP emits during graph-partition planning.

    Apple's native NSLog "Context leak detected, CoreAnalytics returned
    false" line is NOT silenced here — suppressing it requires os.dup2
    on file descriptor 2, which is invasive enough to defer.
    """
    _set_ort_default_severity(severity)
    log.info("ORT default logger severity set to %d", severity)
