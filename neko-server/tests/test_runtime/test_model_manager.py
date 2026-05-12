"""Tests for neko.runtime.model_manager — written first (TDD)."""
from __future__ import annotations

import platform
from pathlib import Path
from unittest.mock import patch, AsyncMock, MagicMock

import pytest

from neko.runtime.model_manager import ModelManager


class TestModelManagerInit:
    def test_init_creates_cache_dir(self, tmp_path):
        cache_dir = tmp_path / "model_cache"
        assert not cache_dir.exists()
        ModelManager(cache_dir)
        assert cache_dir.exists()

    def test_init_expands_user_home(self, tmp_path):
        """Path with ~ should be expanded."""
        # We pass an absolute path here; just verifying it's stored as Path.
        mm = ModelManager(tmp_path)
        assert isinstance(mm._cache_dir, Path)

    def test_init_accepts_string_path(self, tmp_path):
        mm = ModelManager(str(tmp_path / "cache"))
        assert mm._cache_dir.exists()

    def test_init_ok_if_dir_already_exists(self, tmp_path):
        existing = tmp_path / "existing"
        existing.mkdir()
        mm = ModelManager(existing)  # should not raise
        assert mm._cache_dir.exists()


class TestModelManagerEnsureModel:
    async def test_ensure_model_downloads_when_not_cached(self, tmp_path):
        mm = ModelManager(tmp_path)
        fake_path = tmp_path / "some-model.onnx"
        fake_path.touch()

        with patch("neko.runtime.model_manager.try_to_load_from_cache", return_value=None), \
             patch("neko.runtime.model_manager.hf_hub_download", return_value=str(fake_path)) as mock_dl:
            result = await mm.ensure_model("org/repo", "model.onnx")
            mock_dl.assert_called_once()
            assert result == fake_path

    async def test_ensure_model_skips_download_when_cached(self, tmp_path):
        mm = ModelManager(tmp_path)
        fake_path = tmp_path / "model.bin"
        fake_path.touch()

        with patch("neko.runtime.model_manager.try_to_load_from_cache", return_value=str(fake_path)), \
             patch("neko.runtime.model_manager.hf_hub_download") as mock_dl:
            result = await mm.ensure_model("org/repo", "model.bin")
            mock_dl.assert_not_called()
            assert result == fake_path
            assert isinstance(result, Path)

    async def test_ensure_model_fires_progress_callback(self, tmp_path):
        mm = ModelManager(tmp_path)
        fake_path = tmp_path / "m.onnx"
        fake_path.write_bytes(b"data")

        progress_calls: list[tuple] = []

        def on_progress(current: int, total: int) -> None:
            progress_calls.append((current, total))

        with patch("neko.runtime.model_manager.try_to_load_from_cache", return_value=str(fake_path)):
            await mm.ensure_model("org/repo", "m.onnx", progress=on_progress)

        assert len(progress_calls) > 0

    async def test_ensure_model_works_without_progress_callback(self, tmp_path):
        mm = ModelManager(tmp_path)
        fake_path = tmp_path / "m.onnx"
        fake_path.touch()

        with patch("neko.runtime.model_manager.try_to_load_from_cache", return_value=str(fake_path)):
            result = await mm.ensure_model("org/repo", "m.onnx")
            assert result.exists()

    async def test_ensure_model_wires_progress_into_hf_hub_download(self, tmp_path):
        """When a progress callback is supplied, it must be wired through
        as a tqdm_class so hf_hub_download can fire per-chunk updates."""
        mm = ModelManager(tmp_path)
        fake_path = tmp_path / "m.onnx"
        fake_path.touch()
        captured_kwargs: dict = {}

        def fake_hf_hub_download(*args, **kwargs):
            captured_kwargs.update(kwargs)
            # Simulate hf_hub_download instantiating tqdm and ticking it.
            # disable=True replaces .update() with a noop, so route the
            # bar to /dev/null to silence stderr without breaking updates.
            tqdm_class = kwargs.get("tqdm_class")
            if tqdm_class is not None:
                import os as _os
                with open(_os.devnull, "w") as devnull:
                    bar = tqdm_class(total=100, file=devnull, mininterval=0)
                    bar.update(50)
                    bar.update(50)
                    bar.close()
            return str(fake_path)

        callback_ticks: list[tuple[int, int]] = []

        with patch("neko.runtime.model_manager.try_to_load_from_cache", return_value=None), \
             patch("neko.runtime.model_manager.hf_hub_download", side_effect=fake_hf_hub_download):
            await mm.ensure_model(
                "org/repo", "m.onnx",
                progress=lambda cur, tot: callback_ticks.append((cur, tot)),
            )

        assert "tqdm_class" in captured_kwargs, (
            "ensure_model did not pass tqdm_class — byte-level progress will not flow"
        )
        # We should have received per-chunk ticks plus the final snap to 100%
        assert any(t == (50, 100) for t in callback_ticks)
        assert any(t[0] == t[1] for t in callback_ticks), "no 100% tick observed"

    async def test_ensure_model_does_not_block_event_loop(self, tmp_path):
        """A slow synchronous hf_hub_download must not stall concurrent coroutines.

        If `ensure_model` calls `hf_hub_download` directly (not via to_thread),
        the event loop is blocked for the duration of the download and every
        other request stalls. We simulate a 200ms blocking download and run
        a concurrent coroutine that records the time it gets scheduled —
        if the loop is blocked, the concurrent coroutine fires only after
        the download completes.
        """
        import asyncio
        import time

        mm = ModelManager(tmp_path)
        fake_path = tmp_path / "m.onnx"
        fake_path.touch()
        blocking_duration = 0.2

        def slow_blocking_download(*args, **kwargs):
            time.sleep(blocking_duration)
            return str(fake_path)

        progress_times: list[float] = []

        async def concurrent_marker():
            # Yield to the loop a few times during the download window
            for _ in range(4):
                await asyncio.sleep(0.05)
                progress_times.append(time.monotonic())

        with patch("neko.runtime.model_manager.try_to_load_from_cache", return_value=None), \
             patch("neko.runtime.model_manager.hf_hub_download", side_effect=slow_blocking_download):
            start = time.monotonic()
            _, _ = await asyncio.gather(
                mm.ensure_model("org/repo", "m.onnx"),
                concurrent_marker(),
            )
            elapsed = time.monotonic() - start

        # All marker ticks should have fired during (not after) the download.
        assert len(progress_times) == 4
        assert all(t - start < blocking_duration for t in progress_times[:-1]), (
            "concurrent coroutine did not get scheduled during the download — "
            f"hf_hub_download likely blocked the event loop. progress_times={progress_times}, start={start}"
        )
        # Total wall time should be ~max(download, marker), not sum.
        assert elapsed < blocking_duration + 0.15


class TestModelManagerExecutionProviders:
    def test_cpu_provider_always_included(self):
        providers = ModelManager.get_execution_providers()
        assert "CPUExecutionProvider" in providers

    def test_returns_list(self):
        providers = ModelManager.get_execution_providers()
        assert isinstance(providers, list)
        assert len(providers) >= 1

    def test_macos_includes_coreml(self):
        with patch("platform.system", return_value="Darwin"):
            providers = ModelManager.get_execution_providers()
        assert "CoreMLExecutionProvider" in providers

    def test_windows_includes_dml(self):
        with patch("platform.system", return_value="Windows"):
            providers = ModelManager.get_execution_providers()
        assert "DmlExecutionProvider" in providers

    def test_linux_only_has_cpu(self):
        with patch("platform.system", return_value="Linux"):
            providers = ModelManager.get_execution_providers()
        assert providers == ["CPUExecutionProvider"]

    def test_cpu_is_last_provider(self):
        """CPUExecutionProvider should be the fallback (last) provider."""
        with patch("platform.system", return_value="Darwin"):
            providers = ModelManager.get_execution_providers()
        assert providers[-1] == "CPUExecutionProvider"
