from __future__ import annotations
from pathlib import Path
from unittest.mock import patch

import pytest

from neko.runtime.hf_resolver import resolve, ResolvedFile


@pytest.fixture
def fake_metadata():
    class M:
        size = 1024
        etag = "abc123etag"
        commit_hash = "deadbeef"
        location = "https://huggingface.co/org/repo/resolve/main/file.bin"
    return M()


async def test_resolve_computes_blob_path(tmp_path: Path, fake_metadata) -> None:
    with (
        patch("neko.runtime.hf_resolver.hf_hub_url", return_value=fake_metadata.location),
        patch(
            "neko.runtime.hf_resolver.get_hf_file_metadata",
            return_value=fake_metadata,
        ),
    ):
        resolved = await resolve("org/repo", "file.bin", cache_dir=tmp_path)

    assert resolved == ResolvedFile(
        url=fake_metadata.location,
        etag="abc123etag",
        sha256=None,
        size=1024,
        blob_path=tmp_path / "models--org--repo" / "blobs" / "abc123etag",
        snapshot_path=tmp_path / "models--org--repo" / "snapshots" / "deadbeef" / "file.bin",
        commit_hash="deadbeef",
    )


async def test_commit_writes_layout(tmp_path: Path) -> None:
    from neko.runtime.hf_resolver import commit, ResolvedFile

    blob = tmp_path / "models--org--repo" / "blobs" / "etag123"
    snap = tmp_path / "models--org--repo" / "snapshots" / "commitabc" / "file.bin"
    blob.parent.mkdir(parents=True)
    part = tmp_path / "file.bin.part"
    part.write_bytes(b"hello")

    resolved = ResolvedFile(
        url="u", etag="etag123", sha256=None, size=5,
        blob_path=blob, snapshot_path=snap, commit_hash="commitabc",
    )
    await commit(resolved, part)

    assert blob.read_bytes() == b"hello"
    assert snap.is_symlink()
    assert snap.resolve() == blob.resolve()
    refs = tmp_path / "models--org--repo" / "refs" / "main"
    assert refs.read_text() == "commitabc"
    assert not part.exists()


async def test_commit_is_idempotent(tmp_path: Path) -> None:
    from neko.runtime.hf_resolver import commit, ResolvedFile

    blob = tmp_path / "models--org--repo" / "blobs" / "e"
    snap = tmp_path / "models--org--repo" / "snapshots" / "c" / "f.bin"
    blob.parent.mkdir(parents=True)
    part = tmp_path / "f.bin.part"
    part.write_bytes(b"x")

    resolved = ResolvedFile(
        url="u", etag="e", sha256=None, size=1,
        blob_path=blob, snapshot_path=snap, commit_hash="c",
    )
    await commit(resolved, part)
    # Second call should not raise even though .part is gone.
    await commit(resolved, part)
    assert blob.read_bytes() == b"x"


def test_is_cached_true_when_blob_and_snapshot_present(tmp_path: Path) -> None:
    from neko.runtime.hf_resolver import is_cached, ResolvedFile

    blob = tmp_path / "models--org--repo" / "blobs" / "e"
    snap = tmp_path / "models--org--repo" / "snapshots" / "c" / "f.bin"
    blob.parent.mkdir(parents=True)
    snap.parent.mkdir(parents=True)
    blob.write_bytes(b"x")
    snap.symlink_to(blob)

    resolved = ResolvedFile(
        url="u", etag="e", sha256=None, size=1,
        blob_path=blob, snapshot_path=snap, commit_hash="c",
    )
    assert is_cached(resolved) is True


def test_is_cached_false_when_only_blob(tmp_path: Path) -> None:
    from neko.runtime.hf_resolver import is_cached, ResolvedFile

    blob = tmp_path / "blobs" / "e"
    blob.parent.mkdir(parents=True)
    blob.write_bytes(b"x")
    resolved = ResolvedFile(
        url="u", etag="e", sha256=None, size=1,
        blob_path=blob,
        snapshot_path=tmp_path / "snapshots" / "c" / "f.bin",
        commit_hash="c",
    )
    assert is_cached(resolved) is False
