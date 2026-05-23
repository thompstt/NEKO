import io
from unittest.mock import MagicMock

import pytest
import numpy as np
from PIL import Image

from neko.core.enums import BlockType, PipelineStage, RegionType, ResourceType
from neko.core.models import TextRegion
from neko.providers.inpainting.lama import LaMaProvider


class TestLaMaProviderMetadata:
    def test_name(self):
        assert LaMaProvider.name == "lama"

    def test_stage(self):
        assert LaMaProvider.stage == PipelineStage.INPAINT

    def test_resource_type(self):
        assert LaMaProvider.resource_type == ResourceType.GPU

    def test_not_loaded_initially(self):
        provider = LaMaProvider(downloads=None)
        assert not provider.is_loaded


def _png(size=(120, 120), color="white"):
    img = Image.new("RGB", size, color)
    buf = io.BytesIO(); img.save(buf, format="PNG")
    return buf.getvalue()


def _region(x0=10.0, y0=10.0, x1=60.0, y1=60.0):
    return TextRegion(
        bounding_box=(x0, y0, x1, y1),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )


@pytest.mark.asyncio
async def test_progress_emits_phase_checkpoints():
    p = LaMaProvider(downloads=None)
    # Stub model + bypass real inference: _run_lama returns input unchanged.
    p._model = MagicMock()
    p._run_lama = lambda img_np, mask_np: img_np

    events: list[tuple[float, str]] = []
    await p.inpaint(
        _png(),
        [_region()],
        mask_data=None,
        progress=lambda f, m: events.append((f, m)),
    )

    fractions = [round(f, 4) for f, _ in events]
    messages = [m for _, m in events]
    assert fractions[0] == 0.0
    assert fractions[-1] == 1.0
    assert fractions == sorted(fractions)
    assert "preparing mask…" in messages
    assert "filling background…" in messages
