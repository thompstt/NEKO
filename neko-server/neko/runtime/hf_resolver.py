"""HF Hub metadata resolution and cache layout writing."""
from __future__ import annotations

import asyncio
import os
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


async def commit(resolved: ResolvedFile, part_path: Path) -> None:
    """Move part_path to blob_path, write snapshot symlink, write refs/main."""
    if is_cached(resolved) and not part_path.exists():
        return  # idempotent: already committed

    resolved.blob_path.parent.mkdir(parents=True, exist_ok=True)
    resolved.snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    refs_dir = resolved.blob_path.parent.parent / "refs"
    refs_dir.mkdir(parents=True, exist_ok=True)

    if part_path.exists():
        os.replace(part_path, resolved.blob_path)

    if resolved.snapshot_path.is_symlink() or resolved.snapshot_path.exists():
        resolved.snapshot_path.unlink()
    try:
        rel = os.path.relpath(resolved.blob_path, resolved.snapshot_path.parent)
        resolved.snapshot_path.symlink_to(rel)
    except OSError:
        import shutil
        shutil.copy2(resolved.blob_path, resolved.snapshot_path)

    (refs_dir / "main").write_text(resolved.commit_hash)


def is_cached(resolved: ResolvedFile) -> bool:
    return (
        resolved.blob_path.exists()
        and (resolved.snapshot_path.is_symlink() or resolved.snapshot_path.exists())
    )
