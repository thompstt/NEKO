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
