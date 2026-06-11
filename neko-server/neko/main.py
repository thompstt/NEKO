"""App factory for neko-server."""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s: %(message)s")
log = logging.getLogger(__name__)

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse
from starlette.staticfiles import StaticFiles

from neko.api.pages import pages_router
from neko.api.pipeline import pipeline_router
from neko.api.config import config_router
from neko.api.events import events_router
from neko.api.fonts import fonts_router
from neko.api.gallery import gallery_router
from neko.api.library import library_router
from neko.runtime.config import ServerConfig
from neko.runtime.library_store import LibraryStore
from neko.runtime.event_bus import EventBus
from neko.runtime.model_registry import ModelRegistry
from neko.runtime.download_manager import DownloadManager
from neko.runtime import hf_resolver, ranged_transfer
from neko.core.enums import PipelineStage
from neko.runtime.registry import ProviderRegistry
from neko.runtime.device import torch_device, onnx_providers, coreml_options, quiet_ort_logging
from neko.pipeline.session import SessionManager
from neko.pipeline.scheduler import PipelineScheduler


# ---------------------------------------------------------------------------
# Auth Middleware
# ---------------------------------------------------------------------------


class AuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, token: str | None):
        super().__init__(app)
        self.token = token

    async def dispatch(self, request, call_next):
        if self.token is None:
            return await call_next(request)
        auth = request.headers.get("Authorization", "")
        if auth == f"Bearer {self.token}":
            return await call_next(request)
        return JSONResponse(status_code=401, content={"detail": "Unauthorized"})


class _SpaStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            # Serve index.html only for extensionless paths (client routes);
            # missing assets keep their honest 404.
            if exc.status_code == 404 and "." not in path.rsplit("/", 1)[-1]:
                return await super().get_response("index.html", scope)
            raise


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------


def create_app(config_path=None, env_file=None) -> FastAPI:
    """Create and configure the FastAPI application."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Load config. If no explicit path was passed, look for a
        # neko-config.toml in the current working directory — that's where
        # `uvicorn neko.main:create_app --factory` is normally run from. A
        # discovered path is necessary for live edits (PUT /config) to
        # persist back to disk.
        effective_config_path = config_path
        if effective_config_path is None:
            default = Path("neko-config.toml")
            if default.exists():
                effective_config_path = default

        config_kwargs: dict = {}
        if effective_config_path is not None:
            config_kwargs["config_path"] = effective_config_path
        if env_file is not None:
            config_kwargs["_env_file"] = env_file

        config = ServerConfig(**config_kwargs)

        # Create runtime components
        event_bus = EventBus()
        registry = ProviderRegistry(event_bus)
        sessions = SessionManager(Path(config.sessions_dir).expanduser())
        sessions.hydrate()
        library = LibraryStore(Path(config.library_path).expanduser())
        scheduler = PipelineScheduler(
            registry,
            sessions,
            gpu=config.gpu_concurrency,
            cpu=config.cpu_concurrency,
            network=config.network_concurrency,
            ocr_region_types=config.ocr_region_types,
            translate_region_types=config.translate_region_types,
            inpaint_region_types=config.inpaint_region_types,
            mask_cleanup_region_types=config.mask_cleanup_region_types,
            mask_cleanup_dilation_px=config.mask_cleanup_dilation_px,
            event_bus=event_bus,
        )

        # Provider imports
        from neko.providers.detection.rtdetr_detector import RTDETRDetector
        from neko.providers.detection.ctd_segmenter import CTDSegmenter
        from neko.providers.detection.font_detector import FontDetector
        from neko.providers.ocr.paddle_ocr_vl import PaddleOCRVLProvider
        from neko.providers.ocr.manga_ocr import MangaOcrProvider
        from neko.providers.inpainting.lama import LaMaProvider
        from neko.providers.inpainting.aot import AOTProvider
        from neko.providers.translation.deepl import DeepLTranslator
        from neko.providers.translation.google_translate import GoogleTranslator
        from neko.providers.rendering.neko_renderer import NekoRenderer
        from neko.providers.detection.gemini_detector import GeminiDetector
        from neko.providers.ocr.gemini_ocr import GeminiOCRProvider
        from neko.providers.translation.gemini_translate import GeminiTranslator
        from neko.providers.inpainting.imagen_inpaint import ImagenInpainter

        # Model registry: builtin entries that the UI can offer for download
        model_registry = ModelRegistry(cache_dir=Path(config.model_cache_dir).expanduser())
        model_registry.add(
            repo_id="ogkalu/comic-text-and-bubble-detector",
            filename="detector.onnx",
            stage="detect",
            builtin=True,
        )
        model_registry.add(
            repo_id="mayocream/comic-text-detector-onnx",
            filename="comic-text-detector.onnx",
            stage="detect",
            builtin=True,
        )
        model_registry.add(
            repo_id="ogkalu/yuzumarker-font-detection-onnx",
            filename="font-detector.onnx",
            stage="detect",
            builtin=True,
        )
        model_registry.add(
            repo_id=LaMaProvider.HF_REPO,
            filename=LaMaProvider.HF_FILE,
            stage="inpaint",
            builtin=True,
        )
        model_registry.add(
            repo_id=AOTProvider.HF_REPO,
            filename=AOTProvider.HF_FILE,
            stage="inpaint",
            builtin=True,
        )
        # PaddleOCR-VL is a bundle: main LM GGUF + mmproj sidecar (vision
        # encoder + projector). Neither file is usable alone, so register
        # them as a single entry — clicking Download in Settings fetches
        # both at once.
        model_registry.add(
            repo_id=PaddleOCRVLProvider.HF_REPO_MODEL,
            filename=PaddleOCRVLProvider.HF_FILE_MODEL,
            stage="ocr",
            builtin=True,
            extra_files=[PaddleOCRVLProvider.HF_FILE_MMPROJ],
        )
        # manga-ocr is a bundle too: encoder + decoder ONNX + processor / gen
        # configs from the onnx-community repo, plus tokenizer files from the
        # kha-white repo. Register as two entries (one per repo) since
        # ModelRegistry.add() takes a single repo_id; both must be present
        # for the provider to load.
        model_registry.add(
            repo_id=MangaOcrProvider.HF_REPO_ONNX,
            filename=MangaOcrProvider.HF_FILE_ENCODER,
            stage="ocr",
            builtin=True,
            extra_files=[
                MangaOcrProvider.HF_FILE_DECODER,
                MangaOcrProvider.HF_FILE_PROCESSOR,
                MangaOcrProvider.HF_FILE_GEN_CONFIG,
                MangaOcrProvider.HF_FILE_ONNX_CONFIG,
            ],
        )
        model_registry.add(
            repo_id=MangaOcrProvider.HF_REPO_TOKENIZER,
            filename=MangaOcrProvider.HF_FILE_VOCAB,
            stage="ocr",
            builtin=True,
            extra_files=[
                MangaOcrProvider.HF_FILE_TOKENIZER_CFG,
                MangaOcrProvider.HF_FILE_SPECIAL_TOKENS,
            ],
        )

        # Download manager — handles HuggingFace downloads with parallel
        # ranged transfers, resume across restarts, and an SSE-driven UI.
        download_manager = DownloadManager(
            cache_dir=Path(config.model_cache_dir).expanduser(),
            event_bus=event_bus,
            registry=model_registry,
            resolver=hf_resolver,
            transfer=ranged_transfer.fetch,
        )
        await download_manager.start()

        # Late-bind the model registry so list_providers() can resolve each
        # provider's HF_REPOS to model IDs for the Settings UI.
        registry.attach_model_registry(model_registry)

        # Auto-detect hardware
        device = torch_device()
        quiet_ort_logging()
        ort_providers_gpu = onnx_providers()
        ort_providers_ctd = onnx_providers(want_coreml=True)
        ort_providers_cpu_only = ["CPUExecutionProvider"]
        ctd_provider_options = coreml_options("ctd", providers=ort_providers_ctd)

        # Register all providers (not loaded, just registered)
        registry.register(RTDETRDetector(downloads=download_manager, onnx_providers=ort_providers_gpu))
        registry.register(CTDSegmenter(
            downloads=download_manager,
            onnx_providers=ort_providers_ctd,
            provider_options=ctd_provider_options,
            tiled=config.ctd_tiled,
            tile_overlap=config.ctd_tile_overlap,
        ))
        registry.register(FontDetector(downloads=download_manager, onnx_providers=ort_providers_gpu))
        registry.register(PaddleOCRVLProvider(downloads=download_manager))
        registry.register(MangaOcrProvider(downloads=download_manager, onnx_providers=ort_providers_cpu_only))
        registry.register(LaMaProvider(downloads=download_manager, device=device))
        registry.register(AOTProvider(downloads=download_manager, device=device))
        registry.register(DeepLTranslator(api_key=config.deepl_api_key))
        registry.register(GoogleTranslator(api_key=config.google_api_key))
        registry.register(NekoRenderer(font_path=config.font_path))
        # Google Cloud (Vertex AI) providers — ADC-authenticated, eligible
        # only when `gcloud auth application-default login` has been run.
        registry.register(GeminiDetector(
            project=config.gcloud_project,
            location=config.gcloud_location,
            model=config.gcloud_detect_model,
        ))
        registry.register(GeminiOCRProvider(
            project=config.gcloud_project,
            location=config.gcloud_location,
            model=config.gcloud_ocr_model,
        ))
        registry.register(GeminiTranslator(
            project=config.gcloud_project,
            location=config.gcloud_location,
            model=config.gcloud_translate_model,
        ))
        registry.register(ImagenInpainter(
            project=config.gcloud_project,
            location=config.gcloud_location,
            model=config.gcloud_inpaint_model,
        ))

        for stage, name in config.active_providers.items():
            try:
                await registry.set_active(stage, name)
            except KeyError:
                log.warning(
                    "Configured provider '%s' for stage '%s' is not registered; "
                    "stage will have no active provider until reconfigured.",
                    name, stage.value,
                )

        # Eagerly preload every stage so the first page run pays no
        # model-load latency. Per-stage role chains live in registry.py
        # FALLBACK_ORDER; preload_with_fallback walks them, swaps _active
        # to whichever provider loads, and emits model_loaded /
        # model_load_error events for the frontend to toast. Failures are
        # non-fatal — the user can re-download or fix credentials and the
        # rest of the pipeline stays usable.
        await registry.preload_with_fallback(PipelineStage.DETECT, "primary")
        await registry.preload_with_fallback(PipelineStage.DETECT, "segmenter")
        await registry.preload_with_fallback(PipelineStage.DETECT, "font_detector")
        await registry.preload_with_fallback(PipelineStage.OCR, "primary")
        await registry.preload_with_fallback(PipelineStage.TRANSLATE, "primary")
        await registry.preload_with_fallback(PipelineStage.INPAINT, "primary")
        await registry.preload_with_fallback(PipelineStage.RENDER, "primary")

        # Attach to app.state
        app.state.config = config
        app.state.event_bus = event_bus
        app.state.registry = registry
        app.state.sessions = sessions
        app.state.library = library
        app.state.scheduler = scheduler
        app.state.model_registry = model_registry
        app.state.download_manager = download_manager

        try:
            yield
        finally:
            await download_manager.shutdown()

    app = FastAPI(title="NEKO Server", version="0.1.0", lifespan=lifespan)

    # Middlewares
    auth_token = os.environ.get("NEKO_AUTH_TOKEN")
    app.add_middleware(AuthMiddleware, token=auth_token)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Routers — new /api prefix
    api = APIRouter(prefix="/api")
    api.include_router(pages_router)
    api.include_router(pipeline_router)
    api.include_router(config_router)
    api.include_router(events_router)
    api.include_router(fonts_router)
    api.include_router(gallery_router)
    api.include_router(library_router)
    app.include_router(api)

    # Legacy routes (backward compat for Swift client)
    app.include_router(pages_router)
    app.include_router(pipeline_router)
    app.include_router(config_router)
    app.include_router(events_router)
    app.include_router(fonts_router)
    app.include_router(gallery_router)

    # Serve web frontend if built (neko-server/neko/main.py -> repo root / neko-web/dist).
    # Unknown paths fall back to index.html so client-side routes survive a
    # refresh / deep link on another device.
    _static = Path(__file__).resolve().parent.parent.parent / "neko-web" / "dist"
    if _static.is_dir():
        app.mount("/", _SpaStaticFiles(directory=str(_static), html=True))

    return app
