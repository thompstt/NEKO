"""Bubble-fit text layout: word wrap + binary-search font sizing.

Pure-ish module — depends only on PIL.ImageFont for text measurement. No
drawing primitives, no provider state. Testable in isolation.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import ImageFont

from neko.core.models import FontHints


PADDING_RATIO = 0.05
MIN_FONT_SIZE = 8


@dataclass(frozen=True)
class FitResult:
    font_size: int
    lines: list[str]
    line_height: float
    ascent: int


def _text_width(text: str, font: ImageFont.FreeTypeFont) -> float:
    left, _, right, _ = font.getbbox(text)
    return right - left


def word_wrap(text: str, font: ImageFont.FreeTypeFont, max_w: float) -> list[str]:
    """Greedy word-fit wrap. Single words wider than max_w are kept on their own line."""
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        trial = current + " " + word
        if _text_width(trial, font) <= max_w:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def fit_text_to_box(
    text: str,
    bbox: tuple[float, float, float, float],
    hints: FontHints | None,
    font_path: Path,
    font_size_override: int | None = None,
    line_spacing_override: float | None = None,
    alignment: str = "center",
) -> FitResult:
    """Binary-search the largest font size whose wrapped lines fit inside bbox."""
    x0, y0, x1, y1 = bbox
    box_w = max(1.0, x1 - x0)
    box_h = max(1.0, y1 - y0)

    pad = max(2.0, min(box_w, box_h) * PADDING_RATIO)
    inner_w = max(1.0, box_w - 2 * pad)
    inner_h = max(1.0, box_h - 2 * pad)

    line_spacing = line_spacing_override if line_spacing_override is not None else (hints.line_spacing if hints else 1.1)

    if font_size_override is not None and font_size_override >= MIN_FONT_SIZE:
        size = font_size_override
        font = ImageFont.truetype(str(font_path), size)
        lines = word_wrap(text, font, inner_w)
        ascent, descent = font.getmetrics()
        line_h = (ascent + descent) * line_spacing
        return FitResult(font_size=size, lines=lines, line_height=line_h, ascent=ascent)

    # Vertical-source hints (Japanese) calibrate to square glyphs stacked
    # column-wise; applying them to horizontal English produces a search
    # ceiling far higher than the bubble can hold. Fall back to the geometric
    # default in that case.
    use_hint_size = hints and hints.font_size > 0 and hints.direction != "vertical"
    start_size = int(hints.font_size * 0.7) if use_hint_size else int(box_h * 0.35)
    start_size = max(MIN_FONT_SIZE, min(start_size, int(inner_h)))
    if start_size < MIN_FONT_SIZE:
        start_size = MIN_FONT_SIZE

    lo, hi = MIN_FONT_SIZE, max(MIN_FONT_SIZE, start_size)
    best = MIN_FONT_SIZE
    best_lines: list[str] = []
    best_metrics: tuple[int, int] = (0, 0)

    while lo <= hi:
        size = (lo + hi) // 2
        font = ImageFont.truetype(str(font_path), size)
        lines = word_wrap(text, font, inner_w)
        ascent, descent = font.getmetrics()
        line_h = (ascent + descent) * line_spacing
        total_h = len(lines) * line_h
        max_line_w = max((_text_width(line, font) for line in lines), default=0)

        if max_line_w <= inner_w and total_h <= inner_h:
            best = size
            best_lines = lines
            best_metrics = (ascent, descent)
            lo = size + 1
        else:
            hi = size - 1

    if not best_lines:
        # Even MIN_FONT_SIZE didn't fit: render anyway at MIN_FONT_SIZE.
        font = ImageFont.truetype(str(font_path), MIN_FONT_SIZE)
        best_lines = word_wrap(text, font, inner_w)
        best_metrics = font.getmetrics()

    ascent, descent = best_metrics
    line_h = (ascent + descent) * line_spacing
    return FitResult(font_size=best, lines=best_lines, line_height=line_h, ascent=ascent)
