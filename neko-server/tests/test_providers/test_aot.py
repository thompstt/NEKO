from __future__ import annotations

import io
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import pytest
import torch
from PIL import Image

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion, RegionType, BlockType


def _make_image_bytes(w: int, h: int, color=(200, 200, 200)) -> bytes:
    img = Image.new("RGB", (w, h), color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _region(x0, y0, x1, y1):
    return TextRegion(
        bounding_box=(float(x0), float(y0), float(x1), float(y1)),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )


class TestAOTArchitecture:
    def test_aot_generator_forward_shape(self):
        from neko.providers.inpainting.aot import AOTGenerator

        net = AOTGenerator().eval()
        img = torch.zeros(1, 3, 128, 128)
        mask = torch.zeros(1, 1, 128, 128)
        with torch.no_grad():
            out = net(img, mask)
        assert out.shape == (1, 3, 128, 128)
        # Output is clipped to [-1, 1] in eval mode
        assert out.min().item() >= -1.0
        assert out.max().item() <= 1.0


class TestAOTProviderMetadata:
    def test_name_and_stage(self):
        from neko.providers.inpainting.aot import AOTProvider
        assert AOTProvider.name == "aot"
        assert AOTProvider.stage == PipelineStage.INPAINT
        assert AOTProvider.resource_type == ResourceType.GPU
        assert AOTProvider.HF_REPO == "mayocream/aot-inpainting"
        assert AOTProvider.HF_FILE == "model.safetensors"
        assert AOTProvider.MAX_SIDE == 1024
        assert AOTProvider.PAD_MOD == 8

    def test_not_loaded_initially(self):
        from neko.providers.inpainting.aot import AOTProvider
        p = AOTProvider(downloads=None)
        assert not p.is_loaded


class TestAOTProviderInpaint:
    @pytest.mark.asyncio
    async def test_empty_regions_returns_original(self):
        from neko.providers.inpainting.aot import AOTProvider
        p = AOTProvider(downloads=None)
        img_bytes = _make_image_bytes(32, 32, color=(123, 45, 67))
        out_bytes = await p.inpaint(img_bytes, regions=[])
        out_img = np.array(Image.open(io.BytesIO(out_bytes)))
        in_img = np.array(Image.open(io.BytesIO(img_bytes)))
        assert np.array_equal(in_img, out_img)

    @pytest.mark.asyncio
    async def test_mask_only_touches_masked_pixels(self):
        from neko.providers.inpainting.aot import AOTProvider
        p = AOTProvider(downloads=None)
        # Fake the loaded model: returns +1 in [-1, 1] → 255 (white) after denorm.

        def fake_forward(img_t, mask_t):
            return torch.ones_like(img_t)

        fake_model = MagicMock(side_effect=fake_forward)
        p._model = fake_model

        img_bytes = _make_image_bytes(80, 80, color=(50, 50, 50))
        region = _region(20, 20, 40, 40)
        out_bytes = await p.inpaint(img_bytes, regions=[region])

        out = np.array(Image.open(io.BytesIO(out_bytes)))
        # Inside mask → roughly white (255)
        inside = out[25:35, 25:35]
        assert inside.mean() > 240
        # Outside mask → original gray (50)
        outside = out[0:10, 0:10]
        assert abs(outside.mean() - 50) < 5

    @pytest.mark.asyncio
    async def test_downscale_when_above_max_side(self):
        from neko.providers.inpainting.aot import AOTProvider
        p = AOTProvider(downloads=None)

        captured_shape = {}

        def fake_forward(img_t, mask_t):
            captured_shape["hw"] = tuple(img_t.shape[-2:])
            return torch.zeros_like(img_t)

        fake_model = MagicMock(side_effect=fake_forward)
        p._model = fake_model

        img_bytes = _make_image_bytes(2048, 1024, color=(100, 100, 100))
        region = _region(100, 100, 200, 200)
        out_bytes = await p.inpaint(img_bytes, regions=[region])

        # Model saw input downscaled to max side <= 1024 (then padded to /8)
        assert captured_shape["hw"][0] <= 1024 + 8
        assert captured_shape["hw"][1] <= 1024 + 8
        # Output is back to original 2048x1024
        out = np.array(Image.open(io.BytesIO(out_bytes)))
        assert out.shape[:2] == (1024, 2048)

    @pytest.mark.asyncio
    async def test_tiny_input_raises_clear_error(self):
        from neko.providers.inpainting.aot import AOTProvider
        p = AOTProvider(downloads=None)
        p._model = MagicMock()  # not used — we should fail before forward

        img_bytes = _make_image_bytes(48, 48, color=(100, 100, 100))
        region = _region(10, 10, 30, 30)

        with pytest.raises(ValueError, match="min spatial dim"):
            await p.inpaint(img_bytes, regions=[region])

        p._model.assert_not_called()


class TestAOTProviderLoad:
    @pytest.mark.asyncio
    async def test_load_downloads_and_initializes_model(self, tmp_path):
        from safetensors.torch import save_file
        from neko.providers.inpainting.aot import AOTProvider

        weights_path = tmp_path / "model.safetensors"
        # Save an empty weights dict — load_state_dict uses strict=False so this is fine
        save_file({}, str(weights_path))

        fake_downloads = MagicMock()

        async def fake_ensure(repo, filename):
            return weights_path

        fake_downloads.ensure = fake_ensure

        p = AOTProvider(downloads=fake_downloads)
        assert not p.is_loaded
        await p.load()
        assert p.is_loaded
        assert p._model is not None


@pytest.mark.asyncio
async def test_progress_emits_phase_checkpoints():
    import io as _io
    from unittest.mock import MagicMock
    import numpy as np
    from PIL import Image
    import torch

    from neko.providers.inpainting.aot import AOTProvider
    from neko.core.models import TextRegion
    from neko.core.enums import BlockType, RegionType

    p = AOTProvider(downloads=None)
    # Stub _model with a forward that returns the input image tensor untouched.
    def _fake_forward(img_t, mask_t):
        return img_t
    p._model = MagicMock(side_effect=_fake_forward)
    p._model.__call__ = _fake_forward

    region = TextRegion(
        bounding_box=(20.0, 20.0, 80.0, 80.0),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=1.0,
    )
    img = Image.new("RGB", (200, 200), "white")
    buf = _io.BytesIO(); img.save(buf, format="PNG")

    events: list[tuple[float, str]] = []
    await p.inpaint(
        buf.getvalue(),
        [region],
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
