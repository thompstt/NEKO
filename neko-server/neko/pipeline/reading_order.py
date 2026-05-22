"""Geometric reading-order sort for detected regions.

The detector emits regions in raw model-output order. This module reorders
them so that ``regions[i]`` matches the order a reader would actually read
on the page (manga right-to-left, top-to-bottom). Captions are read first,
followed by bubbles and SFX together. See
``docs/superpowers/specs/2026-05-20-reading-order-design.md`` for the
design rationale.
"""
from __future__ import annotations

from neko.core.models import TextRegion


def sort_for_reading(regions: list[TextRegion]) -> list[TextRegion]:
    """Return ``regions`` reordered into reading order.

    Pure function — does not mutate the input.
    """
    if len(regions) <= 1:
        return list(regions)
    raise NotImplementedError("multi-region sort lands in later tasks")
