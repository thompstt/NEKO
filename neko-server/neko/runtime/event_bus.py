"""Simple async pub/sub event bus for SSE broadcasting."""
from __future__ import annotations

import asyncio
from typing import Any


class EventBus:
    def __init__(self) -> None:
        self._global: list[asyncio.Queue] = []
        self._scoped: dict[str, list[asyncio.Queue]] = {}

    def subscribe(self, channel: str | None = None) -> asyncio.Queue:
        """Subscribe to all events (channel=None) or to a specific channel.

        Returns an asyncio.Queue that will receive published events.
        """
        queue: asyncio.Queue = asyncio.Queue()
        if channel is None:
            self._global.append(queue)
        else:
            self._scoped.setdefault(channel, []).append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue, channel: str | None = None) -> None:
        """Remove a queue from the global or scoped subscriber list.

        Safe to call even if the queue was never subscribed.
        """
        if channel is None:
            try:
                self._global.remove(queue)
            except ValueError:
                pass
        else:
            listeners = self._scoped.get(channel, [])
            try:
                listeners.remove(queue)
            except ValueError:
                pass

    async def publish(self, channel: str, event: dict[str, Any]) -> None:
        """Send an event to all global subscribers and matching channel subscribers."""
        tagged = {**event, "type": channel}
        for queue in list(self._global):
            await queue.put(tagged)
        for queue in list(self._scoped.get(channel, [])):
            await queue.put(tagged)
