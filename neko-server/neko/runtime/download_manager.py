"""Serial download queue with SSE progress events."""
from __future__ import annotations

import asyncio
import threading
import time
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
        from neko.runtime.ranged_transfer import SpeedEma

        entry.status = ModelStatus.DOWNLOADING
        entry.queue_position = None
        await self._bus.publish("download_started", {"model_id": entry.id})

        cancel_event = threading.Event()
        self._cancel_events[entry.id] = cancel_event

        total_bytes = 0
        downloaded_bytes = 0
        last_pct = -1
        ema = SpeedEma(time_constant_s=5.0)

        async def _publish(progress_frac: float) -> None:
            await self._bus.publish("download_progress", {
                "model_id": entry.id,
                "progress": progress_frac,
                "downloaded": downloaded_bytes,
                "total": total_bytes,
                "speed_bps": ema.bps,
            })

        # First pass: resolve all files to learn total_bytes.
        resolved_all: list[ResolvedFile] = []
        for filename in entry.all_files:
            r = await self._resolver.resolve(entry.repo_id, filename, self._cache_dir)
            resolved_all.append(r)
            total_bytes += r.size
        entry.download_progress = 0.0
        await _publish(0.0)

        try:
            for resolved in resolved_all:
                if self._resolver.is_cached(resolved):
                    downloaded_bytes += resolved.size
                    continue
                part = resolved.blob_path.with_suffix(resolved.blob_path.suffix + ".part")

                def on_bytes(n: int) -> None:
                    nonlocal downloaded_bytes, last_pct
                    downloaded_bytes += n
                    ema.observe(n, time.monotonic())
                    frac = downloaded_bytes / total_bytes if total_bytes else 0.0
                    entry.download_progress = frac
                    pct = int(frac * 100)
                    if pct != last_pct:
                        last_pct = pct
                        asyncio.create_task(_publish(frac))

                await self._transfer(
                    client=self._client,
                    url=resolved.url,
                    dest_part=part,
                    total=resolved.size,
                    progress=on_bytes,
                    cancel_event=cancel_event,
                )
                if resolved.sha256:
                    import hashlib
                    h = hashlib.sha256()
                    with open(part, "rb") as f:
                        for chunk in iter(lambda: f.read(1 << 20), b""):
                            h.update(chunk)
                    if h.hexdigest() != resolved.sha256:
                        part.unlink(missing_ok=True)
                        _sidecar = part.with_name(part.name + ".progress")
                        _sidecar.unlink(missing_ok=True)
                        raise RuntimeError(
                            f"sha256 mismatch: expected {resolved.sha256}, got {h.hexdigest()}",
                        )
                await self._resolver.commit(resolved, part)

            entry.status = ModelStatus.READY
            entry.download_progress = None
            await _publish(1.0)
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

    async def ensure(self, repo_id: str, filename: str) -> Path:
        resolved = await self._resolver.resolve(repo_id, filename, self._cache_dir)
        if self._resolver.is_cached(resolved):
            return resolved.blob_path

        # Find the registered entry for this (repo, file) and enqueue it.
        target: ModelEntry | None = None
        for entry in self._registry.list_all():
            if entry.repo_id == repo_id and filename in entry.all_files:
                target = entry
                break
        if target is None:
            raise KeyError(f"No registered model for {repo_id}/{filename}")

        if target.status not in (ModelStatus.QUEUED, ModelStatus.DOWNLOADING):
            await self.enqueue(target)
        # Wait until status flips out of QUEUED/DOWNLOADING.
        while target.status in (ModelStatus.QUEUED, ModelStatus.DOWNLOADING):
            await asyncio.sleep(0.05)
        if target.status != ModelStatus.READY:
            raise RuntimeError(f"Download for {target.id} did not complete cleanly")
        return resolved.blob_path
