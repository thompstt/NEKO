"""Tests for the model registry."""
from __future__ import annotations

import pytest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from neko.runtime.model_registry import ModelRegistry, ModelEntry, ModelStatus, DownloadCancelled
from neko.runtime.event_bus import EventBus
from neko.runtime.model_manager import ModelManager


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


class TestModelRegistryDownload:
    @pytest.fixture
    def event_bus(self):
        return EventBus()

    async def test_download_updates_status(self, registry, event_bus, tmp_path):
        registry.add(repo_id="test/model", filename="m.onnx", stage="detect")
        entry = registry.get("test-model")
        assert entry.status == ModelStatus.NOT_DOWNLOADED

        mock_mm = MagicMock(spec=ModelManager)
        fake_path = tmp_path / "m.onnx"
        fake_path.write_bytes(b"fake")
        mock_mm.ensure_model = AsyncMock(return_value=fake_path)

        await registry.download("test-model", mock_mm, event_bus)
        assert entry.status == ModelStatus.READY

    async def test_download_unknown_raises(self, registry, event_bus):
        mock_mm = MagicMock(spec=ModelManager)
        with pytest.raises(KeyError):
            await registry.download("nope", mock_mm, event_bus)

    async def test_download_already_ready_raises(self, registry, event_bus):
        registry.add(repo_id="test/model", filename="m.onnx", stage="detect")
        entry = registry.get("test-model")
        entry.status = ModelStatus.READY
        mock_mm = MagicMock(spec=ModelManager)
        with pytest.raises(ValueError, match="already"):
            await registry.download("test-model", mock_mm, event_bus)

    async def test_download_publishes_complete_event(self, registry, event_bus, tmp_path):
        registry.add(repo_id="test/model", filename="m.onnx", stage="detect")
        mock_mm = MagicMock(spec=ModelManager)
        fake_path = tmp_path / "m.onnx"
        fake_path.write_bytes(b"fake")
        mock_mm.ensure_model = AsyncMock(return_value=fake_path)

        events = []
        queue = event_bus.subscribe()
        await registry.download("test-model", mock_mm, event_bus)
        while not queue.empty():
            events.append(await queue.get())
        event_bus.unsubscribe(queue)

        model_ids = [e.get("model_id") for e in events]
        assert "test-model" in model_ids

    async def test_download_error_resets_status(self, registry, event_bus):
        registry.add(repo_id="test/model", filename="m.onnx", stage="detect")
        mock_mm = MagicMock(spec=ModelManager)
        mock_mm.ensure_model = AsyncMock(side_effect=Exception("Network error"))

        with pytest.raises(Exception, match="Network error"):
            await registry.download("test-model", mock_mm, event_bus)

        entry = registry.get("test-model")
        assert entry.status == ModelStatus.NOT_DOWNLOADED

    async def test_download_fetches_all_bundle_files(self, registry, event_bus, tmp_path):
        """A bundled entry fetches its main file plus every extra_file."""
        registry.add(
            repo_id="org/bundle",
            filename="main.gguf",
            extra_files=["mmproj.gguf"],
            stage="ocr",
        )

        mock_mm = MagicMock(spec=ModelManager)
        fake_main = tmp_path / "main.gguf"
        fake_mmproj = tmp_path / "mmproj.gguf"
        fake_main.write_bytes(b"main")
        fake_mmproj.write_bytes(b"mmproj")

        async def fake_ensure(repo_id, filename, progress=None):
            return tmp_path / filename

        mock_mm.ensure_model = AsyncMock(side_effect=fake_ensure)

        primary = await registry.download("org-bundle", mock_mm, event_bus)
        assert primary == fake_main  # primary path is the first file
        assert mock_mm.ensure_model.await_count == 2
        called_files = [c.args[1] for c in mock_mm.ensure_model.await_args_list]
        assert called_files == ["main.gguf", "mmproj.gguf"]
        assert registry.get("org-bundle").status == ModelStatus.READY

    async def test_download_reports_byte_level_progress(self, registry, event_bus, tmp_path):
        """Per-byte progress from ensure_model flows into entry.download_progress.

        Single-file entry — progress should advance smoothly from 0 to 1
        within the one file, not jump from 0 to 1 only at completion.
        """
        registry.add(repo_id="org/single", filename="model.bin", stage="ocr")
        observed: list[float] = []

        async def fake_ensure(repo_id, filename, progress=None):
            # Simulate hf_hub_download firing progress at 25/50/75/100%
            if progress is not None:
                progress(25, 100)
                observed.append(registry.get("org-single").download_progress or 0.0)
                progress(50, 100)
                observed.append(registry.get("org-single").download_progress or 0.0)
                progress(75, 100)
                observed.append(registry.get("org-single").download_progress or 0.0)
                progress(100, 100)
                observed.append(registry.get("org-single").download_progress or 0.0)
            return tmp_path / filename

        mock_mm = MagicMock(spec=ModelManager)
        mock_mm.ensure_model = AsyncMock(side_effect=fake_ensure)

        # Pre-create the file so primary_path resolution works
        (tmp_path / "model.bin").write_bytes(b"data")

        await registry.download("org-single", mock_mm, event_bus)

        assert observed == [0.25, 0.5, 0.75, 1.0], (
            f"download_progress did not track per-byte updates: {observed}"
        )

    async def test_download_bundle_reports_byte_level_progress_across_files(
        self, registry, event_bus, tmp_path
    ):
        """A 2-file bundle: byte progress in file 1 maps to 0→0.5; file 2 to 0.5→1.0."""
        registry.add(
            repo_id="org/bundle",
            filename="main.gguf",
            extra_files=["mmproj.gguf"],
            stage="ocr",
        )
        observed: list[float] = []

        async def fake_ensure(repo_id, filename, progress=None):
            if progress is not None:
                progress(50, 100)  # halfway through this file
                observed.append(registry.get("org-bundle").download_progress or 0.0)
                progress(100, 100)
                observed.append(registry.get("org-bundle").download_progress or 0.0)
            return tmp_path / filename

        mock_mm = MagicMock(spec=ModelManager)
        mock_mm.ensure_model = AsyncMock(side_effect=fake_ensure)
        (tmp_path / "main.gguf").write_bytes(b"main")
        (tmp_path / "mmproj.gguf").write_bytes(b"mmproj")

        await registry.download("org-bundle", mock_mm, event_bus)

        # File 1 at 50% → 0.25, file 1 at 100% → 0.5,
        # file 2 at 50% → 0.75, file 2 at 100% → 1.0
        assert observed == [0.25, 0.5, 0.75, 1.0], observed

    async def test_download_bundle_failure_on_extra_resets_status(
        self, registry, event_bus, tmp_path
    ):
        """If an extra file fails to download, the entry returns to NOT_DOWNLOADED."""
        registry.add(
            repo_id="org/bundle",
            filename="main.gguf",
            extra_files=["mmproj.gguf"],
            stage="ocr",
        )
        mock_mm = MagicMock(spec=ModelManager)

        async def maybe_fail(repo_id, filename, progress=None):
            if filename == "mmproj.gguf":
                raise Exception("Mid-bundle failure")
            return tmp_path / filename

        mock_mm.ensure_model = AsyncMock(side_effect=maybe_fail)

        with pytest.raises(Exception, match="Mid-bundle failure"):
            await registry.download("org-bundle", mock_mm, event_bus)
        assert registry.get("org-bundle").status == ModelStatus.NOT_DOWNLOADED


class TestModelRegistryCancel:
    @pytest.fixture
    def event_bus(self):
        return EventBus()

    def test_cancel_unknown_model_raises(self, registry):
        with pytest.raises(KeyError):
            registry.cancel("nope")

    def test_cancel_when_not_downloading_returns_false(self, registry):
        registry.add(repo_id="user/m", filename="m.onnx", stage="detect")
        # Status is NOT_DOWNLOADED; no active cancel_event registered.
        assert registry.cancel("user-m") is False

    async def test_cancel_during_download_aborts_and_resets_status(
        self, registry, event_bus, tmp_path
    ):
        """cancel() flips an event the progress callback observes; the
        download raises DownloadCancelled and status resets to NOT_DOWNLOADED."""
        registry.add(repo_id="org/big", filename="big.gguf", stage="ocr")

        # Simulate ensure_model calling the progress callback repeatedly.
        # After the first tick we issue the cancel; the next tick should
        # see the event and raise DownloadCancelled.
        async def slow_ensure(repo_id, filename, progress=None):
            assert progress is not None
            progress(10, 100)
            # The download() coroutine has registered the cancel event by
            # this point; invoke registry.cancel from a "user" trigger.
            assert registry.cancel("org-big") is True
            progress(20, 100)  # This tick raises DownloadCancelled
            return tmp_path / filename  # unreached

        mock_mm = MagicMock(spec=ModelManager)
        mock_mm.ensure_model = AsyncMock(side_effect=slow_ensure)

        with pytest.raises(DownloadCancelled):
            await registry.download("org-big", mock_mm, event_bus)

        entry = registry.get("org-big")
        assert entry.status == ModelStatus.NOT_DOWNLOADED
        assert entry.download_progress is None
        # cancel_events should be cleaned up so a fresh download can start
        assert "org-big" not in registry._cancel_events

    async def test_cancel_publishes_cancelled_event(
        self, registry, event_bus, tmp_path
    ):
        registry.add(repo_id="org/big", filename="big.gguf", stage="ocr")

        async def slow_ensure(repo_id, filename, progress=None):
            progress(10, 100)
            registry.cancel("org-big")
            progress(20, 100)

        mock_mm = MagicMock(spec=ModelManager)
        mock_mm.ensure_model = AsyncMock(side_effect=slow_ensure)

        queue = event_bus.subscribe()
        with pytest.raises(DownloadCancelled):
            await registry.download("org-big", mock_mm, event_bus)
        events = []
        while not queue.empty():
            events.append(await queue.get())
        event_bus.unsubscribe(queue)

        # A model_download_cancelled event for this model should be present
        cancelled_events = [e for e in events if "cancelled" in str(e).lower()]
        assert any(e.get("model_id") == "org-big" for e in cancelled_events)

    async def test_cancel_does_not_touch_cache_files(
        self, registry, event_bus, tmp_path, monkeypatch
    ):
        """Cancellation must NOT delete partial files — resume requires them.

        The registry only flips an event and resets in-memory status; it
        never touches the cache directory directly. We verify this by
        creating a fake .incomplete file before the cancel and confirming
        it's still there after.
        """
        registry.add(repo_id="org/big", filename="big.gguf", stage="ocr")

        incomplete = tmp_path / "big.gguf.incomplete"
        incomplete.write_bytes(b"partial bytes")

        async def slow_ensure(repo_id, filename, progress=None):
            progress(10, 100)
            registry.cancel("org-big")
            progress(20, 100)

        mock_mm = MagicMock(spec=ModelManager)
        mock_mm.ensure_model = AsyncMock(side_effect=slow_ensure)

        with pytest.raises(DownloadCancelled):
            await registry.download("org-big", mock_mm, event_bus)

        assert incomplete.exists()
        assert incomplete.read_bytes() == b"partial bytes"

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

    async def test_cancel_then_re_download_works(
        self, registry, event_bus, tmp_path
    ):
        """After a cancel, a subsequent download() call should succeed —
        the registry must not be stuck in a 'cancel pending' state."""
        registry.add(repo_id="org/big", filename="big.gguf", stage="ocr")

        call_count = {"n": 0}

        async def stateful(repo_id, filename, progress=None):
            call_count["n"] += 1
            if call_count["n"] == 1:
                # First call: cancel mid-flight
                progress(10, 100)
                registry.cancel("org-big")
                progress(20, 100)
            else:
                # Second call: complete normally
                progress(100, 100)
                return tmp_path / filename

        mock_mm = MagicMock(spec=ModelManager)
        mock_mm.ensure_model = AsyncMock(side_effect=stateful)

        with pytest.raises(DownloadCancelled):
            await registry.download("org-big", mock_mm, event_bus)
        # Now retry — should succeed
        result = await registry.download("org-big", mock_mm, event_bus)
        assert result == tmp_path / "big.gguf"
        assert registry.get("org-big").status == ModelStatus.READY
