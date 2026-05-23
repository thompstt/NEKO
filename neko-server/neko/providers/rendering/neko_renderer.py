from __future__ import annotations

import io
from importlib.resources import files
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TranslatedText
from neko.providers.base import RendererProvider
from neko.providers.rendering._layout import fit_text_to_box
from neko.runtime.perf import phase


class NekoRenderer(RendererProvider):
    name = "neko-renderer"
    stage = PipelineStage.RENDER
    resource_type = ResourceType.CPU

    def __init__(self, font_path: str | None = None) -> None:
        self._font_path = font_path
        self._resolved_font_path: Path | None = None
        self._loaded = False

    async def load(self, progress_callback=None) -> None:
        if self._font_path:
            path = Path(self._font_path).expanduser()
        else:
            # Match the client preview default in TextLayer.tsx / fonts.ts.
            ref = files("neko") / "assets" / "fonts" / "ComicNeue-Regular.ttf"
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

    async def render(
        self,
        image: bytes,
        translations: list[TranslatedText],
        overrides: list | None = None,
        *,
        progress=None,
    ) -> bytes:
        from neko.api.fonts import resolve_font_path
        from neko.core.models import TextOverride

        async with phase("preprocess"):
            override_map: dict[int, TextOverride] = {}
            if overrides:
                for o in overrides:
                    if isinstance(o, TextOverride):
                        override_map[o.region_index] = o
                    elif isinstance(o, dict):
                        override_map[o["region_index"]] = TextOverride(**o)

            img = Image.open(io.BytesIO(image)).convert("RGB")
            draw = ImageDraw.Draw(img)

        total = len(translations)
        async with phase("inference"):
            for i, t in enumerate(translations):
                override = override_map.get(i)
                text = (override.text if override and override.text is not None
                        else (t.translated_text or "")).strip()
                if not text:
                    if progress and total:
                        progress((i + 1) / total, f"rendering text {i + 1} of {total}")
                    continue
                region = t.original.region
                hints = region.font_hints
                bbox = region.bounding_box

                if override and override.font_family:
                    font_path = resolve_font_path(override.font_family)
                else:
                    font_path = self._resolved_font_path

                x0, y0, x1, y1 = bbox
                if override and override.offset_x:
                    x0 += override.offset_x
                    x1 += override.offset_x
                if override and override.offset_y:
                    y0 += override.offset_y
                    y1 += override.offset_y

                alignment = "center"
                if override and override.alignment:
                    alignment = override.alignment

                if hints and hints.direction != "vertical":
                    line_spacing_val = hints.line_spacing
                else:
                    line_spacing_val = 1.1
                if override and override.line_spacing is not None:
                    line_spacing_val = override.line_spacing

                fit = fit_text_to_box(
                    text, (x0, y0, x1, y1), hints, font_path,
                    font_size_override=override.font_size if override else None,
                    line_spacing_override=line_spacing_val,
                    alignment=alignment,
                )
                font = ImageFont.truetype(str(font_path), fit.font_size)

                cx = (x0 + x1) / 2
                cy = (y0 + y1) / 2

                total_h = len(fit.lines) * fit.line_height
                y = cy - total_h / 2

                if override and override.font_color:
                    text_color = _hex_to_rgb(override.font_color)
                else:
                    text_color = (0, 0, 0)

                # Mirror the client default in TextLayer.tsx: stroke is
                # proportional to the fitted font size. Detected hints values
                # (stroke_width / stroke_color) are sampled from the page and
                # often surprise the user, so we only use them via an explicit
                # override.
                stroke_width = max(1, int(round(fit.font_size * 0.08)))
                stroke_fill = (255, 255, 255)

                if override and override.stroke_color:
                    stroke_fill = _hex_to_rgb(override.stroke_color)
                if override and override.stroke_width is not None:
                    stroke_width = max(0, int(round(override.stroke_width)))

                for line in fit.lines:
                    left, _, right, _ = font.getbbox(line)
                    line_w = right - left

                    if alignment == "left":
                        lx = x0 + max(2.0, min(x1 - x0, y1 - y0) * 0.05)
                    elif alignment == "right":
                        lx = x1 - line_w - max(2.0, min(x1 - x0, y1 - y0) * 0.05)
                    else:
                        lx = cx - line_w / 2

                    draw.text(
                        (lx, y),
                        line,
                        font=font,
                        fill=text_color,
                        stroke_width=stroke_width,
                        stroke_fill=stroke_fill,
                    )
                    y += fit.line_height

                if progress and total:
                    progress((i + 1) / total, f"rendering text {i + 1} of {total}")

        async with phase("postprocess"):
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    """Convert '#rrggbb' or 'rrggbb' to (r, g, b) tuple."""
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
