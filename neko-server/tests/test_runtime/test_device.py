"""Tests for neko.runtime.device helpers."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from neko.runtime import device as device_mod


class TestOnnxProvidersDefault:
    def test_default_is_cpu_only_when_no_coreml(self):
        with patch.object(device_mod, "_available_ort_providers",
                          return_value={"CPUExecutionProvider"}):
            assert device_mod.onnx_providers() == ["CPUExecutionProvider"]

    def test_default_omits_coreml_even_when_available(self):
        with patch.object(device_mod, "_available_ort_providers",
                          return_value={"CoreMLExecutionProvider", "CPUExecutionProvider"}):
            assert device_mod.onnx_providers() == ["CPUExecutionProvider"]


class TestOnnxProvidersWantCoreml:
    def test_includes_coreml_when_available(self):
        with patch.object(device_mod, "_available_ort_providers",
                          return_value={"CoreMLExecutionProvider", "CPUExecutionProvider"}):
            assert device_mod.onnx_providers(want_coreml=True) == [
                "CoreMLExecutionProvider", "CPUExecutionProvider",
            ]

    def test_falls_back_to_cpu_when_coreml_unavailable(self):
        with patch.object(device_mod, "_available_ort_providers",
                          return_value={"CPUExecutionProvider"}):
            assert device_mod.onnx_providers(want_coreml=True) == ["CPUExecutionProvider"]


class TestCoremlOptions:
    def test_returns_two_dicts_aligned_with_providers(self, tmp_path):
        with patch.object(device_mod, "_coreml_cache_root", return_value=tmp_path):
            opts = device_mod.coreml_options("ctd")
        assert len(opts) == 2
        assert opts[0]["MLComputeUnits"] == "CPUAndGPU"
        assert opts[0]["ModelCacheDirectory"] == str(tmp_path / "ctd")
        assert opts[1] == {}

    def test_creates_cache_subdir(self, tmp_path):
        with patch.object(device_mod, "_coreml_cache_root", return_value=tmp_path):
            device_mod.coreml_options("ctd")
        assert (tmp_path / "ctd").is_dir()


class TestQuietOrtLogging:
    def test_sets_default_severity_to_error(self):
        calls = []
        def fake_set(level): calls.append(level)
        with patch.object(device_mod, "_set_ort_default_severity", side_effect=fake_set):
            device_mod.quiet_ort_logging()
        assert calls == [3]

    def test_severity_argument_passes_through(self):
        calls = []
        def fake_set(level): calls.append(level)
        with patch.object(device_mod, "_set_ort_default_severity", side_effect=fake_set):
            device_mod.quiet_ort_logging(severity=2)
        assert calls == [2]
