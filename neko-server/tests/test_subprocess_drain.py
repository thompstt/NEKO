"""Tests for the llama-server subprocess drain task."""
from __future__ import annotations

import asyncio
import logging
import sys

import pytest

from neko.providers.ocr.paddle_ocr_vl import _drain_subprocess


@pytest.mark.asyncio
async def test_drain_subprocess_logs_each_line(caplog):
    # Spawn a tiny python subprocess that writes three lines and exits.
    script = "import sys; [print(f'line-{i}', flush=True) for i in range(3)]"
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-c", script,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )

    with caplog.at_level(logging.DEBUG, logger="neko.subprocess.test-label"):
        drain = asyncio.create_task(_drain_subprocess(proc, label="test-label"))
        await proc.wait()
        await drain

    messages = [r.getMessage() for r in caplog.records if r.name == "neko.subprocess.test-label"]
    assert any("line-0" in m for m in messages)
    assert any("line-1" in m for m in messages)
    assert any("line-2" in m for m in messages)


@pytest.mark.asyncio
async def test_drain_subprocess_handles_partial_lines():
    # A subprocess that writes without a trailing newline must still drain
    # eventually when the pipe closes.
    script = "import sys; sys.stdout.write('partial-no-newline'); sys.stdout.flush()"
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-c", script,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    drain = asyncio.create_task(_drain_subprocess(proc, label="partial-test"))
    await proc.wait()
    # Should finish without hanging once the pipe closes.
    await asyncio.wait_for(drain, timeout=2.0)
