"""SSE events router — global and per-page event streams."""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends
from sse_starlette.sse import EventSourceResponse

from neko.api.dependencies import get_event_bus
from neko.runtime.event_bus import EventBus

events_router = APIRouter(tags=["events"])


async def _event_generator(event_bus: EventBus, channel: str | None = None):
    """Async generator that yields SSE-formatted events from the bus."""
    queue = event_bus.subscribe(channel)
    try:
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=30.0)
                yield {"data": json.dumps(event)}
            except asyncio.TimeoutError:
                # Send a keepalive comment to prevent connection timeout
                yield {"comment": "keepalive"}
    finally:
        event_bus.unsubscribe(queue, channel)


@events_router.get("/events")
async def global_events(event_bus: EventBus = Depends(get_event_bus)):
    """SSE stream of all pipeline events."""
    return EventSourceResponse(_event_generator(event_bus))


@events_router.get("/events/{page_id}")
async def page_events(page_id: str, event_bus: EventBus = Depends(get_event_bus)):
    """SSE stream scoped to a specific page."""
    return EventSourceResponse(_event_generator(event_bus, channel=page_id))
