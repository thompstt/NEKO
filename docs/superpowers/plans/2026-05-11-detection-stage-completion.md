# Detection Stage Completion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete the DETECT pipeline stage by adding text segmentation masking (comic-text-detector UNet) and font detection (YuzuMarker.FontDetection) alongside the existing RT-DETR text/bubble detector.

**Architecture:** Scheduler-level orchestration. The scheduler runs RT-DETR first, then fans out segmenter and font detector in parallel via `asyncio.gather`. Each new model is a separate provider with its own resource semaphore. The registry gains a `role` attribute and `get_auxiliaries()` method to support multiple providers per pipeline stage.

**Tech Stack:** Python 3.12, FastAPI, ONNX Runtime, NumPy, PIL, Pydantic, pytest, asyncio

**Spec:** `docs/superpowers/specs/2026-05-11-detection-stage-completion-design.md`

---

## File Structure

| File | Responsibility |
|---|---|
| `neko/core/models.py` | Add `FontHints` Pydantic model, add `font_hints` field to `TextRegion` |
| `neko/providers/base.py` | Add `role` to `BaseProvider`, add `SegmenterProvider` and `FontDetectorProvider` ABCs |
| `neko/providers/detection/ctd_segmenter.py` | NEW — comic-text-detector segmentation provider |
| `neko/providers/detection/font_detector.py` | NEW — YuzuMarker font detection provider |
| `neko/runtime/registry.py` | Add `get_auxiliaries()` method |
| `neko/pipeline/scheduler.py` | Extend DETECT dispatch with auxiliary fan-out |
| `neko/pipeline/session.py` | Handle `FontHints` in detection serialization/deserialization |
| `neko/main.py` | Register new providers and model registry entries |
| `tests/conftest.py` | Add `MockSegmenter` and `MockFontDetector` fixtures |
| `tests/test_core/test_models.py` | Tests for `FontHints` and extended `TextRegion` |
| `tests/test_providers/test_ctd_segmenter.py` | NEW — segmenter unit tests |
| `tests/test_providers/test_font_detector.py` | NEW — font detector unit tests |
| `tests/test_runtime/test_registry.py` | Tests for `get_auxiliaries()` |
| `tests/test_pipeline/test_scheduler.py` | Tests for auxiliary dispatch |
| `tests/test_pipeline/test_session.py` | Tests for FontHints serialization round-trip |

---

### Task 1: Add FontHints model and extend TextRegion

**Files:**
- Modify: `neko-server/neko/core/models.py`
- Test: `neko-server/tests/test_core/test_models.py`

- [ ] **Step 1: Write failing tests for FontHints**

Add to `neko-server/tests/test_core/test_models.py`:

```python
from neko.core.models import FontHints


class TestFontHints:
    def test_create(self):
        fh = FontHints(
            text_color=(0, 0, 0),
            stroke_color=(255, 255, 255),
            stroke_width=2.0,
            font_size=24.0,
            line_spacing=1.2,
            direction="vertical",
            angle=0.0,
        )
        assert fh.text_color == (0, 0, 0)
        assert fh.direction == "vertical"
        assert fh.font_size == 24.0

    def test_json_round_trip(self):
        fh = FontHints(
            text_color=(128, 64, 32),
            stroke_color=(0, 0, 0),
            stroke_width=0.0,
            font_size=16.0,
            line_spacing=1.0,
            direction="horizontal",
            angle=-5.0,
        )
        data = fh.model_dump()
        fh2 = FontHints.model_validate(data)
        assert fh == fh2

    def test_no_stroke(self):
        fh = FontHints(
            text_color=(0, 0, 0),
            stroke_color=(0, 0, 0),
            stroke_width=0.0,
            font_size=12.0,
            line_spacing=1.0,
            direction="horizontal",
            angle=0.0,
        )
        assert fh.stroke_width == 0.0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_core/test_models.py::TestFontHints -v`
Expected: FAIL with `ImportError: cannot import name 'FontHints'`

- [ ] **Step 3: Implement FontHints model**

In `neko-server/neko/core/models.py`, add after the existing imports and before `TextRegion`:

```python
class FontHints(BaseModel):
    model_config = ConfigDict(frozen=True)

    text_color: tuple[int, int, int]
    stroke_color: tuple[int, int, int]
    stroke_width: float
    font_size: float
    line_spacing: float
    direction: str
    angle: float
```

- [ ] **Step 4: Run FontHints tests to verify they pass**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_core/test_models.py::TestFontHints -v`
Expected: 3 passed

- [ ] **Step 5: Write failing test for TextRegion with font_hints**

Add to `neko-server/tests/test_core/test_models.py` in `TestTextRegion`:

```python
    def test_with_font_hints(self):
        fh = FontHints(
            text_color=(0, 0, 0),
            stroke_color=(255, 255, 255),
            stroke_width=1.0,
            font_size=20.0,
            line_spacing=1.1,
            direction="vertical",
            angle=0.0,
        )
        r = TextRegion(
            bounding_box=(10.0, 20.0, 100.0, 50.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.95,
            font_hints=fh,
        )
        assert r.font_hints is not None
        assert r.font_hints.font_size == 20.0

    def test_font_hints_default_none(self):
        r = TextRegion(
            bounding_box=(10.0, 20.0, 100.0, 50.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.95,
        )
        assert r.font_hints is None

    def test_json_round_trip_with_font_hints(self):
        fh = FontHints(
            text_color=(128, 64, 32),
            stroke_color=(0, 0, 0),
            stroke_width=0.0,
            font_size=16.0,
            line_spacing=1.0,
            direction="horizontal",
            angle=-5.0,
        )
        r = TextRegion(
            bounding_box=(1.0, 2.0, 3.0, 4.0),
            region_type=RegionType.CAPTION,
            block_type=BlockType.TEXT,
            confidence=0.7,
            font_hints=fh,
        )
        data = r.model_dump()
        r2 = TextRegion.model_validate(data)
        assert r2.font_hints is not None
        assert r2.font_hints.text_color == (128, 64, 32)
```

- [ ] **Step 6: Run test to verify it fails**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_core/test_models.py::TestTextRegion::test_with_font_hints -v`
Expected: FAIL with `unexpected keyword argument 'font_hints'`

- [ ] **Step 7: Add font_hints field to TextRegion**

In `neko-server/neko/core/models.py`, add the field to `TextRegion`:

```python
class TextRegion(BaseModel):
    model_config = ConfigDict(frozen=True)

    bounding_box: tuple[float, float, float, float]
    contour_points: list[tuple[float, float]] = []
    region_type: RegionType
    block_type: BlockType
    confidence: float
    font_hints: FontHints | None = None
```

- [ ] **Step 8: Run all model tests to verify they pass**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_core/test_models.py -v`
Expected: All pass (existing tests unaffected because `font_hints` defaults to `None`)

- [ ] **Step 9: Commit**

```bash
cd /Users/thompson/Desktop/game/neko-server
git add neko/core/models.py tests/test_core/test_models.py
git commit -m "feat(models): add FontHints model and font_hints field to TextRegion"
```

---

### Task 2: Add provider roles and new base classes

**Files:**
- Modify: `neko-server/neko/providers/base.py`
- Test: `neko-server/tests/test_providers/test_base.py`

- [ ] **Step 1: Write failing tests for role attribute and new base classes**

Add to `neko-server/tests/test_providers/test_base.py`:

```python
import numpy as np
import pytest
from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion, FontHints
from neko.providers.base import BaseProvider, SegmenterProvider, FontDetectorProvider


class TestProviderRole:
    def test_default_role_is_primary(self):
        """Concrete providers that don't set role get 'primary'."""
        from neko.providers.base import DetectorProvider
        from neko.core.models import DetectionResult

        class DummyDetector(DetectorProvider):
            name = "dummy"
            stage = PipelineStage.DETECT
            resource_type = ResourceType.CPU
            async def load(self, progress_callback=None): pass
            async def unload(self): pass
            @property
            def is_loaded(self): return False
            async def detect(self, image): return DetectionResult(regions=[])

        d = DummyDetector()
        assert d.role == "primary"


class TestSegmenterProvider:
    def test_abstract_method(self):
        with pytest.raises(TypeError):
            SegmenterProvider()

    def test_concrete_segmenter(self):
        class DummySegmenter(SegmenterProvider):
            name = "dummy-seg"
            stage = PipelineStage.DETECT
            resource_type = ResourceType.GPU
            role = "segmenter"
            async def load(self, progress_callback=None): pass
            async def unload(self): pass
            @property
            def is_loaded(self): return False
            async def segment(self, image):
                return np.zeros((10, 10), dtype=np.uint8)

        seg = DummySegmenter()
        assert seg.role == "segmenter"
        assert seg.stage == PipelineStage.DETECT


class TestFontDetectorProvider:
    def test_abstract_method(self):
        with pytest.raises(TypeError):
            FontDetectorProvider()

    def test_concrete_font_detector(self):
        class DummyFont(FontDetectorProvider):
            name = "dummy-font"
            stage = PipelineStage.DETECT
            resource_type = ResourceType.CPU
            role = "font_detector"
            async def load(self, progress_callback=None): pass
            async def unload(self): pass
            @property
            def is_loaded(self): return False
            async def detect_fonts(self, image, regions):
                return []

        fd = DummyFont()
        assert fd.role == "font_detector"
        assert fd.stage == PipelineStage.DETECT
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_providers/test_base.py::TestProviderRole -v`
Expected: FAIL with `AttributeError: ... has no attribute 'role'`

- [ ] **Step 3: Add role to BaseProvider and new ABCs**

Replace the contents of `neko-server/neko/providers/base.py`:

```python
from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Any, Callable

import numpy as np

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion, DetectionResult, RecognizedText, TranslatedText, FontHints


ProgressCallback = Callable[[float, str], None]


class BaseProvider(ABC):
    name: str
    stage: PipelineStage
    resource_type: ResourceType
    role: str = "primary"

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


class SegmenterProvider(BaseProvider):
    @abstractmethod
    async def segment(self, image: bytes) -> np.ndarray: ...


class FontDetectorProvider(BaseProvider):
    @abstractmethod
    async def detect_fonts(self, image: bytes, regions: list[TextRegion]) -> list[FontHints]: ...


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

- [ ] **Step 4: Run all base provider tests**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_providers/test_base.py -v`
Expected: All pass

- [ ] **Step 5: Run full test suite to verify no regressions**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/ -v --timeout=30`
Expected: All existing tests still pass

- [ ] **Step 6: Commit**

```bash
cd /Users/thompson/Desktop/game/neko-server
git add neko/providers/base.py tests/test_providers/test_base.py
git commit -m "feat(providers): add role attribute, SegmenterProvider and FontDetectorProvider ABCs"
```

---

### Task 3: Add get_auxiliaries to ProviderRegistry

**Files:**
- Modify: `neko-server/neko/runtime/registry.py`
- Test: `neko-server/tests/test_runtime/test_registry.py`
- Modify: `neko-server/tests/conftest.py`

- [ ] **Step 1: Add MockSegmenter and MockFontDetector to conftest**

Add to `neko-server/tests/conftest.py`:

```python
from neko.providers.base import SegmenterProvider, FontDetectorProvider
from neko.core.models import FontHints
import numpy as np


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
    async def segment(self, image: bytes) -> np.ndarray:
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
    async def detect_fonts(self, image: bytes, regions: list[TextRegion]) -> list[FontHints]:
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
def mock_segmenter():
    return MockSegmenter()

@pytest.fixture
def mock_font_detector():
    return MockFontDetector()
```

- [ ] **Step 2: Write failing tests for get_auxiliaries**

Add to `neko-server/tests/test_runtime/test_registry.py`:

```python
# ---------------------------------------------------------------------------
# get_auxiliaries
# ---------------------------------------------------------------------------

def test_get_auxiliaries_empty_when_no_auxiliaries(registry, mock_detector):
    registry.register(mock_detector)
    assert registry.get_auxiliaries(PipelineStage.DETECT) == []


def test_get_auxiliaries_returns_segmenter(registry, mock_detector, mock_segmenter):
    registry.register(mock_detector)
    registry.register(mock_segmenter)
    auxs = registry.get_auxiliaries(PipelineStage.DETECT)
    assert len(auxs) == 1
    assert auxs[0].role == "segmenter"


def test_get_auxiliaries_returns_both(registry, mock_detector, mock_segmenter, mock_font_detector):
    registry.register(mock_detector)
    registry.register(mock_segmenter)
    registry.register(mock_font_detector)
    auxs = registry.get_auxiliaries(PipelineStage.DETECT)
    roles = {a.role for a in auxs}
    assert roles == {"segmenter", "font_detector"}


def test_get_auxiliaries_excludes_primary(registry, mock_detector, mock_segmenter):
    registry.register(mock_detector)
    registry.register(mock_segmenter)
    auxs = registry.get_auxiliaries(PipelineStage.DETECT)
    for a in auxs:
        assert a.role != "primary"


def test_get_auxiliaries_wrong_stage_empty(registry, mock_segmenter):
    registry.register(mock_segmenter)
    assert registry.get_auxiliaries(PipelineStage.OCR) == []
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_runtime/test_registry.py::test_get_auxiliaries_empty_when_no_auxiliaries -v`
Expected: FAIL with `AttributeError: 'ProviderRegistry' object has no attribute 'get_auxiliaries'`

- [ ] **Step 4: Implement get_auxiliaries**

In `neko-server/neko/runtime/registry.py`, add this method to `ProviderRegistry` in the Retrieval section, after `get()`:

```python
    def get_auxiliaries(self, stage: PipelineStage) -> list[BaseProvider]:
        """Return all non-primary providers registered for *stage*."""
        providers = self._providers.get(stage, {})
        return [p for p in providers.values() if getattr(p, "role", "primary") != "primary"]
```

- [ ] **Step 5: Run registry tests**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_runtime/test_registry.py -v`
Expected: All pass

- [ ] **Step 6: Commit**

```bash
cd /Users/thompson/Desktop/game/neko-server
git add neko/runtime/registry.py tests/test_runtime/test_registry.py tests/conftest.py
git commit -m "feat(registry): add get_auxiliaries for auxiliary providers per stage"
```

---

### Task 4: CTD Segmenter provider

**Files:**
- Create: `neko-server/neko/providers/detection/ctd_segmenter.py`
- Create: `neko-server/tests/test_providers/test_ctd_segmenter.py`

- [ ] **Step 1: Write tests for CTDSegmenter**

Create `neko-server/tests/test_providers/test_ctd_segmenter.py`:

```python
"""Tests for the CTD segmentation provider."""
from __future__ import annotations

import numpy as np
import pytest

from neko.core.enums import PipelineStage, ResourceType
from neko.providers.detection.ctd_segmenter import (
    CTDSegmenter,
    INPUT_SIZE,
    BINARY_THRESHOLD,
    DILATION_RADIUS,
)


class TestCTDSegmenterMetadata:
    def test_name(self):
        assert CTDSegmenter.name == "ctd-segmenter"

    def test_stage(self):
        assert CTDSegmenter.stage == PipelineStage.DETECT

    def test_resource_type(self):
        assert CTDSegmenter.resource_type == ResourceType.GPU

    def test_role(self):
        assert CTDSegmenter.role == "segmenter"

    def test_not_loaded_initially(self):
        seg = CTDSegmenter(model_manager=None)
        assert not seg.is_loaded


class TestCTDSegmenterPreprocess:
    def test_output_shape(self):
        from PIL import Image
        seg = CTDSegmenter(model_manager=None)
        img = Image.new("RGB", (200, 100), color=(128, 128, 128))
        tensor, resized_h, resized_w = seg._preprocess(img)
        assert tensor.shape == (1, 3, INPUT_SIZE, INPUT_SIZE)
        assert tensor.dtype == np.float32

    def test_value_range(self):
        from PIL import Image
        seg = CTDSegmenter(model_manager=None)
        img = Image.new("RGB", (200, 100), color=(255, 255, 255))
        tensor, _, _ = seg._preprocess(img)
        assert tensor.min() >= 0.0
        assert tensor.max() <= 1.0

    def test_aspect_ratio_landscape(self):
        from PIL import Image
        seg = CTDSegmenter(model_manager=None)
        img = Image.new("RGB", (640, 320), color=(0, 0, 0))
        tensor, resized_h, resized_w = seg._preprocess(img)
        assert resized_w == INPUT_SIZE
        assert resized_h == 320  # 640/640 * 320 = 320

    def test_aspect_ratio_portrait(self):
        from PIL import Image
        seg = CTDSegmenter(model_manager=None)
        img = Image.new("RGB", (320, 640), color=(0, 0, 0))
        tensor, resized_h, resized_w = seg._preprocess(img)
        assert resized_h == INPUT_SIZE
        assert resized_w == 320


class TestCTDSegmenterPostprocess:
    def test_binary_output(self):
        seg = CTDSegmenter(model_manager=None)
        raw = np.ones((1, 1, INPUT_SIZE, INPUT_SIZE), dtype=np.float32) * 0.5
        mask = seg._postprocess(raw, resized_h=INPUT_SIZE, resized_w=INPUT_SIZE, orig_h=100, orig_w=200)
        assert mask.dtype == np.uint8
        assert set(np.unique(mask)).issubset({0, 255})

    def test_output_matches_original_dims(self):
        seg = CTDSegmenter(model_manager=None)
        raw = np.ones((1, 1, INPUT_SIZE, INPUT_SIZE), dtype=np.float32) * 0.5
        mask = seg._postprocess(raw, resized_h=INPUT_SIZE, resized_w=INPUT_SIZE, orig_h=100, orig_w=200)
        assert mask.shape == (100, 200)

    def test_below_threshold_is_zero(self):
        seg = CTDSegmenter(model_manager=None)
        raw = np.ones((1, 1, INPUT_SIZE, INPUT_SIZE), dtype=np.float32) * 0.1
        mask = seg._postprocess(raw, resized_h=INPUT_SIZE, resized_w=INPUT_SIZE, orig_h=100, orig_w=100)
        assert np.all(mask == 0)

    def test_above_threshold_is_255(self):
        seg = CTDSegmenter(model_manager=None)
        raw = np.ones((1, 1, INPUT_SIZE, INPUT_SIZE), dtype=np.float32) * 0.9
        mask = seg._postprocess(raw, resized_h=INPUT_SIZE, resized_w=INPUT_SIZE, orig_h=100, orig_w=100)
        assert np.all(mask == 255)

    def test_crops_padding(self):
        seg = CTDSegmenter(model_manager=None)
        raw = np.zeros((1, 1, INPUT_SIZE, INPUT_SIZE), dtype=np.float32)
        raw[0, 0, :320, :INPUT_SIZE] = 0.9
        mask = seg._postprocess(raw, resized_h=320, resized_w=INPUT_SIZE, orig_h=320, orig_w=640)
        assert mask.shape == (320, 640)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_providers/test_ctd_segmenter.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'neko.providers.detection.ctd_segmenter'`

- [ ] **Step 3: Implement CTDSegmenter**

Create `neko-server/neko/providers/detection/ctd_segmenter.py`:

```python
"""Comic Text Detector segmentation provider (UNet mask)."""
from __future__ import annotations

import io
import logging

import numpy as np
from PIL import Image

from neko.core.enums import PipelineStage, ResourceType
from neko.providers.base import SegmenterProvider
from neko.runtime.model_manager import ModelManager

log = logging.getLogger(__name__)

INPUT_SIZE = 640
BINARY_THRESHOLD = 60  # out of 255; ~0.235 probability
DILATION_RADIUS = 3


class CTDSegmenter(SegmenterProvider):
    name = "ctd-segmenter"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.GPU
    role = "segmenter"

    HF_REPO = "mayocream/comic-text-detector-onnx"
    HF_FILE = "comic-text-detector.onnx"

    def __init__(self, model_manager: ModelManager | None):
        self._model_manager = model_manager
        self._session = None

    async def load(self, progress_callback=None) -> None:
        import onnxruntime as ort

        model_path = await self._model_manager.ensure_model(
            self.HF_REPO, self.HF_FILE, progress=progress_callback,
        )
        self._session = ort.InferenceSession(
            str(model_path), providers=["CPUExecutionProvider"],
        )

    async def unload(self) -> None:
        self._session = None

    @property
    def is_loaded(self) -> bool:
        return self._session is not None

    async def segment(self, image: bytes) -> np.ndarray:
        pil_img = Image.open(io.BytesIO(image)).convert("RGB")
        orig_w, orig_h = pil_img.size

        input_tensor, resized_h, resized_w = self._preprocess(pil_img)

        input_name = self._session.get_inputs()[0].name
        raw_output = self._session.run(None, {input_name: input_tensor})

        return self._postprocess(raw_output[0], resized_h, resized_w, orig_h, orig_w)

    def _preprocess(self, pil_img: Image.Image) -> tuple[np.ndarray, int, int]:
        orig_w, orig_h = pil_img.size

        if orig_w >= orig_h:
            resized_w = INPUT_SIZE
            resized_h = int(INPUT_SIZE * orig_h / orig_w)
        else:
            resized_h = INPUT_SIZE
            resized_w = int(INPUT_SIZE * orig_w / orig_h)

        resized = pil_img.resize((resized_w, resized_h), Image.BILINEAR)
        arr = np.array(resized, dtype=np.float32) / 255.0
        arr = arr.transpose(2, 0, 1)  # HWC -> CHW

        padded = np.zeros((3, INPUT_SIZE, INPUT_SIZE), dtype=np.float32)
        padded[:, :resized_h, :resized_w] = arr

        return np.expand_dims(padded, axis=0), resized_h, resized_w

    def _postprocess(
        self,
        raw: np.ndarray,
        resized_h: int,
        resized_w: int,
        orig_h: int,
        orig_w: int,
    ) -> np.ndarray:
        mask = raw[0, 0]  # (INPUT_SIZE, INPUT_SIZE)

        # Crop padding
        mask = mask[:resized_h, :resized_w]

        # Resize to original dimensions
        mask_img = Image.fromarray((np.clip(mask, 0, 1) * 255).astype(np.uint8), mode="L")
        mask_img = mask_img.resize((orig_w, orig_h), Image.NEAREST)
        result = np.array(mask_img)

        # Binary threshold
        result = np.where(result > BINARY_THRESHOLD, np.uint8(255), np.uint8(0))

        # Morphological dilation
        if DILATION_RADIUS > 0:
            result = self._dilate(result, DILATION_RADIUS)

        return result

    @staticmethod
    def _dilate(mask: np.ndarray, radius: int) -> np.ndarray:
        h, w = mask.shape
        output = mask.copy()
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                if abs(dy) + abs(dx) > radius:
                    continue
                shifted = np.zeros_like(mask)
                src_y0 = max(0, -dy)
                src_y1 = min(h, h - dy)
                dst_y0 = max(0, dy)
                dst_y1 = min(h, h + dy)
                src_x0 = max(0, -dx)
                src_x1 = min(w, w - dx)
                dst_x0 = max(0, dx)
                dst_x1 = min(w, w + dx)
                shifted[dst_y0:dst_y1, dst_x0:dst_x1] = mask[src_y0:src_y1, src_x0:src_x1]
                output = np.maximum(output, shifted)
        return output
```

- [ ] **Step 4: Run segmenter tests**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_providers/test_ctd_segmenter.py -v`
Expected: All pass

- [ ] **Step 5: Commit**

```bash
cd /Users/thompson/Desktop/game/neko-server
git add neko/providers/detection/ctd_segmenter.py tests/test_providers/test_ctd_segmenter.py
git commit -m "feat(detection): add CTD segmenter provider for text mask generation"
```

---

### Task 5: Font Detector provider

**Files:**
- Create: `neko-server/neko/providers/detection/font_detector.py`
- Create: `neko-server/tests/test_providers/test_font_detector.py`

- [ ] **Step 1: Write tests for FontDetector**

Create `neko-server/tests/test_providers/test_font_detector.py`:

```python
"""Tests for the YuzuMarker font detection provider."""
from __future__ import annotations

import numpy as np
import pytest

from neko.core.enums import PipelineStage, ResourceType, RegionType, BlockType
from neko.core.models import TextRegion, FontHints
from neko.providers.detection.font_detector import (
    FontDetector,
    FONT_INPUT_SIZE,
    OUTPUT_DIM,
    _sigmoid,
    _decode_regression,
    _clamp_color,
)


class TestFontDetectorMetadata:
    def test_name(self):
        assert FontDetector.name == "yuzumarker-font"

    def test_stage(self):
        assert FontDetector.stage == PipelineStage.DETECT

    def test_resource_type(self):
        assert FontDetector.resource_type == ResourceType.CPU

    def test_role(self):
        assert FontDetector.role == "font_detector"

    def test_not_loaded_initially(self):
        fd = FontDetector(model_manager=None)
        assert not fd.is_loaded


class TestSigmoid:
    def test_zero(self):
        assert _sigmoid(0.0) == pytest.approx(0.5)

    def test_large_positive(self):
        assert _sigmoid(100.0) == pytest.approx(1.0, abs=1e-6)

    def test_large_negative(self):
        assert _sigmoid(-100.0) == pytest.approx(0.0, abs=1e-6)


class TestClampColor:
    def test_near_black_snaps(self):
        assert _clamp_color((10, 5, 8)) == (0, 0, 0)

    def test_near_white_snaps(self):
        assert _clamp_color((250, 248, 252)) == (255, 255, 255)

    def test_midrange_unchanged(self):
        assert _clamp_color((128, 64, 200)) == (128, 64, 200)

    def test_edge_black_threshold(self):
        # All <= 60 for gray check
        assert _clamp_color((60, 60, 60)) == (0, 0, 0)

    def test_edge_white_threshold(self):
        # All >= 195 for gray check
        assert _clamp_color((195, 195, 195)) == (255, 255, 255)


class TestDecodeRegression:
    def test_basic_decode(self):
        # 10 raw values, all zero -> sigmoid = 0.5
        raw = np.zeros(10, dtype=np.float32)
        crop_w = 100.0
        hints = _decode_regression(raw, crop_w)
        assert isinstance(hints, FontHints)
        # text_color: sigmoid(0)*255 = 127.5 -> 127 or 128
        assert 127 <= hints.text_color[0] <= 128
        # font_size: sigmoid(0)*100 = 50
        assert hints.font_size == pytest.approx(50.0, abs=1)
        # angle: (0.5 - 0.5) * 180 = 0
        assert hints.angle == pytest.approx(0.0, abs=0.1)

    def test_direction_horizontal(self):
        raw = np.zeros(10, dtype=np.float32)
        hints = _decode_regression(raw, 100.0, direction_logits=np.array([1.0, -1.0]))
        assert hints.direction == "horizontal"

    def test_direction_vertical(self):
        raw = np.zeros(10, dtype=np.float32)
        hints = _decode_regression(raw, 100.0, direction_logits=np.array([-1.0, 1.0]))
        assert hints.direction == "vertical"

    def test_similar_colors_disable_stroke(self):
        # Craft raw values so text_color ≈ stroke_color, stroke_width > 0
        raw = np.zeros(10, dtype=np.float32)
        # Set text and stroke color to same value (sigmoid(0) = 0.5 for both)
        # Set stroke_width high (sigmoid(5) ≈ 1.0, * crop_w = 100)
        raw[4] = 5.0  # stroke_width
        hints = _decode_regression(raw, 100.0)
        # Text and stroke colors are identical, so stroke should be disabled
        assert hints.stroke_width == 0.0


class TestFontDetectorPreprocess:
    def test_output_shape_single_region(self):
        from PIL import Image
        fd = FontDetector(model_manager=None)
        img = Image.new("RGB", (200, 100), color=(128, 128, 128))
        region = TextRegion(
            bounding_box=(10.0, 10.0, 100.0, 80.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.9,
        )
        batch, crop_widths = fd._preprocess(img, [region])
        assert batch.shape == (1, 3, FONT_INPUT_SIZE, FONT_INPUT_SIZE)
        assert len(crop_widths) == 1
        assert crop_widths[0] == pytest.approx(90.0, abs=1)

    def test_output_shape_multiple_regions(self):
        from PIL import Image
        fd = FontDetector(model_manager=None)
        img = Image.new("RGB", (200, 100), color=(128, 128, 128))
        regions = [
            TextRegion(
                bounding_box=(0.0, 0.0, 50.0, 50.0),
                region_type=RegionType.BUBBLE,
                block_type=BlockType.TEXT,
                confidence=0.9,
            ),
            TextRegion(
                bounding_box=(60.0, 10.0, 180.0, 90.0),
                region_type=RegionType.SFX,
                block_type=BlockType.TEXT,
                confidence=0.8,
            ),
        ]
        batch, crop_widths = fd._preprocess(img, regions)
        assert batch.shape == (2, 3, FONT_INPUT_SIZE, FONT_INPUT_SIZE)
        assert len(crop_widths) == 2

    def test_value_range(self):
        from PIL import Image
        fd = FontDetector(model_manager=None)
        img = Image.new("RGB", (200, 100), color=(255, 255, 255))
        region = TextRegion(
            bounding_box=(0.0, 0.0, 200.0, 100.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.9,
        )
        batch, _ = fd._preprocess(img, [region])
        assert batch.min() >= 0.0
        assert batch.max() <= 1.0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_providers/test_font_detector.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'neko.providers.detection.font_detector'`

- [ ] **Step 3: Implement FontDetector**

Create `neko-server/neko/providers/detection/font_detector.py`:

```python
"""YuzuMarker font detection provider."""
from __future__ import annotations

import io
import logging
import math

import numpy as np
from PIL import Image

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import TextRegion, FontHints
from neko.providers.base import FontDetectorProvider
from neko.runtime.model_manager import ModelManager

log = logging.getLogger(__name__)

FONT_INPUT_SIZE = 512
OUTPUT_DIM = 6162
FONT_CLASSES = 6150
DIRECTION_OFFSET = 6150
REGRESSION_OFFSET = 6152

BLACK_GRAY_THRESH = 60
BLACK_CHROMA_THRESH = 12
WHITE_GRAY_THRESH = 195
WHITE_CHROMA_THRESH = 243
SIMILAR_COLOR_THRESH = 16


def _sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    ex = math.exp(x)
    return ex / (1.0 + ex)


def _clamp_color(color: tuple[int, int, int]) -> tuple[int, int, int]:
    r, g, b = color
    if r <= BLACK_GRAY_THRESH and g <= BLACK_GRAY_THRESH and b <= BLACK_GRAY_THRESH:
        return (0, 0, 0)
    if r >= WHITE_GRAY_THRESH and g >= WHITE_GRAY_THRESH and b >= WHITE_GRAY_THRESH:
        return (255, 255, 255)
    if r <= BLACK_CHROMA_THRESH and g <= BLACK_CHROMA_THRESH and b <= BLACK_CHROMA_THRESH:
        return (0, 0, 0)
    if r >= WHITE_CHROMA_THRESH and g >= WHITE_CHROMA_THRESH and b >= WHITE_CHROMA_THRESH:
        return (255, 255, 255)
    return color


def _decode_regression(
    raw: np.ndarray,
    crop_width: float,
    direction_logits: np.ndarray | None = None,
) -> FontHints:
    vals = [_sigmoid(float(raw[i])) for i in range(10)]

    text_color = _clamp_color((
        int(vals[0] * 255),
        int(vals[1] * 255),
        int(vals[2] * 255),
    ))

    font_size = max(vals[3] * crop_width, 1.0)
    stroke_width = vals[4] * crop_width

    stroke_color = _clamp_color((
        int(vals[5] * 255),
        int(vals[6] * 255),
        int(vals[7] * 255),
    ))

    line_spacing = 1.0 + (vals[8] * crop_width) / font_size if font_size > 0 else 1.0
    angle = (vals[9] - 0.5) * 180.0

    # Disable stroke if colors are too similar
    if stroke_width > 0:
        if all(abs(t - s) <= SIMILAR_COLOR_THRESH for t, s in zip(text_color, stroke_color)):
            stroke_width = 0.0

    direction = "horizontal"
    if direction_logits is not None and len(direction_logits) >= 2:
        if direction_logits[1] > direction_logits[0]:
            direction = "vertical"

    return FontHints(
        text_color=text_color,
        stroke_color=stroke_color,
        stroke_width=float(stroke_width),
        font_size=float(font_size),
        line_spacing=float(line_spacing),
        direction=direction,
        angle=float(angle),
    )


class FontDetector(FontDetectorProvider):
    name = "yuzumarker-font"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.CPU
    role = "font_detector"

    HF_REPO = "ogkalu/yuzumarker-font-detection-onnx"
    HF_FILE = "font-detector.onnx"

    def __init__(self, model_manager: ModelManager | None):
        self._model_manager = model_manager
        self._session = None

    async def load(self, progress_callback=None) -> None:
        import onnxruntime as ort

        model_path = await self._model_manager.ensure_model(
            self.HF_REPO, self.HF_FILE, progress=progress_callback,
        )
        self._session = ort.InferenceSession(
            str(model_path), providers=["CPUExecutionProvider"],
        )

    async def unload(self) -> None:
        self._session = None

    @property
    def is_loaded(self) -> bool:
        return self._session is not None

    async def detect_fonts(self, image: bytes, regions: list[TextRegion]) -> list[FontHints]:
        if not regions:
            return []

        pil_img = Image.open(io.BytesIO(image)).convert("RGB")
        batch, crop_widths = self._preprocess(pil_img, regions)

        input_name = self._session.get_inputs()[0].name
        raw_output = self._session.run(None, {input_name: batch})
        output = raw_output[0]  # (B, 6162)

        results: list[FontHints] = []
        for i in range(len(regions)):
            row = output[i]
            direction_logits = row[DIRECTION_OFFSET:REGRESSION_OFFSET]
            regression_raw = row[REGRESSION_OFFSET:]
            hints = _decode_regression(regression_raw, crop_widths[i], direction_logits)
            results.append(hints)

        return results

    def _preprocess(
        self, pil_img: Image.Image, regions: list[TextRegion],
    ) -> tuple[np.ndarray, list[float]]:
        crops: list[np.ndarray] = []
        crop_widths: list[float] = []

        for region in regions:
            x0, y0, x1, y1 = region.bounding_box
            x0 = max(0, int(x0))
            y0 = max(0, int(y0))
            x1 = max(x0 + 1, int(x1))
            y1 = max(y0 + 1, int(y1))

            crop = pil_img.crop((x0, y0, x1, y1))
            crop_widths.append(float(x1 - x0))

            resized = crop.resize((FONT_INPUT_SIZE, FONT_INPUT_SIZE), Image.BICUBIC)
            arr = np.array(resized, dtype=np.float32) / 255.0
            arr = arr.transpose(2, 0, 1)  # HWC -> CHW
            crops.append(arr)

        batch = np.stack(crops, axis=0)
        return batch, crop_widths
```

- [ ] **Step 4: Run font detector tests**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_providers/test_font_detector.py -v`
Expected: All pass

- [ ] **Step 5: Commit**

```bash
cd /Users/thompson/Desktop/game/neko-server
git add neko/providers/detection/font_detector.py tests/test_providers/test_font_detector.py
git commit -m "feat(detection): add YuzuMarker font detection provider"
```

---

### Task 6: Extend scheduler with auxiliary dispatch

**Files:**
- Modify: `neko-server/neko/pipeline/scheduler.py`
- Test: `neko-server/tests/test_pipeline/test_scheduler.py`

- [ ] **Step 1: Write failing tests for auxiliary dispatch**

Add to `neko-server/tests/test_pipeline/test_scheduler.py`:

```python
import numpy as np
from neko.core.models import FontHints


# ---------------------------------------------------------------------------
# Auxiliary dispatch
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_detect_runs_auxiliaries(
    session_manager, registry, event_bus,
    mock_detector, mock_segmenter, mock_font_detector,
):
    """DETECT dispatch runs segmenter and font detector alongside primary."""
    registry.register(mock_detector)
    registry.set_active(PipelineStage.DETECT, "mock-detector")
    registry.register(mock_segmenter)
    registry.register(mock_font_detector)

    sched = PipelineScheduler(registry, session_manager)
    session = session_manager.create(make_image())
    result = await sched.run_stage(session.id, PipelineStage.DETECT)

    assert isinstance(result, DetectionResult)
    # Segmenter produces a mask
    assert result.mask is not None
    assert isinstance(result.mask, np.ndarray)
    # Font detector annotates regions
    assert len(result.regions) > 0
    assert result.regions[0].font_hints is not None


@pytest.mark.asyncio
async def test_detect_works_without_auxiliaries(
    scheduler, session_manager, registry, mock_detector,
):
    """DETECT works normally when no auxiliaries are registered."""
    registry.register(mock_detector)
    registry.set_active(PipelineStage.DETECT, "mock-detector")

    session = session_manager.create(make_image())
    result = await scheduler.run_stage(session.id, PipelineStage.DETECT)

    assert isinstance(result, DetectionResult)
    assert result.mask is None
    assert result.regions[0].font_hints is None


@pytest.mark.asyncio
async def test_detect_auxiliary_failure_is_nonfatal(
    session_manager, registry, event_bus,
    mock_detector, mock_segmenter,
):
    """If an auxiliary raises, detection still succeeds."""
    async def failing_segment(image):
        raise RuntimeError("segmenter exploded")

    mock_segmenter.segment = failing_segment

    registry.register(mock_detector)
    registry.set_active(PipelineStage.DETECT, "mock-detector")
    registry.register(mock_segmenter)

    sched = PipelineScheduler(registry, session_manager)
    session = session_manager.create(make_image())
    result = await sched.run_stage(session.id, PipelineStage.DETECT)

    assert isinstance(result, DetectionResult)
    assert result.mask is None  # segmenter failed, mask stays None
    assert len(result.regions) > 0


@pytest.mark.asyncio
async def test_detect_segmenter_only(
    session_manager, registry, event_bus,
    mock_detector, mock_segmenter,
):
    """Segmenter runs without font detector."""
    registry.register(mock_detector)
    registry.set_active(PipelineStage.DETECT, "mock-detector")
    registry.register(mock_segmenter)

    sched = PipelineScheduler(registry, session_manager)
    session = session_manager.create(make_image())
    result = await sched.run_stage(session.id, PipelineStage.DETECT)

    assert result.mask is not None
    assert result.regions[0].font_hints is None


@pytest.mark.asyncio
async def test_detect_font_detector_only(
    session_manager, registry, event_bus,
    mock_detector, mock_font_detector,
):
    """Font detector runs without segmenter."""
    registry.register(mock_detector)
    registry.set_active(PipelineStage.DETECT, "mock-detector")
    registry.register(mock_font_detector)

    sched = PipelineScheduler(registry, session_manager)
    session = session_manager.create(make_image())
    result = await sched.run_stage(session.id, PipelineStage.DETECT)

    assert result.mask is None
    assert result.regions[0].font_hints is not None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_pipeline/test_scheduler.py::test_detect_runs_auxiliaries -v`
Expected: FAIL (no auxiliary dispatch logic exists yet)

- [ ] **Step 3: Implement auxiliary dispatch in scheduler**

Replace the `_dispatch` method and add `_run_auxiliaries` in `neko-server/neko/pipeline/scheduler.py`:

```python
"""Pipeline scheduler: dependency-checked, semaphore-guarded stage execution."""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable

import numpy as np

from neko.core.enums import PipelineStage, ResourceType
from neko.core.models import DetectionResult, FontHints, TextRegion
from neko.pipeline.session import SessionManager
from neko.providers.base import SegmenterProvider, FontDetectorProvider
from neko.runtime.registry import ProviderRegistry

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Dependency graph & ordering
# ---------------------------------------------------------------------------

STAGE_DEPENDENCIES: dict[PipelineStage, list[PipelineStage]] = {
    PipelineStage.DETECT: [],
    PipelineStage.OCR: [PipelineStage.DETECT],
    PipelineStage.TRANSLATE: [PipelineStage.OCR],
    PipelineStage.INPAINT: [PipelineStage.DETECT],
    PipelineStage.RENDER: [PipelineStage.TRANSLATE, PipelineStage.INPAINT],
}

STAGE_ORDER: list[PipelineStage] = [
    PipelineStage.DETECT,
    PipelineStage.OCR,
    PipelineStage.TRANSLATE,
    PipelineStage.INPAINT,
    PipelineStage.RENDER,
]

# Stage callback: (stage, progress 0-1, message)
StageProgressCallback = Callable[[PipelineStage, float, str], None]


class StageDependencyError(Exception):
    """Raised when a required predecessor stage has not been completed."""


# ---------------------------------------------------------------------------
# Scheduler
# ---------------------------------------------------------------------------


class PipelineScheduler:
    """Executes pipeline stages with dependency enforcement and resource semaphores."""

    def __init__(
        self,
        registry: ProviderRegistry,
        sessions: SessionManager,
        gpu: int = 1,
        cpu: int = 4,
        network: int = 8,
    ) -> None:
        self._registry = registry
        self._sessions = sessions
        self._semaphores: dict[ResourceType, asyncio.Semaphore] = {
            ResourceType.GPU: asyncio.Semaphore(gpu),
            ResourceType.CPU: asyncio.Semaphore(cpu),
            ResourceType.NETWORK: asyncio.Semaphore(network),
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _check_dependencies(self, session, stage: PipelineStage) -> None:
        missing = [
            dep
            for dep in STAGE_DEPENDENCIES[stage]
            if dep not in session.artifacts
        ]
        if missing:
            names = ", ".join(d.value for d in missing)
            raise StageDependencyError(
                f"Stage '{stage.value}' requires [{names}] to be completed first"
            )

    async def _load_if_needed(self, provider) -> None:
        if not provider.is_loaded:
            await provider.load()

    async def _run_auxiliary_segment(self, provider: SegmenterProvider, image: bytes) -> np.ndarray:
        await self._load_if_needed(provider)
        semaphore = self._semaphores[provider.resource_type]
        async with semaphore:
            return await provider.segment(image)

    async def _run_auxiliary_font(
        self, provider: FontDetectorProvider, image: bytes, regions: list[TextRegion],
    ) -> list[FontHints]:
        await self._load_if_needed(provider)
        semaphore = self._semaphores[provider.resource_type]
        async with semaphore:
            return await provider.detect_fonts(image, regions)

    async def _dispatch(self, stage: PipelineStage, session) -> Any:
        """Call the already-loaded provider method for *stage*."""
        provider = self._registry.get(stage)
        if provider is None:
            raise RuntimeError(f"Provider for stage '{stage.value}' is not loaded")

        if stage == PipelineStage.DETECT:
            result = await provider.detect(session.image)

            auxiliaries = self._registry.get_auxiliaries(PipelineStage.DETECT)
            if auxiliaries:
                result = await self._run_detect_auxiliaries(result, session.image, auxiliaries)

            return result

        if stage == PipelineStage.OCR:
            detection: DetectionResult = session.artifacts[PipelineStage.DETECT]
            return await provider.recognize(session.image, detection.regions)

        if stage == PipelineStage.TRANSLATE:
            return await provider.translate(session.recognized_texts)

        if stage == PipelineStage.INPAINT:
            detection = session.artifacts[PipelineStage.DETECT]
            return await provider.inpaint(
                session.image, detection.regions, detection.mask
            )

        if stage == PipelineStage.RENDER:
            # Use cleaned image when available, fall back to original
            image = session.cleaned_image or session.image
            return await provider.render(image, session.translated_texts)

        raise ValueError(f"Unknown stage: {stage}")  # pragma: no cover

    async def _run_detect_auxiliaries(
        self,
        result: DetectionResult,
        image: bytes,
        auxiliaries: list,
    ) -> DetectionResult:
        segmenter = None
        font_detector = None
        for aux in auxiliaries:
            if isinstance(aux, SegmenterProvider):
                segmenter = aux
            elif isinstance(aux, FontDetectorProvider):
                font_detector = aux

        tasks: list[asyncio.Task] = []
        if segmenter:
            tasks.append(asyncio.create_task(
                self._run_auxiliary_segment(segmenter, image)
            ))
        if font_detector:
            tasks.append(asyncio.create_task(
                self._run_auxiliary_font(font_detector, image, result.regions)
            ))

        if not tasks:
            return result

        aux_results = await asyncio.gather(*tasks, return_exceptions=True)

        mask = result.mask
        enriched_regions = list(result.regions)

        for aux_result in aux_results:
            if isinstance(aux_result, Exception):
                log.warning("Auxiliary provider failed: %s", aux_result)
                continue
            if isinstance(aux_result, np.ndarray):
                mask = aux_result
            elif isinstance(aux_result, list):
                enriched_regions = _attach_font_hints(result.regions, aux_result)

        return DetectionResult(
            regions=enriched_regions,
            mask=mask,
            metadata=result.metadata,
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def run_stage(
        self,
        page_id: str,
        stage: PipelineStage,
        progress: StageProgressCallback | None = None,
    ) -> Any:
        session = self._sessions.get(page_id)
        self._check_dependencies(session, stage)

        def provider_progress(frac: float, msg: str) -> None:
            if progress:
                progress(stage, frac, msg)

        provider = await self._registry.get_or_load(stage, provider_progress)
        semaphore = self._semaphores[provider.resource_type]

        async with semaphore:
            result = await self._dispatch(stage, session)

        await self._sessions.persist_stage(page_id, stage, result)
        return result

    async def run_all(
        self,
        page_id: str,
        progress: StageProgressCallback | None = None,
    ) -> None:
        session = self._sessions.get(page_id)
        for stage in STAGE_ORDER:
            if stage in session.artifacts:
                continue
            await self.run_stage(page_id, stage, progress)


def _attach_font_hints(
    regions: list[TextRegion],
    hints: list[FontHints],
) -> list[TextRegion]:
    if len(hints) != len(regions):
        return list(regions)
    return [
        region.model_copy(update={"font_hints": hint})
        for region, hint in zip(regions, hints)
    ]
```

- [ ] **Step 4: Run scheduler tests**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_pipeline/test_scheduler.py -v`
Expected: All pass (existing + new tests)

- [ ] **Step 5: Commit**

```bash
cd /Users/thompson/Desktop/game/neko-server
git add neko/pipeline/scheduler.py tests/test_pipeline/test_scheduler.py
git commit -m "feat(scheduler): add auxiliary dispatch for segmenter and font detector"
```

---

### Task 7: Session serialization for FontHints

**Files:**
- Modify: `neko-server/neko/pipeline/session.py`
- Test: `neko-server/tests/test_pipeline/test_session.py`

- [ ] **Step 1: Write failing test for FontHints round-trip through session**

Add to `neko-server/tests/test_pipeline/test_session.py`:

```python
import numpy as np
from neko.core.enums import PipelineStage, RegionType, BlockType
from neko.core.models import DetectionResult, TextRegion, FontHints


class TestSessionFontHintsSerialization:
    @pytest.mark.asyncio
    async def test_persist_and_reload_font_hints(self, tmp_path):
        sm = SessionManager(tmp_path)
        session = sm.create(make_image())

        fh = FontHints(
            text_color=(0, 0, 0),
            stroke_color=(255, 255, 255),
            stroke_width=2.0,
            font_size=24.0,
            line_spacing=1.2,
            direction="vertical",
            angle=5.0,
        )
        region = TextRegion(
            bounding_box=(10.0, 20.0, 100.0, 50.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.95,
            font_hints=fh,
        )
        result = DetectionResult(regions=[region], mask=None)
        await sm.persist_stage(session.id, PipelineStage.DETECT, result)

        # Reload from disk
        sm2 = SessionManager(tmp_path)
        sm2.hydrate()
        reloaded = sm2.get(session.id)
        reloaded_result = reloaded.artifacts[PipelineStage.DETECT]

        assert reloaded_result.regions[0].font_hints is not None
        assert reloaded_result.regions[0].font_hints.text_color == (0, 0, 0)
        assert reloaded_result.regions[0].font_hints.font_size == 24.0
        assert reloaded_result.regions[0].font_hints.direction == "vertical"

    @pytest.mark.asyncio
    async def test_persist_region_without_font_hints(self, tmp_path):
        sm = SessionManager(tmp_path)
        session = sm.create(make_image())

        region = TextRegion(
            bounding_box=(10.0, 20.0, 100.0, 50.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.95,
        )
        result = DetectionResult(regions=[region], mask=None)
        await sm.persist_stage(session.id, PipelineStage.DETECT, result)

        sm2 = SessionManager(tmp_path)
        sm2.hydrate()
        reloaded = sm2.get(session.id)
        reloaded_result = reloaded.artifacts[PipelineStage.DETECT]
        assert reloaded_result.regions[0].font_hints is None

    @pytest.mark.asyncio
    async def test_persist_with_mask_and_font_hints(self, tmp_path):
        sm = SessionManager(tmp_path)
        session = sm.create(make_image())

        fh = FontHints(
            text_color=(128, 64, 32),
            stroke_color=(0, 0, 0),
            stroke_width=0.0,
            font_size=16.0,
            line_spacing=1.0,
            direction="horizontal",
            angle=0.0,
        )
        region = TextRegion(
            bounding_box=(10.0, 20.0, 100.0, 50.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.95,
            font_hints=fh,
        )
        mask = np.ones((100, 200), dtype=np.uint8) * 255
        result = DetectionResult(regions=[region], mask=mask)
        await sm.persist_stage(session.id, PipelineStage.DETECT, result)

        sm2 = SessionManager(tmp_path)
        sm2.hydrate()
        reloaded = sm2.get(session.id)
        reloaded_result = reloaded.artifacts[PipelineStage.DETECT]

        assert reloaded_result.mask is not None
        assert reloaded_result.mask.shape == (100, 200)
        assert reloaded_result.regions[0].font_hints.text_color == (128, 64, 32)
```

You will also need a `make_image()` helper if not already present in that test file. Check the existing file — it likely has one from the session tests. If not, add:

```python
def make_image():
    import struct, zlib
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
```

- [ ] **Step 2: Run tests to verify they pass (or fail if serialization breaks)**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_pipeline/test_session.py::TestSessionFontHintsSerialization -v`

This test may already pass because `TextRegion.model_dump()` and `TextRegion(**data)` handle the optional `font_hints` field through Pydantic. If it passes, great — no session.py changes needed. If it fails, proceed to Step 3.

- [ ] **Step 3: Fix serialization if needed**

The existing `_serialize_stage` uses `r.model_dump()` which handles nested Pydantic models. The existing `_deserialize_stage` uses `TextRegion(**r)` which also handles nested validation. No changes should be needed to `session.py` because Pydantic handles `FontHints` nesting automatically.

If the test does fail, the fix would be in `_deserialize_stage` to ensure the nested `font_hints` dict is passed through — but `TextRegion(**r)` already does this via Pydantic's `model_validate`.

- [ ] **Step 4: Run full session tests**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_pipeline/test_session.py -v`
Expected: All pass

- [ ] **Step 5: Commit**

```bash
cd /Users/thompson/Desktop/game/neko-server
git add tests/test_pipeline/test_session.py
git commit -m "test(session): add FontHints serialization round-trip tests"
```

---

### Task 8: Register new providers and models in main.py

**Files:**
- Modify: `neko-server/neko/main.py`

- [ ] **Step 1: Add provider imports and registrations**

In `neko-server/neko/main.py`, in the lifespan function, add imports alongside existing detection imports:

```python
        from neko.providers.detection.ctd_segmenter import CTDSegmenter
        from neko.providers.detection.font_detector import FontDetector
```

Add registrations after the existing `registry.register(RTDETRDetector(model_manager))` line:

```python
        registry.register(CTDSegmenter(model_manager))
        registry.register(FontDetector(model_manager))
```

Add model registry entries after the existing `model_registry.add(...)` call:

```python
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
```

- [ ] **Step 2: Run full test suite**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/ -v --timeout=30`
Expected: All pass

- [ ] **Step 3: Commit**

```bash
cd /Users/thompson/Desktop/game/neko-server
git add neko/main.py
git commit -m "feat(main): register CTD segmenter and font detector providers and models"
```

---

### Task 9: Remove debug print statements from RT-DETR detector

**Files:**
- Modify: `neko-server/neko/providers/detection/rtdetr_detector.py`

- [ ] **Step 1: Remove debug print statements**

In `neko-server/neko/providers/detection/rtdetr_detector.py`, remove lines 82-101 (the `print()` calls in the `detect` method). The method should go directly from extracting `scores` to calling `_postprocess`:

```python
    async def detect(self, image: bytes) -> DetectionResult:
        pil_img = Image.open(io.BytesIO(image)).convert("RGB")
        orig_w, orig_h = pil_img.size

        input_tensor = self._preprocess(pil_img)
        orig_sizes = np.array([[orig_w, orig_h]], dtype=np.int64)

        raw_outputs = self._session.run(None, {
            "images": input_tensor,
            "orig_target_sizes": orig_sizes,
        })
        output_map = dict(zip(self._output_names, raw_outputs))

        labels = output_map.get("labels", raw_outputs[0])[0].astype(np.int64)
        boxes = output_map.get("boxes", raw_outputs[1])[0].astype(np.float32)
        scores = output_map.get("scores", raw_outputs[2])[0].astype(np.float32)

        regions = self._postprocess(boxes, scores, labels, orig_w, orig_h)

        return DetectionResult(
            regions=regions,
            mask=None,
            metadata={"model": self.HF_REPO, "raw_count": len(scores)},
        )
```

- [ ] **Step 2: Run RT-DETR tests**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_providers/test_rtdetr_detector.py -v`
Expected: All pass

- [ ] **Step 3: Commit**

```bash
cd /Users/thompson/Desktop/game/neko-server
git add neko/providers/detection/rtdetr_detector.py
git commit -m "chore(rtdetr): remove debug print statements"
```

---

### Task 10: Final integration verification

- [ ] **Step 1: Run full test suite**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/ -v --timeout=30`
Expected: All pass

- [ ] **Step 2: Verify no import errors**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -c "from neko.providers.detection.ctd_segmenter import CTDSegmenter; from neko.providers.detection.font_detector import FontDetector; from neko.core.models import FontHints; print('All imports OK')"`
Expected: `All imports OK`

- [ ] **Step 3: Verify app creates without errors**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -c "from neko.main import create_app; app = create_app(); print('App created OK')"`
Expected: `App created OK` (may warn about missing config, that's fine)
