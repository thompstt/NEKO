"""Tests for AuthMiddleware."""
from __future__ import annotations

import os
import pytest
from httpx import AsyncClient, ASGITransport
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from neko.api.pages import pages_router
from neko.runtime.event_bus import EventBus
from neko.runtime.registry import ProviderRegistry
from neko.pipeline.session import SessionManager
from neko.pipeline.scheduler import PipelineScheduler


def _build_auth_app(token: str | None, sessions_dir) -> FastAPI:
    """Build a test app with AuthMiddleware using the given token."""
    from neko.main import AuthMiddleware

    app = FastAPI()
    app.include_router(pages_router)
    app.add_middleware(AuthMiddleware, token=token)
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

    event_bus = EventBus()
    registry = ProviderRegistry(event_bus)
    sessions = SessionManager(sessions_dir)
    scheduler = PipelineScheduler(registry, sessions)
    app.state.event_bus = event_bus
    app.state.registry = registry
    app.state.sessions = sessions
    app.state.scheduler = scheduler
    app.state.config = type("C", (), {"host": "0.0.0.0", "port": 8080, "active_providers": {}})()
    return app


@pytest.fixture
async def no_auth_client(tmp_path):
    """Client with no auth token set."""
    app = _build_auth_app(token=None, sessions_dir=tmp_path)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
async def auth_required_client(tmp_path):
    """Client with auth token 'secret123' required."""
    app = _build_auth_app(token="secret123", sessions_dir=tmp_path)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


async def test_no_auth_token_allows_all_requests(no_auth_client):
    """When no token is set, all requests succeed."""
    resp = await no_auth_client.get("/pages")
    assert resp.status_code == 200


async def test_auth_required_without_header_returns_401(auth_required_client):
    """When token is set, requests without Authorization header get 401."""
    resp = await auth_required_client.get("/pages")
    assert resp.status_code == 401


async def test_auth_succeeds_with_correct_bearer_token(auth_required_client):
    """Correct Bearer token allows the request through."""
    resp = await auth_required_client.get(
        "/pages",
        headers={"Authorization": "Bearer secret123"},
    )
    assert resp.status_code == 200


async def test_auth_fails_with_wrong_token(auth_required_client):
    """Wrong token gets 401."""
    resp = await auth_required_client.get(
        "/pages",
        headers={"Authorization": "Bearer wrongtoken"},
    )
    assert resp.status_code == 401
