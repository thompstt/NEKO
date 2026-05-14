"""Tests for scripts/setup_llama_cpp.py recommend() logic."""
from __future__ import annotations

import pytest

from setup_llama_cpp import recommend


class TestRecommend:
    def test_apple_silicon(self):
        r = recommend("Darwin", "arm64", "apple")
        assert r.backend == "metal"
        assert "brew install llama.cpp" in r.command
        assert r.runnable

    def test_apple_silicon_unknown_gpu_still_picks_metal(self):
        r = recommend("Darwin", "arm64", "unknown")
        assert r.backend == "metal"
        assert "brew install llama.cpp" in r.command
        assert r.runnable

    def test_intel_mac_amd_picks_cpu(self):
        r = recommend("Darwin", "x86_64", "amd")
        assert r.backend == "cpu"
        assert "brew install llama.cpp" in r.command
        # Must call out the Metal-on-AMD bug rationale
        assert "19563" in r.rationale
        assert r.runnable

    def test_intel_mac_no_gpu(self):
        r = recommend("Darwin", "x86_64", "unknown")
        assert r.backend == "cpu"
        assert "brew install llama.cpp" in r.command
        assert r.runnable

    def test_windows_nvidia(self):
        r = recommend("Windows", "AMD64", "nvidia")
        assert r.backend == "cuda"
        assert "github.com/ggml-org/llama.cpp/releases" in r.command
        assert not r.runnable

    def test_windows_amd(self):
        r = recommend("Windows", "AMD64", "amd")
        assert r.backend == "vulkan"
        assert not r.runnable

    def test_windows_no_gpu(self):
        r = recommend("Windows", "AMD64", "unknown")
        assert r.backend == "cpu"
        assert not r.runnable

    def test_linux_nvidia(self):
        r = recommend("Linux", "x86_64", "nvidia")
        assert r.backend == "cuda"
        assert "github.com/ggml-org/llama.cpp/releases" in r.command
        assert not r.runnable

    def test_unknown_falls_back_to_cpu(self):
        r = recommend("FreeBSD", "x86_64", "unknown")
        assert r.backend == "cpu"
        assert not r.runnable
