"""Tests for neko.runtime.event_bus — written first (TDD)."""
from __future__ import annotations

import asyncio
import pytest

from neko.runtime.event_bus import EventBus


class TestEventBusSubscribeAndPublish:
    async def test_global_subscriber_receives_published_event(self):
        bus = EventBus()
        queue = bus.subscribe()
        await bus.publish("channel-a", {"value": 42})
        received = queue.get_nowait()
        assert received["value"] == 42
        assert received["type"] == "channel-a"

    async def test_scoped_subscriber_receives_matching_channel_event(self):
        bus = EventBus()
        queue = bus.subscribe("my-channel")
        await bus.publish("my-channel", {"data": 1})
        received = queue.get_nowait()
        assert received["data"] == 1
        assert received["type"] == "my-channel"

    async def test_publish_returns_immediately(self):
        bus = EventBus()
        _q = bus.subscribe()
        # Should not block
        await bus.publish("ch", {"x": 1})


class TestEventBusGlobalReceivesAll:
    async def test_global_subscriber_receives_events_from_any_channel(self):
        bus = EventBus()
        queue = bus.subscribe()  # global: no channel

        await bus.publish("channel-1", {"msg": "from 1"})
        await bus.publish("channel-2", {"msg": "from 2"})

        msg1 = queue.get_nowait()
        msg2 = queue.get_nowait()
        assert msg1["msg"] == "from 1"
        assert msg2["msg"] == "from 2"

    async def test_multiple_global_subscribers_all_receive(self):
        bus = EventBus()
        q1 = bus.subscribe()
        q2 = bus.subscribe()
        await bus.publish("anything", {"broadcast": True})
        assert q1.get_nowait()["broadcast"] is True
        assert q2.get_nowait()["broadcast"] is True


class TestEventBusScopedOnlyMatchingChannel:
    async def test_scoped_subscriber_does_not_receive_other_channels(self):
        bus = EventBus()
        queue = bus.subscribe("channel-a")
        await bus.publish("channel-b", {"msg": "wrong channel"})
        assert queue.empty()

    async def test_scoped_subscriber_receives_own_channel(self):
        bus = EventBus()
        queue = bus.subscribe("channel-a")
        await bus.publish("channel-a", {"msg": "right channel"})
        assert not queue.empty()
        assert queue.get_nowait()["msg"] == "right channel"

    async def test_multiple_scoped_subscribers_on_same_channel_all_receive(self):
        bus = EventBus()
        q1 = bus.subscribe("ch")
        q2 = bus.subscribe("ch")
        await bus.publish("ch", {"x": 99})
        assert q1.get_nowait()["x"] == 99
        assert q2.get_nowait()["x"] == 99

    async def test_global_and_scoped_both_receive_matching_event(self):
        bus = EventBus()
        global_q = bus.subscribe()         # global
        scoped_q = bus.subscribe("target")  # scoped
        await bus.publish("target", {"combined": True})
        assert global_q.get_nowait()["combined"] is True
        assert scoped_q.get_nowait()["combined"] is True

    async def test_scoped_subscriber_on_non_matching_gets_nothing_while_global_gets_all(self):
        bus = EventBus()
        global_q = bus.subscribe()
        scoped_q = bus.subscribe("other")
        await bus.publish("target", {"v": 1})
        assert not global_q.empty()
        assert scoped_q.empty()


class TestEventBusUnsubscribe:
    async def test_unsubscribed_global_queue_stops_receiving(self):
        bus = EventBus()
        queue = bus.subscribe()
        bus.unsubscribe(queue)
        await bus.publish("ch", {"msg": "should not arrive"})
        assert queue.empty()

    async def test_unsubscribed_scoped_queue_stops_receiving(self):
        bus = EventBus()
        queue = bus.subscribe("ch")
        bus.unsubscribe(queue, "ch")
        await bus.publish("ch", {"msg": "gone"})
        assert queue.empty()

    async def test_other_subscribers_unaffected_by_unsubscribe(self):
        bus = EventBus()
        q1 = bus.subscribe("ch")
        q2 = bus.subscribe("ch")
        bus.unsubscribe(q1, "ch")
        await bus.publish("ch", {"x": 5})
        assert q1.empty()
        assert not q2.empty()

    async def test_unsubscribe_nonexistent_queue_is_safe(self):
        """Unsubscribing a queue that was never subscribed should not raise."""
        bus = EventBus()
        orphan: asyncio.Queue = asyncio.Queue()
        bus.unsubscribe(orphan)          # global — no error
        bus.unsubscribe(orphan, "ch")    # scoped — no error
