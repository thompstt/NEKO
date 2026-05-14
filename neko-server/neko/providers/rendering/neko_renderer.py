from __future__ import annotations

import io
from importlib.resources import files
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TranslatedText
from neko.providers.base import RendererProvider
from neko.providers.rendering._layout import fit_text_to_box


class NekoRenderer(RendererProvider):
    name = "neko-renderer"
    stage = PipelineStage.RENDER
    resource_type = ResourceType.CPU

    DEFAULT_STROKE_WIDTH = 2

    def __init__(self, font_path: str | None = None) -> None:
        self._font_path = font_path
        self._resolved_font_path: Path | None = None
        self._loaded = False

    async def load(self, progress_callback=None) -> None:
        if self._font_path:
            path = Path(self._font_path).expanduser()
        else:
            ref = files("neko") / "assets" / "fonts" / "Bangers-Regular.ttf"
            path = Path(str(ref))
        if not path.is_file():
            raise RuntimeError(f"Font file not found: {path}")
        ImageFont.truetype(str(path), 24)
        self._resolved_font_path = path
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    async def render(self, image: bytes, translations: list[TranslatedText]) -> bytes:
        img = Image.open(io.BytesIO(image)).convert("RGB")
        draw = ImageDraw.Draw(img)

        for t in translations:
            text = (t.translated_text or "").strip()
            if not text:
                continue
            region = t.original.region
            hints = region.font_hints
            bbox = region.bounding_box

            fit = fit_text_to_box(text, bbox, hints, self._resolved_font_path)
            font = ImageFont.truetype(str(self._resolved_font_path), fit.font_size)

            x0, y0, x1, y1 = bbox
            cx = (x0 + x1) / 2
            cy = (y0 + y1) / 2

            total_h = len(fit.lines) * fit.line_height
            y = cy - total_h / 2

            text_color = tuple(hints.text_color) if hints else (0, 0, 0)
            if hints and hints.stroke_width > 0:
                stroke_width = int(hints.stroke_width)
            else:
                stroke_width = self.DEFAULT_STROKE_WIDTH
            stroke_fill = tuple(hints.stroke_color) if hints else (255, 255, 255)

            for line in fit.lines:
                left, _, right, _ = font.getbbox(line)
                line_w = right - left
                x = cx - line_w / 2
                draw.text(
                    (x, y),
                    line,
                    font=font,
                    fill=text_color,
                    stroke_width=stroke_width,
                    stroke_fill=stroke_fill,
                )
                y += fit.line_height

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
