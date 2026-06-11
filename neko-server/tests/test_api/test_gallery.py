"""Tests for the gallery API router."""
from __future__ import annotations

import httpx
import pytest

from neko.sources import hitomi


@pytest.fixture(autouse=True)
def _clear_caches():
    hitomi.reset_caches()
    yield
    hitomi.reset_caches()


GALLERY_JS = (
    "var galleryinfo = "
    '{"id":"1234567","title":"Test Title","japanese_title":"x",'
    '"language":"japanese",'
    '"files":[{"hash":"aaa111","name":"01.jpg","width":8,"height":12,"haswebp":1}]}'
)
GG_JS = "b: 'p/'\ncase 1:\nvar o = 0;"


def _install_mock_client(app, handler):
    """Attach a mock-transport AsyncClient factory to app.state."""
    def factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app.state.http_client_factory = factory


async def test_resolve_returns_metadata(gallery_client):
    client, app = gallery_client

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=GALLERY_JS)

    _install_mock_client(app, handler)
    resp = await client.get("/gallery/resolve", params={"url": "1234567"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["gallery_id"] == 1234567
    assert data["title"] == "Test Title"
    assert data["page_count"] == 1


async def test_resolve_bad_url_returns_400(gallery_client):
    client, app = gallery_client
    resp = await client.get("/gallery/resolve", params={"url": "not-a-gallery"})
    assert resp.status_code == 400


async def test_resolve_upstream_failure_returns_502(gallery_client):
    client, app = gallery_client

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    _install_mock_client(app, handler)
    resp = await client.get("/gallery/resolve", params={"url": "1234567"})
    assert resp.status_code == 502


async def test_create_page_downloads_and_creates_session(gallery_client):
    client, app = gallery_client

    async def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/gg.js"):
            return httpx.Response(200, text=GG_JS)
        if path.endswith("1234567.js"):
            return httpx.Response(200, text=GALLERY_JS)
        # image request
        return httpx.Response(200, content=b"\\x89PNGdata")

    _install_mock_client(app, handler)
    resp = await client.post("/gallery/pages", json={"gallery_id": 1234567, "index": 0})
    assert resp.status_code == 201
    data = resp.json()
    assert "page_id" in data
    assert "created_at" in data


async def test_create_page_bad_index_returns_404(gallery_client):
    client, app = gallery_client

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("1234567.js"):
            return httpx.Response(200, text=GALLERY_JS)
        return httpx.Response(200, text=GG_JS)

    _install_mock_client(app, handler)
    resp = await client.post("/gallery/pages", json={"gallery_id": 1234567, "index": 99})
    assert resp.status_code == 404
