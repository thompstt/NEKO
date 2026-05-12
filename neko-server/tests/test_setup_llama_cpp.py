"""Tests for scripts/setup_llama_cpp.py recommend() logic."""
from __future__ import annotations

import pytest

from setup_llama_cpp import recommend


class TestRecommend:
    def test_apple_silicon(self):
        r = recommend("Darwin", "arm64", "apple")
        assert r.backend == "metal"
        assert "GGML_METAL=on" in r.command

    def test_apple_silicon_unknown_gpu_still_picks_metal(self):
        r = recommend("Darwin", "arm64", "unknown")
        assert r.backend == "metal"
        assert "GGML_METAL=on" in r.command

    def test_intel_mac_amd_picks_cpu(self):
        r = recommend("Darwin", "x86_64", "amd")
        assert r.backend == "cpu"
        # Must call out the Metal-on-AMD bug rationale
        assert "19563" in r.rationale

    def test_intel_mac_no_gpu(self):
        r = recommend("Darwin", "x86_64", "unknown")
        assert r.backend == "cpu"

    def test_windows_nvidia(self):
        r = recommend("Windows", "AMD64", "nvidia")
        assert r.backend == "cuda"
        assert "abetlen.github.io" in r.command

    def test_windows_amd(self):
        r = recommend("Windows", "AMD64", "amd")
        assert r.backend == "vulkan"

    def test_windows_no_gpu(self):
        r = recommend("Windows", "AMD64", "unknown")
        assert r.backend == "cpu"

    def test_linux_nvidia(self):
        r = recommend("Linux", "x86_64", "nvidia")
        assert r.backend == "cuda"
        assert "abetlen.github.io" in r.command

    def test_unknown_falls_back_to_cpu(self):
        r = recommend("FreeBSD", "x86_64", "unknown")
        assert r.backend == "cpu"
