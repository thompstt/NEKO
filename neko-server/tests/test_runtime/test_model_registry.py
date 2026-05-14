"""Tests for the model registry."""
from __future__ import annotations

import pytest
from pathlib import Path

from neko.runtime.model_registry import ModelRegistry, ModelEntry, ModelStatus
from neko.runtime.event_bus import EventBus


@pytest.fixture
def registry(tmp_path):
    return ModelRegistry(cache_dir=tmp_path)


class TestModelRegistryCore:
    def test_add_builtin(self, registry):
        entry = registry.add(
            repo_id="ogkalu/comic-text-and-bubble-detector",
            filename="detector.onnx",
            stage="detect",
            builtin=True,
        )
        assert entry.id == "ogkalu-comic-text-and-bubble-detector"
        assert entry.builtin is True
        assert entry.status == ModelStatus.NOT_DOWNLOADED

    def test_add_custom(self, registry):
        entry = registry.add(
            repo_id="user/my-model",
            filename="model.onnx",
            stage="detect",
        )
        assert entry.id == "user-my-model"
        assert entry.builtin is False

    def test_add_duplicate_raises(self, registry):
        registry.add(repo_id="user/m", filename="m.onnx", stage="detect")
        with pytest.raises(ValueError, match="already registered"):
            registry.add(repo_id="user/m", filename="m.onnx", stage="detect")

    def test_add_disambiguates_second_file_from_same_repo(self, registry):
        first = registry.add(repo_id="org/repo", filename="a.gguf", stage="ocr")
        second = registry.add(repo_id="org/repo", filename="b.gguf", stage="ocr")
        assert first.id != second.id
        assert first.id == "org-repo"
        assert "a-gguf" not in first.id  # short id preserved on first add
        assert second.id.endswith("b-gguf")

    def test_add_detects_already_cached_file(self, registry, monkeypatch):
        """If the file is already in the HF cache, status starts as READY."""
        import neko.runtime.model_registry as mr

        def fake_try_to_load_from_cache(repo_id, filename, cache_dir=None):
            # Pretend this specific file is cached
            if repo_id == "user/cached" and filename == "model.onnx":
                return "/fake/cache/path/model.onnx"
            return None

        monkeypatch.setattr(mr, "try_to_load_from_cache", fake_try_to_load_from_cache)
        cached_entry = registry.add(repo_id="user/cached", filename="model.onnx", stage="detect")
        uncached_entry = registry.add(repo_id="user/uncached", filename="m.onnx", stage="detect")
        assert cached_entry.status == ModelStatus.READY
        assert uncached_entry.status == ModelStatus.NOT_DOWNLOADED

    def test_add_bundle_ready_only_when_all_files_cached(self, registry, monkeypatch):
        """A bundle entry (main + extra_files) is READY only if every file is cached."""
        import neko.runtime.model_registry as mr

        cached_set = {("org/bundle", "main.gguf")}  # mmproj is NOT cached

        def fake(repo_id, filename, cache_dir=None):
            return "/path" if (repo_id, filename) in cached_set else None

        monkeypatch.setattr(mr, "try_to_load_from_cache", fake)
        partial = registry.add(
            repo_id="org/bundle",
            filename="main.gguf",
            extra_files=["mmproj.gguf"],
            stage="ocr",
        )
        assert partial.status == ModelStatus.NOT_DOWNLOADED

        cached_set.add(("org/bundle", "mmproj.gguf"))
        # Reset registry and re-add — now both files cached
        registry._models.clear()
        full = registry.add(
            repo_id="org/bundle",
            filename="main.gguf",
            extra_files=["mmproj.gguf"],
            stage="ocr",
        )
        assert full.status == ModelStatus.READY
        assert full.all_files == ["main.gguf", "mmproj.gguf"]

    def test_list_all(self, registry):
        registry.add(repo_id="a/b", filename="x.onnx", stage="detect")
        registry.add(repo_id="c/d", filename="y.onnx", stage="ocr")
        assert len(registry.list_all()) == 2

    def test_get_by_id(self, registry):
        registry.add(repo_id="a/b", filename="x.onnx", stage="detect")
        entry = registry.get("a-b")
        assert entry.repo_id == "a/b"

    def test_get_unknown_raises(self, registry):
        with pytest.raises(KeyError):
            registry.get("nonexistent")

    def test_remove_custom(self, registry):
        registry.add(repo_id="a/b", filename="x.onnx", stage="detect")
        registry.remove("a-b")
        assert len(registry.list_all()) == 0

    def test_remove_builtin_raises(self, registry):
        registry.add(repo_id="a/b", filename="x.onnx", stage="detect", builtin=True)
        with pytest.raises(PermissionError, match="built-in"):
            registry.remove("a-b")

    def test_remove_unknown_raises(self, registry):
        with pytest.raises(KeyError):
            registry.remove("nope")

    def test_status_ready_when_set(self, registry):
        entry = registry.add(
            repo_id="ogkalu/comic-text-and-bubble-detector",
            filename="detector.onnx",
            stage="detect",
        )
        entry.status = ModelStatus.READY
        assert registry.get(entry.id).status == ModelStatus.READY


class TestModelRegistryUncache:
    def test_uncache_unknown_raises(self, registry):
        with pytest.raises(KeyError):
            registry.uncache("nope")

    def test_uncache_during_download_raises(self, registry):
        entry = registry.add(repo_id="org/m", filename="m.gguf", stage="ocr")
        entry.status = ModelStatus.DOWNLOADING
        with pytest.raises(ValueError, match="downloading"):
            registry.uncache("org-m")

    def test_uncache_with_no_files_returns_false(self, registry):
        registry.add(repo_id="org/m", filename="m.gguf", stage="ocr")
        # Nothing on disk to remove
        assert registry.uncache("org-m") is False

    def test_uncache_deletes_repo_dir_and_resets_status(self, registry, tmp_path):
        entry = registry.add(repo_id="org/m", filename="m.gguf", stage="ocr")
        entry.status = ModelStatus.READY  # pretend it was downloaded

        # Simulate the HF cache layout for this repo
        repo_dir = tmp_path / "models--org--m"
        (repo_dir / "snapshots" / "abc").mkdir(parents=True)
        (repo_dir / "blobs").mkdir()
        (repo_dir / "blobs" / "deadbeef").write_bytes(b"x" * 1024)

        assert registry.uncache("org-m") is True
        assert not repo_dir.exists()
        assert registry.get("org-m").status == ModelStatus.NOT_DOWNLOADED
        assert registry.get("org-m").download_progress is None

    def test_uncache_resets_all_entries_sharing_repo(self, registry, tmp_path):
        """A repo registered twice (disambiguated by filename) — uncache
        on one entry resets both, since the cache dir is per-repo."""
        a = registry.add(repo_id="org/r", filename="a.gguf", stage="ocr")
        b = registry.add(repo_id="org/r", filename="b.gguf", stage="ocr")
        a.status = ModelStatus.READY
        b.status = ModelStatus.READY

        repo_dir = tmp_path / "models--org--r"
        repo_dir.mkdir()
        (repo_dir / "blob").write_bytes(b"x")

        registry.uncache(a.id)
        assert registry.get(a.id).status == ModelStatus.NOT_DOWNLOADED
        assert registry.get(b.id).status == ModelStatus.NOT_DOWNLOADED
