from __future__ import annotations

from pathlib import Path

import pytest
from PIL import ImageFont

from neko.providers.rendering._layout import word_wrap, fit_text_to_box, FitResult


FONT_PATH = Path(__file__).resolve().parents[2] / "neko" / "assets" / "fonts" / "Bangers-Regular.ttf"


def _font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_PATH), size)


def _text_width(text: str, font: ImageFont.FreeTypeFont) -> float:
    left, _, right, _ = font.getbbox(text)
    return right - left


class TestWordWrap:
    def test_single_short_line(self):
        font = _font(24)
        lines = word_wrap("hello world", font, max_w=10_000)
        assert lines == ["hello world"]

    def test_wraps_when_too_wide(self):
        font = _font(24)
        lines = word_wrap("alpha beta gamma", font, max_w=10)
        assert lines == ["alpha", "beta", "gamma"]

    def test_single_long_word_overflows(self):
        font = _font(24)
        lines = word_wrap("superlongword", font, max_w=5)
        assert lines == ["superlongword"]

    def test_packs_words_per_line(self):
        font = _font(24)
        text = "a b c d e f"
        w = _text_width("a b", font) + 1
        lines = word_wrap(text, font, max_w=w)
        assert all(len(line.split()) <= 2 for line in lines)


class TestFitTextToBox:
    def test_returns_fit_result(self):
        result = fit_text_to_box(
            "hello", bbox=(0.0, 0.0, 200.0, 100.0), hints=None, font_path=FONT_PATH,
        )
        assert isinstance(result, FitResult)
        assert result.font_size >= 8
        assert len(result.lines) >= 1

    def test_binary_search_picks_large_size_for_short_text_big_box(self):
        small = fit_text_to_box(
            "hi", bbox=(0.0, 0.0, 50.0, 50.0), hints=None, font_path=FONT_PATH,
        )
        big = fit_text_to_box(
            "hi", bbox=(0.0, 0.0, 500.0, 500.0), hints=None, font_path=FONT_PATH,
        )
        assert big.font_size > small.font_size

    def test_clamps_to_min_size_without_infinite_loop(self):
        result = fit_text_to_box(
            "this is way too much text for the available space",
            bbox=(0.0, 0.0, 20.0, 20.0),
            hints=None,
            font_path=FONT_PATH,
        )
        assert result.font_size == 8

    def test_respects_padding(self):
        result = fit_text_to_box(
            "fit me", bbox=(0.0, 0.0, 200.0, 200.0), hints=None, font_path=FONT_PATH,
        )
        font = _font(result.font_size)
        for line in result.lines:
            assert _text_width(line, font) <= 180 + 1
