"""Pages API router — session lifecycle and artifact retrieval."""
from __future__ import annotations

import io
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, status
from fastapi.responses import JSONResponse, Response
from PIL import Image

from neko.api.dependencies import get_sessions
from neko.core.enums import PipelineStage
from neko.core.models import DetectionResult, TextRegion
from neko.pipeline.session import SessionManager

pages_router = APIRouter(prefix="/pages", tags=["pages"])


@pages_router.post("", status_code=status.HTTP_201_CREATED)
async def upload_page(
    file: UploadFile = File(...),
    sessions: SessionManager = Depends(get_sessions),
):
    """Upload an image, create a session, return {page_id, created_at}."""
    image = await file.read()
    session = sessions.create(image)
    return {"page_id": session.id, "created_at": session.created_at.isoformat()}


@pages_router.get("")
async def list_pages(sessions: SessionManager = Depends(get_sessions)):
    """List all sessions as PageSummary dicts."""
    return [s.model_dump() for s in sessions.list()]


@pages_router.get("/{page_id}")
async def get_page(page_id: str, sessions: SessionManager = Depends(get_sessions)):
    """Return page metadata and completed_stages; 404 if missing."""
    try:
        session = sessions.get(page_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Page '{page_id}' not found")
    return {
        "page_id": session.id,
        "created_at": session.created_at.isoformat(),
        "completed_stages": [s.value for s in session.completed_stages],
    }


@pages_router.delete("/{page_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_page(page_id: str, sessions: SessionManager = Depends(get_sessions)):
    """Delete a session; 204 on success, 404 if missing."""
    try:
        sessions.delete(page_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Page '{page_id}' not found")


@pages_router.post("/{page_id}/save")
async def save_page(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
):
    """Save session to ~/.neko/sessions/{page_id}; return {path}."""
    try:
        sessions.get(page_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Page '{page_id}' not found")

    save_dir = Path("~/.neko/sessions").expanduser() / page_id
    sessions.save(page_id, save_dir)
    return {"path": str(save_dir)}


@pages_router.post("/load")
async def load_page(request: Request, sessions: SessionManager = Depends(get_sessions)):
    """Load session from path in request body; return {page_id, created_at}."""
    body = await request.json()
    path = body.get("path")
    if not path:
        raise HTTPException(status_code=422, detail="'path' is required in request body")
    try:
        session = sessions.load(Path(path))
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"page_id": session.id, "created_at": session.created_at.isoformat()}


@pages_router.get("/{page_id}/artifacts/{stage}")
async def get_artifact(
    page_id: str,
    stage: str,
    sessions: SessionManager = Depends(get_sessions),
):
    """Return the binary artifact for a completed stage; 404 if missing."""
    try:
        session = sessions.get(page_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Page '{page_id}' not found")

    try:
        pipeline_stage = PipelineStage(stage)
    except ValueError:
        raise HTTPException(status_code=404, detail=f"Unknown stage '{stage}'")

    artifact = session.artifacts.get(pipeline_stage)
    if artifact is None:
        raise HTTPException(
            status_code=404,
            detail=f"Stage '{stage}' not completed for page '{page_id}'",
        )

    # Inpaint/Render artifacts are raw bytes
    if isinstance(artifact, bytes):
        return Response(content=artifact, media_type="image/png")

    # DetectionResult: mask is an ndarray served separately via /mask
    if isinstance(artifact, DetectionResult):
        return JSONResponse(content=artifact.model_dump(exclude={"mask"}))

    if hasattr(artifact, "model_dump"):
        return JSONResponse(content=artifact.model_dump())
    if isinstance(artifact, list):
        return JSONResponse(content=[
            item.model_dump() if hasattr(item, "model_dump") else item
            for item in artifact
        ])

    raise HTTPException(status_code=500, detail="Cannot serialize artifact")


@pages_router.get("/{page_id}/mask")
async def get_mask(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
):
    """Return the detection mask as PNG bytes; 404 if no mask exists."""
    try:
        session = sessions.get(page_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Page '{page_id}' not found")

    detection = session.artifacts.get(PipelineStage.DETECT)
    if detection is None or detection.mask is None:
        raise HTTPException(status_code=404, detail="No mask available")

    buf = io.BytesIO()
    Image.fromarray(detection.mask, mode="L").save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")


@pages_router.put("/{page_id}/regions")
async def update_regions(
    page_id: str,
    request: Request,
    sessions: SessionManager = Depends(get_sessions),
):
    """Push client-side manual regions into the session's detection result."""
    try:
        session = sessions.get(page_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Page '{page_id}' not found")

    body = await request.json()
    raw_regions = body.get("regions", [])

    regions = [TextRegion(**r) for r in raw_regions]

    existing = session.artifacts.get(PipelineStage.DETECT)
    if existing is not None:
        merged = DetectionResult(
            regions=list(existing.regions) + regions,
            mask=existing.mask,
            metadata={**existing.metadata, "manual_count": len(regions)},
        )
    else:
        merged = DetectionResult(
            regions=regions,
            mask=None,
            metadata={"manual_count": len(regions)},
        )

    await sessions.persist_stage(page_id, PipelineStage.DETECT, merged)
    return {"count": len(regions)}
