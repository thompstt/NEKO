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
