"""Disk-backed library store: the series/chapter structure shared by clients.

The JSON file at ``path`` is the source of truth; the in-memory dicts are a
write-through cache loaded once at construction. Every mutation persists to
disk (atomic tmp-file replace) under an asyncio lock before returning.
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from neko.core.library import (
    ChapterPageRecord,
    ChapterRecord,
    LibraryTree,
    SeriesRecord,
    _now,
)
from neko.pipeline._atomic import atomic_write_json

log = logging.getLogger(__name__)


class LibraryStore:
    def __init__(self, path: Path) -> None:
        self._path = Path(path).expanduser()
        self._lock = asyncio.Lock()
        self._series: dict[str, SeriesRecord] = {}
        self._chapters: dict[str, ChapterRecord] = {}
        self._load()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _load(self) -> None:
        if not self._path.exists():
            return
        try:
            tree = LibraryTree(**json.loads(self._path.read_text(encoding="utf-8")))
        except Exception as exc:
            log.warning("Unreadable library file %s (%s); starting empty", self._path, exc)
            return
        self._series = {s.id: s for s in tree.series}
        self._chapters = {c.id: c for c in tree.chapters}

    def _write(self) -> None:
        atomic_write_json(self._path, self.snapshot().model_dump(mode="json"))

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def snapshot(self) -> LibraryTree:
        return LibraryTree(
            series=list(self._series.values()),
            chapters=list(self._chapters.values()),
        )

    def _get_chapter(self, chapter_id: str) -> ChapterRecord:
        try:
            return self._chapters[chapter_id]
        except KeyError:
            raise KeyError(f"Chapter '{chapter_id}' not found")

    # ------------------------------------------------------------------
    # Series
    # ------------------------------------------------------------------

    async def create_series(self, **fields: Any) -> SeriesRecord:
        async with self._lock:
            record = SeriesRecord(**fields)
            self._series[record.id] = record
            self._write()
            return record

    async def update_series(self, series_id: str, patch: dict[str, Any]) -> SeriesRecord:
        async with self._lock:
            try:
                record = self._series[series_id]
            except KeyError:
                raise KeyError(f"Series '{series_id}' not found")
            updated = record.model_copy(update={**patch, "updated_at": _now()})
            self._series[series_id] = updated
            self._write()
            return updated

    async def delete_series(self, series_id: str) -> list[str]:
        """Remove a series and its chapters; return all member page ids."""
        async with self._lock:
            if series_id not in self._series:
                raise KeyError(f"Series '{series_id}' not found")
            page_ids: list[str] = []
            for chapter in [c for c in self._chapters.values() if c.series_id == series_id]:
                page_ids.extend(p.page_id for p in chapter.pages)
                del self._chapters[chapter.id]
            del self._series[series_id]
            self._write()
            return page_ids

    # ------------------------------------------------------------------
    # Chapters
    # ------------------------------------------------------------------

    async def create_chapter(self, *, series_id: str, number: float, title: str | None = None) -> ChapterRecord:
        async with self._lock:
            if series_id not in self._series:
                raise KeyError(f"Series '{series_id}' not found")
            record = ChapterRecord(series_id=series_id, number=number, title=title)
            self._chapters[record.id] = record
            self._write()
            return record

    async def update_chapter(self, chapter_id: str, patch: dict[str, Any]) -> ChapterRecord:
        async with self._lock:
            record = self._get_chapter(chapter_id)
            updated = record.model_copy(update={**patch, "updated_at": _now()})
            self._chapters[chapter_id] = updated
            self._write()
            return updated

    async def delete_chapter(self, chapter_id: str) -> list[str]:
        """Remove a chapter; return its member page ids."""
        async with self._lock:
            record = self._get_chapter(chapter_id)
            del self._chapters[chapter_id]
            self._write()
            return [p.page_id for p in record.pages]

    # ------------------------------------------------------------------
    # Page membership
    # ------------------------------------------------------------------

    async def add_page(
        self,
        chapter_id: str,
        *,
        page_id: str,
        gallery_index: int | None = None,
        index: int | None = None,
    ) -> ChapterRecord:
        """Insert a page. Explicit ``index`` wins; otherwise gallery pages
        insert in gallery order (an entry without gallery_index uses its
        position as its key, matching the legacy client sort); otherwise append."""
        async with self._lock:
            record = self._get_chapter(chapter_id)
            entries = list(record.pages)
            if index is not None:
                pos = max(0, min(index, len(entries)))
            elif gallery_index is not None:
                pos = len(entries)
                for i, e in enumerate(entries):
                    key = e.gallery_index if e.gallery_index is not None else i
                    if key > gallery_index:
                        pos = i
                        break
            else:
                pos = len(entries)
            entries.insert(pos, ChapterPageRecord(page_id=page_id, gallery_index=gallery_index))
            updated = record.model_copy(update={"pages": entries, "updated_at": _now()})
            self._chapters[chapter_id] = updated
            self._write()
            return updated

    async def set_pages(self, chapter_id: str, pages: list[ChapterPageRecord]) -> ChapterRecord:
        async with self._lock:
            record = self._get_chapter(chapter_id)
            updated = record.model_copy(update={"pages": list(pages), "updated_at": _now()})
            self._chapters[chapter_id] = updated
            self._write()
            return updated

    async def remove_page(self, chapter_id: str, page_id: str) -> ChapterRecord:
        async with self._lock:
            record = self._get_chapter(chapter_id)
            if not any(p.page_id == page_id for p in record.pages):
                raise KeyError(f"Page '{page_id}' not in chapter '{chapter_id}'")
            entries = [p for p in record.pages if p.page_id != page_id]
            updated = record.model_copy(update={"pages": entries, "updated_at": _now()})
            self._chapters[chapter_id] = updated
            self._write()
            return updated

    # ------------------------------------------------------------------
    # Import (one-time client migration)
    # ------------------------------------------------------------------

    async def import_tree(self, tree: LibraryTree) -> None:
        """Idempotent upsert by id — re-running the same import is harmless.

        Records are upserted keyed on their ``id`` field; existing records with
        the same id are silently overwritten.  No referential integrity is
        enforced: chapters are NOT checked to reference an existing series.
        This is acceptable because the payload is built from a consistent
        IndexedDB tree on the client, so the caller guarantees coherence for
        the one-time migration use-case.
        """
        async with self._lock:
            for s in tree.series:
                self._series[s.id] = s
            for c in tree.chapters:
                self._chapters[c.id] = c
            self._write()
