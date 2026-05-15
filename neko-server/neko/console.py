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
    "stage.complete": "▶",
    "page.complete": "✓",
    "model_loaded": "●",
    "model_loading": "○",
    "loading_progress": "○",
    "perf.stage": "⏱",
    "perf.run": "⌛",
    "error": "✗",
}


def icon_for(event_type: str) -> str:
    """Return the single-character icon for *event_type*, or `·` if unknown."""
    return _ICONS.get(event_type, "·")


def format_duration(seconds: float) -> str:
    """Render a duration as `<n> ms`, `<n.n> s`, or `<n> s` for >= 100s.

    Boundaries are chosen so the rendered value never crosses regimes,
    e.g. 0.9995s renders as `1.0 s` (not `1000 ms`), and 99.95s renders
    as `100 s` (not `100.0 s`).
    """
    ms_rounded = int(round(seconds * 1000))
    if ms_rounded < 1000:
        return f"{ms_rounded} ms"
    # Round to one decimal in seconds first, then decide the regime by that
    # rounded value so the rendered string never mismatches its bucket.
    s_one_decimal = round(seconds, 1)
    if s_one_decimal < 100.0:
        return f"{s_one_decimal:.1f} s"
    return f"{int(round(seconds))} s"


def truncate_page_id(page_id: str) -> str:
    """Shorten *page_id* for compact log display.

    For IDs prefixed with `page_`, returns the prefix plus the first 4
    characters of the UUID (9 chars total), e.g. `page_a83fbc12-...` →
    `page_a83f`. For IDs without the prefix, returns the first 8 characters.
    """
    if page_id.startswith("page_"):
        return "page_" + page_id[len("page_"):][:4]
    return page_id[:8]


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
        "stage.complete": "blue",
        "page.complete": "green",
        "model_loaded": "green",
        "model_loading": "yellow",
        "loading_progress": "yellow",
        "perf.stage": "magenta",
        "perf.run": "magenta",
        "error": "red",
    }.get(event_type, "white")


# ---------------------------------------------------------------------------
# perf event helpers
# ---------------------------------------------------------------------------


_PHASE_ABBREV: dict[str, str] = {
    "preprocess_ms": "pre",
    "inference_ms": "inf",
    "postprocess_ms": "post",
}

# Phase rendering order matches the abbreviation table; anything unknown is
# appended after, in the order it appears in the dict (Python preserves insertion).
def _format_phases(phases: dict[str, float] | None) -> str:
    if not phases:
        return ""
    parts: list[str] = []
    for key in _PHASE_ABBREV:
        if key in phases:
            parts.append(f"{_PHASE_ABBREV[key]} {int(round(phases[key]))}")
    for key, value in phases.items():
        if key in _PHASE_ABBREV:
            continue
        # Trim the trailing _ms so the chip reads as "<name> <ms>"
        label = key[:-3] if key.endswith("_ms") else key
        parts.append(f"{label} {int(round(value))}")
    return " · ".join(parts)


def _format_gpu(gpu: dict | None) -> str:
    if not gpu:
        return ""
    alloc = gpu.get("peak_alloc_mb")
    reserved = gpu.get("peak_reserved_mb")
    if alloc is None and reserved is None:
        return ""
    def _to_gb(mb: float | None) -> str:
        if mb is None:
            return "-"
        return f"{mb / 1024.0:.1f}"
    return f"gpu {_to_gb(alloc)}/{_to_gb(reserved)} GB"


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

        if event_type == "perf.stage":
            phases_chip = _format_phases(getattr(record, "phases", None))
            wait_ms = float(getattr(record, "sema_wait_ms", 0) or 0)
            wait_chip = f"wait {int(round(wait_ms))}" if wait_ms >= 1.0 else ""
            gpu_chip = _format_gpu(getattr(record, "gpu", None))
            detail = "  ".join(c for c in (phases_chip, wait_chip, gpu_chip) if c)
            total_ms = float(getattr(record, "stage_total_ms", 0) or 0)
            return self._compose_columns(
                icon, color,
                type_col=getattr(record, "stage", "?").upper(),
                subject=truncate_page_id(getattr(record, "page_id", "")),
                duration=format_duration(total_ms / 1000.0),
                detail=detail,
            )

        if event_type == "perf.run":
            stages = getattr(record, "stages", []) or []
            chain = "→".join(stages) if stages else ""
            total_ms = float(getattr(record, "total_ms", 0) or 0)
            return self._compose_columns(
                icon, color,
                type_col="",
                subject=truncate_page_id(getattr(record, "page_id", "")) + " run",
                duration=format_duration(total_ms / 1000.0),
                detail=chain,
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
    perf_dir: "Path | None" = None,
) -> NekoRichHandler:
    """Configure the root logger with NekoRichHandler. Returns the handler.

    When *perf_dir* is provided, a ``JsonlPerfHandler`` is also attached so
    ``perf.*`` events tee to ``<perf_dir>/perf-YYYYMMDD.jsonl``. Pass
    ``perf_dir=None`` (default) to disable the JSONL tee — used by tests
    that don't want to touch the filesystem.
    """
    console = Console(file=file, force_terminal=force_terminal, soft_wrap=True)
    handler = NekoRichHandler(verbose=verbose, console=console)

    root = logging.getLogger()
    root.handlers = [handler]
    if perf_dir is not None:
        from neko.runtime.perf import JsonlPerfHandler
        root.handlers.append(JsonlPerfHandler(perf_dir))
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
