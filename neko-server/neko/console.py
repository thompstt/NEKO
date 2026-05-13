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
