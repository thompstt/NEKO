"""Model registry: tracks available models and their download status."""
from __future__ import annotations

import re
import shutil
from enum import Enum
from pathlib import Path
from dataclasses import dataclass, field

from huggingface_hub import try_to_load_from_cache


class ModelStatus(str, Enum):
    NOT_DOWNLOADED = "not_downloaded"
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    READY = "ready"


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
