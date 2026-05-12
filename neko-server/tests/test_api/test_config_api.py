"""Tests for config and health API router."""
from __future__ import annotations

import pytest


async def test_health_returns_200(pages_client):
    resp = await pages_client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "version" in data


async def test_get_config_returns_active_providers(pages_client):
    resp = await pages_client.get("/config")
    assert resp.status_code == 200
    data = resp.json()
    assert "active_providers" in data


async def test_get_providers_returns_list(pages_client):
    resp = await pages_client.get("/config/providers")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
