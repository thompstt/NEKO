from __future__ import annotations

import numpy as np

from neko.core.enums import BlockType, RegionType
from neko.core.models import TextRegion
from neko.providers.inpainting.mask_utils import build_text_mask


def _region(x0, y0, x1, y1) -> TextRegion:
    return TextRegion(
        bounding_box=(x0, y0, x1, y1),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )


def test_boxes_fill_without_seg_mask():
    mask = build_text_mask(100, 200, [_region(10, 20, 30, 40)], None)
    assert mask.shape == (100, 200)
    assert mask.dtype == np.uint8
    assert mask[30, 20] == 255      # inside box
    assert mask[10, 10] == 0        # outside box

def test_seg_mask_gates_box_interior():
    seg = np.zeros((100, 200), dtype=np.uint8)
    seg[25:35, 15:25] = 255  # only a sub-area of the region is text
    mask = build_text_mask(100, 200, [_region(10, 20, 50, 60)], seg)
    assert mask[30, 20] == 255      # in seg mask AND in box (pre-dilation)
    # Far corner of the box, not in seg mask and beyond dilation reach:
    assert mask[58, 48] == 0

def test_seg_mask_with_wrong_shape_is_ignored():
    seg = np.full((10, 10), 255, dtype=np.uint8)  # wrong shape
    mask = build_text_mask(100, 200, [_region(10, 20, 30, 40)], seg)
    assert mask[30, 20] == 255      # falls back to box fill

def test_clamps_regions_to_bounds():
    mask = build_text_mask(50, 50, [_region(-10, -10, 100, 100)], None)
    assert mask.shape == (50, 50)
    assert mask.max() == 255

def test_empty_regions_gives_empty_mask():
    mask = build_text_mask(50, 50, [], None)
    assert mask.max() == 0
