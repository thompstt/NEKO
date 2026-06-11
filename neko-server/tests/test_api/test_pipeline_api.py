"""Tests for the pipeline API router (detect, ocr, translate, inpaint, render, run-all)."""
from __future__ import annotations

import pytest
from httpx import AsyncClient, ASGITransport
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from neko.api.pages import pages_router
from neko.api.pipeline import pipeline_router
from neko.core.enums import PipelineStage
from neko.runtime.event_bus import EventBus
from neko.runtime.registry import ProviderRegistry
from neko.pipeline.session import SessionManager
from neko.pipeline.scheduler import PipelineScheduler


async def _build_pipeline_app(mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer, sessions_dir) -> FastAPI:
    """Build a test app with all mock providers registered and active."""
    event_bus = EventBus()
    registry = ProviderRegistry(event_bus)
    sessions = SessionManager(sessions_dir)

    registry.register(mock_detector)
    registry.register(mock_ocr)
    registry.register(mock_translator)
    registry.register(mock_inpainter)
    registry.register(mock_renderer)
    await registry.set_active(PipelineStage.DETECT, "mock-detector")
    await registry.set_active(PipelineStage.OCR, "mock-ocr")
    await registry.set_active(PipelineStage.TRANSLATE, "mock-translator")
    await registry.set_active(PipelineStage.INPAINT, "mock-inpainter")
    await registry.set_active(PipelineStage.RENDER, "mock-renderer")

    scheduler = PipelineScheduler(registry, sessions)

    # Pre-load all mock providers so registry.get() returns them (not 202)
    mock_detector._loaded = True
    mock_ocr._loaded = True
    mock_translator._loaded = True
    mock_inpainter._loaded = True
    mock_renderer._loaded = True

    app = FastAPI()
    app.include_router(pages_router)
    app.include_router(pipeline_router)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

    app.state.event_bus = event_bus
    app.state.registry = registry
    app.state.sessions = sessions
    app.state.scheduler = scheduler
    app.state.config = type("C", (), {
        "host": "0.0.0.0",
        "port": 8080,
        "active_providers": {
            PipelineStage.DETECT: "mock-detector",
            PipelineStage.OCR: "mock-ocr",
            PipelineStage.TRANSLATE: "mock-translator",
            PipelineStage.INPAINT: "mock-inpainter",
            PipelineStage.RENDER: "mock-renderer",
        },
    })()

    return app


@pytest.fixture
async def pipeline_client(tmp_path, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer):
    app = await _build_pipeline_app(mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer, sessions_dir=tmp_path)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _upload(client, sample_image_bytes):
    resp = await client.post(
        "/pages",
        files={"file": ("page.png", sample_image_bytes, "image/png")},
    )
    assert resp.status_code == 201
    return resp.json()["page_id"]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


async def test_detect_succeeds_returns_regions(pipeline_client, sample_image_bytes):
    page_id = await _upload(pipeline_client, sample_image_bytes)
    resp = await pipeline_client.post(f"/pages/{page_id}/detect")
    assert resp.status_code == 200
    data = resp.json()
    assert "regions" in data
    assert len(data["regions"]) == 1


async def test_detect_missing_page_returns_404(pipeline_client):
    resp = await pipeline_client.post("/pages/does-not-exist/detect")
    assert resp.status_code == 404


async def test_ocr_without_detect_returns_409(pipeline_client, sample_image_bytes):
    page_id = await _upload(pipeline_client, sample_image_bytes)
    resp = await pipeline_client.post(f"/pages/{page_id}/ocr")
    assert resp.status_code == 409


async def test_ocr_after_detect_succeeds(pipeline_client, sample_image_bytes):
    page_id = await _upload(pipeline_client, sample_image_bytes)
    await pipeline_client.post(f"/pages/{page_id}/detect")
    resp = await pipeline_client.post(f"/pages/{page_id}/ocr")
    assert resp.status_code == 200
    data = resp.json()
    assert "texts" in data
    assert len(data["texts"]) > 0


async def test_run_all_completes_all_stages(pipeline_client, sample_image_bytes):
    page_id = await _upload(pipeline_client, sample_image_bytes)
    resp = await pipeline_client.post(f"/pages/{page_id}/run-all")
    assert resp.status_code == 200
    data = resp.json()
    assert "completed_stages" in data
    stages = set(data["completed_stages"])
    assert "detect" in stages
    assert "ocr" in stages
    assert "translate" in stages
    assert "inpaint" in stages
    assert "render" in stages


@pytest.mark.asyncio
async def test_run_batch_completes(pipeline_client, sample_image_bytes):
    p1 = await _upload(pipeline_client, sample_image_bytes)
    p2 = await _upload(pipeline_client, sample_image_bytes)

    resp = await pipeline_client.post("/pages/run-batch", json={"page_ids": [p1, p2]})
    assert resp.status_code == 200
    body = resp.json()
    assert p1 in body["results"]
    assert p2 in body["results"]
    assert "detect" in body["results"][p1]["completed_stages"]


@pytest.mark.asyncio
async def test_run_batch_invalid_page(pipeline_client, sample_image_bytes):
    good = await _upload(pipeline_client, sample_image_bytes)

    resp = await pipeline_client.post("/pages/run-batch", json={"page_ids": ["bad-id", good]})
    assert resp.status_code == 200
    body = resp.json()
    assert "error" in body["results"]["bad-id"]
    assert "detect" in body["results"][good]["completed_stages"]
