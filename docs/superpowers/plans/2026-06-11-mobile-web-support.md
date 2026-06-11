# Mobile Web Support Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move the manga library (series/chapters/page ordering) from browser IndexedDB to the server so any device sees the same library, then make the Library/Chapter views responsive and give the Reader touch controls (tap zones, swipe, pinch) for phone use.

**Architecture:** A `LibraryStore` on the server persists a JSON tree to `~/.neko/library.json`; new `/api/library` REST endpoints expose it with server-side cascade deletes of page sessions. The web client replaces all IndexedDB metadata access with one react-query `["library"]` query + plain mutation calls that invalidate it. Mobile is the same routes/components adapting via Tailwind `md:` breakpoints; behavioral switches (tile tap target, reader chrome) use a `useMediaQuery` hook.

**Tech Stack:** FastAPI + Pydantic (server), React 19 + react-query 5 + zustand + Tailwind v4 (client), pytest + vitest.

**Spec:** `docs/superpowers/specs/2026-06-11-mobile-web-design.md`

**Conventions used below:**
- Server tests run from `neko-server/`: `../venv/Scripts/python.exe -m pytest <path> -v`
- Web tests run from `neko-web/`: `npx vitest run <path>`; type check: `npx tsc -b`
- The client's `apiFetch`/`apiJson` helpers auto-convert camelCase↔snake_case (see `src/api/caseConvert.ts`), so client types are camelCase while server models are snake_case. Don't hand-convert.
- Reading direction is **LTR**: right tap / left swipe = next page (matches desktop's `ArrowRight` = next).

---

### Task 1: Server — library records + LibraryStore

**Files:**
- Create: `neko-server/neko/core/library.py`
- Create: `neko-server/neko/runtime/library_store.py`
- Test: `neko-server/tests/test_runtime/test_library_store.py`

- [ ] **Step 1: Write the failing tests**

Create `neko-server/tests/test_runtime/test_library_store.py`:

```python
"""LibraryStore — CRUD, page ordering, cascade collection, persistence."""
from __future__ import annotations

import json

import pytest

from neko.core.library import ChapterPageRecord, LibraryTree
from neko.runtime.library_store import LibraryStore


@pytest.fixture
def store(tmp_path):
    return LibraryStore(tmp_path / "library.json")


async def _seed(store: LibraryStore):
    """One series with one chapter containing pages a, b, c."""
    s = await store.create_series(name="Yotsuba")
    c = await store.create_chapter(series_id=s.id, number=1, title="Intro")
    for i, pid in enumerate(["a", "b", "c"]):
        await store.add_page(c.id, page_id=pid, gallery_index=i)
    return s, c


class TestSeries:
    async def test_create_and_snapshot(self, store):
        s = await store.create_series(name="Yotsuba", author="Azuma")
        tree = store.snapshot()
        assert [x.name for x in tree.series] == ["Yotsuba"]
        assert tree.series[0].author == "Azuma"
        assert tree.series[0].source_language == "ja"
        assert s.id  # uuid assigned

    async def test_update(self, store):
        s = await store.create_series(name="old")
        updated = await store.update_series(s.id, {"name": "new", "notes": "hi"})
        assert updated.name == "new"
        assert updated.notes == "hi"
        assert updated.updated_at >= s.updated_at

    async def test_update_unknown_raises(self, store):
        with pytest.raises(KeyError):
            await store.update_series("nope", {"name": "x"})

    async def test_delete_cascades_and_returns_page_ids(self, store):
        s, c = await _seed(store)
        page_ids = await store.delete_series(s.id)
        assert sorted(page_ids) == ["a", "b", "c"]
        tree = store.snapshot()
        assert tree.series == [] and tree.chapters == []


class TestChapters:
    async def test_create_requires_series(self, store):
        with pytest.raises(KeyError):
            await store.create_chapter(series_id="nope", number=1)

    async def test_update(self, store):
        s, c = await _seed(store)
        updated = await store.update_chapter(c.id, {"number": 2.5, "title": None})
        assert updated.number == 2.5
        assert updated.title is None

    async def test_delete_returns_page_ids(self, store):
        s, c = await _seed(store)
        page_ids = await store.delete_chapter(c.id)
        assert sorted(page_ids) == ["a", "b", "c"]
        assert store.snapshot().chapters == []
        # series remains
        assert [x.id for x in store.snapshot().series] == [s.id]


class TestPages:
    async def test_append_order(self, store):
        s, c = await _seed(store)
        got = store.snapshot().chapters[0]
        assert [p.page_id for p in got.pages] == ["a", "b", "c"]

    async def test_gallery_index_insert_into_gap(self, store):
        """A retried gallery page lands back in its original slot."""
        s = await store.create_series(name="x")
        c = await store.create_chapter(series_id=s.id, number=1)
        await store.add_page(c.id, page_id="p0", gallery_index=0)
        await store.add_page(c.id, page_id="p2", gallery_index=2)
        await store.add_page(c.id, page_id="p1", gallery_index=1)  # retry lands in the middle
        got = store.snapshot().chapters[0]
        assert [p.page_id for p in got.pages] == ["p0", "p1", "p2"]

    async def test_explicit_index_insert(self, store):
        s, c = await _seed(store)
        await store.add_page(c.id, page_id="x", index=1)
        got = store.snapshot().chapters[0]
        assert [p.page_id for p in got.pages] == ["a", "x", "b", "c"]

    async def test_remove_page(self, store):
        s, c = await _seed(store)
        await store.remove_page(c.id, "b")
        got = store.snapshot().chapters[0]
        assert [p.page_id for p in got.pages] == ["a", "c"]

    async def test_remove_unknown_page_raises(self, store):
        s, c = await _seed(store)
        with pytest.raises(KeyError):
            await store.remove_page(c.id, "nope")

    async def test_set_pages_replaces_atomically(self, store):
        s, c = await _seed(store)
        await store.set_pages(c.id, [
            ChapterPageRecord(page_id="c"),
            ChapterPageRecord(page_id="a"),
        ])
        got = store.snapshot().chapters[0]
        assert [p.page_id for p in got.pages] == ["c", "a"]


class TestPersistence:
    async def test_round_trip(self, store, tmp_path):
        s, c = await _seed(store)
        # Fresh store reading the same file sees identical state.
        reloaded = LibraryStore(tmp_path / "library.json")
        tree = reloaded.snapshot()
        assert [x.name for x in tree.series] == ["Yotsuba"]
        assert [p.page_id for p in tree.chapters[0].pages] == ["a", "b", "c"]

    async def test_missing_file_is_empty(self, tmp_path):
        store = LibraryStore(tmp_path / "does-not-exist.json")
        assert store.snapshot() == LibraryTree()

    async def test_corrupt_file_is_empty_not_fatal(self, tmp_path):
        path = tmp_path / "library.json"
        path.write_text("{ not json", encoding="utf-8")
        store = LibraryStore(path)
        assert store.snapshot() == LibraryTree()


class TestImport:
    async def test_import_upserts_by_id(self, store):
        s, c = await _seed(store)
        incoming = LibraryTree(**json.loads(store.snapshot().model_dump_json()))
        incoming.series[0].name = "Renamed"
        await store.import_tree(incoming)
        tree = store.snapshot()
        assert len(tree.series) == 1
        assert tree.series[0].name == "Renamed"
```

- [ ] **Step 2: Run tests to verify they fail**

Run (from `neko-server/`): `../venv/Scripts/python.exe -m pytest tests/test_runtime/test_library_store.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'neko.core.library'`

Note: the project's pytest is configured for async tests (existing tests are bare `async def`); follow the same style.

- [ ] **Step 3: Create the record models**

Create `neko-server/neko/core/library.py`:

```python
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
```

- [ ] **Step 4: Create the store**

Create `neko-server/neko/runtime/library_store.py`:

```python
"""Disk-backed library store: the series/chapter structure shared by clients.

The JSON file at ``path`` is the source of truth; the in-memory dicts are a
write-through cache loaded once at construction. Every mutation persists to
disk (atomic tmp-file replace) under an asyncio lock before returning.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from neko.core.library import (
    ChapterPageRecord,
    ChapterRecord,
    LibraryTree,
    SeriesRecord,
)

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
        self._path.parent.mkdir(parents=True, exist_ok=True)
        data = self.snapshot().model_dump(mode="json")
        tmp = self._path.with_name(self._path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self._path)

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
            updated = record.model_copy(update={**patch, "updated_at": datetime.now(timezone.utc)})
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
            updated = record.model_copy(update={**patch, "updated_at": datetime.now(timezone.utc)})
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
            updated = record.model_copy(update={"pages": entries, "updated_at": datetime.now(timezone.utc)})
            self._chapters[chapter_id] = updated
            self._write()
            return updated

    async def set_pages(self, chapter_id: str, pages: list[ChapterPageRecord]) -> ChapterRecord:
        async with self._lock:
            record = self._get_chapter(chapter_id)
            updated = record.model_copy(update={"pages": list(pages), "updated_at": datetime.now(timezone.utc)})
            self._chapters[chapter_id] = updated
            self._write()
            return updated

    async def remove_page(self, chapter_id: str, page_id: str) -> ChapterRecord:
        async with self._lock:
            record = self._get_chapter(chapter_id)
            if not any(p.page_id == page_id for p in record.pages):
                raise KeyError(f"Page '{page_id}' not in chapter '{chapter_id}'")
            entries = [p for p in record.pages if p.page_id != page_id]
            updated = record.model_copy(update={"pages": entries, "updated_at": datetime.now(timezone.utc)})
            self._chapters[chapter_id] = updated
            self._write()
            return updated

    # ------------------------------------------------------------------
    # Import (one-time client migration)
    # ------------------------------------------------------------------

    async def import_tree(self, tree: LibraryTree) -> None:
        """Idempotent upsert by id — re-running the same import is harmless."""
        async with self._lock:
            for s in tree.series:
                self._series[s.id] = s
            for c in tree.chapters:
                self._chapters[c.id] = c
            self._write()
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `../venv/Scripts/python.exe -m pytest tests/test_runtime/test_library_store.py -v`
Expected: all PASS

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/core/library.py neko-server/neko/runtime/library_store.py neko-server/tests/test_runtime/test_library_store.py
git commit -m "feat(server): library records and disk-backed LibraryStore"
```

---

### Task 2: Server — library router: tree + series CRUD

**Files:**
- Create: `neko-server/neko/api/library.py`
- Modify: `neko-server/neko/api/dependencies.py`
- Modify: `neko-server/tests/test_api/conftest.py`
- Test: `neko-server/tests/test_api/test_library.py`

- [ ] **Step 1: Add the test fixture**

In `neko-server/tests/test_api/conftest.py`:

1. Add imports at the top with the other neko imports:

```python
from neko.api.library import library_router
from neko.runtime.library_store import LibraryStore
```

2. In `_build_test_app`, add `library_router` to the router includes:

```python
    app.include_router(pages_router)
    app.include_router(pipeline_router)
    app.include_router(config_router)
    app.include_router(events_router)
    app.include_router(library_router)
```

3. Give `_build_test_app` a `library=None` keyword and attach it to state alongside the others:

```python
def _build_test_app(sessions, scheduler, registry, event_bus, config=None, library=None) -> FastAPI:
```

and after `app.state.event_bus = event_bus` (with the other state assignments):

```python
    app.state.library = library
```

4. Add a fixture at the bottom of the file:

```python
@pytest.fixture
async def library_client(tmp_path):
    """Async HTTP client with a fresh LibraryStore + SessionManager."""
    event_bus = EventBus()
    registry = ProviderRegistry(event_bus)
    sessions = SessionManager(tmp_path / "sessions")
    scheduler = PipelineScheduler(registry, sessions, event_bus=event_bus)
    library = LibraryStore(tmp_path / "library.json")

    app = _build_test_app(sessions, scheduler, registry, event_bus, library=library)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        # expose collaborators for assertions
        c.sessions = sessions
        c.library = library
        c.event_bus = event_bus
        yield c
```

- [ ] **Step 2: Write the failing tests**

Create `neko-server/tests/test_api/test_library.py`:

```python
"""Library API — tree, series CRUD with session cascade."""
from __future__ import annotations


async def _create_series(client, name="Yotsuba") -> dict:
    res = await client.post("/library/series", json={"name": name, "author": "Azuma"})
    assert res.status_code == 201
    return res.json()


class TestTree:
    async def test_empty_tree(self, library_client):
        res = await library_client.get("/library")
        assert res.status_code == 200
        assert res.json() == {"series": [], "chapters": []}


class TestSeriesCrud:
    async def test_create_returns_record(self, library_client):
        body = await _create_series(library_client)
        assert body["name"] == "Yotsuba"
        assert body["source_language"] == "ja"
        assert body["id"]

    async def test_create_appears_in_tree(self, library_client):
        await _create_series(library_client)
        tree = (await library_client.get("/library")).json()
        assert len(tree["series"]) == 1

    async def test_patch(self, library_client):
        s = await _create_series(library_client)
        res = await library_client.patch(f"/library/series/{s['id']}", json={
            "name": "New", "author": None, "notes": "n",
            "source_language": "ja", "target_language": "en",
        })
        assert res.status_code == 200
        assert res.json()["name"] == "New"
        assert res.json()["author"] is None

    async def test_patch_unknown_404(self, library_client):
        res = await library_client.patch("/library/series/nope", json={
            "name": "x", "source_language": "ja", "target_language": "en",
        })
        assert res.status_code == 404

    async def test_delete_cascades_page_sessions(self, library_client, sample_image_bytes):
        s = await _create_series(library_client)
        ch = (await library_client.post("/library/chapters", json={
            "series_id": s["id"], "number": 1,
        })).json()
        # a real page session, registered as a member of the chapter
        up = await library_client.post(
            "/pages", files={"file": ("p.png", sample_image_bytes, "image/png")}
        )
        page_id = up.json()["page_id"]
        await library_client.post(f"/library/chapters/{ch['id']}/pages", json={"page_id": page_id})

        res = await library_client.delete(f"/library/series/{s['id']}")
        assert res.status_code == 204
        # session is gone from the SessionManager too
        assert (await library_client.get(f"/pages/{page_id}")).status_code == 404
        assert (await library_client.get("/library")).json() == {"series": [], "chapters": []}

    async def test_delete_unknown_404(self, library_client):
        res = await library_client.delete("/library/series/nope")
        assert res.status_code == 404
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api/test_library.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'neko.api.library'`

- [ ] **Step 4: Add the dependency accessor**

In `neko-server/neko/api/dependencies.py`, append:

```python
def get_library(request: Request):
    from neko.runtime.library_store import LibraryStore  # noqa: F401 (typing only)
    return request.app.state.library
```

- [ ] **Step 5: Create the router (series endpoints + tree)**

Create `neko-server/neko/api/library.py`:

```python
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
```

- [ ] **Step 6: Run tests — series tests pass, chapter-dependent ones still fail**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api/test_library.py -v`
Expected: `TestTree` and most of `TestSeriesCrud` PASS; `test_delete_cascades_page_sessions` FAILS with 404/405 on `/library/chapters` (added in Task 3). That's the next task's red test — acceptable to proceed.

- [ ] **Step 7: Commit**

```bash
git add neko-server/neko/api/library.py neko-server/neko/api/dependencies.py neko-server/tests/test_api/conftest.py neko-server/tests/test_api/test_library.py
git commit -m "feat(server): /api/library tree + series CRUD with session cascade"
```

---

### Task 3: Server — chapter CRUD + page membership endpoints

**Files:**
- Modify: `neko-server/neko/api/library.py`
- Test: `neko-server/tests/test_api/test_library.py`

- [ ] **Step 1: Write the failing tests**

Append to `neko-server/tests/test_api/test_library.py`:

```python
async def _upload_page(client, sample_image_bytes) -> str:
    res = await client.post("/pages", files={"file": ("p.png", sample_image_bytes, "image/png")})
    return res.json()["page_id"]


class TestChapterCrud:
    async def test_create(self, library_client):
        s = await _create_series(library_client)
        res = await library_client.post("/library/chapters", json={
            "series_id": s["id"], "number": 1.5, "title": "Intro",
        })
        assert res.status_code == 201
        assert res.json()["number"] == 1.5
        assert res.json()["pages"] == []

    async def test_create_unknown_series_404(self, library_client):
        res = await library_client.post("/library/chapters", json={"series_id": "nope", "number": 1})
        assert res.status_code == 404

    async def test_patch(self, library_client):
        s = await _create_series(library_client)
        ch = (await library_client.post("/library/chapters", json={"series_id": s["id"], "number": 1})).json()
        res = await library_client.patch(f"/library/chapters/{ch['id']}", json={"number": 2, "title": "T"})
        assert res.status_code == 200
        assert res.json()["title"] == "T"

    async def test_delete_cascades_sessions(self, library_client, sample_image_bytes):
        s = await _create_series(library_client)
        ch = (await library_client.post("/library/chapters", json={"series_id": s["id"], "number": 1})).json()
        page_id = await _upload_page(library_client, sample_image_bytes)
        await library_client.post(f"/library/chapters/{ch['id']}/pages", json={"page_id": page_id})
        res = await library_client.delete(f"/library/chapters/{ch['id']}")
        assert res.status_code == 204
        assert (await library_client.get(f"/pages/{page_id}")).status_code == 404


class TestPageMembership:
    async def test_add_and_order(self, library_client):
        s = await _create_series(library_client)
        ch = (await library_client.post("/library/chapters", json={"series_id": s["id"], "number": 1})).json()
        await library_client.post(f"/library/chapters/{ch['id']}/pages", json={"page_id": "p0", "gallery_index": 0})
        await library_client.post(f"/library/chapters/{ch['id']}/pages", json={"page_id": "p2", "gallery_index": 2})
        res = await library_client.post(f"/library/chapters/{ch['id']}/pages", json={"page_id": "p1", "gallery_index": 1})
        assert res.status_code == 200
        assert [p["page_id"] for p in res.json()["pages"]] == ["p0", "p1", "p2"]

    async def test_add_unknown_chapter_404(self, library_client):
        res = await library_client.post("/library/chapters/nope/pages", json={"page_id": "x"})
        assert res.status_code == 404

    async def test_replace(self, library_client):
        s = await _create_series(library_client)
        ch = (await library_client.post("/library/chapters", json={"series_id": s["id"], "number": 1})).json()
        await library_client.post(f"/library/chapters/{ch['id']}/pages", json={"page_id": "a"})
        await library_client.post(f"/library/chapters/{ch['id']}/pages", json={"page_id": "b"})
        res = await library_client.put(f"/library/chapters/{ch['id']}/pages", json={
            "pages": [{"page_id": "b"}, {"page_id": "a"}],
        })
        assert res.status_code == 200
        assert [p["page_id"] for p in res.json()["pages"]] == ["b", "a"]

    async def test_remove_deletes_session(self, library_client, sample_image_bytes):
        s = await _create_series(library_client)
        ch = (await library_client.post("/library/chapters", json={"series_id": s["id"], "number": 1})).json()
        page_id = await _upload_page(library_client, sample_image_bytes)
        await library_client.post(f"/library/chapters/{ch['id']}/pages", json={"page_id": page_id})
        res = await library_client.delete(f"/library/chapters/{ch['id']}/pages/{page_id}")
        assert res.status_code == 200
        assert res.json()["pages"] == []
        assert (await library_client.get(f"/pages/{page_id}")).status_code == 404

    async def test_remove_unknown_page_404(self, library_client):
        s = await _create_series(library_client)
        ch = (await library_client.post("/library/chapters", json={"series_id": s["id"], "number": 1})).json()
        res = await library_client.delete(f"/library/chapters/{ch['id']}/pages/nope")
        assert res.status_code == 404
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api/test_library.py -v`
Expected: new tests FAIL (404/405 — routes don't exist)

- [ ] **Step 3: Implement chapter + page endpoints**

Append to `neko-server/neko/api/library.py`:

```python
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
```

- [ ] **Step 4: Run tests to verify everything passes**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api/test_library.py -v`
Expected: all PASS (including Task 2's `test_delete_cascades_page_sessions`)

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/api/library.py neko-server/tests/test_api/test_library.py
git commit -m "feat(server): chapter CRUD and page-membership endpoints"
```

---

### Task 4: Server — import endpoint, events assertion, main.py wiring, SPA fallback

**Files:**
- Modify: `neko-server/neko/api/library.py`
- Modify: `neko-server/neko/runtime/config.py`
- Modify: `neko-server/neko/main.py`
- Test: `neko-server/tests/test_api/test_library.py`

- [ ] **Step 1: Write the failing tests**

Append to `neko-server/tests/test_api/test_library.py`:

```python
class TestImport:
    async def test_import_builds_tree(self, library_client):
        payload = {
            "series": [{
                "id": "s1", "name": "Yotsuba", "author": "Azuma",
                "source_language": "ja", "target_language": "en",
                "created_at": "2026-01-01T00:00:00+00:00",
                "updated_at": "2026-01-02T00:00:00+00:00",
            }],
            "chapters": [{
                "id": "c1", "series_id": "s1", "number": 1, "title": "Intro",
                "pages": [{"page_id": "a", "gallery_index": 0}, {"page_id": "b"}],
                "created_at": "2026-01-01T00:00:00+00:00",
                "updated_at": "2026-01-02T00:00:00+00:00",
            }],
        }
        res = await library_client.post("/library/import", json=payload)
        assert res.status_code == 200
        tree = res.json()
        assert [s["id"] for s in tree["series"]] == ["s1"]
        assert [p["page_id"] for p in tree["chapters"][0]["pages"]] == ["a", "b"]

    async def test_import_is_idempotent(self, library_client):
        payload = {
            "series": [{"id": "s1", "name": "X", "source_language": "ja", "target_language": "en",
                        "created_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00"}],
            "chapters": [],
        }
        await library_client.post("/library/import", json=payload)
        await library_client.post("/library/import", json=payload)
        tree = (await library_client.get("/library")).json()
        assert len(tree["series"]) == 1


class TestEvents:
    async def test_mutations_publish_library_changed(self, library_client):
        queue = library_client.event_bus.subscribe()
        await _create_series(library_client)
        event = queue.get_nowait()
        assert event["type"] == "library_changed"
```

- [ ] **Step 2: Run tests to verify the import tests fail**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api/test_library.py -v`
Expected: `TestImport` FAILS (405/404); `TestEvents` PASSES already (events were added with the endpoints) — that's fine, it pins the behavior.

- [ ] **Step 3: Implement the import endpoint**

Append to `neko-server/neko/api/library.py`:

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `../venv/Scripts/python.exe -m pytest tests/test_api/test_library.py -v`
Expected: all PASS

- [ ] **Step 5: Add the config field**

In `neko-server/neko/runtime/config.py`:

1. After the line `sessions_dir: str = "~/.neko/sessions"` add:

```python
    library_path: str = "~/.neko/library.json"
```

2. In `_load_toml`, extend the flat-keys tuple (currently `("host", "port", "model_cache_dir", "sessions_dir", "font_path")`) to:

```python
        for key in ("host", "port", "model_cache_dir", "sessions_dir", "font_path", "library_path"):
```

- [ ] **Step 6: Wire LibraryStore + router + SPA fallback into main.py**

In `neko-server/neko/main.py`:

1. Add imports (with the other `neko.api` imports):

```python
from neko.api.library import library_router
from neko.runtime.library_store import LibraryStore
```

2. In `lifespan`, after `sessions.hydrate()`:

```python
        library = LibraryStore(Path(config.library_path).expanduser())
```

3. In the `app.state` block, after `app.state.sessions = sessions`:

```python
        app.state.library = library
```

4. In the router registration, add to the `/api` group only (NOT the legacy group — the Swift client never used it):

```python
    api.include_router(library_router)
```

5. Replace the static mount at the bottom:

```python
    # Serve web frontend if built (neko-server/neko/main.py -> repo root / neko-web/dist)
    _static = Path(__file__).resolve().parent.parent.parent / "neko-web" / "dist"
    if _static.is_dir():
        app.mount("/", StaticFiles(directory=str(_static), html=True))
```

with an SPA-fallback subclass (deep links like `/chapter/x` must serve index.html):

```python
    # Serve web frontend if built (neko-server/neko/main.py -> repo root / neko-web/dist).
    # Unknown paths fall back to index.html so client-side routes survive a
    # refresh / deep link on another device.
    _static = Path(__file__).resolve().parent.parent.parent / "neko-web" / "dist"
    if _static.is_dir():
        app.mount("/", _SpaStaticFiles(directory=str(_static), html=True))
```

and add the class at module level (below `AuthMiddleware`):

```python
from starlette.exceptions import HTTPException as StarletteHTTPException


class _SpaStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code == 404:
                return await super().get_response("index.html", scope)
            raise
```

- [ ] **Step 7: Run the whole server suite**

Run: `../venv/Scripts/python.exe -m pytest tests -v`
Expected: all PASS (no regressions)

- [ ] **Step 8: Commit**

```bash
git add neko-server/neko/api/library.py neko-server/neko/runtime/config.py neko-server/neko/main.py neko-server/tests/test_api/test_library.py
git commit -m "feat(server): library import endpoint, app wiring, SPA fallback"
```

---

### Task 5: Client — types, libraryClient, queryClient module

**Files:**
- Modify: `neko-web/src/api/types.ts`
- Modify: `neko-web/src/api/client.ts`
- Create: `neko-web/src/api/libraryClient.ts`
- Create: `neko-web/src/queryClient.ts`
- Modify: `neko-web/src/main.tsx`
- Test: `neko-web/src/api/__tests__/libraryClient.test.ts`

- [ ] **Step 1: Add the client types**

In `neko-web/src/api/types.ts`, append:

```ts
// ── Server-side library ─────────────────────────────────────────────────

export interface ChapterPageEntry {
  pageId: string;
  galleryIndex?: number | null;
}

export interface SeriesRecord {
  id: string;
  name: string;
  author?: string | null;
  notes?: string | null;
  sourceLanguage: string;
  targetLanguage: string;
  createdAt: string;
  updatedAt: string;
}

export interface ChapterRecord {
  id: string;
  seriesId: string;
  number: number;
  title?: string | null;
  pages: ChapterPageEntry[];
  createdAt: string;
  updatedAt: string;
}

export interface LibraryTree {
  series: SeriesRecord[];
  chapters: ChapterRecord[];
}
```

and extend the `ServerEvent` union with one more member:

```ts
  | { type: "library_changed" };
```

(replace the `;` after the current last member `{ type: "run_cancelled"; ... }` with the new line above).

- [ ] **Step 2: Export the fetch helpers**

In `neko-web/src/api/client.ts`, add `export` to the three helpers (signatures unchanged):

```ts
export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
export async function apiJson<T>(path: string, method: string, body?: unknown): Promise<T> {
export async function apiFetchRaw(path: string, init?: RequestInit): Promise<Response> {
```

- [ ] **Step 3: Write the failing test**

Create `neko-web/src/api/__tests__/libraryClient.test.ts` (follow the fetch-mock style of `client.test.ts` in the same directory — check it briefly and reuse its mock helper if one exists; otherwise):

```ts
import { describe, it, expect, vi, beforeEach } from "vitest";
import { libraryApi } from "../libraryClient";

function mockFetchOnce(body: unknown, status = 200) {
  (globalThis.fetch as ReturnType<typeof vi.fn>).mockResolvedValueOnce({
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as Response);
}

beforeEach(() => {
  globalThis.fetch = vi.fn();
  localStorage.clear();
});

describe("libraryApi", () => {
  it("getLibrary converts snake_case to camelCase", async () => {
    mockFetchOnce({
      series: [{ id: "s1", name: "X", source_language: "ja", target_language: "en",
                 created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z" }],
      chapters: [{ id: "c1", series_id: "s1", number: 1, pages: [{ page_id: "p1", gallery_index: 0 }],
                   created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z" }],
    });
    const tree = await libraryApi.getLibrary();
    expect(tree.series[0].sourceLanguage).toBe("ja");
    expect(tree.chapters[0].seriesId).toBe("s1");
    expect(tree.chapters[0].pages[0]).toEqual({ pageId: "p1", galleryIndex: 0 });
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/library", expect.anything());
  });

  it("createChapter posts snake_case body", async () => {
    mockFetchOnce({ id: "c1", series_id: "s1", number: 2, pages: [],
                    created_at: "x", updated_at: "x" });
    await libraryApi.createChapter({ seriesId: "s1", number: 2, title: "T" });
    const [url, init] = (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe("/api/library/chapters");
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({
      series_id: "s1", number: 2, title: "T",
    });
  });

  it("addChapterPage hits the membership route", async () => {
    mockFetchOnce({ id: "c1", series_id: "s1", number: 1, pages: [{ page_id: "p" }],
                    created_at: "x", updated_at: "x" });
    await libraryApi.addChapterPage("c1", { pageId: "p", galleryIndex: 3 });
    const [url, init] = (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe("/api/library/chapters/c1/pages");
    expect((init as RequestInit).method).toBe("POST");
  });

  it("removeChapterPage issues DELETE", async () => {
    mockFetchOnce({ id: "c1", series_id: "s1", number: 1, pages: [], created_at: "x", updated_at: "x" });
    await libraryApi.removeChapterPage("c1", "p");
    const [url, init] = (globalThis.fetch as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe("/api/library/chapters/c1/pages/p");
    expect((init as RequestInit).method).toBe("DELETE");
  });
});
```

- [ ] **Step 4: Run the test to verify it fails**

Run (from `neko-web/`): `npx vitest run src/api/__tests__/libraryClient.test.ts`
Expected: FAIL — `Cannot find module '../libraryClient'`

- [ ] **Step 5: Create the library client**

Create `neko-web/src/api/libraryClient.ts`:

```ts
/**
 * libraryClient — typed calls for the server-side library (/api/library).
 * The shared helpers handle auth, base URL, and case conversion.
 */
import { apiFetch, apiJson, apiFetchRaw } from "./client";
import type { ChapterPageEntry, ChapterRecord, LibraryTree, SeriesRecord } from "./types";

export interface SeriesUpsert {
  name: string;
  author?: string;
  notes?: string;
  sourceLanguage?: string;
  targetLanguage?: string;
}

export const libraryApi = {
  getLibrary: () => apiFetch<LibraryTree>("/library", { method: "GET" }),

  createSeries: (body: SeriesUpsert) =>
    apiJson<SeriesRecord>("/library/series", "POST", body),
  updateSeries: (seriesId: string, body: SeriesUpsert) =>
    apiJson<SeriesRecord>(`/library/series/${seriesId}`, "PATCH", body),
  deleteSeries: async (seriesId: string): Promise<void> => {
    await apiFetchRaw(`/library/series/${seriesId}`, { method: "DELETE" });
  },

  createChapter: (body: { seriesId: string; number: number; title?: string }) =>
    apiJson<ChapterRecord>("/library/chapters", "POST", body),
  updateChapter: (chapterId: string, body: { number: number; title?: string }) =>
    apiJson<ChapterRecord>(`/library/chapters/${chapterId}`, "PATCH", body),
  deleteChapter: async (chapterId: string): Promise<void> => {
    await apiFetchRaw(`/library/chapters/${chapterId}`, { method: "DELETE" });
  },

  addChapterPage: (chapterId: string, body: { pageId: string; galleryIndex?: number; index?: number }) =>
    apiJson<ChapterRecord>(`/library/chapters/${chapterId}/pages`, "POST", body),
  setChapterPages: (chapterId: string, pages: ChapterPageEntry[]) =>
    apiJson<ChapterRecord>(`/library/chapters/${chapterId}/pages`, "PUT", { pages }),
  /** Removes membership AND deletes the page session server-side. */
  removeChapterPage: (chapterId: string, pageId: string) =>
    apiJson<ChapterRecord>(`/library/chapters/${chapterId}/pages/${pageId}`, "DELETE"),

  importLibrary: (tree: LibraryTree) =>
    apiJson<LibraryTree>("/library/import", "POST", tree),
};
```

- [ ] **Step 6: Extract the query client (usable outside React)**

Create `neko-web/src/queryClient.ts`:

```ts
/**
 * Shared QueryClient + library cache invalidation, importable from non-React
 * modules (zustand stores, event handlers).
 */
import { QueryClient } from "@tanstack/react-query";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: false,
    },
  },
});

export const LIBRARY_KEY = ["library"] as const;

export function invalidateLibrary(): void {
  void queryClient.invalidateQueries({ queryKey: LIBRARY_KEY });
}
```

Update `neko-web/src/main.tsx` to use it — replace the inline `const queryClient = new QueryClient({...})` block and its import with:

```ts
import { QueryClientProvider } from "@tanstack/react-query";
import { queryClient } from "./queryClient";
```

- [ ] **Step 7: Run tests + type check**

Run: `npx vitest run src/api/__tests__/libraryClient.test.ts && npx tsc -b`
Expected: PASS, no type errors

- [ ] **Step 8: Commit**

```bash
git add neko-web/src/api/types.ts neko-web/src/api/client.ts neko-web/src/api/libraryClient.ts neko-web/src/queryClient.ts neko-web/src/main.tsx neko-web/src/api/__tests__/libraryClient.test.ts
git commit -m "feat(web): library API client, shared query client, library types"
```

---

### Task 6: Client — useLibrary hooks, migration, App wiring

**Files:**
- Create: `neko-web/src/hooks/useLibrary.ts`
- Create: `neko-web/src/db/migrateLibrary.ts`
- Modify: `neko-web/src/App.tsx`
- Test: `neko-web/src/hooks/__tests__/useLibrary.test.ts`
- Test: `neko-web/src/db/__tests__/migrateLibrary.test.ts`

- [ ] **Step 1: Write the failing selector tests**

Create `neko-web/src/hooks/__tests__/useLibrary.test.ts` (the selectors are pure functions — no React needed):

```ts
import { describe, it, expect } from "vitest";
import {
  seriesSorted, chaptersOf, chapterById, chapterOfPage, pagesOf, EMPTY_TREE,
} from "../useLibrary";
import type { LibraryTree } from "../../api/types";

const tree: LibraryTree = {
  series: [
    { id: "s1", name: "A", sourceLanguage: "ja", targetLanguage: "en",
      createdAt: "2026-01-01T00:00:00Z", updatedAt: "2026-01-01T00:00:00Z" },
    { id: "s2", name: "B", sourceLanguage: "ja", targetLanguage: "en",
      createdAt: "2026-01-01T00:00:00Z", updatedAt: "2026-02-01T00:00:00Z" },
  ],
  chapters: [
    { id: "c2", seriesId: "s1", number: 2, pages: [],
      createdAt: "x", updatedAt: "x" },
    { id: "c1", seriesId: "s1", number: 1,
      pages: [{ pageId: "p1", galleryIndex: 0 }, { pageId: "p2" }],
      createdAt: "x", updatedAt: "x" },
  ],
};

describe("library selectors", () => {
  it("seriesSorted orders by updatedAt desc", () => {
    expect(seriesSorted(tree).map((s) => s.id)).toEqual(["s2", "s1"]);
  });

  it("chaptersOf filters and sorts by number", () => {
    expect(chaptersOf(tree, "s1").map((c) => c.id)).toEqual(["c1", "c2"]);
    expect(chaptersOf(tree, "s2")).toEqual([]);
  });

  it("chapterById finds a chapter", () => {
    expect(chapterById(tree, "c1")?.number).toBe(1);
    expect(chapterById(tree, "nope")).toBeUndefined();
  });

  it("chapterOfPage finds the containing chapter", () => {
    expect(chapterOfPage(tree, "p2")?.id).toBe("c1");
    expect(chapterOfPage(tree, "nope")).toBeUndefined();
  });

  it("pagesOf derives sortOrder from list position", () => {
    const pages = pagesOf(chapterById(tree, "c1")!);
    expect(pages).toEqual([
      { pageId: "p1", sortOrder: 0, galleryIndex: 0 },
      { pageId: "p2", sortOrder: 1, galleryIndex: undefined },
    ]);
  });

  it("EMPTY_TREE is empty", () => {
    expect(EMPTY_TREE).toEqual({ series: [], chapters: [] });
  });
});
```

- [ ] **Step 2: Run to verify failure**

Run: `npx vitest run src/hooks/__tests__/useLibrary.test.ts`
Expected: FAIL — module not found

- [ ] **Step 3: Implement the hooks module**

Create `neko-web/src/hooks/useLibrary.ts`:

```ts
/**
 * useLibrary — react-query layer over the server-side library.
 *
 * One ["library"] query holds the whole tree (it's small). Mutations live in
 * libraryApi; callers invalidate via invalidateLibrary() from ../queryClient.
 * Selectors below are pure functions over the tree.
 */
import { useQuery } from "@tanstack/react-query";
import { libraryApi } from "../api/libraryClient";
import { LIBRARY_KEY } from "../queryClient";
import type { ChapterRecord, LibraryTree, SeriesRecord } from "../api/types";

export const EMPTY_TREE: LibraryTree = { series: [], chapters: [] };

export function useLibrary() {
  return useQuery({ queryKey: LIBRARY_KEY, queryFn: libraryApi.getLibrary });
}

/** Series newest-first (same ordering the IndexedDB library used). */
export function seriesSorted(tree: LibraryTree): SeriesRecord[] {
  return [...tree.series].sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
}

/** Chapters of one series, by chapter number. */
export function chaptersOf(tree: LibraryTree, seriesId: string): ChapterRecord[] {
  return tree.chapters
    .filter((c) => c.seriesId === seriesId)
    .sort((a, b) => a.number - b.number);
}

export function chapterById(tree: LibraryTree, chapterId: string): ChapterRecord | undefined {
  return tree.chapters.find((c) => c.id === chapterId);
}

export function chapterOfPage(tree: LibraryTree, pageId: string): ChapterRecord | undefined {
  return tree.chapters.find((c) => c.pages.some((p) => p.pageId === pageId));
}

export interface PageRef {
  pageId: string;
  /** 0-based position in the chapter (list order IS page order). */
  sortOrder: number;
  galleryIndex?: number | null;
}

export function pagesOf(chapter: ChapterRecord): PageRef[] {
  return chapter.pages.map((e, i) => ({
    pageId: e.pageId,
    sortOrder: i,
    galleryIndex: e.galleryIndex,
  }));
}
```

- [ ] **Step 4: Write the failing migration test**

Create `neko-web/src/db/__tests__/migrateLibrary.test.ts` (the project already uses `fake-indexeddb` — check how `src/api/__tests__/galleryClient.test.ts` or `util/__tests__/deletePageCascade.test.ts` set up `libraryDb` and follow that pattern):

```ts
import { describe, it, expect, vi, beforeEach } from "vitest";
import "fake-indexeddb/auto";
import { libraryDb, _resetDbForTesting } from "../libraryDb";
import { maybeMigrateLibrary } from "../migrateLibrary";
import { libraryApi } from "../../api/libraryClient";

vi.mock("../../api/libraryClient", () => ({
  libraryApi: {
    getLibrary: vi.fn(),
    importLibrary: vi.fn().mockResolvedValue({ series: [], chapters: [] }),
  },
}));

beforeEach(async () => {
  vi.clearAllMocks();
  _resetDbForTesting();
  indexedDB.deleteDatabase("neko-library");
});

describe("maybeMigrateLibrary", () => {
  it("does nothing when the server already has a library", async () => {
    vi.mocked(libraryApi.getLibrary).mockResolvedValue({
      series: [{ id: "s", name: "x", sourceLanguage: "ja", targetLanguage: "en", createdAt: "", updatedAt: "" }],
      chapters: [],
    });
    expect(await maybeMigrateLibrary()).toBe(false);
    expect(libraryApi.importLibrary).not.toHaveBeenCalled();
  });

  it("does nothing when IndexedDB is empty", async () => {
    vi.mocked(libraryApi.getLibrary).mockResolvedValue({ series: [], chapters: [] });
    expect(await maybeMigrateLibrary()).toBe(false);
    expect(libraryApi.importLibrary).not.toHaveBeenCalled();
  });

  it("pushes the IndexedDB tree, pages ordered by sortOrder", async () => {
    vi.mocked(libraryApi.getLibrary).mockResolvedValue({ series: [], chapters: [] });
    const db = await libraryDb();
    await db.put("series", {
      id: "s1", name: "Yotsuba", author: "Azuma", sourceLanguage: "ja", targetLanguage: "en",
      createdAt: new Date("2026-01-01"), updatedAt: new Date("2026-01-02"),
    });
    await db.put("chapters", {
      id: "c1", seriesId: "s1", number: 1, title: "Intro", pageIds: [],
      createdAt: new Date("2026-01-01"), updatedAt: new Date("2026-01-02"),
    });
    await db.put("pages", { id: "r2", chapterId: "c1", serverPageId: "p2", sortOrder: 1 });
    await db.put("pages", { id: "r1", chapterId: "c1", serverPageId: "p1", sortOrder: 0, galleryIndex: 0 });

    expect(await maybeMigrateLibrary()).toBe(true);
    const payload = vi.mocked(libraryApi.importLibrary).mock.calls[0][0];
    expect(payload.series[0]).toMatchObject({ id: "s1", name: "Yotsuba", author: "Azuma" });
    expect(payload.chapters[0].pages).toEqual([
      { pageId: "p1", galleryIndex: 0 },
      { pageId: "p2", galleryIndex: undefined },
    ]);
  });
});
```

- [ ] **Step 5: Run to verify failure, then implement the migration**

Run: `npx vitest run src/db/__tests__/migrateLibrary.test.ts` — FAIL (module not found).

Create `neko-web/src/db/migrateLibrary.ts`:

```ts
/**
 * One-time migration: push the legacy IndexedDB library to an empty server.
 * Idempotent (server upserts by id) and non-destructive — the IndexedDB rows
 * are left in place as a backup; they simply stop being written.
 */
import { libraryDb } from "./libraryDb";
import { libraryApi } from "../api/libraryClient";
import type { LibraryTree } from "../api/types";

export async function maybeMigrateLibrary(): Promise<boolean> {
  const tree = await libraryApi.getLibrary();
  if (tree.series.length > 0 || tree.chapters.length > 0) return false;

  const db = await libraryDb();
  const series = await db.getAll("series");
  if (series.length === 0) return false;
  const chapters = await db.getAll("chapters");
  const pages = await db.getAll("pages");

  const byChapter = new Map<string, typeof pages>();
  for (const p of pages) {
    const list = byChapter.get(p.chapterId) ?? [];
    list.push(p);
    byChapter.set(p.chapterId, list);
  }

  const payload: LibraryTree = {
    series: series.map((s) => ({
      id: s.id,
      name: s.name,
      author: s.author,
      notes: s.notes,
      sourceLanguage: s.sourceLanguage,
      targetLanguage: s.targetLanguage,
      createdAt: new Date(s.createdAt).toISOString(),
      updatedAt: new Date(s.updatedAt).toISOString(),
    })),
    chapters: chapters.map((c) => ({
      id: c.id,
      seriesId: c.seriesId,
      number: c.number,
      title: c.title,
      pages: (byChapter.get(c.id) ?? [])
        .sort((a, b) => a.sortOrder - b.sortOrder)
        .map((p) => ({ pageId: p.serverPageId, galleryIndex: p.galleryIndex })),
      createdAt: new Date(c.createdAt).toISOString(),
      updatedAt: new Date(c.updatedAt).toISOString(),
    })),
  };

  await libraryApi.importLibrary(payload);
  return true;
}
```

Run: `npx vitest run src/db/__tests__/migrateLibrary.test.ts` — Expected: PASS.

- [ ] **Step 6: Wire migration + library_changed into App**

In `neko-web/src/App.tsx`:

1. Add imports:

```ts
import { EventStream } from "./api/eventStream";
import { invalidateLibrary } from "./queryClient";
import { maybeMigrateLibrary } from "./db/migrateLibrary";
import { useToastStore } from "./stores/toastStore";
```

2. Inside `App()`, add (after the existing `useState` lines):

```ts
  const toast = useToastStore((s) => s.show);

  // One-time legacy-library migration, then keep the cache fresh via SSE.
  useEffect(() => {
    maybeMigrateLibrary()
      .then((migrated) => { if (migrated) invalidateLibrary(); })
      .catch((err) => toast(`Library migration failed: ${(err as Error).message}`, "error"));
  }, [toast]);

  useEffect(() => {
    const es = new EventStream();
    es.onEvent = (event) => {
      if (event.type === "library_changed") invalidateLibrary();
    };
    es.connect();
    return () => es.disconnect();
  }, []);
```

Note: `StrictMode` double-invokes effects in dev; `maybeMigrateLibrary` is idempotent so the double call is harmless.

- [ ] **Step 7: Run tests + type check**

Run: `npx vitest run src/hooks/__tests__/useLibrary.test.ts src/db/__tests__/migrateLibrary.test.ts && npx tsc -b`
Expected: PASS

- [ ] **Step 8: Commit**

```bash
git add neko-web/src/hooks/useLibrary.ts neko-web/src/db/migrateLibrary.ts neko-web/src/App.tsx neko-web/src/hooks/__tests__/useLibrary.test.ts neko-web/src/db/__tests__/migrateLibrary.test.ts
git commit -m "feat(web): useLibrary query layer, one-time migration, SSE invalidation"
```

---

### Task 7: Client — migrate LibraryView, SeriesShelf, ChapterCover, LibraryDialogs

**Files:**
- Modify: `neko-web/src/views/LibraryView.tsx`
- Modify: `neko-web/src/components/library/SeriesShelf.tsx`
- Modify: `neko-web/src/components/library/ChapterCover.tsx`
- Modify: `neko-web/src/components/library/LibraryDialogs.tsx`

No new unit tests in this task (these are wiring changes verified by type check + existing component tests + Task 16's manual pass); `CreateChapterDialog.test.tsx` must keep passing.

- [ ] **Step 1: Switch the dialog/cover types to API records**

In `neko-web/src/components/library/LibraryDialogs.tsx` replace:

```ts
import type { Series } from "../../db/libraryDb";
```

with:

```ts
import type { SeriesRecord as Series } from "../../api/types";
```

(the alias keeps the rest of the file unchanged — the field names match).

In `neko-web/src/components/library/ChapterCover.tsx` replace:

```ts
import type { Chapter } from "../../db/libraryDb"; // existing IndexedDB type
```

with:

```ts
import type { ChapterRecord as Chapter } from "../../api/types";
```

- [ ] **Step 2: Rewrite LibraryView's data layer**

In `neko-web/src/views/LibraryView.tsx`:

1. Replace the imports of `libraryDb`/`Series` with:

```ts
import { libraryApi } from "../api/libraryClient";
import { invalidateLibrary } from "../queryClient";
import { useLibrary, seriesSorted, EMPTY_TREE } from "../hooks/useLibrary";
import type { SeriesRecord as Series } from "../api/types";
```

2. Replace the `series` state + `refreshKey` machinery:

```ts
  const { data: tree = EMPTY_TREE } = useLibrary();
  const series = seriesSorted(tree);
```

Delete `const [series, setSeries] = useState…`, `const [refreshKey, setRefreshKey]…`, the `refresh` callback, and the `useEffect` that reads IndexedDB.

3. Replace the handlers:

```ts
  const handleCreateSeries = async (name: string, author?: string) => {
    try {
      await libraryApi.createSeries({ name, author });
      invalidateLibrary();
    } catch (err) {
      toast(`Failed to create series: ${(err as Error).message}`, "error");
    }
  };

  const handleEditSeries = async (patch: SeriesEditPatch) => {
    if (!editingSeries) return;
    try {
      await libraryApi.updateSeries(editingSeries.id, patch);
    } catch (err) {
      toast(`Failed to save series: ${(err as Error).message}`, "error");
    } finally {
      setEditingSeries(null);
      invalidateLibrary();
    }
  };

  // Server cascades: chapters, page memberships, and page sessions.
  const handleDeleteSeries = async () => {
    if (!deletingSeries) return;
    const target = deletingSeries;
    try {
      await libraryApi.deleteSeries(target.id);
      toast(`Deleted “${target.name}”`, "info");
    } catch (err) {
      toast(`Failed to delete series: ${(err as Error).message}`, "error");
    } finally {
      setDeletingSeries(null);
      setEditingSeries(null);
      invalidateLibrary();
    }
  };

  const handleCreateChapter = async (number: number, title?: string, gallery?: GallerySubmitInfo) => {
    if (!pendingChapterSeriesId) return;
    try {
      const chapter = await libraryApi.createChapter({
        seriesId: pendingChapterSeriesId,
        number,
        title,
      });
      setPendingChapterSeriesId(null);
      invalidateLibrary();
      if (gallery) {
        useDownloadStore
          .getState()
          .startDownload(chapter.id, gallery.galleryId, gallery.pageCount)
          .catch((err) => toast(`Download failed: ${(err as Error).message}`, "error"));
        navigate(`/chapter/${chapter.id}`);
      }
    } catch (err) {
      toast(`Failed to create chapter: ${(err as Error).message}`, "error");
    }
  };
```

4. `SeriesShelf` no longer needs `refreshTick` — pass the chapters down instead (next step). Update the JSX:

```tsx
        <div className="flex flex-col gap-9 mt-7">
          {series.map((s) => (
            <SeriesShelf
              key={s.id}
              series={s}
              chapters={chaptersOf(tree, s.id)}
              onAddChapter={setPendingChapterSeriesId}
              onEditSeries={setEditingSeries}
            />
          ))}
        </div>
```

and add `chaptersOf` to the `useLibrary` import list.

- [ ] **Step 3: Rewrite SeriesShelf's data layer**

Replace the data plumbing in `neko-web/src/components/library/SeriesShelf.tsx`. New full component (header/JSX unchanged except the chapters source; the per-page `api.getPage` aggregate fan-out is intentionally kept per spec):

```tsx
/**
 * SeriesShelf — one wide row in the library: series header (title / author /
 * chapter count / "edit series") plus a strip of ChapterCovers with a
 * trailing "+ new chapter" tile. Chapter metadata comes from the server
 * library tree (passed down); per-page stage aggregates still fan out to
 * GET /pages/{id}.
 */

import { useEffect, useState } from "react";
import type { ChapterRecord, SeriesRecord, PipelineStage } from "../../api/types";
import { api } from "../../api/client";
import ChapterCover from "./ChapterCover";

interface Props {
  series: SeriesRecord;
  chapters: ChapterRecord[];
  onAddChapter: (seriesId: string) => void;
  onEditSeries: (series: SeriesRecord) => void;
}

export default function SeriesShelf({ series, chapters, onAddChapter, onEditSeries }: Props) {
  /** chapterId -> completed-stage union across the chapter's pages. */
  const [aggregates, setAggregates] = useState<Record<string, PipelineStage[]>>({});

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const out: Record<string, PipelineStage[]> = {};
      await Promise.all(
        chapters.map(async (c) => {
          const details = await Promise.all(
            c.pages.map((p) => api.getPage(p.pageId).catch(() => null)),
          );
          const union = new Set<PipelineStage>();
          for (const d of details) {
            if (d) d.completedStages.forEach((s) => union.add(s as PipelineStage));
          }
          out[c.id] = [...union];
        }),
      );
      if (!cancelled) setAggregates(out);
    })();
    return () => { cancelled = true; };
  }, [chapters]);

  return (
    <section>
      {/* series header */}
      <header className="flex items-baseline justify-between mb-4 pb-2.5 border-b border-ink-3/15">
        <div className="flex items-baseline gap-3.5 min-w-0">
          <h2 className="font-serif text-[22px] font-semibold m-0">{series.name}</h2>
          {series.author && (
            <span className="font-serif italic text-[13px] text-ink-2">by {series.author}</span>
          )}
        </div>
        <div className="flex items-center gap-3.5 shrink-0">
          <span className="font-sans text-[10px] tracking-[0.14em] uppercase text-ink-3">
            {chapters.length} chapter{chapters.length === 1 ? "" : "s"}
          </span>
          <button
            onClick={() => onEditSeries(series)}
            className="bg-transparent border-0 text-ink-3 font-serif italic text-[12px] cursor-pointer hover:text-ink"
          >
            edit series
          </button>
        </div>
      </header>

      <div className="flex items-start gap-5 flex-wrap">
        {chapters.map((c) => (
          <ChapterCover
            key={c.id}
            seriesName={series.name}
            chapter={c}
            completedStages={aggregates[c.id] ?? []}
            pageCount={c.pages.length}
            firstPageId={c.pages[0]?.pageId}
          />
        ))}

        {/* "+ new chapter" tile */}
        <button
          onClick={() => onAddChapter(series.id)}
          className="w-[168px] h-[252px] border-[1.5px] border-dashed border-ink-3/40 rounded-[2px] flex flex-col items-center justify-center gap-2 cursor-pointer bg-transparent hover:bg-cream transition-colors"
        >
          <span className="font-serif italic text-[32px] leading-none text-ink-2">+</span>
          <span className="font-serif italic text-[12px] text-ink-3">new chapter</span>
        </button>
      </div>
    </section>
  );
}
```

Note: `PipelineStage` is exported from `../../api/types` (verify; if it lives elsewhere keep the existing import path used before).

- [ ] **Step 4: Type check and existing tests**

Run: `npx tsc -b && npx vitest run src/components/library`
Expected: clean build; `CreateChapterDialog.test.tsx` PASSES. (`LibraryView` itself has no test file today.)

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/views/LibraryView.tsx neko-web/src/components/library
git commit -m "feat(web): library view reads/writes the server library"
```

---

### Task 8: Client — migrate downloadStore

**Files:**
- Modify: `neko-web/src/stores/downloadStore.ts`
- Modify: `neko-web/src/stores/__tests__/downloadStore.test.ts`

- [ ] **Step 1: Update the tests first**

Open `neko-web/src/stores/__tests__/downloadStore.test.ts`. Replace its IndexedDB-based setup with library-API mocks. The store's observable behavior to pin:

- `startDownload` calls `api.createPageFromGallery` once per index and `libraryApi.addChapterPage(chapterId, { pageId, galleryIndex: index })` for each success.
- Failed indices end up in `failedIndices`; status settles.
- `retryFailed` re-runs only the failed indices.
- `cancel` stops the loop.

Mock shape (replace the file's existing `vi.mock` of `../../db/libraryDb` / `api` as needed):

```ts
vi.mock("../../api/client", () => ({
  api: { createPageFromGallery: vi.fn() },
}));
vi.mock("../../api/libraryClient", () => ({
  libraryApi: { addChapterPage: vi.fn().mockResolvedValue({}) },
}));
vi.mock("../../queryClient", () => ({
  invalidateLibrary: vi.fn(),
}));
```

Keep/adapt the existing test cases to assert against `libraryApi.addChapterPage` instead of IndexedDB rows (e.g. previously "writes a page row with galleryIndex" becomes "registers the page with galleryIndex"). Delete assertions about `syncChapterPageIds` / `chapter.pageIds` / thumbnails — that machinery is going away.

- [ ] **Step 2: Run to verify the updated tests fail**

Run: `npx vitest run src/stores/__tests__/downloadStore.test.ts`
Expected: FAIL (store still writes IndexedDB)

- [ ] **Step 3: Rewrite the store**

Replace `neko-web/src/stores/downloadStore.ts` with:

```ts
import { create } from "zustand";
import { api } from "../api/client";
import { libraryApi } from "../api/libraryClient";
import { invalidateLibrary } from "../queryClient";

const CONCURRENCY = 4;

type Status = "idle" | "running" | "settled";

interface DownloadState {
  status: Status;
  chapterId: string | null;
  galleryId: number | null;
  total: number;
  done: number;
  failedIndices: number[];
  startDownload: (chapterId: string, galleryId: number, pageCount: number) => Promise<void>;
  retryFailed: () => Promise<void>;
  cancel: () => void;
  reset: () => void;
}

// Cancellation flag lives outside the store so the running loop can read the
// latest value without re-subscribing.
let cancelled = false;

/** Download one gallery image and register it in the chapter. Throws on failure.
 *  The server inserts by galleryIndex, so a retried page lands back in its slot. */
async function downloadOne(
  chapterId: string,
  galleryId: number,
  index: number,
): Promise<string> {
  const result = await api.createPageFromGallery(galleryId, index);
  await libraryApi.addChapterPage(chapterId, { pageId: result.pageId, galleryIndex: index });
  return result.pageId;
}

/** Run `indices` through downloadOne with bounded concurrency. Returns the failed indices. */
async function runIndices(
  chapterId: string,
  galleryId: number,
  indices: number[],
  onProgress: () => void,
): Promise<number[]> {
  const failed: number[] = [];
  let cursor = 0;
  async function worker() {
    while (cursor < indices.length) {
      if (cancelled) return;
      const index = indices[cursor++];
      try {
        await downloadOne(chapterId, galleryId, index);
      } catch {
        failed.push(index);
      }
      onProgress();
    }
  }
  const workers = Array.from({ length: Math.min(CONCURRENCY, indices.length) }, worker);
  await Promise.all(workers);
  return failed;
}

export const useDownloadStore = create<DownloadState>((set, get) => ({
  status: "idle",
  chapterId: null,
  galleryId: null,
  total: 0,
  done: 0,
  failedIndices: [],

  startDownload: async (chapterId, galleryId, pageCount) => {
    if (get().status === "running") {
      throw new Error("A download is already in progress");
    }
    cancelled = false;
    set({
      status: "running",
      chapterId,
      galleryId,
      total: pageCount,
      done: 0,
      failedIndices: [],
    });

    const indices = Array.from({ length: pageCount }, (_, i) => i);
    const failed = await runIndices(chapterId, galleryId, indices, () =>
      set((s) => ({ done: s.done + 1 })),
    );

    invalidateLibrary();
    set({ status: "settled", failedIndices: failed.sort((a, b) => a - b) });
  },

  retryFailed: async () => {
    if (get().status === "running") {
      throw new Error("A download is already in progress");
    }
    const { chapterId, galleryId, failedIndices } = get();
    if (!chapterId || galleryId == null || failedIndices.length === 0) return;
    cancelled = false;
    set({ status: "running", done: 0, total: failedIndices.length });
    const stillFailed = await runIndices(chapterId, galleryId, failedIndices, () =>
      set((s) => ({ done: s.done + 1 })),
    );
    invalidateLibrary();
    set({ status: "settled", failedIndices: stillFailed.sort((a, b) => a - b) });
  },

  cancel: () => {
    cancelled = true;
  },

  reset: () => {
    cancelled = false;
    set({
      status: "idle",
      chapterId: null,
      galleryId: null,
      total: 0,
      done: 0,
      failedIndices: [],
    });
  },
}));
```

- [ ] **Step 4: Run tests**

Run: `npx vitest run src/stores/__tests__/downloadStore.test.ts && npx tsc -b`
Expected: PASS. (`tsc` will flag `views/ChapterView.tsx` only if its imports broke — ChapterView is migrated next task; if `tsc -b` fails on ChapterView's `makeThumbnail` usage, that's expected to remain until Task 9 — in that case run vitest only and do the full type check in Task 9.)

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/stores/downloadStore.ts neko-web/src/stores/__tests__/downloadStore.test.ts
git commit -m "feat(web): gallery downloads register pages in the server library"
```

---

### Task 9: Client — migrate ChapterView

**Files:**
- Modify: `neko-web/src/views/ChapterView.tsx`
- Modify: `neko-web/src/views/__tests__/ChapterViewDownload.test.tsx`

- [ ] **Step 1: Rewrite ChapterView's data plumbing**

In `neko-web/src/views/ChapterView.tsx`:

1. Replace imports — remove `libraryDb`/`Chapter`/`LibraryPage`/`Page`, `deletePageCascade`, `makeThumbnail`; add:

```ts
import { libraryApi } from "../api/libraryClient";
import { invalidateLibrary } from "../queryClient";
import { useLibrary, chapterById, pagesOf, EMPTY_TREE, type PageRef } from "../hooks/useLibrary";
```

2. Replace the `PageDetail` interface:

```ts
interface PageDetail extends PageRef {
  completedStages: PipelineStage[];
}
```

3. Replace the chapter/series/pages state + `refresh`:

```ts
  const { data: tree = EMPTY_TREE, refetch } = useLibrary();
  const chapter = chapterId ? chapterById(tree, chapterId) : undefined;
  const seriesName = chapter
    ? tree.series.find((s) => s.id === chapter.seriesId)?.name ?? ""
    : "";
  const [pages, setPages] = useState<PageDetail[]>([]);

  // Re-fetch per-page stage details whenever the chapter's page list changes.
  const pageRefs = chapter ? pagesOf(chapter) : [];
  const pageKey = pageRefs.map((p) => p.pageId).join(",");
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const detailed = await Promise.all(
        pageRefs.map(async (p) => {
          try {
            const detail = await api.getPage(p.pageId);
            return { ...p, completedStages: detail.completedStages as PipelineStage[] };
          } catch {
            return { ...p, completedStages: [] as PipelineStage[] };
          }
        }),
      );
      if (!cancelled) setPages(detailed);
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pageKey]);

  const refresh = useCallback(async () => {
    invalidateLibrary();
    await refetch();
  }, [refetch]);
```

(Keep the existing download-progress debounced `useEffect`, but its body calls this new `refresh`.)

4. `handleFiles` — upload then register membership (no thumbnails, no IndexedDB):

```ts
  const handleFiles = useCallback(async (files: File[]) => {
    if (!chapterId || files.length === 0) return;
    setUploading(true);
    try {
      for (const file of files) {
        try {
          const result = await api.uploadPage(file);
          await libraryApi.addChapterPage(chapterId, { pageId: result.pageId });
        } catch (err) {
          toast(`Upload failed for ${file.name}: ${(err as Error).message}`, "error");
        }
      }
      await refresh();
    } finally {
      setUploading(false);
    }
  }, [chapterId, refresh, toast]);
```

5. `handleDeletePage` — server cascade:

```ts
  const handleDeletePage = useCallback(async () => {
    if (!pendingDelete || !chapterId) return;
    try {
      await libraryApi.removeChapterPage(chapterId, pendingDelete.pageId);
      toast(`Deleted page ${pendingDelete.pageNumber}`, "info");
    } catch (err) {
      toast(`Delete failed: ${(err as Error).message}`, "error");
    } finally {
      setPendingDelete(null);
      await refresh();
    }
  }, [pendingDelete, chapterId, refresh, toast]);
```

6. `handleEditChapter` / `handleDeleteChapter`:

```ts
  const handleEditChapter = useCallback(async (patch: ChapterEditPatch) => {
    if (!chapter) return;
    try {
      await libraryApi.updateChapter(chapter.id, patch);
    } catch (err) {
      toast(`Failed to save chapter: ${(err as Error).message}`, "error");
    }
    await refresh();
  }, [chapter, refresh, toast]);

  const handleDeleteChapter = useCallback(async () => {
    if (!chapter) return;
    try {
      await libraryApi.deleteChapter(chapter.id);
      toast(`Deleted chapter ${chapter.number}`, "info");
      invalidateLibrary();
      navigate("/");
    } catch (err) {
      toast(`Failed to delete chapter: ${(err as Error).message}`, "error");
      setConfirmDeleteChapterOpen(false);
      setEditChapterOpen(false);
    }
  }, [chapter, navigate, toast]);
```

7. Everywhere the JSX used `p.serverPageId`, use `p.pageId`; `key={p.id}` becomes `key={p.pageId}`; `openFirstPage` navigates to `pages[0].pageId`. The batch-run logic (`runSelected`, `cancelBatch`, the EventStream effect) is unchanged apart from those renames.

8. `ExportDialog` props: `pages={pages.map((p) => ({ pageId: p.pageId, number: p.sortOrder + 1, done: p.completedStages.length === 5 }))}` — same shape, renamed field source.

- [ ] **Step 2: Update the download view test**

`neko-web/src/views/__tests__/ChapterViewDownload.test.tsx` currently seeds IndexedDB for the chapter. Update its setup to mock `useLibrary`'s fetch instead: mock `../../api/libraryClient` so `libraryApi.getLibrary` resolves a tree containing the chapter under download, and keep the downloadStore interactions as-is. Assert the same UI behavior (progress banner, retry, dismiss).

- [ ] **Step 3: Run tests + type check**

Run: `npx vitest run src/views/__tests__/ChapterViewDownload.test.tsx && npx tsc -b`
Expected: PASS, and the Task-8 `tsc` debt (makeThumbnail import) is now resolved.

- [ ] **Step 4: Commit**

```bash
git add neko-web/src/views/ChapterView.tsx neko-web/src/views/__tests__/ChapterViewDownload.test.tsx
git commit -m "feat(web): chapter view reads/writes the server library"
```

---

### Task 10: Client — imagery from server only (PageThumb, useReaderImage, Canvas, useChapterExport)

**Files:**
- Modify: `neko-web/src/components/shared/PageThumb.tsx`
- Modify: `neko-web/src/hooks/useReaderImage.ts`
- Modify: `neko-web/src/components/workspace/Canvas.tsx`
- Modify: `neko-web/src/hooks/useChapterExport.ts`
- Modify: `neko-web/src/hooks/__tests__/useReaderImage.test.ts`
- Modify: `neko-web/src/hooks/__tests__/useChapterExport.test.ts`

- [ ] **Step 1: PageThumb — drop the IndexedDB cache, add an in-memory one**

Replace the caching portion of `neko-web/src/components/shared/PageThumb.tsx`: delete `readCached`/`writeCached` and the `libraryDb` import; add at module level:

```ts
/** Session-lived thumbnail cache — avoids refetching as grids/strips re-render. */
const thumbCache = new Map<string, Promise<Blob>>();

function fetchThumb(pageId: string): Promise<Blob> {
  let p = thumbCache.get(pageId);
  if (!p) {
    p = api.getThumbnail(pageId).catch((err) => {
      thumbCache.delete(pageId); // don't cache failures
      throw err;
    });
    thumbCache.set(pageId, p);
  }
  return p;
}
```

and simplify the effect body to:

```ts
    (async () => {
      try {
        const blob = await fetchThumb(pageId);
        if (revoked) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      } catch {
        // ignore — placeholder stays visible
      }
    })();
```

Update the doc comment at the top (it references libraryDb caching).

- [ ] **Step 2: useReaderImage — original view fetches from the server**

In `neko-web/src/hooks/useReaderImage.ts`: delete the `libraryDb` import and `originalBlob()` helper; replace both call sites:

```ts
      if (view === "original") {
        try {
          const blob = await api.getOriginalImage(page.pageId);
          show(blob, false);
        } catch { /* placeholder stays */ }
        return;
      }
      // translated
      if (page.renderDone) {
        try {
          const blob = await api.getArtifactBlob(page.pageId, "render");
          show(blob, false);
          return;
        } catch {
          // fall through to original
        }
      }
      try {
        const orig = await api.getOriginalImage(page.pageId);
        show(orig, true);
      } catch { /* placeholder stays */ }
```

Update `src/hooks/__tests__/useReaderImage.test.ts`: replace its IndexedDB seeding with a mock of `api.getOriginalImage` (the file already mocks `api` for `getArtifactBlob`; add the new method to that mock and assert the original view uses it).

- [ ] **Step 3: Canvas — original image from the server**

In `neko-web/src/components/workspace/Canvas.tsx`, replace the IndexedDB image effect body (the one using `db.getAll("pages")` / `match.originalBlob`) with:

```ts
    let cancelled = false;
    (async () => {
      try {
        const blob = await api.getOriginalImage(pageId);
        if (cancelled) return;
        url = URL.createObjectURL(blob);
        const img = new window.Image();
        img.src = url;
        img.onload = () => { if (!cancelled) setImage(img); };
      } catch { /* leave canvas empty; workspace shows its own loading state */ }
    })();
```

and delete the `libraryDb` import.

- [ ] **Step 4: useChapterExport — page list from the library tree**

In `neko-web/src/hooks/useChapterExport.ts`: delete the `libraryDb` imports and replace `loadPagesForChapter`:

```ts
import { libraryApi } from "../api/libraryClient";

interface ExportPage {
  serverPageId: string;
  sortOrder: number;
}

async function loadPagesForChapter(chapterId: string): Promise<ExportPage[]> {
  const tree = await libraryApi.getLibrary();
  const chapter = tree.chapters.find((c) => c.id === chapterId);
  if (!chapter) return [];
  return chapter.pages.map((e, i) => ({ serverPageId: e.pageId, sortOrder: i }));
}
```

(the rest of the hook only uses `.serverPageId` and `.sortOrder`, so the local `ExportPage` type slots in for `LibraryPage`).

Update `src/hooks/__tests__/useChapterExport.test.ts`: replace IndexedDB seeding with `vi.mock("../../api/libraryClient", ...)` returning a tree whose chapter has the pages the test expects.

- [ ] **Step 5: Run tests + type check**

Run: `npx vitest run src/hooks src/components && npx tsc -b`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add neko-web/src/components/shared/PageThumb.tsx neko-web/src/hooks/useReaderImage.ts neko-web/src/components/workspace/Canvas.tsx neko-web/src/hooks/useChapterExport.ts neko-web/src/hooks/__tests__
git commit -m "feat(web): all page imagery served from the server, no blob caching"
```

---

### Task 11: Client — migrate ReaderView, WorkspaceView, PageStrip; delete dead files

**Files:**
- Modify: `neko-web/src/views/ReaderView.tsx`
- Modify: `neko-web/src/views/WorkspaceView.tsx`
- Modify: `neko-web/src/components/workspace/PageStrip.tsx`
- Delete: `neko-web/src/util/deletePageCascade.ts`, `neko-web/src/util/__tests__/deletePageCascade.test.ts`
- Delete: `neko-web/src/util/thumbnails.ts`, `neko-web/src/util/__tests__/thumbnails.test.ts`
- Modify: `neko-web/src/db/libraryDb.ts`
- Modify: `neko-web/src/views/__tests__/ReaderView.test.tsx`, `ReaderRoute.test.tsx`

- [ ] **Step 1: ReaderView — chapter page list from the tree**

In `neko-web/src/views/ReaderView.tsx`, replace the "Load chapter page list" effect (and the `libraryDb` import) with tree-driven derivation:

```ts
import { useLibrary, chapterOfPage, pagesOf, EMPTY_TREE } from "../hooks/useLibrary";
```

```ts
  const { data: tree = EMPTY_TREE } = useLibrary();

  // ---- Load chapter page list (derive chapter from entry page) ----
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const chapter = chapterOfPage(tree, pageId);
      if (!chapter) return;
      setChapterTitle(chapter.title ? chapter.title : `Chapter ${chapter.number}`);
      const infos: ReaderPageInfo[] = await Promise.all(
        pagesOf(chapter).map(async (r) => {
          let renderDone = false;
          try {
            const d = await api.getPage(r.pageId);
            renderDone = (d.completedStages ?? []).includes("render");
          } catch {
            // page detail unavailable -> treat as not rendered
          }
          return { pageId: r.pageId, sortOrder: r.sortOrder, renderDone };
        }),
      );
      if (cancelled) return;
      setPages(infos);
      const idx = infos.findIndex((p) => p.pageId === pageId);
      setCurrent(idx >= 0 ? idx : 0);
      jumpRequested.current = true; // scroll to the entry page on open (continuous)
    })();
    return () => { cancelled = true; };
    // tree identity changes only when the library refetches
  }, [pageId, tree]);
```

- [ ] **Step 2: WorkspaceView — three IndexedDB call sites**

In `neko-web/src/views/WorkspaceView.tsx` add:

```ts
import { useLibrary, chapterOfPage, pagesOf, EMPTY_TREE } from "../hooks/useLibrary";
import { libraryApi } from "../api/libraryClient";
import { invalidateLibrary } from "../queryClient";
```

and remove the `libraryDb` + `deletePageCascade` imports.

1. The metadata effect (~line 154) becomes a derivation (delete the effect; place near the other state):

```ts
  const { data: tree = EMPTY_TREE } = useLibrary();
  const wsChapter = pageId ? chapterOfPage(tree, pageId) : undefined;
  const chapterId = wsChapter?.id ?? null;
  const pageSortOrder = wsChapter
    ? wsChapter.pages.findIndex((p) => p.pageId === pageId)
    : null;
```

Delete the old `useState` for `chapterId` / `pageSortOrder` (read the surrounding code: if other code calls their setters, keep the names identical so usages compile — these two are only set by the deleted effect).

2. `runChapter` (~line 252): replace the IndexedDB page query with:

```ts
    if (!chapterId || runningStage) return;
    const chapter = chapterOfPage(tree, pageId!);
    const pages = chapter ? pagesOf(chapter) : [];
    if (pages.length === 0) return;
```

and subsequent iteration uses `p.pageId` instead of `p.serverPageId` (adjust the loop body accordingly — it calls `api.runAll`/stage calls per page).

3. The delete handler (~line 297): replace the IndexedDB row lookup + `deletePageCascade` with:

```ts
    if (!pendingDelete || !chapterId) return;
    const targetPageId = pendingDelete.pageId;
    const before = wsChapter ? pagesOf(wsChapter) : [];
    try {
      await libraryApi.removeChapterPage(chapterId, targetPageId);
    } catch (err) {
      toast(`Delete failed: ${(err as Error).message}`, "error");
      setPendingDelete(null);
      return;
    }
    invalidateLibrary();
```

then keep the existing "navigate to the next page / back to chapter" logic but compute the neighbor from `before` (the pre-delete ordered list of `{pageId, sortOrder}`) instead of `chapterRowsBefore` rows: same indices, field `pageId` instead of `serverPageId`.

**Read the existing handler carefully before editing** — preserve its navigation behavior exactly (next page if any, else previous, else `/chapter/{chapterId}`).

- [ ] **Step 3: PageStrip — pages from the tree**

In `neko-web/src/components/workspace/PageStrip.tsx`, replace the IndexedDB effect:

```ts
import { useLibrary, chapterById, pagesOf, EMPTY_TREE } from "../../hooks/useLibrary";
```

```ts
  const { data: tree = EMPTY_TREE } = useLibrary();
  const chapter = chapterId ? chapterById(tree, chapterId) : undefined;
  const pageKey = chapter ? chapter.pages.map((p) => p.pageId).join(",") : "";

  useEffect(() => {
    if (!chapter) return;
    let cancelled = false;
    (async () => {
      const detailed = await Promise.all(
        pagesOf(chapter).map(async (p) => {
          try {
            const d = await api.getPage(p.pageId);
            return { pageId: p.pageId, sortOrder: p.sortOrder, completedStages: d.completedStages as PipelineStage[] };
          } catch {
            return { pageId: p.pageId, sortOrder: p.sortOrder, completedStages: [] as PipelineStage[] };
          }
        }),
      );
      if (!cancelled) setPages(detailed);
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pageKey]);
```

(keep the component's existing local `pages` state type — it already uses `{pageId, sortOrder, completedStages}`).

- [ ] **Step 4: Delete dead modules and slim libraryDb**

```bash
git rm neko-web/src/util/deletePageCascade.ts neko-web/src/util/__tests__/deletePageCascade.test.ts neko-web/src/util/thumbnails.ts neko-web/src/util/__tests__/thumbnails.test.ts
```

In `neko-web/src/db/libraryDb.ts`: delete the `exportLibrary` and `importLibrary` functions (unused — migration builds its own payload), and add to the header doc comment:

```ts
/**
 * NOTE: the `series` / `chapters` / `pages` stores are LEGACY. The library
 * now lives server-side (/api/library); these stores are kept read-only as
 * the one-time migration source (see migrateLibrary.ts) and a backup.
 * Active IndexedDB stores: `glossary`, `pageFlags`.
 */
```

- [ ] **Step 5: Update reader view tests**

`src/views/__tests__/ReaderView.test.tsx` and `ReaderRoute.test.tsx` seed IndexedDB today. Replace that setup with a mock of the library query: `vi.mock("../../api/libraryClient", ...)` (or mock `../../hooks/useLibrary` directly) returning a tree whose chapter contains the test's pages in order. Keep all behavioral assertions (entry-page scroll, paging, render fallback) unchanged.

- [ ] **Step 6: Full client test run + type check**

Run: `npx vitest run && npx tsc -b && npx eslint .`
Expected: all PASS — at this point **no production module imports `libraryDb` except `api/client.ts` (glossary/pageFlags) and `db/migrateLibrary.ts`**. Verify:

```bash
grep -rn "libraryDb" src --include="*.ts" --include="*.tsx" | grep -v __tests__ | grep -v "db/" | grep -v "api/client"
```

Expected: no output.

- [ ] **Step 7: Commit**

```bash
git add -A neko-web/src
git commit -m "feat(web): reader/workspace read the server library; drop IndexedDB metadata path"
```

---

### Task 12: Mobile — useMediaQuery + responsive Library screens

**Files:**
- Create: `neko-web/src/hooks/useMediaQuery.ts`
- Test: `neko-web/src/hooks/__tests__/useMediaQuery.test.ts`
- Modify: `neko-web/src/components/shared/DeskHeader.tsx`
- Modify: `neko-web/src/views/LibraryView.tsx`
- Modify: `neko-web/src/components/library/SeriesShelf.tsx`
- Modify: `neko-web/src/components/library/ChapterCover.tsx`
- Modify: `neko-web/src/components/library/LibraryDialogs.tsx`

- [ ] **Step 1: TDD the hook**

Create `neko-web/src/hooks/__tests__/useMediaQuery.test.ts`:

```ts
import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, act } from "@testing-library/react";
import { useMediaQuery } from "../useMediaQuery";

type Listener = (e: { matches: boolean }) => void;

function installMatchMedia(initial: boolean) {
  const listeners: Listener[] = [];
  const mql = {
    matches: initial,
    addEventListener: (_: string, fn: Listener) => listeners.push(fn),
    removeEventListener: (_: string, fn: Listener) => {
      const i = listeners.indexOf(fn);
      if (i >= 0) listeners.splice(i, 1);
    },
  };
  vi.stubGlobal("matchMedia", vi.fn().mockReturnValue(mql));
  return {
    fire(matches: boolean) {
      mql.matches = matches;
      listeners.forEach((fn) => fn({ matches }));
    },
  };
}

beforeEach(() => vi.unstubAllGlobals());

describe("useMediaQuery", () => {
  it("returns the initial match", () => {
    installMatchMedia(true);
    const { result } = renderHook(() => useMediaQuery("(max-width: 767px)"));
    expect(result.current).toBe(true);
  });

  it("updates when the media query flips", () => {
    const media = installMatchMedia(false);
    const { result } = renderHook(() => useMediaQuery("(max-width: 767px)"));
    expect(result.current).toBe(false);
    act(() => media.fire(true));
    expect(result.current).toBe(true);
  });
});
```

Run: `npx vitest run src/hooks/__tests__/useMediaQuery.test.ts` — FAIL (module not found).

- [ ] **Step 2: Implement the hook**

Create `neko-web/src/hooks/useMediaQuery.ts`:

```ts
import { useEffect, useState } from "react";

export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches);

  useEffect(() => {
    const mql = window.matchMedia(query);
    const onChange = (e: MediaQueryListEvent | { matches: boolean }) => setMatches(e.matches);
    mql.addEventListener("change", onChange);
    setMatches(mql.matches);
    return () => mql.removeEventListener("change", onChange);
  }, [query]);

  return matches;
}

/** Below Tailwind's `md` breakpoint — phones and small tablets. */
export function useIsMobile(): boolean {
  return useMediaQuery("(max-width: 767px)");
}

/** Primary input is touch (no hover) — used by the Reader for gesture chrome. */
export function useIsTouch(): boolean {
  return useMediaQuery("(pointer: coarse)");
}
```

Run: `npx vitest run src/hooks/__tests__/useMediaQuery.test.ts` — PASS.

- [ ] **Step 3: DeskHeader responsive classes**

In `neko-web/src/components/shared/DeskHeader.tsx`:

- header: `px-10 pt-[22px] pb-4` → `px-4 pt-3 pb-3 md:px-10 md:pt-[22px] md:pb-4`
- wordmark link: `text-[28px]` → `text-[22px] md:text-[28px]`
- left group: `gap-[22px]` → `gap-3 md:gap-[22px]`
- section span: add `hidden sm:inline` (crumbs still show context on phones)

- [ ] **Step 4: LibraryView responsive classes**

In `neko-web/src/views/LibraryView.tsx`:

- search input: add `hidden md:block` to its className (it's a non-functional stub today; don't build mobile search)
- `<main>`: `px-10 pt-8 pb-15` → `px-4 pt-5 pb-10 md:px-10 md:pt-8 md:pb-15`
- `<h1>`: `text-[32px]` → `text-[24px] md:text-[32px]`
- shelf stack: `gap-9 mt-7` → `gap-7 mt-5 md:gap-9 md:mt-7`

- [ ] **Step 5: SeriesShelf horizontal scroll on mobile**

In `neko-web/src/components/library/SeriesShelf.tsx`, change the covers row:

```tsx
      <div className="flex items-start gap-4 md:gap-5 overflow-x-auto md:overflow-x-visible md:flex-wrap pb-2 md:pb-0 snap-x">
```

In `neko-web/src/components/library/ChapterCover.tsx`, add `shrink-0 snap-start` to the `Link` className. In SeriesShelf's "+ new chapter" tile button, add `shrink-0` to its className.

- [ ] **Step 6: Dialog sizing**

In `neko-web/src/components/library/LibraryDialogs.tsx` `DialogShell`, change `w-[420px]` → `w-[min(420px,calc(100vw-32px))]`.

- [ ] **Step 7: Verify and commit**

Run: `npx vitest run src/hooks src/components/library && npx tsc -b`
Expected: PASS.

```bash
git add neko-web/src/hooks/useMediaQuery.ts neko-web/src/hooks/__tests__/useMediaQuery.test.ts neko-web/src/components/shared/DeskHeader.tsx neko-web/src/views/LibraryView.tsx neko-web/src/components/library
git commit -m "feat(web): responsive library screens + useMediaQuery hook"
```

---

### Task 13: Mobile — ChapterView responsive + tiles open the Reader

**Files:**
- Modify: `neko-web/src/components/library/PageTile.tsx`
- Modify: `neko-web/src/views/ChapterView.tsx`

- [ ] **Step 1: PageTile gets a configurable link target**

In `neko-web/src/components/library/PageTile.tsx`:

1. Add to `Props`:

```ts
  /** Link target; defaults to the workspace. Mobile passes the reader route. */
  to?: string;
```

2. Destructure `to` in the component signature, and change the final return:

```tsx
  return (
    <Link to={to ?? `/workspace/${pageId}`} className={className}>
      {inner}
    </Link>
  );
```

- [ ] **Step 2: ChapterView responsive layout + mobile actions**

In `neko-web/src/views/ChapterView.tsx`:

1. Import and use the hook:

```ts
import { useIsMobile } from "../hooks/useMediaQuery";
```

```ts
  const isMobile = useIsMobile();
```

2. Toolbar/header block (the `div` with `px-10 pt-5 pb-4 ... flex items-end justify-between gap-6`):

```tsx
      <div className="px-4 md:px-10 pt-4 md:pt-5 pb-4 border-b border-ink-3/15 flex flex-col md:flex-row md:items-end md:justify-between gap-3 md:gap-6">
```

h1: `text-[28px]` → `text-[20px] md:text-[28px]`.

3. Actions row — wrap + mobile primary button:

```tsx
        <div className="flex flex-wrap items-center gap-2 md:gap-3">
          <InkButton variant="ghost" small onClick={() => fileInputRef.current?.click()}>
            {uploading ? "Uploading..." : "Upload pages"}
          </InkButton>
          <InkButton
            variant="ghost"
            small
            onClick={() => { setSelectMode((m) => !m); setSelected(new Set()); }}
          >
            {selectMode ? "Cancel select" : "Run pages"}
          </InkButton>
          <InkButton variant="ghost" small onClick={() => setExportOpen(true)}>
            Export
          </InkButton>
          {isMobile ? (
            <InkButton
              variant="primary"
              onClick={() => pages[0] && navigate(`/reader/${pages[0].pageId}`)}
            >
              Read
            </InkButton>
          ) : (
            <InkButton variant="primary" onClick={openFirstPage}>Open workspace</InkButton>
          )}
        </div>
```

4. Download banner + main + select bar paddings: `px-10` → `px-4 md:px-10` (three places).

5. Page grid — responsive columns (replace the inline `style`):

```tsx
        <div className="grid gap-3 md:gap-6 grid-cols-[repeat(auto-fill,minmax(110px,1fr))] md:grid-cols-[repeat(auto-fill,minmax(170px,1fr))]">
```

6. Tile target:

```tsx
            <PageTile
              key={p.pageId}
              pageId={p.pageId}
              pageNumber={p.sortOrder + 1}
              completedStages={p.completedStages}
              to={isMobile ? `/reader/${p.pageId}` : undefined}
              onDelete={selectMode ? undefined : (pageId, pageNumber) => setPendingDelete({ pageId, pageNumber })}
              selectable={selectMode}
              selected={selected.has(p.pageId)}
              onToggle={togglePage}
            />
```

7. The delete `x` affordance is hover-revealed (`opacity-0 group-hover:opacity-100`) — invisible on touch. In `PageTile.tsx`, change that button's classes to reveal it when the tile is the link target of a recent tap is impractical; instead make it always visible on touch devices via media-variant utilities: `opacity-0 group-hover:opacity-100` → `opacity-100 md:opacity-0 md:group-hover:opacity-100`.

- [ ] **Step 3: Verify and commit**

Run: `npx vitest run src/views src/components/library && npx tsc -b`
Expected: PASS.

```bash
git add neko-web/src/components/library/PageTile.tsx neko-web/src/views/ChapterView.tsx
git commit -m "feat(web): responsive chapter view; mobile tiles open the reader"
```

---

### Task 14: Mobile — touchGestures pure module (TDD)

**Files:**
- Create: `neko-web/src/util/touchGestures.ts`
- Test: `neko-web/src/util/__tests__/touchGestures.test.ts`

- [ ] **Step 1: Write the failing tests**

Create `neko-web/src/util/__tests__/touchGestures.test.ts`:

```ts
import { describe, it, expect } from "vitest";
import {
  tapZone, swipeDirection, touchDistance, pinchZoom,
  SWIPE_MIN_PX, TAP_MAX_PX, TAP_MAX_MS,
} from "../touchGestures";

describe("tapZone", () => {
  it("splits the width into thirds", () => {
    expect(tapZone(10, 300)).toBe("left");
    expect(tapZone(150, 300)).toBe("center");
    expect(tapZone(290, 300)).toBe("right");
  });
  it("boundaries belong to center", () => {
    expect(tapZone(100, 300)).toBe("center");
    expect(tapZone(200, 300)).toBe("center");
  });
  it("degenerate width is center", () => {
    expect(tapZone(0, 0)).toBe("center");
  });
});

describe("swipeDirection", () => {
  it("recognizes horizontal swipes past the threshold", () => {
    expect(swipeDirection(-(SWIPE_MIN_PX + 1), 0)).toBe("left");
    expect(swipeDirection(SWIPE_MIN_PX + 1, 0)).toBe("right");
  });
  it("rejects short moves", () => {
    expect(swipeDirection(SWIPE_MIN_PX - 1, 0)).toBeNull();
  });
  it("rejects diagonal/vertical moves", () => {
    expect(swipeDirection(60, 50)).toBeNull();
  });
});

describe("pinch", () => {
  it("touchDistance is euclidean", () => {
    expect(touchDistance({ clientX: 0, clientY: 0 }, { clientX: 3, clientY: 4 })).toBe(5);
  });
  it("pinchZoom scales the starting zoom by the distance ratio", () => {
    expect(pinchZoom(100, 100, 200)).toBe(200);
    expect(pinchZoom(150, 200, 100)).toBe(75);
  });
  it("pinchZoom guards a zero start distance", () => {
    expect(pinchZoom(100, 0, 50)).toBe(100);
  });
});

describe("constants", () => {
  it("tap thresholds exist for the view layer", () => {
    expect(TAP_MAX_PX).toBeGreaterThan(0);
    expect(TAP_MAX_MS).toBeGreaterThan(0);
  });
});
```

- [ ] **Step 2: Run to verify failure**

Run: `npx vitest run src/util/__tests__/touchGestures.test.ts`
Expected: FAIL — module not found

- [ ] **Step 3: Implement**

Create `neko-web/src/util/touchGestures.ts`:

```ts
/**
 * touchGestures — pure math for the Reader's touch controls.
 * Kept DOM-free so it unit-tests without synthetic TouchEvents.
 *
 * Direction conventions (LTR reading, decided in the design spec):
 *   tap right third  -> next page      tap left third -> previous page
 *   swipe left       -> next page      swipe right    -> previous page
 */

export type TapZone = "left" | "center" | "right";

/** A touch that moves further than this is not a tap. */
export const TAP_MAX_PX = 10;
/** A touch held longer than this is not a tap. */
export const TAP_MAX_MS = 350;
/** Minimum horizontal travel for a swipe. */
export const SWIPE_MIN_PX = 50;
/** Horizontal travel must exceed vertical by this factor. */
export const SWIPE_AXIS_RATIO = 2;

export function tapZone(x: number, width: number): TapZone {
  if (width <= 0) return "center";
  const t = x / width;
  if (t < 1 / 3) return "left";
  if (t > 2 / 3) return "right";
  return "center";
}

export function swipeDirection(dx: number, dy: number): "left" | "right" | null {
  if (Math.abs(dx) < SWIPE_MIN_PX) return null;
  if (Math.abs(dx) < SWIPE_AXIS_RATIO * Math.abs(dy)) return null;
  return dx < 0 ? "left" : "right";
}

export interface TouchPoint {
  clientX: number;
  clientY: number;
}

export function touchDistance(a: TouchPoint, b: TouchPoint): number {
  return Math.hypot(b.clientX - a.clientX, b.clientY - a.clientY);
}

/** New zoom % for a pinch: starting zoom scaled by the distance ratio. Caller clamps. */
export function pinchZoom(startZoomPct: number, startDist: number, dist: number): number {
  if (startDist <= 0) return startZoomPct;
  return startZoomPct * (dist / startDist);
}
```

- [ ] **Step 4: Run tests**

Run: `npx vitest run src/util/__tests__/touchGestures.test.ts`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/util/touchGestures.ts neko-web/src/util/__tests__/touchGestures.test.ts
git commit -m "feat(web): pure gesture math for the touch reader"
```

---

### Task 15: Mobile — Reader touch integration

**Files:**
- Modify: `neko-web/src/views/ReaderView.tsx`
- Modify: `neko-web/src/components/reader/ReaderOptions.tsx`
- Modify: `neko-web/src/components/reader/ReaderPagesBar.tsx`

- [ ] **Step 1: Touch state + chrome toggling in ReaderView**

In `neko-web/src/views/ReaderView.tsx`:

1. Imports:

```ts
import { useIsTouch } from "../hooks/useMediaQuery";
import {
  tapZone, swipeDirection, touchDistance, pinchZoom,
  TAP_MAX_PX, TAP_MAX_MS,
} from "../util/touchGestures";
```

2. Inside the component:

```ts
  const isTouch = useIsTouch();
  const [chromeOpen, setChromeOpen] = useState(false);
```

3. Gate the pointer-move chrome effect to non-touch (hover) devices:

```ts
  // ---- Pointer-driven chrome reveal (mouse only; touch uses tap toggle) ----
  useEffect(() => {
    if (isTouch) return;
    const onMove = (e: PointerEvent) => {
      setTopVisible(e.clientY <= TOP_ZONE);
      setBottomVisible(bottomPinned.current || e.clientY >= window.innerHeight - BOTTOM_ZONE);
    };
    window.addEventListener("pointermove", onMove);
    return () => window.removeEventListener("pointermove", onMove);
  }, [isTouch]);
```

4. Visibility derivations used in JSX:

```ts
  const headerVisible = isTouch ? chromeOpen : topVisible;
  const bottomBarVisible = isTouch ? chromeOpen : bottomVisible;
```

Use `headerVisible` for `<ReaderHeader visible={...}>` and `bottomBarVisible` for the bottom container's translate class.

- [ ] **Step 2: Touch handlers (tap, swipe, pinch)**

Add inside the component:

```ts
  // ---- Touch gestures (tap zones / swipe / pinch) ----
  const touchStart = useRef<{ x: number; y: number; t: number } | null>(null);
  const pinchStart = useRef<{ dist: number; zoom: number } | null>(null);
  const lastTouch = useRef<{ x: number; y: number } | null>(null);
  const surfaceRef = useRef<HTMLDivElement>(null);

  /** Swipe page-turns are suppressed once the page overflows (zoomed past fit). */
  const isOverflowing = () => {
    const el = surfaceRef.current;
    return !!el && (el.scrollWidth > el.clientWidth + 1 || pinchStart.current != null);
  };

  const onTouchStart = useCallback((e: React.TouchEvent) => {
    if (e.touches.length === 2) {
      pinchStart.current = {
        dist: touchDistance(e.touches[0], e.touches[1]),
        zoom: useReaderStore.getState().zoomPct,
      };
      touchStart.current = null;
      return;
    }
    const t = e.touches[0];
    touchStart.current = { x: t.clientX, y: t.clientY, t: performance.now() };
    lastTouch.current = { x: t.clientX, y: t.clientY };
  }, []);

  const onTouchMove = useCallback((e: React.TouchEvent) => {
    if (e.touches.length === 2 && pinchStart.current && scrollMode === "paged") {
      const dist = touchDistance(e.touches[0], e.touches[1]);
      setFitMode("actual");
      setZoomPct(pinchZoom(pinchStart.current.zoom, pinchStart.current.dist, dist));
      return;
    }
    const t = e.touches[0];
    if (t) lastTouch.current = { x: t.clientX, y: t.clientY };
  }, [scrollMode, setFitMode, setZoomPct]);

  const onTouchEnd = useCallback((e: React.TouchEvent) => {
    if (e.touches.length > 0) return; // still mid-gesture
    const wasPinch = pinchStart.current != null;
    pinchStart.current = null;
    const start = touchStart.current;
    touchStart.current = null;
    if (wasPinch || !start || !lastTouch.current) return;

    const dx = lastTouch.current.x - start.x;
    const dy = lastTouch.current.y - start.y;
    const dt = performance.now() - start.t;

    // Tap?
    if (Math.hypot(dx, dy) <= TAP_MAX_PX && dt <= TAP_MAX_MS) {
      const zone = tapZone(start.x, window.innerWidth);
      if (scrollMode === "paged" && zone === "left") go(-1);
      else if (scrollMode === "paged" && zone === "right") go(1);
      else setChromeOpen((o) => !o);
      return;
    }

    // Swipe? (paged mode, not zoomed past fit)
    if (scrollMode === "paged" && !isOverflowing()) {
      const dir = swipeDirection(dx, dy);
      if (dir === "left") go(1);       // LTR: swipe left = next
      else if (dir === "right") go(-1);
    }
  }, [scrollMode, go]);
```

Note: `useReaderStore.getState()` reads the latest zoom without re-rendering; `useReaderStore` is already imported in this file.

- [ ] **Step 3: Wire handlers into the JSX**

Attach to BOTH mode containers (touch handlers are inert on mouse devices). Continuous container:

```tsx
        <div
          ref={scrollRef}
          className="h-full overflow-y-auto py-8"
          style={{ touchAction: "pan-y" }}
          onTouchStart={isTouch ? onTouchStart : undefined}
          onTouchMove={isTouch ? onTouchMove : undefined}
          onTouchEnd={isTouch ? onTouchEnd : undefined}
        >
```

Paged container (also give it the surface ref for overflow detection):

```tsx
        <div
          ref={surfaceRef}
          className="h-full flex items-center justify-center overflow-auto"
          style={{ touchAction: "pan-x pan-y" }}
          onTouchStart={isTouch ? onTouchStart : undefined}
          onTouchMove={isTouch ? onTouchMove : undefined}
          onTouchEnd={isTouch ? onTouchEnd : undefined}
        >
```

`touchAction: pan-x pan-y` suppresses the browser's native pinch-zoom (so our pinch handler owns it) while keeping native one-finger panning of an overflowing zoomed page. React attaches touch listeners passively, so `preventDefault` is NOT available — CSS `touch-action` is the mechanism here; don't try to call `e.preventDefault()` in these handlers.

Bottom chrome: on touch, do not auto-hide on mouse-leave — change the wrapper's handlers:

```tsx
        onMouseEnter={() => {
          if (isTouch) return;
          bottomPinned.current = true;
          setBottomVisible(true);
        }}
        onMouseLeave={() => {
          if (isTouch) return;
          bottomPinned.current = false;
          setBottomVisible(false);
        }}
```

- [ ] **Step 4: Touch-sized controls**

In `neko-web/src/components/reader/ReaderOptions.tsx`, `Seg`'s button: `px-2.5 py-1` → `px-3 py-2 md:px-2.5 md:py-1` (≥40px tap targets on phones, unchanged on desktop).

In `neko-web/src/components/reader/ReaderPagesBar.tsx`, thumbnail button: `w-12` → `w-14 md:w-12`; jump input: `py-0.5` → `py-1.5 md:py-0.5`.

- [ ] **Step 5: Run reader tests + type check**

Run: `npx vitest run src/views src/components/reader && npx tsc -b`
Expected: PASS — existing reader tests run on jsdom with a mouse profile (`useIsTouch` → false), so prior behavior is unchanged. If any test stubs `window.matchMedia` is missing in jsdom, add to `src/test-setup.ts`:

```ts
if (typeof window !== "undefined" && !window.matchMedia) {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  (window as any).matchMedia = (query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  });
}
```

- [ ] **Step 6: Commit**

```bash
git add neko-web/src/views/ReaderView.tsx neko-web/src/components/reader neko-web/src/test-setup.ts
git commit -m "feat(web): touch reader — tap zones, swipe page turns, pinch zoom"
```

---

### Task 16: Full verification

**Files:** none (verification only)

- [ ] **Step 1: Server suite**

Run (from `neko-server/`): `../venv/Scripts/python.exe -m pytest tests -v`
Expected: all PASS

- [ ] **Step 2: Web suite + lint + build**

Run (from `neko-web/`):

```bash
npx vitest run
npx eslint .
npm run build
```

Expected: all PASS; `dist/` produced.

- [ ] **Step 3: Manual smoke test (desktop)**

1. Start the server from `neko-server/` (the usual `uvicorn neko.main:create_app --factory --host 0.0.0.0 --port 8080` or however the user runs it) and `npm run dev` in `neko-web/`.
2. Open the app — the existing IndexedDB library should auto-migrate (check `~/.neko/library.json` appears and the library renders).
3. Create a series → chapter → upload a page → run pipeline → delete the page. Confirm everything works and survives a server restart.

- [ ] **Step 4: Manual smoke test (mobile)**

1. With `npm run build` done, open `http://<lan-ip>:8080/` from a phone (or Chrome DevTools device emulation).
2. Library renders the same series; chapter strips scroll horizontally.
3. Open a chapter → "Read" → reader: center tap toggles chrome, edge taps / swipes turn pages, pinch zooms (paged mode), continuous mode scrolls.
4. Refresh on `/chapter/<id>` deep link — SPA fallback serves the app, not a 404.
5. Select pages → "Run N pages" works from the phone.

- [ ] **Step 5: Update memory / docs if anything surprising surfaced, then final commit if needed**

```bash
git status   # confirm clean
```

---

## Self-review notes (already applied)

- **Spec coverage:** server store+API (Tasks 1–4), client data layer + migration + SPA fallback (4–6), consumer migration (7–11), responsive UI (12–13), touch reader (14–15), testing (throughout + 16). `library_changed` SSE → Task 4 (server) + Task 6 (client). Cascade deletes server-side → Tasks 2–3. LTR direction → Tasks 14–15.
- **Type consistency:** `PageRef {pageId, sortOrder, galleryIndex}` (Task 6) is used by ChapterView (Task 9), ReaderView/WorkspaceView/PageStrip (Task 11). `libraryApi` method names are identical across Tasks 5, 7–11. `useIsMobile`/`useIsTouch` (Task 12) used in Tasks 13/15.
- **Known intentional deviations from pre-existing behavior:** page `sortOrder` is now derived from list position (server owns ordering); thumbnails/originals are never cached in IndexedDB; renumber-after-delete is implicit (list compaction).
