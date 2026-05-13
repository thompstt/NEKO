from __future__ import annotations
import threading
from pathlib import Path

import httpx
import pytest

from neko.runtime.ranged_transfer import fetch


@pytest.fixture
def payload() -> bytes:
    return bytes(range(256)) * 40  # 10 240 bytes, deterministic


def _make_range_handler(payload: bytes):
    def handler(request: httpx.Request) -> httpx.Response:
        rng = request.headers["Range"]  # e.g. "bytes=0-1023"
        start, end = (int(x) for x in rng.removeprefix("bytes=").split("-"))
        return httpx.Response(206, content=payload[start : end + 1])
    return handler


async def test_fetch_happy_path(tmp_path: Path, payload: bytes) -> None:
    transport = httpx.MockTransport(_make_range_handler(payload))
    progress_calls: list[int] = []
    cancel = threading.Event()

    dest = tmp_path / "file.bin.part"
    await fetch(
        client=httpx.AsyncClient(transport=transport),
        url="https://example/file",
        dest_part=dest,
        total=len(payload),
        progress=progress_calls.append,
        cancel_event=cancel,
        chunk_size=1024,
        max_in_flight=1,
    )

    assert dest.read_bytes() == payload
    assert sum(progress_calls) == len(payload)


import asyncio


async def test_fetch_parallel_out_of_order(tmp_path: Path, payload: bytes) -> None:
    """Chunks complete in reverse order; final bytes still correct."""
    barrier = asyncio.Barrier(parties=10)  # one per chunk

    async def slow_reverse(request: httpx.Request) -> httpx.Response:
        rng = request.headers["Range"]
        start, end = (int(x) for x in rng.removeprefix("bytes=").split("-"))
        # Wait for all chunks to start, then complete in reverse order
        # by sleeping proportionally to start offset.
        await barrier.wait()
        await asyncio.sleep((len(payload) - start) / 100_000)
        return httpx.Response(206, content=payload[start : end + 1])

    transport = httpx.MockTransport(slow_reverse)
    dest = tmp_path / "file.bin.part"
    await fetch(
        client=httpx.AsyncClient(transport=transport),
        url="https://example/file",
        dest_part=dest,
        total=len(payload),
        progress=lambda _n: None,
        cancel_event=threading.Event(),
        chunk_size=1024,
        max_in_flight=10,
    )

    assert dest.read_bytes() == payload


async def test_fetch_retries_on_503(tmp_path: Path, payload: bytes) -> None:
    attempts: dict[str, int] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        rng = request.headers["Range"]
        attempts[rng] = attempts.get(rng, 0) + 1
        if attempts[rng] <= 2:
            return httpx.Response(503)
        start, end = (int(x) for x in rng.removeprefix("bytes=").split("-"))
        return httpx.Response(206, content=payload[start : end + 1])

    dest = tmp_path / "f.part"
    await fetch(
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        url="https://example/file",
        dest_part=dest,
        total=len(payload),
        progress=lambda _: None,
        cancel_event=threading.Event(),
        chunk_size=len(payload),  # single chunk
        max_in_flight=1,
        _retry_sleep=lambda _s: None,  # disable real sleeps in tests
    )
    assert dest.read_bytes() == payload
    assert attempts["bytes=0-10239"] == 3


async def test_fetch_no_retry_on_403(tmp_path: Path) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    with pytest.raises(httpx.HTTPStatusError):
        await fetch(
            client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
            url="https://example/file",
            dest_part=tmp_path / "f.part",
            total=100,
            progress=lambda _: None,
            cancel_event=threading.Event(),
            chunk_size=100,
            max_in_flight=1,
            _retry_sleep=lambda _s: None,
        )


async def test_fetch_cancel_between_chunks(tmp_path: Path, payload: bytes) -> None:
    seen: list[int] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        rng = request.headers["Range"]
        start = int(rng.removeprefix("bytes=").split("-")[0])
        end = int(rng.removeprefix("bytes=").split("-")[1])
        seen.append(start)
        if start == 0:
            cancel.set()  # set after first chunk is requested
        return httpx.Response(206, content=payload[start : end + 1])

    transport = httpx.MockTransport(handler)
    cancel = threading.Event()
    dest = tmp_path / "f.part"

    from neko.runtime.ranged_transfer import DownloadCancelled

    with pytest.raises(DownloadCancelled):
        await fetch(
            client=httpx.AsyncClient(transport=transport),
            url="https://example/file",
            dest_part=dest,
            total=len(payload),
            progress=lambda _: None,
            cancel_event=cancel,
            chunk_size=1024,
            max_in_flight=1,  # forces sequential so cancel takes effect
        )
    # First chunk completed; second never started.
    assert seen == [0]
    # First 1024 bytes are real, rest are preallocated zeros.
    assert dest.read_bytes()[:1024] == payload[:1024]
