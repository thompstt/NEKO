"""Model registry: tracks available models and their download status."""
from __future__ import annotations

import asyncio
import re
import shutil
import threading
from enum import Enum
from pathlib import Path
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from huggingface_hub import try_to_load_from_cache

if TYPE_CHECKING:
    from neko.runtime.model_manager import ModelManager
    from neko.runtime.event_bus import EventBus


class ModelStatus(str, Enum):
    NOT_DOWNLOADED = "not_downloaded"
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    READY = "ready"


class DownloadCancelled(Exception):
    """Raised by the download progress callback when the user requests cancel.

    Distinct from generic exceptions so the registry can emit a
    `model_download_cancelled` event instead of treating it as an error.
    """


@dataclass
class ModelEntry:
    id: str
    repo_id: str
    filename: str
    stage: str
    builtin: bool = False
    status: ModelStatus = ModelStatus.NOT_DOWNLOADED
    download_progress: float | None = None
    queue_position: int | None = None
    # Additional files in the same repo that are required for this entry to
    # work — fetched alongside `filename` when the entry is downloaded, and
    # all must be cached for the entry to read as READY. Use for bundles
    # like a vision-language model's main GGUF + mmproj sidecar.
    extra_files: list[str] = field(default_factory=list)

    @property
    def all_files(self) -> list[str]:
        return [self.filename, *self.extra_files]


def _slugify(repo_id: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", repo_id.lower()).strip("-")


class ModelRegistry:
    """In-memory registry of model definitions with download status tracking."""

    def __init__(self, cache_dir: Path) -> None:
        self._models: dict[str, ModelEntry] = {}
        self._cache_dir = cache_dir
        # Per-download cancellation signal. Set by .cancel() from the event
        # loop; checked by the tqdm progress callback running on a worker
        # thread. Populated when download() starts, removed when it ends.
        self._cancel_events: dict[str, threading.Event] = {}

    def add(
        self,
        repo_id: str,
        filename: str,
        stage: str,
        builtin: bool = False,
        extra_files: list[str] | None = None,
    ) -> ModelEntry:
        repo_slug = _slugify(repo_id)
        # Default id is the repo slug (preserves the existing convention for
        # single-file repos). On collision (two files from the same repo),
        # disambiguate by suffixing the filename slug. Identical (repo, file)
        # pairs still raise so true duplicates are caught.
        model_id = repo_slug
        existing = self._models.get(model_id)
        if existing is not None:
            if existing.filename == filename:
                raise ValueError(f"Model '{model_id}' is already registered")
            file_slug = _slugify(filename)
            model_id = f"{repo_slug}--{file_slug}"
            if model_id in self._models:
                raise ValueError(f"Model '{model_id}' is already registered")

        entry = ModelEntry(
            id=model_id,
            repo_id=repo_id,
            filename=filename,
            stage=stage,
            builtin=builtin,
            extra_files=list(extra_files) if extra_files else [],
        )
        # If every file in the bundle is already in the HF cache (e.g.
        # previously downloaded via a provider's load(), which bypasses
        # this registry), reflect that immediately so the Settings UI
        # doesn't offer a redundant download.
        if all(self._is_cached(repo_id, f) for f in entry.all_files):
            entry.status = ModelStatus.READY
        self._models[model_id] = entry
        return entry

    def _is_cached(self, repo_id: str, filename: str) -> bool:
        cached = try_to_load_from_cache(
            repo_id, filename, cache_dir=str(self._cache_dir),
        )
        # try_to_load_from_cache returns the path string when cached,
        # a _CACHED_NO_EXIST sentinel for a known-missing file, or None.
        return isinstance(cached, str)

    def get(self, model_id: str) -> ModelEntry:
        try:
            return self._models[model_id]
        except KeyError:
            raise KeyError(f"Model '{model_id}' not found")

    def remove(self, model_id: str) -> None:
        entry = self.get(model_id)
        if entry.builtin:
            raise PermissionError(f"Cannot remove built-in model '{model_id}'")
        del self._models[model_id]

    def list_all(self) -> list[ModelEntry]:
        return list(self._models.values())

    async def download(
        self,
        model_id: str,
        model_manager: "ModelManager",
        event_bus: "EventBus",
    ) -> Path:
        """Download every file in a model entry and update its status.

        Returns the path of the primary file. Bundled entries (with
        `extra_files`) fetch all files sequentially; per-file progress
        is folded into a single overall fraction for the entry.

        Cancellable: call `cancel(model_id)` from another coroutine to
        abort the download at the next chunk boundary. Partial bytes
        already on disk (`.incomplete` blob) are preserved so the next
        download() resumes from where it left off.
        """
        entry = self.get(model_id)

        if entry.status in (ModelStatus.READY, ModelStatus.DOWNLOADING):
            raise ValueError(
                f"Model '{model_id}' is already {entry.status.value}"
            )

        entry.status = ModelStatus.DOWNLOADING
        entry.download_progress = 0.0
        cancel_event = threading.Event()
        self._cancel_events[model_id] = cancel_event

        await event_bus.publish("model_download_progress", {
            "model_id": model_id, "progress": 0.0,
        })

        files = entry.all_files
        total_files = len(files)
        primary_path: Path | None = None

        # The progress callback runs on a worker thread (hf_hub_download
        # is sync); reach back into the event loop to publish SSE events.
        # Throttle by integer-percent so a multi-GB file produces ~100
        # events instead of one per chunk.
        loop = asyncio.get_running_loop()
        last_published_pct = [-1]

        def _per_file_progress(file_index: int):
            """Closure that maps a (current_bytes, total_bytes) tick from
            hf_hub_download into the entry's overall download_progress,
            publishes a throttled SSE event, and raises DownloadCancelled
            if cancel_event is set."""
            def cb(current: int, total: int) -> None:
                if cancel_event.is_set():
                    raise DownloadCancelled()
                if total <= 0:
                    return
                file_fraction = min(1.0, current / total)
                progress = (file_index + file_fraction) / total_files
                entry.download_progress = progress
                pct = int(progress * 100)
                if pct != last_published_pct[0]:
                    last_published_pct[0] = pct
                    asyncio.run_coroutine_threadsafe(
                        event_bus.publish("model_download_progress", {
                            "model_id": model_id, "progress": progress,
                        }),
                        loop,
                    )
            return cb

        try:
            for index, fname in enumerate(files):
                path = await model_manager.ensure_model(
                    entry.repo_id, fname,
                    progress=_per_file_progress(index),
                )
                if index == 0:
                    primary_path = path
                # Snap to the end-of-file mark; the callback may have
                # last reported a slightly-lower value due to tqdm
                # batching its final tick.
                entry.download_progress = (index + 1) / total_files
                await event_bus.publish("model_download_progress", {
                    "model_id": model_id,
                    "progress": entry.download_progress,
                })
            entry.status = ModelStatus.READY
            entry.download_progress = None
            await event_bus.publish("model_download_complete", {
                "model_id": model_id,
            })
            assert primary_path is not None  # files is non-empty by construction
            return primary_path
        except DownloadCancelled:
            await event_bus.publish("model_download_cancelled", {
                "model_id": model_id,
            })
            raise
        except asyncio.CancelledError:
            # External task cancel (e.g. server shutdown). Skip event
            # publish — loop may be tearing down — but ensure state
            # cleanup via the finally block.
            raise
        except Exception:
            await event_bus.publish("model_download_error", {
                "model_id": model_id, "error": "Download failed",
            })
            raise
        finally:
            # Guarantee state cleanup regardless of exit path (success,
            # cancel, error, asyncio cancellation, KeyboardInterrupt).
            if entry.status != ModelStatus.READY:
                entry.status = ModelStatus.NOT_DOWNLOADED
                entry.download_progress = None
            self._cancel_events.pop(model_id, None)

    def uncache(self, model_id: str) -> bool:
        """Delete every cached file for this entry from disk.

        Returns True if files were removed, False if nothing was cached.
        Raises KeyError if model_id is unknown, ValueError if a download
        is in flight (caller must cancel first).

        The registry entry itself is preserved — built-in entries stay
        available for re-download via the Settings UI. Any other entry
        sharing the same repo_id is also flipped back to NOT_DOWNLOADED
        because the underlying cache directory is shared.
        """
        entry = self.get(model_id)  # raises KeyError
        if entry.status == ModelStatus.DOWNLOADING:
            raise ValueError(
                f"Model '{model_id}' is currently downloading — cancel first"
            )

        # HF cache layout: <cache_dir>/models--{org}--{name}/...
        # Deleting this directory removes all snapshots/blobs/refs for the
        # repo, which collectively own every file we registered from it.
        repo_dir = self._cache_dir / f"models--{entry.repo_id.replace('/', '--')}"
        existed = repo_dir.exists()
        if existed:
            shutil.rmtree(repo_dir)

        # Any other entry that pointed at this repo is now uncached too.
        for other in self._models.values():
            if other.repo_id == entry.repo_id:
                other.status = ModelStatus.NOT_DOWNLOADED
                other.download_progress = None

        return existed

    def cancel(self, model_id: str) -> bool:
        """Request cancellation of an in-progress download.

        Returns True if a download was running and the cancel was
        signalled; False if the model is registered but not currently
        downloading. Raises KeyError if model_id is unknown.

        Note: `hf_hub_download` runs on a worker thread and the cancel
        takes effect at the next progress callback (every ~chunk).
        Bytes already written to the `.incomplete` blob are preserved
        so the next `download()` resumes from where it stopped.
        """
        entry = self.get(model_id)  # raises KeyError if unknown
        event = self._cancel_events.get(model_id)
        if event is None or entry.status != ModelStatus.DOWNLOADING:
            return False
        event.set()
        return True
