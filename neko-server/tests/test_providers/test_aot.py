from __future__ import annotations

import pytest
import torch

from neko.core.enums import PipelineStage, ResourceType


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
