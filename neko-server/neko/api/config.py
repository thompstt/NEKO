"""Config and health API router."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse

from neko.api.dependencies import get_registry, get_model_registry
from neko.runtime.registry import ProviderRegistry
from neko.runtime.model_registry import ModelRegistry, ModelStatus

config_router = APIRouter(tags=["config"])


@config_router.get("/health")
async def health():
    """Return server health status."""
    return {"status": "ok", "version": "0.1.0"}


@config_router.get("/config")
async def get_config(request: Request):
    """Return current provider settings."""
    config = request.app.state.config
    active = config.active_providers
    return {
        "active_providers": {
            (k.value if hasattr(k, "value") else k): v
            for k, v in active.items()
        },
        "host": config.host,
        "port": config.port,
        "ocr_region_types": config.ocr_region_types,
        "translate_region_types": config.translate_region_types,
        "inpaint_region_types": config.inpaint_region_types,
    }


@config_router.get("/config/providers")
async def list_providers(registry: ProviderRegistry = Depends(get_registry)):
    """Return list of all registered providers with their status."""
    return [info.model_dump() for info in registry.list_providers()]


@config_router.post("/config/providers/{stage}/{name}/load")
async def load_provider(
    stage: str,
    name: str,
    request: Request,
    registry: ProviderRegistry = Depends(get_registry),
):
    """Load a specific provider into memory.

    For primary-role providers this also makes them the active provider for
    the stage (and unloads the previously active primary). For aux roles
    (segmenter, font_detector, etc.) it just loads — the active dict is
    untouched since aux providers always run alongside the primary.
    """
    from neko.core.enums import PipelineStage
    try:
        stage_enum = PipelineStage(stage)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Unknown stage '{stage}'")
    try:
        provider = await registry.load_provider(stage_enum, name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:  # noqa: BLE001 — surface load failures to the UI
        raise HTTPException(status_code=500, detail=f"Load failed: {exc}")

    # Persist active provider for primary roles, matching PUT /config.
    config = request.app.state.config
    if getattr(provider, "role", "primary") == "primary":
        config.active_providers[stage_enum] = name
        if getattr(config, "config_path", None):
            config.save()
    return {"status": "loaded", "stage": stage, "provider": name}


@config_router.put("/config")
async def update_config(request: Request, registry: ProviderRegistry = Depends(get_registry)):
    """Patch the live config — active providers and/or region-type routing.

    Both surfaces are persisted to TOML on the same call when a config_path
    is set. The scheduler picks up region-type changes immediately; new
    runs see the updated defaults.
    """
    body = await request.json()
    config = request.app.state.config
    scheduler = request.app.state.scheduler

    from neko.core.enums import PipelineStage, RegionType

    # ---- active providers ----
    updates = body.get("active_providers", {})
    for stage_key, provider_name in updates.items():
        try:
            stage = PipelineStage(stage_key)
        except ValueError:
            raise HTTPException(status_code=422, detail=f"Unknown stage '{stage_key}'")
        try:
            await registry.set_active(stage, provider_name)
            config.active_providers[stage] = provider_name
        except KeyError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    # ---- region-type routing defaults ----
    _ROUTING_FIELDS = {
        "ocr_region_types": (PipelineStage.OCR, "ocr_region_types"),
        "translate_region_types": (PipelineStage.TRANSLATE, "translate_region_types"),
        "inpaint_region_types": (PipelineStage.INPAINT, "inpaint_region_types"),
    }
    valid_region_types = {rt.value for rt in RegionType}
    for body_key, (stage, attr) in _ROUTING_FIELDS.items():
        if body_key not in body:
            continue
        raw = body[body_key]
        if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
            raise HTTPException(status_code=422, detail=f"{body_key} must be a list of strings")
        bad = [x for x in raw if x not in valid_region_types]
        if bad:
            raise HTTPException(
                status_code=422,
                detail=f"{body_key} contains invalid region types: {bad}",
            )
        setattr(config, attr, list(raw))
        scheduler.set_region_types(stage, list(raw))

    # Persist if config_path is set
    if getattr(config, "config_path", None):
        config.save()

    return {"status": "updated", "active_providers": {
        (k.value if hasattr(k, "value") else k): v
        for k, v in config.active_providers.items()
    }, "ocr_region_types": list(config.ocr_region_types),
       "translate_region_types": list(config.translate_region_types),
       "inpaint_region_types": list(config.inpaint_region_types)}


# ---------------------------------------------------------------------------
# Model management
# ---------------------------------------------------------------------------


@config_router.get("/config/models")
async def list_models(registry: ModelRegistry = Depends(get_model_registry)):
    """Return all registered models with download status."""
    return [
        {
            "id": entry.id,
            "repo_id": entry.repo_id,
            "filename": entry.filename,
            "stage": entry.stage,
            "builtin": entry.builtin,
            "status": entry.status.value,
            "download_progress": entry.download_progress,
            "extra_files": entry.extra_files,
        }
        for entry in registry.list_all()
    ]


@config_router.post("/config/models", status_code=status.HTTP_201_CREATED)
async def add_model(request: Request, registry: ModelRegistry = Depends(get_model_registry)):
    """Register a custom HuggingFace model."""
    body = await request.json()
    repo_id = body.get("repo_id")
    filename = body.get("filename")
    stage = body.get("stage")

    if not repo_id or not filename or not stage:
        raise HTTPException(status_code=422, detail="repo_id, filename, and stage are required")

    try:
        entry = registry.add(repo_id=repo_id, filename=filename, stage=stage)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    return {
        "id": entry.id,
        "repo_id": entry.repo_id,
        "filename": entry.filename,
        "stage": entry.stage,
        "builtin": entry.builtin,
        "status": entry.status.value,
        "download_progress": entry.download_progress,
        "extra_files": entry.extra_files,
    }


@config_router.delete("/config/models/{model_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_model(model_id: str, registry: ModelRegistry = Depends(get_model_registry)):
    """Remove a user-added model."""
    try:
        registry.remove(model_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@config_router.post("/config/models/{model_id}/download")
async def download_model(model_id: str, request: Request, registry: ModelRegistry = Depends(get_model_registry)):
    """Enqueue a HuggingFace download via the DownloadManager."""
    try:
        entry = registry.get(model_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found")

    if entry.status in (ModelStatus.READY, ModelStatus.DOWNLOADING, ModelStatus.QUEUED):
        raise HTTPException(status_code=409, detail=f"Model is already {entry.status.value}")

    mgr = request.app.state.download_manager
    position = await mgr.enqueue(entry)
    return JSONResponse(
        status_code=status.HTTP_202_ACCEPTED,
        content={"status": "queued", "position": position, "model_id": model_id},
    )


@config_router.delete("/config/models/{model_id}/cache")
async def delete_model_cache(
    model_id: str,
    registry: ModelRegistry = Depends(get_model_registry),
):
    """Delete the cached files for this model from disk.

    Frees ~hundreds of MB to GB depending on the model. The registry
    entry itself is preserved so built-in models stay available for
    re-download. Refuses with 409 if a download is currently in flight
    — caller must cancel first.
    """
    try:
        removed = registry.uncache(model_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {"status": "uncached" if removed else "not_cached", "model_id": model_id}


# ---------------------------------------------------------------------------
# Secrets (translation API keys)
# ---------------------------------------------------------------------------


@config_router.get("/config/secrets")
async def get_secrets_status(request: Request):
    """Return presence-only status of translation API keys.

    Never returns the values themselves. Used by the Settings UI to show
    a "Set ✓" / "Not set" badge per field.
    """
    config = request.app.state.config
    return {
        "deepl_api_key": bool(config.deepl_api_key),
        "google_api_key": bool(config.google_api_key),
    }


@config_router.put("/config/secrets")
async def update_secrets(request: Request, registry: ProviderRegistry = Depends(get_registry)):
    """Update one or more translation API keys.

    Body fields are all optional. Pass a string to set, ``null`` to clear,
    or omit the field to leave it unchanged. Persists to
    ``~/.neko/secrets.toml`` and rebuilds the affected translator providers
    so the new key takes effect without a server restart.
    """
    body = await request.json()
    config = request.app.state.config

    # Only act on fields actually present in the body so callers can update
    # one key without touching the other.
    changed: list[str] = []
    if "deepl_api_key" in body:
        value = body["deepl_api_key"]
        if value is not None and not isinstance(value, str):
            raise HTTPException(status_code=422, detail="deepl_api_key must be a string or null")
        config.deepl_api_key = value or None
        changed.append("deepl")
    if "google_api_key" in body:
        value = body["google_api_key"]
        if value is not None and not isinstance(value, str):
            raise HTTPException(status_code=422, detail="google_api_key must be a string or null")
        config.google_api_key = value or None
        changed.append("google")

    config.save_secrets()

    # Rebuild affected translator providers so subsequent loads pick up the
    # new keys. If the old instance is loaded, unload it first.
    from neko.core.enums import PipelineStage
    from neko.providers.translation.deepl import DeepLTranslator
    from neko.providers.translation.google_translate import GoogleTranslator

    if "deepl" in changed:
        prev = registry.get_registered(PipelineStage.TRANSLATE, "deepl")
        if prev is not None and prev.is_loaded:
            await prev.unload()
        registry.register(DeepLTranslator(api_key=config.deepl_api_key))
    if "google" in changed:
        prev = registry.get_registered(PipelineStage.TRANSLATE, "google-translate")
        if prev is not None and prev.is_loaded:
            await prev.unload()
        registry.register(GoogleTranslator(api_key=config.google_api_key))

    return {
        "deepl_api_key": bool(config.deepl_api_key),
        "google_api_key": bool(config.google_api_key),
    }


@config_router.post("/config/models/{model_id}/download/cancel")
async def cancel_model_download(
    model_id: str,
    request: Request,
    registry: ModelRegistry = Depends(get_model_registry),
):
    """Request cancellation of a queued or in-progress download.

    For DOWNLOADING entries: cancel takes effect at the next chunk
    boundary (within a few seconds). Partial bytes on disk are preserved
    so the next download resumes rather than restarts.
    For QUEUED entries: cancellation is immediate.
    """
    try:
        registry.get(model_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found")
    mgr = request.app.state.download_manager
    if not mgr.cancel(model_id):
        raise HTTPException(
            status_code=409,
            detail=f"Model '{model_id}' is not currently downloading",
        )
    return {"status": "cancelling", "model_id": model_id}
