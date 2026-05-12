"""Tests for the SSE events router."""
from __future__ import annotations

import asyncio
import pytest
import anyio


async def test_global_events_endpoint_returns_200(pages_client):
    """The events endpoint should return 200 (SSE stream starts)."""
    # Open the SSE stream, read the first chunk then cancel to avoid hanging.
    with anyio.move_on_after(2):
        async with pages_client.stream("GET", "/events") as resp:
            assert resp.status_code == 200
            # Read just one chunk to confirm the stream is active, then exit.
            async for chunk in resp.aiter_bytes():
                # Got a chunk — stream is working, exit early.
                break


async def test_page_events_endpoint_returns_200(pages_client, sample_image_bytes):
    upload = await pages_client.post(
        "/pages",
        files={"file": ("page.png", sample_image_bytes, "image/png")},
    )
    page_id = upload.json()["page_id"]
    with anyio.move_on_after(2):
        async with pages_client.stream("GET", f"/events/{page_id}") as resp:
            assert resp.status_code == 200
            async for chunk in resp.aiter_bytes():
                break
