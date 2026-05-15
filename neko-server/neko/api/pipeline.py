"""Pipeline API router — per-stage and run-all endpoints."""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse

from neko.api.dependencies import get_sessions, get_scheduler, get_registry, get_event_bus
from neko.core.enums import PipelineStage
from neko.pipeline.scheduler import PipelineScheduler, StageDependencyError
from neko.pipeline.session import SessionManager
from neko.runtime.event_bus import EventBus
from neko.runtime.registry import ProviderRegistry

log = logging.getLogger(__name__)

pipeline_router = APIRouter(prefix="/pages", tags=["pipeline"])


def _session_or_404(sessions: SessionManager, page_id: str):
    try:
        return sessions.get(page_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Page '{page_id}' not found")


async def _run_stage(
    page_id: str,
    stage: PipelineStage,
    sessions: SessionManager,
    scheduler: PipelineScheduler,
    registry: ProviderRegistry,
    event_bus: EventBus,
):
    """Shared logic: run a single stage with provider-loading and error handling."""
    _session_or_404(sessions, page_id)

    provider = registry.get(stage)
    if provider is None:
        active_name = registry.get_active_name(stage)
        log.info("Stage '%s' provider not loaded, returning 202 (model=%s)", stage.value, active_name)
        if active_name is not None:
            registry.start_background_load(stage)
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content={"status": "loading", "model": active_name or "unknown"},
        )

    try:
        log.info("Running stage '%s' for page '%s' with provider '%s'", stage.value, page_id, provider.name)
        result = await scheduler.run_stage(page_id, stage)
        await event_bus.publish("stage_completed", {
            "stage": stage.value,
            "pageId": page_id,
        })
        return result
    except StageDependencyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc))
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Page '{page_id}' not found")
    except Exception as exc:
        log.error("Stage '%s' failed for page '%s': %s", stage.value, page_id, exc)
        await event_bus.publish("stage_error", {
            "stage": stage.value,
            "pageId": page_id,
            "error": f"{type(exc).__name__}: {exc}",
        })
        raise HTTPException(status_code=500, detail=str(exc))


@pipeline_router.post("/{page_id}/detect")
async def detect(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
    scheduler: PipelineScheduler = Depends(get_scheduler),
    registry: ProviderRegistry = Depends(get_registry),
    event_bus: EventBus = Depends(get_event_bus),
):
    result = await _run_stage(page_id, PipelineStage.DETECT, sessions, scheduler, registry, event_bus)
    if isinstance(result, JSONResponse):
        return result
    return {"regions": [r.model_dump() for r in result.regions]}


@pipeline_router.post("/{page_id}/ocr")
async def ocr(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
    scheduler: PipelineScheduler = Depends(get_scheduler),
    registry: ProviderRegistry = Depends(get_registry),
    event_bus: EventBus = Depends(get_event_bus),
):
    result = await _run_stage(page_id, PipelineStage.OCR, sessions, scheduler, registry, event_bus)
    if isinstance(result, JSONResponse):
        return result
    return {"texts": [t.model_dump() for t in result]}


@pipeline_router.post("/{page_id}/translate")
async def translate(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
    scheduler: PipelineScheduler = Depends(get_scheduler),
    registry: ProviderRegistry = Depends(get_registry),
    event_bus: EventBus = Depends(get_event_bus),
):
    result = await _run_stage(page_id, PipelineStage.TRANSLATE, sessions, scheduler, registry, event_bus)
    if isinstance(result, JSONResponse):
        return result
    return {"translations": [t.model_dump() for t in result]}


@pipeline_router.post("/{page_id}/inpaint")
async def inpaint(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
    scheduler: PipelineScheduler = Depends(get_scheduler),
    registry: ProviderRegistry = Depends(get_registry),
    event_bus: EventBus = Depends(get_event_bus),
):
    result = await _run_stage(page_id, PipelineStage.INPAINT, sessions, scheduler, registry, event_bus)
    if isinstance(result, JSONResponse):
        return result
    return {"artifact_url": f"/api/pages/{page_id}/artifacts/inpaint"}


@pipeline_router.post("/{page_id}/render")
async def render(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
    scheduler: PipelineScheduler = Depends(get_scheduler),
    registry: ProviderRegistry = Depends(get_registry),
    event_bus: EventBus = Depends(get_event_bus),
):
    result = await _run_stage(page_id, PipelineStage.RENDER, sessions, scheduler, registry, event_bus)
    if isinstance(result, JSONResponse):
        return result
    return {"artifact_url": f"/api/pages/{page_id}/artifacts/render"}


@pipeline_router.post("/{page_id}/run-all")
async def run_all(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
    scheduler: PipelineScheduler = Depends(get_scheduler),
    registry: ProviderRegistry = Depends(get_registry),
):
    _session_or_404(sessions, page_id)
    try:
        await scheduler.run_all(page_id)
    except StageDependencyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc))

    session = sessions.get(page_id)
    return {"completed_stages": [s.value for s in session.completed_stages]}
