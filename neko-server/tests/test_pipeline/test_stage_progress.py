"""Tests for StageProgressAggregator."""
from __future__ import annotations

import asyncio
import pytest

from neko.core.enums import PipelineStage
from neko.pipeline.stage_progress import StageProgressAggregator
from neko.runtime.event_bus import EventBus


@pytest.mark.asyncio
async def test_weighted_aggregation_publishes_sum() -> None:
    bus = EventBus()
    queue = bus.subscribe("stage_progress")

    async with StageProgressAggregator(
        stage=PipelineStage.DETECT,
        page_id="p1",
        run_id="r1",
        weights={"a": 0.5, "b": 0.5},
        event_bus=bus,
    ) as agg:
        cb_a = agg.make_provider_callback("a")
        cb_b = agg.make_provider_callback("b")
        cb_a(0.4, "phase-a")
        cb_b(0.8, "phase-b")
        # Drain throttled events
        await asyncio.sleep(0.2)

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    # At least one event with progress ~= 0.6 should appear.
    assert any(abs(e["progress"] - 0.6) < 1e-6 for e in events), events
