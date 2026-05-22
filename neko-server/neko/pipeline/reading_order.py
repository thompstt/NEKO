"""Geometric reading-order sort for detected regions.

The detector emits regions in raw model-output order. This module reorders
them so that ``regions[i]`` matches the order a reader would actually read
on the page (manga right-to-left, top-to-bottom). Captions are read first,
followed by bubbles and SFX together. See
``docs/superpowers/specs/2026-05-20-reading-order-design.md`` for the
design rationale.
"""
from __future__ import annotations

from statistics import median

from neko.core.enums import RegionType
from neko.core.models import TextRegion


def sort_for_reading(regions: list[TextRegion]) -> list[TextRegion]:
    """Return ``regions`` reordered into reading order.

    Pure function — does not mutate the input.
    """
    if len(regions) <= 1:
        return list(regions)

    captions: list[TextRegion] = []
    others: list[TextRegion] = []
    for r in regions:
        if r.region_type is RegionType.CAPTION:
            captions.append(r)
        else:
            others.append(r)

    return _sort_tier_rtl(captions) + _sort_tier_rtl(others)


def _sort_tier_rtl(tier: list[TextRegion]) -> list[TextRegion]:
    """Banded right-to-left sort over a single tier of regions."""
    if len(tier) <= 1:
        return list(tier)

    heights = [r.bounding_box[3] - r.bounding_box[1] for r in tier]
    band_tolerance = 0.5 * median(heights)

    # Stable sort ascending by Y-centroid. Stability ensures determinism
    # when two regions share a centroid.
    by_y = sorted(tier, key=_y_centroid)

    bands: list[list[TextRegion]] = []
    band_centroid_sum = 0.0
    band_count = 0
    for region in by_y:
        rc = _y_centroid(region)
        if bands and abs(rc - band_centroid_sum / band_count) <= band_tolerance:
            bands[-1].append(region)
            band_centroid_sum += rc
            band_count += 1
        else:
            bands.append([region])
            band_centroid_sum = rc
            band_count = 1

    out: list[TextRegion] = []
    for band in bands:
        # Within a band, sort by X-centroid descending (right-to-left).
        out.extend(sorted(band, key=_x_centroid, reverse=True))
    return out


def _y_centroid(r: TextRegion) -> float:
    _, y0, _, y1 = r.bounding_box
    return (y0 + y1) / 2.0


def _x_centroid(r: TextRegion) -> float:
    x0, _, x1, _ = r.bounding_box
    return (x0 + x1) / 2.0
