"""Library API — series/chapter structure stored server-side.

Deletes cascade: removing a series or chapter also deletes the member page
sessions from the SessionManager (best-effort per page; already-gone sessions
are skipped). Every mutation publishes ``library_changed`` so other connected
clients refetch.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from neko.api.dependencies import get_event_bus, get_library, get_sessions
from neko.core.library import ChapterPageRecord, ChapterRecord, LibraryTree, SeriesRecord
from neko.pipeline.session import SessionManager
from neko.runtime.event_bus import EventBus
from neko.runtime.library_store import LibraryStore

log = logging.getLogger(__name__)

library_router = APIRouter(prefix="/library", tags=["library"])


# ---------------------------------------------------------------------------
# Request bodies
# ---------------------------------------------------------------------------


class SeriesCreate(BaseModel):
    name: str
    author: str | None = None
    notes: str | None = None
    source_language: str = "ja"
    target_language: str = "en"


class SeriesPatch(BaseModel):
    name: str
    author: str | None = None
    notes: str | None = None
    source_language: str = "ja"
    target_language: str = "en"


class ChapterCreate(BaseModel):
    series_id: str
    number: float
    title: str | None = None


class ChapterPatch(BaseModel):
    number: float
    title: str | None = None


class PageAdd(BaseModel):
    page_id: str
    gallery_index: int | None = None
    index: int | None = None


class PagesReplace(BaseModel):
    pages: list[ChapterPageRecord]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _delete_sessions(sessions: SessionManager, page_ids: list[str]) -> None:
    """Best-effort session cleanup — a half-deleted chapter must not wedge."""
    for page_id in page_ids:
        try:
            sessions.delete(page_id)
        except KeyError:
            pass
        except Exception as exc:
            log.warning("Failed to delete session %s during cascade: %s", page_id, exc)


async def _changed(event_bus: EventBus) -> None:
    await event_bus.publish("library_changed", {})


# ---------------------------------------------------------------------------
# Tree
# ---------------------------------------------------------------------------


@library_router.get("")
async def get_tree(library: LibraryStore = Depends(get_library)) -> LibraryTree:
    return library.snapshot()


# ---------------------------------------------------------------------------
# Series
# ---------------------------------------------------------------------------


@library_router.post("/series", status_code=status.HTTP_201_CREATED)
async def create_series(
    body: SeriesCreate,
    library: LibraryStore = Depends(get_library),
    event_bus: EventBus = Depends(get_event_bus),
) -> SeriesRecord:
    record = await library.create_series(**body.model_dump())
    await _changed(event_bus)
    return record


@library_router.patch("/series/{series_id}")
async def update_series(
    series_id: str,
    body: SeriesPatch,
    library: LibraryStore = Depends(get_library),
    event_bus: EventBus = Depends(get_event_bus),
) -> SeriesRecord:
    try:
        record = await library.update_series(series_id, body.model_dump())
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Series '{series_id}' not found")
    await _changed(event_bus)
    return record


@library_router.delete("/series/{series_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_series(
    series_id: str,
    library: LibraryStore = Depends(get_library),
    sessions: SessionManager = Depends(get_sessions),
    event_bus: EventBus = Depends(get_event_bus),
) -> None:
    try:
        page_ids = await library.delete_series(series_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Series '{series_id}' not found")
    _delete_sessions(sessions, page_ids)
    await _changed(event_bus)


# ---------------------------------------------------------------------------
# Chapters
# ---------------------------------------------------------------------------


@library_router.post("/chapters", status_code=status.HTTP_201_CREATED)
async def create_chapter(
    body: ChapterCreate,
    library: LibraryStore = Depends(get_library),
    event_bus: EventBus = Depends(get_event_bus),
) -> ChapterRecord:
    try:
        record = await library.create_chapter(
            series_id=body.series_id, number=body.number, title=body.title,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Series '{body.series_id}' not found")
    await _changed(event_bus)
    return record


@library_router.patch("/chapters/{chapter_id}")
async def update_chapter(
    chapter_id: str,
    body: ChapterPatch,
    library: LibraryStore = Depends(get_library),
    event_bus: EventBus = Depends(get_event_bus),
) -> ChapterRecord:
    try:
        record = await library.update_chapter(chapter_id, body.model_dump())
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Chapter '{chapter_id}' not found")
    await _changed(event_bus)
    return record


@library_router.delete("/chapters/{chapter_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_chapter(
    chapter_id: str,
    library: LibraryStore = Depends(get_library),
    sessions: SessionManager = Depends(get_sessions),
    event_bus: EventBus = Depends(get_event_bus),
) -> None:
    try:
        page_ids = await library.delete_chapter(chapter_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Chapter '{chapter_id}' not found")
    _delete_sessions(sessions, page_ids)
    await _changed(event_bus)


# ---------------------------------------------------------------------------
# Page membership
# ---------------------------------------------------------------------------


@library_router.post("/chapters/{chapter_id}/pages")
async def add_page(
    chapter_id: str,
    body: PageAdd,
    library: LibraryStore = Depends(get_library),
    event_bus: EventBus = Depends(get_event_bus),
) -> ChapterRecord:
    try:
        record = await library.add_page(
            chapter_id,
            page_id=body.page_id,
            gallery_index=body.gallery_index,
            index=body.index,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Chapter '{chapter_id}' not found")
    await _changed(event_bus)
    return record


@library_router.put("/chapters/{chapter_id}/pages")
async def replace_pages(
    chapter_id: str,
    body: PagesReplace,
    library: LibraryStore = Depends(get_library),
    event_bus: EventBus = Depends(get_event_bus),
) -> ChapterRecord:
    # Membership replacement only; sessions for dropped pages are NOT deleted —
    # use remove_page / delete_chapter / delete_series for cascading deletes.
    try:
        record = await library.set_pages(chapter_id, body.pages)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Chapter '{chapter_id}' not found")
    await _changed(event_bus)
    return record


@library_router.delete("/chapters/{chapter_id}/pages/{page_id}")
async def remove_page(
    chapter_id: str,
    page_id: str,
    library: LibraryStore = Depends(get_library),
    sessions: SessionManager = Depends(get_sessions),
    event_bus: EventBus = Depends(get_event_bus),
) -> ChapterRecord:
    try:
        record = await library.remove_page(chapter_id, page_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    _delete_sessions(sessions, [page_id])
    await _changed(event_bus)
    return record


# ---------------------------------------------------------------------------
# Import (one-time client migration)
# ---------------------------------------------------------------------------


@library_router.post("/import")
async def import_library(
    body: LibraryTree,
    library: LibraryStore = Depends(get_library),
    event_bus: EventBus = Depends(get_event_bus),
) -> LibraryTree:
    await library.import_tree(body)
    await _changed(event_bus)
    return library.snapshot()
