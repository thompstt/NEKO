"""StageProgressAggregator — weighted, throttled stage_progress publisher.

Used by the scheduler to combine per-provider progress fractions into a single
0..1 stage progress value and publish ``stage_progress`` events on the bus.
"""
from __future__ import annotations

import asyncio
import time
from typing import Callable

from neko.core.enums import PipelineStage
from neko.runtime.event_bus import EventBus


ProviderCallback = Callable[[float, str], None]
MessageFn = Callable[[dict[str, float], str], str]

THROTTLE_INTERVAL_S: float = 0.1

DETECT_WEIGHTS: dict[str, float] = {
    "rtdetr-comic": 0.33,
    "ctd-segmenter": 0.33,
    "yuzumarker-font": 0.34,
}


def _detect_message(fractions: dict[str, float], last_message: str) -> str:
    primary_done = fractions.get("rtdetr-comic", 1.0) >= 1.0 - 1e-9
    if not primary_done:
        return "detecting bubbles…"
    return "segmenting & reading fonts…"


def _passthrough(default: str) -> MessageFn:
    def fn(fractions: dict[str, float], last_message: str) -> str:
        return last_message or default
    return fn


_NON_DETECT_DEFAULTS: dict[PipelineStage, str] = {
    PipelineStage.OCR: "reading text…",
    PipelineStage.TRANSLATE: "translating…",
    PipelineStage.INPAINT: "filling background…",
    PipelineStage.RENDER: "rendering…",
}


def stage_progress_config(
    stage: PipelineStage, primary_name: str,
) -> tuple[dict[str, float], MessageFn]:
    """Return (weights, message_fn) for the given stage.

    DETECT uses fixed multi-provider weights and a primary→aux message
    strategy. Other stages weight the primary at 1.0 and pass through the
    provider's own message string (falling back to a stage-default).
    """
    if stage == PipelineStage.DETECT:
        return DETECT_WEIGHTS, _detect_message
    return {primary_name: 1.0}, _passthrough(_NON_DETECT_DEFAULTS[stage])


class StageProgressAggregator:
    """Aggregate per-provider progress for a single stage invocation.

    Use as an ``async with`` context manager so the trailing throttled publish
    task is cancelled cleanly on exit.
    """

    def __init__(
        self,
        *,
        stage: PipelineStage,
        page_id: str,
        run_id: str,
        weights: dict[str, float],
        message_fn: MessageFn,
        event_bus: EventBus,
        present_providers: set[str] | None = None,
    ) -> None:
        self._stage = stage
        self._page_id = page_id
        self._run_id = run_id
        if present_providers is None:
            present_providers = set(weights)
        restricted = {p: w for p, w in weights.items() if p in present_providers}
        total = sum(restricted.values())
        if total <= 0:
            self._weights: dict[str, float] = {}
        else:
            self._weights = {p: w / total for p, w in restricted.items()}
        self._message_fn = message_fn
        self._event_bus = event_bus
        self._fractions: dict[str, float] = {p: 0.0 for p in self._weights}
        self._last_message: str = ""
        self._last_emit_at: float = 0.0
        self._pending_task: asyncio.Task | None = None

    async def __aenter__(self) -> "StageProgressAggregator":
        self._loop = asyncio.get_running_loop()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._pending_task is not None and not self._pending_task.done():
            self._pending_task.cancel()

    def make_provider_callback(self, provider_name: str) -> ProviderCallback:
        def cb(fraction: float, message: str) -> None:
            if provider_name not in self._fractions:
                return
            self._fractions[provider_name] = max(0.0, min(1.0, fraction))
            self._last_message = message
            self._schedule_publish()
        return cb

    def mark_provider_done(self, provider_name: str) -> None:
        if provider_name not in self._fractions:
            return
        self._fractions[provider_name] = 1.0
        self._schedule_publish()

    def _safe_create_task(self, coro) -> None:
        """Schedule a coroutine as a task, safe to call from any thread."""
        try:
            loop = asyncio.get_running_loop()
            task = loop.create_task(coro)
        except RuntimeError:
            task = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return task

    def _schedule_publish(self) -> None:
        now = time.monotonic()
        terminal = self._aggregate() >= 1.0 - 1e-9
        if terminal or now - self._last_emit_at >= THROTTLE_INTERVAL_S:
            if self._pending_task is not None and not self._pending_task.done():
                self._pending_task.cancel()
                self._pending_task = None
            self._last_emit_at = now
            self._safe_create_task(self._publish())
        else:
            if self._pending_task is not None and not self._pending_task.done():
                self._pending_task.cancel()
            delay = THROTTLE_INTERVAL_S - (now - self._last_emit_at)
            self._pending_task = self._safe_create_task(self._trailing_publish(delay))

    async def _trailing_publish(self, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            self._last_emit_at = time.monotonic()
            await self._publish()
        except asyncio.CancelledError:
            return

    def _aggregate(self) -> float:
        return max(0.0, min(1.0, sum(
            self._weights[p] * self._fractions[p] for p in self._weights
        )))

    async def _publish(self) -> None:
        await self._event_bus.publish(
            "stage_progress",
            {
                "stage": self._stage.value,
                "page_id": self._page_id,
                "run_id": self._run_id,
                "progress": self._aggregate(),
                "message": self._message_fn(self._fractions, self._last_message),
            },
        )
