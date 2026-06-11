"""Tests for neko.runtime.config — written first (TDD)."""
from __future__ import annotations

import os
from pathlib import Path

import pytest
import tomli
import tomli_w

from neko.core.enums import PipelineStage
from neko.runtime.config import ServerConfig


class TestServerConfigDefaults:
    def test_default_host(self):
        config = ServerConfig()
        assert config.host == "0.0.0.0"

    def test_default_port(self):
        config = ServerConfig()
        assert config.port == 8080

    def test_default_model_cache_dir(self):
        config = ServerConfig()
        assert config.model_cache_dir == "~/.neko/models"

    def test_default_gpu_concurrency(self):
        config = ServerConfig()
        assert config.gpu_concurrency == 1

    def test_default_cpu_concurrency(self):
        config = ServerConfig()
        assert config.cpu_concurrency == 4

    def test_default_network_concurrency(self):
        config = ServerConfig()
        assert config.network_concurrency == 8

    def test_default_active_providers_has_all_stages(self):
        config = ServerConfig()
        stages = set(config.active_providers.keys())
        assert stages == {
            PipelineStage.DETECT,
            PipelineStage.OCR,
            PipelineStage.TRANSLATE,
            PipelineStage.INPAINT,
            PipelineStage.RENDER,
        }

    def test_default_api_keys_are_none(self):
        config = ServerConfig()
        assert config.deepl_api_key is None
        assert config.neko_auth_token is None

    def test_default_config_path_is_none(self):
        config = ServerConfig()
        assert config.config_path is None


class TestServerConfigFromEnv:
    def test_reads_deepl_api_key_from_env(self, monkeypatch):
        monkeypatch.setenv("DEEPL_API_KEY", "test-deepl-key")
        config = ServerConfig()
        assert config.deepl_api_key == "test-deepl-key"

    def test_reads_neko_auth_token_from_env(self, monkeypatch):
        monkeypatch.setenv("NEKO_AUTH_TOKEN", "secret-token")
        config = ServerConfig()
        assert config.neko_auth_token == "secret-token"


class TestServerConfigFromToml:
    def test_reads_host_from_toml(self, tmp_path):
        toml_file = tmp_path / "config.toml"
        toml_file.write_text('host = "127.0.0.1"\n')
        config = ServerConfig(config_path=toml_file)
        assert config.host == "127.0.0.1"

    def test_reads_port_from_toml(self, tmp_path):
        toml_file = tmp_path / "config.toml"
        toml_file.write_text("port = 9090\n")
        config = ServerConfig(config_path=toml_file)
        assert config.port == 9090

    def test_reads_model_cache_dir_from_toml(self, tmp_path):
        toml_file = tmp_path / "config.toml"
        toml_file.write_text('model_cache_dir = "/custom/cache"\n')
        config = ServerConfig(config_path=toml_file)
        assert config.model_cache_dir == "/custom/cache"

    def test_reads_concurrency_from_toml(self, tmp_path):
        toml_file = tmp_path / "config.toml"
        toml_file.write_text(
            "[concurrency]\ngpu = 2\ncpu = 8\nnetwork = 16\n"
        )
        config = ServerConfig(config_path=toml_file)
        assert config.gpu_concurrency == 2
        assert config.cpu_concurrency == 8
        assert config.network_concurrency == 16

    def test_reads_active_providers_from_toml(self, tmp_path):
        toml_file = tmp_path / "config.toml"
        toml_file.write_text(
            "[active_providers]\n"
            'detect = "custom-detector"\n'
            'ocr = "custom-ocr"\n'
            'translate = "custom-translate"\n'
            'inpaint = "custom-inpaint"\n'
            'render = "custom-render"\n'
        )
        config = ServerConfig(config_path=toml_file)
        assert config.active_providers[PipelineStage.DETECT] == "custom-detector"
        assert config.active_providers[PipelineStage.OCR] == "custom-ocr"

    def test_stores_config_path(self, tmp_path):
        toml_file = tmp_path / "config.toml"
        toml_file.write_text("")
        config = ServerConfig(config_path=toml_file)
        assert config.config_path == toml_file

    def test_toml_missing_keys_use_defaults(self, tmp_path):
        """Partial TOML only overrides specified keys."""
        toml_file = tmp_path / "config.toml"
        toml_file.write_text('port = 7777\n')
        config = ServerConfig(config_path=toml_file)
        assert config.port == 7777
        assert config.host == "0.0.0.0"  # default


class TestServerConfigSave:
    def test_save_round_trips_host_and_port(self, tmp_path):
        toml_file = tmp_path / "saved.toml"
        config = ServerConfig(config_path=toml_file)
        config.save()
        reloaded = ServerConfig(config_path=toml_file)
        assert reloaded.host == config.host
        assert reloaded.port == config.port

    def test_save_round_trips_active_providers(self, tmp_path):
        toml_file = tmp_path / "saved.toml"
        config = ServerConfig(config_path=toml_file)
        config.save()
        reloaded = ServerConfig(config_path=toml_file)
        assert reloaded.active_providers == config.active_providers

    def test_save_round_trips_concurrency(self, tmp_path):
        toml_file = tmp_path / "saved.toml"
        config = ServerConfig(config_path=toml_file)
        config.save()
        reloaded = ServerConfig(config_path=toml_file)
        assert reloaded.gpu_concurrency == config.gpu_concurrency
        assert reloaded.cpu_concurrency == config.cpu_concurrency
        assert reloaded.network_concurrency == config.network_concurrency

    def test_save_creates_file(self, tmp_path):
        toml_file = tmp_path / "new_config.toml"
        assert not toml_file.exists()
        config = ServerConfig(config_path=toml_file)
        config.save()
        assert toml_file.exists()

    def test_save_raises_without_config_path(self):
        config = ServerConfig()
        with pytest.raises(ValueError, match="config_path"):
            config.save()

    def test_save_round_trips_ctd_section(self, tmp_path):
        cfg_path = tmp_path / "neko-config.toml"
        cfg = ServerConfig(config_path=cfg_path)
        cfg.ctd_tiled = False
        cfg.ctd_tile_overlap = 128
        cfg.mask_cleanup_dilation_px = 16
        cfg.mask_cleanup_region_types = ["caption", "sfx"]
        cfg.save()

        reloaded = ServerConfig(config_path=cfg_path)
        assert reloaded.ctd_tiled is False
        assert reloaded.ctd_tile_overlap == 128
        assert reloaded.mask_cleanup_dilation_px == 16
        assert reloaded.mask_cleanup_region_types == ["caption", "sfx"]


class TestSessionsDir:
    def test_sessions_dir_default(self):
        cfg = ServerConfig()
        assert cfg.sessions_dir == "~/.neko/sessions"

    def test_sessions_dir_from_toml(self, tmp_path: Path):
        cfg_path = tmp_path / "neko.toml"
        with open(cfg_path, "wb") as f:
            tomli_w.dump({"sessions_dir": "/tmp/test-sessions"}, f)
        cfg = ServerConfig(config_path=cfg_path)
        assert cfg.sessions_dir == "/tmp/test-sessions"

    def test_sessions_dir_saved_to_toml(self, tmp_path: Path):
        cfg_path = tmp_path / "neko.toml"
        cfg = ServerConfig(config_path=cfg_path)
        cfg.sessions_dir = "/custom/path"
        cfg.save()
        with open(cfg_path, "rb") as f:
            data = tomli.load(f)
        assert data["sessions_dir"] == "/custom/path"


def test_config_loads_font_path_from_toml(tmp_path: Path):
    toml_file = tmp_path / "config.toml"
    with open(toml_file, "wb") as f:
        tomli_w.dump({"font_path": "/some/path.ttf"}, f)
    cfg = ServerConfig(config_path=toml_file)
    assert cfg.font_path == "/some/path.ttf"


def test_config_save_round_trips_font_path(tmp_path: Path):
    toml_file = tmp_path / "config.toml"
    cfg = ServerConfig(config_path=toml_file)
    cfg.font_path = "/x.ttf"
    cfg.save()
    cfg2 = ServerConfig(config_path=toml_file)
    assert cfg2.font_path == "/x.ttf"


def test_config_save_omits_font_path_when_none(tmp_path: Path):
    toml_file = tmp_path / "config.toml"
    cfg = ServerConfig(config_path=toml_file)
    assert cfg.font_path is None
    cfg.save()
    with open(toml_file, "rb") as f:
        data = tomli.load(f)
    assert "font_path" not in data


def test_config_has_google_and_font_fields(monkeypatch, tmp_path):
    from neko.runtime import config as cfg_mod
    from neko.runtime.config import ServerConfig
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.setattr(cfg_mod, "SECRETS_PATH", tmp_path / "nope.toml")
    cfg = ServerConfig()
    assert cfg.google_api_key is None
    assert cfg.font_path is None


def test_config_reads_google_api_key_from_env(monkeypatch):
    from neko.runtime.config import ServerConfig
    monkeypatch.setenv("GOOGLE_API_KEY", "gk-abc123")
    cfg = ServerConfig()
    assert cfg.google_api_key == "gk-abc123"


class TestPreloadStagesIsIgnored:
    """Legacy TOML files may carry a `preload_stages` key from the old
    behavior. The field is removed from ServerConfig; reading the file
    must not error and must not surface the key on the config object.
    """

    def test_legacy_preload_stages_in_toml_is_ignored(self, tmp_path):
        from neko.runtime.config import ServerConfig

        toml_path = tmp_path / "config.toml"
        toml_path.write_text(
            'preload_stages = ["detect", "ocr"]\n'
            'host = "127.0.0.1"\n'
        )

        config = ServerConfig(config_path=toml_path)
        assert config.host == "127.0.0.1"
        assert not hasattr(config, "preload_stages")

    def test_no_preload_stages_in_toml_save_output(self, tmp_path):
        from neko.runtime.config import ServerConfig
        toml_path = tmp_path / "config.toml"
        toml_path.write_text('host = "127.0.0.1"\n')
        config = ServerConfig(config_path=toml_path)
        config.save()

        import tomli
        saved = tomli.loads(toml_path.read_text())
        assert "preload_stages" not in saved


class TestServerConfigCTDDetect:
    def test_default_ctd_tiled_is_true(self):
        cfg = ServerConfig()
        assert cfg.ctd_tiled is True

    def test_default_ctd_tile_overlap_is_zero(self):
        cfg = ServerConfig()
        assert cfg.ctd_tile_overlap == 0

    def test_default_mask_cleanup_dilation_is_32(self):
        cfg = ServerConfig()
        assert cfg.mask_cleanup_dilation_px == 32

    def test_default_mask_cleanup_region_types_is_all_three(self):
        cfg = ServerConfig()
        assert set(cfg.mask_cleanup_region_types) == {"bubble", "caption", "sfx"}

    def test_reads_ctd_section_from_toml(self, tmp_path):
        cfg_path = tmp_path / "neko-config.toml"
        cfg_path.write_text(
            "[detect.ctd]\n"
            "tiled = false\n"
            "tile_overlap = 128\n"
            "mask_cleanup_dilation_px = 16\n"
            'mask_cleanup_region_types = ["caption", "sfx"]\n'
        )
        cfg = ServerConfig(config_path=cfg_path)
        assert cfg.ctd_tiled is False
        assert cfg.ctd_tile_overlap == 128
        assert cfg.mask_cleanup_dilation_px == 16
        assert cfg.mask_cleanup_region_types == ["caption", "sfx"]

    def test_partial_toml_keeps_other_defaults(self, tmp_path):
        cfg_path = tmp_path / "neko-config.toml"
        cfg_path.write_text("[detect.ctd]\ntiled = false\n")
        cfg = ServerConfig(config_path=cfg_path)
        assert cfg.ctd_tiled is False
        assert cfg.ctd_tile_overlap == 0  # default
        assert cfg.mask_cleanup_dilation_px == 32  # default


class TestGcloudConfig:
    def test_defaults_without_toml(self):
        config = ServerConfig()
        assert config.gcloud_project is None
        assert config.gcloud_location == "us-central1"
        assert config.gcloud_detect_model == "gemini-2.5-flash"
        assert config.gcloud_ocr_model == "gemini-2.5-flash"
        assert config.gcloud_translate_model == "gemini-2.5-pro"
        assert config.gcloud_inpaint_model == "imagen-3.0-capability-001"

    def test_loads_gcloud_section_from_toml(self, tmp_path):
        config_file = tmp_path / "neko-config.toml"
        config_file.write_text(
            '[gcloud]\n'
            'project = "my-proj"\n'
            'location = "europe-west4"\n'
            'translate_model = "gemini-2.5-flash"\n'
        )
        config = ServerConfig(config_path=config_file)
        assert config.gcloud_project == "my-proj"
        assert config.gcloud_location == "europe-west4"
        assert config.gcloud_translate_model == "gemini-2.5-flash"
        # Unspecified keys keep defaults
        assert config.gcloud_detect_model == "gemini-2.5-flash"
        assert config.gcloud_inpaint_model == "imagen-3.0-capability-001"

    def test_save_round_trips_gcloud_section(self, tmp_path):
        config_file = tmp_path / "neko-config.toml"
        config = ServerConfig(config_path=config_file)
        config.gcloud_project = "round-trip-proj"
        config.gcloud_location = "asia-northeast1"
        config.save()

        reloaded = ServerConfig(config_path=config_file)
        assert reloaded.gcloud_project == "round-trip-proj"
        assert reloaded.gcloud_location == "asia-northeast1"

    def test_save_omits_unset_project(self, tmp_path):
        config_file = tmp_path / "neko-config.toml"
        config = ServerConfig(config_path=config_file)
        assert config.gcloud_project is None
        config.save()  # must not crash on None (tomli_w rejects None values)
        reloaded = ServerConfig(config_path=config_file)
        assert reloaded.gcloud_project is None
