"""Parallel ranged HTTP transfer with sidecar-based resume."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Callable

import httpx


class DownloadCancelled(Exception):
    """Raised when cancel_event is set between chunks."""


_RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}
_MAX_ATTEMPTS = 5


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in _RETRYABLE_STATUS
    return False


async def _default_sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


def _sidecar_path(dest_part: Path) -> Path:
    return dest_part.with_name(dest_part.name + ".progress")


def _load_completed(dest_part: Path, total: int, chunk_size: int) -> set[int]:
    sidecar = _sidecar_path(dest_part)
    if not sidecar.exists():
        return set()
    try:
        data = json.loads(sidecar.read_text())
    except (json.JSONDecodeError, OSError):
        return set()
    if data.get("total") != total or data.get("chunk_size") != chunk_size:
        return set()
    completed = data.get("completed")
    if not isinstance(completed, list):
        return set()
    return {int(i) for i in completed}


def _write_completed(dest_part: Path, total: int, chunk_size: int, completed: set[int]) -> None:
    sidecar = _sidecar_path(dest_part)
    body = json.dumps({
        "total": total, "chunk_size": chunk_size,
        "completed": sorted(completed),
    })
    fd, tmp_name = tempfile.mkstemp(prefix=sidecar.name, dir=sidecar.parent)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(body)
        os.replace(tmp_name, sidecar)
    except OSError:
        os.unlink(tmp_name)
        raise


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
    _retry_sleep: Callable[[float], "asyncio.Future | None"] | None = None,
) -> None:
    """Download `total` bytes of `url` into `dest_part`."""
    dest_part.parent.mkdir(parents=True, exist_ok=True)
    # Don't truncate if a .part already exists at the expected size:
    # the bytes for already-completed chunks must be preserved.
    if not (dest_part.exists() and dest_part.stat().st_size == total):
        with open(dest_part, "wb") as f:
            f.truncate(total)

    completed = _load_completed(dest_part, total, chunk_size)
    completed_lock = asyncio.Lock()

    chunks: list[tuple[int, int, int]] = []  # (idx, start, end)
    idx = 0
    start = 0
    while start < total:
        end = min(start + chunk_size, total) - 1
        if idx not in completed:
            chunks.append((idx, start, end))
        idx += 1
        start = end + 1

    sem = asyncio.Semaphore(max_in_flight)
    file_lock = asyncio.Lock()  # only one writer at a time to dest_part

    async def _one_chunk(idx: int, start: int, end: int) -> None:
        async with sem:
            if cancel_event.is_set():
                raise DownloadCancelled()
            sleep = _retry_sleep or _default_sleep
            for attempt in range(_MAX_ATTEMPTS):
                try:
                    resp = await client.get(
                        url,
                        headers={"Range": f"bytes={start}-{end}", **(headers or {})},
                    )
                    resp.raise_for_status()
                    data = resp.content
                    break
                except Exception as exc:
                    if not _is_retryable(exc) or attempt == _MAX_ATTEMPTS - 1:
                        raise
                    res = sleep(min(2 ** attempt, 30))
                    if res is not None:
                        await res
            async with file_lock:
                with open(dest_part, "r+b") as f:
                    f.seek(start)
                    f.write(data)
            async with completed_lock:
                completed.add(idx)
                _write_completed(dest_part, total, chunk_size, completed)
            progress(len(data))

    await asyncio.gather(*(_one_chunk(i, s, e) for i, s, e in chunks))
