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
        assert config.google_vision_api_key is None
        assert config.stability_api_key is None
        assert config.neko_auth_token is None

    def test_default_config_path_is_none(self):
        config = ServerConfig()
        assert config.config_path is None


class TestServerConfigFromEnv:
    def test_reads_deepl_api_key_from_env(self, monkeypatch):
        monkeypatch.setenv("DEEPL_API_KEY", "test-deepl-key")
        config = ServerConfig()
        assert config.deepl_api_key == "test-deepl-key"

    def test_reads_google_vision_api_key_from_env(self, monkeypatch):
        monkeypatch.setenv("GOOGLE_VISION_API_KEY", "gv-key-123")
        config = ServerConfig()
        assert config.google_vision_api_key == "gv-key-123"

    def test_reads_stability_api_key_from_env(self, monkeypatch):
        monkeypatch.setenv("STABILITY_API_KEY", "stab-key")
        config = ServerConfig()
        assert config.stability_api_key == "stab-key"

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


def test_config_has_google_and_font_fields():
    from neko.runtime.config import ServerConfig
    cfg = ServerConfig()
    assert cfg.google_application_credentials is None
    assert cfg.google_project_id is None
    assert cfg.font_path is None


def test_config_reads_google_creds_from_env(monkeypatch):
    from neko.runtime.config import ServerConfig
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "/tmp/creds.json")
    monkeypatch.setenv("GOOGLE_PROJECT_ID", "my-project")
    cfg = ServerConfig()
    assert cfg.google_application_credentials == "/tmp/creds.json"
    assert cfg.google_project_id == "my-project"
