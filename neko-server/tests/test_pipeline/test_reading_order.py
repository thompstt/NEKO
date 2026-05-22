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
