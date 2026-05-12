"""Model manager: downloads models from HuggingFace Hub and caches them locally."""
from __future__ import annotations

import asyncio
import os
import platform
from pathlib import Path
from typing import Callable, Any

from huggingface_hub import hf_hub_download, try_to_load_from_cache
from tqdm import tqdm as _tqdm


ProgressCallback = Callable[[int, int], None]


def _build_callback_tqdm(callback: ProgressCallback) -> type:
    """Return a tqdm subclass that forwards every update to *callback*.

    huggingface_hub uses tqdm internally for byte-level progress. By
    passing a custom subclass via `hf_hub_download(..., tqdm_class=...)`
    we get a callback fired on every chunk without parsing stderr.

    The callback runs on the download worker thread; assigning to a
    Python attribute is GIL-atomic so the API can safely read it from
    the event loop concurrently.
    """
    class CallbackTqdm(_tqdm):
        def update(self, n: int = 1) -> bool | None:
            result = super().update(n)
            try:
                if self.total:
                    callback(int(self.n), int(self.total))
            except Exception:
                # Never let a callback failure abort the download.
                pass
            return result

    return CallbackTqdm


class ModelManager:
    def __init__(self, cache_dir: Path | str) -> None:
        self._cache_dir = Path(cache_dir).expanduser()
        self._cache_dir.mkdir(parents=True, exist_ok=True)

    async def ensure_model(
        self,
        repo_id: str,
        filename: str,
        progress: ProgressCallback | None = None,
    ) -> Path:
        """Return the local path to a cached model file, downloading if needed.

        Args:
            repo_id: HuggingFace repository ID (e.g. "org/repo").
            filename: Filename within the repository.
            progress: Optional callback(current_bytes, total_bytes).

        Returns:
            Path to the cached model file.
        """
        cached = try_to_load_from_cache(
            repo_id, filename, cache_dir=self._cache_dir,
        )
        if cached is not None and not isinstance(cached, str):
            cached = None
        if cached is not None:
            result = Path(cached)
            if progress is not None:
                size = result.stat().st_size
                progress(size, size)
            return result

        token = os.environ.get("HF_TOKEN") or None
        # hf_hub_download is synchronous and can take minutes for large
        # files. Without to_thread it blocks the event loop, which stalls
        # every other request (SSE, page uploads, status polling) until
        # the download completes.
        extra: dict[str, Any] = {}
        if progress is not None:
            extra["tqdm_class"] = _build_callback_tqdm(progress)

        local_path = await asyncio.to_thread(
            hf_hub_download,
            repo_id,
            filename,
            cache_dir=self._cache_dir,
            token=token,
            **extra,
        )
        result = Path(local_path)

        # Final tick to guarantee 100% is reported even if tqdm's last
        # update fired before the file was finalized on disk.
        if progress is not None and result.exists():
            size = result.stat().st_size
            progress(size, size)

        return result

    @staticmethod
    def get_execution_providers() -> list[str]:
        """Return ONNX Runtime execution providers for the current platform.

        Provider order: platform-specific accelerator first, CPU last (fallback).

        Returns:
            List of provider name strings suitable for onnxruntime.InferenceSession.
        """
        system = platform.system()
        providers: list[str] = []

        if system == "Windows":
            providers.append("DmlExecutionProvider")
        elif system == "Darwin":
            providers.append("CoreMLExecutionProvider")

        providers.append("CPUExecutionProvider")
        return providers
