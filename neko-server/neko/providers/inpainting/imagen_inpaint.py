"""Text removal via Imagen mask-based editing on Vertex AI.

Sends the page plus a user-provided text mask with
EDIT_MODE_INPAINT_REMOVAL. Because generative editing can subtly redraw
art anywhere, the result is composited back over the original so only
masked pixels change.
"""
from __future__ import annotations

import io
import logging
from typing import Any

import numpy as np
from PIL import Image
from google.genai import types
from google.genai.types import MaskReferenceImage, RawReferenceImage

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion
from neko.providers.base import InpainterProvider
from neko.providers.gcloud import ADC_HELP, make_client, resolve_project, with_retry
from neko.providers.inpainting.mask_utils import build_text_mask
from neko.runtime.perf import phase

log = logging.getLogger(__name__)

PROMPT = "clean empty background, original artwork without any text or lettering"


class ImagenInpainter(InpainterProvider):
    name = "imagen-inpaint"
    stage = PipelineStage.INPAINT
    resource_type = ResourceType.NETWORK

    def __init__(self, project: str | None, location: str, model: str) -> None:
        self._project = project
        self._location = location
        self._model = model
        self._client = None

    async def load(self, progress_callback=None) -> None:
        project = resolve_project(self._project)
        if project is None:
            raise RuntimeError(ADC_HELP)
        self._client = make_client(project, self._location)

    async def unload(self) -> None:
        self._client = None

    @property
    def is_loaded(self) -> bool:
        return self._client is not None

    async def inpaint(
        self,
        image: bytes,
        regions: list[TextRegion],
        mask_data: Any = None,
        *,
        progress=None,
    ) -> bytes:
        if not self.is_loaded:
            raise RuntimeError("ImagenInpainter.inpaint() called before load()")
        if progress:
            progress(0.0, "preparing mask…")

        async with phase("preprocess"):
            pil_img = Image.open(io.BytesIO(image)).convert("RGB")
            img_np = np.array(pil_img)
            h, w = img_np.shape[:2]

            # Re-encode to PNG: the page may be WebP/other (e.g. hitomi.la
            # downloads), but Imagen editing only ingests PNG/JPEG. The Gemini
            # stages tolerate WebP; Imagen does not, so normalise here.
            src_buf = io.BytesIO()
            pil_img.save(src_buf, format="PNG")
            src_png = src_buf.getvalue()

            mask_np = build_text_mask(h, w, regions, mask_data)
            if mask_np.max() == 0:
                if progress:
                    progress(1.0, "filling background…")
                return src_png

            mask_buf = io.BytesIO()
            Image.fromarray(mask_np).save(mask_buf, format="PNG")

            raw_ref = RawReferenceImage(
                reference_id=1,
                reference_image=types.Image(
                    image_bytes=src_png, mime_type="image/png"
                ),
            )
            mask_ref = MaskReferenceImage(
                reference_id=2,
                reference_image=types.Image(image_bytes=mask_buf.getvalue()),
                config=types.MaskReferenceConfig(
                    mask_mode="MASK_MODE_USER_PROVIDED",
                    mask_dilation=0.0,
                ),
            )

        if progress:
            progress(0.3, "filling background…")

        async with phase("inference"):
            response = await with_retry(
                lambda: self._client.aio.models.edit_image(
                    model=self._model,
                    prompt=PROMPT,
                    reference_images=[raw_ref, mask_ref],
                    config=types.EditImageConfig(
                        edit_mode="EDIT_MODE_INPAINT_REMOVAL",
                        number_of_images=1,
                        include_rai_reason=True,
                        output_mime_type="image/png",
                    ),
                )
            )

        async with phase("postprocess"):
            generated = getattr(response, "generated_images", None) or []
            first = generated[0] if generated else None
            image_obj = getattr(first, "image", None) if first is not None else None
            out_bytes = getattr(image_obj, "image_bytes", None) if image_obj is not None else None
            if not out_bytes:
                # A filtered/empty edit comes back as a prediction with no (or
                # empty) image bytes; surface the reason instead of letting PIL
                # fail later with "cannot identify image file".
                rai = getattr(first, "rai_filtered_reason", None) if first is not None else None
                raise RuntimeError(
                    "imagen-inpaint returned no image — likely blocked by a "
                    f"safety filter (reason: {rai}). Switch the inpaint stage "
                    "to 'lama' or 'aot' for this page."
                )
            out_img = Image.open(io.BytesIO(out_bytes)).convert("RGB")
            if out_img.size != (w, h):
                log.info(
                    "imagen-inpaint: resizing response %s back to %s",
                    out_img.size, (w, h),
                )
                out_img = out_img.resize((w, h), Image.LANCZOS)
            out_np = np.array(out_img)

            # Composite: only masked pixels take the edited result.
            mask_3 = (mask_np > 0)[..., None]
            composite = np.where(mask_3, out_np, img_np)

            buf = io.BytesIO()
            Image.fromarray(composite).save(buf, format="PNG")
            if progress:
                progress(1.0, "filling background…")
            return buf.getvalue()
