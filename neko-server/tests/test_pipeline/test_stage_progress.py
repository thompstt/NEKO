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


@pytest.mark.asyncio
async def test_throttle_coalesces_bursts() -> None:
    bus = EventBus()
    queue = bus.subscribe("stage_progress")

    async with StageProgressAggregator(
        stage=PipelineStage.DETECT,
        page_id="p1",
        run_id="r1",
        weights={"a": 1.0},
        event_bus=bus,
    ) as agg:
        cb = agg.make_provider_callback("a")
        for i in range(50):
            cb(i / 100, "msg")  # 50 rapid-fire calls
        await asyncio.sleep(0.25)  # let trailing publish fire

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    # Head publish + at most one trailing publish in the 250 ms window.
    assert 1 <= len(events) <= 2, f"expected 1-2 events, got {len(events)}"


@pytest.mark.asyncio
async def test_renormalize_when_provider_absent() -> None:
    """If a weight is declared but no callback is ever registered, the bar
    should still reach 1.0 when the present subset all hit 1.0."""
    bus = EventBus()
    queue = bus.subscribe("stage_progress")

    async with StageProgressAggregator(
        stage=PipelineStage.DETECT,
        page_id="p1",
        run_id="r1",
        weights={"a": 0.33, "b": 0.33, "c": 0.34},
        present_providers={"a", "b"},  # c is absent
        event_bus=bus,
    ) as agg:
        cb_a = agg.make_provider_callback("a")
        cb_b = agg.make_provider_callback("b")
        cb_a(1.0, "a-done")
        cb_b(1.0, "b-done")
        await asyncio.sleep(0.2)

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    assert any(abs(e["progress"] - 1.0) < 1e-6 for e in events), events


@pytest.mark.asyncio
async def test_message_transitions_from_primary_to_aux() -> None:
    bus = EventBus()
    queue = bus.subscribe("stage_progress")

    async with StageProgressAggregator(
        stage=PipelineStage.DETECT,
        page_id="p1",
        run_id="r1",
        weights={"rtdetr-comic": 0.33, "ctd-segmenter": 0.33, "yuzumarker-font": 0.34},
        event_bus=bus,
    ) as agg:
        cb_p = agg.make_provider_callback("rtdetr-comic")
        cb_s = agg.make_provider_callback("ctd-segmenter")

        cb_p(0.5, "ignored")  # primary in progress; aux still at 0
        await asyncio.sleep(0.15)
        cb_p(1.0, "ignored")  # primary done
        cb_s(0.5, "ignored")  # aux in progress
        await asyncio.sleep(0.15)

    events = list(queue._queue)  # type: ignore[attr-defined]
    msgs = [e["message"] for e in events]
    assert "detecting bubbles…" in msgs, msgs
    assert "segmenting & reading fonts…" in msgs, msgs


@pytest.mark.asyncio
async def test_mark_provider_done_forces_terminal() -> None:
    """If an aux raises, scheduler calls mark_provider_done so the bar
    still reaches 1.0 instead of stalling at 0.67."""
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
        cb_a(1.0, "a-done")
        # b never reports; simulate aux failure
        agg.mark_provider_done("b")
        await asyncio.sleep(0.2)

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    assert any(abs(e["progress"] - 1.0) < 1e-6 for e in events), events
