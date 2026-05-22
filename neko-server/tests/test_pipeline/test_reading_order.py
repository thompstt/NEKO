"""Tests for neko.pipeline.reading_order.sort_for_reading."""
from __future__ import annotations

from neko.core.enums import BlockType, RegionType
from neko.core.models import TextRegion
from neko.pipeline.reading_order import sort_for_reading


def _region(x0: float, y0: float, x1: float, y1: float,
            region_type: RegionType = RegionType.BUBBLE) -> TextRegion:
    """Helper: build a TextRegion with sensible defaults."""
    return TextRegion(
        bounding_box=(x0, y0, x1, y1),
        region_type=region_type,
        block_type=BlockType.TEXT,
        confidence=0.9,
    )


def test_empty_list():
    assert sort_for_reading([]) == []


def test_single_region():
    r = _region(0, 0, 100, 100)
    assert sort_for_reading([r]) == [r]


def test_horizontal_row_rtl():
    """Three bubbles in one visual row sort right-to-left."""
    left = _region(0, 100, 100, 200)
    middle = _region(150, 100, 250, 200)
    right = _region(300, 100, 400, 200)
    out = sort_for_reading([left, middle, right])
    assert out == [right, middle, left]


def test_vertical_column():
    """Three bubbles stacked vertically sort top-to-bottom."""
    top = _region(100, 0, 200, 100)
    middle = _region(100, 200, 200, 300)
    bottom = _region(100, 400, 200, 500)
    out = sort_for_reading([bottom, top, middle])
    assert out == [top, middle, bottom]


def test_two_by_two_grid():
    """Four bubbles in a 2x2 grid: top-right, top-left, bottom-right, bottom-left."""
    top_left = _region(0, 0, 100, 100)
    top_right = _region(300, 0, 400, 100)
    bottom_left = _region(0, 400, 100, 500)
    bottom_right = _region(300, 400, 400, 500)
    out = sort_for_reading([top_left, top_right, bottom_left, bottom_right])
    assert out == [top_right, top_left, bottom_right, bottom_left]


def test_staggered_band_tolerance():
    """Y-centroids within 0.5 * median_h band together; beyond it, separate bands."""
    # Median height in this set is 100. Tolerance = 50.
    # a and b are within 50 of each other in Y-centroid, so they band together.
    # c is 200 below; it forms a new band.
    a = _region(0, 100, 100, 200)        # y-centroid 150
    b = _region(300, 130, 400, 230)      # y-centroid 180 (delta 30 from a)
    c = _region(150, 380, 250, 480)      # y-centroid 430 (delta 250)
    out = sort_for_reading([a, b, c])
    # Band 1: a, b → RTL → [b, a]
    # Band 2: c
    assert out == [b, a, c]


def test_mixed_heights_same_row():
    """A tall narration alongside short bubbles still sorts RTL within the row."""
    # Median height = 100. Tolerance = 50.
    # Tall region's Y-centroid is at 150; short regions also around 150 — all band together.
    tall = _region(50, 50, 200, 250)         # h=200, y-centroid 150
    short_left = _region(250, 100, 350, 200)   # y-centroid 150
    short_right = _region(400, 100, 500, 200)  # y-centroid 150
    out = sort_for_reading([tall, short_left, short_right])
    assert out == [short_right, short_left, tall]
