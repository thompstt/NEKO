"""Shared fixtures for API tests — builds a bare FastAPI app with state injected."""
from __future__ import annotations

import os
import pytest
from contextlib import asynccontextmanager
from httpx import AsyncClient, ASGITransport
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from neko.api.pages import pages_router
from neko.api.pipeline import pipeline_router
from neko.api.config import config_router
from neko.api.events import events_router
from neko.api.library import library_router
from neko.runtime.library_store import LibraryStore
from neko.core.enums import PipelineStage
from neko.runtime.event_bus import EventBus
from neko.runtime.registry import ProviderRegistry
from neko.pipeline.session import SessionManager
from neko.pipeline.scheduler import PipelineScheduler


def _build_test_app(sessions, scheduler, registry, event_bus, config=None, library=None) -> FastAPI:
    """Build a FastAPI app with state pre-populated, no real lifespan."""
    app = FastAPI()
    app.include_router(pages_router)
    app.include_router(pipeline_router)
    app.include_router(config_router)
    app.include_router(events_router)
    app.include_router(library_router)

    # Wire middlewares (same as create_app, but no auth by default)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.sessions = sessions
    app.state.scheduler = scheduler
    app.state.registry = registry
    app.state.event_bus = event_bus
    app.state.library = library
    app.state.config = config or type("C", (), {
        "host": "0.0.0.0",
        "port": 8080,
        "active_providers": {},
        "ocr_region_types": ["caption"],
        "translate_region_types": ["caption"],
        "inpaint_region_types": ["caption"],
        "ctd_tiled": True,
        "ctd_tile_overlap": 0,
        "mask_cleanup_dilation_px": 32,
        "mask_cleanup_region_types": ["bubble", "caption", "sfx"],
    })()
    return app


@pytest.fixture
async def pages_client(tmp_path, sample_image_bytes):
    """Async HTTP client wired to a fresh in-memory session store."""
    event_bus = EventBus()
    registry = ProviderRegistry(event_bus)
    sessions = SessionManager(tmp_path)
    scheduler = PipelineScheduler(registry, sessions, event_bus=event_bus)

    app = _build_test_app(sessions, scheduler, registry, event_bus)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture
def pages_client_and_dir(pages_client, tmp_path):
    """Pair the existing pages_client with its sessions dir for disk-persistence assertions.

    Both fixtures share the same request-scoped ``tmp_path``, so ``tmp_path`` here
    refers to the same directory that the underlying ``SessionManager`` writes into.
    """
    return pages_client, tmp_path


@pytest.fixture
async def pages_client_with_state(tmp_path, sample_image_bytes):
    """Client + the underlying SessionManager, for tests that need to seed artifacts directly."""
    event_bus = EventBus()
    registry = ProviderRegistry(event_bus)
    sessions = SessionManager(tmp_path)
    scheduler = PipelineScheduler(registry, sessions, event_bus=event_bus)

    app = _build_test_app(sessions, scheduler, registry, event_bus)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c, sessions


@pytest.fixture
async def gallery_client(tmp_path, sample_image_bytes):
    """Client + app for gallery-router tests (exposes app to install a mock http client)."""
    from neko.api.gallery import gallery_router

    event_bus = EventBus()
    registry = ProviderRegistry(event_bus)
    sessions = SessionManager(tmp_path)
    scheduler = PipelineScheduler(registry, sessions, event_bus=event_bus)

    app = _build_test_app(sessions, scheduler, registry, event_bus)
    app.include_router(gallery_router)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c, app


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
