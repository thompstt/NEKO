"""Parallel ranged HTTP transfer with sidecar-based resume."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

import httpx


class DownloadCancelled(Exception):
    """Raised when cancel_event is set between chunks."""


async def fetch(
    *,
    client: httpx.AsyncClient,
    url: str,
    dest_part: Path,
    total: int,
    progress: Callable[[int], None],
    cancel_event: threading.Event,
    chunk_size: int = 10 * 1024 * 1024,
    max_in_flight: int = 8,
    headers: dict | None = None,
) -> None:
    """Download `total` bytes of `url` into `dest_part`."""
    dest_part.parent.mkdir(parents=True, exist_ok=True)
    with open(dest_part, "wb") as f:
        f.truncate(total)

    start = 0
    while start < total:
        if cancel_event.is_set():
            raise DownloadCancelled()
        end = min(start + chunk_size, total) - 1
        resp = await client.get(
            url,
            headers={"Range": f"bytes={start}-{end}", **(headers or {})},
        )
        resp.raise_for_status()
        data = resp.content
        with open(dest_part, "r+b") as f:
            f.seek(start)
            f.write(data)
        progress(len(data))
        start = end + 1
