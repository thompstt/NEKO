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

    async def test_mutations_round_trip(self, store, tmp_path):
        """update_series, update_chapter, remove_page, set_pages all survive reload."""
        s, c = await _seed(store)
        # Mutate series name
        await store.update_series(s.id, {"name": "Yotsuba&!"})
        # Mutate chapter title
        await store.update_chapter(c.id, {"title": "First Steps"})
        # Remove page 'b'
        await store.remove_page(c.id, "b")
        # Replace pages entirely
        await store.set_pages(c.id, [ChapterPageRecord(page_id="z"), ChapterPageRecord(page_id="a")])

        reloaded = LibraryStore(tmp_path / "library.json")
        tree = reloaded.snapshot()
        assert tree.series[0].name == "Yotsuba&!"
        assert tree.chapters[0].title == "First Steps"
        assert [p.page_id for p in tree.chapters[0].pages] == ["z", "a"]

    async def test_unicode_series_name_round_trip(self, tmp_path):
        """Unicode series names (e.g. Japanese) must survive a UTF-8 persist/reload cycle."""
        path = tmp_path / "library.json"
        store = LibraryStore(path)
        await store.create_series(name="よつば&!")
        reloaded = LibraryStore(path)
        tree = reloaded.snapshot()
        assert tree.series[0].name == "よつば&!"


class TestImport:
    async def test_import_upserts_by_id(self, store):
        s, c = await _seed(store)
        incoming = LibraryTree(**json.loads(store.snapshot().model_dump_json()))
        incoming.series[0].name = "Renamed"
        await store.import_tree(incoming)
        tree = store.snapshot()
        assert len(tree.series) == 1
        assert tree.series[0].name == "Renamed"
