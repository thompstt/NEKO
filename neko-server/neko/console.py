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
