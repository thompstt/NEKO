# NEKO Server Architecture Refactor — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Refactor the NEKO backend from a monolithic `server.py` into a layered Python/FastAPI server with provider abstractions, session-based page management, lazy model loading, and a resource-aware pipeline scheduler.

**Architecture:** Strict dependency layers — `core` (types) <- `providers` (ABCs + implementations) <- `runtime` (registry, config, model manager) <- `pipeline` (session, scheduler) <- `api` (FastAPI routers). Provider Registry pattern manages lazy loading and switching. Session-based pages hold all intermediate artifacts.

**Tech Stack:** Python 3.11+, FastAPI, Pydantic v2, Pydantic Settings, ONNX Runtime (future inference), PyTorch (current inference during migration), sse-starlette, huggingface-hub, pytest + pytest-asyncio + httpx

**Spec:** `docs/superpowers/specs/2026-05-08-neko-server-refactor-design.md`

---

## File Structure

### New files to create

```
neko-server/
├── pyproject.toml
├── requirements.txt
├── neko-config.toml
├── .env.example
├── neko/
│   ├── __init__.py
│   ├── main.py
│   ├── core/
│   │   ├── __init__.py
│   │   ├── enums.py
│   │   └── models.py
│   ├── providers/
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── ocr/
│   │   │   ├── __init__.py
│   │   │   └── manga_ocr.py
│   │   ├── detection/
│   │   │   ├── __init__.py
│   │   │   ├── yolo_bubbles.py
│   │   │   └── google_vision.py
│   │   ├── inpainting/
│   │   │   ├── __init__.py
│   │   │   ├── lama.py
│   │   │   └── stability.py
│   │   ├── translation/
│   │   │   ├── __init__.py
│   │   │   └── deepl.py
│   │   └── rendering/
│   │       ├── __init__.py
│   │       └── neko_renderer.py
│   ├── runtime/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   ├── model_manager.py
│   │   ├── registry.py
│   │   └── event_bus.py
│   ├── pipeline/
│   │   ├── __init__.py
│   │   ├── session.py
│   │   └── scheduler.py
│   └── api/
│       ├── __init__.py
│       ├── dependencies.py
│       ├── pages.py
│       ├── pipeline.py
│       ├── config.py
│       └── events.py
└── tests/
    ├── conftest.py
    ├── test_core/
    │   ├── __init__.py
    │   ├── test_enums.py
    │   └── test_models.py
    ├── test_providers/
    │   ├── __init__.py
    │   └── test_base.py
    ├── test_runtime/
    │   ├── __init__.py
    │   ├── test_config.py
    │   ├── test_event_bus.py
    │   ├── test_model_manager.py
    │   └── test_registry.py
    ├── test_pipeline/
    │   ├── __init__.py
    │   ├── test_session.py
    │   └── test_scheduler.py
    └── test_api/
        ├── __init__.py
        ├── test_pages.py
        ├── test_pipeline_api.py
        ├── test_config_api.py
        └── test_events.py
```

### Existing files referenced (read-only during migration)

- `tools/manga-ocr-server/server.py` — current endpoint logic
- `tools/manga-ocr-server/bubble_segmenter.py` — YOLOv8-seg bubble detection
- `tools/manga-ocr-server/lama_manga.py` — LaMa inpainting model + mask pipeline

---

## Task 1: Project Scaffolding

**Files:**
- Create: `neko-server/pyproject.toml`
- Create: `neko-server/requirements.txt`
- Create: `neko-server/neko-config.toml`
- Create: `neko-server/.env.example`
- Create: all `__init__.py` files for every package/subpackage
- Create: `neko-server/tests/conftest.py`

- [ ] **Step 1: Create the neko-server directory and pyproject.toml**

```toml
[build-system]
requires = ["setuptools>=68.0"]
build-backend = "setuptools.backends._legacy:_Backend"

[project]
name = "neko-server"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "fastapi>=0.115",
    "uvicorn[standard]>=0.30",
    "pydantic>=2.0",
    "pydantic-settings>=2.0",
    "python-multipart",
    "sse-starlette>=2.0",
    "huggingface-hub>=0.20",
    "numpy<2",
    "opencv-python-headless",
    "torch>=2.0",
    "safetensors",
    "manga-ocr",
    "ultralytics>=8.0,<9",
    "Pillow",
    "tomli-w",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0",
    "pytest-asyncio>=0.24",
    "httpx>=0.27",
]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
```

- [ ] **Step 2: Create requirements.txt (flat version for pip install)**

```
fastapi>=0.115
uvicorn[standard]>=0.30
pydantic>=2.0
pydantic-settings>=2.0
python-multipart
sse-starlette>=2.0
huggingface-hub>=0.20
numpy<2
opencv-python-headless
torch>=2.0
safetensors
manga-ocr
ultralytics>=8.0,<9
Pillow
tomli-w
pytest>=8.0
pytest-asyncio>=0.24
httpx>=0.27
```

- [ ] **Step 3: Create neko-config.toml**

```toml
host = "0.0.0.0"
port = 8080
model_cache_dir = "~/.neko/models"

[active_providers]
detect = "yolo-bubbles"
ocr = "manga-ocr"
inpaint = "lama"
translate = "deepl"
render = "neko-renderer"

[concurrency]
gpu = 1
cpu = 4
network = 8
```

- [ ] **Step 4: Create .env.example**

```
# API keys (secrets — never commit real values)
DEEPL_API_KEY=
GOOGLE_VISION_API_KEY=
STABILITY_API_KEY=

# Auth token (leave empty to disable auth for local dev)
NEKO_AUTH_TOKEN=
```

- [ ] **Step 5: Create all __init__.py files and package directories**

Create every directory and empty `__init__.py` listed in the file structure above. Use `mkdir -p` for directories and `touch` for init files.

```bash
cd neko-server
mkdir -p neko/core neko/providers/{ocr,detection,inpainting,translation,rendering} neko/runtime neko/pipeline neko/api
mkdir -p tests/test_core tests/test_providers tests/test_runtime tests/test_pipeline tests/test_api
find neko tests -type d -exec sh -c 'touch "$1/__init__.py"' _ {} \;
```

- [ ] **Step 6: Create tests/conftest.py with shared fixtures**

```python
import asyncio
import pytest
from neko.core.enums import PipelineStage, ResourceType
from neko.providers.base import BaseProvider, DetectorProvider, OCRProvider, InpainterProvider, TranslatorProvider, RendererProvider
from neko.core.models import DetectionResult, TextRegion, RecognizedText, TranslatedText, RegionType, BlockType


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

    async def detect(self, image: bytes) -> DetectionResult:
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

    async def recognize(self, image: bytes, regions: list[TextRegion]) -> list[RecognizedText]:
        return [
            RecognizedText(region=r, text="こんにちは", confidence=0.9)
            for r in regions
        ]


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

    async def translate(self, texts: list[RecognizedText]) -> list[TranslatedText]:
        return [
            TranslatedText(original=t, translated_text="Hello")
            for t in texts
        ]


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

    async def inpaint(self, image: bytes, regions: list[TextRegion], mask_data=None) -> bytes:
        return image  # pass-through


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

    async def render(self, image: bytes, translations: list[TranslatedText]) -> bytes:
        return image  # pass-through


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
def sample_image_bytes():
    """A minimal valid PNG (1x1 white pixel)."""
    import struct, zlib
    def create_png():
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
    return create_png()
```

- [ ] **Step 7: Verify scaffolding**

Run: `cd neko-server && find . -name "*.py" -o -name "*.toml" -o -name "*.txt" | sort`

Expected: all files listed in the file structure above.

- [ ] **Step 8: Commit**

```bash
git add neko-server/
git commit -m "feat(server): scaffold neko-server package structure"
```

---

## Task 2: Core Enums

**Files:**
- Create: `neko-server/neko/core/enums.py`
- Create: `neko-server/tests/test_core/test_enums.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_core/test_enums.py
from neko.core.enums import PipelineStage, RegionType, BlockType, ResourceType, ProviderStatus


class TestPipelineStage:
    def test_values(self):
        assert PipelineStage.DETECT == "detect"
        assert PipelineStage.OCR == "ocr"
        assert PipelineStage.TRANSLATE == "translate"
        assert PipelineStage.INPAINT == "inpaint"
        assert PipelineStage.RENDER == "render"

    def test_all_stages(self):
        assert len(PipelineStage) == 5


class TestRegionType:
    def test_values(self):
        assert RegionType.BUBBLE == "bubble"
        assert RegionType.CAPTION == "caption"
        assert RegionType.SFX == "sfx"


class TestBlockType:
    def test_values(self):
        assert BlockType.TEXT == "text"
        assert BlockType.PICTURE == "picture"
        assert BlockType.RULER == "ruler"
        assert BlockType.BARCODE == "barcode"


class TestResourceType:
    def test_values(self):
        assert ResourceType.GPU == "gpu"
        assert ResourceType.CPU == "cpu"
        assert ResourceType.NETWORK == "network"


class TestProviderStatus:
    def test_values(self):
        assert ProviderStatus.NOT_LOADED == "not_loaded"
        assert ProviderStatus.LOADING == "loading"
        assert ProviderStatus.READY == "ready"
        assert ProviderStatus.ERROR == "error"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_core/test_enums.py -v`
Expected: FAIL with `ModuleNotFoundError` or `ImportError`

- [ ] **Step 3: Implement enums**

```python
# neko/core/enums.py
from enum import Enum


class PipelineStage(str, Enum):
    DETECT = "detect"
    OCR = "ocr"
    TRANSLATE = "translate"
    INPAINT = "inpaint"
    RENDER = "render"


class RegionType(str, Enum):
    BUBBLE = "bubble"
    CAPTION = "caption"
    SFX = "sfx"


class BlockType(str, Enum):
    TEXT = "text"
    PICTURE = "picture"
    RULER = "ruler"
    BARCODE = "barcode"


class ResourceType(str, Enum):
    GPU = "gpu"
    CPU = "cpu"
    NETWORK = "network"


class ProviderStatus(str, Enum):
    NOT_LOADED = "not_loaded"
    LOADING = "loading"
    READY = "ready"
    ERROR = "error"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_core/test_enums.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/core/enums.py neko-server/tests/test_core/test_enums.py
git commit -m "feat(server): add core enum types"
```

---

## Task 3: Core Data Models

**Files:**
- Create: `neko-server/neko/core/models.py`
- Create: `neko-server/tests/test_core/test_models.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_core/test_models.py
import numpy as np
from neko.core.models import (
    TextRegion, DetectionResult, RecognizedText, TranslatedText,
    BubbleBox, PageSummary, ProviderInfo,
)
from neko.core.enums import RegionType, BlockType, PipelineStage, ResourceType, ProviderStatus


class TestTextRegion:
    def test_create(self):
        r = TextRegion(
            bounding_box=(10.0, 20.0, 100.0, 50.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.95,
        )
        assert r.bounding_box == (10.0, 20.0, 100.0, 50.0)
        assert r.region_type == RegionType.BUBBLE
        assert r.confidence == 0.95
        assert r.contour_points == []

    def test_with_contour(self):
        r = TextRegion(
            bounding_box=(0, 0, 50, 50),
            region_type=RegionType.SFX,
            block_type=BlockType.TEXT,
            confidence=0.8,
            contour_points=[(0, 0), (50, 0), (50, 50), (0, 50)],
        )
        assert len(r.contour_points) == 4

    def test_json_round_trip(self):
        r = TextRegion(
            bounding_box=(1.0, 2.0, 3.0, 4.0),
            region_type=RegionType.CAPTION,
            block_type=BlockType.TEXT,
            confidence=0.7,
        )
        data = r.model_dump()
        r2 = TextRegion.model_validate(data)
        assert r == r2


class TestDetectionResult:
    def test_without_mask(self):
        region = TextRegion(
            bounding_box=(0, 0, 10, 10),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.9,
        )
        result = DetectionResult(regions=[region])
        assert len(result.regions) == 1
        assert result.mask is None
        assert result.metadata == {}

    def test_with_mask(self):
        mask = np.zeros((100, 100), dtype=np.uint8)
        result = DetectionResult(regions=[], mask=mask, metadata={"source": "yolo"})
        assert result.mask is not None
        assert result.metadata["source"] == "yolo"


class TestRecognizedText:
    def test_create(self):
        region = TextRegion(
            bounding_box=(0, 0, 10, 10),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.9,
        )
        rt = RecognizedText(region=region, text="テスト", confidence=0.85)
        assert rt.text == "テスト"
        assert rt.confidence == 0.85


class TestTranslatedText:
    def test_create(self):
        region = TextRegion(
            bounding_box=(0, 0, 10, 10),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.9,
        )
        rt = RecognizedText(region=region, text="テスト", confidence=0.85)
        tt = TranslatedText(original=rt, translated_text="Test")
        assert tt.translated_text == "Test"
        assert tt.original.text == "テスト"


class TestBubbleBox:
    def test_create(self):
        b = BubbleBox(x=10, y=20, width=100, height=50)
        assert b.x == 10
        assert b.width == 100


class TestPageSummary:
    def test_create(self):
        from datetime import datetime
        ps = PageSummary(
            id="abc-123",
            created_at=datetime(2026, 1, 1),
            completed_stages=[PipelineStage.DETECT, PipelineStage.OCR],
        )
        assert len(ps.completed_stages) == 2


class TestProviderInfo:
    def test_create(self):
        pi = ProviderInfo(
            name="manga-ocr",
            stage=PipelineStage.OCR,
            resource_type=ResourceType.GPU,
            status=ProviderStatus.READY,
        )
        assert pi.load_progress is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_core/test_models.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement models**

```python
# neko/core/models.py
from __future__ import annotations
from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict
import numpy as np
from neko.core.enums import RegionType, BlockType, PipelineStage, ResourceType, ProviderStatus


class TextRegion(BaseModel):
    model_config = ConfigDict(frozen=True)

    bounding_box: tuple[float, float, float, float]
    contour_points: list[tuple[float, float]] = []
    region_type: RegionType
    block_type: BlockType
    confidence: float


class DetectionResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    regions: list[TextRegion]
    mask: np.ndarray | None = None
    metadata: dict[str, Any] = {}


class RecognizedText(BaseModel):
    region: TextRegion
    text: str
    confidence: float


class TranslatedText(BaseModel):
    original: RecognizedText
    translated_text: str


class BubbleBox(BaseModel):
    x: int
    y: int
    width: int
    height: int


class PageSummary(BaseModel):
    id: str
    created_at: datetime
    completed_stages: list[PipelineStage]


class ProviderInfo(BaseModel):
    name: str
    stage: PipelineStage
    resource_type: ResourceType
    status: ProviderStatus
    load_progress: float | None = None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_core/test_models.py -v`
Expected: all PASS

- [ ] **Step 5: Export from core __init__**

```python
# neko/core/__init__.py
from neko.core.enums import PipelineStage, RegionType, BlockType, ResourceType, ProviderStatus
from neko.core.models import (
    TextRegion, DetectionResult, RecognizedText, TranslatedText,
    BubbleBox, PageSummary, ProviderInfo,
)
```

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/core/
git commit -m "feat(server): add core data models"
```

---

## Task 4: Provider ABCs

**Files:**
- Create: `neko-server/neko/providers/base.py`
- Create: `neko-server/tests/test_providers/test_base.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_providers/test_base.py
import pytest
from neko.providers.base import (
    BaseProvider, DetectorProvider, OCRProvider,
    TranslatorProvider, InpainterProvider, RendererProvider,
)
from neko.core.enums import PipelineStage, ResourceType


class TestBaseProviderCantInstantiate:
    def test_abstract(self):
        with pytest.raises(TypeError):
            BaseProvider()


class TestDetectorProviderContract:
    def test_must_implement_detect(self):
        class Incomplete(DetectorProvider):
            name = "bad"
            stage = PipelineStage.DETECT
            resource_type = ResourceType.CPU

            async def load(self, progress_callback=None): pass
            async def unload(self): pass

            @property
            def is_loaded(self): return False

        with pytest.raises(TypeError, match="detect"):
            Incomplete()


class TestMockProviderSatisfiesABC:
    """Uses the mock providers from conftest to verify the ABCs accept concrete implementations."""

    async def test_detector_loads_and_detects(self, mock_detector):
        assert not mock_detector.is_loaded
        await mock_detector.load()
        assert mock_detector.is_loaded
        result = await mock_detector.detect(b"fake-image")
        assert len(result.regions) == 1

    async def test_ocr_recognizes(self, mock_ocr):
        from neko.core.models import TextRegion, RegionType, BlockType
        await mock_ocr.load()
        region = TextRegion(
            bounding_box=(0, 0, 10, 10),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.9,
        )
        results = await mock_ocr.recognize(b"fake", [region])
        assert len(results) == 1
        assert results[0].text == "こんにちは"

    async def test_translator_translates(self, mock_translator):
        from neko.core.models import TextRegion, RecognizedText, RegionType, BlockType
        await mock_translator.load()
        region = TextRegion(
            bounding_box=(0, 0, 10, 10),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.9,
        )
        rt = RecognizedText(region=region, text="テスト", confidence=0.9)
        results = await mock_translator.translate([rt])
        assert results[0].translated_text == "Hello"

    async def test_inpainter_inpaints(self, mock_inpainter):
        await mock_inpainter.load()
        result = await mock_inpainter.inpaint(b"img", [], None)
        assert result == b"img"

    async def test_renderer_renders(self, mock_renderer):
        await mock_renderer.load()
        result = await mock_renderer.render(b"img", [])
        assert result == b"img"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_providers/test_base.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement ABCs**

```python
# neko/providers/base.py
from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Any, Callable

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion, DetectionResult, RecognizedText, TranslatedText


ProgressCallback = Callable[[float, str], None]


class BaseProvider(ABC):
    name: str
    stage: PipelineStage
    resource_type: ResourceType

    @abstractmethod
    async def load(self, progress_callback: ProgressCallback | None = None) -> None: ...

    @abstractmethod
    async def unload(self) -> None: ...

    @property
    @abstractmethod
    def is_loaded(self) -> bool: ...


class DetectorProvider(BaseProvider):
    @abstractmethod
    async def detect(self, image: bytes) -> DetectionResult: ...


class OCRProvider(BaseProvider):
    @abstractmethod
    async def recognize(self, image: bytes, regions: list[TextRegion]) -> list[RecognizedText]: ...


class TranslatorProvider(BaseProvider):
    @abstractmethod
    async def translate(self, texts: list[RecognizedText]) -> list[TranslatedText]: ...


class InpainterProvider(BaseProvider):
    @abstractmethod
    async def inpaint(self, image: bytes, regions: list[TextRegion], mask_data: Any = None) -> bytes: ...


class RendererProvider(BaseProvider):
    @abstractmethod
    async def render(self, image: bytes, translations: list[TranslatedText]) -> bytes: ...
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_providers/test_base.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/providers/base.py neko-server/tests/test_providers/test_base.py
git commit -m "feat(server): add provider abstract base classes"
```

---

## Task 5: Configuration System

**Files:**
- Create: `neko-server/neko/runtime/config.py`
- Create: `neko-server/tests/test_runtime/test_config.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_runtime/test_config.py
import os
import tempfile
from pathlib import Path
from neko.runtime.config import ServerConfig
from neko.core.enums import PipelineStage


class TestServerConfigDefaults:
    def test_default_values(self, monkeypatch):
        monkeypatch.delenv("DEEPL_API_KEY", raising=False)
        monkeypatch.delenv("GOOGLE_VISION_API_KEY", raising=False)
        monkeypatch.delenv("STABILITY_API_KEY", raising=False)
        monkeypatch.delenv("NEKO_AUTH_TOKEN", raising=False)

        config = ServerConfig(_env_file=None, config_path=None)
        assert config.host == "0.0.0.0"
        assert config.port == 8080
        assert config.deepl_api_key is None
        assert config.neko_auth_token is None
        assert config.gpu_concurrency == 1
        assert config.cpu_concurrency == 4
        assert config.network_concurrency == 8
        assert config.active_providers[PipelineStage.OCR] == "manga-ocr"


class TestServerConfigFromEnv:
    def test_reads_api_keys(self, monkeypatch):
        monkeypatch.setenv("DEEPL_API_KEY", "test-key-123")
        monkeypatch.setenv("NEKO_AUTH_TOKEN", "secret-token")

        config = ServerConfig(_env_file=None, config_path=None)
        assert config.deepl_api_key == "test-key-123"
        assert config.neko_auth_token == "secret-token"


class TestServerConfigFromToml:
    def test_reads_toml_file(self, tmp_path):
        toml_file = tmp_path / "config.toml"
        toml_file.write_text(
            'host = "192.168.1.100"\n'
            'port = 9090\n'
            'model_cache_dir = "/custom/models"\n'
            '\n'
            '[active_providers]\n'
            'detect = "google-vision"\n'
            'ocr = "manga-ocr"\n'
            'inpaint = "stability"\n'
            'translate = "deepl"\n'
            'render = "neko-renderer"\n'
            '\n'
            '[concurrency]\n'
            'gpu = 2\n'
            'cpu = 8\n'
            'network = 16\n'
        )
        config = ServerConfig(_env_file=None, config_path=toml_file)
        assert config.host == "192.168.1.100"
        assert config.port == 9090
        assert config.gpu_concurrency == 2
        assert config.active_providers[PipelineStage.DETECT] == "google-vision"
        assert config.model_cache_dir == "/custom/models"


class TestServerConfigSave:
    def test_save_updates_toml(self, tmp_path):
        toml_file = tmp_path / "config.toml"
        toml_file.write_text(
            'host = "0.0.0.0"\nport = 8080\n\n'
            '[active_providers]\ndetect = "yolo-bubbles"\nocr = "manga-ocr"\n'
            'inpaint = "lama"\ntranslate = "deepl"\nrender = "neko-renderer"\n\n'
            '[concurrency]\ngpu = 1\ncpu = 4\nnetwork = 8\n'
        )
        config = ServerConfig(_env_file=None, config_path=toml_file)
        config.active_providers[PipelineStage.DETECT] = "google-vision"
        config.save()

        config2 = ServerConfig(_env_file=None, config_path=toml_file)
        assert config2.active_providers[PipelineStage.DETECT] == "google-vision"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_runtime/test_config.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement config**

```python
# neko/runtime/config.py
from __future__ import annotations
from pathlib import Path
from typing import Any
from pydantic_settings import BaseSettings
from pydantic import model_validator
from neko.core.enums import PipelineStage

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib
import tomli_w


_DEFAULT_PROVIDERS = {
    PipelineStage.DETECT: "yolo-bubbles",
    PipelineStage.OCR: "manga-ocr",
    PipelineStage.INPAINT: "lama",
    PipelineStage.TRANSLATE: "deepl",
    PipelineStage.RENDER: "neko-renderer",
}


class ServerConfig(BaseSettings):
    # Secrets — from env / .env only
    deepl_api_key: str | None = None
    google_vision_api_key: str | None = None
    stability_api_key: str | None = None
    neko_auth_token: str | None = None

    # Preferences — from TOML, overridable by env
    host: str = "0.0.0.0"
    port: int = 8080
    model_cache_dir: str = "~/.neko/models"
    active_providers: dict[PipelineStage, str] = dict(_DEFAULT_PROVIDERS)
    gpu_concurrency: int = 1
    cpu_concurrency: int = 4
    network_concurrency: int = 8

    # Internal — path to the TOML file for save()
    config_path: Path | None = None

    @model_validator(mode="before")
    @classmethod
    def load_toml(cls, values: dict[str, Any]) -> dict[str, Any]:
        config_path = values.get("config_path")
        if config_path is None:
            return values

        path = Path(config_path)
        if not path.exists():
            return values

        with open(path, "rb") as f:
            toml_data = tomllib.load(f)

        for key in ("host", "port", "model_cache_dir"):
            if key in toml_data and key not in values:
                values[key] = toml_data[key]

        if "active_providers" in toml_data:
            providers = {}
            for k, v in toml_data["active_providers"].items():
                providers[PipelineStage(k)] = v
            values.setdefault("active_providers", providers)

        if "concurrency" in toml_data:
            c = toml_data["concurrency"]
            values.setdefault("gpu_concurrency", c.get("gpu", 1))
            values.setdefault("cpu_concurrency", c.get("cpu", 4))
            values.setdefault("network_concurrency", c.get("network", 8))

        return values

    def save(self) -> None:
        if self.config_path is None:
            raise ValueError("No config_path set — cannot save")
        data = {
            "host": self.host,
            "port": self.port,
            "model_cache_dir": self.model_cache_dir,
            "active_providers": {k.value: v for k, v in self.active_providers.items()},
            "concurrency": {
                "gpu": self.gpu_concurrency,
                "cpu": self.cpu_concurrency,
                "network": self.network_concurrency,
            },
        }
        with open(self.config_path, "wb") as f:
            tomli_w.dump(data, f)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_runtime/test_config.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/runtime/config.py neko-server/tests/test_runtime/test_config.py
git commit -m "feat(server): add config system with env + TOML"
```

---

## Task 6: Event Bus

**Files:**
- Create: `neko-server/neko/runtime/event_bus.py`
- Create: `neko-server/tests/test_runtime/test_event_bus.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_runtime/test_event_bus.py
import asyncio
from neko.runtime.event_bus import EventBus


class TestEventBus:
    async def test_subscribe_and_publish(self):
        bus = EventBus()
        queue = bus.subscribe()
        await bus.publish("test_channel", {"type": "stage_started", "stage": "detect"})
        event = queue.get_nowait()
        assert event["type"] == "stage_started"

    async def test_global_receives_all(self):
        bus = EventBus()
        queue = bus.subscribe()
        await bus.publish("page-1", {"type": "a"})
        await bus.publish("page-2", {"type": "b"})
        assert queue.qsize() == 2

    async def test_scoped_receives_only_matching(self):
        bus = EventBus()
        q1 = bus.subscribe(channel="page-1")
        q2 = bus.subscribe(channel="page-2")
        await bus.publish("page-1", {"type": "a"})
        assert q1.qsize() == 1
        assert q2.qsize() == 0

    async def test_unsubscribe(self):
        bus = EventBus()
        queue = bus.subscribe()
        bus.unsubscribe(queue)
        await bus.publish("ch", {"type": "x"})
        assert queue.qsize() == 0

    async def test_unsubscribe_scoped(self):
        bus = EventBus()
        queue = bus.subscribe(channel="page-1")
        bus.unsubscribe(queue, channel="page-1")
        await bus.publish("page-1", {"type": "x"})
        assert queue.qsize() == 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_runtime/test_event_bus.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement event bus**

```python
# neko/runtime/event_bus.py
from __future__ import annotations
import asyncio
from typing import Any


class EventBus:
    def __init__(self):
        self._global: list[asyncio.Queue] = []
        self._scoped: dict[str, list[asyncio.Queue]] = {}

    def subscribe(self, channel: str | None = None) -> asyncio.Queue:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        if channel is None:
            self._global.append(queue)
        else:
            self._scoped.setdefault(channel, []).append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue, channel: str | None = None) -> None:
        if channel is None:
            if queue in self._global:
                self._global.remove(queue)
        else:
            listeners = self._scoped.get(channel, [])
            if queue in listeners:
                listeners.remove(queue)

    async def publish(self, channel: str, event: dict[str, Any]) -> None:
        for q in self._global:
            q.put_nowait(event)
        for q in self._scoped.get(channel, []):
            q.put_nowait(event)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_runtime/test_event_bus.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/runtime/event_bus.py neko-server/tests/test_runtime/test_event_bus.py
git commit -m "feat(server): add async event bus for SSE broadcasting"
```

---

## Task 7: Model Manager

**Files:**
- Create: `neko-server/neko/runtime/model_manager.py`
- Create: `neko-server/tests/test_runtime/test_model_manager.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_runtime/test_model_manager.py
from pathlib import Path
from unittest.mock import AsyncMock, patch, MagicMock
from neko.runtime.model_manager import ModelManager


class TestModelManager:
    def test_init(self, tmp_path):
        mm = ModelManager(cache_dir=tmp_path)
        assert mm._cache_dir == tmp_path

    def test_cache_dir_created(self, tmp_path):
        cache = tmp_path / "nested" / "models"
        mm = ModelManager(cache_dir=cache)
        assert cache.exists()

    async def test_ensure_model_calls_hf_download(self, tmp_path):
        mm = ModelManager(cache_dir=tmp_path)
        fake_path = tmp_path / "model.onnx"
        fake_path.touch()

        with patch("neko.runtime.model_manager.hf_hub_download", return_value=str(fake_path)) as mock_dl:
            result = await mm.ensure_model("org/repo", "model.onnx")
            mock_dl.assert_called_once_with(
                "org/repo",
                "model.onnx",
                cache_dir=tmp_path,
            )
            assert result == fake_path

    async def test_ensure_model_reports_progress(self, tmp_path):
        mm = ModelManager(cache_dir=tmp_path)
        fake_path = tmp_path / "model.onnx"
        fake_path.touch()

        progress_calls = []
        def on_progress(frac, msg):
            progress_calls.append((frac, msg))

        with patch("neko.runtime.model_manager.hf_hub_download", return_value=str(fake_path)):
            await mm.ensure_model("org/repo", "model.onnx", progress=on_progress)

        assert len(progress_calls) >= 1
        assert progress_calls[-1][0] == 1.0

    def test_get_available_providers(self):
        providers = ModelManager.get_execution_providers()
        assert "CPUExecutionProvider" in providers
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_runtime/test_model_manager.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement model manager**

```python
# neko/runtime/model_manager.py
from __future__ import annotations
import platform
from pathlib import Path
from typing import Callable
from huggingface_hub import hf_hub_download


class ModelManager:
    def __init__(self, cache_dir: Path | str):
        self._cache_dir = Path(cache_dir).expanduser()
        self._cache_dir.mkdir(parents=True, exist_ok=True)

    async def ensure_model(
        self,
        repo_id: str,
        filename: str,
        progress: Callable[[float, str], None] | None = None,
    ) -> Path:
        if progress:
            progress(0.0, f"Downloading {filename} from {repo_id}")

        local_path = hf_hub_download(
            repo_id,
            filename,
            cache_dir=self._cache_dir,
        )

        if progress:
            progress(1.0, f"Downloaded {filename}")

        return Path(local_path)

    @staticmethod
    def get_execution_providers() -> list[str]:
        providers = []
        system = platform.system()
        if system == "Windows":
            providers.append("DmlExecutionProvider")
        elif system == "Darwin":
            providers.append("CoreMLExecutionProvider")
        providers.append("CPUExecutionProvider")
        return providers
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_runtime/test_model_manager.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/runtime/model_manager.py neko-server/tests/test_runtime/test_model_manager.py
git commit -m "feat(server): add model manager with HF Hub download"
```

---

## Task 8: Provider Registry

**Files:**
- Create: `neko-server/neko/runtime/registry.py`
- Create: `neko-server/tests/test_runtime/test_registry.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_runtime/test_registry.py
import asyncio
import pytest
from neko.runtime.registry import ProviderRegistry
from neko.runtime.event_bus import EventBus
from neko.core.enums import PipelineStage


class TestRegistration:
    def test_register_and_list(self, mock_detector, mock_ocr):
        bus = EventBus()
        registry = ProviderRegistry(bus)
        registry.register(mock_detector)
        registry.register(mock_ocr)
        providers = registry.list_providers()
        assert len(providers) == 2

    def test_set_active(self, mock_detector):
        bus = EventBus()
        registry = ProviderRegistry(bus)
        registry.register(mock_detector)
        registry.set_active(PipelineStage.DETECT, "mock-detector")
        assert registry.get_active_name(PipelineStage.DETECT) == "mock-detector"

    def test_set_active_unknown_raises(self):
        bus = EventBus()
        registry = ProviderRegistry(bus)
        with pytest.raises(KeyError):
            registry.set_active(PipelineStage.DETECT, "nonexistent")


class TestGet:
    def test_get_returns_none_when_not_loaded(self, mock_detector):
        bus = EventBus()
        registry = ProviderRegistry(bus)
        registry.register(mock_detector)
        registry.set_active(PipelineStage.DETECT, "mock-detector")
        assert registry.get(PipelineStage.DETECT) is None

    async def test_get_returns_provider_when_loaded(self, mock_detector):
        bus = EventBus()
        registry = ProviderRegistry(bus)
        registry.register(mock_detector)
        registry.set_active(PipelineStage.DETECT, "mock-detector")
        await mock_detector.load()
        provider = registry.get(PipelineStage.DETECT)
        assert provider is mock_detector


class TestGetOrLoad:
    async def test_loads_on_first_call(self, mock_detector):
        bus = EventBus()
        registry = ProviderRegistry(bus)
        registry.register(mock_detector)
        registry.set_active(PipelineStage.DETECT, "mock-detector")

        provider = await registry.get_or_load(PipelineStage.DETECT)
        assert provider.is_loaded
        assert provider is mock_detector

    async def test_concurrent_loads_deduplicated(self, mock_detector):
        load_count = 0
        original_load = mock_detector.load

        async def counting_load(progress_callback=None):
            nonlocal load_count
            load_count += 1
            await asyncio.sleep(0.05)
            await original_load(progress_callback)

        mock_detector.load = counting_load

        bus = EventBus()
        registry = ProviderRegistry(bus)
        registry.register(mock_detector)
        registry.set_active(PipelineStage.DETECT, "mock-detector")

        results = await asyncio.gather(
            registry.get_or_load(PipelineStage.DETECT),
            registry.get_or_load(PipelineStage.DETECT),
            registry.get_or_load(PipelineStage.DETECT),
        )
        assert load_count == 1
        assert all(r is mock_detector for r in results)

    async def test_publishes_events(self, mock_detector):
        bus = EventBus()
        queue = bus.subscribe()
        registry = ProviderRegistry(bus)
        registry.register(mock_detector)
        registry.set_active(PipelineStage.DETECT, "mock-detector")

        await registry.get_or_load(PipelineStage.DETECT)

        events = []
        while not queue.empty():
            events.append(queue.get_nowait())
        types = [e["type"] for e in events]
        assert "model_loaded" in types


class TestStartBackgroundLoad:
    async def test_triggers_load_in_background(self, mock_detector):
        bus = EventBus()
        registry = ProviderRegistry(bus)
        registry.register(mock_detector)
        registry.set_active(PipelineStage.DETECT, "mock-detector")

        registry.start_background_load(PipelineStage.DETECT)
        await asyncio.sleep(0.1)
        assert mock_detector.is_loaded


class TestProviderInfo:
    def test_list_providers_info(self, mock_detector, mock_ocr):
        bus = EventBus()
        registry = ProviderRegistry(bus)
        registry.register(mock_detector)
        registry.register(mock_ocr)
        registry.set_active(PipelineStage.DETECT, "mock-detector")

        infos = registry.list_providers()
        names = [i.name for i in infos]
        assert "mock-detector" in names
        assert "mock-ocr" in names
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_runtime/test_registry.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement registry**

```python
# neko/runtime/registry.py
from __future__ import annotations
import asyncio
from neko.core.enums import PipelineStage, ProviderStatus
from neko.core.models import ProviderInfo
from neko.providers.base import BaseProvider
from neko.runtime.event_bus import EventBus


class ProviderRegistry:
    def __init__(self, event_bus: EventBus):
        self._providers: dict[PipelineStage, dict[str, BaseProvider]] = {}
        self._active: dict[PipelineStage, str] = {}
        self._loading: dict[str, asyncio.Event] = {}
        self._event_bus = event_bus

    def register(self, provider: BaseProvider) -> None:
        stage = provider.stage
        self._providers.setdefault(stage, {})[provider.name] = provider

    def set_active(self, stage: PipelineStage, name: str) -> None:
        stage_providers = self._providers.get(stage, {})
        if name not in stage_providers:
            raise KeyError(f"No provider '{name}' registered for stage '{stage.value}'")
        self._active[stage] = name

    def get_active_name(self, stage: PipelineStage) -> str | None:
        return self._active.get(stage)

    def _get_active_provider(self, stage: PipelineStage) -> BaseProvider | None:
        name = self._active.get(stage)
        if name is None:
            return None
        return self._providers.get(stage, {}).get(name)

    def get(self, stage: PipelineStage) -> BaseProvider | None:
        provider = self._get_active_provider(stage)
        if provider is None or not provider.is_loaded:
            return None
        return provider

    async def get_or_load(
        self,
        stage: PipelineStage,
        progress_callback=None,
    ) -> BaseProvider:
        provider = self._get_active_provider(stage)
        if provider is None:
            raise KeyError(f"No active provider for stage '{stage.value}'")

        if provider.is_loaded:
            return provider

        key = f"{stage.value}:{provider.name}"

        if key in self._loading:
            await self._loading[key].wait()
            return provider

        event = asyncio.Event()
        self._loading[key] = event

        try:
            await self._event_bus.publish("system", {
                "type": "model_loading",
                "model": provider.name,
                "stage": stage.value,
            })

            def _progress(frac: float, msg: str):
                if progress_callback:
                    progress_callback(frac, msg)

            await provider.load(progress_callback=_progress)

            await self._event_bus.publish("system", {
                "type": "model_loaded",
                "model": provider.name,
                "stage": stage.value,
            })
        finally:
            event.set()
            self._loading.pop(key, None)

        return provider

    def start_background_load(self, stage: PipelineStage) -> None:
        asyncio.create_task(self.get_or_load(stage))

    def list_providers(self) -> list[ProviderInfo]:
        result = []
        for stage, providers in self._providers.items():
            for name, provider in providers.items():
                if provider.is_loaded:
                    status = ProviderStatus.READY
                elif f"{stage.value}:{name}" in self._loading:
                    status = ProviderStatus.LOADING
                else:
                    status = ProviderStatus.NOT_LOADED
                result.append(ProviderInfo(
                    name=name,
                    stage=stage,
                    resource_type=provider.resource_type,
                    status=status,
                ))
        return result
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_runtime/test_registry.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/runtime/registry.py neko-server/tests/test_runtime/test_registry.py
git commit -m "feat(server): add provider registry with lazy loading"
```

---

## Task 9: Session Manager

**Files:**
- Create: `neko-server/neko/pipeline/session.py`
- Create: `neko-server/tests/test_pipeline/test_session.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_pipeline/test_session.py
import pytest
import json
import numpy as np
from neko.pipeline.session import PageSession, SessionManager
from neko.core.enums import PipelineStage
from neko.core.models import DetectionResult, TextRegion, RegionType, BlockType


class TestPageSession:
    def test_create(self, sample_image_bytes):
        session = PageSession(image=sample_image_bytes)
        assert session.id is not None
        assert session.image == sample_image_bytes
        assert session.artifacts == {}

    def test_completed_stages(self, sample_image_bytes):
        session = PageSession(image=sample_image_bytes)
        assert session.completed_stages == []
        session.artifacts[PipelineStage.DETECT] = "something"
        assert PipelineStage.DETECT in session.completed_stages

    def test_regions_accessor(self, sample_image_bytes):
        session = PageSession(image=sample_image_bytes)
        assert session.regions is None
        region = TextRegion(
            bounding_box=(0, 0, 10, 10),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.9,
        )
        session.artifacts[PipelineStage.DETECT] = DetectionResult(regions=[region])
        assert len(session.regions) == 1

    def test_bubble_mask_accessor(self, sample_image_bytes):
        session = PageSession(image=sample_image_bytes)
        assert session.bubble_mask is None
        mask = np.zeros((10, 10), dtype=np.uint8)
        session.artifacts[PipelineStage.DETECT] = DetectionResult(regions=[], mask=mask)
        assert session.bubble_mask is not None


class TestSessionManager:
    def test_create_and_get(self, sample_image_bytes):
        sm = SessionManager()
        session = sm.create(sample_image_bytes)
        retrieved = sm.get(session.id)
        assert retrieved is session

    def test_get_missing_raises(self):
        sm = SessionManager()
        with pytest.raises(KeyError):
            sm.get("nonexistent")

    def test_delete(self, sample_image_bytes):
        sm = SessionManager()
        session = sm.create(sample_image_bytes)
        sm.delete(session.id)
        with pytest.raises(KeyError):
            sm.get(session.id)

    def test_list(self, sample_image_bytes):
        sm = SessionManager()
        sm.create(sample_image_bytes)
        sm.create(sample_image_bytes)
        summaries = sm.list()
        assert len(summaries) == 2

    def test_save_and_load(self, sample_image_bytes, tmp_path):
        sm = SessionManager()
        session = sm.create(sample_image_bytes)
        region = TextRegion(
            bounding_box=(0, 0, 10, 10),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.9,
        )
        session.artifacts[PipelineStage.DETECT] = DetectionResult(regions=[region])

        save_path = tmp_path / "test-session"
        sm.save(session.id, save_path)
        assert save_path.exists()

        loaded = sm.load(save_path)
        assert loaded.id != session.id  # new ID
        assert loaded.image == sample_image_bytes
        assert PipelineStage.DETECT in loaded.completed_stages
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_pipeline/test_session.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement session manager**

```python
# neko/pipeline/session.py
from __future__ import annotations
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import numpy as np

from neko.core.enums import PipelineStage
from neko.core.models import (
    DetectionResult, RecognizedText, TranslatedText, PageSummary, TextRegion,
)


class PageSession:
    def __init__(self, image: bytes):
        self.id: str = str(uuid.uuid4())
        self.created_at: datetime = datetime.now(timezone.utc)
        self.image: bytes = image
        self.artifacts: dict[PipelineStage, Any] = {}

    @property
    def completed_stages(self) -> list[PipelineStage]:
        return list(self.artifacts.keys())

    @property
    def regions(self) -> list[TextRegion] | None:
        result = self.artifacts.get(PipelineStage.DETECT)
        if isinstance(result, DetectionResult):
            return result.regions
        return None

    @property
    def recognized_texts(self) -> list[RecognizedText] | None:
        return self.artifacts.get(PipelineStage.OCR)

    @property
    def translated_texts(self) -> list[TranslatedText] | None:
        return self.artifacts.get(PipelineStage.TRANSLATE)

    @property
    def bubble_mask(self) -> np.ndarray | None:
        result = self.artifacts.get(PipelineStage.DETECT)
        if isinstance(result, DetectionResult):
            return result.mask
        return None

    @property
    def cleaned_image(self) -> bytes | None:
        return self.artifacts.get(PipelineStage.INPAINT)

    @property
    def final_image(self) -> bytes | None:
        return self.artifacts.get(PipelineStage.RENDER)


class SessionManager:
    def __init__(self):
        self._sessions: dict[str, PageSession] = {}

    def create(self, image: bytes) -> PageSession:
        session = PageSession(image=image)
        self._sessions[session.id] = session
        return session

    def get(self, page_id: str) -> PageSession:
        if page_id not in self._sessions:
            raise KeyError(f"Page '{page_id}' not found")
        return self._sessions[page_id]

    def delete(self, page_id: str) -> None:
        if page_id not in self._sessions:
            raise KeyError(f"Page '{page_id}' not found")
        del self._sessions[page_id]

    def list(self) -> list[PageSummary]:
        return [
            PageSummary(
                id=s.id,
                created_at=s.created_at,
                completed_stages=s.completed_stages,
            )
            for s in self._sessions.values()
        ]

    def save(self, page_id: str, path: Path) -> None:
        session = self.get(page_id)
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)

        (path / "image.png").write_bytes(session.image)

        manifest = {
            "created_at": session.created_at.isoformat(),
            "completed_stages": [s.value for s in session.completed_stages],
        }

        for stage, artifact in session.artifacts.items():
            if isinstance(artifact, DetectionResult):
                manifest[f"artifact_{stage.value}"] = "detection_result"
                regions_data = [r.model_dump() for r in artifact.regions]
                (path / f"{stage.value}_regions.json").write_text(
                    json.dumps(regions_data, default=str)
                )
                if artifact.mask is not None:
                    np.save(path / f"{stage.value}_mask.npy", artifact.mask)
            elif isinstance(artifact, list):
                manifest[f"artifact_{stage.value}"] = "json_list"
                data = [item.model_dump() for item in artifact]
                (path / f"{stage.value}.json").write_text(
                    json.dumps(data, default=str)
                )
            elif isinstance(artifact, bytes):
                manifest[f"artifact_{stage.value}"] = "image"
                (path / f"{stage.value}.png").write_bytes(artifact)

        (path / "manifest.json").write_text(json.dumps(manifest))

    def load(self, path: Path) -> PageSession:
        path = Path(path)
        image = (path / "image.png").read_bytes()
        session = self.create(image)

        manifest = json.loads((path / "manifest.json").read_text())

        for stage in PipelineStage:
            key = f"artifact_{stage.value}"
            if key not in manifest:
                continue

            kind = manifest[key]
            if kind == "detection_result":
                regions_data = json.loads((path / f"{stage.value}_regions.json").read_text())
                regions = [TextRegion.model_validate(r) for r in regions_data]
                mask = None
                mask_path = path / f"{stage.value}_mask.npy"
                if mask_path.exists():
                    mask = np.load(mask_path)
                session.artifacts[stage] = DetectionResult(regions=regions, mask=mask)
            elif kind == "json_list":
                data = json.loads((path / f"{stage.value}.json").read_text())
                if stage == PipelineStage.OCR:
                    session.artifacts[stage] = [RecognizedText.model_validate(d) for d in data]
                elif stage == PipelineStage.TRANSLATE:
                    session.artifacts[stage] = [TranslatedText.model_validate(d) for d in data]
            elif kind == "image":
                session.artifacts[stage] = (path / f"{stage.value}.png").read_bytes()

        return session
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_pipeline/test_session.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/pipeline/session.py neko-server/tests/test_pipeline/test_session.py
git commit -m "feat(server): add session manager with save/load"
```

---

## Task 10: Pipeline Scheduler

**Files:**
- Create: `neko-server/neko/pipeline/scheduler.py`
- Create: `neko-server/tests/test_pipeline/test_scheduler.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_pipeline/test_scheduler.py
import asyncio
import pytest
from neko.pipeline.scheduler import PipelineScheduler, StageDependencyError
from neko.pipeline.session import SessionManager
from neko.runtime.registry import ProviderRegistry
from neko.runtime.event_bus import EventBus
from neko.core.enums import PipelineStage


def _make_scheduler(mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer):
    bus = EventBus()
    registry = ProviderRegistry(bus)
    sessions = SessionManager()

    registry.register(mock_detector)
    registry.register(mock_ocr)
    registry.register(mock_translator)
    registry.register(mock_inpainter)
    registry.register(mock_renderer)
    registry.set_active(PipelineStage.DETECT, "mock-detector")
    registry.set_active(PipelineStage.OCR, "mock-ocr")
    registry.set_active(PipelineStage.TRANSLATE, "mock-translator")
    registry.set_active(PipelineStage.INPAINT, "mock-inpainter")
    registry.set_active(PipelineStage.RENDER, "mock-renderer")

    scheduler = PipelineScheduler(registry, sessions, gpu=1, cpu=4, network=8)
    return scheduler, sessions


class TestRunStage:
    async def test_run_detect(
        self, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
        sample_image_bytes,
    ):
        scheduler, sessions = _make_scheduler(
            mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
        )
        page = sessions.create(sample_image_bytes)
        result = await scheduler.run_stage(page.id, PipelineStage.DETECT)
        assert PipelineStage.DETECT in page.completed_stages
        assert len(page.regions) == 1

    async def test_run_ocr_after_detect(
        self, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
        sample_image_bytes,
    ):
        scheduler, sessions = _make_scheduler(
            mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
        )
        page = sessions.create(sample_image_bytes)
        await scheduler.run_stage(page.id, PipelineStage.DETECT)
        result = await scheduler.run_stage(page.id, PipelineStage.OCR)
        assert PipelineStage.OCR in page.completed_stages


class TestDependencyValidation:
    async def test_ocr_without_detect_raises(
        self, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
        sample_image_bytes,
    ):
        scheduler, sessions = _make_scheduler(
            mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
        )
        page = sessions.create(sample_image_bytes)
        with pytest.raises(StageDependencyError, match="detect"):
            await scheduler.run_stage(page.id, PipelineStage.OCR)

    async def test_translate_without_ocr_raises(
        self, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
        sample_image_bytes,
    ):
        scheduler, sessions = _make_scheduler(
            mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
        )
        page = sessions.create(sample_image_bytes)
        await scheduler.run_stage(page.id, PipelineStage.DETECT)
        with pytest.raises(StageDependencyError, match="ocr"):
            await scheduler.run_stage(page.id, PipelineStage.TRANSLATE)

    async def test_render_requires_both_translate_and_inpaint(
        self, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
        sample_image_bytes,
    ):
        scheduler, sessions = _make_scheduler(
            mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
        )
        page = sessions.create(sample_image_bytes)
        await scheduler.run_stage(page.id, PipelineStage.DETECT)
        await scheduler.run_stage(page.id, PipelineStage.OCR)
        await scheduler.run_stage(page.id, PipelineStage.TRANSLATE)
        with pytest.raises(StageDependencyError, match="inpaint"):
            await scheduler.run_stage(page.id, PipelineStage.RENDER)


class TestRunAll:
    async def test_runs_all_stages(
        self, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
        sample_image_bytes,
    ):
        scheduler, sessions = _make_scheduler(
            mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
        )
        page = sessions.create(sample_image_bytes)
        stages_completed = []

        def on_progress(stage, frac, msg):
            if frac == 1.0:
                stages_completed.append(stage)

        await scheduler.run_all(page.id, progress=on_progress)
        assert len(page.completed_stages) == 5
        assert PipelineStage.RENDER in page.completed_stages


class TestSemaphores:
    async def test_gpu_concurrency_limits(
        self, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
        sample_image_bytes,
    ):
        scheduler, sessions = _make_scheduler(
            mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
        )
        p1 = sessions.create(sample_image_bytes)
        p2 = sessions.create(sample_image_bytes)

        # Both should complete — semaphore serializes, doesn't deadlock
        await asyncio.gather(
            scheduler.run_stage(p1.id, PipelineStage.DETECT),
            scheduler.run_stage(p2.id, PipelineStage.DETECT),
        )
        assert PipelineStage.DETECT in p1.completed_stages
        assert PipelineStage.DETECT in p2.completed_stages
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_pipeline/test_scheduler.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement scheduler**

```python
# neko/pipeline/scheduler.py
from __future__ import annotations
import asyncio
from typing import Any, Callable

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import DetectionResult
from neko.pipeline.session import SessionManager
from neko.runtime.registry import ProviderRegistry


STAGE_DEPENDENCIES: dict[PipelineStage, list[PipelineStage]] = {
    PipelineStage.DETECT: [],
    PipelineStage.OCR: [PipelineStage.DETECT],
    PipelineStage.TRANSLATE: [PipelineStage.OCR],
    PipelineStage.INPAINT: [PipelineStage.DETECT],
    PipelineStage.RENDER: [PipelineStage.TRANSLATE, PipelineStage.INPAINT],
}

STAGE_ORDER = [
    PipelineStage.DETECT,
    PipelineStage.OCR,
    PipelineStage.TRANSLATE,
    PipelineStage.INPAINT,
    PipelineStage.RENDER,
]


class StageDependencyError(Exception):
    pass


StageProgressCallback = Callable[[PipelineStage, float, str], None]


class PipelineScheduler:
    def __init__(
        self,
        registry: ProviderRegistry,
        sessions: SessionManager,
        gpu: int = 1,
        cpu: int = 4,
        network: int = 8,
    ):
        self._registry = registry
        self._sessions = sessions
        self._semaphores = {
            ResourceType.GPU: asyncio.Semaphore(gpu),
            ResourceType.CPU: asyncio.Semaphore(cpu),
            ResourceType.NETWORK: asyncio.Semaphore(network),
        }

    def _validate_dependencies(self, page_id: str, stage: PipelineStage) -> None:
        session = self._sessions.get(page_id)
        for dep in STAGE_DEPENDENCIES[stage]:
            if dep not in session.artifacts:
                raise StageDependencyError(
                    f"Stage '{stage.value}' requires '{dep.value}' to run first"
                )

    async def run_stage(
        self,
        page_id: str,
        stage: PipelineStage,
        progress: StageProgressCallback | None = None,
    ) -> Any:
        self._validate_dependencies(page_id, stage)

        provider = await self._registry.get_or_load(stage)
        session = self._sessions.get(page_id)
        sem = self._semaphores[provider.resource_type]

        async with sem:
            if progress:
                progress(stage, 0.0, f"Running {stage.value}")

            if stage == PipelineStage.DETECT:
                result = await provider.detect(session.image)
            elif stage == PipelineStage.OCR:
                detection = session.artifacts[PipelineStage.DETECT]
                result = await provider.recognize(session.image, detection.regions)
            elif stage == PipelineStage.TRANSLATE:
                texts = session.artifacts[PipelineStage.OCR]
                result = await provider.translate(texts)
            elif stage == PipelineStage.INPAINT:
                detection = session.artifacts[PipelineStage.DETECT]
                result = await provider.inpaint(
                    session.image, detection.regions, detection.mask,
                )
            elif stage == PipelineStage.RENDER:
                translations = session.artifacts[PipelineStage.TRANSLATE]
                base_image = session.artifacts.get(PipelineStage.INPAINT, session.image)
                result = await provider.render(base_image, translations)

            session.artifacts[stage] = result

            if progress:
                progress(stage, 1.0, f"Completed {stage.value}")

            return result

    async def run_all(
        self,
        page_id: str,
        progress: StageProgressCallback | None = None,
    ) -> None:
        for stage in STAGE_ORDER:
            await self.run_stage(page_id, stage, progress)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_pipeline/test_scheduler.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/pipeline/scheduler.py neko-server/tests/test_pipeline/test_scheduler.py
git commit -m "feat(server): add pipeline scheduler with dependencies and semaphores"
```

---

## Task 11: Stubbed Providers

**Files:**
- Create: `neko-server/neko/providers/detection/google_vision.py`
- Create: `neko-server/neko/providers/inpainting/stability.py`
- Create: `neko-server/neko/providers/translation/deepl.py`
- Create: `neko-server/neko/providers/rendering/neko_renderer.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_providers/test_stubs.py (create this file)
import pytest
from neko.providers.detection.google_vision import GoogleVisionDetector
from neko.providers.inpainting.stability import StabilityInpainter
from neko.providers.translation.deepl import DeepLTranslator
from neko.providers.rendering.neko_renderer import NekoRenderer
from neko.core.enums import PipelineStage, ResourceType


class TestGoogleVisionDetectorStub:
    def test_metadata(self):
        p = GoogleVisionDetector()
        assert p.name == "google-vision"
        assert p.stage == PipelineStage.DETECT
        assert p.resource_type == ResourceType.NETWORK

    async def test_detect_raises_not_implemented(self):
        p = GoogleVisionDetector()
        await p.load()
        with pytest.raises(NotImplementedError):
            await p.detect(b"img")


class TestStabilityInpainterStub:
    def test_metadata(self):
        p = StabilityInpainter()
        assert p.name == "stability"
        assert p.stage == PipelineStage.INPAINT
        assert p.resource_type == ResourceType.NETWORK

    async def test_inpaint_raises_not_implemented(self):
        p = StabilityInpainter()
        await p.load()
        with pytest.raises(NotImplementedError):
            await p.inpaint(b"img", [], None)


class TestDeepLTranslatorStub:
    def test_metadata(self):
        p = DeepLTranslator()
        assert p.name == "deepl"
        assert p.stage == PipelineStage.TRANSLATE
        assert p.resource_type == ResourceType.NETWORK

    async def test_translate_raises_not_implemented(self):
        p = DeepLTranslator()
        await p.load()
        with pytest.raises(NotImplementedError):
            await p.translate([])


class TestNekoRendererStub:
    def test_metadata(self):
        p = NekoRenderer()
        assert p.name == "neko-renderer"
        assert p.stage == PipelineStage.RENDER
        assert p.resource_type == ResourceType.CPU

    async def test_render_raises_not_implemented(self):
        p = NekoRenderer()
        await p.load()
        with pytest.raises(NotImplementedError):
            await p.render(b"img", [])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_providers/test_stubs.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement all four stubs**

```python
# neko/providers/detection/google_vision.py
from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import DetectionResult
from neko.providers.base import DetectorProvider, ProgressCallback


class GoogleVisionDetector(DetectorProvider):
    name = "google-vision"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.NETWORK

    def __init__(self):
        self._loaded = False

    async def load(self, progress_callback: ProgressCallback | None = None) -> None:
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    async def detect(self, image: bytes) -> DetectionResult:
        raise NotImplementedError("Google Vision detector not yet implemented")
```

```python
# neko/providers/inpainting/stability.py
from typing import Any
from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion
from neko.providers.base import InpainterProvider, ProgressCallback


class StabilityInpainter(InpainterProvider):
    name = "stability"
    stage = PipelineStage.INPAINT
    resource_type = ResourceType.NETWORK

    def __init__(self):
        self._loaded = False

    async def load(self, progress_callback: ProgressCallback | None = None) -> None:
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    async def inpaint(self, image: bytes, regions: list[TextRegion], mask_data: Any = None) -> bytes:
        raise NotImplementedError("Stability AI inpainter not yet implemented")
```

```python
# neko/providers/translation/deepl.py
from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import RecognizedText, TranslatedText
from neko.providers.base import TranslatorProvider, ProgressCallback


class DeepLTranslator(TranslatorProvider):
    name = "deepl"
    stage = PipelineStage.TRANSLATE
    resource_type = ResourceType.NETWORK

    def __init__(self):
        self._loaded = False

    async def load(self, progress_callback: ProgressCallback | None = None) -> None:
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    async def translate(self, texts: list[RecognizedText]) -> list[TranslatedText]:
        raise NotImplementedError("DeepL translator not yet implemented")
```

```python
# neko/providers/rendering/neko_renderer.py
from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TranslatedText
from neko.providers.base import RendererProvider, ProgressCallback


class NekoRenderer(RendererProvider):
    name = "neko-renderer"
    stage = PipelineStage.RENDER
    resource_type = ResourceType.CPU

    def __init__(self):
        self._loaded = False

    async def load(self, progress_callback: ProgressCallback | None = None) -> None:
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False

    @property
    def is_loaded(self) -> bool:
        return self._loaded

    async def render(self, image: bytes, translations: list[TranslatedText]) -> bytes:
        raise NotImplementedError("Neko renderer not yet implemented")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_providers/test_stubs.py -v`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/providers/ neko-server/tests/test_providers/test_stubs.py
git commit -m "feat(server): add stubbed providers (google vision, stability, deepl, renderer)"
```

---

## Task 12: Working Provider — YoloBubbleDetector

Migrates `tools/manga-ocr-server/bubble_segmenter.py` behind the `DetectorProvider` ABC. Keeps PyTorch/ultralytics inference for now; ONNX conversion is a future step.

**Files:**
- Create: `neko-server/neko/providers/detection/yolo_bubbles.py`
- Existing reference: `tools/manga-ocr-server/bubble_segmenter.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_providers/test_yolo_bubbles.py (create this file)
from neko.providers.detection.yolo_bubbles import YoloBubbleDetector
from neko.core.enums import PipelineStage, ResourceType


class TestYoloBubbleDetectorMeta:
    def test_metadata(self):
        from unittest.mock import MagicMock
        mm = MagicMock()
        p = YoloBubbleDetector(model_manager=mm)
        assert p.name == "yolo-bubbles"
        assert p.stage == PipelineStage.DETECT
        assert p.resource_type == ResourceType.GPU
        assert not p.is_loaded
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_providers/test_yolo_bubbles.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement YoloBubbleDetector**

```python
# neko/providers/detection/yolo_bubbles.py
from __future__ import annotations
import io
import numpy as np
from PIL import Image

from neko.core.enums import PipelineStage, ResourceType, RegionType, BlockType
from neko.core.models import DetectionResult, TextRegion
from neko.providers.base import DetectorProvider, ProgressCallback
from neko.runtime.model_manager import ModelManager


class YoloBubbleDetector(DetectorProvider):
    name = "yolo-bubbles"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.GPU

    HF_REPO = "kitsumed/yolov8m_seg-speech-bubble"
    HF_FILE = "model.pt"

    def __init__(self, model_manager: ModelManager, confidence: float = 0.5, min_area: int = 3000, margin: int = 5):
        self._model_manager = model_manager
        self._model = None
        self._confidence = confidence
        self._min_area = min_area
        self._margin = margin

    async def load(self, progress_callback: ProgressCallback | None = None) -> None:
        model_path = await self._model_manager.ensure_model(
            self.HF_REPO, self.HF_FILE, progress=progress_callback,
        )
        from ultralytics import YOLO
        self._model = YOLO(str(model_path))

    async def unload(self) -> None:
        self._model = None

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    async def detect(self, image: bytes) -> DetectionResult:
        pil_img = Image.open(io.BytesIO(image)).convert("RGB")
        w, h = pil_img.size

        results = self._model(pil_img, conf=self._confidence, verbose=False)[0]

        instances = []
        if results.masks is not None:
            for i, mask_tensor in enumerate(results.masks.data):
                mask_np = mask_tensor.cpu().numpy()
                mask_resized = np.array(
                    Image.fromarray((mask_np * 255).astype(np.uint8)).resize((w, h), Image.NEAREST)
                )
                bbox = results.boxes[i].xyxy[0].cpu().numpy().astype(int)
                area = int((bbox[2] - bbox[0]) * (bbox[3] - bbox[1]))
                if area < self._min_area:
                    continue
                instances.append({"mask": mask_resized, "bbox": bbox, "area": area})

        instances.sort(key=lambda x: x["area"], reverse=True)

        id_mask = np.zeros((h, w), dtype=np.uint8)
        regions = []
        margin = self._margin

        for idx, inst in enumerate(instances[:255]):
            bubble_id = idx + 1
            id_mask[inst["mask"] > 127] = bubble_id

            x0, y0, x1, y1 = inst["bbox"]
            bx = max(0, int(x0) - margin)
            by = max(0, int(y0) - margin)
            bw = min(w, int(x1) + margin) - bx
            bh = min(h, int(y1) + margin) - by

            regions.append(TextRegion(
                bounding_box=(float(bx), float(by), float(bx + bw), float(by + bh)),
                region_type=RegionType.BUBBLE,
                block_type=BlockType.TEXT,
                confidence=float(results.boxes[idx].conf[0]),
            ))

        return DetectionResult(
            regions=regions,
            mask=id_mask,
            metadata={"raw_count": len(instances), "model": self.HF_REPO},
        )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_providers/test_yolo_bubbles.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/providers/detection/yolo_bubbles.py neko-server/tests/test_providers/test_yolo_bubbles.py
git commit -m "feat(server): migrate YoloBubbleDetector provider from bubble_segmenter.py"
```

---

## Task 13: Working Provider — LaMaProvider

Migrates `tools/manga-ocr-server/lama_manga.py` and the inpainting mask pipeline from `server.py` behind the `InpainterProvider` ABC.

**Files:**
- Create: `neko-server/neko/providers/inpainting/lama.py`
- Existing reference: `tools/manga-ocr-server/lama_manga.py`, `tools/manga-ocr-server/server.py` lines 96-236

- [ ] **Step 1: Write the failing test**

```python
# tests/test_providers/test_lama.py (create this file)
from neko.providers.inpainting.lama import LaMaProvider
from neko.core.enums import PipelineStage, ResourceType


class TestLaMaProviderMeta:
    def test_metadata(self):
        from unittest.mock import MagicMock
        mm = MagicMock()
        p = LaMaProvider(model_manager=mm)
        assert p.name == "lama"
        assert p.stage == PipelineStage.INPAINT
        assert p.resource_type == ResourceType.GPU
        assert not p.is_loaded
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_providers/test_lama.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement LaMaProvider**

This file contains the full LaMa model architecture (copied from `lama_manga.py`) plus the two-stage mask expansion pipeline (from `server.py`). The key change: `mask_data` (the bubble ID mask) comes from the method parameter instead of a class-level cache.

```python
# neko/providers/inpainting/lama.py
from __future__ import annotations
import io
from typing import Any
import cv2
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from safetensors.torch import load_file
from PIL import Image

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion
from neko.providers.base import InpainterProvider, ProgressCallback
from neko.runtime.model_manager import ModelManager


# --- LaMa model architecture (from lama_manga.py) ---

class FourierUnit(nn.Module):
    def __init__(self, channels):
        super().__init__()
        self.conv_layer = nn.Conv2d(channels * 2, channels * 2, 1, bias=False)
        self.bn = nn.BatchNorm2d(channels * 2)

    def forward(self, x):
        B, C, H, W = x.shape
        ffted = torch.fft.rfft2(x, norm="ortho")
        ffted = torch.stack([ffted.real, ffted.imag], dim=-1)
        ffted = ffted.permute(0, 1, 4, 2, 3).contiguous().view(B, C * 2, H, -1)
        ffted = F.relu(self.bn(self.conv_layer(ffted)), inplace=True)
        C2 = ffted.shape[1] // 2
        ffted = ffted.view(B, C2, 2, H, -1).permute(0, 1, 3, 4, 2).contiguous()
        ffted = torch.complex(ffted[..., 0], ffted[..., 1])
        return torch.fft.irfft2(ffted, s=(H, W), norm="ortho")


class SpectralTransform(nn.Module):
    def __init__(self, channels):
        super().__init__()
        half = channels // 2
        self.conv1 = nn.Sequential(
            nn.Conv2d(channels, half, 1, bias=False),
            nn.BatchNorm2d(half),
            nn.ReLU(inplace=True),
        )
        self.fu = FourierUnit(half)
        self.conv2 = nn.Conv2d(half, channels, 1, bias=False)

    def forward(self, x):
        return self.conv2(self.fu(self.conv1(x)))


class FFC(nn.Module):
    def __init__(self, in_ch, out_ch, kernel_size, ratio_gin, ratio_gout, stride=1, padding=0):
        super().__init__()
        in_cg = int(in_ch * ratio_gin)
        in_cl = in_ch - in_cg
        out_cg = int(out_ch * ratio_gout)
        out_cl = out_ch - out_cg
        self.ratio_gin = ratio_gin
        self.ratio_gout = ratio_gout
        if in_cl > 0 and out_cl > 0:
            self.convl2l = nn.Conv2d(in_cl, out_cl, kernel_size, stride, padding, bias=False)
        if in_cl > 0 and out_cg > 0:
            self.convl2g = nn.Conv2d(in_cl, out_cg, kernel_size, stride, padding, bias=False)
        if in_cg > 0 and out_cl > 0:
            self.convg2l = nn.Conv2d(in_cg, out_cl, kernel_size, stride, padding, bias=False)
        if in_cg > 0 and out_cg > 0:
            self.convg2g = SpectralTransform(out_cg)

    def forward(self, x):
        x_l = x if self.ratio_gin == 0 else x[0]
        x_g = None if self.ratio_gin == 0 else x[1]
        out_xl = self.convl2l(x_l) if hasattr(self, "convl2l") else 0
        if hasattr(self, "convg2l") and x_g is not None:
            out_xl = out_xl + self.convg2l(x_g)
        out_xg = self.convl2g(x_l) if hasattr(self, "convl2g") else 0
        if hasattr(self, "convg2g") and x_g is not None:
            out_xg = out_xg + self.convg2g(x_g)
        if self.ratio_gout == 0:
            return out_xl
        return out_xl, out_xg


class FFCBnAct(nn.Module):
    def __init__(self, in_ch, out_ch, kernel_size, ratio_gin=0, ratio_gout=0, stride=1, padding=0, relu=True):
        super().__init__()
        out_cl = out_ch - int(out_ch * ratio_gout)
        out_cg = int(out_ch * ratio_gout)
        self.ffc = FFC(in_ch, out_ch, kernel_size, ratio_gin, ratio_gout, stride, padding)
        self.ratio_gout = ratio_gout
        self.use_relu = relu
        if out_cl > 0:
            self.bn_l = nn.BatchNorm2d(out_cl)
        if out_cg > 0:
            self.bn_g = nn.BatchNorm2d(out_cg)

    def forward(self, x):
        if self.ratio_gout == 0:
            x_l = self.bn_l(self.ffc(x))
            return F.relu(x_l, inplace=True) if self.use_relu else x_l
        x_l, x_g = self.ffc(x)
        x_l = self.bn_l(x_l)
        x_g = self.bn_g(x_g)
        if self.use_relu:
            x_l = F.relu(x_l, inplace=True)
            x_g = F.relu(x_g, inplace=True)
        return x_l, x_g


class FFCResBlock(nn.Module):
    def __init__(self, channels, ratio=0.75):
        super().__init__()
        self.conv1 = FFCBnAct(channels, channels, 3, ratio, ratio, padding=1)
        self.conv2 = FFCBnAct(channels, channels, 3, ratio, ratio, padding=1)

    def forward(self, x):
        x_l, x_g = x
        h_l, h_g = self.conv1(x)
        h_l, h_g = self.conv2((h_l, h_g))
        return x_l + h_l, x_g + h_g


class LaMaMangaGenerator(nn.Module):
    def __init__(self):
        super().__init__()
        layers = [nn.Identity()] * 35
        layers[1] = FFCBnAct(4, 64, 7, 0, 0, stride=1, padding=0)
        layers[2] = FFCBnAct(64, 128, 3, 0, 0, stride=2, padding=1)
        layers[3] = FFCBnAct(128, 256, 3, 0, 0, stride=2, padding=1)
        layers[4] = FFCBnAct(256, 512, 3, 0, 0.75, stride=2, padding=1)
        for i in range(18):
            layers[5 + i] = FFCResBlock(512, 0.75)
        layers[24] = nn.ConvTranspose2d(512, 256, 3, 2, 1, output_padding=1)
        layers[25] = nn.BatchNorm2d(256)
        layers[27] = nn.ConvTranspose2d(256, 128, 3, 2, 1, output_padding=1)
        layers[28] = nn.BatchNorm2d(128)
        layers[30] = nn.ConvTranspose2d(128, 64, 3, 2, 1, output_padding=1)
        layers[31] = nn.BatchNorm2d(64)
        layers[34] = nn.Conv2d(64, 3, 7)
        self.model = nn.ModuleList(layers)

    def forward(self, x):
        x = F.pad(x, [3, 3, 3, 3], mode="reflect")
        x = self.model[1](x)
        x = self.model[2](x)
        x = self.model[3](x)
        x = self.model[4](x)
        for i in range(18):
            x = self.model[5 + i](x)
        x_l, x_g = x
        x = torch.cat([x_l, x_g], dim=1)
        x = F.relu(self.model[25](self.model[24](x)), inplace=True)
        x = F.relu(self.model[28](self.model[27](x)), inplace=True)
        x = F.relu(self.model[31](self.model[30](x)), inplace=True)
        x = F.pad(x, [3, 3, 3, 3], mode="reflect")
        return torch.sigmoid(self.model[34](x))


def _pad_to_mod(img, mask, mod=8):
    h, w = img.shape[2], img.shape[3]
    ph = (mod - h % mod) % mod
    pw = (mod - w % mod) % mod
    if ph == 0 and pw == 0:
        return img, mask, h, w
    img = F.pad(img, [0, pw, 0, ph], mode="reflect")
    mask = F.pad(mask, [0, pw, 0, ph], mode="constant", value=0)
    return img, mask, h, w


# --- Provider ---

class LaMaProvider(InpainterProvider):
    name = "lama"
    stage = PipelineStage.INPAINT
    resource_type = ResourceType.GPU

    HF_REPO = "mayocream/lama-manga"
    HF_FILE = "lama-manga.safetensors"
    CROP_MARGIN = 256
    CROP_TRIGGER = 4096
    PAD_MOD = 8

    def __init__(self, model_manager: ModelManager, device=None):
        self._model_manager = model_manager
        self._device = device or torch.device("cpu")
        self._model: LaMaMangaGenerator | None = None

    async def load(self, progress_callback: ProgressCallback | None = None) -> None:
        path = await self._model_manager.ensure_model(
            self.HF_REPO, self.HF_FILE, progress=progress_callback,
        )
        self._model = LaMaMangaGenerator()
        weights = load_file(str(path))
        self._model.load_state_dict(weights, strict=False)
        self._model.to(self._device).eval()

    async def unload(self) -> None:
        self._model = None

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    async def inpaint(self, image: bytes, regions: list[TextRegion], mask_data: Any = None) -> bytes:
        pil_img = Image.open(io.BytesIO(image)).convert("RGB")
        img_np = np.array(pil_img)
        h, w = img_np.shape[:2]

        bubble_mask = mask_data
        mask_np = self._build_base_mask(img_np, regions)

        if np.count_nonzero(mask_np) == 0:
            return image

        mask_np = self._stage1_close_edges(mask_np)
        mask_np = self._stage2_expand(img_np, mask_np, regions, bubble_mask)
        img_np, mask_np = self._flat_fill(img_np, mask_np, bubble_mask)

        if np.count_nonzero(mask_np) > 0:
            img_np = self._run_lama(img_np, mask_np)

        buf = io.BytesIO()
        Image.fromarray(img_np).save(buf, format="PNG")
        return buf.getvalue()

    def _build_base_mask(self, img_np: np.ndarray, regions: list[TextRegion]) -> np.ndarray:
        h, w = img_np.shape[:2]
        mask = np.zeros((h, w), dtype=np.uint8)
        for r in regions:
            x0, y0, x1, y1 = r.bounding_box
            ix0 = max(0, int(x0) - 3)
            iy0 = max(0, int(y0) - 3)
            ix1 = min(w, int(x1) + 3)
            iy1 = min(h, int(y1) + 3)
            mask[iy0:iy1, ix0:ix1] = 255
        return mask

    def _stage1_close_edges(self, mask: np.ndarray) -> np.ndarray:
        kernel = cv2.getStructuringElement(cv2.MORPH_CROSS, (5, 5))
        return cv2.dilate(mask, kernel, iterations=1)

    def _stage2_expand(
        self, img_np: np.ndarray, mask_np: np.ndarray,
        regions: list[TextRegion], bubble_mask: np.ndarray | None,
    ) -> np.ndarray:
        h, w = img_np.shape[:2]
        expand_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        gray = cv2.cvtColor(img_np, cv2.COLOR_RGB2GRAY)
        white_zone = (gray > 200).astype(np.uint8) * 255

        if bubble_mask is None or bubble_mask.shape != (h, w):
            expanded = mask_np.copy()
            for _ in range(5):
                dilated = cv2.dilate(expanded, expand_kernel)
                expanded = cv2.bitwise_and(dilated, white_zone)
                expanded = cv2.bitwise_or(expanded, mask_np)
            return expanded

        expanded = mask_np.copy()
        for r in regions:
            x0, y0, x1, y1 = (int(v) for v in r.bounding_box)
            rx0, ry0 = max(0, x0), max(0, y0)
            rx1, ry1 = min(w, x1), min(h, y1)

            roi_bubble = bubble_mask[ry0:ry1, rx0:rx1]
            nonzero_ids = roi_bubble[roi_bubble > 0]

            if len(nonzero_ids) == 0:
                region_mask = np.zeros((h, w), dtype=np.uint8)
                region_mask[ry0:ry1, rx0:rx1] = mask_np[ry0:ry1, rx0:rx1]
                for _ in range(min(5, 8)):
                    dilated = cv2.dilate(region_mask, expand_kernel)
                    region_mask = cv2.bitwise_and(dilated, white_zone)
                    region_mask = cv2.bitwise_or(region_mask, mask_np)
                expanded = cv2.bitwise_or(expanded, region_mask)
                continue

            dominant_id = int(np.bincount(nonzero_ids).argmax())
            font_size = ry1 - ry0
            radius = max(2, min(8, int(font_size * 0.16)))
            bubble_zone = (bubble_mask == dominant_id).astype(np.uint8) * 255

            region_mask = np.zeros((h, w), dtype=np.uint8)
            region_mask[ry0:ry1, rx0:rx1] = mask_np[ry0:ry1, rx0:rx1]
            for _ in range(radius):
                dilated = cv2.dilate(region_mask, expand_kernel)
                dilated = cv2.bitwise_and(dilated, bubble_zone)
                region_mask = cv2.bitwise_or(region_mask, dilated)
            expanded = cv2.bitwise_or(expanded, region_mask)

        return expanded

    def _flat_fill(
        self, img_np: np.ndarray, mask_np: np.ndarray, bubble_mask: np.ndarray | None,
    ) -> tuple[np.ndarray, np.ndarray]:
        if bubble_mask is None or bubble_mask.shape != img_np.shape[:2]:
            return img_np, mask_np

        h, w = img_np.shape[:2]
        bubble_ids = np.unique(bubble_mask[mask_np > 0])
        bubble_ids = bubble_ids[bubble_ids > 0]

        for bid in bubble_ids:
            bid = int(bid)
            bubble_zone = bubble_mask == bid
            masked_in = (mask_np > 0) & bubble_zone
            unmasked_in = (~(mask_np > 0)) & bubble_zone
            unmasked_pixels = img_np[unmasked_in]
            if len(unmasked_pixels) < 10:
                continue
            if unmasked_pixels.astype(float).std(axis=0).max() < 10:
                median_color = np.median(unmasked_pixels, axis=0).astype(np.uint8)
                img_np[masked_in] = median_color
                mask_np[masked_in] = 0

        return img_np, mask_np

    def _forward_crop(self, img_np: np.ndarray, mask_np: np.ndarray, x0, y0, x1, y1):
        h_img, w_img = img_np.shape[:2]
        cx0 = max(0, x0 - self.CROP_MARGIN)
        cy0 = max(0, y0 - self.CROP_MARGIN)
        cx1 = min(w_img, x1 + self.CROP_MARGIN)
        cy1 = min(h_img, y1 + self.CROP_MARGIN)

        crop_img = img_np[cy0:cy1, cx0:cx1].copy()
        crop_mask = mask_np[cy0:cy1, cx0:cx1].copy()
        if np.count_nonzero(crop_mask) == 0:
            return

        img_t = torch.from_numpy(crop_img).permute(2, 0, 1).unsqueeze(0).float().to(self._device) / 255.0
        mask_t = torch.from_numpy(crop_mask).unsqueeze(0).unsqueeze(0).float().to(self._device) / 255.0
        mask_t = (mask_t > 0.5).float()
        img_t, mask_t, orig_h, orig_w = _pad_to_mod(img_t, mask_t, self.PAD_MOD)
        masked_img = img_t * (1 - mask_t)
        inp = torch.cat([masked_img, mask_t], dim=1)

        with torch.no_grad():
            out = self._model(inp)

        out = out[:, :, :orig_h, :orig_w]
        mask_t = mask_t[:, :, :orig_h, :orig_w]
        result = out * mask_t + img_t[:, :, :orig_h, :orig_w] * (1 - mask_t)
        result = (result.squeeze(0).permute(1, 2, 0).cpu().numpy() * 255).clip(0, 255).astype(np.uint8)

        m = crop_mask > 0
        img_np[cy0:cy1, cx0:cx1][m] = result[m]

    def _merge_windows(self, windows):
        if not windows:
            return []
        windows = sorted(windows, key=lambda w: (w[1], w[0]))
        merged = [list(windows[0])]
        for x0, y0, x1, y1 in windows[1:]:
            cur = merged[-1]
            if x0 <= cur[2] and y0 <= cur[3]:
                cur[2] = max(cur[2], x1)
                cur[3] = max(cur[3], y1)
            else:
                merged.append([x0, y0, x1, y1])
        return [tuple(m) for m in merged]

    def _run_lama(self, img_np: np.ndarray, mask_np: np.ndarray) -> np.ndarray:
        mask_np = (mask_np > 127).astype(np.uint8) * 255
        h, w = img_np.shape[:2]

        if max(h, w) <= self.CROP_TRIGGER:
            self._forward_crop(img_np, mask_np, 0, 0, w, h)
        else:
            contours, _ = cv2.findContours(mask_np, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            windows = [(x, y, x + bw, y + bh) for x, y, bw, bh in (cv2.boundingRect(c) for c in contours)]
            for x0, y0, x1, y1 in self._merge_windows(windows):
                self._forward_crop(img_np, mask_np, x0, y0, x1, y1)

        return img_np
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_providers/test_lama.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/providers/inpainting/lama.py neko-server/tests/test_providers/test_lama.py
git commit -m "feat(server): migrate LaMa inpainting provider from lama_manga.py"
```

---

## Task 14: Working Provider — MangaOcrProvider

Wraps the `manga-ocr` library behind the `OCRProvider` ABC.

**Files:**
- Create: `neko-server/neko/providers/ocr/manga_ocr.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_providers/test_manga_ocr.py (create this file)
from neko.providers.ocr.manga_ocr import MangaOcrProvider
from neko.core.enums import PipelineStage, ResourceType


class TestMangaOcrProviderMeta:
    def test_metadata(self):
        from unittest.mock import MagicMock
        p = MangaOcrProvider(model_manager=MagicMock())
        assert p.name == "manga-ocr"
        assert p.stage == PipelineStage.OCR
        assert p.resource_type == ResourceType.GPU
        assert not p.is_loaded
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_providers/test_manga_ocr.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement MangaOcrProvider**

```python
# neko/providers/ocr/manga_ocr.py
from __future__ import annotations
import io
from PIL import Image

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion, RecognizedText
from neko.providers.base import OCRProvider, ProgressCallback
from neko.runtime.model_manager import ModelManager


class MangaOcrProvider(OCRProvider):
    name = "manga-ocr"
    stage = PipelineStage.OCR
    resource_type = ResourceType.GPU

    def __init__(self, model_manager: ModelManager):
        self._model_manager = model_manager
        self._ocr = None

    async def load(self, progress_callback: ProgressCallback | None = None) -> None:
        if progress_callback:
            progress_callback(0.0, "Loading manga-ocr model")
        from manga_ocr import MangaOcr
        self._ocr = MangaOcr(force_cpu=True)
        if progress_callback:
            progress_callback(1.0, "manga-ocr ready")

    async def unload(self) -> None:
        self._ocr = None

    @property
    def is_loaded(self) -> bool:
        return self._ocr is not None

    async def recognize(self, image: bytes, regions: list[TextRegion]) -> list[RecognizedText]:
        pil_img = Image.open(io.BytesIO(image)).convert("RGB")
        results = []

        for region in regions:
            x0, y0, x1, y1 = (int(v) for v in region.bounding_box)
            crop = pil_img.crop((x0, y0, x1, y1))
            text = self._ocr(crop)
            results.append(RecognizedText(
                region=region,
                text=text,
                confidence=1.0,
            ))

        return results
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_providers/test_manga_ocr.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/providers/ocr/manga_ocr.py neko-server/tests/test_providers/test_manga_ocr.py
git commit -m "feat(server): migrate manga-ocr provider"
```

---

## Task 15: API Dependencies + Pages Router

**Files:**
- Create: `neko-server/neko/api/dependencies.py`
- Create: `neko-server/neko/api/pages.py`
- Create: `neko-server/tests/test_api/test_pages.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_api/test_pages.py
import pytest
from httpx import AsyncClient, ASGITransport
from neko.main import create_app


@pytest.fixture
async def client():
    app = create_app(config_path=None, env_file=None)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


class TestUploadPage:
    async def test_upload_returns_page_id(self, client, sample_image_bytes):
        resp = await client.post("/pages", files={"file": ("test.png", sample_image_bytes, "image/png")})
        assert resp.status_code == 201
        data = resp.json()
        assert "page_id" in data
        assert "created_at" in data

    async def test_upload_no_file_returns_422(self, client):
        resp = await client.post("/pages")
        assert resp.status_code == 422


class TestListPages:
    async def test_list_empty(self, client):
        resp = await client.get("/pages")
        assert resp.status_code == 200
        assert resp.json() == []

    async def test_list_after_upload(self, client, sample_image_bytes):
        await client.post("/pages", files={"file": ("t.png", sample_image_bytes, "image/png")})
        resp = await client.get("/pages")
        assert len(resp.json()) == 1


class TestGetPage:
    async def test_get_existing(self, client, sample_image_bytes):
        upload = await client.post("/pages", files={"file": ("t.png", sample_image_bytes, "image/png")})
        page_id = upload.json()["page_id"]
        resp = await client.get(f"/pages/{page_id}")
        assert resp.status_code == 200
        assert resp.json()["id"] == page_id

    async def test_get_missing_returns_404(self, client):
        resp = await client.get("/pages/nonexistent")
        assert resp.status_code == 404


class TestDeletePage:
    async def test_delete_existing(self, client, sample_image_bytes):
        upload = await client.post("/pages", files={"file": ("t.png", sample_image_bytes, "image/png")})
        page_id = upload.json()["page_id"]
        resp = await client.delete(f"/pages/{page_id}")
        assert resp.status_code == 204
        get_resp = await client.get(f"/pages/{page_id}")
        assert get_resp.status_code == 404
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_api/test_pages.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement dependencies helper**

```python
# neko/api/dependencies.py
from __future__ import annotations
from fastapi import Request
from neko.pipeline.session import SessionManager
from neko.pipeline.scheduler import PipelineScheduler
from neko.runtime.registry import ProviderRegistry
from neko.runtime.event_bus import EventBus


def get_sessions(request: Request) -> SessionManager:
    return request.app.state.sessions


def get_scheduler(request: Request) -> PipelineScheduler:
    return request.app.state.scheduler


def get_registry(request: Request) -> ProviderRegistry:
    return request.app.state.registry


def get_event_bus(request: Request) -> EventBus:
    return request.app.state.event_bus
```

- [ ] **Step 4: Implement pages router**

```python
# neko/api/pages.py
from __future__ import annotations
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, Response
from neko.api.dependencies import get_sessions
from neko.pipeline.session import SessionManager
from neko.core.enums import PipelineStage

router = APIRouter(prefix="/pages", tags=["pages"])


@router.post("", status_code=201)
async def upload_page(
    file: UploadFile = File(...),
    sessions: SessionManager = Depends(get_sessions),
):
    image_bytes = await file.read()
    session = sessions.create(image_bytes)
    return {"page_id": session.id, "created_at": session.created_at.isoformat()}


@router.get("")
async def list_pages(sessions: SessionManager = Depends(get_sessions)):
    return [s.model_dump() for s in sessions.list()]


@router.get("/{page_id}")
async def get_page(page_id: str, sessions: SessionManager = Depends(get_sessions)):
    try:
        session = sessions.get(page_id)
    except KeyError:
        raise HTTPException(404, f"Page '{page_id}' not found")
    return {
        "id": session.id,
        "created_at": session.created_at.isoformat(),
        "completed_stages": [s.value for s in session.completed_stages],
    }


@router.delete("/{page_id}", status_code=204)
async def delete_page(page_id: str, sessions: SessionManager = Depends(get_sessions)):
    try:
        sessions.delete(page_id)
    except KeyError:
        raise HTTPException(404, f"Page '{page_id}' not found")


@router.post("/{page_id}/save")
async def save_page(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
):
    try:
        from pathlib import Path
        save_dir = Path(f"~/.neko/sessions/{page_id}").expanduser()
        sessions.save(page_id, save_dir)
    except KeyError:
        raise HTTPException(404, f"Page '{page_id}' not found")
    return {"path": str(save_dir)}


@router.post("/load")
async def load_page(
    path: str,
    sessions: SessionManager = Depends(get_sessions),
):
    from pathlib import Path
    load_path = Path(path)
    if not load_path.exists():
        raise HTTPException(404, f"Path '{path}' not found")
    session = sessions.load(load_path)
    return {"page_id": session.id, "created_at": session.created_at.isoformat()}


@router.get("/{page_id}/artifacts/{stage}")
async def get_artifact(
    page_id: str,
    stage: PipelineStage,
    sessions: SessionManager = Depends(get_sessions),
):
    try:
        session = sessions.get(page_id)
    except KeyError:
        raise HTTPException(404, f"Page '{page_id}' not found")

    artifact = session.artifacts.get(stage)
    if artifact is None:
        raise HTTPException(404, f"No artifact for stage '{stage.value}'")

    if isinstance(artifact, bytes):
        return Response(content=artifact, media_type="image/png")

    raise HTTPException(400, f"Artifact for '{stage.value}' is not a downloadable image")
```

- [ ] **Step 5: Create minimal main.py app factory**

```python
# neko/main.py
from __future__ import annotations
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from neko.runtime.config import ServerConfig
from neko.runtime.event_bus import EventBus
from neko.runtime.registry import ProviderRegistry
from neko.runtime.model_manager import ModelManager
from neko.pipeline.session import SessionManager
from neko.pipeline.scheduler import PipelineScheduler


def create_app(config_path: Path | str | None = "neko-config.toml", env_file: str | None = ".env") -> FastAPI:

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        config = ServerConfig(
            _env_file=env_file,
            config_path=Path(config_path) if config_path else None,
        )
        event_bus = EventBus()
        model_manager = ModelManager(config.model_cache_dir)
        registry = ProviderRegistry(event_bus)
        sessions = SessionManager()
        scheduler = PipelineScheduler(
            registry, sessions,
            gpu=config.gpu_concurrency,
            cpu=config.cpu_concurrency,
            network=config.network_concurrency,
        )

        app.state.config = config
        app.state.event_bus = event_bus
        app.state.registry = registry
        app.state.sessions = sessions
        app.state.scheduler = scheduler
        app.state.model_manager = model_manager

        yield

    app = FastAPI(title="NEKO Server", version="0.1.0", lifespan=lifespan)

    from neko.api.pages import router as pages_router
    app.include_router(pages_router)

    return app
```

- [ ] **Step 6: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_api/test_pages.py -v`
Expected: all PASS

- [ ] **Step 7: Commit**

```bash
git add neko-server/neko/api/ neko-server/neko/main.py neko-server/tests/test_api/test_pages.py
git commit -m "feat(server): add pages API router and app factory"
```

---

## Task 16: Pipeline API Router

**Files:**
- Create: `neko-server/neko/api/pipeline.py`
- Create: `neko-server/tests/test_api/test_pipeline_api.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_api/test_pipeline_api.py
import pytest
from httpx import AsyncClient, ASGITransport
from neko.main import create_app


@pytest.fixture
async def app_with_mocks(mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer):
    app = create_app(config_path=None, env_file=None)

    @asynccontextmanager
    async def lifespan_override(app):
        from neko.runtime.event_bus import EventBus
        from neko.runtime.registry import ProviderRegistry
        from neko.pipeline.session import SessionManager
        from neko.pipeline.scheduler import PipelineScheduler
        from neko.core.enums import PipelineStage

        event_bus = EventBus()
        registry = ProviderRegistry(event_bus)
        sessions = SessionManager()

        registry.register(mock_detector)
        registry.register(mock_ocr)
        registry.register(mock_translator)
        registry.register(mock_inpainter)
        registry.register(mock_renderer)
        registry.set_active(PipelineStage.DETECT, "mock-detector")
        registry.set_active(PipelineStage.OCR, "mock-ocr")
        registry.set_active(PipelineStage.TRANSLATE, "mock-translator")
        registry.set_active(PipelineStage.INPAINT, "mock-inpainter")
        registry.set_active(PipelineStage.RENDER, "mock-renderer")

        scheduler = PipelineScheduler(registry, sessions)

        app.state.event_bus = event_bus
        app.state.registry = registry
        app.state.sessions = sessions
        app.state.scheduler = scheduler

        yield

    from contextlib import asynccontextmanager
    app.router.lifespan_context = lifespan_override
    return app


@pytest.fixture
async def client(app_with_mocks):
    transport = ASGITransport(app=app_with_mocks)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _upload(client, sample_image_bytes) -> str:
    resp = await client.post("/pages", files={"file": ("t.png", sample_image_bytes, "image/png")})
    return resp.json()["page_id"]


class TestDetectEndpoint:
    async def test_detect_success(self, client, sample_image_bytes):
        page_id = await _upload(client, sample_image_bytes)
        resp = await client.post(f"/pages/{page_id}/detect")
        assert resp.status_code == 200
        data = resp.json()
        assert "regions" in data
        assert len(data["regions"]) == 1

    async def test_detect_missing_page_404(self, client):
        resp = await client.post("/pages/nonexistent/detect")
        assert resp.status_code == 404


class TestOCREndpoint:
    async def test_ocr_without_detect_409(self, client, sample_image_bytes):
        page_id = await _upload(client, sample_image_bytes)
        resp = await client.post(f"/pages/{page_id}/ocr")
        assert resp.status_code == 409

    async def test_ocr_after_detect(self, client, sample_image_bytes):
        page_id = await _upload(client, sample_image_bytes)
        await client.post(f"/pages/{page_id}/detect")
        resp = await client.post(f"/pages/{page_id}/ocr")
        assert resp.status_code == 200
        assert len(resp.json()["texts"]) >= 1


class TestRunAll:
    async def test_run_all_completes(self, client, sample_image_bytes):
        page_id = await _upload(client, sample_image_bytes)
        resp = await client.post(f"/pages/{page_id}/run-all")
        assert resp.status_code == 200
        assert resp.json()["completed_stages"] == ["detect", "ocr", "translate", "inpaint", "render"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_api/test_pipeline_api.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement pipeline router**

```python
# neko/api/pipeline.py
from __future__ import annotations
from fastapi import APIRouter, Depends, HTTPException
from neko.api.dependencies import get_sessions, get_scheduler, get_registry
from neko.pipeline.session import SessionManager
from neko.pipeline.scheduler import PipelineScheduler, StageDependencyError
from neko.runtime.registry import ProviderRegistry
from neko.core.enums import PipelineStage
from neko.core.models import DetectionResult

router = APIRouter(prefix="/pages", tags=["pipeline"])


async def _run_stage(page_id: str, stage: PipelineStage, sessions: SessionManager, scheduler: PipelineScheduler, registry: ProviderRegistry):
    try:
        sessions.get(page_id)
    except KeyError:
        raise HTTPException(404, f"Page '{page_id}' not found")

    provider = registry.get(stage)
    if provider is None:
        active_name = registry.get_active_name(stage)
        if active_name is None:
            raise HTTPException(500, f"No provider configured for '{stage.value}'")
        registry.start_background_load(stage)
        raise HTTPException(202, detail={"status": "loading", "model": active_name})

    try:
        result = await scheduler.run_stage(page_id, stage)
    except StageDependencyError as e:
        raise HTTPException(409, str(e))
    except NotImplementedError as e:
        raise HTTPException(501, str(e))

    return result


@router.post("/{page_id}/detect")
async def detect(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
    scheduler: PipelineScheduler = Depends(get_scheduler),
    registry: ProviderRegistry = Depends(get_registry),
):
    result = await _run_stage(page_id, PipelineStage.DETECT, sessions, scheduler, registry)
    if isinstance(result, DetectionResult):
        return {"regions": [r.model_dump() for r in result.regions]}
    return result


@router.post("/{page_id}/ocr")
async def ocr(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
    scheduler: PipelineScheduler = Depends(get_scheduler),
    registry: ProviderRegistry = Depends(get_registry),
):
    result = await _run_stage(page_id, PipelineStage.OCR, sessions, scheduler, registry)
    return {"texts": [t.model_dump() for t in result]}


@router.post("/{page_id}/translate")
async def translate(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
    scheduler: PipelineScheduler = Depends(get_scheduler),
    registry: ProviderRegistry = Depends(get_registry),
):
    result = await _run_stage(page_id, PipelineStage.TRANSLATE, sessions, scheduler, registry)
    return {"translations": [t.model_dump() for t in result]}


@router.post("/{page_id}/inpaint")
async def inpaint(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
    scheduler: PipelineScheduler = Depends(get_scheduler),
    registry: ProviderRegistry = Depends(get_registry),
):
    await _run_stage(page_id, PipelineStage.INPAINT, sessions, scheduler, registry)
    return {"artifact_url": f"/pages/{page_id}/artifacts/inpaint"}


@router.post("/{page_id}/render")
async def render(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
    scheduler: PipelineScheduler = Depends(get_scheduler),
    registry: ProviderRegistry = Depends(get_registry),
):
    await _run_stage(page_id, PipelineStage.RENDER, sessions, scheduler, registry)
    return {"artifact_url": f"/pages/{page_id}/artifacts/render"}


@router.post("/{page_id}/run-all")
async def run_all(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
    scheduler: PipelineScheduler = Depends(get_scheduler),
):
    try:
        sessions.get(page_id)
    except KeyError:
        raise HTTPException(404, f"Page '{page_id}' not found")

    await scheduler.run_all(page_id)
    session = sessions.get(page_id)
    return {"completed_stages": [s.value for s in session.completed_stages]}
```

- [ ] **Step 4: Register pipeline router in main.py**

Add to `create_app()` in `neko/main.py`, after the pages router import:

```python
    from neko.api.pipeline import router as pipeline_router
    app.include_router(pipeline_router)
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_api/test_pipeline_api.py -v`
Expected: all PASS

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/api/pipeline.py neko-server/neko/main.py neko-server/tests/test_api/test_pipeline_api.py
git commit -m "feat(server): add pipeline API router with stage endpoints"
```

---

## Task 17: Config + Health + Events API Routers

**Files:**
- Create: `neko-server/neko/api/config.py`
- Create: `neko-server/neko/api/events.py`
- Create: `neko-server/tests/test_api/test_config_api.py`
- Create: `neko-server/tests/test_api/test_events.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_api/test_config_api.py
import pytest
from httpx import AsyncClient, ASGITransport
from neko.main import create_app


@pytest.fixture
async def client():
    app = create_app(config_path=None, env_file=None)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


class TestHealthEndpoint:
    async def test_health(self, client):
        resp = await client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert "status" in data
        assert data["status"] == "ok"


class TestConfigEndpoints:
    async def test_get_config(self, client):
        resp = await client.get("/config")
        assert resp.status_code == 200
        data = resp.json()
        assert "active_providers" in data

    async def test_get_providers(self, client):
        resp = await client.get("/config/providers")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)
```

```python
# tests/test_api/test_events.py
import pytest
from httpx import AsyncClient, ASGITransport
from neko.main import create_app


@pytest.fixture
async def client():
    app = create_app(config_path=None, env_file=None)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


class TestSSEEndpoint:
    async def test_events_endpoint_exists(self, client):
        resp = await client.get("/events", headers={"Accept": "text/event-stream"})
        # SSE streams — connection established is success
        assert resp.status_code == 200
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd neko-server && python -m pytest tests/test_api/test_config_api.py tests/test_api/test_events.py -v`
Expected: FAIL with `ImportError`

- [ ] **Step 3: Implement config router**

```python
# neko/api/config.py
from __future__ import annotations
from fastapi import APIRouter, Depends, Request
from neko.api.dependencies import get_registry
from neko.runtime.registry import ProviderRegistry

router = APIRouter(tags=["config"])


@router.get("/health")
async def health(request: Request):
    return {"status": "ok", "version": "0.1.0"}


@router.get("/config")
async def get_config(request: Request):
    config = request.app.state.config
    return {
        "host": config.host,
        "port": config.port,
        "active_providers": {k.value: v for k, v in config.active_providers.items()},
    }


@router.get("/config/providers")
async def list_providers(registry: ProviderRegistry = Depends(get_registry)):
    return [info.model_dump() for info in registry.list_providers()]


@router.put("/config")
async def update_config(request: Request, registry: ProviderRegistry = Depends(get_registry)):
    from neko.core.enums import PipelineStage
    body = await request.json()
    config = request.app.state.config

    if "active_providers" in body:
        for stage_str, provider_name in body["active_providers"].items():
            stage = PipelineStage(stage_str)
            registry.set_active(stage, provider_name)
            config.active_providers[stage] = provider_name
        config.save()

    return {"status": "updated", "active_providers": {k.value: v for k, v in config.active_providers.items()}}
```

- [ ] **Step 4: Implement events router**

```python
# neko/api/events.py
from __future__ import annotations
import asyncio
import json
from fastapi import APIRouter, Depends
from sse_starlette.sse import EventSourceResponse
from neko.api.dependencies import get_event_bus
from neko.runtime.event_bus import EventBus

router = APIRouter(tags=["events"])


@router.get("/events")
async def global_events(event_bus: EventBus = Depends(get_event_bus)):
    queue = event_bus.subscribe()

    async def stream():
        try:
            while True:
                event = await queue.get()
                yield {"event": event.get("type", "message"), "data": json.dumps(event)}
        except asyncio.CancelledError:
            event_bus.unsubscribe(queue)

    return EventSourceResponse(stream())


@router.get("/events/{page_id}")
async def page_events(page_id: str, event_bus: EventBus = Depends(get_event_bus)):
    queue = event_bus.subscribe(channel=page_id)

    async def stream():
        try:
            while True:
                event = await queue.get()
                yield {"event": event.get("type", "message"), "data": json.dumps(event)}
        except asyncio.CancelledError:
            event_bus.unsubscribe(queue, channel=page_id)

    return EventSourceResponse(stream())
```

- [ ] **Step 5: Register routers in main.py**

Add to `create_app()` in `neko/main.py`:

```python
    from neko.api.config import router as config_router
    from neko.api.events import router as events_router
    app.include_router(config_router)
    app.include_router(events_router)
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd neko-server && python -m pytest tests/test_api/test_config_api.py tests/test_api/test_events.py -v`
Expected: all PASS

- [ ] **Step 7: Commit**

```bash
git add neko-server/neko/api/config.py neko-server/neko/api/events.py neko-server/neko/main.py neko-server/tests/test_api/
git commit -m "feat(server): add config, health, and SSE events routers"
```

---

## Task 18: Auth Middleware + CORS + Server Entry Point

**Files:**
- Modify: `neko-server/neko/main.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_api/test_auth.py (create this file)
import pytest
from httpx import AsyncClient, ASGITransport


class TestAuthMiddleware:
    async def test_no_auth_when_token_not_set(self):
        from neko.main import create_app
        app = create_app(config_path=None, env_file=None)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/health")
            assert resp.status_code == 200

    async def test_auth_required_when_token_set(self, monkeypatch):
        monkeypatch.setenv("NEKO_AUTH_TOKEN", "test-secret")
        from neko.main import create_app
        app = create_app(config_path=None, env_file=None)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/health")
            assert resp.status_code == 401

    async def test_auth_succeeds_with_token(self, monkeypatch):
        monkeypatch.setenv("NEKO_AUTH_TOKEN", "test-secret")
        from neko.main import create_app
        app = create_app(config_path=None, env_file=None)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/health", headers={"Authorization": "Bearer test-secret"})
            assert resp.status_code == 200
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && python -m pytest tests/test_api/test_auth.py -v`
Expected: FAIL (no auth middleware yet)

- [ ] **Step 3: Add auth middleware and CORS to main.py**

Update `create_app()` in `neko/main.py` to add middleware before router registration:

```python
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse


class AuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, token: str | None):
        super().__init__(app)
        self.token = token

    async def dispatch(self, request: Request, call_next):
        if self.token is None:
            return await call_next(request)
        auth = request.headers.get("Authorization", "")
        if auth == f"Bearer {self.token}":
            return await call_next(request)
        return JSONResponse(status_code=401, content={"detail": "Unauthorized"})
```

In `create_app`, after creating `config` inside the lifespan, store the token. After `app = FastAPI(...)`, add:

```python
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
```

And after lifespan assigns `app.state.config`, add the auth middleware. Since auth needs the config which is set inside lifespan, use a different approach — read the env var directly for the middleware:

```python
    import os
    auth_token = os.environ.get("NEKO_AUTH_TOKEN")
    app.add_middleware(AuthMiddleware, token=auth_token)
```

Place this before router registration.

- [ ] **Step 4: Add uvicorn entry point at bottom of main.py**

```python
if __name__ == "__main__":
    import uvicorn
    app = create_app()
    uvicorn.run(app, host="0.0.0.0", port=8080)
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd neko-server && python -m pytest tests/test_api/test_auth.py -v`
Expected: all PASS

- [ ] **Step 6: Run full test suite**

Run: `cd neko-server && python -m pytest -v`
Expected: all tests PASS

- [ ] **Step 7: Commit**

```bash
git add neko-server/neko/main.py neko-server/tests/test_api/test_auth.py
git commit -m "feat(server): add auth middleware, CORS, and server entry point"
```

---

## Task 19: Smoke Test — Full Pipeline with Mocks

End-to-end test verifying the complete flow works through the API layer with mock providers.

**Files:**
- Create: `neko-server/tests/test_integration.py`

- [ ] **Step 1: Write the integration test**

```python
# tests/test_integration.py
import pytest
from contextlib import asynccontextmanager
from httpx import AsyncClient, ASGITransport
from neko.main import create_app
from neko.runtime.event_bus import EventBus
from neko.runtime.registry import ProviderRegistry
from neko.pipeline.session import SessionManager
from neko.pipeline.scheduler import PipelineScheduler
from neko.core.enums import PipelineStage


@pytest.fixture
async def full_client(mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer):
    app = create_app(config_path=None, env_file=None)

    @asynccontextmanager
    async def test_lifespan(app):
        event_bus = EventBus()
        registry = ProviderRegistry(event_bus)
        sessions = SessionManager()

        registry.register(mock_detector)
        registry.register(mock_ocr)
        registry.register(mock_translator)
        registry.register(mock_inpainter)
        registry.register(mock_renderer)
        for stage, name in [
            (PipelineStage.DETECT, "mock-detector"),
            (PipelineStage.OCR, "mock-ocr"),
            (PipelineStage.TRANSLATE, "mock-translator"),
            (PipelineStage.INPAINT, "mock-inpainter"),
            (PipelineStage.RENDER, "mock-renderer"),
        ]:
            registry.set_active(stage, name)

        scheduler = PipelineScheduler(registry, sessions)

        app.state.event_bus = event_bus
        app.state.registry = registry
        app.state.sessions = sessions
        app.state.scheduler = scheduler
        app.state.config = type("C", (), {"active_providers": {s: n for s, n in [
            (PipelineStage.DETECT, "mock-detector"),
            (PipelineStage.OCR, "mock-ocr"),
            (PipelineStage.TRANSLATE, "mock-translator"),
            (PipelineStage.INPAINT, "mock-inpainter"),
            (PipelineStage.RENDER, "mock-renderer"),
        ]}, "host": "0.0.0.0", "port": 8080})()

        yield

    app.router.lifespan_context = test_lifespan
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


class TestFullPipelineFlow:
    async def test_upload_detect_ocr_translate_inpaint_render(self, full_client, sample_image_bytes):
        # Upload
        resp = await full_client.post("/pages", files={"file": ("test.png", sample_image_bytes, "image/png")})
        assert resp.status_code == 201
        page_id = resp.json()["page_id"]

        # Detect
        resp = await full_client.post(f"/pages/{page_id}/detect")
        assert resp.status_code == 200
        regions = resp.json()["regions"]
        assert len(regions) == 1

        # OCR
        resp = await full_client.post(f"/pages/{page_id}/ocr")
        assert resp.status_code == 200
        texts = resp.json()["texts"]
        assert len(texts) == 1
        assert texts[0]["text"] == "こんにちは"

        # Translate
        resp = await full_client.post(f"/pages/{page_id}/translate")
        assert resp.status_code == 200
        translations = resp.json()["translations"]
        assert translations[0]["translated_text"] == "Hello"

        # Inpaint
        resp = await full_client.post(f"/pages/{page_id}/inpaint")
        assert resp.status_code == 200
        assert "artifact_url" in resp.json()

        # Render
        resp = await full_client.post(f"/pages/{page_id}/render")
        assert resp.status_code == 200
        assert "artifact_url" in resp.json()

        # Verify page state
        resp = await full_client.get(f"/pages/{page_id}")
        assert resp.status_code == 200
        stages = resp.json()["completed_stages"]
        assert len(stages) == 5

    async def test_run_all(self, full_client, sample_image_bytes):
        resp = await full_client.post("/pages", files={"file": ("test.png", sample_image_bytes, "image/png")})
        page_id = resp.json()["page_id"]

        resp = await full_client.post(f"/pages/{page_id}/run-all")
        assert resp.status_code == 200
        assert len(resp.json()["completed_stages"]) == 5

    async def test_dependency_enforcement(self, full_client, sample_image_bytes):
        resp = await full_client.post("/pages", files={"file": ("test.png", sample_image_bytes, "image/png")})
        page_id = resp.json()["page_id"]

        # Skip detect, try OCR → 409
        resp = await full_client.post(f"/pages/{page_id}/ocr")
        assert resp.status_code == 409

    async def test_page_lifecycle(self, full_client, sample_image_bytes):
        # Upload
        resp = await full_client.post("/pages", files={"file": ("test.png", sample_image_bytes, "image/png")})
        page_id = resp.json()["page_id"]

        # List
        resp = await full_client.get("/pages")
        assert len(resp.json()) == 1

        # Delete
        resp = await full_client.delete(f"/pages/{page_id}")
        assert resp.status_code == 204

        # Verify deleted
        resp = await full_client.get("/pages")
        assert len(resp.json()) == 0
```

- [ ] **Step 2: Run the integration test**

Run: `cd neko-server && python -m pytest tests/test_integration.py -v`
Expected: all PASS

- [ ] **Step 3: Run the full test suite one final time**

Run: `cd neko-server && python -m pytest -v --tb=short`
Expected: all tests PASS across all test files

- [ ] **Step 4: Commit**

```bash
git add neko-server/tests/test_integration.py
git commit -m "test(server): add end-to-end integration tests"
```

---

## Summary

19 tasks total. Dependency order:

```
Task 1 (scaffold)
  └→ Task 2 (enums) → Task 3 (models)
       └→ Task 4 (ABCs)
            └→ Task 5 (config) → Task 6 (event bus) → Task 7 (model manager)
                 └→ Task 8 (registry)
                      └→ Task 9 (session) → Task 10 (scheduler)
                           └→ Task 11 (stubs)
                           └→ Tasks 12-14 (working providers, parallel)
                                └→ Task 15 (pages API) → Task 16 (pipeline API)
                                     └→ Task 17 (config/events API)
                                          └→ Task 18 (auth/CORS)
                                               └→ Task 19 (integration test)
```

Each task follows TDD: write failing test → implement → verify pass → commit.
