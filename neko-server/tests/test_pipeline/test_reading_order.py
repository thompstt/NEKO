"""Tests for neko.pipeline.reading_order.sort_for_reading."""
from __future__ import annotations

from neko.core.enums import BlockType, RegionType
from neko.core.models import FontHints, TextRegion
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


def test_captions_sort_before_bubbles():
    """A caption near page bottom still comes before a bubble near page top."""
    bubble_top = _region(100, 0, 200, 100, region_type=RegionType.BUBBLE)
    caption_bottom = _region(100, 500, 200, 600, region_type=RegionType.CAPTION)
    out = sort_for_reading([bubble_top, caption_bottom])
    assert out == [caption_bottom, bubble_top]


def test_sfx_groups_with_bubbles():
    """SFX and bubbles share tier 2 and interleave by position."""
    bubble = _region(300, 100, 400, 200, region_type=RegionType.BUBBLE)
    sfx = _region(50, 100, 150, 200, region_type=RegionType.SFX)
    out = sort_for_reading([sfx, bubble])
    # Same band; bubble (x-centroid 350) is right of sfx (x-centroid 100).
    assert out == [bubble, sfx]


def test_deterministic():
    """Same input twice produces the same output, even when centroids tie."""
    regions = [
        _region(0, 0, 100, 100),
        _region(100, 0, 200, 100),   # ties on y-centroid with region 0
        _region(200, 0, 300, 100),   # ties on y-centroid with region 0
        _region(0, 200, 100, 300),
    ]
    first = sort_for_reading(regions)
    second = sort_for_reading(regions)
    assert first == second


def test_preserves_attributes():
    """confidence, font_hints, routing survive the sort."""
    hints = FontHints(
        text_color=(0, 0, 0),
        stroke_color=(255, 255, 255),
        stroke_width=2.0,
        font_size=16.0,
        line_spacing=1.2,
        direction="vertical",
        angle=0.0,
    )
    decorated = TextRegion(
        bounding_box=(100, 100, 200, 200),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=0.42,
        font_hints=hints,
        routing={"ocr": True, "translate": False},
    )
    plain = _region(300, 100, 400, 200)
    out = sort_for_reading([decorated, plain])
    # Same band, RTL — plain (x-centroid 350) before decorated (x-centroid 150).
    assert out == [plain, decorated]
    # And the decorated region's attributes are untouched.
    found = next(r for r in out if r.confidence == 0.42)
    assert found.font_hints == hints
    assert found.routing == {"ocr": True, "translate": False}
