"""Tests for the model management API endpoints."""
from __future__ import annotations

import pytest
from httpx import AsyncClient, ASGITransport
from fastapi import FastAPI

from neko.api.config import config_router
from neko.runtime.event_bus import EventBus
from neko.runtime.model_registry import ModelRegistry
from neko.runtime.download_manager import DownloadManager

from tests.conftest import FakeResolver, FakeTransfer


@pytest.fixture
async def models_client(tmp_path):
    app = FastAPI()
    app.include_router(config_router)

    event_bus = EventBus()
    registry = ModelRegistry(cache_dir=tmp_path)
    registry.add(
        repo_id="ogkalu/comic-text-and-bubble-detector",
        filename="detector.onnx",
        stage="detect",
        builtin=True,
    )

    mgr = DownloadManager(
        cache_dir=tmp_path, event_bus=event_bus, registry=registry,
        resolver=FakeResolver(tmp_path),
        transfer=FakeTransfer().fetch,
    )
    await mgr.start()

    app.state.event_bus = event_bus
    app.state.model_registry = registry
    app.state.download_manager = mgr
    app.state.config = type("C", (), {
        "host": "0.0.0.0", "port": 8080, "active_providers": {},
    })()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    await mgr.shutdown()


class TestListModels:
    async def test_list_returns_builtin(self, models_client):
        resp = await models_client.get("/config/models")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["id"] == "ogkalu-comic-text-and-bubble-detector"
        assert data[0]["builtin"] is True
        assert data[0]["status"] == "not_downloaded"

    async def test_list_empty_when_no_models(self, tmp_path):
        app = FastAPI()
        app.include_router(config_router)
        app.state.model_registry = ModelRegistry(cache_dir=tmp_path)
        app.state.config = type("C", (), {
            "host": "0.0.0.0", "port": 8080, "active_providers": {},
        })()
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            resp = await c.get("/config/models")
            assert resp.status_code == 200
            assert resp.json() == []


class TestAddModel:
    async def test_add_custom_model(self, models_client):
        resp = await models_client.post("/config/models", json={
            "repo_id": "user/custom",
            "filename": "model.onnx",
            "stage": "detect",
        })
        assert resp.status_code == 201
        data = resp.json()
        assert data["id"] == "user-custom"
        assert data["builtin"] is False

    async def test_add_duplicate_returns_409(self, models_client):
        await models_client.post("/config/models", json={
            "repo_id": "user/dup",
            "filename": "m.onnx",
            "stage": "detect",
        })
        resp = await models_client.post("/config/models", json={
            "repo_id": "user/dup",
            "filename": "m.onnx",
            "stage": "detect",
        })
        assert resp.status_code == 409

    async def test_add_missing_fields_returns_422(self, models_client):
        resp = await models_client.post("/config/models", json={
            "repo_id": "user/x",
        })
        assert resp.status_code == 422


class TestDeleteModel:
    async def test_delete_custom(self, models_client):
        await models_client.post("/config/models", json={
            "repo_id": "user/del",
            "filename": "m.onnx",
            "stage": "detect",
        })
        resp = await models_client.delete("/config/models/user-del")
        assert resp.status_code == 204

    async def test_delete_builtin_returns_403(self, models_client):
        resp = await models_client.delete(
            "/config/models/ogkalu-comic-text-and-bubble-detector"
        )
        assert resp.status_code == 403

    async def test_delete_unknown_returns_404(self, models_client):
        resp = await models_client.delete("/config/models/nonexistent")
        assert resp.status_code == 404


class TestDownloadModel:
    async def test_download_unknown_returns_404(self, models_client):
        resp = await models_client.post("/config/models/nonexistent/download")
        assert resp.status_code == 404

    async def test_download_returns_queue_position(self, models_client):
        resp = await models_client.post(
            "/config/models/ogkalu-comic-text-and-bubble-detector/download"
        )
        assert resp.status_code == 202
        body = resp.json()
        assert body["status"] == "queued"
        assert body["position"] == 0


class TestCancelDownload:
    async def test_cancel_unknown_returns_404(self, models_client):
        resp = await models_client.post(
            "/config/models/nonexistent/download/cancel"
        )
        assert resp.status_code == 404

    async def test_cancel_when_not_downloading_returns_409(self, models_client):
        # The detector model is registered but never started downloading
        resp = await models_client.post(
            "/config/models/ogkalu-comic-text-and-bubble-detector/download/cancel"
        )
        assert resp.status_code == 409
        assert "not currently downloading" in resp.json()["detail"].lower()

    async def test_cancel_queued_returns_200(self, models_client):
        # Trigger download first
        await models_client.post(
            "/config/models/ogkalu-comic-text-and-bubble-detector/download"
        )
        resp = await models_client.post(
            "/config/models/ogkalu-comic-text-and-bubble-detector/download/cancel"
        )
        assert resp.status_code == 200


class TestDeleteModelCache:
    async def test_delete_cache_unknown_returns_404(self, models_client):
        resp = await models_client.delete("/config/models/nonexistent/cache")
        assert resp.status_code == 404

    async def test_delete_cache_when_nothing_cached_returns_not_cached(
        self, models_client
    ):
        resp = await models_client.delete(
            "/config/models/ogkalu-comic-text-and-bubble-detector/cache"
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "not_cached"
