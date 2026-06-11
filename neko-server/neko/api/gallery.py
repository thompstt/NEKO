"""Gallery API router - resolve a hitomi link and download its pages.

The browser cannot fetch hitomi images directly (CORS + a required Referer
header), so these endpoints proxy the work server-side. Chapters themselves
live only in the client; this router is stateless beyond the session it
creates per downloaded image.
"""
from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from neko.api.dependencies import get_sessions
from neko.pipeline.session import SessionManager
from neko.sources import hitomi

gallery_router = APIRouter(prefix="/gallery", tags=["gallery"])


def _get_http_client(request: Request) -> httpx.AsyncClient:
    """Return an AsyncClient. Tests install a factory on app.state."""
    factory = getattr(request.app.state, "http_client_factory", None)
    if factory is not None:
        return factory()
    return httpx.AsyncClient()


class CreatePageRequest(BaseModel):
    gallery_id: int
    index: int


@gallery_router.get("/resolve")
async def resolve(url: str, request: Request):
    """Resolve a hitomi gallery URL/ID to metadata for the create dialog."""
    try:
        gallery_id = hitomi.parse_gallery_url(url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    client = _get_http_client(request)
    try:
        info = await hitomi.fetch_gallery_info(gallery_id, client=client)
    except hitomi.HitomiError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    finally:
        await client.aclose()

    return {
        "gallery_id": info.id,
        "title": info.title,
        "title_japanese": info.title_japanese,
        "language": info.language,
        "page_count": len(info.files),
    }


@gallery_router.post("/pages", status_code=status.HTTP_201_CREATED)
async def create_page_from_gallery(
    body: CreatePageRequest,
    request: Request,
    sessions: SessionManager = Depends(get_sessions),
):
    """Download one gallery image and create a page session from it."""
    client = _get_http_client(request)
    try:
        try:
            info = await hitomi.fetch_gallery_info(body.gallery_id, client=client)
        except hitomi.HitomiError as exc:
            raise HTTPException(status_code=502, detail=str(exc))

        if body.index < 0 or body.index >= len(info.files):
            raise HTTPException(
                status_code=404,
                detail=f"index {body.index} out of range (0..{len(info.files) - 1})",
            )

        try:
            gg = await hitomi.fetch_gg_context(client=client)
            image = await hitomi.download_image(info.files[body.index], gg, client=client)
        except hitomi.HitomiError as exc:
            raise HTTPException(status_code=502, detail=str(exc))
    finally:
        await client.aclose()

    session = sessions.create(image)
    return {"page_id": session.id, "created_at": session.created_at.isoformat()}
