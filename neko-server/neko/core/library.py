"""Library records: series and chapters with ordered page membership.

A chapter's ``pages`` list order IS the page order (no sort_order field).
``gallery_index`` is the page's original 0-based gallery position — stable
across deletes, so a retried gallery download re-inserts into the right slot.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from pydantic import BaseModel, Field


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id() -> str:
    return str(uuid.uuid4())


class ChapterPageRecord(BaseModel):
    page_id: str
    gallery_index: int | None = None


class SeriesRecord(BaseModel):
    id: str = Field(default_factory=_new_id)
    name: str
    author: str | None = None
    notes: str | None = None
    source_language: str = "ja"
    target_language: str = "en"
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)


class ChapterRecord(BaseModel):
    id: str = Field(default_factory=_new_id)
    series_id: str
    number: float
    title: str | None = None
    pages: list[ChapterPageRecord] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_now)
    updated_at: datetime = Field(default_factory=_now)


class LibraryTree(BaseModel):
    series: list[SeriesRecord] = Field(default_factory=list)
    chapters: list[ChapterRecord] = Field(default_factory=list)
