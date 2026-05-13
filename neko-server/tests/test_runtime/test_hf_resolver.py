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
