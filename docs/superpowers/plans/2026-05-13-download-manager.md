# Download Manager Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace `huggingface_hub.hf_hub_download` with an in-house download manager: parallel ranged transfers, smooth progress, chunk-level resume across restarts, serial queue with cancel.

**Architecture:** Three new modules under `neko/runtime/`: `ranged_transfer.py` (pure HTTP), `hf_resolver.py` (HF metadata + cache layout), `download_manager.py` (queue + SSE + ensure API). Registry delegates downloads to the manager. Migration runs in five commits, each independently shippable.

**Tech Stack:** Python 3.10+, `httpx.AsyncClient` (already a dep), `huggingface_hub` (metadata only), `asyncio.Queue` + `asyncio.Semaphore`, `threading.Event` for cooperative cancel from worker thread. `httpx.MockTransport` for tests.

**Spec:** `docs/superpowers/specs/2026-05-13-download-manager-design.md`

---

## File Map

### Server — new files
- `neko-server/neko/runtime/ranged_transfer.py` — parallel ranged HTTP GETs, sidecar-based resume
- `neko-server/neko/runtime/hf_resolver.py` — HF metadata, blob path, commit (rename + symlink + ref)
- `neko-server/neko/runtime/download_manager.py` — serial queue, SSE wiring, public `ensure`/`enqueue`/`cancel`
- `neko-server/tests/test_runtime/test_ranged_transfer.py`
- `neko-server/tests/test_runtime/test_hf_resolver.py`
- `neko-server/tests/test_runtime/test_download_manager.py`

### Server — modified
- `neko-server/neko/core/enums.py` — `ModelStatus` gains `QUEUED`
- `neko-server/neko/runtime/model_registry.py` — `queue_position` field, `enqueue_download`/`cancel_download` methods; remove `download` + `_cancel_events`
- `neko-server/neko/api/config.py` — endpoints call the manager
- `neko-server/neko/main.py` — lifespan constructs `DownloadManager`, starts worker
- `neko-server/neko/providers/ocr/paddle_ocr_vl.py` — takes `DownloadManager` instead of `ModelManager`
- `neko-server/tests/test_runtime/test_model_registry.py` — drop tests now owned by `download_manager`
- `neko-server/tests/test_api/test_models_api.py` — inject fake `DownloadManager`

### Server — deleted (in Phase 5)
- `neko-server/neko/runtime/model_manager.py`
- `neko-server/tests/test_runtime/test_model_manager.py`

### Client — modified
- `NEKO/NEKO/Client/EventStream.swift` — rename `modelDownload*` → `download*`, add `downloadQueued` / `downloadStarted`
- `NEKO/NEKO/Client/ServerModels.swift` — `queuePosition: Int?` field
- `NEKO/NEKO/Views/SettingsView.swift` — Queued state badge, SSE handler updates
- `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift` — switch arm for renamed cases

---

## Phase 1 — New modules with tests (not wired)

### Task 1: `ranged_transfer.py` — happy path, sequential

**Files:**
- Create: `neko-server/neko/runtime/ranged_transfer.py`
- Test: `neko-server/tests/test_runtime/test_ranged_transfer.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_runtime/test_ranged_transfer.py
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
```

- [ ] **Step 2: Run test to verify it fails**

```bash
cd neko-server && pytest tests/test_runtime/test_ranged_transfer.py::test_fetch_happy_path -v
```
Expected: `ModuleNotFoundError: No module named 'neko.runtime.ranged_transfer'`.

- [ ] **Step 3: Write minimal implementation**

```python
# neko/runtime/ranged_transfer.py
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
```

- [ ] **Step 4: Run test to verify it passes**

```bash
pytest tests/test_runtime/test_ranged_transfer.py::test_fetch_happy_path -v
```
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/runtime/ranged_transfer.py neko-server/tests/test_runtime/test_ranged_transfer.py
git commit -m "feat(downloads): sequential ranged transfer happy path"
```

---

### Task 2: `ranged_transfer.py` — parallel chunks, out-of-order writes

**Files:**
- Modify: `neko-server/neko/runtime/ranged_transfer.py`
- Modify: `neko-server/tests/test_runtime/test_ranged_transfer.py`

- [ ] **Step 1: Add failing test for out-of-order parallel completion**

Append to `test_ranged_transfer.py`:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

```bash
pytest tests/test_runtime/test_ranged_transfer.py::test_fetch_parallel_out_of_order -v
```
Expected: TIMEOUT or sequential behavior — the sequential impl doesn't use `max_in_flight`.

- [ ] **Step 3: Update implementation to use Semaphore + gather**

Replace the body of `fetch` after the truncate call:

```python
    chunks: list[tuple[int, int]] = []
    start = 0
    while start < total:
        end = min(start + chunk_size, total) - 1
        chunks.append((start, end))
        start = end + 1

    sem = asyncio.Semaphore(max_in_flight)
    file_lock = asyncio.Lock()  # only one writer at a time to dest_part

    async def _one_chunk(start: int, end: int) -> None:
        async with sem:
            if cancel_event.is_set():
                raise DownloadCancelled()
            resp = await client.get(
                url,
                headers={"Range": f"bytes={start}-{end}", **(headers or {})},
            )
            resp.raise_for_status()
            data = resp.content
            async with file_lock:
                with open(dest_part, "r+b") as f:
                    f.seek(start)
                    f.write(data)
            progress(len(data))

    await asyncio.gather(*(_one_chunk(s, e) for s, e in chunks))
```

Add at the top of the file:

```python
import asyncio
```

- [ ] **Step 4: Run both tests**

```bash
pytest tests/test_runtime/test_ranged_transfer.py -v
```
Expected: both PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/runtime/ranged_transfer.py neko-server/tests/test_runtime/test_ranged_transfer.py
git commit -m "feat(downloads): parallel ranged fetch with file lock"
```

---

### Task 3: `ranged_transfer.py` — retry on transient errors

**Files:**
- Modify: `neko-server/neko/runtime/ranged_transfer.py`
- Modify: `neko-server/tests/test_runtime/test_ranged_transfer.py`

- [ ] **Step 1: Add failing tests**

```python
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
```

- [ ] **Step 2: Run tests, verify they fail**

```bash
pytest tests/test_runtime/test_ranged_transfer.py -v
```
Expected: both new tests fail (no retry; 503 raises HTTPStatusError immediately).

- [ ] **Step 3: Add retry logic**

Add to `ranged_transfer.py`:

```python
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
```

Change `fetch` signature to accept `_retry_sleep`:

```python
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
```

Wrap the chunk fetch in a retry loop. Replace `_one_chunk` body up through `resp.raise_for_status()` with:

```python
    async def _one_chunk(start: int, end: int) -> None:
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
                    last_exc = exc
                    if not _is_retryable(exc) or attempt == _MAX_ATTEMPTS - 1:
                        raise
                    res = sleep(min(2 ** attempt, 30))
                    if res is not None:
                        await res
            async with file_lock:
                with open(dest_part, "r+b") as f:
                    f.seek(start)
                    f.write(data)
            progress(len(data))
```

- [ ] **Step 4: Run all tests**

```bash
pytest tests/test_runtime/test_ranged_transfer.py -v
```
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/runtime/ranged_transfer.py neko-server/tests/test_runtime/test_ranged_transfer.py
git commit -m "feat(downloads): per-chunk retry with classification"
```

---

### Task 4: `ranged_transfer.py` — cancel mid-download

**Files:**
- Modify: `neko-server/tests/test_runtime/test_ranged_transfer.py`
- (No impl change — cancel was wired in Task 2)

- [ ] **Step 1: Add failing test**

```python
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
```

- [ ] **Step 2: Run, verify it passes**

```bash
pytest tests/test_runtime/test_ranged_transfer.py::test_fetch_cancel_between_chunks -v
```
Expected: PASS (the implementation already checks `cancel_event` before each chunk).

- [ ] **Step 3: Commit**

```bash
git add neko-server/tests/test_runtime/test_ranged_transfer.py
git commit -m "test(downloads): cooperative cancel between chunks"
```

---

### Task 5: `ranged_transfer.py` — sidecar resume

**Files:**
- Modify: `neko-server/neko/runtime/ranged_transfer.py`
- Modify: `neko-server/tests/test_runtime/test_ranged_transfer.py`

- [ ] **Step 1: Add failing tests**

```python
import json


async def test_fetch_resumes_from_sidecar(tmp_path: Path, payload: bytes) -> None:
    """Sidecar lists chunks 0, 2, 4 as done; only 1, 3, 5..9 are requested."""
    dest = tmp_path / "f.part"
    dest.write_bytes(b"\x00" * len(payload))
    # Backfill the "completed" chunks with their real bytes so the verify works.
    for idx in (0, 2, 4):
        s = idx * 1024
        with open(dest, "r+b") as f:
            f.seek(s)
            f.write(payload[s : s + 1024])

    sidecar = tmp_path / "f.part.progress"
    sidecar.write_text(json.dumps({
        "total": len(payload), "chunk_size": 1024, "completed": [0, 2, 4],
    }))

    requested: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        rng = request.headers["Range"]
        start = int(rng.removeprefix("bytes=").split("-")[0])
        end = int(rng.removeprefix("bytes=").split("-")[1])
        requested.append(start // 1024)
        return httpx.Response(206, content=payload[start : end + 1])

    await fetch(
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        url="https://example/file",
        dest_part=dest,
        total=len(payload),
        progress=lambda _: None,
        cancel_event=threading.Event(),
        chunk_size=1024,
        max_in_flight=10,
    )

    assert sorted(requested) == [1, 3, 5, 6, 7, 8, 9]
    assert dest.read_bytes() == payload


async def test_fetch_ignores_corrupt_sidecar(tmp_path: Path, payload: bytes) -> None:
    dest = tmp_path / "f.part"
    (tmp_path / "f.part.progress").write_text("not json{")

    def handler(request: httpx.Request) -> httpx.Response:
        rng = request.headers["Range"]
        start = int(rng.removeprefix("bytes=").split("-")[0])
        end = int(rng.removeprefix("bytes=").split("-")[1])
        return httpx.Response(206, content=payload[start : end + 1])

    await fetch(
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        url="https://example/file",
        dest_part=dest,
        total=len(payload),
        progress=lambda _: None,
        cancel_event=threading.Event(),
        chunk_size=1024,
        max_in_flight=10,
    )

    assert dest.read_bytes() == payload  # all 10 chunks fetched
```

- [ ] **Step 2: Run, verify both fail**

```bash
pytest tests/test_runtime/test_ranged_transfer.py -k sidecar -v
```
Expected: both fail (sidecar not read; corrupt one likely crashes JSON parse).

- [ ] **Step 3: Add sidecar load + write**

In `ranged_transfer.py`, add:

```python
import os
import tempfile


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
    fd, tmp_path = tempfile.mkstemp(prefix=sidecar.name, dir=sidecar.parent)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(body)
        os.replace(tmp_path, sidecar)
    except OSError:
        os.unlink(tmp_path)
        raise
```

Add `import json` at the top of the file.

Modify `fetch` to load existing progress, skip those chunks, and update sidecar after each write:

```python
    # Don't truncate if a .part already exists with the right size
    # (the bytes for already-completed chunks must be preserved).
    if dest_part.exists() and dest_part.stat().st_size == total:
        pass
    else:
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
```

In `_one_chunk`, take `(idx, start, end)`:

```python
    async def _one_chunk(idx: int, start: int, end: int) -> None:
        async with sem:
            # ... existing retry + GET + write
            async with completed_lock:
                completed.add(idx)
                _write_completed(dest_part, total, chunk_size, completed)
            progress(len(data))

    await asyncio.gather(*(_one_chunk(i, s, e) for i, s, e in chunks))
```

- [ ] **Step 4: Run all tests**

```bash
pytest tests/test_runtime/test_ranged_transfer.py -v
```
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/runtime/ranged_transfer.py neko-server/tests/test_runtime/test_ranged_transfer.py
git commit -m "feat(downloads): sidecar-based resume across restarts"
```

---

### Task 6: `ranged_transfer.py` — disk space preflight and speed EMA

**Files:**
- Modify: `neko-server/neko/runtime/ranged_transfer.py`
- Modify: `neko-server/tests/test_runtime/test_ranged_transfer.py`

- [ ] **Step 1: Add failing tests**

```python
async def test_fetch_disk_space_preflight(tmp_path: Path, monkeypatch) -> None:
    from neko.runtime.ranged_transfer import InsufficientDiskSpace

    class FakeUsage:
        total = free = used = 0
        def __init__(self, free_bytes: int):
            self.free = free_bytes

    monkeypatch.setattr(
        "neko.runtime.ranged_transfer.shutil.disk_usage",
        lambda _path: FakeUsage(1_000),  # 1 KB free
    )

    with pytest.raises(InsufficientDiskSpace):
        await fetch(
            client=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))),
            url="https://example/file",
            dest_part=tmp_path / "f.part",
            total=10_000_000,  # 10 MB needed
            progress=lambda _: None,
            cancel_event=threading.Event(),
        )


def test_speed_ema_smooths() -> None:
    from neko.runtime.ranged_transfer import SpeedEma

    ema = SpeedEma(time_constant_s=5.0)
    now = 0.0
    # 1 MB/s steady → ema converges
    for _ in range(50):
        now += 0.1
        ema.observe(bytes_added=100_000, now=now)
    assert 900_000 < ema.bps < 1_100_000
```

- [ ] **Step 2: Run, verify both fail**

```bash
pytest tests/test_runtime/test_ranged_transfer.py -k 'disk_space or speed_ema' -v
```
Expected: fail (missing imports).

- [ ] **Step 3: Add preflight + SpeedEma**

```python
import shutil


class InsufficientDiskSpace(Exception):
    pass


class SpeedEma:
    """Bytes/sec EMA with the given time constant."""

    def __init__(self, time_constant_s: float = 5.0) -> None:
        self._tc = time_constant_s
        self._bps = 0.0
        self._last: float | None = None

    def observe(self, bytes_added: int, now: float) -> None:
        if self._last is None:
            self._last = now
            return
        dt = max(now - self._last, 1e-6)
        instant = bytes_added / dt
        alpha = dt / (self._tc + dt)
        self._bps = alpha * instant + (1 - alpha) * self._bps
        self._last = now

    @property
    def bps(self) -> float:
        return self._bps
```

In `fetch`, before the truncate:

```python
    free = shutil.disk_usage(dest_part.parent).free
    if free < int(total * 1.05):
        raise InsufficientDiskSpace(
            f"Need {int(total * 1.05)} bytes ({total} + 5% headroom), have {free}",
        )
```

- [ ] **Step 4: Run tests**

```bash
pytest tests/test_runtime/test_ranged_transfer.py -v
```
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/runtime/ranged_transfer.py neko-server/tests/test_runtime/test_ranged_transfer.py
git commit -m "feat(downloads): disk preflight + speed EMA"
```

---

### Task 7: `hf_resolver.py` — resolve metadata

**Files:**
- Create: `neko-server/neko/runtime/hf_resolver.py`
- Create: `neko-server/tests/test_runtime/test_hf_resolver.py`

- [ ] **Step 1: Write failing test**

```python
# tests/test_runtime/test_hf_resolver.py
from __future__ import annotations
from pathlib import Path
from unittest.mock import patch

import pytest

from neko.runtime.hf_resolver import resolve, ResolvedFile


@pytest.fixture
def fake_metadata():
    class M:
        size = 1024
        etag = "abc123etag"
        commit_hash = "deadbeef"
        location = "https://huggingface.co/org/repo/resolve/main/file.bin"
    return M()


async def test_resolve_computes_blob_path(tmp_path: Path, fake_metadata) -> None:
    with (
        patch("neko.runtime.hf_resolver.hf_hub_url", return_value=fake_metadata.location),
        patch(
            "neko.runtime.hf_resolver.get_hf_file_metadata",
            return_value=fake_metadata,
        ),
    ):
        resolved = await resolve("org/repo", "file.bin", cache_dir=tmp_path)

    assert resolved == ResolvedFile(
        url=fake_metadata.location,
        etag="abc123etag",
        sha256=None,
        size=1024,
        blob_path=tmp_path / "models--org--repo" / "blobs" / "abc123etag",
        snapshot_path=tmp_path / "models--org--repo" / "snapshots" / "deadbeef" / "file.bin",
        commit_hash="deadbeef",
    )
```

- [ ] **Step 2: Run, verify fails**

```bash
pytest tests/test_runtime/test_hf_resolver.py -v
```
Expected: `ModuleNotFoundError: neko.runtime.hf_resolver`.

- [ ] **Step 3: Write implementation**

```python
# neko/runtime/hf_resolver.py
"""HF Hub metadata resolution and cache layout writing."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

from huggingface_hub import hf_hub_url, get_hf_file_metadata


@dataclass(frozen=True)
class ResolvedFile:
    url: str
    etag: str
    sha256: str | None
    size: int
    blob_path: Path
    snapshot_path: Path
    commit_hash: str


def _repo_dir(cache_dir: Path, repo_id: str) -> Path:
    return cache_dir / f"models--{repo_id.replace('/', '--')}"


async def resolve(repo_id: str, filename: str, cache_dir: Path) -> ResolvedFile:
    """Fetch HF metadata for (repo_id, filename) and compute the cache paths."""
    url = hf_hub_url(repo_id, filename)
    metadata = await asyncio.to_thread(get_hf_file_metadata, url)

    repo = _repo_dir(cache_dir, repo_id)
    return ResolvedFile(
        url=metadata.location,
        etag=metadata.etag,
        sha256=getattr(metadata, "sha256", None),
        size=metadata.size,
        blob_path=repo / "blobs" / metadata.etag,
        snapshot_path=repo / "snapshots" / metadata.commit_hash / filename,
        commit_hash=metadata.commit_hash,
    )
```

- [ ] **Step 4: Run, verify passes**

```bash
pytest tests/test_runtime/test_hf_resolver.py -v
```
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/runtime/hf_resolver.py neko-server/tests/test_runtime/test_hf_resolver.py
git commit -m "feat(downloads): hf_resolver.resolve for HF metadata"
```

---

### Task 8: `hf_resolver.py` — commit + is_cached

**Files:**
- Modify: `neko-server/neko/runtime/hf_resolver.py`
- Modify: `neko-server/tests/test_runtime/test_hf_resolver.py`

- [ ] **Step 1: Add failing tests**

```python
async def test_commit_writes_layout(tmp_path: Path) -> None:
    from neko.runtime.hf_resolver import commit, ResolvedFile

    blob = tmp_path / "models--org--repo" / "blobs" / "etag123"
    snap = tmp_path / "models--org--repo" / "snapshots" / "commitabc" / "file.bin"
    blob.parent.mkdir(parents=True)
    part = tmp_path / "file.bin.part"
    part.write_bytes(b"hello")

    resolved = ResolvedFile(
        url="u", etag="etag123", sha256=None, size=5,
        blob_path=blob, snapshot_path=snap, commit_hash="commitabc",
    )
    await commit(resolved, part)

    assert blob.read_bytes() == b"hello"
    assert snap.is_symlink()
    assert snap.resolve() == blob.resolve()
    refs = tmp_path / "models--org--repo" / "refs" / "main"
    assert refs.read_text() == "commitabc"
    assert not part.exists()


async def test_commit_is_idempotent(tmp_path: Path) -> None:
    from neko.runtime.hf_resolver import commit, ResolvedFile

    blob = tmp_path / "models--org--repo" / "blobs" / "e"
    snap = tmp_path / "models--org--repo" / "snapshots" / "c" / "f.bin"
    blob.parent.mkdir(parents=True)
    part = tmp_path / "f.bin.part"
    part.write_bytes(b"x")

    resolved = ResolvedFile(
        url="u", etag="e", sha256=None, size=1,
        blob_path=blob, snapshot_path=snap, commit_hash="c",
    )
    await commit(resolved, part)
    # Second call should not raise even though .part is gone.
    await commit(resolved, part)
    assert blob.read_bytes() == b"x"


def test_is_cached_true_when_blob_and_snapshot_present(tmp_path: Path) -> None:
    from neko.runtime.hf_resolver import is_cached, ResolvedFile

    blob = tmp_path / "models--org--repo" / "blobs" / "e"
    snap = tmp_path / "models--org--repo" / "snapshots" / "c" / "f.bin"
    blob.parent.mkdir(parents=True)
    snap.parent.mkdir(parents=True)
    blob.write_bytes(b"x")
    snap.symlink_to(blob)

    resolved = ResolvedFile(
        url="u", etag="e", sha256=None, size=1,
        blob_path=blob, snapshot_path=snap, commit_hash="c",
    )
    assert is_cached(resolved) is True


def test_is_cached_false_when_only_blob(tmp_path: Path) -> None:
    from neko.runtime.hf_resolver import is_cached, ResolvedFile

    blob = tmp_path / "blobs" / "e"
    blob.parent.mkdir(parents=True)
    blob.write_bytes(b"x")
    resolved = ResolvedFile(
        url="u", etag="e", sha256=None, size=1,
        blob_path=blob,
        snapshot_path=tmp_path / "snapshots" / "c" / "f.bin",
        commit_hash="c",
    )
    assert is_cached(resolved) is False
```

- [ ] **Step 2: Run, all fail**

```bash
pytest tests/test_runtime/test_hf_resolver.py -v
```
Expected: 4 fail.

- [ ] **Step 3: Implement commit and is_cached**

Append to `hf_resolver.py`:

```python
import os


async def commit(resolved: ResolvedFile, part_path: Path) -> None:
    """Move part_path to blob_path, write snapshot symlink, write refs/main."""
    if is_cached(resolved) and not part_path.exists():
        return  # idempotent: already committed

    resolved.blob_path.parent.mkdir(parents=True, exist_ok=True)
    resolved.snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    refs_dir = resolved.blob_path.parent.parent / "refs"
    refs_dir.mkdir(parents=True, exist_ok=True)

    if part_path.exists():
        os.replace(part_path, resolved.blob_path)

    if resolved.snapshot_path.is_symlink() or resolved.snapshot_path.exists():
        resolved.snapshot_path.unlink()
    rel = os.path.relpath(resolved.blob_path, resolved.snapshot_path.parent)
    resolved.snapshot_path.symlink_to(rel)

    (refs_dir / "main").write_text(resolved.commit_hash)


def is_cached(resolved: ResolvedFile) -> bool:
    return (
        resolved.blob_path.exists()
        and (resolved.snapshot_path.is_symlink() or resolved.snapshot_path.exists())
    )
```

- [ ] **Step 4: Run, verify passes**

```bash
pytest tests/test_runtime/test_hf_resolver.py -v
```
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/runtime/hf_resolver.py neko-server/tests/test_runtime/test_hf_resolver.py
git commit -m "feat(downloads): hf_resolver.commit + is_cached"
```

---

### Task 9: `download_manager.py` — serial queue with fakes

**Files:**
- Create: `neko-server/neko/runtime/download_manager.py`
- Create: `neko-server/tests/test_runtime/test_download_manager.py`

- [ ] **Step 1: Write failing test**

```python
# tests/test_runtime/test_download_manager.py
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
```

- [ ] **Step 2: Run, verify fails**

```bash
pytest tests/test_runtime/test_download_manager.py -v
```
Expected: `ModuleNotFoundError` and missing `ModelStatus.QUEUED`.

- [ ] **Step 3: Add QUEUED to enum and `queue_position` to entry**

`ModelStatus` currently lives in `neko/runtime/model_registry.py`. Add a new value:

```python
class ModelStatus(str, Enum):
    NOT_DOWNLOADED = "not_downloaded"
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    READY = "ready"
```

In the same file, add `queue_position: int | None = None` to `ModelEntry`.

- [ ] **Step 4: Write DownloadManager**

```python
# neko/runtime/download_manager.py
"""Serial download queue with SSE progress events."""
from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass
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
                    progress=lambda n, _e=entry: None,  # throttled publish wired in Task 13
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
```

- [ ] **Step 5: Run, verify passes**

```bash
pytest tests/test_runtime/test_download_manager.py::test_queue_runs_serially -v
```
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/core/enums.py neko-server/neko/runtime/download_manager.py neko-server/neko/runtime/model_registry.py neko-server/tests/test_runtime/test_download_manager.py
git commit -m "feat(downloads): serial DownloadManager with queue"
```

---

### Task 10: `download_manager.py` — cancel queued and in-flight

**Files:**
- Modify: `neko-server/tests/test_runtime/test_download_manager.py`

- [ ] **Step 1: Add failing tests**

```python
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
```

- [ ] **Step 2: Run, verify pass**

```bash
pytest tests/test_runtime/test_download_manager.py -v
```
Expected: all PASS (cancel logic already in Task 9).

- [ ] **Step 3: Commit**

```bash
git add neko-server/tests/test_runtime/test_download_manager.py
git commit -m "test(downloads): cancel for queued and in-flight entries"
```

---

### Task 11: `download_manager.py` — one bad download doesn't poison queue

**Files:**
- Modify: `neko-server/tests/test_runtime/test_download_manager.py`

- [ ] **Step 1: Add failing test**

```python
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
```

- [ ] **Step 2: Run, verify pass**

```bash
pytest tests/test_runtime/test_download_manager.py::test_bad_download_does_not_poison_queue -v
```
Expected: PASS (Task 9's `try/except` already handles this).

- [ ] **Step 3: Commit**

```bash
git add neko-server/tests/test_runtime/test_download_manager.py
git commit -m "test(downloads): failure in one entry leaves queue healthy"
```

---

### Task 12: `download_manager.py` — `ensure()` blocking API and integer-percent throttle

**Files:**
- Modify: `neko-server/neko/runtime/download_manager.py`
- Modify: `neko-server/tests/test_runtime/test_download_manager.py`

- [ ] **Step 1: Add failing tests**

```python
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
```

- [ ] **Step 2: Run, verify fails**

```bash
pytest tests/test_runtime/test_download_manager.py -k 'ensure or throttled' -v
```
Expected: fail (`ensure` not implemented; throttle not wired).

- [ ] **Step 3: Add `ensure` and progress publishing**

In `download_manager.py`, add to `DownloadManager`:

```python
    async def ensure(self, repo_id: str, filename: str) -> Path:
        resolved = await self._resolver.resolve(repo_id, filename, self._cache_dir)
        if self._resolver.is_cached(resolved):
            return resolved.blob_path

        # Find the registered entry for this (repo, file) and enqueue it.
        for entry in self._registry.list_all():
            if entry.repo_id == repo_id and filename in entry.all_files:
                target = entry
                break
        else:
            raise KeyError(f"No registered model for {repo_id}/{filename}")

        if target.status not in (ModelStatus.QUEUED, ModelStatus.DOWNLOADING):
            await self.enqueue(target)
        # Wait until status flips out of QUEUED/DOWNLOADING.
        while target.status in (ModelStatus.QUEUED, ModelStatus.DOWNLOADING):
            await asyncio.sleep(0.05)
        if target.status != ModelStatus.READY:
            raise RuntimeError(f"Download for {target.id} did not complete cleanly")
        return resolved.blob_path
```

Replace the `progress=lambda` callback in `_run_one` with a throttled callback that also tracks total downloaded across all files in the entry:

```python
        cancel_event = threading.Event()
        self._cancel_events[entry.id] = cancel_event
        total_bytes = 0
        downloaded_bytes = 0
        last_pct = -1
        start_time = time.monotonic()
        from neko.runtime.ranged_transfer import SpeedEma
        ema = SpeedEma(time_constant_s=5.0)

        async def _publish(progress_frac: float) -> None:
            await self._bus.publish("download_progress", {
                "model_id": entry.id,
                "progress": progress_frac,
                "downloaded": downloaded_bytes,
                "total": total_bytes,
                "speed_bps": ema.bps,
            })

        # First pass: resolve all files to learn total_bytes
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
                await self._resolver.commit(resolved, part)

            entry.status = ModelStatus.READY
            entry.download_progress = None
            await _publish(1.0)
            await self._bus.publish("download_complete", {"model_id": entry.id})
        except Exception as exc:
            # ... same as before
```

Replace the existing two-pass body of `_run_one`'s try-block (which had a single loop) with the version above. Keep the existing `except`/`finally`.

- [ ] **Step 4: Run all tests**

```bash
pytest tests/test_runtime/test_download_manager.py -v
```
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/runtime/download_manager.py neko-server/tests/test_runtime/test_download_manager.py
git commit -m "feat(downloads): ensure() + integer-percent SSE throttle"
```

---

### Task 13: SHA256 verification after transfer

**Files:**
- Modify: `neko-server/neko/runtime/download_manager.py`
- Modify: `neko-server/tests/test_runtime/test_download_manager.py`

- [ ] **Step 1: Add failing test**

```python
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
```

- [ ] **Step 2: Run, verify fails**

```bash
pytest tests/test_runtime/test_download_manager.py::test_sha256_mismatch_fails_download -v
```
Expected: fail (no verification).

- [ ] **Step 3: Add verification step**

In `_run_one`, after each `await self._transfer(...)` and before `await self._resolver.commit(...)`, add:

```python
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
```

- [ ] **Step 4: Run all tests**

```bash
pytest tests/test_runtime/test_download_manager.py -v
```
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/runtime/download_manager.py neko-server/tests/test_runtime/test_download_manager.py
git commit -m "feat(downloads): sha256 verification after transfer"
```

---

## Phase 2 — Wire into providers and lifespan

### Task 14: Lifespan wiring and provider migration

**Files:**
- Modify: `neko-server/neko/main.py`
- Modify: `neko-server/neko/providers/ocr/paddle_ocr_vl.py`

- [ ] **Step 1: Update PaddleOCRVLProvider to take DownloadManager**

In `paddle_ocr_vl.py`, replace the `__init__` signature and the two `ensure_model` calls:

```python
from neko.runtime.download_manager import DownloadManager  # replace ModelManager import

class PaddleOCRVLProvider(OCRProvider):
    # ...
    def __init__(self, downloads: DownloadManager | None) -> None:
        self._downloads = downloads
        # ... rest unchanged

    async def load(self, progress_callback=None) -> None:
        # ...
        _progress(0.0, "Downloading PaddleOCR-VL main model")
        model_path = await self._downloads.ensure(self.HF_REPO_MODEL, self.HF_FILE_MODEL)

        _progress(0.45, "Downloading PaddleOCR-VL mmproj")
        mmproj_path = await self._downloads.ensure(self.HF_REPO_MODEL, self.HF_FILE_MMPROJ)
        # ... rest unchanged
```

- [ ] **Step 2: Update main.py lifespan**

In `neko/main.py`, find where `ModelManager` is instantiated and `app.state.model_manager` is set. Replace with:

```python
from neko.runtime.download_manager import DownloadManager
from neko.runtime import hf_resolver, ranged_transfer

# ... inside the lifespan setup:
download_manager = DownloadManager(
    cache_dir=Path(server_config.model_cache_dir).expanduser(),
    event_bus=event_bus,
    registry=model_registry,
    resolver=hf_resolver,
    transfer=ranged_transfer.fetch,
)
await download_manager.start()
app.state.download_manager = download_manager

# Provider registration: replace ModelManager argument with download_manager
provider_registry.register(PaddleOCRVLProvider(downloads=download_manager))

# In the lifespan shutdown phase, call await download_manager.shutdown()
```

Remove the `ModelManager` import + instantiation lines.

- [ ] **Step 3: Run the OCR-relevant tests**

```bash
cd neko-server && pytest tests/ -v -k 'paddle or main or model_registry or download_manager' 2>&1 | tail -30
```
Expected: all PASS. If `test_model_manager.py` fails because `ModelManager` is gone, leave it for Task 19 (it's deleted there). For now, do `pytest --ignore=tests/test_runtime/test_model_manager.py`.

- [ ] **Step 4: Commit**

```bash
git add neko-server/neko/main.py neko-server/neko/providers/ocr/paddle_ocr_vl.py
git commit -m "feat(downloads): wire DownloadManager into lifespan + PaddleOCR"
```

---

## Phase 3 — API endpoints

### Task 15: `POST /config/models/{id}/download` calls the manager

**Files:**
- Modify: `neko-server/neko/api/config.py`
- Modify: `neko-server/neko/runtime/model_registry.py`
- Modify: `neko-server/tests/test_api/test_models_api.py`

- [ ] **Step 1: Move test helpers to a shared conftest**

Move `FakeResolver` and `FakeTransfer` from `tests/test_runtime/test_download_manager.py` into a new `tests/conftest.py` (or extend the existing one) so both runtime and API tests can use them. Update `test_download_manager.py` to import them from the conftest.

- [ ] **Step 2: Update test fixture to inject DownloadManager**

In `test_models_api.py`, change the `models_client` fixture to inject a `DownloadManager` with the fake resolver and transfer.

```python
from neko.runtime.download_manager import DownloadManager
# ... reuse FakeResolver, FakeTransfer from the manager test module

@pytest.fixture
async def models_client(tmp_path):
    app = FastAPI()
    app.include_router(config_router)

    event_bus = EventBus()
    registry = ModelRegistry(cache_dir=tmp_path)
    registry.add(
        repo_id="ogkalu/comic-text-and-bubble-detector",
        filename="detector.onnx",
        stage="detect",
        builtin=True,
    )

    mgr = DownloadManager(
        cache_dir=tmp_path, event_bus=event_bus, registry=registry,
        resolver=FakeResolver(tmp_path),
        transfer=FakeTransfer().fetch,
    )
    await mgr.start()

    app.state.event_bus = event_bus
    app.state.model_registry = registry
    app.state.download_manager = mgr
    app.state.config = type("C", (), {
        "host": "0.0.0.0", "port": 8080, "active_providers": {},
    })()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    await mgr.shutdown()
```

Add a test for the new response shape:

```python
class TestDownloadModel:
    async def test_download_returns_queue_position(self, models_client):
        resp = await models_client.post(
            "/config/models/ogkalu-comic-text-and-bubble-detector/download"
        )
        assert resp.status_code == 202
        body = resp.json()
        assert body["status"] == "queued"
        assert body["position"] == 0
```

- [ ] **Step 3: Run, verify fails**

```bash
pytest tests/test_api/test_models_api.py::TestDownloadModel::test_download_returns_queue_position -v
```
Expected: fail — endpoint still returns old shape.

- [ ] **Step 4: Update endpoint**

In `api/config.py`, replace the download endpoint:

```python
@config_router.post("/config/models/{model_id}/download")
async def download_model(model_id: str, request: Request,
                         registry: ModelRegistry = Depends(get_model_registry)):
    try:
        entry = registry.get(model_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found")

    if entry.status in (ModelStatus.READY, ModelStatus.DOWNLOADING, ModelStatus.QUEUED):
        raise HTTPException(status_code=409, detail=f"Model is already {entry.status.value}")

    mgr = request.app.state.download_manager
    position = await mgr.enqueue(entry)
    return JSONResponse(
        status_code=status.HTTP_202_ACCEPTED,
        content={"status": "queued", "position": position, "model_id": model_id},
    )
```

Remove the dependency on `model_manager` and the `registry.download(...)` call.

- [ ] **Step 5: Run all API tests**

```bash
pytest tests/test_api/test_models_api.py -v
```
Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/api/config.py neko-server/tests/test_api/test_models_api.py neko-server/tests/conftest.py
git commit -m "feat(downloads): API enqueues via DownloadManager, returns queue position"
```

---

### Task 16: Cancel endpoint works for QUEUED and DOWNLOADING

**Files:**
- Modify: `neko-server/neko/api/config.py`
- Modify: `neko-server/tests/test_api/test_models_api.py`

- [ ] **Step 1: Add failing test**

```python
class TestCancelDownload:
    async def test_cancel_queued_returns_200(self, models_client):
        # Trigger download first
        await models_client.post(
            "/config/models/ogkalu-comic-text-and-bubble-detector/download"
        )
        resp = await models_client.post(
            "/config/models/ogkalu-comic-text-and-bubble-detector/download/cancel"
        )
        assert resp.status_code == 200
```

- [ ] **Step 2: Run, verify fails**

```bash
pytest tests/test_api/test_models_api.py::TestCancelDownload::test_cancel_queued_returns_200 -v
```
Expected: fail — endpoint currently returns 409 unless DOWNLOADING.

- [ ] **Step 3: Update endpoint**

```python
@config_router.post("/config/models/{model_id}/download/cancel")
async def cancel_model_download(model_id: str, request: Request,
                                 registry: ModelRegistry = Depends(get_model_registry)):
    try:
        registry.get(model_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found")
    mgr = request.app.state.download_manager
    if not mgr.cancel(model_id):
        raise HTTPException(
            status_code=409,
            detail=f"Model '{model_id}' is not currently queued or downloading",
        )
    return {"status": "cancelling", "model_id": model_id}
```

- [ ] **Step 4: Run all API tests**

```bash
pytest tests/test_api/test_models_api.py -v
```
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/api/config.py neko-server/tests/test_api/test_models_api.py
git commit -m "feat(downloads): cancel endpoint accepts queued state"
```

---

## Phase 4 — Client updates

### Task 17: `ServerModelInfo.queuePosition` and `EventStream` rename

**Files:**
- Modify: `NEKO/NEKO/Client/ServerModels.swift`
- Modify: `NEKO/NEKO/Client/EventStream.swift`

- [ ] **Step 1: Add `queuePosition` to ServerModelInfo**

In `ServerModels.swift`, add to the struct:

```swift
    let queuePosition: Int?

    enum CodingKeys: String, CodingKey {
        // existing keys...
        case queuePosition = "queue_position"
        // existing keys...
    }
```

In the custom decoder, add (before the `extraFiles` line):

```swift
        queuePosition = try? c.decode(Int.self, forKey: .queuePosition)
```

In the explicit member init and in `with(...)`, include the field (default `nil`).

- [ ] **Step 2: Rename SSE cases**

In `EventStream.swift`, rename the cases:

```swift
    case downloadQueued(modelId: String, position: Int)
    case downloadStarted(modelId: String)
    case downloadProgress(modelId: String, progress: Float, downloaded: Int, total: Int, speedBps: Double)
    case downloadComplete(modelId: String)
    case downloadCancelled(modelId: String)
    case downloadError(modelId: String, error: String)
```

Update the parser to read the new event-type strings and payload shape:

```swift
case "download_queued":
    guard let modelId = dict["model_id"] as? String,
          let position = dict["position"] as? Int else { return nil }
    return .downloadQueued(modelId: modelId, position: position)

case "download_started":
    guard let modelId = dict["model_id"] as? String else { return nil }
    return .downloadStarted(modelId: modelId)

case "download_progress":
    guard let modelId = dict["model_id"] as? String,
          let progress = dict["progress"] as? Double else { return nil }
    let downloaded = dict["downloaded"] as? Int ?? 0
    let total = dict["total"] as? Int ?? 0
    let speed = dict["speed_bps"] as? Double ?? 0
    return .downloadProgress(modelId: modelId, progress: Float(progress),
                              downloaded: downloaded, total: total, speedBps: speed)

case "download_complete":
    guard let modelId = dict["model_id"] as? String else { return nil }
    return .downloadComplete(modelId: modelId)

case "download_cancelled":
    guard let modelId = dict["model_id"] as? String else { return nil }
    return .downloadCancelled(modelId: modelId)

case "download_error":
    guard let modelId = dict["model_id"] as? String,
          let error = dict["error"] as? String else { return nil }
    return .downloadError(modelId: modelId, error: error)
```

Delete the old `model_download_*` and `model_load_error` cases.

- [ ] **Step 3: Build the project**

```bash
cd /Users/thompson/Desktop/game && xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO build 2>&1 | tail -5
```
Expected: build fails — `WorkspaceViewModel` and `SettingsView` still reference the old case names. Next two tasks fix those.

- [ ] **Step 4: Commit**

```bash
git add NEKO/NEKO/Client/ServerModels.swift NEKO/NEKO/Client/EventStream.swift
git commit -m "feat(downloads): new SSE event names + queuePosition field"
```

---

### Task 18: SettingsView queued state and updated SSE handler

**Files:**
- Modify: `NEKO/NEKO/Views/SettingsView.swift`

- [ ] **Step 1: Add Queued status badge**

In `statusBadge`, add a case before `default`:

```swift
case "queued":
    let pos = model.queuePosition.map { " (#\($0))" } ?? ""
    Text("Queued\(pos)")
        .font(.caption2.bold())
        .foregroundStyle(.orange)
```

- [ ] **Step 2: Add cancel button for queued state**

In `actionButton`, fold `"queued"` into the `"downloading"` branch:

```swift
case "downloading", "queued":
    Button(role: .destructive) {
        triggerCancel(model.id)
    } label: {
        Image(systemName: "xmark.circle.fill")
            .foregroundStyle(.red)
    }
    .buttonStyle(.borderless)
    .controlSize(.small)
    .help("Cancel download (partial bytes are kept for resume)")
```

- [ ] **Step 3: Update SSE consumer for renamed cases**

In `startEventStream`, replace the switch body:

```swift
switch event {
case .downloadQueued(let modelId, let position):
    await MainActor.run { applyQueued(modelId: modelId, position: position) }
case .downloadStarted(let modelId):
    await MainActor.run { applyStarted(modelId: modelId) }
case .downloadProgress(let modelId, let progress, _, _, _):
    await MainActor.run { applyProgress(modelId: modelId, progress: Double(progress)) }
case .downloadComplete, .downloadCancelled, .downloadError:
    fetchModels()
default:
    break
}
```

Add the two new helpers:

```swift
private func applyQueued(modelId: String, position: Int) {
    guard let idx = models.firstIndex(where: { $0.id == modelId }) else { return }
    let existing = models[idx]
    models[idx] = existing.with(status: "queued", downloadProgress: nil, queuePosition: position)
}

private func applyStarted(modelId: String) {
    guard let idx = models.firstIndex(where: { $0.id == modelId }) else { return }
    let existing = models[idx]
    models[idx] = existing.with(status: "downloading", downloadProgress: 0, queuePosition: nil)
}
```

Update `with(...)` in `ServerModels.swift` to accept `queuePosition`:

```swift
func with(status: String, downloadProgress: Double?, queuePosition: Int? = nil) -> ServerModelInfo {
    ServerModelInfo(
        id: id, repoId: repoId, filename: filename, stage: stage,
        builtin: builtin, status: status, downloadProgress: downloadProgress,
        extraFiles: extraFiles, queuePosition: queuePosition,
    )
}
```

Update the explicit initializer signature accordingly.

- [ ] **Step 4: Build**

```bash
xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO build 2>&1 | tail -5
```
Expected: still fails — `WorkspaceViewModel` not yet updated. Next task fixes it.

- [ ] **Step 5: Commit**

```bash
git add NEKO/NEKO/Views/SettingsView.swift NEKO/NEKO/Client/ServerModels.swift
git commit -m "feat(downloads): Queued status + cancel-from-queued in Settings"
```

---

### Task 19: WorkspaceViewModel switch arm and build green

**Files:**
- Modify: `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift`

- [ ] **Step 1: Update the handleEvent switch**

Replace the existing `case .modelDownload*` arm and the `case .modelLoadError` arm with:

```swift
case .downloadQueued, .downloadStarted, .downloadProgress,
     .downloadComplete, .downloadCancelled, .downloadError:
    break

case .modelLoadError(let stage, let provider, let error):
    loadingStages.remove(stage)
    isProcessing = false
    errorMessage = "Failed to load \(provider) for \(stage): \(error)"
```

(`modelLoadError` is unrelated to the download manager and stays.)

- [ ] **Step 2: Build**

```bash
xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO build 2>&1 | tail -5
```
Expected: BUILD SUCCEEDED.

- [ ] **Step 3: Commit**

```bash
git add NEKO/NEKO/ViewModels/WorkspaceViewModel.swift
git commit -m "feat(downloads): handle renamed SSE cases in WorkspaceViewModel"
```

---

## Phase 5 — Cleanup

### Task 20: Delete `model_manager.py`, old SSE event types, dead tests

**Files:**
- Delete: `neko-server/neko/runtime/model_manager.py`
- Delete: `neko-server/tests/test_runtime/test_model_manager.py`
- Modify: `neko-server/neko/runtime/model_registry.py` (remove `download`, `_cancel_events`, `cancel`)
- Modify: `neko-server/tests/test_runtime/test_model_registry.py` (drop tests for removed code)
- Modify: `neko-server/neko/api/dependencies.py` (drop `model_manager` if exposed)

- [ ] **Step 1: Delete files**

```bash
rm neko-server/neko/runtime/model_manager.py
rm neko-server/tests/test_runtime/test_model_manager.py
```

- [ ] **Step 2: Remove `ModelRegistry.download` and `_cancel_events`**

In `neko/runtime/model_registry.py`, delete:
- The `_cancel_events: dict[str, threading.Event]` attribute and its initialization in `__init__`.
- The entire `async def download(...)` method.
- The `def cancel(...)` method.
- The `class DownloadCancelled(Exception)` if present (it lives in `ranged_transfer.py` now).
- The `import threading` line if no other use remains.

Keep `add`, `get`, `remove`, `list_all`, `uncache`. Add wrapper methods:

```python
    def enqueue_download(self, model_id: str, manager: "DownloadManager") -> int:
        entry = self.get(model_id)
        if entry.status in (ModelStatus.READY, ModelStatus.DOWNLOADING, ModelStatus.QUEUED):
            raise ValueError(f"Model '{model_id}' is already {entry.status.value}")
        # Caller is responsible for awaiting manager.enqueue(entry); this
        # method is here only for symmetry / future hooks.
        return -1  # placeholder; API endpoint awaits manager directly
```

Actually drop the wrapper — `api/config.py` already calls `mgr.enqueue(entry)` directly. Keep the registry purely as a data store + status holder.

- [ ] **Step 3: Drop registry tests that exercised the removed methods**

In `tests/test_runtime/test_model_registry.py`, delete tests whose names start with:
- `test_download_*`
- `test_cancel_*`
- The `TestModelRegistryDownload` and `TestModelRegistryCancel` classes wholesale.

These behaviors are now covered by `test_download_manager.py`.

- [ ] **Step 4: Run the full server test suite**

```bash
cd neko-server && pytest -q 2>&1 | tail -10
```
Expected: all tests pass. Count should be near the prior 362 minus removed registry tests plus new `ranged_transfer`/`hf_resolver`/`download_manager` tests.

- [ ] **Step 5: Final Xcode build**

```bash
cd /Users/thompson/Desktop/game && xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO build 2>&1 | tail -3
```
Expected: BUILD SUCCEEDED.

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "refactor(downloads): delete ModelManager, old SSE events, dead tests"
```

---

## Acceptance criteria

After all tasks complete:

1. `pytest -q` in `neko-server/` passes (target: ~370 tests).
2. `xcodebuild ... build` succeeds with no warnings introduced by these changes.
3. Manual smoke test:
   - Quit any running NEKO, launch fresh from Xcode.
   - In Settings → Models, click Download on PaddleOCR-VL (or any registered model). Status flips to "Queued" briefly, then "Downloading" with a smooth progress bar.
   - Click the red cancel button mid-download. Status returns to "Not Downloaded" within ~5 seconds. The `.part` and `.part.progress` files exist on disk under `~/.neko/models/models--PaddlePaddle--PaddleOCR-VL-1.5-GGUF/blobs/`.
   - Click Download again. Resume picks up; progress jumps to roughly where it left off, then continues.
   - Click Download on a second model while the first is still going. The second shows "Queued (#0)" until the first completes, then starts.
   - No `GET /config/models` polling visible in the server console — only `GET /events` once at app launch and `GET /config/models` on appear/refresh/post-terminal-event.
