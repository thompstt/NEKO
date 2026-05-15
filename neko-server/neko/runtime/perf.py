"""Performance instrumentation for neko-server pipeline.

The ``PhaseRecorder`` collects per-phase timings inside one provider call;
the scheduler creates one per dispatch, sets it into a ``ContextVar``, and
reads it back after the provider returns. Providers wrap blocks in
``async with phase("preprocess"):`` etc., and the recorder accumulates the
elapsed time under the corresponding ``<name>_ms`` key.

``JsonlPerfHandler`` tees any log record whose ``event_type`` starts with
``perf.`` to ``<directory>/perf-YYYYMMDD.jsonl`` (UTC date), one JSON
object per line.

The whole module is import-safe: importing it has no side effects, sets
no global state, and does not require torch or CUDA.
"""
from __future__ import annotations

import contextvars
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, IO

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# PhaseRecorder
# ---------------------------------------------------------------------------


class PhaseRecorder:
    """Collects per-phase timings and provider-supplied extras for one dispatch.

    Repeat ``phase("name")`` calls accumulate into the same ``<name>_ms``
    key so per-region loops sum naturally. ``gpu_peak()`` blocks update
    ``gpu_peak_alloc_mb`` / ``gpu_peak_reserved_mb`` by taking the max
    with any value already present (so calling ``gpu_peak()`` twice records
    the overall peak across both blocks).
    """

    __slots__ = ("phases", "gpu_peak_alloc_mb", "gpu_peak_reserved_mb", "extras")

    def __init__(self) -> None:
        self.phases: dict[str, float] = {}
        self.gpu_peak_alloc_mb: float | None = None
        self.gpu_peak_reserved_mb: float | None = None
        self.extras: dict[str, Any] = {}

    def add_phase(self, name: str, elapsed_ms: float) -> None:
        key = f"{name}_ms"
        self.phases[key] = self.phases.get(key, 0.0) + elapsed_ms

    def record_gpu_peak(self, alloc_mb: float | None, reserved_mb: float | None) -> None:
        if alloc_mb is not None:
            current = self.gpu_peak_alloc_mb or 0.0
            self.gpu_peak_alloc_mb = max(current, alloc_mb)
        if reserved_mb is not None:
            current = self.gpu_peak_reserved_mb or 0.0
            self.gpu_peak_reserved_mb = max(current, reserved_mb)

    def record_extra(self, key: str, value: Any) -> None:
        self.extras[key] = value


# ---------------------------------------------------------------------------
# ContextVar plumbing
# ---------------------------------------------------------------------------


_recorder_var: contextvars.ContextVar[PhaseRecorder | None] = (
    contextvars.ContextVar("neko_perf_recorder", default=None)
)


def current_recorder() -> PhaseRecorder | None:
    """Return the recorder for the current async context, or None."""
    return _recorder_var.get()


def set_recorder(recorder: PhaseRecorder | None) -> contextvars.Token:
    """Install *recorder* in the current async context.

    Returns a token that must be passed to ``reset_recorder`` to undo.
    """
    return _recorder_var.set(recorder)


def reset_recorder(token: contextvars.Token) -> None:
    """Restore the recorder state captured by ``set_recorder``."""
    _recorder_var.reset(token)


# ---------------------------------------------------------------------------
# phase() / gpu_peak()
# ---------------------------------------------------------------------------


@asynccontextmanager
async def phase(name: str) -> AsyncIterator[None]:
    """Time the wrapped block and record it under ``<name>_ms`` on the active recorder.

    No-op when no recorder is set in the current async context.
    """
    rec = current_recorder()
    if rec is None:
        yield
        return
    start = time.perf_counter()
    try:
        yield
    finally:
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        rec.add_phase(name, elapsed_ms)


@asynccontextmanager
async def gpu_peak() -> AsyncIterator[None]:
    """Capture peak GPU memory across the wrapped block.

    No-op when no recorder is set, or when ``torch`` isn't importable, or
    when ``torch.cuda.is_available()`` is False.
    """
    rec = current_recorder()
    if rec is None:
        yield
        return

    try:
        import torch
    except ImportError:
        yield
        return

    if not torch.cuda.is_available():
        yield
        return

    torch.cuda.reset_peak_memory_stats()
    try:
        yield
    finally:
        alloc_mb = torch.cuda.max_memory_allocated() / (1024 * 1024)
        reserved_mb = torch.cuda.max_memory_reserved() / (1024 * 1024)
        rec.record_gpu_peak(alloc_mb, reserved_mb)


# ---------------------------------------------------------------------------
# new_run_id()
# ---------------------------------------------------------------------------


def new_run_id() -> str:
    """Return a short, unique pipeline-run identifier (``r_<hex8>``)."""
    return f"r_{uuid.uuid4().hex[:8]}"


# ---------------------------------------------------------------------------
# JsonlPerfHandler
# ---------------------------------------------------------------------------


def _today_utc() -> datetime:
    """Indirection so tests can monkeypatch the system date."""
    return datetime.now(timezone.utc)


# Fields copied verbatim from the LogRecord's attributes into the JSONL row.
# Anything outside this list (or that isn't on the record) is omitted.
_PERF_FIELDS: tuple[str, ...] = (
    "event_type",
    "run_id",
    "page_id",
    "stage",
    "provider",
    "role",
    "sema_wait_ms",
    "sema_hold_ms",
    "aux_fan_out_ms",
    "persist_ms",
    "stage_total_ms",
    "phases",
    "gpu",
    "extras",
    "start_ts",
    "end_ts",
    "total_ms",
    "stages",
)


class JsonlPerfHandler(logging.Handler):
    """Tees ``perf.*`` log records to a daily-rotated JSONL file under *directory*.

    The handler opens its file lazily on first matching emit. If the open
    fails, it switches to a no-op state for the rest of the process and
    emits one warning. No fsync.
    """

    def __init__(self, directory: Path) -> None:
        super().__init__(level=logging.DEBUG)
        self._directory: Path = Path(directory).expanduser()
        self._fp: IO[str] | None = None
        self._current_date: str | None = None
        self._failed: bool = False

    def emit(self, record: logging.LogRecord) -> None:
        event_type = getattr(record, "event_type", None)
        if not (isinstance(event_type, str) and event_type.startswith("perf.")):
            return
        if self._failed:
            return

        try:
            self._ensure_file_open()
            assert self._fp is not None
            payload = self._build_payload(record)
            self._fp.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self._fp.flush()
        except OSError as exc:
            self._switch_to_noop(exc)
        except Exception:  # pragma: no cover — never let logging crash the app
            self.handleError(record)

    def close(self) -> None:
        if self._fp is not None:
            try:
                self._fp.close()
            except Exception:  # pragma: no cover
                pass
            self._fp = None
        super().close()

    # -- internals ---------------------------------------------------------

    def _ensure_file_open(self) -> None:
        date_str = _today_utc().strftime("%Y%m%d")
        if self._fp is not None and self._current_date == date_str:
            return
        # Rotate or first-open.
        if self._fp is not None:
            try:
                self._fp.close()
            except Exception:  # pragma: no cover
                pass
            self._fp = None

        self._directory.mkdir(parents=True, exist_ok=True)
        path = self._directory / f"perf-{date_str}.jsonl"
        self._fp = path.open("a", encoding="utf-8")
        self._current_date = date_str

    def _build_payload(self, record: logging.LogRecord) -> dict[str, Any]:
        payload: dict[str, Any] = {"ts": time.time()}
        for key in _PERF_FIELDS:
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        return payload

    def _switch_to_noop(self, exc: BaseException) -> None:
        self._failed = True
        if self._fp is not None:
            try:
                self._fp.close()
            except Exception:  # pragma: no cover
                pass
            self._fp = None
        log.warning("Disabling perf JSONL output: %s", exc)
