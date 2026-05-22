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

THROTTLE_INTERVAL_S: float = 0.1

DETECT_WEIGHTS: dict[str, float] = {
    "rtdetr-comic": 0.33,
    "ctd-segmenter": 0.33,
    "yuzumarker-font": 0.34,
}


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
        event_bus: EventBus,
        present_providers: set[str] | None = None,
    ) -> None:
        self._stage = stage
        self._page_id = page_id
        self._run_id = run_id
        # Restrict to providers that are actually present, then renormalize.
        if present_providers is None:
            present_providers = set(weights)
        restricted = {p: w for p, w in weights.items() if p in present_providers}
        total = sum(restricted.values())
        if total <= 0:
            # Edge case: no providers present at all — treat as a no-op publisher.
            self._weights: dict[str, float] = {}
        else:
            self._weights = {p: w / total for p, w in restricted.items()}
        self._event_bus = event_bus
        self._fractions: dict[str, float] = {p: 0.0 for p in self._weights}
        self._last_message: str = ""
        self._last_emit_at: float = 0.0
        self._pending_task: asyncio.Task | None = None

    async def __aenter__(self) -> "StageProgressAggregator":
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

    def _schedule_publish(self) -> None:
        now = time.monotonic()
        terminal = self._aggregate() >= 1.0 - 1e-9
        if terminal or now - self._last_emit_at >= THROTTLE_INTERVAL_S:
            # Head publish (immediate) — also cancel any pending trailing publish.
            if self._pending_task is not None and not self._pending_task.done():
                self._pending_task.cancel()
                self._pending_task = None
            self._last_emit_at = now
            asyncio.create_task(self._publish())
        else:
            # Schedule (or replace) the trailing publish.
            if self._pending_task is not None and not self._pending_task.done():
                self._pending_task.cancel()
            delay = THROTTLE_INTERVAL_S - (now - self._last_emit_at)
            self._pending_task = asyncio.create_task(self._trailing_publish(delay))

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

    def _compute_message(self) -> str:
        primary_done = self._fractions.get("rtdetr-comic", 1.0) >= 1.0 - 1e-9
        aux_active = any(
            0 < self._fractions.get(p, 0.0) < 1.0
            for p in ("ctd-segmenter", "yuzumarker-font")
        )
        if not primary_done:
            return "detecting bubbles…"
        if aux_active:
            return "segmenting & reading fonts…"
        return "segmenting & reading fonts…"  # tail end before terminal

    async def _publish(self) -> None:
        await self._event_bus.publish(
            "stage_progress",
            {
                "stage": self._stage.value,
                "page_id": self._page_id,
                "run_id": self._run_id,
                "progress": self._aggregate(),
                "message": self._compute_message(),
            },
        )
