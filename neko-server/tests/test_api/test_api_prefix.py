"""Verify all API routes are accessible under the /api prefix."""
import pytest
from httpx import AsyncClient, ASGITransport
from neko.main import create_app


@pytest.fixture
async def client(tmp_path):
    app = create_app(config_path=None)
    # Inject minimal state so routes don't crash
    from neko.runtime.event_bus import EventBus
    from neko.pipeline.session import SessionManager

    app.state.config = type("C", (), {
        "active_providers": {}, "host": "0.0.0.0", "port": 8080,
    })()
    app.state.event_bus = EventBus()
    app.state.sessions = SessionManager(tmp_path / "sessions")
    app.state.registry = type("R", (), {
        "list_providers": lambda self: [],
        "get_active_name": lambda self, s: None,
    })()
    from neko.runtime.model_registry import ModelRegistry
    app.state.model_registry = ModelRegistry(cache_dir=tmp_path / "models")
    from neko.pipeline.scheduler import PipelineScheduler
    app.state.scheduler = PipelineScheduler(
        app.state.registry, app.state.sessions
    )

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
async def test_health_at_api_prefix(client):
    resp = await client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_pages_list_at_api_prefix(client):
    resp = await client.get("/api/pages")
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_legacy_health_still_works(client):
    resp = await client.get("/health")
    assert resp.status_code == 200
