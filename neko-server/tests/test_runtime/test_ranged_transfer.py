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
