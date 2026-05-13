"""Runtime configuration for neko-server.

Reads secrets from environment variables / .env files and preferences
from a TOML config file.
"""
from __future__ import annotations

import tomli
import tomli_w
from pathlib import Path
from typing import Any

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from neko.core.enums import PipelineStage

_DEFAULT_PROVIDERS: dict[PipelineStage, str] = {
    PipelineStage.DETECT: "rtdetr-comic",
    PipelineStage.OCR: "paddleocr-vl",
    PipelineStage.TRANSLATE: "deepl",
    PipelineStage.INPAINT: "lama",
    PipelineStage.RENDER: "neko-renderer",
}


class ServerConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # --- Secrets (from env / .env) ---
    deepl_api_key: str | None = None
    google_vision_api_key: str | None = None
    stability_api_key: str | None = None
    neko_auth_token: str | None = None
    google_application_credentials: str | None = None
    google_project_id: str | None = None

    # --- Preferences (from TOML) ---
    host: str = "0.0.0.0"
    port: int = 8080
    model_cache_dir: str = "~/.neko/models"
    sessions_dir: str = "~/.neko/sessions"
    font_path: str | None = None
    active_providers: dict[PipelineStage, str] = {}
    gpu_concurrency: int = 1
    cpu_concurrency: int = 4
    network_concurrency: int = 8

    # --- Internal ---
    config_path: Path | None = None

    @model_validator(mode="before")
    @classmethod
    def _load_toml(cls, data: Any) -> Any:
        """Merge TOML file values into config data before validation."""
        if not isinstance(data, dict):
            return data

        config_path = data.get("config_path")
        if config_path is None:
            # Ensure active_providers has defaults if not provided
            if "active_providers" not in data:
                data["active_providers"] = dict(_DEFAULT_PROVIDERS)
            return data

        config_path = Path(config_path)

        toml_data: dict[str, Any] = {}
        if config_path.exists():
            with open(config_path, "rb") as f:
                toml_data = tomli.load(f)

        # Map flat TOML keys into data (without overriding already-set values)
        for key in ("host", "port", "model_cache_dir", "sessions_dir", "font_path"):
            if key in toml_data and key not in data:
                data[key] = toml_data[key]

        # Concurrency section
        concurrency = toml_data.get("concurrency", {})
        if "gpu" in concurrency and "gpu_concurrency" not in data:
            data["gpu_concurrency"] = concurrency["gpu"]
        if "cpu" in concurrency and "cpu_concurrency" not in data:
            data["cpu_concurrency"] = concurrency["cpu"]
        if "network" in concurrency and "network_concurrency" not in data:
            data["network_concurrency"] = concurrency["network"]

        # Active providers section
        providers_raw = toml_data.get("active_providers", {})
        providers: dict[PipelineStage, str] = dict(_DEFAULT_PROVIDERS)
        for k, v in providers_raw.items():
            try:
                providers[PipelineStage(k)] = v
            except ValueError:
                pass
        data["active_providers"] = providers

        return data

    def model_post_init(self, __context: Any) -> None:
        """Ensure active_providers always has all 5 stage defaults."""
        for stage, default in _DEFAULT_PROVIDERS.items():
            self.active_providers.setdefault(stage, default)

    def save(self) -> None:
        """Write current preferences back to the TOML config file."""
        if self.config_path is None:
            raise ValueError("config_path must be set to call save()")

        data: dict[str, Any] = {
            "host": self.host,
            "port": self.port,
            "model_cache_dir": self.model_cache_dir,
            "sessions_dir": self.sessions_dir,
            "active_providers": {
                stage.value: provider
                for stage, provider in self.active_providers.items()
            },
            "concurrency": {
                "gpu": self.gpu_concurrency,
                "cpu": self.cpu_concurrency,
                "network": self.network_concurrency,
            },
        }
        if self.font_path is not None:
            data["font_path"] = self.font_path

        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.config_path, "wb") as f:
            tomli_w.dump(data, f)
