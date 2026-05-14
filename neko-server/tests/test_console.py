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


def test_format_duration_rounds_up_into_next_regime():
    # 0.9995 rounds to 1.0 s (not "1000 ms"); 99.95 rounds to 100 s (not "100.0 s")
    assert format_duration(0.9995) == "1.0 s"
    assert format_duration(99.95) == "100 s"


def test_truncate_page_id_long():
    assert truncate_page_id("page_a83fbc12-9999-aaaa-bbbb-ccccdddd") == "page_a83f"


def test_truncate_page_id_already_short():
    assert truncate_page_id("page_a83f") == "page_a83f"


def test_truncate_page_id_no_prefix():
    # IDs without the "page_" prefix still get first-8-char truncation
    assert truncate_page_id("abc123def456ghi") == "abc123de"


def test_icon_for_stage_complete():
    assert icon_for("stage.complete") == "▶"


def test_icon_for_page_complete():
    assert icon_for("page.complete") == "✓"


def test_icon_for_model_loaded():
    assert icon_for("model_loaded") == "●"


def test_icon_for_model_loading():
    assert icon_for("model_loading") == "○"


def test_icon_for_loading_progress():
    assert icon_for("loading_progress") == "○"


def test_icon_for_error():
    assert icon_for("error") == "✗"


def test_icon_for_unknown_returns_dot():
    assert icon_for("anything-else") == "·"


import io
import logging
import pytest

from rich.console import Console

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


def test_model_loading_record_renders():
    buf = _capture_console_output(verbose=False)
    log = logging.getLogger("neko.runtime.registry")
    log.info(
        "model_loading",
        extra={
            "event_type": "model_loading",
            "stage": "ocr",
            "provider": "paddleocr-vl",
        },
    )
    output = buf.getvalue()
    assert "○" in output
    assert "loading" in output
    assert "paddleocr-vl" in output


def test_model_loaded_record_renders_duration():
    buf = _capture_console_output(verbose=False)
    log = logging.getLogger("neko.runtime.registry")
    log.info(
        "model_loaded",
        extra={
            "event_type": "model_loaded",
            "stage": "ocr",
            "provider": "paddleocr-vl",
            "duration_ms": 4200,
        },
    )
    output = buf.getvalue()
    assert "●" in output
    assert "loaded" in output
    assert "paddleocr-vl" in output
    assert "4.2 s" in output


def test_loading_progress_record_renders_bar_and_percent():
    buf = _capture_console_output(verbose=False)
    log = logging.getLogger("neko.runtime.registry")
    log.info(
        "loading_progress",
        extra={
            "event_type": "loading_progress",
            "stage": "ocr",
            "provider": "paddleocr-vl",
            "frac": 0.62,
        },
    )
    output = buf.getvalue()
    assert "○" in output
    assert "paddleocr-vl" in output
    assert "62%" in output
    # bar uses block characters; at 62% we expect at least 7 full blocks
    assert "█" in output


def test_verbose_mode_renders_full_traceback():
    buf = _capture_console_output(verbose=True)
    log = logging.getLogger("neko.test")
    try:
        raise RuntimeError("verbose-boom")
    except RuntimeError:
        log.exception("op failed")
    output = buf.getvalue()
    assert "Traceback" in output
    assert "verbose-boom" in output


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
