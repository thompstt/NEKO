"""HF Hub metadata resolution and cache layout writing."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

from huggingface_hub import hf_hub_url, get_hf_file_metadata


@dataclass(frozen=True)
class ResolvedFile:
    url: str
    etag: str
    sha256: str | None
    size: int
    blob_path: Path
    snapshot_path: Path
    commit_hash: str


def _repo_dir(cache_dir: Path, repo_id: str) -> Path:
    return cache_dir / f"models--{repo_id.replace('/', '--')}"


async def resolve(repo_id: str, filename: str, cache_dir: Path) -> ResolvedFile:
    """Fetch HF metadata for (repo_id, filename) and compute the cache paths."""
    url = hf_hub_url(repo_id, filename)
    metadata = await asyncio.to_thread(get_hf_file_metadata, url)

    repo = _repo_dir(cache_dir, repo_id)
    return ResolvedFile(
        url=metadata.location,
        etag=metadata.etag,
        sha256=getattr(metadata, "sha256", None),
        size=metadata.size,
        blob_path=repo / "blobs" / metadata.etag,
        snapshot_path=repo / "snapshots" / metadata.commit_hash / filename,
        commit_hash=metadata.commit_hash,
    )
