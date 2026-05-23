"""End-to-end integration tests using mock providers through the full API stack."""
from __future__ import annotations

import pytest
import tomli_w
from httpx import AsyncClient, ASGITransport
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from neko.main import create_app

from neko.api.pages import pages_router
from neko.api.pipeline import pipeline_router
from neko.api.config import config_router
from neko.api.events import events_router
from neko.core.enums import PipelineStage
from neko.runtime.event_bus import EventBus
from neko.runtime.registry import ProviderRegistry
from neko.pipeline.session import SessionManager
from neko.pipeline.scheduler import PipelineScheduler


async def _build_full_app(
    mock_detector,
    mock_ocr,
    mock_translator,
    mock_inpainter,
    mock_renderer,
    sessions_dir,
) -> FastAPI:
    """Assemble the full app with all mock providers pre-loaded."""
    event_bus = EventBus()
    registry = ProviderRegistry(event_bus)
    sessions = SessionManager(sessions_dir)

    # Register and activate all mock providers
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

    # Pre-load so registry.get() returns them immediately
    mock_detector._loaded = True
    mock_ocr._loaded = True
    mock_translator._loaded = True
    mock_inpainter._loaded = True
    mock_renderer._loaded = True

    scheduler = PipelineScheduler(registry, sessions)

    app = FastAPI(title="NEKO Integration Test")
    app.include_router(pages_router)
    app.include_router(pipeline_router)
    app.include_router(config_router)
    app.include_router(events_router)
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
async def integration_client(
    tmp_path,
    mock_detector,
    mock_ocr,
    mock_translator,
    mock_inpainter,
    mock_renderer,
    sample_image_bytes,
):
    app = await _build_full_app(mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer, sessions_dir=tmp_path)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _upload(client, sample_image_bytes) -> str:
    resp = await client.post(
        "/pages",
        files={"file": ("page.png", sample_image_bytes, "image/png")},
    )
    assert resp.status_code == 201
    return resp.json()["page_id"]


# ---------------------------------------------------------------------------
# Test 1: Step-by-step pipeline (upload → detect → ocr → translate → inpaint → render)
# ---------------------------------------------------------------------------


async def test_full_pipeline_step_by_step(integration_client, sample_image_bytes):
    page_id = await _upload(integration_client, sample_image_bytes)

    # Detect
    resp = await integration_client.post(f"/pages/{page_id}/detect")
    assert resp.status_code == 200
    regions = resp.json()["regions"]
    assert len(regions) == 1

    # OCR
    resp = await integration_client.post(f"/pages/{page_id}/ocr")
    assert resp.status_code == 200
    texts = resp.json()["texts"]
    assert len(texts) == 1
    assert texts[0]["text"] == "こんにちは"

    # Translate
    resp = await integration_client.post(f"/pages/{page_id}/translate")
    assert resp.status_code == 200
    translations = resp.json()["translations"]
    assert len(translations) == 1
    assert translations[0]["translated_text"] == "Hello"

    # Inpaint
    resp = await integration_client.post(f"/pages/{page_id}/inpaint")
    assert resp.status_code == 200
    assert "artifact_url" in resp.json()

    # Render
    resp = await integration_client.post(f"/pages/{page_id}/render")
    assert resp.status_code == 200
    assert "artifact_url" in resp.json()

    # Verify all stages in page metadata
    resp = await integration_client.get(f"/pages/{page_id}")
    assert resp.status_code == 200
    completed = set(resp.json()["completed_stages"])
    assert completed == {"detect", "ocr", "translate", "inpaint", "render"}


# ---------------------------------------------------------------------------
# Test 2: run-all completes all 5 stages
# ---------------------------------------------------------------------------


async def test_run_all_completes_all_stages(integration_client, sample_image_bytes):
    page_id = await _upload(integration_client, sample_image_bytes)

    resp = await integration_client.post(f"/pages/{page_id}/run-all")
    assert resp.status_code == 200
    stages = set(resp.json()["completed_stages"])
    assert stages == {"detect", "ocr", "translate", "inpaint", "render"}


# ---------------------------------------------------------------------------
# Test 3: Dependency enforcement — OCR without detect returns 409
# ---------------------------------------------------------------------------


async def test_dependency_enforcement_ocr_without_detect(integration_client, sample_image_bytes):
    page_id = await _upload(integration_client, sample_image_bytes)

    resp = await integration_client.post(f"/pages/{page_id}/ocr")
    assert resp.status_code == 409
    assert "detect" in resp.json()["detail"].lower()


# ---------------------------------------------------------------------------
# Test 4: Translate without OCR returns 409
# ---------------------------------------------------------------------------


async def test_dependency_enforcement_translate_without_ocr(integration_client, sample_image_bytes):
    page_id = await _upload(integration_client, sample_image_bytes)

    # Run detect only
    await integration_client.post(f"/pages/{page_id}/detect")

    # Translate should still fail (needs OCR)
    resp = await integration_client.post(f"/pages/{page_id}/translate")
    assert resp.status_code == 409


# ---------------------------------------------------------------------------
# Test 5: Page lifecycle (upload, list, delete, verify gone)
# ---------------------------------------------------------------------------


async def test_page_lifecycle(integration_client, sample_image_bytes):
    # Upload
    page_id = await _upload(integration_client, sample_image_bytes)

    # List — should have 1 item
    resp = await integration_client.get("/pages")
    assert resp.status_code == 200
    pages = resp.json()
    assert len(pages) == 1
    assert pages[0]["id"] == page_id

    # Delete
    resp = await integration_client.delete(f"/pages/{page_id}")
    assert resp.status_code == 204

    # Verify gone
    resp = await integration_client.get(f"/pages/{page_id}")
    assert resp.status_code == 404

    # List — should be empty again
    resp = await integration_client.get("/pages")
    assert resp.status_code == 200
    assert resp.json() == []


# ---------------------------------------------------------------------------
# Test 6: Health check
# ---------------------------------------------------------------------------


async def test_health_check(integration_client):
    resp = await integration_client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


# ---------------------------------------------------------------------------
# Test 7: Uploaded page survives app restart (hydrate wired into lifespan)
# ---------------------------------------------------------------------------


def test_uploaded_page_survives_app_restart(tmp_path):
    """An uploaded page is visible after the app is rebuilt with the same sessions_dir."""
    config_path = tmp_path / "neko.toml"
    with open(config_path, "wb") as f:
        tomli_w.dump({"sessions_dir": str(tmp_path)}, f)

    app1 = create_app(config_path=config_path)
    with TestClient(app1) as client:
        resp = client.post("/pages", files={"file": ("p.png", b"\x89PNG_x", "image/png")})
        assert resp.status_code == 201
        page_id = resp.json()["page_id"]

    # Second app over the same sessions_dir
    app2 = create_app(config_path=config_path)
    with TestClient(app2) as client:
        resp = client.get(f"/pages/{page_id}")
        assert resp.status_code == 200
        assert resp.json()["page_id"] == page_id


# ---------------------------------------------------------------------------
# Test 8: Real provider integration — AOT + DeepL + NekoRenderer with mocked
# internals. Verifies the new wiring (constructor signatures, scheduler dispatch,
# artifact persistence) end-to-end.
# ---------------------------------------------------------------------------

from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from neko.providers.inpainting.aot import AOTProvider
from neko.providers.translation.deepl import DeepLTranslator
from neko.providers.rendering.neko_renderer import NekoRenderer
from tests.conftest import MockDetector, MockOCR


async def _build_real_provider_app(tmp_path, sample_image_bytes):
    event_bus = EventBus()
    registry = ProviderRegistry(event_bus)
    sessions = SessionManager(tmp_path)

    # Real DETECT + OCR mocks (canned outputs).
    detector = MockDetector()
    ocr = MockOCR()

    # Real DeepL — internals (httpx POST) mocked at call time.
    deepl = DeepLTranslator(api_key="abc:fx")

    # Real AOT — inpaint() itself is patched in the test to skip size guard.
    aot = AOTProvider(downloads=None)
    aot._model = MagicMock()  # satisfies is_loaded (checks _model is not None)

    # Real NekoRenderer — actually draws (fast on the 1x1 sample).
    renderer = NekoRenderer(font_path=None)

    for p, stage_name in (
        (detector, "mock-detector"),
        (ocr, "mock-ocr"),
        (deepl, "deepl"),
        (aot, "aot"),
        (renderer, "neko-renderer"),
    ):
        registry.register(p)
        await registry.set_active(p.stage, stage_name)

    detector._loaded = True
    ocr._loaded = True
    await deepl.load()
    # aot._model already set; is_loaded returns True, skip load() (downloads weights)
    await renderer.load()

    scheduler = PipelineScheduler(registry, sessions)

    app = FastAPI(title="NEKO Real-Provider Integration Test")
    app.include_router(pages_router)
    app.include_router(pipeline_router)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

    app.state.event_bus = event_bus
    app.state.registry = registry
    app.state.sessions = sessions
    app.state.scheduler = scheduler
    app.state.config = type("C", (), {"host": "0.0.0.0", "port": 8080})()
    return app


async def test_run_all_with_real_providers_completes(tmp_path, sample_image_bytes):
    """run-all reaches RENDER when wired with real AOT/DeepL/NekoRenderer (internals mocked)."""

    async def fake_post_with_retry(self, client, url, headers, payload):
        """Stand-in for DeepLTranslator._post_with_retry — avoids real HTTP."""
        sent = payload.get("text", [])
        resp = MagicMock(spec=httpx.Response)
        resp.status_code = 200
        resp.json = MagicMock(
            return_value={"translations": [{"text": f"EN:{t}"} for t in sent]}
        )
        return resp

    async def fake_inpaint(self, image: bytes, regions, mask_data=None, *, progress=None) -> bytes:
        # Bypass size guard — just return the image unchanged.
        return image

    app = await _build_real_provider_app(tmp_path, sample_image_bytes)
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Upload
        resp = await client.post(
            "/pages",
            files={"file": ("p.png", sample_image_bytes, "image/png")},
        )
        assert resp.status_code == 201
        page_id = resp.json()["page_id"]

        # Patch DeepL HTTP and AOT size guard, run-all triggers all 5 stages
        with patch.object(DeepLTranslator, "_post_with_retry", fake_post_with_retry), \
             patch.object(AOTProvider, "inpaint", fake_inpaint):
            resp = await client.post(f"/pages/{page_id}/run-all")

    assert resp.status_code == 200
    stages = set(resp.json()["completed_stages"])
    assert stages == {"detect", "ocr", "translate", "inpaint", "render"}

    # Render artifact is non-empty PNG bytes
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get(f"/pages/{page_id}/artifacts/render")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert len(resp.content) > 0
