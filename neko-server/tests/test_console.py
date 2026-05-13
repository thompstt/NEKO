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


def test_icon_for_loading_progress():
    assert icon_for("loading_progress") == "○"


def test_icon_for_error():
    assert icon_for("error") == "✗"


def test_icon_for_unknown_returns_dot():
    assert icon_for("anything-else") == "·"
