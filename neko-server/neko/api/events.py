"""SSE events router — global and per-page event streams."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends
from sse_starlette.sse import EventSourceResponse

from neko.api.dependencies import get_event_bus
from neko.runtime.event_bus import EventBus

events_router = APIRouter(tags=["events"])


async def _event_generator(event_bus: EventBus, channel: str | None = None):
    """Async generator that yields SSE-formatted events from the bus.

    Idle keepalive on the wire is handled by sse-starlette's built-in
    15s ``_ping`` task (see ``EventSourceResponse``). Disconnect cleanup is
    driven by the framework's task-group cancellation, which raises
    ``CancelledError`` here and runs the ``finally`` below.
    """
    queue = event_bus.subscribe(channel)
    try:
        while True:
            event = await queue.get()
            yield {"data": json.dumps(event)}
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
