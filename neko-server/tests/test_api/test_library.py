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
        # Chapter HTTP endpoints (POST /library/chapters, POST /library/chapters/{id}/pages)
        # arrive in the next task; seed through the store handle directly for now.
        ch = await library_client.library.create_chapter(series_id=s["id"], number=1)
        # a real page session, registered as a member of the chapter
        up = await library_client.post(
            "/pages", files={"file": ("p.png", sample_image_bytes, "image/png")}
        )
        page_id = up.json()["page_id"]
        await library_client.library.add_page(ch.id, page_id=page_id)

        res = await library_client.delete(f"/library/series/{s['id']}")
        assert res.status_code == 204
        # session is gone from the SessionManager too
        assert (await library_client.get(f"/pages/{page_id}")).status_code == 404
        assert (await library_client.get("/library")).json() == {"series": [], "chapters": []}

    async def test_delete_unknown_404(self, library_client):
        res = await library_client.delete("/library/series/nope")
        assert res.status_code == 404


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

    async def test_replace_unknown_chapter_404(self, library_client):
        res = await library_client.put("/library/chapters/nope/pages", json={"pages": []})
        assert res.status_code == 404

    async def test_explicit_index_beats_gallery_order(self, library_client):
        s = await _create_series(library_client)
        ch = (await library_client.post("/library/chapters", json={"series_id": s["id"], "number": 1})).json()
        await library_client.post(f"/library/chapters/{ch['id']}/pages", json={"page_id": "a"})
        await library_client.post(f"/library/chapters/{ch['id']}/pages", json={"page_id": "b"})
        res = await library_client.post(f"/library/chapters/{ch['id']}/pages", json={"page_id": "x", "index": 0})
        assert res.status_code == 200
        assert [p["page_id"] for p in res.json()["pages"]] == ["x", "a", "b"]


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
