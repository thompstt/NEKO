"""Runtime configuration for neko-server.

Reads secrets from environment variables / .env files and preferences
from a TOML config file. Secrets set via the Settings UI are also persisted
to ``~/.neko/secrets.toml`` (chmod 0600) and merged in at startup with
env / .env values winning over the file.
"""
from __future__ import annotations

import os
import tomli
import tomli_w
from pathlib import Path
from typing import Any

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from neko.core.enums import PipelineStage


SECRETS_PATH = Path("~/.neko/secrets.toml").expanduser()
_SECRET_FIELDS = ("deepl_api_key", "google_api_key")

_DEFAULT_PROVIDERS: dict[PipelineStage, str] = {
    PipelineStage.DETECT: "rtdetr-comic",
    PipelineStage.OCR: "manga-ocr",
    PipelineStage.TRANSLATE: "deepl",
    PipelineStage.INPAINT: "aot",
    PipelineStage.RENDER: "neko-renderer",
}


class ServerConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # --- Secrets (from env / .env / ~/.neko/secrets.toml) ---
    deepl_api_key: str | None = None
    google_api_key: str | None = None
    neko_auth_token: str | None = None

    # --- Preferences (from TOML) ---
    host: str = "0.0.0.0"
    port: int = 8080
    model_cache_dir: str = "~/.neko/models"
    sessions_dir: str = "~/.neko/sessions"
    library_path: str = "~/.neko/library.json"
    font_path: str | None = None
    active_providers: dict[PipelineStage, str] = {}
    gpu_concurrency: int = 1
    cpu_concurrency: int = 4
    network_concurrency: int = 8
    ocr_region_types: list[str] = ["caption"]
    translate_region_types: list[str] = ["caption"]
    inpaint_region_types: list[str] = ["caption"]

    # --- CTD segmenter preferences (from [detect.ctd] in TOML) ---
    ctd_tiled: bool = True
    ctd_tile_overlap: int = 0
    mask_cleanup_dilation_px: int = 32
    mask_cleanup_region_types: list[str] = ["bubble", "caption", "sfx"]

    # --- Google Cloud / Vertex AI preferences (from [gcloud] in TOML) ---
    gcloud_project: str | None = None
    gcloud_location: str = "us-central1"
    gcloud_detect_model: str = "gemini-2.5-flash"
    gcloud_ocr_model: str = "gemini-2.5-flash"
    gcloud_translate_model: str = "gemini-2.5-pro"
    gcloud_inpaint_model: str = "imagen-3.0-capability-001"

    # --- Internal ---
    config_path: Path | None = None

    @model_validator(mode="before")
    @classmethod
    def _load_toml(cls, data: Any) -> Any:
        """Merge TOML file values into config data before validation."""
        if not isinstance(data, dict):
            return data

        # Layer secrets.toml under env / .env values: only set a secret from
        # the file if it wasn't already provided by env. This matches the
        # existing pattern for the preferences TOML below.
        if SECRETS_PATH.exists():
            try:
                with open(SECRETS_PATH, "rb") as f:
                    secrets = tomli.load(f)
            except (OSError, tomli.TOMLDecodeError):
                secrets = {}
            for field in _SECRET_FIELDS:
                if field in secrets and field not in data:
                    data[field] = secrets[field]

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
        for key in ("host", "port", "model_cache_dir", "sessions_dir", "font_path", "library_path"):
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

        # CTD detect section
        detect = toml_data.get("detect", {})
        ctd = detect.get("ctd", {}) if isinstance(detect, dict) else {}
        if isinstance(ctd, dict):
            if "tiled" in ctd and "ctd_tiled" not in data:
                data["ctd_tiled"] = ctd["tiled"]
            if "tile_overlap" in ctd and "ctd_tile_overlap" not in data:
                data["ctd_tile_overlap"] = ctd["tile_overlap"]
            if "mask_cleanup_dilation_px" in ctd and "mask_cleanup_dilation_px" not in data:
                data["mask_cleanup_dilation_px"] = ctd["mask_cleanup_dilation_px"]
            if "mask_cleanup_region_types" in ctd and "mask_cleanup_region_types" not in data:
                data["mask_cleanup_region_types"] = ctd["mask_cleanup_region_types"]

        # Routing defaults (region-type allow-lists per pipeline stage).
        routing = toml_data.get("routing", {})
        if isinstance(routing, dict):
            if "ocr" in routing and "ocr_region_types" not in data:
                data["ocr_region_types"] = list(routing["ocr"])
            if "translate" in routing and "translate_region_types" not in data:
                data["translate_region_types"] = list(routing["translate"])
            if "inpaint" in routing and "inpaint_region_types" not in data:
                data["inpaint_region_types"] = list(routing["inpaint"])

        # Google Cloud / Vertex AI section
        gcloud = toml_data.get("gcloud", {})
        if isinstance(gcloud, dict):
            for toml_key, field in (
                ("project", "gcloud_project"),
                ("location", "gcloud_location"),
                ("detect_model", "gcloud_detect_model"),
                ("ocr_model", "gcloud_ocr_model"),
                ("translate_model", "gcloud_translate_model"),
                ("inpaint_model", "gcloud_inpaint_model"),
            ):
                if toml_key in gcloud and field not in data:
                    data[field] = gcloud[toml_key]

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
            "routing": {
                "ocr": list(self.ocr_region_types),
                "translate": list(self.translate_region_types),
                "inpaint": list(self.inpaint_region_types),
            },
            "detect": {
                "ctd": {
                    "tiled": self.ctd_tiled,
                    "tile_overlap": self.ctd_tile_overlap,
                    "mask_cleanup_dilation_px": self.mask_cleanup_dilation_px,
                    "mask_cleanup_region_types": list(self.mask_cleanup_region_types),
                },
            },
        }
        if self.font_path is not None:
            data["font_path"] = self.font_path

        gcloud_data: dict[str, Any] = {
            "location": self.gcloud_location,
            "detect_model": self.gcloud_detect_model,
            "ocr_model": self.gcloud_ocr_model,
            "translate_model": self.gcloud_translate_model,
            "inpaint_model": self.gcloud_inpaint_model,
        }
        if self.gcloud_project is not None:
            gcloud_data["project"] = self.gcloud_project
        data["gcloud"] = gcloud_data

        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.config_path, "wb") as f:
            tomli_w.dump(data, f)

    def save_secrets(self) -> None:
        """Persist API keys to ``~/.neko/secrets.toml`` with chmod 0600.

        Only non-None values are written; ``None`` clears the file entry.
        Env-injected values are NOT round-tripped — only fields the caller
        explicitly set on this config instance via PUT are surfaced.
        """
        SECRETS_PATH.parent.mkdir(parents=True, exist_ok=True)
        existing: dict[str, Any] = {}
        if SECRETS_PATH.exists():
            try:
                with open(SECRETS_PATH, "rb") as f:
                    existing = tomli.load(f)
            except (OSError, tomli.TOMLDecodeError):
                existing = {}

        for field in _SECRET_FIELDS:
            value = getattr(self, field)
            if value is None:
                existing.pop(field, None)
            else:
                existing[field] = value

        with open(SECRETS_PATH, "wb") as f:
            tomli_w.dump(existing, f)
        try:
            os.chmod(SECRETS_PATH, 0o600)
        except OSError:
            # File-perm tightening is best-effort on platforms that allow it;
            # don't fail the write if chmod is unsupported.
            pass
