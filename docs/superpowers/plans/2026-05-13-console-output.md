# Console Output & `neko serve` CLI — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace uvicorn's stock console output with a Rich-styled startup banner + scrolling event log, wrapped behind a `neko serve` CLI command with a `--verbose` flag.

**Architecture:** New `neko/cli.py` (argparse entrypoint) and `neko/console.py` (Rich handler + formatters + banner) form a thin observer layer over the existing pipeline. Pipeline code emits structured `log.info(..., extra={...})` calls; the Rich handler renders them as column-aligned event lines. The `EventBus` SSE channel is untouched — two parallel channels for two audiences.

**Tech Stack:** Python 3.11+, FastAPI, uvicorn, `rich>=13` (new), pytest.

**Spec:** `docs/superpowers/specs/2026-05-13-console-output-design.md`

---

## File Map

### Server (added)
- `neko-server/neko/cli.py` — argparse `neko serve` entrypoint
- `neko-server/neko/console.py` — Rich handler, banner, shutdown line, event formatters
- `neko-server/tests/test_console.py` — formatter unit tests
- `neko-server/tests/test_cli.py` — argparse smoke test

### Server (modified)
- `neko-server/pyproject.toml` — add `rich>=13` dep, register `neko` CLI script
- `neko-server/neko/main.py` — delete the `if __name__ == "__main__"` block at the bottom
- `neko-server/neko/runtime/registry.py` — add `log.info` at model-loading state transitions
- `neko-server/neko/pipeline/scheduler.py` — add timing + `log.info` for stage and page completion
- `neko-server/neko/providers/ocr/paddle_ocr_vl.py` — pipe + drain subprocess output
- `neko-server/README.md` — replace `uvicorn ...` invocation with `neko serve --reload`

### Client
No changes.

---

## Task 1: Add `rich` dep and register the `neko` CLI script

**Files:**
- Modify: `neko-server/pyproject.toml`
- Create: `neko-server/neko/cli.py` (placeholder)

- [ ] **Step 1: Add `rich` to dependencies**

Edit `neko-server/pyproject.toml`. Insert `rich>=13` in the `dependencies` list, alphabetically after `python-multipart`:

```toml
dependencies = [
    "fastapi>=0.115",
    "uvicorn[standard]>=0.30",
    "pydantic>=2.0",
    "pydantic-settings>=2.0",
    "python-multipart",
    "rich>=13",
    "sse-starlette>=2.0",
    "huggingface-hub>=0.20",
    "numpy<2",
    "opencv-python-headless",
    "torch>=2.0",
    "safetensors",
    "llama-cpp-python[server]",
    "httpx>=0.27",
    "onnxruntime>=1.17",
    "Pillow",
    "tomli-w",
]
```

- [ ] **Step 2: Register the `neko` script entry point**

In the same file, add a `[project.scripts]` table after `[project.optional-dependencies]`:

```toml
[project.scripts]
neko = "neko.cli:main"
```

- [ ] **Step 3: Create a placeholder `cli.py`**

Create `neko-server/neko/cli.py`:

```python
"""neko CLI entrypoint. See `neko serve --help`."""
from __future__ import annotations


def main() -> None:
    print("neko cli — implementation pending")


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Reinstall the package and verify**

Run: `cd neko-server && pip install -e ".[dev]"`
Then: `neko`

Expected: prints `neko cli — implementation pending` and exits 0.

- [ ] **Step 5: Commit**

```bash
git add neko-server/pyproject.toml neko-server/neko/cli.py
git commit -m "build(neko-server): register neko CLI entrypoint, add rich dep"
```

---

## Task 2: Console formatters (pure functions, TDD)

**Files:**
- Create: `neko-server/neko/console.py`
- Test: `neko-server/tests/test_console.py`

- [ ] **Step 1: Write the failing tests**

Create `neko-server/tests/test_console.py`:

```python
"""Tests for neko.console pure formatter functions."""
from neko.console import format_duration, truncate_page_id, icon_for


def test_format_duration_under_one_second():
    assert format_duration(0.142) == "142 ms"
    assert format_duration(0.999) == "999 ms"


def test_format_duration_seconds_one_decimal():
    assert format_duration(1.0) == "1.0 s"
    assert format_duration(6.04) == "6.0 s"
    assert format_duration(99.9) == "99.9 s"


def test_format_duration_large_seconds_no_decimal():
    assert format_duration(100.0) == "100 s"
    assert format_duration(412.5) == "412 s"


def test_truncate_page_id_long():
    assert truncate_page_id("page_a83fbc12-9999-aaaa-bbbb-ccccdddd") == "page_a83f"


def test_truncate_page_id_already_short():
    assert truncate_page_id("page_a83f") == "page_a83f"


def test_truncate_page_id_no_prefix():
    # IDs without the "page_" prefix still get first-8-char truncation
    assert truncate_page_id("abc123def456ghi") == "abc123de"


def test_icon_for_request():
    assert icon_for("request") == "→"


def test_icon_for_stage_complete():
    assert icon_for("stage.complete") == "▶"


def test_icon_for_page_complete():
    assert icon_for("page.complete") == "✓"


def test_icon_for_model_loaded():
    assert icon_for("model_loaded") == "●"


def test_icon_for_model_loading():
    assert icon_for("model_loading") == "○"


def test_icon_for_error():
    assert icon_for("error") == "✗"


def test_icon_for_unknown_returns_dot():
    assert icon_for("anything-else") == "·"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd neko-server && pytest tests/test_console.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'neko.console'`

- [ ] **Step 3: Implement formatters**

Create `neko-server/neko/console.py`:

```python
"""Rich-backed console output for neko-server.

Layered as:
  - pure formatter helpers (format_duration, truncate_page_id, icon_for)
  - NekoRichHandler: logging.Handler that renders structured log records
  - install_logging(verbose): configure root logger to use NekoRichHandler
  - print_banner / print_shutdown: one-shot top/bottom-of-session output
"""
from __future__ import annotations


# ---------------------------------------------------------------------------
# Pure formatters
# ---------------------------------------------------------------------------


_ICONS: dict[str, str] = {
    "request": "→",
    "stage.complete": "▶",
    "page.complete": "✓",
    "model_loaded": "●",
    "model_loading": "○",
    "loading_progress": "○",
    "error": "✗",
}


def icon_for(event_type: str) -> str:
    """Return the single-character icon for *event_type*, or `·` if unknown."""
    return _ICONS.get(event_type, "·")


def format_duration(seconds: float) -> str:
    """Render a duration as `<n> ms`, `<n.n> s`, or `<n> s` for >= 100s."""
    if seconds < 1.0:
        return f"{int(round(seconds * 1000))} ms"
    if seconds < 100.0:
        return f"{seconds:.1f} s"
    return f"{int(round(seconds))} s"


def truncate_page_id(page_id: str) -> str:
    """Show the first 8 characters of the ID (after any `page_` prefix)."""
    if page_id.startswith("page_"):
        return "page_" + page_id[len("page_"):][:4]
    return page_id[:8]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd neko-server && pytest tests/test_console.py -v`
Expected: 10 passed.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/console.py neko-server/tests/test_console.py
git commit -m "feat(neko-server): pure formatters for console output"
```

---

## Task 3: Rich handler with verbosity filtering

**Files:**
- Modify: `neko-server/neko/console.py`
- Modify: `neko-server/tests/test_console.py`

- [ ] **Step 1: Add failing tests for `install_logging` and handler routing**

Append to `neko-server/tests/test_console.py`:

```python
import io
import logging
import pytest

from neko.console import install_logging, NekoRichHandler


@pytest.fixture(autouse=True)
def _reset_root_logger():
    """Save and restore root logger state across tests."""
    root = logging.getLogger()
    saved_handlers = list(root.handlers)
    saved_level = root.level
    yield
    root.handlers = saved_handlers
    root.setLevel(saved_level)


def _capture_console_output(verbose: bool) -> io.StringIO:
    """Install logging with a buffer-backed handler and return the buffer."""
    buf = io.StringIO()
    install_logging(verbose=verbose, file=buf, force_terminal=False)
    return buf


def test_install_logging_replaces_root_handlers():
    buf = _capture_console_output(verbose=False)
    root = logging.getLogger()
    assert len(root.handlers) == 1
    assert isinstance(root.handlers[0], NekoRichHandler)


def test_default_mode_hides_debug():
    buf = _capture_console_output(verbose=False)
    log = logging.getLogger("neko.test")
    log.debug("hidden in default mode")
    output = buf.getvalue()
    assert "hidden in default mode" not in output


def test_verbose_mode_shows_debug():
    buf = _capture_console_output(verbose=True)
    log = logging.getLogger("neko.test")
    log.debug("visible in verbose mode")
    output = buf.getvalue()
    assert "visible in verbose mode" in output


def test_stage_complete_record_renders_icon_and_columns():
    buf = _capture_console_output(verbose=False)
    log = logging.getLogger("neko.pipeline.scheduler")
    log.info(
        "stage.complete",
        extra={
            "event_type": "stage.complete",
            "stage": "detect",
            "page_id": "page_a83fbc12-9999",
            "duration_ms": 142,
            "detail": "9 regions",
        },
    )
    output = buf.getvalue()
    assert "▶" in output
    assert "DETECT" in output
    assert "page_a83f" in output
    assert "142 ms" in output
    assert "9 regions" in output


def test_page_complete_record_renders():
    buf = _capture_console_output(verbose=False)
    log = logging.getLogger("neko.pipeline.scheduler")
    log.info(
        "page.complete",
        extra={
            "event_type": "page.complete",
            "page_id": "page_a83fbc12",
            "duration_ms": 6000,
        },
    )
    output = buf.getvalue()
    assert "✓" in output
    assert "page_a83f" in output
    assert "6.0 s" in output


def test_uvicorn_access_get_hidden_in_default():
    buf = _capture_console_output(verbose=False)
    log = logging.getLogger("uvicorn.access")
    log.info('127.0.0.1:54321 - "GET /events HTTP/1.1" 200')
    assert buf.getvalue() == ""


def test_uvicorn_access_post_shown_in_default():
    buf = _capture_console_output(verbose=False)
    log = logging.getLogger("uvicorn.access")
    log.info('127.0.0.1:54321 - "POST /pages HTTP/1.1" 201')
    output = buf.getvalue()
    assert "POST" in output and "/pages" in output


def test_sse_routes_hidden_in_verbose_too():
    buf = _capture_console_output(verbose=True)
    log = logging.getLogger("uvicorn.access")
    log.info('127.0.0.1:54321 - "GET /events HTTP/1.1" 200')
    assert "/events" not in buf.getvalue()


def test_error_record_renders_one_line_default():
    buf = _capture_console_output(verbose=False)
    log = logging.getLogger("neko.test")
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        log.exception("operation failed")
    output = buf.getvalue()
    assert "✗" in output
    assert "RuntimeError" in output
    assert "boom" in output
    # Default mode: no full traceback panel
    assert "Traceback" not in output
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd neko-server && pytest tests/test_console.py -v -k "install_logging or hides_debug or shows_debug or stage_complete or page_complete or uvicorn or sse or error_record"`
Expected: FAIL — `install_logging` / `NekoRichHandler` not defined.

- [ ] **Step 3: Implement handler and install function**

Append to `neko-server/neko/console.py`:

```python
import logging
import re
from typing import IO

from rich.console import Console
from rich.text import Text
from rich.traceback import Traceback


# Routes that spam access logs at high volume — always suppressed.
_NOISY_ACCESS_PATTERNS = (
    re.compile(r'"GET /events'),
    re.compile(r'"GET /pages/[^/]+/status'),
)

_ACCESS_LINE_RE = re.compile(
    r'"(?P<method>GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS) (?P<path>[^"\s]+) HTTP/[\d.]+" (?P<status>\d+)'
)

_WRITE_METHODS = {"POST", "PUT", "DELETE", "PATCH"}


def _icon_color(event_type: str) -> str:
    return {
        "request": "cyan",
        "stage.complete": "blue",
        "page.complete": "green",
        "model_loaded": "green",
        "model_loading": "yellow",
        "loading_progress": "yellow",
        "error": "red",
    }.get(event_type, "white")


class NekoRichHandler(logging.Handler):
    """Routes log records to a Rich console with column-aligned formatting.

    Records carrying ``extra={"event_type": ..., ...}`` render as event lines
    (icon + columns). Records from ``uvicorn.access`` are parsed and filtered.
    Everything else falls back to a plain ``LEVEL · logger · message`` line.
    """

    def __init__(
        self,
        verbose: bool,
        console: Console,
    ) -> None:
        super().__init__()
        self.verbose = verbose
        self.console = console

    # -- main entry --------------------------------------------------------

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self._render(record)
            if line is None:
                return
            self.console.print(line)
            if record.exc_info:
                self._render_exception(record)
        except Exception:  # pragma: no cover — never crash the app for a log
            self.handleError(record)

    # -- routing -----------------------------------------------------------

    def _render(self, record: logging.LogRecord) -> Text | None:
        if record.name == "uvicorn.access":
            return self._render_access(record)

        event_type = getattr(record, "event_type", None)
        if event_type:
            return self._render_event(record, event_type)

        if record.levelno >= logging.ERROR or record.exc_info:
            return self._render_error_summary(record)

        # Plain log line.
        return self._render_plain(record)

    # -- event renderers ---------------------------------------------------

    def _render_event(self, record: logging.LogRecord, event_type: str) -> Text:
        icon = icon_for(event_type)
        color = _icon_color(event_type)

        if event_type == "stage.complete":
            return self._compose_columns(
                icon, color,
                type_col=getattr(record, "stage", "?").upper(),
                subject=truncate_page_id(getattr(record, "page_id", "")),
                duration=format_duration(getattr(record, "duration_ms", 0) / 1000.0),
                detail=getattr(record, "detail", ""),
            )

        if event_type == "page.complete":
            return self._compose_columns(
                icon, color,
                type_col="",
                subject=truncate_page_id(getattr(record, "page_id", "")) + " complete",
                duration=format_duration(getattr(record, "duration_ms", 0) / 1000.0) + " total",
                detail="",
            )

        if event_type in ("model_loading", "model_loaded"):
            verb = "loading" if event_type == "model_loading" else "loaded "
            duration = ""
            if event_type == "model_loaded":
                duration = format_duration(getattr(record, "duration_ms", 0) / 1000.0)
            return self._compose_columns(
                icon, color,
                type_col=verb,
                subject=getattr(record, "provider", "?"),
                duration=duration,
                detail="",
            )

        if event_type == "loading_progress":
            frac = float(getattr(record, "frac", 0.0))
            bar = "█" * int(frac * 12) + "░" * (12 - int(frac * 12))
            return self._compose_columns(
                icon, color,
                type_col="loading",
                subject=getattr(record, "provider", "?"),
                duration=bar,
                detail=f"{int(frac * 100)}%",
            )

        # Unknown event_type — fall back to plain
        return self._render_plain(record)

    def _render_access(self, record: logging.LogRecord) -> Text | None:
        message = record.getMessage()
        for pattern in _NOISY_ACCESS_PATTERNS:
            if pattern.search(message):
                return None

        match = _ACCESS_LINE_RE.search(message)
        if not match:
            return None

        method = match.group("method")
        path = match.group("path")
        status = match.group("status")

        if not self.verbose and method not in _WRITE_METHODS:
            return None

        return self._compose_columns(
            icon="→", icon_color="cyan",
            type_col=method,
            subject=path,
            duration=status,
            detail="",
        )

    def _render_error_summary(self, record: logging.LogRecord) -> Text:
        text = Text()
        text.append("✗  ", style="red")
        text.append(f"{record.name.split('.')[-1]} · ", style="dim")
        text.append(record.getMessage())
        if record.exc_info:
            exc_type, exc_value, _ = record.exc_info
            text.append("\n   ")
            text.append(f"{exc_type.__name__}: {exc_value}", style="red")
            # last frame
            tb = record.exc_info[2]
            while tb and tb.tb_next:
                tb = tb.tb_next
            if tb:
                frame = tb.tb_frame
                text.append("\n   ")
                text.append(f"{frame.f_code.co_filename}:{tb.tb_lineno}", style="dim")
        return text

    def _render_plain(self, record: logging.LogRecord) -> Text:
        text = Text()
        text.append(f"{record.levelname:<5} ", style="dim")
        text.append(f"{record.name} · ", style="dim")
        text.append(record.getMessage())
        return text

    def _render_exception(self, record: logging.LogRecord) -> None:
        if not self.verbose:
            return  # one-line summary already rendered above
        tb = Traceback.from_exception(
            *record.exc_info,
            show_locals=False,
            width=self.console.width,
        )
        self.console.print(tb)

    # -- column composer ---------------------------------------------------

    def _compose_columns(
        self,
        icon: str,
        icon_color: str,
        type_col: str,
        subject: str,
        duration: str,
        detail: str,
    ) -> Text:
        text = Text()
        text.append(f"{icon}  ", style=icon_color)
        text.append(f"{type_col:<10}  ")
        text.append(f"{subject:<20}  ")
        text.append(f"{duration:<8}", style="dim")
        if detail:
            text.append(f"  {detail}")
        return text


# ---------------------------------------------------------------------------
# install_logging
# ---------------------------------------------------------------------------


_LIBRARY_LOGGERS_DEFAULT = {
    "httpx": logging.WARNING,
    "httpcore": logging.WARNING,
    "huggingface_hub": logging.WARNING,
    "urllib3": logging.WARNING,
}
_LIBRARY_LOGGERS_VERBOSE = {
    "httpx": logging.INFO,
    "httpcore": logging.INFO,
    "huggingface_hub": logging.INFO,
    "urllib3": logging.INFO,
}


def install_logging(
    verbose: bool,
    file: IO[str] | None = None,
    force_terminal: bool | None = None,
) -> NekoRichHandler:
    """Configure the root logger with NekoRichHandler. Returns the handler."""
    console = Console(file=file, force_terminal=force_terminal, soft_wrap=True)
    handler = NekoRichHandler(verbose=verbose, console=console)

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.DEBUG if verbose else logging.INFO)

    levels = _LIBRARY_LOGGERS_VERBOSE if verbose else _LIBRARY_LOGGERS_DEFAULT
    for name, level in levels.items():
        logging.getLogger(name).setLevel(level)

    # uvicorn loggers: let them through, our handler filters access records.
    logging.getLogger("uvicorn").setLevel(logging.INFO)
    logging.getLogger("uvicorn.error").setLevel(logging.INFO)
    logging.getLogger("uvicorn.access").setLevel(logging.INFO)

    logging.captureWarnings(True)
    return handler
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd neko-server && pytest tests/test_console.py -v`
Expected: all tests pass (~19 total).

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/console.py neko-server/tests/test_console.py
git commit -m "feat(neko-server): NekoRichHandler with verbosity filtering"
```

---

## Task 4: Startup banner and shutdown line

**Files:**
- Modify: `neko-server/neko/console.py`
- Modify: `neko-server/tests/test_console.py`

- [ ] **Step 1: Write failing tests for `print_banner` and `print_shutdown`**

Append to `neko-server/tests/test_console.py`:

```python
from dataclasses import dataclass


@dataclass
class _FakeProvider:
    name: str
    is_loaded: bool


@dataclass
class _FakeProviderSnapshot:
    stage: str
    provider: _FakeProvider


def test_print_banner_includes_url_and_version():
    from neko.console import print_banner
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, soft_wrap=True)
    providers = [
        _FakeProviderSnapshot("detect", _FakeProvider("rtdetr-comic", True)),
        _FakeProviderSnapshot("ocr", _FakeProvider("paddleocr-vl", False)),
    ]
    print_banner(
        console,
        host="0.0.0.0",
        port=8080,
        version="0.1.0",
        providers=providers,
    )
    out = buf.getvalue()
    assert "NEKO Server" in out
    assert "0.1.0" in out
    assert "0.0.0.0:8080" in out
    assert "rtdetr-comic" in out
    assert "paddleocr-vl" in out
    assert "ready" in out
    assert "not loaded" in out


def test_print_shutdown_shows_uptime():
    from neko.console import print_shutdown
    buf = io.StringIO()
    console = Console(file=buf, force_terminal=False, soft_wrap=True)
    print_shutdown(console, uptime_seconds=125)
    out = buf.getvalue()
    assert "NEKO Server stopped" in out
    assert "00:02:05" in out
```

Also add the import at the top of the test file:

```python
from rich.console import Console
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd neko-server && pytest tests/test_console.py::test_print_banner_includes_url_and_version tests/test_console.py::test_print_shutdown_shows_uptime -v`
Expected: FAIL — `ImportError: cannot import name 'print_banner' from 'neko.console'`.

- [ ] **Step 3: Implement banner and shutdown**

Append to `neko-server/neko/console.py`:

```python
from rich.panel import Panel
from rich.table import Table


def print_banner(
    console: Console,
    *,
    host: str,
    port: int,
    version: str,
    providers: list,
) -> None:
    """Print the boxed startup panel + provider status table.

    *providers* is an iterable of objects with `.stage` (str) and `.provider`
    (an object with `.name: str` and `.is_loaded: bool`).
    """
    panel = Panel.fit(
        f"NEKO Server  ·  v{version}\nhttp://{host}:{port}",
        border_style="cyan",
        padding=(0, 2),
    )
    console.print()
    console.print(panel)
    console.print()

    table = Table.grid(padding=(0, 2))
    table.add_column(width=2)
    table.add_column(min_width=11)
    table.add_column(width=2)
    table.add_column(min_width=20)
    table.add_column(min_width=10)
    console.print("  Providers")
    for entry in providers:
        loaded = entry.provider.is_loaded
        icon = "[green]●[/green]" if loaded else "[yellow]○[/yellow]"
        status = "ready" if loaded else "not loaded"
        table.add_row("", entry.stage, icon, entry.provider.name, status)
    console.print(table)
    console.print()
    console.print(f"  Listening on http://{host}:{port}")
    console.print("  Press Ctrl+C to stop.")
    console.print()


def print_shutdown(console: Console, *, uptime_seconds: float) -> None:
    """Print the shutdown one-liner with HH:MM:SS uptime."""
    secs = int(uptime_seconds)
    hours, rem = divmod(secs, 3600)
    minutes, seconds = divmod(rem, 60)
    uptime = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    console.print()
    console.print("─" * 41, style="dim")
    console.print(f"  NEKO Server stopped.   uptime {uptime}")
    console.print()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd neko-server && pytest tests/test_console.py -v`
Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/console.py neko-server/tests/test_console.py
git commit -m "feat(neko-server): startup banner + shutdown line"
```

---

## Task 5: `neko serve` CLI command

**Files:**
- Modify: `neko-server/neko/cli.py`
- Create: `neko-server/tests/test_cli.py`

- [ ] **Step 1: Write failing tests for argparse**

Create `neko-server/tests/test_cli.py`:

```python
"""Tests for neko.cli argparse parsing. No uvicorn boot."""
import pytest

from neko.cli import build_parser


def test_serve_with_defaults():
    parser = build_parser()
    args = parser.parse_args(["serve"])
    assert args.command == "serve"
    assert args.host is None       # falls back to config / 0.0.0.0
    assert args.port is None       # falls back to config / 8080
    assert args.reload is False
    assert args.verbose is False
    assert args.config is None


def test_serve_overrides():
    parser = build_parser()
    args = parser.parse_args([
        "serve", "--host", "127.0.0.1", "--port", "9090",
        "--reload", "--verbose", "--config", "/tmp/conf.toml",
    ])
    assert args.host == "127.0.0.1"
    assert args.port == 9090
    assert args.reload is True
    assert args.verbose is True
    assert args.config == "/tmp/conf.toml"


def test_serve_short_verbose_flag():
    parser = build_parser()
    args = parser.parse_args(["serve", "-v"])
    assert args.verbose is True


def test_no_command_exits():
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args([])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd neko-server && pytest tests/test_cli.py -v`
Expected: FAIL — `ImportError: cannot import name 'build_parser'`.

- [ ] **Step 3: Implement the CLI**

Replace the contents of `neko-server/neko/cli.py`:

```python
"""neko CLI entrypoint. See `neko serve --help`."""
from __future__ import annotations

import argparse
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

from rich.console import Console

from neko.console import install_logging, print_banner, print_shutdown


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="neko",
        description="NEKO manga translation server.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Run the HTTP server.")
    serve.add_argument("--host", default=None, help="Bind address (default from config or 0.0.0.0).")
    serve.add_argument("--port", type=int, default=None, help="Bind port (default from config or 8080).")
    serve.add_argument("--reload", action="store_true", help="Auto-reload on code changes (dev only).")
    serve.add_argument(
        "--verbose", "-v", action="store_true",
        help="Show HTTP access logs, debug output, and subprocess streams.",
    )
    serve.add_argument(
        "--config", default=None,
        help="Path to neko-config.toml (default: neko-config.toml in cwd).",
    )

    return parser


def _resolve_config_path(cli_path: str | None) -> Path | None:
    if cli_path is not None:
        return Path(cli_path)
    candidate = Path.cwd() / "neko-config.toml"
    return candidate if candidate.exists() else None


def _run_serve(args: argparse.Namespace) -> int:
    # Implementation completed in Task 6 (banner wiring needs the
    # wrapped-lifespan approach added there). For now, the CLI just runs
    # uvicorn with our logging installed.
    import uvicorn
    from neko.main import create_app
    from neko.runtime.config import ServerConfig

    config_path = _resolve_config_path(args.config)

    config_kwargs: dict = {}
    if config_path is not None:
        config_kwargs["config_path"] = config_path
    cfg = ServerConfig(**config_kwargs)

    host = args.host or cfg.host
    port = args.port or cfg.port

    install_logging(verbose=args.verbose)
    console = Console()

    if args.reload:
        os.environ["NEKO_CONFIG_PATH"] = str(config_path) if config_path else ""
        app_target = "neko.cli:_reload_factory"
        factory = True
    else:
        app = create_app(config_path=config_path)
        app_target = app
        factory = False

    console.print(f"  Starting neko-server on http://{host}:{port} ...")
    start = time.monotonic()
    try:
        uvicorn.run(
            app_target,
            host=host,
            port=port,
            reload=args.reload,
            factory=factory,
            log_config=None,
            access_log=True,
        )
    except KeyboardInterrupt:
        pass
    finally:
        uptime = time.monotonic() - start
        print_shutdown(console, uptime_seconds=uptime)

    return 0


def _reload_factory():
    """Factory imported by uvicorn workers in --reload mode.

    Banner wiring is added in Task 6. For now this just creates the app.
    """
    from neko.main import create_app
    cp = os.environ.get("NEKO_CONFIG_PATH") or None
    return create_app(config_path=Path(cp) if cp else None)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "serve":
        return _run_serve(args)
    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd neko-server && pytest tests/test_cli.py -v`
Expected: 4 passed.

- [ ] **Step 5: Smoke-test the actual CLI**

Run: `neko serve --help`
Expected: argparse help output for the `serve` subcommand (no traceback).

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/cli.py neko-server/tests/test_cli.py
git commit -m "feat(neko-server): neko serve CLI with --verbose flag"
```

---

## Task 6: Print the banner after lifespan startup completes

**Context:** The banner must render *after* the registry has loaded so provider status reflects reality. `app.on_event("startup")` is unreliable when a `lifespan=` context manager is in use — recent Starlette versions warn and may skip it. The reliable path is to **wrap** the lifespan context: delegate to the existing one, then run our banner code at the point where the original yields control.

**Files:**
- Modify: `neko-server/neko/cli.py`
- Modify: `neko-server/neko/__init__.py`

- [ ] **Step 1: Add `__version__` to `neko/__init__.py`**

Read `neko-server/neko/__init__.py`. Replace its contents with (or add if not present):

```python
"""neko-server package."""
__version__ = "0.1.0"
```

(Matches the FastAPI `version="0.1.0"` in `main.py:177`.)

- [ ] **Step 2: Add the lifespan-wrapping helper to `cli.py`**

In `neko-server/neko/cli.py`, add this helper function above `_run_serve`:

```python
def _wrap_lifespan_with_banner(app, *, console: Console, host: str, port: int) -> None:
    """Replace ``app.router.lifespan_context`` with a wrapper that prints the
    banner after the original lifespan's startup yields control.

    This is more reliable than ``@app.on_event("startup")`` when a lifespan
    context manager is in use — Starlette skips `on_event` handlers in that
    case in some versions.
    """
    from types import SimpleNamespace
    from neko import __version__ as version

    original = app.router.lifespan_context

    @asynccontextmanager
    async def wrapped(app):
        async with original(app):
            # Original lifespan startup has completed — registry is populated.
            snapshots = []
            registry = app.state.registry
            config = app.state.config
            for stage, name in config.active_providers.items():
                provider = registry._providers.get(stage, {}).get(name)
                if provider is None:
                    continue
                snapshots.append(SimpleNamespace(stage=stage.value, provider=provider))
            print_banner(
                console,
                host=host,
                port=port,
                version=version,
                providers=snapshots,
            )
            yield

    app.router.lifespan_context = wrapped
```

- [ ] **Step 3: Wire the wrapper into `_run_serve` and the reload factory**

Replace the existing `_run_serve` body (the block from `if args.reload:` down to the call to `uvicorn.run`) with:

```python
    install_logging(verbose=args.verbose)
    console = Console()

    if args.reload:
        os.environ["NEKO_CONFIG_PATH"] = str(config_path) if config_path else ""
        os.environ["NEKO_DISPLAY_HOST"] = host
        os.environ["NEKO_DISPLAY_PORT"] = str(port)
        os.environ["NEKO_VERBOSE"] = "1" if args.verbose else "0"
        app_target = "neko.cli:_reload_factory"
        factory = True
    else:
        app = create_app(config_path=config_path)
        _wrap_lifespan_with_banner(app, console=console, host=host, port=port)
        app_target = app
        factory = False

    console.print(f"  Starting neko-server on http://{host}:{port} ...")
    start = time.monotonic()
    try:
        uvicorn.run(
            app_target,
            host=host,
            port=port,
            reload=args.reload,
            factory=factory,
            log_config=None,
            access_log=True,
        )
    except KeyboardInterrupt:
        pass
    finally:
        uptime = time.monotonic() - start
        print_shutdown(console, uptime_seconds=uptime)

    return 0
```

- [ ] **Step 4: Update `_reload_factory` to also install logging and wrap the lifespan**

Replace the existing `_reload_factory` function with:

```python
def _reload_factory():
    """Factory imported by uvicorn workers in --reload mode.

    Each reload spawns a fresh worker that re-imports this module, so we
    re-install logging and re-wrap the lifespan here.
    """
    from neko.main import create_app
    cp = os.environ.get("NEKO_CONFIG_PATH") or None
    host = os.environ.get("NEKO_DISPLAY_HOST", "0.0.0.0")
    port = int(os.environ.get("NEKO_DISPLAY_PORT", "8080"))
    verbose = os.environ.get("NEKO_VERBOSE", "0") == "1"

    install_logging(verbose=verbose)
    console = Console()
    app = create_app(config_path=Path(cp) if cp else None)
    _wrap_lifespan_with_banner(app, console=console, host=host, port=port)
    return app
```

- [ ] **Step 5: Manual smoke test (no reload)**

Run: `cd neko-server && neko serve --port 8089`

Expected output, then Ctrl+C:
```
  Starting neko-server on http://0.0.0.0:8089 ...
╭──────────────────────────────────────────────╮
│  NEKO Server  ·  v0.1.0                      │
│  http://0.0.0.0:8089                         │
╰──────────────────────────────────────────────╯

  Providers
   detect      ●  rtdetr-comic       ready
   ...

  Listening on http://0.0.0.0:8089
  Press Ctrl+C to stop.

─────────────────────────────────────────
  NEKO Server stopped.   uptime 00:00:0X
```

- [ ] **Step 6: Manual smoke test (with reload)**

Run: `cd neko-server && neko serve --port 8089 --reload`

Expected: same banner output as Step 5 (printed by the reload-worker after the factory wraps the lifespan). Touching any `neko/*.py` file should trigger a reload and a fresh banner.

- [ ] **Step 7: Commit**

```bash
git add neko-server/neko/cli.py neko-server/neko/__init__.py
git commit -m "feat(neko-server): wrap lifespan to print banner after startup"
```

---

## Task 7: Emit `stage.complete` and `page.complete` log events

**Files:**
- Modify: `neko-server/neko/pipeline/scheduler.py`
- Test: extend `neko-server/tests/test_console.py` or add `neko-server/tests/test_scheduler_logging.py`

- [ ] **Step 1: Write failing test for stage timing log**

Create `neko-server/tests/test_scheduler_logging.py`:

```python
"""Tests that scheduler emits stage.complete / page.complete log records."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import DetectionResult, TextRegion
from neko.pipeline.scheduler import PipelineScheduler


class _FakeSession:
    def __init__(self, page_id: str) -> None:
        self.page_id = page_id
        self.image = b"\x89PNG\r\n\x1a\n"  # not real, scheduler doesn't decode
        self.artifacts: dict = {}
        self.recognized_texts: list = []
        self.translated_texts: list = []
        self.cleaned_image: bytes | None = None


class _FakeSessionManager:
    def __init__(self, session: _FakeSession) -> None:
        self._session = session

    def get(self, page_id):
        return self._session

    async def persist_stage(self, page_id, stage, result):
        self._session.artifacts[stage] = result


class _FakeProvider:
    def __init__(self) -> None:
        self.is_loaded = True
        self.resource_type = ResourceType.CPU
        self.stage = PipelineStage.DETECT

    async def detect(self, image):
        return DetectionResult(regions=[], mask=None, metadata={})


@pytest.mark.asyncio
async def test_stage_complete_log_record(caplog):
    session = _FakeSession("page_a83fbc12-9999")
    sessions = _FakeSessionManager(session)

    registry = MagicMock()
    registry.get_or_load = AsyncMock(return_value=_FakeProvider())
    registry.get = MagicMock(return_value=_FakeProvider())
    registry.get_auxiliaries = MagicMock(return_value=[])

    scheduler = PipelineScheduler(registry, sessions)

    with caplog.at_level(logging.INFO, logger="neko.pipeline.scheduler"):
        await scheduler.run_stage("page_a83fbc12-9999", PipelineStage.DETECT)

    matches = [r for r in caplog.records if getattr(r, "event_type", None) == "stage.complete"]
    assert len(matches) == 1
    rec = matches[0]
    assert rec.stage == "detect"
    assert rec.page_id == "page_a83fbc12-9999"
    assert rec.duration_ms >= 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && pytest tests/test_scheduler_logging.py -v`
Expected: FAIL — no log record with `event_type == "stage.complete"`.

- [ ] **Step 3: Add timing and log emission to `scheduler.py`**

In `neko-server/neko/pipeline/scheduler.py`, modify `run_stage` (currently around lines 191-218). Add `import time` near the top with the other stdlib imports. Replace the body of `run_stage` with:

```python
    async def run_stage(
        self,
        page_id: str,
        stage: PipelineStage,
        progress: StageProgressCallback | None = None,
    ) -> Any:
        session = self._sessions.get(page_id)
        self._check_dependencies(session, stage)

        def provider_progress(frac: float, msg: str) -> None:
            if progress:
                progress(stage, frac, msg)

        provider = await self._registry.get_or_load(stage, provider_progress)
        semaphore = self._semaphores[provider.resource_type]

        start = time.perf_counter()
        async with semaphore:
            result = await self._dispatch(stage, session)

        if stage == PipelineStage.DETECT:
            auxiliaries = self._registry.get_auxiliaries(PipelineStage.DETECT)
            if auxiliaries:
                result = await self._run_detect_auxiliaries(result, session.image, auxiliaries)

        await self._sessions.persist_stage(page_id, stage, result)
        duration_ms = (time.perf_counter() - start) * 1000.0

        log.info(
            "stage.complete",
            extra={
                "event_type": "stage.complete",
                "stage": stage.value,
                "page_id": page_id,
                "duration_ms": duration_ms,
                "detail": _stage_detail(stage, result),
            },
        )
        return result
```

- [ ] **Step 4: Add the `_stage_detail` helper to `scheduler.py`**

At the bottom of `scheduler.py`, add:

```python
def _stage_detail(stage: PipelineStage, result: Any) -> str:
    """Format the trailing detail column for a stage.complete log line."""
    if stage == PipelineStage.DETECT and hasattr(result, "regions"):
        return f"{len(result.regions)} regions"
    if stage == PipelineStage.OCR and isinstance(result, list):
        return f"{len(result)} texts"
    if stage == PipelineStage.TRANSLATE and isinstance(result, list):
        return f"{len(result)} texts"
    return ""
```

- [ ] **Step 5: Add the `page.complete` log in `run_all`**

Modify `run_all` in `scheduler.py`. Replace its body with:

```python
    async def run_all(
        self,
        page_id: str,
        progress: StageProgressCallback | None = None,
    ) -> None:
        session = self._sessions.get(page_id)
        start = time.perf_counter()
        for stage in STAGE_ORDER:
            if stage in session.artifacts:
                continue
            await self.run_stage(page_id, stage, progress)
        duration_ms = (time.perf_counter() - start) * 1000.0
        log.info(
            "page.complete",
            extra={
                "event_type": "page.complete",
                "page_id": page_id,
                "duration_ms": duration_ms,
            },
        )
```

- [ ] **Step 6: Run tests**

Run: `cd neko-server && pytest tests/test_scheduler_logging.py tests/ -v`
Expected: scheduler test passes, no existing test regresses.

- [ ] **Step 7: Commit**

```bash
git add neko-server/neko/pipeline/scheduler.py neko-server/tests/test_scheduler_logging.py
git commit -m "feat(neko-server): emit stage.complete / page.complete log events"
```

---

## Task 8: Emit `model_loading` / `model_loaded` log events from registry

**Files:**
- Modify: `neko-server/neko/runtime/registry.py`
- Test: `neko-server/tests/test_registry_logging.py`

- [ ] **Step 1: Write failing test for registry log emission**

Create `neko-server/tests/test_registry_logging.py`:

```python
"""Tests that ProviderRegistry emits model_loading / model_loaded log records."""
from __future__ import annotations

import logging
import pytest

from neko.core.enums import PipelineStage, ResourceType
from neko.providers.base import BaseProvider
from neko.runtime.event_bus import EventBus
from neko.runtime.registry import ProviderRegistry


class _FakeProvider(BaseProvider):
    name = "fake-provider"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.CPU

    def __init__(self) -> None:
        self._loaded = False

    async def load(self, progress_callback=None) -> None:
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded


@pytest.mark.asyncio
async def test_registry_logs_model_loading_and_loaded(caplog):
    bus = EventBus()
    registry = ProviderRegistry(bus)
    provider = _FakeProvider()
    registry.register(provider)
    await registry.set_active(PipelineStage.DETECT, "fake-provider")

    with caplog.at_level(logging.INFO, logger="neko.runtime.registry"):
        await registry.get_or_load(PipelineStage.DETECT)

    types = [getattr(r, "event_type", None) for r in caplog.records]
    assert "model_loading" in types
    assert "model_loaded" in types

    loaded = next(r for r in caplog.records if getattr(r, "event_type", None) == "model_loaded")
    assert loaded.provider == "fake-provider"
    assert loaded.stage == "detect"
    assert loaded.duration_ms >= 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && pytest tests/test_registry_logging.py -v`
Expected: FAIL — no log records with `event_type == "model_loading"`.

- [ ] **Step 3: Add `log.info` calls in `registry.py`**

In `neko-server/neko/runtime/registry.py`, add to the imports at the top:

```python
import logging
import time
```

And below the existing imports, add:

```python
log = logging.getLogger(__name__)
```

Then in `get_or_load`, modify the `try:` block to emit log records alongside the existing `event_bus.publish` calls. Replace the existing `try: ... finally:` block with:

```python
        try:
            log.info(
                "model_loading",
                extra={
                    "event_type": "model_loading",
                    "stage": stage.value,
                    "provider": name,
                },
            )
            await self._event_bus.publish(
                "model_loading",
                {"stage": stage.value, "provider": name},
            )

            start = time.perf_counter()
            await provider.load(progress_callback)
            duration_ms = (time.perf_counter() - start) * 1000.0

            log.info(
                "model_loaded",
                extra={
                    "event_type": "model_loaded",
                    "stage": stage.value,
                    "provider": name,
                    "duration_ms": duration_ms,
                },
            )
            await self._event_bus.publish(
                "model_loaded",
                {"stage": stage.value, "provider": name},
            )
        finally:
            done_event.set()
            self._loading.pop(load_key, None)
```

- [ ] **Step 4: Add throttled progress logging**

Still in `get_or_load`, replace the local `progress_callback` wiring so each call passes through a 200ms throttle. Locate the parameter `progress_callback: ProgressCallback | None = None`. Below the `name = self._active.get(stage)` line at the top of the method (and before the `if provider.is_loaded` short-circuit), add:

```python
        wrapped_progress = _throttled_progress(stage.value, name, progress_callback)
```

Then change the `await provider.load(progress_callback)` call to:

```python
            await provider.load(wrapped_progress)
```

Add this helper near the top of `registry.py` (after the imports):

```python
def _throttled_progress(
    stage_value: str,
    provider_name: str,
    underlying: ProgressCallback | None,
    interval: float = 0.2,
) -> ProgressCallback:
    """Wrap *underlying* to (a) call it as before and (b) emit a throttled log."""
    last_emit: list[float] = [0.0]

    def _wrapped(frac: float, msg: str) -> None:
        if underlying is not None:
            underlying(frac, msg)
        now = time.monotonic()
        if now - last_emit[0] >= interval or frac >= 1.0:
            last_emit[0] = now
            log.info(
                "loading_progress",
                extra={
                    "event_type": "loading_progress",
                    "stage": stage_value,
                    "provider": provider_name,
                    "frac": frac,
                    "msg": msg,
                },
            )

    return _wrapped
```

- [ ] **Step 5: Run tests**

Run: `cd neko-server && pytest tests/test_registry_logging.py tests/ -v`
Expected: registry test passes, all existing tests still pass.

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/runtime/registry.py neko-server/tests/test_registry_logging.py
git commit -m "feat(neko-server): emit model_loading/loaded log events with throttled progress"
```

---

## Task 9: Pipe and drain the llama-server subprocess

**Files:**
- Modify: `neko-server/neko/providers/ocr/paddle_ocr_vl.py`
- Test: `neko-server/tests/test_subprocess_drain.py`

- [ ] **Step 1: Write a failing test for the drain helper**

Create `neko-server/tests/test_subprocess_drain.py`:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && pytest tests/test_subprocess_drain.py -v`
Expected: FAIL — `ImportError: cannot import name '_drain_subprocess'`.

- [ ] **Step 3: Add the drain helper and pipe the subprocess**

In `neko-server/neko/providers/ocr/paddle_ocr_vl.py`:

First, add to the existing imports near the top:

```python
import logging
```

(if not already present — it is per the existing file).

Add this module-level helper just below the existing helper functions (`_default_n_gpu_layers`, `_pick_free_port`), before the class definition:

```python
async def _drain_subprocess(proc: asyncio.subprocess.Process, *, label: str) -> None:
    """Continuously read proc.stdout to prevent the OS pipe buffer (~64KB on
    macOS) from filling and deadlocking the subprocess. Each line is logged
    at DEBUG to ``neko.subprocess.<label>`` — filtered out in default mode
    by the Rich handler, surfaced in verbose mode.
    """
    sublog = logging.getLogger(f"neko.subprocess.{label}")
    assert proc.stdout is not None
    while True:
        raw = await proc.stdout.readline()
        if not raw:
            break
        line = raw.decode("utf-8", errors="replace").rstrip()
        if line:
            sublog.debug("[%s] %s", label, line)
```

Then modify the subprocess spawn in `load()` (current code around lines 138-145). Replace:

```python
        try:
            self._proc = await asyncio.create_subprocess_exec(*argv)
        except FileNotFoundError as exc:
            raise RuntimeError(...) from exc
        self._port = port
```

With:

```python
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(
                "Could not launch llama-server. Run "
                "`python scripts/setup_llama_cpp.py` to install llama-cpp-python "
                "for this host."
            ) from exc
        self._port = port
        self._drain_task = asyncio.create_task(
            _drain_subprocess(self._proc, label="ocr-server")
        )
```

- [ ] **Step 4: Initialize `self._drain_task` in `__init__`**

Find the existing `__init__` (around lines 92-96). Add `self._drain_task` initialization:

```python
    def __init__(self, downloads: DownloadManager | None) -> None:
        self._downloads = downloads
        self._proc: asyncio.subprocess.Process | None = None
        self._client: httpx.AsyncClient | None = None
        self._port: int | None = None
        self._drain_task: asyncio.Task | None = None
```

- [ ] **Step 5: Emit synthesized `log.info("ocr-server ready")` after readiness poll succeeds**

In `load()`, locate the readiness poll's success branch — right after `ready = True` is set and the loop breaks (around lines 165-167). After the `try / finally` that closes `health_client`, after the `if not ready:` block, just before `self._client = httpx.AsyncClient(...)`, add:

```python
        log.info("ocr-server ready (port=%d)", port)
```

- [ ] **Step 6: Update `unload()` to await the drain task**

Locate `unload()` (the method that begins around line 200 with the existing `if self._client is not None:` cleanup). Replace its body with:

```python
    async def unload(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        if self._proc is not None and self._proc.returncode is None:
            self._proc.terminate()
            try:
                await asyncio.wait_for(self._proc.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                self._proc.kill()
                await self._proc.wait()
        if self._drain_task is not None:
            try:
                await asyncio.wait_for(self._drain_task, timeout=2.0)
            except asyncio.TimeoutError:
                self._drain_task.cancel()
                try:
                    await self._drain_task
                except (asyncio.CancelledError, Exception):
                    pass
            self._drain_task = None
        self._proc = None
        self._port = None
```

- [ ] **Step 7: Update the readiness-failure cleanup to also cancel the drain task**

In `load()`, locate the `if not ready:` block (around lines 174-187 in the original file). Replace with:

```python
        if not ready:
            if self._proc and self._proc.returncode is None:
                self._proc.terminate()
                try:
                    await asyncio.wait_for(self._proc.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    self._proc.kill()
                    await self._proc.wait()
            if self._drain_task is not None:
                try:
                    await asyncio.wait_for(self._drain_task, timeout=2.0)
                except asyncio.TimeoutError:
                    self._drain_task.cancel()
                    try:
                        await self._drain_task
                    except (asyncio.CancelledError, Exception):
                        pass
                self._drain_task = None
            self._proc = None
            self._port = None
            raise RuntimeError(
                f"llama-server did not become healthy within {self.SERVER_STARTUP_TIMEOUT_S}s"
                + (f": {last_error}" if last_error else "")
            )
```

- [ ] **Step 8: Run tests**

Run: `cd neko-server && pytest tests/test_subprocess_drain.py tests/ -v -m "not slow"`
Expected: drain tests pass, no existing test regresses.

- [ ] **Step 9: Commit**

```bash
git add neko-server/neko/providers/ocr/paddle_ocr_vl.py neko-server/tests/test_subprocess_drain.py
git commit -m "feat(neko-server): pipe and drain llama-server subprocess output"
```

---

## Task 10: Remove dead entrypoint, update README, integration smoke test

**Files:**
- Modify: `neko-server/neko/main.py`
- Modify: `neko-server/README.md`

- [ ] **Step 1: Delete the dead `__main__` block in `main.py`**

In `neko-server/neko/main.py`, delete the last four lines (currently 198-201):

```python
if __name__ == "__main__":
    import uvicorn
    app = create_app()
    uvicorn.run(app, host="0.0.0.0", port=8080)
```

- [ ] **Step 2: Update README running instructions**

In `neko-server/README.md`, replace the "## Running" section. Find:

````markdown
## Running

```bash
uvicorn neko.main:create_app --factory --reload --port 8080
```

The OCR stage downloads `PaddleOCR-VL-1.5.gguf` and `PaddleOCR-VL-1.5-mmproj.gguf`
from `PaddlePaddle/PaddleOCR-VL-1.5-GGUF` on first use (~700MB) and spawns a
local `llama-server` subprocess to serve it.
````

Replace with:

````markdown
## Running

```bash
neko serve --reload
```

Add `--verbose` (or `-v`) for HTTP access logs, debug output, and the
llama-server subprocess stream. Use `--port 9000`, `--host 127.0.0.1`, or
`--config path/to/neko-config.toml` to override defaults.

The bare uvicorn command still works (without the banner / styled logs):

```bash
uvicorn neko.main:create_app --factory --reload --port 8080
```

The OCR stage downloads `PaddleOCR-VL-1.5.gguf` and `PaddleOCR-VL-1.5-mmproj.gguf`
from `PaddlePaddle/PaddleOCR-VL-1.5-GGUF` on first use (~700MB) and spawns a
local `llama-server` subprocess to serve it.
````

- [ ] **Step 3: Run the full test suite to confirm nothing regressed**

Run: `cd neko-server && pytest -v`
Expected: all tests pass.

- [ ] **Step 4: End-to-end smoke test**

Start the server with verbose logging:
```bash
cd neko-server && neko serve --port 8089 --verbose
```

In another terminal (or via curl), trigger a page upload + pipeline run if you have a test image handy. Verify:
- Banner prints once at startup with provider table
- HTTP POST shows as `→  POST  /pages ...`
- Stage events show as `▶  DETECT  page_xxxxxx  ...`
- Page completion shows as `✓  page_xxxxxx complete  ...`
- Ctrl+C produces the `─── NEKO Server stopped` shutdown line

Then start *without* verbose:
```bash
neko serve --port 8089
```

Verify:
- GET access logs (e.g., `/events`, `/pages/{id}/status` polling) do **not** appear
- POST/PUT/DELETE access logs still appear
- llama-server subprocess output does **not** appear (only the single `ocr-server ready` line if the OCR model loads)

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/main.py neko-server/README.md
git commit -m "chore(neko-server): remove dead __main__, document neko serve"
```

---

## Self-Review Checklist

- [x] **Spec coverage:**
  - Goal (Rich-styled banner + scrolling event log + verbose flag) → Tasks 1-10
  - `neko/cli.py`, `neko/console.py`, `tests/test_console.py` → Tasks 1, 2, 3, 4, 5
  - pyproject.toml + dead-`__main__` deletion + README → Tasks 1, 10
  - `runtime/registry.py` log emission → Task 8
  - `pipeline/scheduler.py` log emission → Task 7
  - `providers/ocr/paddle_ocr_vl.py` subprocess piping → Task 9
  - Banner format with two-state provider table → Task 4 + 6
  - Verbosity policy (access logs, debug, library loggers, subprocess) → Task 3
  - Drain task preventing pipe-buffer deadlock → Task 9
  - Shutdown line → Tasks 4, 5
  - Error rendering (one-line default, full traceback verbose) → Task 3 + tests
  - All testing items from spec → Tasks 2-9 include TDD

- [x] **No placeholders.** Every code block is complete.

- [x] **Type consistency.** `_drain_subprocess(proc, *, label)` used identically in Task 9 step 3 + step 7 + tests. `install_logging(verbose, file, force_terminal)` consistent across Task 3 implementation and tests. `print_banner(console, *, host, port, version, providers)` consistent in Task 4 implementation + Task 6 caller.

---

Plan complete and saved to `docs/superpowers/plans/2026-05-13-console-output.md`. Two execution options:

**1. Subagent-Driven (recommended)** — I dispatch a fresh subagent per task, review between tasks, fast iteration.

**2. Inline Execution** — Execute tasks in this session using executing-plans, batch execution with checkpoints.

Which approach?
