# Model Management Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a server-side model registry with HuggingFace download management, replace the YOLO detector with an ONNX-based RT-DETR provider, and build a client Settings UI for model selection and downloading.

**Architecture:** Server maintains a model registry (config-driven, persisted to TOML) with 4 new API endpoints. A new RT-DETR detection provider replaces yolo_bubbles using ONNX Runtime. The Swift client gains a Models tab in Settings that fetches the registry, triggers downloads, and tracks progress via SSE.

**Tech Stack:** Python (FastAPI, ONNX Runtime, huggingface_hub, Pydantic), Swift (SwiftUI, URLSession)

**Spec:** `docs/superpowers/specs/2026-05-08-model-management-design.md`

---

### Task 1: ModelRegistry — Core Class

The registry tracks model definitions and their download status. It does not handle downloading itself — that comes in Task 2.

**Files:**
- Create: `neko-server/neko/runtime/model_registry.py`
- Create: `neko-server/tests/test_runtime/test_model_registry.py`

- [ ] **Step 1: Write failing tests**

Create `neko-server/tests/test_runtime/test_model_registry.py`:

```python
"""Tests for the model registry."""
from __future__ import annotations

import pytest
from pathlib import Path

from neko.runtime.model_registry import ModelRegistry, ModelEntry, ModelStatus


@pytest.fixture
def registry(tmp_path):
    return ModelRegistry(cache_dir=tmp_path)


class TestModelRegistryCore:
    def test_add_builtin(self, registry):
        entry = registry.add(
            repo_id="ogkalu/comic-text-and-bubble-detector",
            filename="detector.onnx",
            stage="detect",
            builtin=True,
        )
        assert entry.id == "ogkalu-comic-text-and-bubble-detector"
        assert entry.builtin is True
        assert entry.status == ModelStatus.NOT_DOWNLOADED

    def test_add_custom(self, registry):
        entry = registry.add(
            repo_id="user/my-model",
            filename="model.onnx",
            stage="detect",
        )
        assert entry.id == "user-my-model"
        assert entry.builtin is False

    def test_add_duplicate_raises(self, registry):
        registry.add(repo_id="user/m", filename="m.onnx", stage="detect")
        with pytest.raises(ValueError, match="already registered"):
            registry.add(repo_id="user/m", filename="m.onnx", stage="detect")

    def test_list_all(self, registry):
        registry.add(repo_id="a/b", filename="x.onnx", stage="detect")
        registry.add(repo_id="c/d", filename="y.onnx", stage="ocr")
        assert len(registry.list_all()) == 2

    def test_get_by_id(self, registry):
        registry.add(repo_id="a/b", filename="x.onnx", stage="detect")
        entry = registry.get("a-b")
        assert entry.repo_id == "a/b"

    def test_get_unknown_raises(self, registry):
        with pytest.raises(KeyError):
            registry.get("nonexistent")

    def test_remove_custom(self, registry):
        registry.add(repo_id="a/b", filename="x.onnx", stage="detect")
        registry.remove("a-b")
        assert len(registry.list_all()) == 0

    def test_remove_builtin_raises(self, registry):
        registry.add(repo_id="a/b", filename="x.onnx", stage="detect", builtin=True)
        with pytest.raises(PermissionError, match="built-in"):
            registry.remove("a-b")

    def test_remove_unknown_raises(self, registry):
        with pytest.raises(KeyError):
            registry.remove("nope")

    def test_status_ready_when_cached(self, registry, tmp_path):
        # Simulate a cached model file
        repo_dir = tmp_path / "models--ogkalu--comic-text-and-bubble-detector"
        repo_dir.mkdir(parents=True)
        entry = registry.add(
            repo_id="ogkalu/comic-text-and-bubble-detector",
            filename="detector.onnx",
            stage="detect",
        )
        # Manually mark as ready for this test
        entry.status = ModelStatus.READY
        assert registry.get(entry.id).status == ModelStatus.READY
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_runtime/test_model_registry.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'neko.runtime.model_registry'`

- [ ] **Step 3: Implement ModelRegistry**

Create `neko-server/neko/runtime/model_registry.py`:

```python
"""Model registry: tracks available models and their download status."""
from __future__ import annotations

import re
from enum import Enum
from pathlib import Path
from dataclasses import dataclass, field


class ModelStatus(str, Enum):
    NOT_DOWNLOADED = "not_downloaded"
    DOWNLOADING = "downloading"
    READY = "ready"


@dataclass
class ModelEntry:
    id: str
    repo_id: str
    filename: str
    stage: str
    builtin: bool = False
    status: ModelStatus = ModelStatus.NOT_DOWNLOADED
    download_progress: float | None = None


def _slugify(repo_id: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", repo_id.lower()).strip("-")


class ModelRegistry:
    """In-memory registry of model definitions with download status tracking."""

    def __init__(self, cache_dir: Path) -> None:
        self._models: dict[str, ModelEntry] = {}
        self._cache_dir = cache_dir

    def add(
        self,
        repo_id: str,
        filename: str,
        stage: str,
        builtin: bool = False,
    ) -> ModelEntry:
        model_id = _slugify(repo_id)
        if model_id in self._models:
            raise ValueError(f"Model '{model_id}' is already registered")

        entry = ModelEntry(
            id=model_id,
            repo_id=repo_id,
            filename=filename,
            stage=stage,
            builtin=builtin,
        )
        self._models[model_id] = entry
        return entry

    def get(self, model_id: str) -> ModelEntry:
        try:
            return self._models[model_id]
        except KeyError:
            raise KeyError(f"Model '{model_id}' not found")

    def remove(self, model_id: str) -> None:
        entry = self.get(model_id)
        if entry.builtin:
            raise PermissionError(f"Cannot remove built-in model '{model_id}'")
        del self._models[model_id]

    def list_all(self) -> list[ModelEntry]:
        return list(self._models.values())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_runtime/test_model_registry.py -v`
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
cd /Users/thompson/Desktop/game
git add neko-server/neko/runtime/model_registry.py neko-server/tests/test_runtime/test_model_registry.py
git commit -m "feat(server): add ModelRegistry for tracking model definitions and status"
```

---

### Task 2: ModelRegistry — Download Integration

Wire the registry to `ModelManager` for HuggingFace downloads with async progress tracking and EventBus publishing.

**Files:**
- Modify: `neko-server/neko/runtime/model_registry.py`
- Modify: `neko-server/tests/test_runtime/test_model_registry.py`

- [ ] **Step 1: Write failing download tests**

Append to `neko-server/tests/test_runtime/test_model_registry.py`:

```python
import asyncio
from unittest.mock import AsyncMock, MagicMock

from neko.runtime.event_bus import EventBus
from neko.runtime.model_manager import ModelManager


class TestModelRegistryDownload:
    @pytest.fixture
    def event_bus(self):
        return EventBus()

    @pytest.fixture
    def model_manager(self, tmp_path):
        return ModelManager(cache_dir=tmp_path)

    async def test_download_updates_status(self, registry, event_bus, tmp_path):
        registry.add(repo_id="test/model", filename="m.onnx", stage="detect")
        entry = registry.get("test-model")
        assert entry.status == ModelStatus.NOT_DOWNLOADED

        # Mock the model manager to write a dummy file
        mock_mm = MagicMock(spec=ModelManager)
        fake_path = tmp_path / "m.onnx"
        fake_path.write_bytes(b"fake")
        mock_mm.ensure_model = AsyncMock(return_value=fake_path)

        await registry.download("test-model", mock_mm, event_bus)
        assert entry.status == ModelStatus.READY

    async def test_download_unknown_raises(self, registry, event_bus):
        mock_mm = MagicMock(spec=ModelManager)
        with pytest.raises(KeyError):
            await registry.download("nope", mock_mm, event_bus)

    async def test_download_already_ready_raises(self, registry, event_bus, tmp_path):
        registry.add(repo_id="test/model", filename="m.onnx", stage="detect")
        entry = registry.get("test-model")
        entry.status = ModelStatus.READY
        mock_mm = MagicMock(spec=ModelManager)
        with pytest.raises(ValueError, match="already"):
            await registry.download("test-model", mock_mm, event_bus)

    async def test_download_publishes_complete_event(self, registry, event_bus, tmp_path):
        registry.add(repo_id="test/model", filename="m.onnx", stage="detect")
        mock_mm = MagicMock(spec=ModelManager)
        fake_path = tmp_path / "m.onnx"
        fake_path.write_bytes(b"fake")
        mock_mm.ensure_model = AsyncMock(return_value=fake_path)

        events = []
        queue = event_bus.subscribe()
        await registry.download("test-model", mock_mm, event_bus)
        # Drain events
        while not queue.empty():
            events.append(await queue.get())
        event_bus.unsubscribe(queue)

        types = [e.get("type") for e in events]
        assert "model_download_complete" in types

    async def test_download_error_resets_status(self, registry, event_bus):
        registry.add(repo_id="test/model", filename="m.onnx", stage="detect")
        mock_mm = MagicMock(spec=ModelManager)
        mock_mm.ensure_model = AsyncMock(side_effect=Exception("Network error"))

        with pytest.raises(Exception, match="Network error"):
            await registry.download("test-model", mock_mm, event_bus)

        entry = registry.get("test-model")
        assert entry.status == ModelStatus.NOT_DOWNLOADED
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_runtime/test_model_registry.py::TestModelRegistryDownload -v`
Expected: FAIL — `AttributeError: 'ModelRegistry' object has no attribute 'download'`

- [ ] **Step 3: Add download method to ModelRegistry**

In `neko-server/neko/runtime/model_registry.py`, add the `download` method to the `ModelRegistry` class:

```python
    async def download(
        self,
        model_id: str,
        model_manager: "ModelManager",
        event_bus: "EventBus",
    ) -> Path:
        """Download a model from HuggingFace and update its status."""
        entry = self.get(model_id)

        if entry.status in (ModelStatus.READY, ModelStatus.DOWNLOADING):
            raise ValueError(
                f"Model '{model_id}' is already {entry.status.value}"
            )

        entry.status = ModelStatus.DOWNLOADING
        entry.download_progress = 0.0

        await event_bus.publish("model_download_progress", {
            "model_id": model_id, "progress": 0.0,
        })

        try:
            path = await model_manager.ensure_model(
                entry.repo_id, entry.filename,
            )
            entry.status = ModelStatus.READY
            entry.download_progress = None
            await event_bus.publish("model_download_complete", {
                "model_id": model_id,
            })
            return path
        except Exception:
            entry.status = ModelStatus.NOT_DOWNLOADED
            entry.download_progress = None
            await event_bus.publish("model_download_error", {
                "model_id": model_id, "error": "Download failed",
            })
            raise
```

Also add the import at the top of the file:

```python
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from neko.runtime.model_manager import ModelManager
    from neko.runtime.event_bus import EventBus
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_runtime/test_model_registry.py -v`
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
cd /Users/thompson/Desktop/game
git add neko-server/neko/runtime/model_registry.py neko-server/tests/test_runtime/test_model_registry.py
git commit -m "feat(server): add ModelRegistry download with EventBus progress publishing"
```

---

### Task 3: Model API Endpoints

Add the 4 model management endpoints to the config router.

**Files:**
- Modify: `neko-server/neko/api/config.py`
- Modify: `neko-server/neko/api/dependencies.py`
- Create: `neko-server/tests/test_api/test_models_api.py`

- [ ] **Step 1: Add model_registry dependency injector**

In `neko-server/neko/api/dependencies.py`, add:

```python
from neko.runtime.model_registry import ModelRegistry

def get_model_registry(request: Request) -> ModelRegistry:
    return request.app.state.model_registry
```

Make sure `Request` is imported from `fastapi` at the top. Read the current file to check existing imports.

- [ ] **Step 2: Write failing tests**

Create `neko-server/tests/test_api/test_models_api.py`:

```python
"""Tests for the model management API endpoints."""
from __future__ import annotations

import pytest
from httpx import AsyncClient, ASGITransport
from fastapi import FastAPI

from neko.api.config import config_router
from neko.runtime.event_bus import EventBus
from neko.runtime.model_registry import ModelRegistry
from neko.runtime.model_manager import ModelManager


@pytest.fixture
async def models_client(tmp_path):
    app = FastAPI()
    app.include_router(config_router)

    event_bus = EventBus()
    model_manager = ModelManager(cache_dir=tmp_path)
    registry = ModelRegistry(cache_dir=tmp_path)
    registry.add(
        repo_id="ogkalu/comic-text-and-bubble-detector",
        filename="detector.onnx",
        stage="detect",
        builtin=True,
    )

    app.state.event_bus = event_bus
    app.state.model_manager = model_manager
    app.state.model_registry = registry
    app.state.config = type("C", (), {
        "host": "0.0.0.0", "port": 8080, "active_providers": {},
    })()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


class TestListModels:
    async def test_list_returns_builtin(self, models_client):
        resp = await models_client.get("/config/models")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["id"] == "ogkalu-comic-text-and-bubble-detector"
        assert data[0]["builtin"] is True
        assert data[0]["status"] == "not_downloaded"

    async def test_list_empty_when_no_models(self, tmp_path):
        app = FastAPI()
        app.include_router(config_router)
        app.state.model_registry = ModelRegistry(cache_dir=tmp_path)
        app.state.config = type("C", (), {
            "host": "0.0.0.0", "port": 8080, "active_providers": {},
        })()
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            resp = await c.get("/config/models")
            assert resp.status_code == 200
            assert resp.json() == []


class TestAddModel:
    async def test_add_custom_model(self, models_client):
        resp = await models_client.post("/config/models", json={
            "repo_id": "user/custom",
            "filename": "model.onnx",
            "stage": "detect",
        })
        assert resp.status_code == 201
        data = resp.json()
        assert data["id"] == "user-custom"
        assert data["builtin"] is False

    async def test_add_duplicate_returns_409(self, models_client):
        await models_client.post("/config/models", json={
            "repo_id": "user/dup",
            "filename": "m.onnx",
            "stage": "detect",
        })
        resp = await models_client.post("/config/models", json={
            "repo_id": "user/dup",
            "filename": "m.onnx",
            "stage": "detect",
        })
        assert resp.status_code == 409

    async def test_add_missing_fields_returns_422(self, models_client):
        resp = await models_client.post("/config/models", json={
            "repo_id": "user/x",
        })
        assert resp.status_code == 422


class TestDeleteModel:
    async def test_delete_custom(self, models_client):
        await models_client.post("/config/models", json={
            "repo_id": "user/del",
            "filename": "m.onnx",
            "stage": "detect",
        })
        resp = await models_client.delete("/config/models/user-del")
        assert resp.status_code == 204

    async def test_delete_builtin_returns_403(self, models_client):
        resp = await models_client.delete(
            "/config/models/ogkalu-comic-text-and-bubble-detector"
        )
        assert resp.status_code == 403

    async def test_delete_unknown_returns_404(self, models_client):
        resp = await models_client.delete("/config/models/nonexistent")
        assert resp.status_code == 404


class TestDownloadModel:
    async def test_download_unknown_returns_404(self, models_client):
        resp = await models_client.post("/config/models/nonexistent/download")
        assert resp.status_code == 404
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_api/test_models_api.py -v`
Expected: FAIL — routes don't exist yet

- [ ] **Step 4: Implement model endpoints in config router**

In `neko-server/neko/api/config.py`, add the following routes. First add imports at the top:

```python
import asyncio
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse

from neko.api.dependencies import get_registry, get_model_registry
from neko.runtime.registry import ProviderRegistry
from neko.runtime.model_registry import ModelRegistry, ModelStatus
```

Then add the route handlers after the existing `update_config` endpoint:

```python
# ---------------------------------------------------------------------------
# Model management
# ---------------------------------------------------------------------------


@config_router.get("/config/models")
async def list_models(registry: ModelRegistry = Depends(get_model_registry)):
    """Return all registered models with download status."""
    return [
        {
            "id": entry.id,
            "repo_id": entry.repo_id,
            "filename": entry.filename,
            "stage": entry.stage,
            "builtin": entry.builtin,
            "status": entry.status.value,
            "download_progress": entry.download_progress,
        }
        for entry in registry.list_all()
    ]


class _AddModelBody:
    """Manual body parsing to avoid Pydantic model for a simple case."""
    pass


@config_router.post("/config/models", status_code=status.HTTP_201_CREATED)
async def add_model(request: Request, registry: ModelRegistry = Depends(get_model_registry)):
    """Register a custom HuggingFace model."""
    body = await request.json()
    repo_id = body.get("repo_id")
    filename = body.get("filename")
    stage = body.get("stage")

    if not repo_id or not filename or not stage:
        raise HTTPException(status_code=422, detail="repo_id, filename, and stage are required")

    try:
        entry = registry.add(repo_id=repo_id, filename=filename, stage=stage)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    return {
        "id": entry.id,
        "repo_id": entry.repo_id,
        "filename": entry.filename,
        "stage": entry.stage,
        "builtin": entry.builtin,
        "status": entry.status.value,
        "download_progress": entry.download_progress,
    }


@config_router.delete("/config/models/{model_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_model(model_id: str, registry: ModelRegistry = Depends(get_model_registry)):
    """Remove a user-added model."""
    try:
        registry.remove(model_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@config_router.post("/config/models/{model_id}/download")
async def download_model(model_id: str, request: Request, registry: ModelRegistry = Depends(get_model_registry)):
    """Trigger download of a model from HuggingFace."""
    try:
        registry.get(model_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found")

    entry = registry.get(model_id)
    if entry.status in (ModelStatus.READY, ModelStatus.DOWNLOADING):
        raise HTTPException(status_code=409, detail=f"Model is already {entry.status.value}")

    event_bus = request.app.state.event_bus
    model_manager = request.app.state.model_manager

    asyncio.create_task(registry.download(model_id, model_manager, event_bus))

    return JSONResponse(
        status_code=status.HTTP_202_ACCEPTED,
        content={"status": "downloading", "model_id": model_id},
    )
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_api/test_models_api.py -v`
Expected: All PASS

- [ ] **Step 6: Run full test suite**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/ -v`
Expected: All PASS (176+ existing + new tests)

- [ ] **Step 7: Commit**

```bash
cd /Users/thompson/Desktop/game
git add neko-server/neko/api/config.py neko-server/neko/api/dependencies.py neko-server/tests/test_api/test_models_api.py
git commit -m "feat(server): add model management API endpoints (list, add, delete, download)"
```

---

### Task 4: RT-DETR Detection Provider

Replace the YOLO detector with an ONNX Runtime RT-DETR provider.

**Files:**
- Create: `neko-server/neko/providers/detection/rtdetr_detector.py`
- Create: `neko-server/tests/test_providers/test_rtdetr_detector.py`
- Delete: `neko-server/neko/providers/detection/yolo_bubbles.py`
- Delete: `neko-server/tests/test_providers/test_yolo_bubbles.py`

- [ ] **Step 1: Write tests for the new provider**

Create `neko-server/tests/test_providers/test_rtdetr_detector.py`:

```python
"""Tests for the RT-DETR ONNX detection provider."""
from __future__ import annotations

import numpy as np
import pytest

from neko.core.enums import PipelineStage, ResourceType, RegionType, BlockType
from neko.providers.detection.rtdetr_detector import RTDETRDetector, CLASS_MAP


class TestRTDETRMetadata:
    def test_name(self):
        assert RTDETRDetector.name == "rtdetr-comic"

    def test_stage(self):
        assert RTDETRDetector.stage == PipelineStage.DETECT

    def test_resource_type(self):
        assert RTDETRDetector.resource_type == ResourceType.GPU

    def test_not_loaded_initially(self):
        detector = RTDETRDetector(model_manager=None)
        assert not detector.is_loaded


class TestClassMap:
    def test_bubble_class(self):
        assert CLASS_MAP[0] == (RegionType.BUBBLE, BlockType.TEXT)

    def test_text_bubble_class(self):
        assert CLASS_MAP[1] == (RegionType.BUBBLE, BlockType.TEXT)

    def test_text_free_class(self):
        assert CLASS_MAP[2] == (RegionType.SFX, BlockType.TEXT)


class TestRTDETRPostProcess:
    def test_postprocess_filters_by_confidence(self):
        detector = RTDETRDetector(model_manager=None, confidence=0.5)

        boxes = np.array([[10, 20, 100, 200], [50, 60, 150, 250]], dtype=np.float32)
        scores = np.array([0.9, 0.3], dtype=np.float32)
        labels = np.array([0, 1], dtype=np.int64)
        orig_w, orig_h = 1000, 1500

        regions = detector._postprocess(boxes, scores, labels, orig_w, orig_h)
        assert len(regions) == 1
        assert regions[0].confidence == pytest.approx(0.9, abs=0.01)

    def test_postprocess_scales_to_original(self):
        detector = RTDETRDetector(model_manager=None, confidence=0.1)

        # Box in 640x640 space
        boxes = np.array([[64, 64, 320, 320]], dtype=np.float32)
        scores = np.array([0.95], dtype=np.float32)
        labels = np.array([0], dtype=np.int64)
        orig_w, orig_h = 1280, 1280

        regions = detector._postprocess(boxes, scores, labels, orig_w, orig_h)
        assert len(regions) == 1
        bb = regions[0].bounding_box
        # 64/640 * 1280 = 128, 320/640 * 1280 = 640
        assert bb[0] == pytest.approx(128.0, abs=1)
        assert bb[1] == pytest.approx(128.0, abs=1)
        assert bb[2] == pytest.approx(640.0, abs=1)
        assert bb[3] == pytest.approx(640.0, abs=1)

    def test_postprocess_maps_classes(self):
        detector = RTDETRDetector(model_manager=None, confidence=0.1)

        boxes = np.array([[0, 0, 10, 10], [0, 0, 10, 10], [0, 0, 10, 10]], dtype=np.float32)
        scores = np.array([0.9, 0.9, 0.9], dtype=np.float32)
        labels = np.array([0, 1, 2], dtype=np.int64)

        regions = detector._postprocess(boxes, scores, labels, 640, 640)
        assert regions[0].region_type == RegionType.BUBBLE
        assert regions[1].region_type == RegionType.BUBBLE
        assert regions[2].region_type == RegionType.SFX
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_providers/test_rtdetr_detector.py -v`
Expected: FAIL — module not found

- [ ] **Step 3: Implement RTDETRDetector**

Create `neko-server/neko/providers/detection/rtdetr_detector.py`:

```python
"""RT-DETR ONNX detection provider."""
from __future__ import annotations

import io
from typing import Any

import numpy as np
from PIL import Image

from neko.core.enums import PipelineStage, ResourceType, RegionType, BlockType
from neko.core.models import DetectionResult, TextRegion
from neko.providers.base import DetectorProvider
from neko.runtime.model_manager import ModelManager

CLASS_MAP: dict[int, tuple[RegionType, BlockType]] = {
    0: (RegionType.BUBBLE, BlockType.TEXT),
    1: (RegionType.BUBBLE, BlockType.TEXT),
    2: (RegionType.SFX, BlockType.TEXT),
}

INPUT_SIZE = 640


class RTDETRDetector(DetectorProvider):
    name = "rtdetr-comic"
    stage = PipelineStage.DETECT
    resource_type = ResourceType.GPU

    HF_REPO = "ogkalu/comic-text-and-bubble-detector"
    HF_FILE = "detector.onnx"

    def __init__(
        self,
        model_manager: ModelManager | None,
        confidence: float = 0.5,
    ):
        self._model_manager = model_manager
        self._session = None
        self._confidence = confidence

    async def load(self, progress_callback=None) -> None:
        import onnxruntime as ort

        model_path = await self._model_manager.ensure_model(
            self.HF_REPO, self.HF_FILE, progress=progress_callback,
        )

        providers = ModelManager.get_execution_providers()
        self._session = ort.InferenceSession(str(model_path), providers=providers)

    async def unload(self) -> None:
        self._session = None

    @property
    def is_loaded(self) -> bool:
        return self._session is not None

    async def detect(self, image: bytes) -> DetectionResult:
        pil_img = Image.open(io.BytesIO(image)).convert("RGB")
        orig_w, orig_h = pil_img.size

        input_tensor = self._preprocess(pil_img)
        outputs = self._session.run(None, {
            self._session.get_inputs()[0].name: input_tensor,
        })

        # RT-DETR outputs: labels, boxes, scores
        labels = outputs[0][0].astype(np.int64)
        boxes = outputs[1][0].astype(np.float32)
        scores = outputs[2][0].astype(np.float32)

        regions = self._postprocess(boxes, scores, labels, orig_w, orig_h)

        return DetectionResult(
            regions=regions,
            mask=None,
            metadata={"model": self.HF_REPO, "raw_count": len(scores)},
        )

    def _preprocess(self, pil_img: Image.Image) -> np.ndarray:
        resized = pil_img.resize((INPUT_SIZE, INPUT_SIZE), Image.BILINEAR)
        arr = np.array(resized, dtype=np.float32) / 255.0
        arr = arr.transpose(2, 0, 1)
        return np.expand_dims(arr, axis=0)

    def _postprocess(
        self,
        boxes: np.ndarray,
        scores: np.ndarray,
        labels: np.ndarray,
        orig_w: int,
        orig_h: int,
    ) -> list[TextRegion]:
        scale_x = orig_w / INPUT_SIZE
        scale_y = orig_h / INPUT_SIZE

        regions: list[TextRegion] = []
        for i in range(len(scores)):
            if scores[i] < self._confidence:
                continue

            class_id = int(labels[i])
            mapping = CLASS_MAP.get(class_id)
            if mapping is None:
                continue

            region_type, block_type = mapping
            x0, y0, x1, y1 = boxes[i]

            regions.append(TextRegion(
                bounding_box=(
                    float(x0 * scale_x),
                    float(y0 * scale_y),
                    float(x1 * scale_x),
                    float(y1 * scale_y),
                ),
                region_type=region_type,
                block_type=block_type,
                confidence=float(scores[i]),
            ))

        return regions
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/test_providers/test_rtdetr_detector.py -v`
Expected: All PASS

- [ ] **Step 5: Commit**

```bash
cd /Users/thompson/Desktop/game
git add neko-server/neko/providers/detection/rtdetr_detector.py neko-server/tests/test_providers/test_rtdetr_detector.py
git commit -m "feat(server): add RT-DETR ONNX detection provider"
```

---

### Task 5: Wire Server — Replace YOLO, Register ModelRegistry

Update `main.py` to register the new provider and model registry. Update config defaults. Remove YOLO files and dependency.

**Files:**
- Modify: `neko-server/neko/main.py` (lines 78, 86: YoloBubbleDetector → RTDETRDetector)
- Modify: `neko-server/neko/runtime/config.py` (line 19: default provider name)
- Modify: `neko-server/pyproject.toml` (remove ultralytics, add onnxruntime)
- Delete: `neko-server/neko/providers/detection/yolo_bubbles.py`
- Delete: `neko-server/tests/test_providers/test_yolo_bubbles.py`

- [ ] **Step 1: Update main.py lifespan**

In `neko-server/neko/main.py`, replace the YoloBubbleDetector import and registration:

Replace:
```python
        from neko.providers.detection.yolo_bubbles import YoloBubbleDetector
```
With:
```python
        from neko.providers.detection.rtdetr_detector import RTDETRDetector
```

Replace:
```python
        registry.register(YoloBubbleDetector(model_manager))
```
With:
```python
        registry.register(RTDETRDetector(model_manager))
```

Also add the model registry setup after the scheduler creation:

```python
        from neko.runtime.model_registry import ModelRegistry

        model_registry = ModelRegistry(cache_dir=Path(config.model_cache_dir).expanduser())
        model_registry.add(
            repo_id="ogkalu/comic-text-and-bubble-detector",
            filename="detector.onnx",
            stage="detect",
            builtin=True,
        )

        app.state.model_registry = model_registry
```

- [ ] **Step 2: Update config.py default provider**

In `neko-server/neko/runtime/config.py`, change line 19:

Replace:
```python
    PipelineStage.DETECT: "yolo-bubbles",
```
With:
```python
    PipelineStage.DETECT: "rtdetr-comic",
```

- [ ] **Step 3: Update pyproject.toml dependencies**

In `neko-server/pyproject.toml`, replace:
```
    "ultralytics>=8.0,<9",
```
With:
```
    "onnxruntime>=1.17",
```

- [ ] **Step 4: Delete YOLO files**

```bash
rm /Users/thompson/Desktop/game/neko-server/neko/providers/detection/yolo_bubbles.py
rm /Users/thompson/Desktop/game/neko-server/tests/test_providers/test_yolo_bubbles.py
```

- [ ] **Step 5: Run full test suite**

Run: `cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/ -v`
Expected: All PASS (YOLO tests removed, new RT-DETR and model registry tests pass)

- [ ] **Step 6: Commit**

```bash
cd /Users/thompson/Desktop/game
git add -A neko-server/
git commit -m "refactor(server): replace YOLO with RT-DETR, wire ModelRegistry, update deps"
```

---

### Task 6: Client — ServerModelInfo Type and NEKOClient Methods

Add the model management types and API methods to the Swift client.

**Files:**
- Modify: `NEKO/NEKO/Client/ServerModels.swift`
- Modify: `NEKO/NEKO/Client/NEKOClient.swift`

- [ ] **Step 1: Add ServerModelInfo to ServerModels.swift**

Append before the closing of the file:

```swift
// MARK: - Model management types

struct ServerModelInfo: Codable, Identifiable {
    let id: String
    let repoId: String
    let filename: String
    let stage: String
    let builtin: Bool
    let status: String
    let downloadProgress: Double?

    enum CodingKeys: String, CodingKey {
        case id, filename, stage, builtin, status
        case repoId = "repo_id"
        case downloadProgress = "download_progress"
    }
}

struct AddModelRequest: Codable {
    let repoId: String
    let filename: String
    let stage: String

    enum CodingKeys: String, CodingKey {
        case repoId = "repo_id"
        case filename, stage
    }
}
```

- [ ] **Step 2: Add model methods to NEKOClient.swift**

In `NEKO/NEKO/Client/NEKOClient.swift`, add a new section before the `// MARK: - Helpers` section:

```swift
    // MARK: - Models

    func getModels() async throws -> [ServerModelInfo] {
        let request = connection.makeRequest(path: "/config/models")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        return try decoder.decode([ServerModelInfo].self, from: data)
    }

    func addModel(repoId: String, filename: String, stage: String) async throws -> ServerModelInfo {
        let payload = AddModelRequest(repoId: repoId, filename: filename, stage: stage)
        let request = try connection.makeJSONRequest(path: "/config/models", method: "POST", body: payload)
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data, expected: 201)
        return try decoder.decode(ServerModelInfo.self, from: data)
    }

    func deleteModel(_ modelId: String) async throws {
        let request = connection.makeRequest(path: "/config/models/\(modelId)", method: "DELETE")
        let (_, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: Data(), expected: 204)
    }

    func downloadModel(_ modelId: String) async throws {
        let request = connection.makeRequest(path: "/config/models/\(modelId)/download", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data, expected: 202)
    }
```

- [ ] **Step 3: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO/Client/ServerModels.swift NEKO/NEKO/Client/NEKOClient.swift
git commit -m "feat(client): add ServerModelInfo type and model management methods to NEKOClient"
```

---

### Task 7: Client — EventStream Model Download Events

Add model download progress/complete/error events to the SSE parser.

**Files:**
- Modify: `NEKO/NEKO/Client/EventStream.swift`

- [ ] **Step 1: Add new event cases**

In `NEKO/NEKO/Client/EventStream.swift`, add three cases to the `ServerEvent` enum:

```swift
enum ServerEvent: Sendable {
    case modelLoading(stage: String, provider: String)
    case modelLoaded(stage: String, provider: String)
    case stageProgress(stage: String, progress: Float, message: String)
    case stageCompleted(pageId: String, stage: String)
    case modelDownloadProgress(modelId: String, progress: Float)
    case modelDownloadComplete(modelId: String)
    case modelDownloadError(modelId: String, error: String)
    case keepalive
}
```

- [ ] **Step 2: Add parsing for new events**

In the `parseEvent` method, add cases before the `default:` branch:

```swift
        case "model_download_progress":
            guard let modelId = dict["model_id"] as? String,
                  let progress = dict["progress"] as? Double else { return nil }
            return .modelDownloadProgress(modelId: modelId, progress: Float(progress))

        case "model_download_complete":
            guard let modelId = dict["model_id"] as? String else { return nil }
            return .modelDownloadComplete(modelId: modelId)

        case "model_download_error":
            guard let modelId = dict["model_id"] as? String,
                  let error = dict["error"] as? String else { return nil }
            return .modelDownloadError(modelId: modelId, error: error)
```

- [ ] **Step 3: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO/Client/EventStream.swift
git commit -m "feat(client): add model download progress/complete/error SSE events"
```

---

### Task 8: Client — Models Tab in SettingsView

Build the Models tab UI with model listing, download buttons, and add model sheet.

**Files:**
- Modify: `NEKO/NEKO/Views/SettingsView.swift`

- [ ] **Step 1: Replace SettingsView with two-tab version**

Replace the entire content of `NEKO/NEKO/Views/SettingsView.swift`:

```swift
import SwiftUI

struct SettingsView: View {
    @State private var serverURL: String = ""
    @State private var authToken: String = ""
    @State private var saved = false
    @State private var models: [ServerModelInfo] = []
    @State private var showAddModel = false
    @State private var downloadError: String?

    private let keychain = KeychainService()

    private var connection: ServerConnection {
        let url = URL(string: serverURL) ?? URL(string: "http://localhost:8080")!
        let token = authToken.isEmpty ? nil : authToken
        return ServerConnection(baseURL: url, authToken: token)
    }

    var body: some View {
        TabView {
            serverTab
                .tabItem { Label("Server", systemImage: "network") }
            modelsTab
                .tabItem { Label("Models", systemImage: "cpu") }
        }
        .frame(width: 500, height: 400)
        .onAppear {
            loadSettings()
            fetchModels()
        }
    }

    // MARK: - Server Tab

    private var serverTab: some View {
        Form {
            TextField("Server URL", text: $serverURL)
                .textFieldStyle(.roundedBorder)
            Text("Default: http://localhost:8080")
                .font(.caption)
                .foregroundStyle(.secondary)

            SecureField("Auth Token (optional)", text: $authToken)

            HStack {
                Spacer()
                if saved {
                    Text("Saved!")
                        .foregroundStyle(.green)
                        .font(.caption)
                }
                Button("Save") { saveSettings() }
                    .buttonStyle(.borderedProminent)
            }
        }
        .padding()
    }

    // MARK: - Models Tab

    private var modelsTab: some View {
        VStack(alignment: .leading, spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    let stages = Set(models.map(\.stage)).sorted()
                    ForEach(stages, id: \.self) { stage in
                        stageSection(stage)
                    }

                    if models.isEmpty {
                        Text("No models registered. Connect to a server to see available models.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .padding()
                    }
                }
                .padding()
            }

            Divider()

            HStack {
                Button {
                    showAddModel = true
                } label: {
                    Label("Add Model", systemImage: "plus")
                }
                .buttonStyle(.bordered)

                Spacer()

                Button {
                    fetchModels()
                } label: {
                    Label("Refresh", systemImage: "arrow.clockwise")
                }
                .buttonStyle(.bordered)
            }
            .padding()
        }
        .sheet(isPresented: $showAddModel) {
            AddModelSheet(connection: connection) {
                fetchModels()
            }
        }
        .alert("Download Error", isPresented: .init(
            get: { downloadError != nil },
            set: { if !$0 { downloadError = nil } }
        )) {
            Button("OK") { downloadError = nil }
        } message: {
            Text(downloadError ?? "")
        }
    }

    private func stageSection(_ stage: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(stage.capitalized)
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            ForEach(models.filter { $0.stage == stage }) { model in
                modelRow(model)
            }
        }
    }

    private func modelRow(_ model: ServerModelInfo) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(model.id)
                    .font(.subheadline.bold())
                Text(model.repoId)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }

            Spacer()

            statusBadge(model)
            actionButton(model)
        }
        .padding(8)
        .background(Color(nsColor: .controlBackgroundColor))
        .clipShape(RoundedRectangle(cornerRadius: 6))
    }

    private func statusBadge(_ model: ServerModelInfo) -> some View {
        Group {
            switch model.status {
            case "ready":
                Text("Ready")
                    .font(.caption2.bold())
                    .foregroundStyle(.green)
            case "downloading":
                HStack(spacing: 4) {
                    ProgressView()
                        .scaleEffect(0.5)
                    if let progress = model.downloadProgress {
                        Text(String(format: "%.0f%%", progress * 100))
                            .font(.caption2.monospaced())
                    }
                }
                .foregroundStyle(.blue)
            default:
                Text("Not Downloaded")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
        }
    }

    @ViewBuilder
    private func actionButton(_ model: ServerModelInfo) -> some View {
        switch model.status {
        case "ready":
            Image(systemName: "checkmark.circle.fill")
                .foregroundStyle(.green)
        case "downloading":
            EmptyView()
        default:
            Button("Download") {
                triggerDownload(model.id)
            }
            .buttonStyle(.bordered)
            .controlSize(.small)
        }
    }

    // MARK: - Network

    private func fetchModels() {
        let client = NEKOClient(connection: connection)
        Task {
            do {
                let fetched = try await client.getModels()
                await MainActor.run { models = fetched }
            } catch {
                // Silently fail — models list stays empty
            }
        }
    }

    private func triggerDownload(_ modelId: String) {
        let client = NEKOClient(connection: connection)
        Task {
            do {
                try await client.downloadModel(modelId)
                // Poll for updates (SSE handles real-time in main app)
                try? await Task.sleep(nanoseconds: 2_000_000_000)
                fetchModels()
            } catch {
                await MainActor.run { downloadError = error.localizedDescription }
            }
        }
    }

    // MARK: - Settings Persistence

    private func loadSettings() {
        serverURL = keychain.load(key: .serverURL) ?? "http://localhost:8080"
        authToken = keychain.load(key: .serverAuthToken) ?? ""
    }

    private func saveSettings() {
        try? keychain.save(key: .serverURL, value: serverURL)
        try? keychain.save(key: .serverAuthToken, value: authToken)
        saved = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { saved = false }
    }
}

// MARK: - Add Model Sheet

struct AddModelSheet: View {
    let connection: ServerConnection
    let onAdded: () -> Void
    @Environment(\.dismiss) private var dismiss

    @State private var repoId = ""
    @State private var filename = ""
    @State private var stage = "detect"
    @State private var error: String?
    @State private var isAdding = false

    private let stages = ["detect", "ocr", "translate", "inpaint", "render"]

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Add HuggingFace Model")
                .font(.headline)

            TextField("Repo ID (e.g. user/model-name)", text: $repoId)
                .textFieldStyle(.roundedBorder)

            TextField("Filename (e.g. model.onnx)", text: $filename)
                .textFieldStyle(.roundedBorder)

            Picker("Stage", selection: $stage) {
                ForEach(stages, id: \.self) { s in
                    Text(s.capitalized).tag(s)
                }
            }
            .pickerStyle(.segmented)

            if let error {
                Text(error)
                    .font(.caption)
                    .foregroundStyle(.red)
            }

            HStack {
                Spacer()
                Button("Cancel") { dismiss() }
                    .buttonStyle(.bordered)
                Button("Add") { addModel() }
                    .buttonStyle(.borderedProminent)
                    .disabled(repoId.isEmpty || filename.isEmpty || isAdding)
            }
        }
        .padding()
        .frame(width: 400)
    }

    private func addModel() {
        isAdding = true
        error = nil
        let client = NEKOClient(connection: connection)
        Task {
            do {
                _ = try await client.addModel(repoId: repoId, filename: filename, stage: stage)
                await MainActor.run {
                    onAdded()
                    dismiss()
                }
            } catch {
                await MainActor.run {
                    self.error = error.localizedDescription
                    isAdding = false
                }
            }
        }
    }
}
```

- [ ] **Step 2: Build the project**

```bash
cd /Users/thompson/Desktop/game/NEKO && xcodebuild -scheme NEKO -destination 'platform=macOS' build 2>&1 | grep -E "error:|BUILD" | tail -5
```

Expected: BUILD SUCCEEDED

- [ ] **Step 3: Commit**

```bash
cd /Users/thompson/Desktop/game
git add NEKO/NEKO/Views/SettingsView.swift
git commit -m "feat(client): add Models tab in SettingsView with download and add model UI"
```

---

### Task 9: Build and Smoke Test

Verify everything compiles and the model management flow works end-to-end.

**Files:** None (verification only)

- [ ] **Step 1: Install onnxruntime**

```bash
cd /Users/thompson/Desktop/game/neko-server && pip install onnxruntime>=1.17
```

- [ ] **Step 2: Run full server test suite**

```bash
cd /Users/thompson/Desktop/game/neko-server && python -m pytest tests/ -v
```

Expected: All tests PASS

- [ ] **Step 3: Clean build the client**

```bash
cd /Users/thompson/Desktop/game/NEKO && xcodebuild -scheme NEKO -destination 'platform=macOS' clean build 2>&1 | grep -E "error:|BUILD" | tail -5
```

Expected: BUILD SUCCEEDED

- [ ] **Step 4: Start server and launch app**

```bash
cd /Users/thompson/Desktop/game/neko-server && python -m neko.main &
```

Launch the app. Verify:
1. Open Settings → Models tab
2. See "ogkalu-comic-text-and-bubble-detector" listed as "Not Downloaded"
3. Click Download → progress shown → status changes to "Ready"
4. Close Settings → import a manga page → click Detect
5. Bounding boxes appear on the canvas

- [ ] **Step 5: Test Add Model flow**

1. In Settings → Models → click "+ Add Model"
2. Enter a test repo ID, filename, stage
3. Click Add → model appears in list
4. Close and verify it persists

- [ ] **Step 6: Commit any fixes**

```bash
cd /Users/thompson/Desktop/game
git add -A
git commit -m "fix: address issues found during smoke testing"
```
