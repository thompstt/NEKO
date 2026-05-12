# Resume-On-Restart Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the NEKO client and server resume exactly where they left off after server restart, client restart, or network interruption.

**Architecture:** Server filesystem (`~/.neko/sessions/`) is the durable source of truth via atomic per-stage writes; `scheduler.run_all` becomes idempotent by skipping stages whose artifact already exists; client autosaves a local mirror (`~/Library/Application Support/NEKO/workspace/`) and runs a reconcile-and-resume pass on every SSE connect.

**Tech Stack:** Python 3.11 + FastAPI + pytest (server). Swift 5 + SwiftUI + Observation framework (client). No new dependencies. Existing patterns: `os.replace` for atomic writes, `FileManager.replaceItemAt` on macOS.

**Spec reference:** `docs/superpowers/specs/2026-05-11-resume-on-restart-design.md`

---

## File Map

**Server**
- Create: `neko-server/neko/pipeline/_atomic.py` — atomic write helpers.
- Modify: `neko-server/neko/runtime/config.py` — add `sessions_dir`.
- Modify: `neko-server/neko/pipeline/session.py` — disk-backed `SessionManager`, `persist_stage`, `hydrate`, per-page locks.
- Modify: `neko-server/neko/pipeline/scheduler.py` — route persistence through `persist_stage`, resume-aware `run_all`.
- Modify: `neko-server/neko/api/pages.py` — `update_regions` uses `persist_stage`.
- Modify: `neko-server/neko/main.py` — pass `sessions_dir` and call `hydrate`.
- Test: `neko-server/tests/test_pipeline/_atomic_test.py` (atomic helpers).
- Test: `neko-server/tests/test_pipeline/test_session.py` — extend existing.
- Test: `neko-server/tests/test_pipeline/test_scheduler.py` — extend existing.
- Test: `neko-server/tests/test_api/test_pages.py` — extend existing.

**Client**
- Create: `NEKO/NEKO/Services/WorkspaceStore.swift` — autosave + image cache.
- Modify: `NEKO/NEKO/Client/EventStream.swift` — add `onConnect` callback.
- Modify: `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift` — wire store, reconcile, resume.

---

## Task 1: Server — Atomic write helpers

**Files:**
- Create: `neko-server/neko/pipeline/_atomic.py`
- Create: `neko-server/tests/test_pipeline/test_atomic.py`

- [ ] **Step 1: Write the failing tests**

Create `neko-server/tests/test_pipeline/test_atomic.py`:

```python
"""Tests for atomic write helpers."""
from __future__ import annotations

from pathlib import Path
import json

import numpy as np
import pytest

from neko.pipeline._atomic import atomic_write_bytes, atomic_write_json, atomic_save_npy, cleanup_tmp


def test_atomic_write_bytes_creates_file(tmp_path: Path):
    target = tmp_path / "out.bin"
    atomic_write_bytes(target, b"hello")
    assert target.read_bytes() == b"hello"
    assert not (tmp_path / "out.bin.tmp").exists()


def test_atomic_write_bytes_replaces_existing(tmp_path: Path):
    target = tmp_path / "out.bin"
    target.write_bytes(b"old")
    atomic_write_bytes(target, b"new")
    assert target.read_bytes() == b"new"


def test_atomic_write_json_roundtrip(tmp_path: Path):
    target = tmp_path / "data.json"
    atomic_write_json(target, {"a": 1, "b": [2, 3]})
    assert json.loads(target.read_text()) == {"a": 1, "b": [2, 3]}


def test_atomic_save_npy_roundtrip(tmp_path: Path):
    target = tmp_path / "mask.npy"
    arr = np.array([[1, 2], [3, 4]], dtype=np.uint8)
    atomic_save_npy(target, arr)
    loaded = np.load(target)
    assert np.array_equal(loaded, arr)


def test_cleanup_tmp_removes_orphan_tmp_files(tmp_path: Path):
    (tmp_path / "keep.bin").write_bytes(b"x")
    (tmp_path / "orphan.bin.tmp").write_bytes(b"y")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "nested.json.tmp").write_bytes(b"z")

    cleanup_tmp(tmp_path)

    assert (tmp_path / "keep.bin").exists()
    assert not (tmp_path / "orphan.bin.tmp").exists()
    assert not (sub / "nested.json.tmp").exists()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd neko-server && pytest tests/test_pipeline/test_atomic.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'neko.pipeline._atomic'`.

- [ ] **Step 3: Implement `_atomic.py`**

Create `neko-server/neko/pipeline/_atomic.py`:

```python
"""Atomic file write helpers used by SessionManager.

All writes go to ``<path>.tmp`` then ``os.replace`` into place so a crash
mid-write never leaves a half-written file at ``<path>``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import numpy as np


def _tmp_path(path: Path) -> Path:
    return path.with_name(path.name + ".tmp")


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write *data* to *path* atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_path(path)
    tmp.write_bytes(data)
    os.replace(tmp, path)


def atomic_write_json(path: Path, obj: Any) -> None:
    """Write JSON-encoded *obj* to *path* atomically."""
    atomic_write_bytes(path, json.dumps(obj, indent=2).encode("utf-8"))


def atomic_save_npy(path: Path, array: "np.ndarray") -> None:
    """Save a numpy array to *path* atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_path(path)
    np.save(str(tmp), array, allow_pickle=False)
    # np.save adds .npy if missing — be defensive.
    npy_tmp = tmp if tmp.exists() else tmp.with_name(tmp.name + ".npy")
    os.replace(npy_tmp, path)


def cleanup_tmp(root: Path) -> None:
    """Remove any orphan ``*.tmp`` files under *root* (recursive)."""
    if not root.exists():
        return
    for tmp in root.rglob("*.tmp"):
        try:
            tmp.unlink()
        except OSError:
            pass
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd neko-server && pytest tests/test_pipeline/test_atomic.py -v`
Expected: all 5 tests PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/pipeline/_atomic.py neko-server/tests/test_pipeline/test_atomic.py
git commit -m "feat(server): add atomic write helpers for session persistence"
```

---

## Task 2: Server — Add `sessions_dir` to ServerConfig

**Files:**
- Modify: `neko-server/neko/runtime/config.py:42-48` (Preferences section)
- Modify: `neko-server/neko/runtime/config.py:75-77` (TOML mapping)
- Modify: `neko-server/neko/runtime/config.py:110-123` (`save()` method)
- Modify: `neko-server/neko-config.toml`

There is no existing config test file for these fields, so we verify via a unit test on the config defaults.

- [ ] **Step 1: Write the failing test**

Create `neko-server/tests/test_runtime/test_config.py` if it does not exist, or append. Check first:

```bash
ls neko-server/tests/test_runtime/test_config.py 2>/dev/null || echo "missing"
```

If missing, create it. Otherwise add the test to it:

```python
"""Tests for ServerConfig defaults and TOML loading."""
from __future__ import annotations

from pathlib import Path
import tomli_w

from neko.runtime.config import ServerConfig


def test_sessions_dir_default():
    cfg = ServerConfig()
    assert cfg.sessions_dir == "~/.neko/sessions"


def test_sessions_dir_from_toml(tmp_path: Path):
    cfg_path = tmp_path / "neko.toml"
    with open(cfg_path, "wb") as f:
        tomli_w.dump({"sessions_dir": "/tmp/test-sessions"}, f)
    cfg = ServerConfig(config_path=cfg_path)
    assert cfg.sessions_dir == "/tmp/test-sessions"


def test_sessions_dir_saved_to_toml(tmp_path: Path):
    cfg_path = tmp_path / "neko.toml"
    cfg = ServerConfig(config_path=cfg_path)
    cfg.sessions_dir = "/custom/path"
    cfg.save()
    import tomli
    with open(cfg_path, "rb") as f:
        data = tomli.load(f)
    assert data["sessions_dir"] == "/custom/path"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd neko-server && pytest tests/test_runtime/test_config.py::test_sessions_dir_default -v`
Expected: FAIL with `AttributeError` or assertion error — field doesn't exist.

- [ ] **Step 3: Add the field**

In `neko-server/neko/runtime/config.py`, find the Preferences block (around line 44 with `model_cache_dir`) and add:

```python
    model_cache_dir: str = "~/.neko/models"
    sessions_dir: str = "~/.neko/sessions"
```

In the `_load_toml` classmethod, find the loop that maps flat TOML keys (around line 75):

```python
        # Map flat TOML keys into data (without overriding already-set values)
        for key in ("host", "port", "model_cache_dir", "sessions_dir"):
            if key in toml_data and key not in data:
                data[key] = toml_data[key]
```

In the `save()` method, in the `data` dict (around line 110), add the `sessions_dir` entry alongside `model_cache_dir`:

```python
        data: dict[str, Any] = {
            "host": self.host,
            "port": self.port,
            "model_cache_dir": self.model_cache_dir,
            "sessions_dir": self.sessions_dir,
            "active_providers": {
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd neko-server && pytest tests/test_runtime/test_config.py -v`
Expected: 3 PASS.

- [ ] **Step 5: Add to the default TOML**

In `neko-server/neko-config.toml`, add (near `model_cache_dir`):

```toml
sessions_dir = "~/.neko/sessions"
```

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/runtime/config.py neko-server/neko-config.toml neko-server/tests/test_runtime/test_config.py
git commit -m "feat(server): add sessions_dir configuration"
```

---

## Task 3: Server — `SessionManager.__init__` takes `sessions_dir`, `create()` persists

**Files:**
- Modify: `neko-server/neko/pipeline/session.py` — `SessionManager.__init__`, `create`, add `_session_dir` helper.
- Modify: `neko-server/tests/test_pipeline/test_session.py` — fixture passes `tmp_path`.
- Modify: `neko-server/tests/test_pipeline/test_scheduler.py` — fixture passes `tmp_path`.
- Modify: `neko-server/tests/test_api/conftest.py` — fixture passes `tmp_path` if it builds a `SessionManager`.

- [ ] **Step 1: Check existing call sites**

Run: `cd neko-server && grep -rn "SessionManager(" --include="*.py"`
Note every call site — they all need a path argument.

- [ ] **Step 2: Write the failing tests**

Append to `neko-server/tests/test_pipeline/test_session.py`:

```python
# ---------------------------------------------------------------------------
# Disk-backed create()
# ---------------------------------------------------------------------------

def test_create_writes_manifest_and_image(tmp_path, sample_image):
    mgr = SessionManager(tmp_path)
    session = mgr.create(sample_image)

    session_dir = tmp_path / session.id
    assert session_dir.is_dir()
    assert (session_dir / "image.png").read_bytes() == sample_image

    import json
    manifest = json.loads((session_dir / "manifest.json").read_text())
    assert manifest["version"] == 1
    assert manifest["id"] == session.id
    assert manifest["created_at"] == session.created_at.isoformat()
    assert manifest["stages"] == []
```

Update the existing `manager` fixture at the top of the file:

```python
@pytest.fixture
def manager(tmp_path):
    return SessionManager(tmp_path)
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `cd neko-server && pytest tests/test_pipeline/test_session.py::test_create_writes_manifest_and_image -v`
Expected: FAIL (TypeError: missing argument or AssertionError on the path).

- [ ] **Step 4: Implement**

In `neko-server/neko/pipeline/session.py`, replace the `SessionManager.__init__` and `create`:

```python
from neko.pipeline._atomic import atomic_write_bytes, atomic_write_json


class SessionManager:
    """Disk-backed store of PageSessions.

    The directory at ``sessions_dir`` is the source of truth; ``_sessions``
    is a write-through cache populated by ``hydrate()`` on startup and by
    ``create()`` / ``persist_stage()`` at runtime.
    """

    MANIFEST_VERSION = 1

    def __init__(self, sessions_dir: Path) -> None:
        self._sessions: dict[str, PageSession] = {}
        self._sessions_dir = Path(sessions_dir).expanduser()
        self._sessions_dir.mkdir(parents=True, exist_ok=True)

    def _session_dir(self, page_id: str) -> Path:
        return self._sessions_dir / page_id

    def _write_manifest(self, session: PageSession) -> None:
        manifest = {
            "version": self.MANIFEST_VERSION,
            "id": session.id,
            "created_at": session.created_at.isoformat(),
            "stages": [s.value for s in session.artifacts],
        }
        atomic_write_json(self._session_dir(session.id) / "manifest.json", manifest)

    def create(self, image: bytes) -> PageSession:
        session = PageSession(image)
        session_dir = self._session_dir(session.id)
        session_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(session_dir / "image.png", image)
        self._write_manifest(session)
        self._sessions[session.id] = session
        return session
```

Leave `get`, `delete`, `list`, `save`, `load` for later tasks.

- [ ] **Step 5: Update every call site to pass `tmp_path`**

In `neko-server/tests/test_pipeline/test_session.py`, the `manager` fixture is already updated. Also confirm the existing save/load tests still pass — they use the same fixture.

In `neko-server/tests/test_pipeline/test_scheduler.py`, update line 33-35:

```python
@pytest.fixture
def session_manager(tmp_path):
    return SessionManager(tmp_path)
```

Check `neko-server/tests/test_api/conftest.py` for any `SessionManager()` call and update similarly. If the API tests build their own app, they probably flow through `create_app()`; Task 7 wires that. For now, search:

```bash
grep -n "SessionManager" neko-server/tests/test_api/conftest.py
```

If present, add `tmp_path` and pass it. If absent, skip — the app factory will be updated in Task 7.

In `neko-server/neko/main.py:68`, update:

```python
        sessions = SessionManager(Path(config.sessions_dir).expanduser())
```

- [ ] **Step 6: Run all session + scheduler tests**

Run: `cd neko-server && pytest tests/test_pipeline/ -v`
Expected: existing tests still PASS, plus the new `test_create_writes_manifest_and_image` PASSES.

- [ ] **Step 7: Commit**

```bash
git add neko-server/neko/pipeline/session.py \
        neko-server/tests/test_pipeline/test_session.py \
        neko-server/tests/test_pipeline/test_scheduler.py \
        neko-server/neko/main.py
# include test_api/conftest.py if you modified it
git commit -m "feat(server): disk-backed SessionManager — persist image+manifest on create"
```

---

## Task 4: Server — `SessionManager.persist_stage` with per-page lock

**Files:**
- Modify: `neko-server/neko/pipeline/session.py`
- Modify: `neko-server/tests/test_pipeline/test_session.py`

- [ ] **Step 1: Write failing tests**

Append to `neko-server/tests/test_pipeline/test_session.py`:

```python
# ---------------------------------------------------------------------------
# persist_stage
# ---------------------------------------------------------------------------

import asyncio


def test_persist_stage_ocr_writes_json(tmp_path, sample_image, sample_region):
    mgr = SessionManager(tmp_path)
    session = mgr.create(sample_image)
    texts = [RecognizedText(region=sample_region, text="hi", confidence=0.9)]

    asyncio.run(mgr.persist_stage(session.id, PipelineStage.OCR, texts))

    # In-memory updated
    assert session.artifacts[PipelineStage.OCR] == texts
    # File written
    assert (tmp_path / session.id / "ocr.json").exists()
    # Manifest reflects new stage
    import json
    manifest = json.loads((tmp_path / session.id / "manifest.json").read_text())
    assert "ocr" in manifest["stages"]


def test_persist_stage_detect_writes_mask(tmp_path, sample_image, sample_detection):
    mgr = SessionManager(tmp_path)
    session = mgr.create(sample_image)

    asyncio.run(mgr.persist_stage(session.id, PipelineStage.DETECT, sample_detection))

    assert (tmp_path / session.id / "detect.json").exists()
    assert (tmp_path / session.id / "detect_mask.npy").exists()


def test_persist_stage_inpaint_writes_png(tmp_path, sample_image):
    mgr = SessionManager(tmp_path)
    session = mgr.create(sample_image)

    asyncio.run(mgr.persist_stage(session.id, PipelineStage.INPAINT, b"\x89PNG_fake"))
    assert (tmp_path / session.id / "inpaint.png").read_bytes() == b"\x89PNG_fake"


def test_persist_stage_unknown_page_raises(tmp_path):
    mgr = SessionManager(tmp_path)
    with pytest.raises(KeyError):
        asyncio.run(mgr.persist_stage("nope", PipelineStage.DETECT, None))


@pytest.mark.asyncio
async def test_persist_stage_serializes_concurrent_writes(tmp_path, sample_image, sample_region):
    """Two concurrent persists on the same page each succeed and produce a consistent manifest."""
    mgr = SessionManager(tmp_path)
    session = mgr.create(sample_image)

    detection = DetectionResult(
        regions=[sample_region], mask=None, metadata={}
    )
    texts = [RecognizedText(region=sample_region, text="x", confidence=0.5)]

    await asyncio.gather(
        mgr.persist_stage(session.id, PipelineStage.DETECT, detection),
        # OCR depends on DETECT in real flow but the persist_stage API does
        # not enforce dependencies — that's the scheduler's job.
        mgr.persist_stage(session.id, PipelineStage.OCR, texts),
    )

    import json
    manifest = json.loads((tmp_path / session.id / "manifest.json").read_text())
    stages = set(manifest["stages"])
    assert stages == {"detect", "ocr"}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd neko-server && pytest tests/test_pipeline/test_session.py -k persist_stage -v`
Expected: FAIL with AttributeError — `persist_stage` doesn't exist.

- [ ] **Step 3: Implement `persist_stage` and per-page lock**

In `neko-server/neko/pipeline/session.py`, modify `SessionManager.__init__` to add the lock map, and add `persist_stage`:

```python
    def __init__(self, sessions_dir: Path) -> None:
        self._sessions: dict[str, PageSession] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._sessions_dir = Path(sessions_dir).expanduser()
        self._sessions_dir.mkdir(parents=True, exist_ok=True)

    def _lock_for(self, page_id: str) -> asyncio.Lock:
        lock = self._locks.get(page_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[page_id] = lock
        return lock

    async def persist_stage(
        self,
        page_id: str,
        stage: PipelineStage,
        artifact: Any,
    ) -> None:
        """Atomically write *stage*'s artifact to disk and update in-memory state."""
        session = self.get(page_id)  # raises KeyError on miss
        async with self._lock_for(page_id):
            session_dir = self._session_dir(page_id)
            session_dir.mkdir(parents=True, exist_ok=True)
            filename, raw = _serialize_stage(stage, artifact)
            atomic_write_bytes(session_dir / filename, raw)

            # Mask side-car for DETECT
            if stage == PipelineStage.DETECT and isinstance(artifact, DetectionResult):
                if artifact.mask is not None:
                    atomic_save_npy(session_dir / "detect_mask.npy", artifact.mask)

            session.artifacts[stage] = artifact
            self._write_manifest(session)
```

Add the imports at the top:

```python
import asyncio
from neko.pipeline._atomic import (
    atomic_write_bytes,
    atomic_write_json,
    atomic_save_npy,
)
```

- [ ] **Step 4: Run the tests**

Run: `cd neko-server && pytest tests/test_pipeline/test_session.py -k persist_stage -v`
Expected: all 5 PASS.

- [ ] **Step 5: Run the full session test file to confirm nothing else broke**

Run: `cd neko-server && pytest tests/test_pipeline/test_session.py -v`
Expected: all tests PASS.

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/pipeline/session.py neko-server/tests/test_pipeline/test_session.py
git commit -m "feat(server): add SessionManager.persist_stage with per-page lock"
```

---

## Task 5: Server — `SessionManager.delete` removes the directory

**Files:**
- Modify: `neko-server/neko/pipeline/session.py`
- Modify: `neko-server/tests/test_pipeline/test_session.py`

- [ ] **Step 1: Write the failing test**

Append to `test_session.py`:

```python
def test_delete_removes_directory(tmp_path, sample_image):
    mgr = SessionManager(tmp_path)
    session = mgr.create(sample_image)
    session_dir = tmp_path / session.id
    assert session_dir.exists()

    mgr.delete(session.id)
    assert not session_dir.exists()
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd neko-server && pytest tests/test_pipeline/test_session.py::test_delete_removes_directory -v`
Expected: FAIL — the directory still exists.

- [ ] **Step 3: Update `delete`**

In `neko-server/neko/pipeline/session.py`, replace the existing `delete` method:

```python
    def delete(self, page_id: str) -> None:
        """Delete a session, its lock, and its on-disk directory."""
        if page_id not in self._sessions:
            raise KeyError(f"Session '{page_id}' not found")
        del self._sessions[page_id]
        self._locks.pop(page_id, None)
        import shutil
        session_dir = self._session_dir(page_id)
        if session_dir.exists():
            shutil.rmtree(session_dir)
```

- [ ] **Step 4: Run the test and the full session suite**

Run: `cd neko-server && pytest tests/test_pipeline/test_session.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/pipeline/session.py neko-server/tests/test_pipeline/test_session.py
git commit -m "feat(server): SessionManager.delete also removes the on-disk directory"
```

---

## Task 6: Server — `SessionManager.hydrate`

**Files:**
- Modify: `neko-server/neko/pipeline/session.py`
- Modify: `neko-server/tests/test_pipeline/test_session.py`

- [ ] **Step 1: Write failing tests**

Append to `test_session.py`:

```python
# ---------------------------------------------------------------------------
# hydrate
# ---------------------------------------------------------------------------

def test_hydrate_empty_directory(tmp_path):
    mgr = SessionManager(tmp_path)
    mgr.hydrate()
    assert mgr.list() == []


def test_hydrate_restores_session_with_image_only(tmp_path, sample_image):
    # Manager A creates + persists
    mgr_a = SessionManager(tmp_path)
    session = mgr_a.create(sample_image)

    # Manager B starts cold and hydrates
    mgr_b = SessionManager(tmp_path)
    mgr_b.hydrate()

    restored = mgr_b.get(session.id)
    assert restored.id == session.id
    assert restored.image == sample_image
    assert restored.completed_stages == []


def test_hydrate_restores_session_with_artifacts(tmp_path, sample_image, sample_detection, sample_region):
    mgr_a = SessionManager(tmp_path)
    session = mgr_a.create(sample_image)
    asyncio.run(mgr_a.persist_stage(session.id, PipelineStage.DETECT, sample_detection))
    asyncio.run(mgr_a.persist_stage(
        session.id,
        PipelineStage.OCR,
        [RecognizedText(region=sample_region, text="hi", confidence=0.9)],
    ))

    mgr_b = SessionManager(tmp_path)
    mgr_b.hydrate()

    restored = mgr_b.get(session.id)
    assert PipelineStage.DETECT in restored.artifacts
    assert PipelineStage.OCR in restored.artifacts
    assert np.array_equal(restored.bubble_mask, sample_detection.mask)


def test_hydrate_skips_bad_session(tmp_path, sample_image):
    # Good session
    mgr_a = SessionManager(tmp_path)
    good = mgr_a.create(sample_image)

    # Bad session — manifest is corrupt
    bad_dir = tmp_path / "corrupt-id"
    bad_dir.mkdir()
    (bad_dir / "manifest.json").write_text("{not valid json")

    mgr_b = SessionManager(tmp_path)
    mgr_b.hydrate()

    assert mgr_b.get(good.id).id == good.id
    with pytest.raises(KeyError):
        mgr_b.get("corrupt-id")


def test_hydrate_removes_orphan_tmp_files(tmp_path, sample_image):
    mgr_a = SessionManager(tmp_path)
    session = mgr_a.create(sample_image)
    orphan = tmp_path / session.id / "ocr.json.tmp"
    orphan.write_bytes(b"junk")

    mgr_b = SessionManager(tmp_path)
    mgr_b.hydrate()

    assert not orphan.exists()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd neko-server && pytest tests/test_pipeline/test_session.py -k hydrate -v`
Expected: FAIL — `hydrate` does not exist.

- [ ] **Step 3: Implement `hydrate`**

In `neko-server/neko/pipeline/session.py`, add to the bottom of `SessionManager`:

```python
    def hydrate(self) -> None:
        """Scan the sessions directory and rebuild ``self._sessions``.

        Best-effort per directory: a corrupt manifest logs a warning and is
        skipped. Orphan ``*.tmp`` files left over from a crash mid-write
        are removed.
        """
        import logging
        from neko.pipeline._atomic import cleanup_tmp

        log = logging.getLogger(__name__)
        cleanup_tmp(self._sessions_dir)

        if not self._sessions_dir.exists():
            return

        for entry in sorted(self._sessions_dir.iterdir()):
            if not entry.is_dir():
                continue
            try:
                session = self._load_one(entry)
            except Exception as exc:
                log.warning("Skipping corrupt session at %s: %s", entry, exc)
                continue
            self._sessions[session.id] = session

    def _load_one(self, session_dir: Path) -> PageSession:
        """Load a single session from *session_dir* using its manifest."""
        manifest = json.loads((session_dir / "manifest.json").read_text())
        if manifest.get("version") != self.MANIFEST_VERSION:
            raise ValueError(
                f"Unsupported manifest version: {manifest.get('version')}"
            )

        image = (session_dir / "image.png").read_bytes()
        session = PageSession(image)
        # Restore identity and timestamp.
        session.id = manifest["id"]
        session.created_at = datetime.fromisoformat(manifest["created_at"])

        for stage_value in manifest.get("stages", []):
            stage = PipelineStage(stage_value)
            filename = _STAGE_FILE[stage]
            raw = (session_dir / filename).read_bytes()
            artifact = _deserialize_stage(stage, raw)
            if stage == PipelineStage.DETECT:
                mask = _load_mask(session_dir)
                artifact = DetectionResult(
                    regions=artifact.regions,
                    mask=mask,
                    metadata=artifact.metadata,
                )
            session.artifacts[stage] = artifact
        return session
```

- [ ] **Step 4: Run the tests**

Run: `cd neko-server && pytest tests/test_pipeline/test_session.py -k hydrate -v`
Expected: all 5 PASS.

- [ ] **Step 5: Run the full session suite**

Run: `cd neko-server && pytest tests/test_pipeline/test_session.py -v`
Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/pipeline/session.py neko-server/tests/test_pipeline/test_session.py
git commit -m "feat(server): SessionManager.hydrate restores sessions from disk on startup"
```

---

## Task 7: Server — Wire `hydrate` into app lifespan

**Files:**
- Modify: `neko-server/neko/main.py:68` (already updated to pass `sessions_dir` in Task 3)
- Modify: `neko-server/tests/test_api/conftest.py` (if needed)

- [ ] **Step 1: Verify the lifespan currently does not call hydrate**

Run: `grep -n "hydrate" neko-server/neko/main.py`
Expected: no matches.

- [ ] **Step 2: Add the hydrate call**

In `neko-server/neko/main.py`, after the line that creates `sessions = SessionManager(...)` (around line 68), insert:

```python
        sessions = SessionManager(Path(config.sessions_dir).expanduser())
        sessions.hydrate()
```

- [ ] **Step 3: Write an integration test**

Add to `neko-server/tests/test_integration.py` (append at bottom):

```python
def test_uploaded_page_survives_app_restart(tmp_path):
    """An uploaded page is visible after the app is rebuilt with the same sessions_dir."""
    from fastapi.testclient import TestClient
    from neko.main import create_app
    import tomli_w

    config_path = tmp_path / "neko.toml"
    with open(config_path, "wb") as f:
        tomli_w.dump({"sessions_dir": str(tmp_path)}, f)

    app1 = create_app(config_path=config_path)
    with TestClient(app1) as client:
        resp = client.post("/pages", files={"file": ("p.png", b"\x89PNG_x", "image/png")})
        assert resp.status_code == 201
        page_id = resp.json()["page_id"]

    # Second app over the same sessions_dir
    app2 = create_app(config_path=config_path)
    with TestClient(app2) as client:
        resp = client.get(f"/pages/{page_id}")
        assert resp.status_code == 200
        assert resp.json()["page_id"] == page_id
```

- [ ] **Step 4: Run the integration test**

Run: `cd neko-server && pytest tests/test_integration.py::test_uploaded_page_survives_app_restart -v`
Expected: PASS.

- [ ] **Step 5: Run the entire test suite**

Run: `cd neko-server && pytest -v`
Expected: all PASS. Investigate and fix any breakage in `test_api/` caused by the new `sessions_dir` requirement — likely missing `config_path` setup in their fixtures. Pass a `tmp_path`-rooted sessions dir into whatever fixture builds the app.

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/main.py neko-server/tests/test_integration.py
# include any test_api conftest fixes
git commit -m "feat(server): hydrate sessions from disk on app startup"
```

---

## Task 8: Server — Scheduler routes persistence through `persist_stage`

**Files:**
- Modify: `neko-server/neko/pipeline/scheduler.py:114-151` (`run_stage`)
- Modify: `neko-server/tests/test_pipeline/test_scheduler.py`

- [ ] **Step 1: Write the failing test**

Append to `neko-server/tests/test_pipeline/test_scheduler.py`:

```python
@pytest.mark.asyncio
async def test_run_stage_persists_artifact_to_disk(
    tmp_path, registry, mock_detector,
):
    """After run_stage, the artifact file exists on disk in the session directory."""
    registry.register(mock_detector)
    registry.set_active(PipelineStage.DETECT, "mock-detector")
    sm = SessionManager(tmp_path)
    sched = PipelineScheduler(registry, sm)

    session = sm.create(make_image())
    await sched.run_stage(session.id, PipelineStage.DETECT)

    assert (tmp_path / session.id / "detect.json").exists()
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd neko-server && pytest tests/test_pipeline/test_scheduler.py::test_run_stage_persists_artifact_to_disk -v`
Expected: FAIL — no file written; the current scheduler only writes to `session.artifacts`.

- [ ] **Step 3: Update the scheduler**

In `neko-server/neko/pipeline/scheduler.py`, find `run_stage` (around line 114). Replace the final assignment block:

```python
        async with semaphore:
            result = await self._dispatch(stage, session)

        await self._sessions.persist_stage(page_id, stage, result)
        return result
```

(Remove the old `session.artifacts[stage] = result` line; `persist_stage` does that as part of its work.)

- [ ] **Step 4: Run the test and the full scheduler suite**

Run: `cd neko-server && pytest tests/test_pipeline/test_scheduler.py -v`
Expected: all PASS. The existing `test_run_all_completes_all_stages` test should still pass — its assertions hit `session.artifacts`, which `persist_stage` still updates.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/pipeline/scheduler.py neko-server/tests/test_pipeline/test_scheduler.py
git commit -m "feat(server): scheduler persists stage artifacts via SessionManager.persist_stage"
```

---

## Task 9: Server — `run_all` skips already-completed stages

**Files:**
- Modify: `neko-server/neko/pipeline/scheduler.py:153-160` (`run_all`)
- Modify: `neko-server/tests/test_pipeline/test_scheduler.py`

- [ ] **Step 1: Write the failing test**

Append to `test_scheduler.py`:

```python
@pytest.mark.asyncio
async def test_run_all_skips_completed_stages(
    tmp_path, registry, event_bus,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    """When some stages already have artifacts, run_all dispatches only the missing ones."""
    _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)
    sm = SessionManager(tmp_path)
    sched = PipelineScheduler(registry, sm)

    session = sm.create(make_image())

    # Pre-populate DETECT and OCR by running them once.
    await sched.run_stage(session.id, PipelineStage.DETECT)
    await sched.run_stage(session.id, PipelineStage.OCR)

    # Wrap providers to count calls.
    detect_calls = 0
    ocr_calls = 0
    original_detect = mock_detector.detect
    original_ocr = mock_ocr.recognize

    async def counting_detect(image):
        nonlocal detect_calls
        detect_calls += 1
        return await original_detect(image)

    async def counting_ocr(image, regions):
        nonlocal ocr_calls
        ocr_calls += 1
        return await original_ocr(image, regions)

    mock_detector.detect = counting_detect
    mock_ocr.recognize = counting_ocr

    await sched.run_all(session.id)

    # DETECT and OCR should NOT have been re-dispatched.
    assert detect_calls == 0
    assert ocr_calls == 0
    # All stages present after run_all.
    for stage in STAGE_ORDER:
        assert stage in session.artifacts
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd neko-server && pytest tests/test_pipeline/test_scheduler.py::test_run_all_skips_completed_stages -v`
Expected: FAIL — DETECT and OCR are dispatched again.

- [ ] **Step 3: Update `run_all`**

In `neko-server/neko/pipeline/scheduler.py`, replace the existing `run_all` method:

```python
    async def run_all(
        self,
        page_id: str,
        progress: StageProgressCallback | None = None,
    ) -> None:
        """Execute all pipeline stages in dependency order.

        Stages whose artifact already exists in the session are skipped.
        This makes ``run_all`` idempotent — safe to call repeatedly to
        resume a partially completed page.
        """
        session = self._sessions.get(page_id)
        for stage in STAGE_ORDER:
            if stage in session.artifacts:
                continue
            await self.run_stage(page_id, stage, progress)
```

- [ ] **Step 4: Run the test and the full scheduler suite**

Run: `cd neko-server && pytest tests/test_pipeline/test_scheduler.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/pipeline/scheduler.py neko-server/tests/test_pipeline/test_scheduler.py
git commit -m "feat(server): run_all skips already-completed stages for idempotent resume"
```

---

## Task 10: Server — `update_regions` persists DETECT artifact

**Files:**
- Modify: `neko-server/neko/api/pages.py:125-159` (`update_regions`)
- Modify: `neko-server/tests/test_api/test_pages.py`

- [ ] **Step 1: Write the failing test**

Append to `neko-server/tests/test_api/test_pages.py`:

```python
def test_update_regions_persists_to_disk(client_factory, tmp_path):
    """Manual region edits survive a session-manager restart."""
    # client_factory should build a fresh app pointing at tmp_path as sessions_dir.
    # (If the existing conftest does not provide this, look at how test_pages.py
    # already builds its client — adapt accordingly.)
    client = client_factory(sessions_dir=tmp_path)

    resp = client.post("/pages", files={"file": ("p.png", b"\x89PNGfake", "image/png")})
    page_id = resp.json()["page_id"]

    payload = {
        "regions": [{
            "bounding_box": [1.0, 2.0, 3.0, 4.0],
            "contour_points": [],
            "region_type": "sfx",
            "block_type": "text",
            "confidence": 1.0,
        }]
    }
    resp = client.put(f"/pages/{page_id}/regions", json=payload)
    assert resp.status_code == 200

    # File exists on disk.
    assert (tmp_path / page_id / "detect.json").exists()
```

If `test_pages.py` doesn't already use a `client_factory` pattern, look at the existing fixtures and add a fixture that takes `sessions_dir`:

```python
@pytest.fixture
def client_factory(tmp_path):
    from fastapi.testclient import TestClient
    from neko.main import create_app
    import tomli_w

    def _make(sessions_dir):
        cfg = tmp_path / "neko.toml"
        with open(cfg, "wb") as f:
            tomli_w.dump({"sessions_dir": str(sessions_dir)}, f)
        return TestClient(create_app(config_path=cfg))

    return _make
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd neko-server && pytest tests/test_api/test_pages.py::test_update_regions_persists_to_disk -v`
Expected: FAIL — `detect.json` is not written; only in-memory state was mutated.

- [ ] **Step 3: Update `update_regions`**

In `neko-server/neko/api/pages.py:125-159`, replace the body. The route should be `async` (it already is) and `await` the new persistence:

```python
@pages_router.put("/{page_id}/regions")
async def update_regions(
    page_id: str,
    request: Request,
    sessions: SessionManager = Depends(get_sessions),
):
    """Push client-side manual regions into the session's detection result."""
    try:
        session = sessions.get(page_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Page '{page_id}' not found")

    body = await request.json()
    raw_regions = body.get("regions", [])

    from neko.core.models import TextRegion, DetectionResult

    regions = [TextRegion(**r) for r in raw_regions]

    existing = session.artifacts.get(PipelineStage.DETECT)
    if existing is not None:
        merged = DetectionResult(
            regions=list(existing.regions) + regions,
            mask=existing.mask,
            metadata={**existing.metadata, "manual_count": len(regions)},
        )
    else:
        merged = DetectionResult(
            regions=regions,
            mask=None,
            metadata={"manual_count": len(regions)},
        )

    await sessions.persist_stage(page_id, PipelineStage.DETECT, merged)
    return {"count": len(regions)}
```

- [ ] **Step 4: Run the test**

Run: `cd neko-server && pytest tests/test_api/test_pages.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/api/pages.py neko-server/tests/test_api/test_pages.py
git commit -m "feat(server): update_regions persists detection artifact through SessionManager"
```

---

## Task 11: Server — Full test suite green

- [ ] **Step 1: Run everything**

Run: `cd neko-server && pytest -v`
Expected: every test passes. If any fixture in `test_api/conftest.py` or elsewhere still constructs `SessionManager()` with no args, fix it to use a `tmp_path`-derived directory.

- [ ] **Step 2: Run the server manually for sanity**

```bash
cd neko-server && python -m neko.main &
SERVER_PID=$!
sleep 2
curl -fsS http://127.0.0.1:8080/health
kill $SERVER_PID
```

Expected: `{"status": "ok", ...}` response, no tracebacks in the server log.

- [ ] **Step 3: Commit** (only if there were post-merge fixups)

```bash
git status
# If there are stray fixups:
git add -p
git commit -m "fix(server): align test fixtures with SessionManager(sessions_dir) signature"
```

---

## Task 12: Client — `WorkspaceStore` service

**Files:**
- Create: `NEKO/NEKO/Services/WorkspaceStore.swift`

There is no XCTest target in the current Xcode project. We will design `WorkspaceStore` so it can be unit-tested if a target is added later, and verify it now via a small in-app smoke routine plus a compile check.

- [ ] **Step 1: Define the on-disk schema first**

The schema is set by the spec; restate it here as a Swift comment block. Create `NEKO/NEKO/Services/WorkspaceStore.swift`:

```swift
import Foundation
import CoreGraphics
import ImageIO

// On-disk layout:
//   ~/Library/Application Support/NEKO/workspace/
//     workspace.json
//     pages/<serverPageId>/
//       original.png
//       detect.json
//       ocr.json
//       translate.json
//       inpaint.png
//       render.png

struct WorkspaceManifest: Codable {
    var version: Int
    var pages: [WorkspacePageRecord]
}

struct WorkspacePageRecord: Codable {
    var serverPageId: String
    var order: Int
    var status: String
    var completedStages: [String]
}

enum WorkspaceStoreError: Error {
    case rootUnavailable
    case imageEncodingFailed
}

final class WorkspaceStore {
    static let manifestVersion = 1
    static let manifestFilename = "workspace.json"

    private let rootURL: URL
    private let fileManager: FileManager
    private let queue = DispatchQueue(label: "com.neko.WorkspaceStore", qos: .utility)

    init(rootURL: URL? = nil, fileManager: FileManager = .default) throws {
        if let provided = rootURL {
            self.rootURL = provided
        } else {
            let appSupport = try fileManager.url(
                for: .applicationSupportDirectory,
                in: .userDomainMask,
                appropriateFor: nil,
                create: true
            )
            self.rootURL = appSupport
                .appendingPathComponent("NEKO", isDirectory: true)
                .appendingPathComponent("workspace", isDirectory: true)
        }
        self.fileManager = fileManager
        try fileManager.createDirectory(at: self.rootURL, withIntermediateDirectories: true)
        try fileManager.createDirectory(at: pagesDir, withIntermediateDirectories: true)
    }

    var manifestURL: URL { rootURL.appendingPathComponent(Self.manifestFilename) }
    var pagesDir: URL { rootURL.appendingPathComponent("pages", isDirectory: true) }

    func pageDir(for serverPageId: String) -> URL {
        pagesDir.appendingPathComponent(serverPageId, isDirectory: true)
    }

    // MARK: - Load

    /// Returns the manifest plus reconstructed pages with cached images.
    func load() throws -> [MangaPage] {
        guard fileManager.fileExists(atPath: manifestURL.path) else { return [] }
        let data = try Data(contentsOf: manifestURL)
        let manifest = try JSONDecoder().decode(WorkspaceManifest.self, from: data)
        guard manifest.version == Self.manifestVersion else {
            NSLog("[WorkspaceStore] manifest version mismatch (%d); ignoring", manifest.version)
            return []
        }

        let sorted = manifest.pages.sorted { $0.order < $1.order }
        var result: [MangaPage] = []
        for record in sorted {
            guard let page = try? reconstructPage(record) else { continue }
            result.append(page)
        }
        return result
    }

    private func reconstructPage(_ record: WorkspacePageRecord) throws -> MangaPage {
        let dir = pageDir(for: record.serverPageId)
        let originalURL = dir.appendingPathComponent("original.png")
        guard let original = loadCGImage(at: originalURL) else {
            throw WorkspaceStoreError.imageEncodingFailed
        }
        let cleaned = loadCGImage(at: dir.appendingPathComponent("inpaint.png"))
        let final = loadCGImage(at: dir.appendingPathComponent("render.png"))

        let status: PageStatus
        switch record.status {
        case "pending": status = .pending
        case "uploading": status = .uploading
        case "in_progress": status = .inProgress
        case "translated": status = .translated
        default: status = .pending
        }

        var page = MangaPage(serverPageId: record.serverPageId, image: original, status: status)
        page.completedStages = Set(record.completedStages)
        page.cleanedImage = cleaned
        page.finalImage = final

        // Cached artifact JSON files (best-effort decode)
        page.regions = decodeJSONArray(at: dir.appendingPathComponent("detect.json"), key: "regions")
        page.recognizedTexts = decodeJSONList(at: dir.appendingPathComponent("ocr.json"))
        page.translatedTexts = decodeJSONList(at: dir.appendingPathComponent("translate.json"))

        return page
    }

    // MARK: - Upsert / cache

    func upsertPage(_ page: MangaPage, order: Int) throws {
        try queue.sync {
            let dir = pageDir(for: page.serverPageId)
            try fileManager.createDirectory(at: dir, withIntermediateDirectories: true)

            let originalURL = dir.appendingPathComponent("original.png")
            if !fileManager.fileExists(atPath: originalURL.path) {
                try writeAtomicPNG(page.image, to: originalURL)
            }
            if let cleaned = page.cleanedImage {
                try writeAtomicPNG(cleaned, to: dir.appendingPathComponent("inpaint.png"))
            }
            if let final = page.finalImage {
                try writeAtomicPNG(final, to: dir.appendingPathComponent("render.png"))
            }

            try rewriteManifest { manifest in
                let record = WorkspacePageRecord(
                    serverPageId: page.serverPageId,
                    order: order,
                    status: statusString(page.status),
                    completedStages: Array(page.completedStages).sorted()
                )
                if let index = manifest.pages.firstIndex(where: { $0.serverPageId == page.serverPageId }) {
                    manifest.pages[index] = record
                } else {
                    manifest.pages.append(record)
                }
            }
        }
    }

    func cacheArtifact(serverPageId: String, stage: String, data: Data) throws {
        try queue.sync {
            let dir = pageDir(for: serverPageId)
            try fileManager.createDirectory(at: dir, withIntermediateDirectories: true)
            let filename: String
            switch stage {
            case "detect": filename = "detect.json"
            case "ocr": filename = "ocr.json"
            case "translate": filename = "translate.json"
            case "inpaint": filename = "inpaint.png"
            case "render": filename = "render.png"
            default: return
            }
            try writeAtomic(data, to: dir.appendingPathComponent(filename))
        }
    }

    func removePage(_ serverPageId: String) throws {
        try queue.sync {
            let dir = pageDir(for: serverPageId)
            if fileManager.fileExists(atPath: dir.path) {
                try fileManager.removeItem(at: dir)
            }
            try rewriteManifest { manifest in
                manifest.pages.removeAll { $0.serverPageId == serverPageId }
            }
        }
    }

    // MARK: - Helpers

    private func rewriteManifest(_ mutate: (inout WorkspaceManifest) -> Void) throws {
        var manifest: WorkspaceManifest
        if fileManager.fileExists(atPath: manifestURL.path),
           let data = try? Data(contentsOf: manifestURL),
           let existing = try? JSONDecoder().decode(WorkspaceManifest.self, from: data) {
            manifest = existing
        } else {
            manifest = WorkspaceManifest(version: Self.manifestVersion, pages: [])
        }
        mutate(&manifest)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let data = try encoder.encode(manifest)
        try writeAtomic(data, to: manifestURL)
    }

    private func writeAtomic(_ data: Data, to url: URL) throws {
        try data.write(to: url, options: .atomic)
    }

    private func writeAtomicPNG(_ image: CGImage, to url: URL) throws {
        let tmp = url.appendingPathExtension("tmp")
        guard let dest = CGImageDestinationCreateWithURL(tmp as CFURL, "public.png" as CFString, 1, nil) else {
            throw WorkspaceStoreError.imageEncodingFailed
        }
        CGImageDestinationAddImage(dest, image, nil)
        guard CGImageDestinationFinalize(dest) else {
            throw WorkspaceStoreError.imageEncodingFailed
        }
        _ = try fileManager.replaceItemAt(url, withItemAt: tmp)
    }

    private func loadCGImage(at url: URL) -> CGImage? {
        guard fileManager.fileExists(atPath: url.path),
              let provider = CGDataProvider(url: url as CFURL) else { return nil }
        return CGImage(
            pngDataProviderSource: provider,
            decode: nil, shouldInterpolate: true, intent: .defaultIntent
        )
    }

    private func statusString(_ status: PageStatus) -> String {
        switch status {
        case .pending: return "pending"
        case .uploading: return "uploading"
        case .inProgress: return "in_progress"
        case .translated: return "translated"
        }
    }

    private func decodeJSONArray(at url: URL, key: String) -> [ServerTextRegion] {
        guard let data = try? Data(contentsOf: url),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let raw = json[key] as? [Any] else { return [] }
        let payload = try? JSONSerialization.data(withJSONObject: raw)
        guard let payload else { return [] }
        return (try? JSONDecoder().decode([ServerTextRegion].self, from: payload)) ?? []
    }

    private func decodeJSONList<T: Decodable>(at url: URL) -> [T] {
        guard let data = try? Data(contentsOf: url) else { return [] }
        return (try? JSONDecoder().decode([T].self, from: data)) ?? []
    }
}
```

- [ ] **Step 2: Verify it compiles**

Open `NEKO/NEKO.xcodeproj`, build target `NEKO` (⌘B).
Expected: successful build with no warnings related to `WorkspaceStore`.

If the file is not picked up by the project automatically, add it manually: in Xcode → File → Add Files to "NEKO" → select `Services/WorkspaceStore.swift` → confirm membership in the `NEKO` app target.

- [ ] **Step 3: Commit**

```bash
git add NEKO/NEKO/Services/WorkspaceStore.swift NEKO/NEKO.xcodeproj/project.pbxproj
git commit -m "feat(client): add WorkspaceStore for autosaved local workspace mirror"
```

---

## Task 13: Client — `EventStream.onConnect` callback

**Files:**
- Modify: `NEKO/NEKO/Client/EventStream.swift`

- [ ] **Step 1: Add the callback**

In `NEKO/NEKO/Client/EventStream.swift`, change the class to expose `onConnect`. Update lines 14-24:

```swift
@Observable
final class EventStream {
    var isConnected = false
    var onConnect: (() -> Void)?

    private let connection: ServerConnection
    private var streamTask: Task<Void, Never>?
    private var continuation: AsyncStream<ServerEvent>.Continuation?

    init(connection: ServerConnection) {
        self.connection = connection
    }
```

Then, in `openStream` (around line 70), after `await MainActor.run { self.isConnected = true }`, fire the callback:

```swift
        await MainActor.run {
            self.isConnected = true
            self.onConnect?()
        }
```

- [ ] **Step 2: Verify it compiles**

In Xcode build the project (⌘B).
Expected: success.

- [ ] **Step 3: Commit**

```bash
git add NEKO/NEKO/Client/EventStream.swift
git commit -m "feat(client): EventStream fires onConnect callback after SSE handshake"
```

---

## Task 14: Client — `WorkspaceViewModel` autosaves + loads from disk

**Files:**
- Modify: `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift`

- [ ] **Step 1: Inject `WorkspaceStore`**

At the top of `WorkspaceViewModel.swift`, after the existing properties, add:

```swift
    let store: WorkspaceStore?
```

Update the initializer:

```swift
    init(client: NEKOClient, eventStream: EventStream, store: WorkspaceStore? = nil) {
        self.client = client
        self.eventStream = eventStream
        self.store = store ?? (try? WorkspaceStore())
    }
```

- [ ] **Step 2: Add `loadFromDisk` and call from `start`**

Add a new method:

```swift
    func loadFromDisk() {
        guard let store else { return }
        do {
            let restored = try store.load()
            pages = restored
            if !pages.isEmpty, selectedPageIndex == nil {
                selectedPageIndex = 0
            }
        } catch {
            NSLog("[WorkspaceViewModel] load failed: \(error)")
        }
    }
```

Update `start()`:

```swift
    func start() {
        loadFromDisk()
        listenForEvents()
    }
```

- [ ] **Step 3: Persist on mutations**

Add a private helper:

```swift
    private func persistPage(at index: Int) {
        guard let store, pages.indices.contains(index) else { return }
        try? store.upsertPage(pages[index], order: index)
    }
```

Now wire it into every mutation. In `uploadAndAdd(image:)` (around line 160), after appending the page, persist it:

```swift
            await MainActor.run {
                pages.append(page)
                if selectedPageIndex == nil {
                    selectedPageIndex = 0
                }
                persistPage(at: pages.count - 1)
            }
```

In `runStep(_:)`, persist after every status / artifact change. The cleanest approach: at every `pages[pageIndex].status = ...` and at the end of each `case` after the artifacts are set, call `persistPage(at: pageIndex)`. Concretely, for each successful `case` block in the `switch`, add `persistPage(at: pageIndex)` after the `completedStages.insert(...)` line. Add it once more after the catch block sets `.pending`, and once at the top after `pages[pageIndex].status = .inProgress`.

For inpaint and render: after `pages[pageIndex].cleanedImage = image` (or `finalImage`) and `completedStages.insert(...)`, call `persistPage(at: pageIndex)` — the store writes the CGImage as PNG.

In `addManualRegion(boundingBox:)` and `deleteSelectedRegion()`, append `persistPage(at: pageIndex)` after the mutation.

- [ ] **Step 4: Verify build**

Build in Xcode (⌘B).
Expected: success. Resolve any warnings about `pageIndex` being out of scope by referencing it locally where added.

- [ ] **Step 5: Manual smoke**

Run the app. Import a page. Quit (⌘Q) and relaunch.
Expected: the page reappears in the page list with its original image.

Inspect on disk:

```bash
ls ~/Library/Application\ Support/NEKO/workspace/
ls ~/Library/Application\ Support/NEKO/workspace/pages/
```

Expected: `workspace.json` plus one `pages/<page_id>/original.png`.

- [ ] **Step 6: Commit**

```bash
git add NEKO/NEKO/ViewModels/WorkspaceViewModel.swift
git commit -m "feat(client): autosave workspace and restore pages from disk on launch"
```

---

## Task 15: Client — Reconcile on connect

**Files:**
- Modify: `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift`

- [ ] **Step 1: Wire `onConnect`**

In `listenForEvents()`, before starting the stream task, set the callback:

```swift
    private func listenForEvents() {
        eventStream.onConnect = { [weak self] in
            Task { [weak self] in
                await self?.reconcileWithServer()
                await self?.resumeInFlight()
            }
        }
        eventTask = Task { [weak self] in
            guard let self else { return }
            for await event in self.eventStream.connect() {
                if Task.isCancelled { break }
                await MainActor.run {
                    self.handleEvent(event)
                }
            }
        }
    }
```

- [ ] **Step 2: Implement `reconcileWithServer`**

Add the new method on `WorkspaceViewModel`:

```swift
    func reconcileWithServer() async {
        // Snapshot to avoid mutating while iterating.
        let snapshot = pages
        for page in snapshot {
            await reconcilePage(page)
        }
    }

    private func reconcilePage(_ page: MangaPage) async {
        do {
            let detail = try await client.getPage(page.serverPageId)
            await applyServerDelta(page: page, serverStages: Set(detail.completedStages))
        } catch let NEKOClientError.httpError(statusCode, _) where statusCode == 404 {
            await reuploadOrphan(page)
        } catch {
            NSLog("[Reconcile] page \(page.serverPageId): \(error.localizedDescription)")
        }
    }

    private func applyServerDelta(page: MangaPage, serverStages: Set<String>) async {
        let local = page.completedStages
        let missing = serverStages.subtracting(local)
        guard !missing.isEmpty else { return }

        // Fetch and cache missing image artifacts; refetch JSON ones to keep cache fresh.
        for stage in ["detect", "ocr", "translate"] where missing.contains(stage) {
            if let data = try? await client.fetchArtifact(page.serverPageId, stage: stage) {
                try? store?.cacheArtifact(serverPageId: page.serverPageId, stage: stage, data: data)
            }
        }

        var cleaned: CGImage? = nil
        if missing.contains("inpaint") {
            cleaned = try? await client.fetchArtifactImage(page.serverPageId, stage: "inpaint")
        }
        var final: CGImage? = nil
        if missing.contains("render") {
            final = try? await client.fetchArtifactImage(page.serverPageId, stage: "render")
        }

        await MainActor.run {
            guard let idx = pages.firstIndex(where: { $0.serverPageId == page.serverPageId }) else { return }
            pages[idx].completedStages.formUnion(serverStages)
            if let cleaned { pages[idx].cleanedImage = cleaned }
            if let final { pages[idx].finalImage = final }
            if serverStages.contains("render") {
                pages[idx].status = .translated
            }
            persistPage(at: idx)
        }
    }

    private func reuploadOrphan(_ page: MangaPage) async {
        let pngData = encodePNG(page.image)
        guard !pngData.isEmpty else { return }
        do {
            let resp = try await client.uploadPage(imageData: pngData)
            await MainActor.run {
                guard let idx = pages.firstIndex(where: { $0.serverPageId == page.serverPageId }) else { return }
                let oldId = page.serverPageId
                // Replace id, drop all derived state — server has a blank page now.
                pages[idx] = MangaPage(serverPageId: resp.pageId, image: page.image, status: .pending)
                try? store?.removePage(oldId)
                persistPage(at: idx)
            }
        } catch {
            NSLog("[Reconcile] re-upload failed: \(error.localizedDescription)")
        }
    }
```

- [ ] **Step 3: Implement `resumeInFlight`**

```swift
    func resumeInFlight() async {
        let snapshot = pages
        for page in snapshot {
            // Only resume pages that the user previously asked to run and are not finished.
            guard page.status == .inProgress else { continue }
            let complete: Set<String> = ["detect", "ocr", "translate", "inpaint", "render"]
            if complete.isSubset(of: page.completedStages) {
                await MainActor.run {
                    if let idx = pages.firstIndex(where: { $0.serverPageId == page.serverPageId }) {
                        pages[idx].status = .translated
                        persistPage(at: idx)
                    }
                }
                continue
            }
            _ = try? await client.runAll(page.serverPageId)
            // The server's idempotent run-all fast-forwards; stage_completed
            // events stream in via SSE and our existing handlers refresh the
            // cached state.
        }
    }
```

- [ ] **Step 4: Verify build**

In Xcode (⌘B).
Expected: success.

- [ ] **Step 5: Commit**

```bash
git add NEKO/NEKO/ViewModels/WorkspaceViewModel.swift
git commit -m "feat(client): reconcile and resume on SSE connect"
```

---

## Task 16: End-to-end smoke verification

This is a manual integration test. The intent is to catch issues a unit test can't (file permissions, real PNG encoding, real SSE flow).

- [ ] **Step 1: Start the server**

```bash
cd neko-server && python -m neko.main &
SERVER_PID=$!
sleep 2
curl -fsS http://127.0.0.1:8080/health
```

- [ ] **Step 2: Server-crash recovery**

In the macOS app: import one page, click "Detect" (or whichever stage runs), wait for it to complete. Then kill the server: `kill -9 $SERVER_PID`. Wait a few seconds. Restart it: `cd neko-server && python -m neko.main &`.

Expected: the app's SSE reconnects (visible via `isServerConnected`); the page is still listed; `GET /pages` on the server shows the same `page_id`; running the next stage works without re-upload.

- [ ] **Step 3: Client-crash recovery**

Import a fresh page. Click "Run All" so the pipeline begins. While it's running, force-quit the app (⌘Q). Wait long enough for the server to finish remaining stages (watch logs). Relaunch the app.

Expected: page reappears immediately from disk cache; on SSE connect, the missing artifacts are fetched; status moves to `.translated`.

- [ ] **Step 4: Network-blip recovery**

While a stage is running, briefly toggle network (`sudo ifconfig en0 down; sleep 4; sudo ifconfig en0 up`) — or just kill the server and restart it. SSE reconnects.

Expected: page state is consistent after recovery; the user can continue working.

- [ ] **Step 5: Corrupt-session resilience**

Stop the server. Corrupt one session manifest:

```bash
echo "{not json" > ~/.neko/sessions/<some-page-id>/manifest.json
```

Restart the server.

Expected: server starts cleanly. `GET /pages` does not include the corrupt session, but other pages remain. Server log contains a `Skipping corrupt session` warning.

- [ ] **Step 6: Manifest version mismatch**

Bump a manifest's `"version"` to `99`:

```bash
python3 -c "import json,sys; p='$HOME/.neko/sessions/<id>/manifest.json'; d=json.load(open(p)); d['version']=99; json.dump(d, open(p,'w'))"
```

Restart the server.

Expected: that session is skipped with a warning; others load.

- [ ] **Step 7: Document any deviations**

If any step fails, file the bug; do not mark the plan complete. If everything passes, no commit needed — these are manual checks.

---

## Spec Coverage Check

| Spec section / requirement | Task(s) |
|---|---|
| Atomic write helper | 1 |
| `sessions_dir` config | 2 |
| Disk-backed `create` | 3 |
| `persist_stage` + per-page lock | 4 |
| `delete` removes directory | 5 |
| `hydrate` + bad-session resilience + manifest version | 6 |
| Lifespan calls `hydrate` | 7 |
| Scheduler routes through `persist_stage` | 8 |
| `run_all` idempotent (skip completed) | 9 |
| `update_regions` durable | 10 |
| Full server suite green | 11 |
| `WorkspaceStore` autosave + image cache | 12 |
| `EventStream.onConnect` | 13 |
| `WorkspaceViewModel.loadFromDisk` + persist on mutation | 14 |
| `reconcileWithServer` + `resumeInFlight` | 15 |
| Manual smoke tests (server crash, client crash, network blip, corrupt session, version mismatch) | 16 |
