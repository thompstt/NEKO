"""Text-mask construction shared by inpainting providers (AOT, imagen).

LaMa intentionally does not use this — it has its own multi-stage mask
pipeline (glyph-edge dilation + white-zone-bounded expansion).
"""
from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from neko.core.models import TextRegion


def build_text_mask(
    height: int,
    width: int,
    regions: list[TextRegion],
    mask_data: Any = None,
) -> np.ndarray:
    """Build a uint8 {0,255} text mask from region boxes.

    When *mask_data* is a (height, width) segmenter mask, box interiors are
    gated by it (only segmenter-positive pixels are masked) and the result
    is dilated to close glyph edges. Otherwise boxes are filled solid.
    """
    seg_mask = (
        mask_data
        if isinstance(mask_data, np.ndarray) and mask_data.shape == (height, width)
        else None
    )

    mask_np = np.zeros((height, width), dtype=np.uint8)
    for region in regions:
        x0, y0, x1, y1 = (int(v) for v in region.bounding_box)
        x0 = max(0, x0); y0 = max(0, y0); x1 = min(width, x1); y1 = min(height, y1)
        if seg_mask is not None:
            mask_np[y0:y1, x0:x1] = np.where(
                seg_mask[y0:y1, x0:x1] > 127, 255, mask_np[y0:y1, x0:x1]
            )
        else:
            mask_np[y0:y1, x0:x1] = 255

    if seg_mask is not None and np.count_nonzero(mask_np) > 0:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        mask_np = cv2.dilate(mask_np, kernel, iterations=2)

    return mask_np
