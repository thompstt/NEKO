"""Serial download queue with SSE progress events."""
from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Awaitable, Callable, Protocol

import httpx

from neko.runtime.event_bus import EventBus
from neko.runtime.model_registry import ModelEntry, ModelRegistry, ModelStatus
from neko.runtime.hf_resolver import ResolvedFile


class _ResolverProtocol(Protocol):
    async def resolve(self, repo_id: str, filename: str, cache_dir: Path) -> ResolvedFile: ...
    async def commit(self, resolved: ResolvedFile, part_path: Path) -> None: ...
    def is_cached(self, resolved: ResolvedFile) -> bool: ...


FetchFn = Callable[..., Awaitable[None]]


class DownloadManager:
    def __init__(
        self,
        *,
        cache_dir: Path,
        event_bus: EventBus,
        registry: ModelRegistry,
        resolver: _ResolverProtocol,
        transfer: FetchFn,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._cache_dir = cache_dir
        self._bus = event_bus
        self._registry = registry
        self._resolver = resolver
        self._transfer = transfer
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=300.0))
        self._queue: asyncio.Queue[ModelEntry] = asyncio.Queue()
        self._cancel_events: dict[str, threading.Event] = {}
        self._worker: asyncio.Task | None = None
        self._shutdown = asyncio.Event()

    async def start(self) -> None:
        if self._worker is None:
            self._worker = asyncio.create_task(self._run())

    async def shutdown(self) -> None:
        self._shutdown.set()
        if self._worker is not None:
            self._worker.cancel()
            try:
                await self._worker
            except asyncio.CancelledError:
                pass
        await self._client.aclose()

    async def enqueue(self, entry: ModelEntry) -> int:
        # qsize() = items waiting to be picked up by the worker. The current
        # item being processed (if any) is not in the queue, so the new
        # item's position relative to others-waiting is just qsize().
        position = self._queue.qsize()
        entry.status = ModelStatus.QUEUED
        entry.queue_position = position
        await self._queue.put(entry)
        await self._bus.publish("download_queued", {
            "model_id": entry.id, "position": position,
        })
        return position

    async def _run(self) -> None:
        while not self._shutdown.is_set():
            try:
                entry = await self._queue.get()
            except asyncio.CancelledError:
                return
            if entry.status != ModelStatus.QUEUED:
                continue  # cancelled while waiting
            await self._run_one(entry)
            self._renumber_queue()

    def _renumber_queue(self) -> None:
        # The queue is FIFO; re-emit position updates for everything still queued.
        async def emit(entry: ModelEntry, pos: int) -> None:
            await self._bus.publish("download_queued", {
                "model_id": entry.id, "position": pos,
            })

        idx = 0
        # Iterating an asyncio.Queue isn't standard; peek via the private list.
        for entry in list(self._queue._queue):  # type: ignore[attr-defined]
            if entry.status == ModelStatus.QUEUED:
                entry.queue_position = idx
                asyncio.create_task(emit(entry, idx))
                idx += 1

    async def _run_one(self, entry: ModelEntry) -> None:
        entry.status = ModelStatus.DOWNLOADING
        entry.queue_position = None
        await self._bus.publish("download_started", {"model_id": entry.id})

        cancel_event = threading.Event()
        self._cancel_events[entry.id] = cancel_event

        try:
            for filename in entry.all_files:
                resolved = await self._resolver.resolve(entry.repo_id, filename, self._cache_dir)
                if self._resolver.is_cached(resolved):
                    continue
                part = resolved.blob_path.with_suffix(resolved.blob_path.suffix + ".part")
                await self._transfer(
                    client=self._client,
                    url=resolved.url,
                    dest_part=part,
                    total=resolved.size,
                    progress=lambda n, _e=entry: None,  # throttled publish wired in Task 12
                    cancel_event=cancel_event,
                )
                await self._resolver.commit(resolved, part)

            entry.status = ModelStatus.READY
            await self._bus.publish("download_complete", {"model_id": entry.id})
        except Exception as exc:
            from neko.runtime.ranged_transfer import DownloadCancelled
            entry.status = ModelStatus.NOT_DOWNLOADED
            entry.download_progress = None
            if isinstance(exc, DownloadCancelled):
                await self._bus.publish("download_cancelled", {"model_id": entry.id})
            else:
                await self._bus.publish("download_error", {
                    "model_id": entry.id, "error": f"{type(exc).__name__}: {exc}",
                })
        finally:
            self._cancel_events.pop(entry.id, None)

    def cancel(self, model_id: str) -> bool:
        entry = self._registry.get(model_id)
        if entry.status == ModelStatus.QUEUED:
            entry.status = ModelStatus.NOT_DOWNLOADED
            entry.queue_position = None
            return True
        ev = self._cancel_events.get(model_id)
        if ev is None or entry.status != ModelStatus.DOWNLOADING:
            return False
        ev.set()
        return True
