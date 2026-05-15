"""Tests for neko.runtime.perf — PhaseRecorder, phase/gpu_peak ctxmgrs, JsonlPerfHandler."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import pytest

from neko.runtime.perf import (
    JsonlPerfHandler,
    PhaseRecorder,
    current_recorder,
    gpu_peak,
    new_run_id,
    phase,
    reset_recorder,
    set_recorder,
)


# ---------------------------------------------------------------------------
# PhaseRecorder + phase()
# ---------------------------------------------------------------------------


async def test_phase_records_elapsed_into_active_recorder():
    rec = PhaseRecorder()
    token = set_recorder(rec)
    try:
        async with phase("preprocess"):
            await asyncio.sleep(0.01)
    finally:
        reset_recorder(token)

    assert "preprocess_ms" in rec.phases
    assert rec.phases["preprocess_ms"] >= 9.0  # ~10ms sleep with slop


async def test_phase_accumulates_repeat_keys():
    """Per-region loops open the same phase name many times; their times must sum."""
    rec = PhaseRecorder()
    token = set_recorder(rec)
    try:
        async with phase("inference"):
            await asyncio.sleep(0.005)
        async with phase("inference"):
            await asyncio.sleep(0.005)
    finally:
        reset_recorder(token)

    assert "inference_ms" in rec.phases
    assert rec.phases["inference_ms"] >= 9.0


async def test_phase_without_recorder_is_noop():
    """Calling phase() outside a scheduler context must not crash."""
    assert current_recorder() is None
    async with phase("nope"):
        pass
    # No assertion needed — the point is no exception.


async def test_two_concurrent_recorders_do_not_cross_pollute():
    """Each task gets its own recorder via contextvars."""

    async def task(name: str, sleep_s: float) -> PhaseRecorder:
        rec = PhaseRecorder()
        token = set_recorder(rec)
        try:
            async with phase(name):
                await asyncio.sleep(sleep_s)
        finally:
            reset_recorder(token)
        return rec

    rec_a, rec_b = await asyncio.gather(
        task("preprocess", 0.01),
        task("inference", 0.005),
    )

    assert "preprocess_ms" in rec_a.phases
    assert "inference_ms" not in rec_a.phases
    assert "inference_ms" in rec_b.phases
    assert "preprocess_ms" not in rec_b.phases


async def test_record_extra_writes_to_recorder():
    rec = PhaseRecorder()
    token = set_recorder(rec)
    try:
        rec.record_extra("lama_windows", 4)
        rec.record_extra("http_ms", 312.4)
    finally:
        reset_recorder(token)

    assert rec.extras == {"lama_windows": 4, "http_ms": 312.4}


# ---------------------------------------------------------------------------
# gpu_peak()
# ---------------------------------------------------------------------------


async def test_gpu_peak_no_recorder_is_noop():
    async with gpu_peak():
        pass  # no crash


async def test_gpu_peak_without_cuda_leaves_recorder_fields_none():
    """On a CPU-only host the gpu_peak block records None peaks (no crash)."""
    rec = PhaseRecorder()
    token = set_recorder(rec)
    try:
        async with gpu_peak():
            await asyncio.sleep(0)
    finally:
        reset_recorder(token)

    # On a CUDA host these may be 0.0; on CPU-only they stay None. Either is
    # acceptable — the contract is "doesn't crash, fields remain valid."
    assert rec.gpu_peak_alloc_mb is None or isinstance(rec.gpu_peak_alloc_mb, float)
    assert rec.gpu_peak_reserved_mb is None or isinstance(rec.gpu_peak_reserved_mb, float)


# ---------------------------------------------------------------------------
# new_run_id()
# ---------------------------------------------------------------------------


def test_new_run_id_prefix_and_uniqueness():
    a = new_run_id()
    b = new_run_id()
    assert a.startswith("r_")
    assert b.startswith("r_")
    assert a != b
    assert len(a) >= 4  # r_ + at least a couple of hex chars


# ---------------------------------------------------------------------------
# JsonlPerfHandler
# ---------------------------------------------------------------------------


def _make_perf_record(event_type: str = "perf.stage", **extra) -> logging.LogRecord:
    record = logging.LogRecord(
        name="neko.pipeline.scheduler",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=event_type,
        args=None,
        exc_info=None,
    )
    record.event_type = event_type
    for k, v in extra.items():
        setattr(record, k, v)
    return record


def test_jsonl_handler_writes_perf_events_only(tmp_path):
    handler = JsonlPerfHandler(tmp_path)

    handler.emit(_make_perf_record("perf.stage", stage="detect", duration_ms=12.3))
    handler.emit(_make_perf_record("stage.complete", stage="detect"))  # non-perf — should be dropped
    handler.emit(_make_perf_record(None))  # no event_type at all — dropped

    files = list(tmp_path.glob("perf-*.jsonl"))
    assert len(files) == 1
    content = files[0].read_text(encoding="utf-8").strip().split("\n")
    assert len(content) == 1
    parsed = json.loads(content[0])
    assert parsed["event_type"] == "perf.stage"


def test_jsonl_handler_emits_known_fields(tmp_path):
    handler = JsonlPerfHandler(tmp_path)
    handler.emit(_make_perf_record(
        "perf.stage",
        run_id="r_abc",
        page_id="page_x",
        stage="detect",
        provider="rtdetr-comic",
        role="primary",
        sema_wait_ms=1.0,
        sema_hold_ms=2.0,
        aux_fan_out_ms=3.0,
        persist_ms=0.5,
        stage_total_ms=6.5,
        phases={"preprocess_ms": 1.0, "inference_ms": 1.5},
        gpu={"peak_alloc_mb": None, "peak_reserved_mb": None},
        extras={"lama_windows": 2},
    ))

    line = next(tmp_path.glob("perf-*.jsonl")).read_text(encoding="utf-8").strip()
    parsed = json.loads(line)
    assert parsed["run_id"] == "r_abc"
    assert parsed["page_id"] == "page_x"
    assert parsed["stage"] == "detect"
    assert parsed["provider"] == "rtdetr-comic"
    assert parsed["role"] == "primary"
    assert parsed["phases"] == {"preprocess_ms": 1.0, "inference_ms": 1.5}
    assert parsed["extras"] == {"lama_windows": 2}
    assert "ts" in parsed  # handler stamps emission time


def test_jsonl_handler_rotates_on_utc_date_change(tmp_path, monkeypatch):
    handler = JsonlPerfHandler(tmp_path)

    monkeypatch.setattr(
        "neko.runtime.perf._today_utc",
        lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
    )
    handler.emit(_make_perf_record("perf.stage"))

    monkeypatch.setattr(
        "neko.runtime.perf._today_utc",
        lambda: datetime(2026, 5, 15, tzinfo=timezone.utc),
    )
    handler.emit(_make_perf_record("perf.stage"))

    files = sorted(p.name for p in tmp_path.glob("perf-*.jsonl"))
    assert files == ["perf-20260514.jsonl", "perf-20260515.jsonl"]


def test_jsonl_handler_survives_open_error(tmp_path, monkeypatch, caplog):
    """If the file open fails, the handler degrades to no-op without raising."""
    handler = JsonlPerfHandler(tmp_path)

    def _explode(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "open", _explode)

    # Emit twice — second emit must not retry & crash either.
    with caplog.at_level(logging.WARNING):
        handler.emit(_make_perf_record("perf.stage"))
        handler.emit(_make_perf_record("perf.stage"))

    # No exception bubbled out. The handler should have logged a warning at least once.
    assert any("perf" in r.getMessage().lower() for r in caplog.records)
