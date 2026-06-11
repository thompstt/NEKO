import pytest
import struct
import zlib
import numpy as np
from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import DetectionResult, TextRegion, RecognizedText, TranslatedText, RegionType, BlockType, FontHints
from neko.providers.base import DetectorProvider, OCRProvider, InpainterProvider, TranslatorProvider, RendererProvider, SegmenterProvider, FontDetectorProvider


class MockDetector(DetectorProvider):
    name = "mock-detector"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.CPU
    def __init__(self):
        self._loaded = False
    async def load(self, progress_callback=None):
        if progress_callback:
            progress_callback(0.5, "Loading mock detector")
            progress_callback(1.0, "Done")
        self._loaded = True
    async def unload(self):
        self._loaded = False
    @property
    def is_loaded(self) -> bool:
        return self._loaded
    async def detect(self, image: bytes, *, progress=None) -> DetectionResult:
        region = TextRegion(
            bounding_box=(10.0, 20.0, 100.0, 50.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.95,
        )
        return DetectionResult(regions=[region])


class MockOCR(OCRProvider):
    name = "mock-ocr"
    stage = PipelineStage.OCR
    resource_type = ResourceType.CPU
    def __init__(self):
        self._loaded = False
    async def load(self, progress_callback=None):
        self._loaded = True
    async def unload(self):
        self._loaded = False
    @property
    def is_loaded(self) -> bool:
        return self._loaded
    async def recognize(
        self, image: bytes, regions: list[TextRegion],
        *, progress=None,
    ) -> list[RecognizedText]:
        return [RecognizedText(region=r, text="こんにちは", confidence=0.9) for r in regions]


class MockTranslator(TranslatorProvider):
    name = "mock-translator"
    stage = PipelineStage.TRANSLATE
    resource_type = ResourceType.NETWORK
    def __init__(self):
        self._loaded = False
    async def load(self, progress_callback=None):
        self._loaded = True
    async def unload(self):
        self._loaded = False
    @property
    def is_loaded(self) -> bool:
        return self._loaded
    async def translate(
        self, texts: list[RecognizedText],
        *, image: bytes | None = None, progress=None,
    ) -> list[TranslatedText]:
        return [TranslatedText(original=t, translated_text="Hello") for t in texts]


class MockInpainter(InpainterProvider):
    name = "mock-inpainter"
    stage = PipelineStage.INPAINT
    resource_type = ResourceType.GPU
    def __init__(self):
        self._loaded = False
    async def load(self, progress_callback=None):
        self._loaded = True
    async def unload(self):
        self._loaded = False
    @property
    def is_loaded(self) -> bool:
        return self._loaded
    async def inpaint(
        self, image: bytes, regions: list[TextRegion], mask_data=None,
        *, progress=None,
    ) -> bytes:
        return image


class MockRenderer(RendererProvider):
    name = "mock-renderer"
    stage = PipelineStage.RENDER
    resource_type = ResourceType.CPU
    def __init__(self):
        self._loaded = False
    async def load(self, progress_callback=None):
        self._loaded = True
    async def unload(self):
        self._loaded = False
    @property
    def is_loaded(self) -> bool:
        return self._loaded
    async def render(
        self,
        image: bytes,
        translations: list[TranslatedText],
        overrides: list | None = None,
        *, progress=None,
    ) -> bytes:
        return image


class MockSegmenter(SegmenterProvider):
    name = "mock-segmenter"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.GPU
    role = "segmenter"
    def __init__(self):
        self._loaded = False
    async def load(self, progress_callback=None):
        self._loaded = True
    async def unload(self):
        self._loaded = False
    @property
    def is_loaded(self) -> bool:
        return self._loaded
    async def segment(self, image: bytes, *, progress=None) -> np.ndarray:
        return np.zeros((100, 100), dtype=np.uint8)


class MockFontDetector(FontDetectorProvider):
    name = "mock-font-detector"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.CPU
    role = "font_detector"
    def __init__(self):
        self._loaded = False
    async def load(self, progress_callback=None):
        self._loaded = True
    async def unload(self):
        self._loaded = False
    @property
    def is_loaded(self) -> bool:
        return self._loaded
    async def detect_fonts(self, image: bytes, regions: list[TextRegion], *, progress=None) -> list[FontHints]:
        return [
            FontHints(
                text_color=(0, 0, 0),
                stroke_color=(255, 255, 255),
                stroke_width=0.0,
                font_size=16.0,
                line_spacing=1.0,
                direction="vertical",
                angle=0.0,
            )
            for _ in regions
        ]


@pytest.fixture
def mock_detector():
    return MockDetector()

@pytest.fixture
def mock_ocr():
    return MockOCR()

@pytest.fixture
def mock_translator():
    return MockTranslator()

@pytest.fixture
def mock_inpainter():
    return MockInpainter()

@pytest.fixture
def mock_renderer():
    return MockRenderer()

@pytest.fixture
def mock_segmenter():
    return MockSegmenter()

@pytest.fixture
def mock_font_detector():
    return MockFontDetector()

@pytest.fixture
def sample_image_bytes():
    """A minimal valid PNG (1x1 white pixel)."""
    raw = b'\x00\xff\xff\xff'
    compressed = zlib.compress(raw)
    def chunk(ctype, data):
        c = ctype + data
        return struct.pack('>I', len(data)) + c + struct.pack('>I', zlib.crc32(c) & 0xffffffff)
    return (
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
        + chunk(b'IDAT', compressed)
        + chunk(b'IEND', b'')
    )


# --- DownloadManager test helpers ----------------------------------------
# Shared between runtime/manager tests and api tests.

import asyncio as _asyncio
from pathlib import Path as _Path


class FakeResolver:
    """Resolver stub for DownloadManager tests.

    Treats every (repo, file) as not yet cached; `commit` simply renames
    the .part into place under a `cache_dir/{repo_slash_replaced}/` tree.
    `is_cached` returns True after the blob file exists.
    """

    def __init__(self, tmp_path: _Path) -> None:
        self.cache_dir = tmp_path
        self._cached: set[tuple[str, str]] = set()

    async def resolve(self, repo_id: str, filename: str, cache_dir: _Path):
        from neko.runtime.hf_resolver import ResolvedFile
        return ResolvedFile(
            url=f"https://e/{repo_id}/{filename}",
            etag=f"etag-{filename}", sha256=None, size=100,
            blob_path=cache_dir / repo_id.replace("/", "_") / filename,
            snapshot_path=cache_dir / "snap" / filename,
            commit_hash="c",
        )

    async def commit(self, resolved, part_path) -> None:
        resolved.blob_path.parent.mkdir(parents=True, exist_ok=True)
        if part_path.exists():
            part_path.rename(resolved.blob_path)

    def is_cached(self, resolved) -> bool:
        return resolved.blob_path.exists()


class FakeTransfer:
    """Transfer stub for DownloadManager tests.

    Records calls and writes a sentinel `b'x' * total` payload to
    `dest_part` once `released` is set. The default-locked event makes
    it easy to observe queue serialization before the download finishes.
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, _Path]] = []
        self.released = _asyncio.Event()

    async def fetch(self, *, client, url, dest_part, total, progress, cancel_event, **_):
        self.calls.append((url, dest_part))
        await self.released.wait()
        dest_part.parent.mkdir(parents=True, exist_ok=True)
        dest_part.write_bytes(b"x" * total)
        progress(total)
