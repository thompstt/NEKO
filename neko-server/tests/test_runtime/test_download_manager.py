from __future__ import annotations
import asyncio
from pathlib import Path

import pytest

from neko.runtime.event_bus import EventBus
from neko.runtime.model_registry import ModelEntry, ModelRegistry, ModelStatus
from neko.runtime.download_manager import DownloadManager


class FakeResolver:
    """Treat every (repo, file) as missing, then mark cached after transfer."""

    def __init__(self, tmp_path: Path) -> None:
        self.cache_dir = tmp_path
        self._cached: set[tuple[str, str]] = set()

    async def resolve(self, repo_id: str, filename: str, cache_dir: Path):
        from neko.runtime.hf_resolver import ResolvedFile
        return ResolvedFile(
            url=f"https://e/{repo_id}/{filename}",
            etag=f"etag-{filename}", sha256=None, size=100,
            blob_path=cache_dir / repo_id.replace("/", "_") / filename,
            snapshot_path=cache_dir / "snap" / filename,
            commit_hash="c",
        )

    async def commit(self, resolved, part_path) -> None:
        resolved.blob_path.parent.mkdir(parents=True, exist_ok=True)
        if part_path.exists():
            part_path.rename(resolved.blob_path)

    def is_cached(self, resolved) -> bool:
        return resolved.blob_path.exists()


class FakeTransfer:
    """Records calls; writes a sentinel byte string to dest_part."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Path]] = []
        self.released = asyncio.Event()

    async def fetch(self, *, client, url, dest_part, total, progress, cancel_event, **_):
        self.calls.append((url, dest_part))
        # Simulate a slow download so we can observe queue serialization.
        await self.released.wait()
        dest_part.parent.mkdir(parents=True, exist_ok=True)
        dest_part.write_bytes(b"x" * total)
        progress(total)


async def test_queue_runs_serially(tmp_path: Path) -> None:
    bus = EventBus()
    registry = ModelRegistry(cache_dir=tmp_path)
    a = registry.add(repo_id="org/a", filename="m.bin", stage="ocr")
    b = registry.add(repo_id="org/b", filename="m.bin", stage="ocr")

    resolver = FakeResolver(tmp_path)
    transfer = FakeTransfer()
    mgr = DownloadManager(
        cache_dir=tmp_path, event_bus=bus, registry=registry,
        resolver=resolver, transfer=transfer.fetch,
    )
    await mgr.start()

    await mgr.enqueue(a)
    await mgr.enqueue(b)
    await asyncio.sleep(0.05)  # let the worker pick up

    # A is downloading, B is queued.
    assert registry.get(a.id).status == ModelStatus.DOWNLOADING
    assert registry.get(b.id).status == ModelStatus.QUEUED

    transfer.released.set()
    # wait for both to complete
    for _ in range(50):
        if registry.get(b.id).status == ModelStatus.READY:
            break
        await asyncio.sleep(0.05)

    assert registry.get(a.id).status == ModelStatus.READY
    assert registry.get(b.id).status == ModelStatus.READY
    await mgr.shutdown()


async def test_cancel_queued(tmp_path: Path) -> None:
    bus = EventBus()
    registry = ModelRegistry(cache_dir=tmp_path)
    a = registry.add(repo_id="org/a", filename="m.bin", stage="ocr")
    b = registry.add(repo_id="org/b", filename="m.bin", stage="ocr")

    transfer = FakeTransfer()
    mgr = DownloadManager(
        cache_dir=tmp_path, event_bus=bus, registry=registry,
        resolver=FakeResolver(tmp_path), transfer=transfer.fetch,
    )
    await mgr.start()
    await mgr.enqueue(a)
    await mgr.enqueue(b)
    await asyncio.sleep(0.05)

    assert mgr.cancel(b.id) is True
    transfer.released.set()
    for _ in range(50):
        if registry.get(a.id).status == ModelStatus.READY:
            break
        await asyncio.sleep(0.05)

    assert registry.get(b.id).status == ModelStatus.NOT_DOWNLOADED
    assert registry.get(a.id).status == ModelStatus.READY
    await mgr.shutdown()


async def test_cancel_in_flight(tmp_path: Path) -> None:
    from neko.runtime.ranged_transfer import DownloadCancelled

    bus = EventBus()
    registry = ModelRegistry(cache_dir=tmp_path)
    a = registry.add(repo_id="org/a", filename="m.bin", stage="ocr")

    class CancellingTransfer:
        async def fetch(self, *, cancel_event, **kw):
            # wait until the event is set, then raise
            while not cancel_event.is_set():
                await asyncio.sleep(0.01)
            raise DownloadCancelled()

    transfer = CancellingTransfer()
    mgr = DownloadManager(
        cache_dir=tmp_path, event_bus=bus, registry=registry,
        resolver=FakeResolver(tmp_path), transfer=transfer.fetch,
    )
    await mgr.start()
    await mgr.enqueue(a)
    await asyncio.sleep(0.05)

    assert mgr.cancel(a.id) is True
    for _ in range(50):
        if registry.get(a.id).status == ModelStatus.NOT_DOWNLOADED:
            break
        await asyncio.sleep(0.05)

    assert registry.get(a.id).status == ModelStatus.NOT_DOWNLOADED
    await mgr.shutdown()


async def test_bad_download_does_not_poison_queue(tmp_path: Path) -> None:
    bus = EventBus()
    registry = ModelRegistry(cache_dir=tmp_path)
    a = registry.add(repo_id="org/a", filename="m.bin", stage="ocr")
    b = registry.add(repo_id="org/b", filename="m.bin", stage="ocr")

    class FlakyTransfer:
        async def fetch(self, *, url, dest_part, total, progress, **_):
            if "org/a" in url:
                raise RuntimeError("boom")
            dest_part.parent.mkdir(parents=True, exist_ok=True)
            dest_part.write_bytes(b"x" * total)
            progress(total)

    mgr = DownloadManager(
        cache_dir=tmp_path, event_bus=bus, registry=registry,
        resolver=FakeResolver(tmp_path), transfer=FlakyTransfer().fetch,
    )
    await mgr.start()
    await mgr.enqueue(a)
    await mgr.enqueue(b)
    for _ in range(50):
        if registry.get(b.id).status == ModelStatus.READY:
            break
        await asyncio.sleep(0.05)

    assert registry.get(a.id).status == ModelStatus.NOT_DOWNLOADED
    assert registry.get(b.id).status == ModelStatus.READY
    await mgr.shutdown()


async def test_ensure_returns_immediately_if_cached(tmp_path: Path) -> None:
    bus = EventBus()
    registry = ModelRegistry(cache_dir=tmp_path)
    resolver = FakeResolver(tmp_path)
    # Pre-cache the file
    pre = await resolver.resolve("org/x", "m.bin", tmp_path)
    pre.blob_path.parent.mkdir(parents=True, exist_ok=True)
    pre.blob_path.write_bytes(b"x" * 100)

    mgr = DownloadManager(
        cache_dir=tmp_path, event_bus=bus, registry=registry,
        resolver=resolver, transfer=FakeTransfer().fetch,
    )
    path = await mgr.ensure("org/x", "m.bin")
    assert path == pre.blob_path
    await mgr.shutdown()


async def test_progress_throttled_to_integer_percent(tmp_path: Path) -> None:
    bus = EventBus()
    registry = ModelRegistry(cache_dir=tmp_path)
    a = registry.add(repo_id="org/a", filename="m.bin", stage="ocr")
    queue = bus.subscribe()

    class StreamingTransfer:
        async def fetch(self, *, total, progress, **_):
            # 100 calls of total/100 bytes each
            for _ in range(100):
                progress(total // 100)

    mgr = DownloadManager(
        cache_dir=tmp_path, event_bus=bus, registry=registry,
        resolver=FakeResolver(tmp_path), transfer=StreamingTransfer().fetch,
    )
    await mgr.start()
    await mgr.enqueue(a)
    for _ in range(50):
        if registry.get(a.id).status == ModelStatus.READY:
            break
        await asyncio.sleep(0.05)

    events: list[dict] = []
    while not queue.empty():
        events.append(await queue.get())
    pct = [e for e in events if e.get("type") == "download_progress"]
    assert 95 <= len(pct) <= 101  # ~one per integer-percent
    await mgr.shutdown()


async def test_sha256_mismatch_fails_download(tmp_path: Path) -> None:
    bus = EventBus()
    registry = ModelRegistry(cache_dir=tmp_path)
    a = registry.add(repo_id="org/a", filename="m.bin", stage="ocr")

    class HashedResolver(FakeResolver):
        async def resolve(self, repo_id, filename, cache_dir):
            from neko.runtime.hf_resolver import ResolvedFile
            return ResolvedFile(
                url=f"u/{repo_id}/{filename}", etag="e",
                sha256="0000000000000000000000000000000000000000000000000000000000000000",
                size=10,
                blob_path=cache_dir / "blobs" / "e",
                snapshot_path=cache_dir / "snaps" / filename,
                commit_hash="c",
            )

    async def fast_fetch(*, dest_part, total, progress, **_):
        dest_part.parent.mkdir(parents=True, exist_ok=True)
        dest_part.write_bytes(b"x" * total)
        progress(total)

    queue = bus.subscribe()
    mgr = DownloadManager(
        cache_dir=tmp_path, event_bus=bus, registry=registry,
        resolver=HashedResolver(tmp_path), transfer=fast_fetch,
    )
    await mgr.start()
    await mgr.enqueue(a)
    for _ in range(50):
        if registry.get(a.id).status == ModelStatus.NOT_DOWNLOADED:
            break
        await asyncio.sleep(0.05)

    events = []
    while not queue.empty():
        events.append(await queue.get())
    assert any(e.get("type") == "download_error" and "sha256" in e.get("error", "")
               for e in events)
    await mgr.shutdown()
