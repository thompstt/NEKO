# Reader's Desk Backend & Remaining UI Wiring — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finish the four open items left from the Reader's Desk UI: real `getOriginalImage` + thumbnails, real `cancelRun`, Konva canvas + DOM annotation projection, and chapter export. Drop the re-OCR / re-translate affordances.

**Architecture:** Server gains a thumbnail at upload time (Pillow JPEG), a real image route, a real cancel route, and a tracked `_current_run_task` on the scheduler. Client switches `PageThumb` to thumbnails with IndexedDB caching, projects Konva region coords to DOM via a new `projection.ts` util, and exports chapters client-side using existing JSZip + jspdf deps.

**Tech Stack:** Python / FastAPI / Pillow / asyncio (server). React 19 / TypeScript / Tailwind v4 / react-konva / Zustand / JSZip / jspdf (client). Pytest + pytest-asyncio (server tests). Vitest + Testing Library (client tests).

**Spec:** `docs/superpowers/specs/2026-05-20-readers-desk-backend-design.md`

---

## File Structure

### Server (`neko-server/`)

| File | Change | Responsibility |
|---|---|---|
| `neko/pipeline/session.py` | modify | Generate + persist `thumbnail.jpg` at upload + save + load. |
| `neko/pipeline/scheduler.py` | modify | Track `_current_run_task`; `cancel_current_run`; emit `run_cancelled`. |
| `neko/api/pages.py` | modify | Add `GET /pages/{id}/image`, `GET /pages/{id}/thumbnail`, `POST /pages/{id}/cancel`. |
| `tests/test_pipeline/test_session.py` | modify | Thumbnail generation + round-trip tests. |
| `tests/test_pipeline/test_scheduler.py` | modify | Cancel-flow tests. |
| `tests/test_api/test_pages.py` | modify | Route tests for image/thumbnail/cancel. |

### Client (`neko-web/`)

| File | Change | Responsibility |
|---|---|---|
| `src/api/client.ts` | modify | Replace `getOriginalImage` stub; add `getThumbnail`; remove `ocrRegion` + `translateRegion`. |
| `src/api/types.ts` | modify | Add `run_cancelled` to `ServerEvent` union. |
| `src/db/libraryDb.ts` | modify | v3 migration: `by-pageId` index on `pages`. |
| `src/components/shared/PageThumb.tsx` | rewrite | Thumbnail-first with IndexedDB cache. |
| `src/components/workspace/Canvas.tsx` | modify | Add `onImageLoad` callback prop. |
| `src/components/workspace/projection.ts` | create | `projectRegion`, `useRegionScreenRect`. |
| `src/components/workspace/RegionMarkLayer.tsx` | create | DOM chip overlay positioned per region. |
| `src/components/workspace/StickyInspector.tsx` | modify | Accept `anchorRect`; remove re-ocr button. |
| `src/components/workspace/RegionInspector.tsx` | modify | Remove re-ocr / re-translate buttons. |
| `src/views/WorkspaceView.tsx` | modify | Track `imageSize`, mount `RegionMarkLayer`, pass anchorRect to StickyInspector, handle `run_cancelled` SSE, drop re-ocr wiring. |
| `src/hooks/useChapterExport.ts` | create | Orchestration hook for CBZ / PDF / PNG / JPEG export. |
| `src/components/overlays/ExportDialog.tsx` | modify | Wire to `useChapterExport`; progress + cancel UI. |
| `src/api/__tests__/client.test.ts` | modify | Tests for new endpoints. |
| `src/components/workspace/__tests__/projection.test.ts` | create | Tests for projection math. |
| `src/hooks/__tests__/useChapterExport.test.ts` | create | Hook unit tests. |

---

## Phase 1 — Drop re-OCR / re-translate

### Task 1: Remove per-region re-run buttons and client stubs

**Files:**
- Modify: `neko-web/src/components/workspace/RegionInspector.tsx`
- Modify: `neko-web/src/components/workspace/StickyInspector.tsx`
- Modify: `neko-web/src/views/WorkspaceView.tsx`
- Modify: `neko-web/src/api/client.ts`

- [ ] **Step 1: Remove the API stubs**

In `neko-web/src/api/client.ts`, delete these two methods entirely (currently in the "Reader's Desk additions" block):

```ts
ocrRegion: async (pageId: string, regionIndex: number): Promise<void> => { ... },
translateRegion: async (pageId: string, regionIndex: number): Promise<void> => { ... },
```

- [ ] **Step 2: Strip the buttons from `RegionInspector.tsx`**

Open `neko-web/src/components/workspace/RegionInspector.tsx`. In the `Props` interface, delete `onReOcr` and `onReTranslate`. In the body, find the OCR block (search for `↻ re-ocr`) and the translation block. Delete the `<IconLink onClick={onReOcr}>↻ re-ocr</IconLink>` and remove `onReTranslate` from the destructured props. The "✎ edit" link stays.

- [ ] **Step 3: Strip the button from `StickyInspector.tsx`**

In `neko-web/src/components/workspace/StickyInspector.tsx`, delete `onReOcr` from `Props` and from the destructured params. Remove the `<TinyBtn onClick={onReOcr}>re-ocr</TinyBtn>` button. The `edit` and `delete` buttons stay.

- [ ] **Step 4: Strip the wiring from `WorkspaceView.tsx`**

In `neko-web/src/views/WorkspaceView.tsx`, delete the two lines that pass `onReOcr` / `onReTranslate`:

```ts
// in the StickyInspector JSX — remove this:
onReOcr={() => api.ocrRegion(pageId, selectedIdx!)}

// in the RegionInspector JSX — remove these two:
onReOcr={() => api.ocrRegion(pageId, selectedIdx!)}
onReTranslate={() => api.translateRegion(pageId, selectedIdx!)}
```

- [ ] **Step 5: Build + test**

```bash
cd neko-web
npm run build
npx vitest run
```

Expected: build succeeds, all tests pass.

- [ ] **Step 6: Commit**

```bash
git add neko-web/src/api/client.ts \
        neko-web/src/components/workspace/RegionInspector.tsx \
        neko-web/src/components/workspace/StickyInspector.tsx \
        neko-web/src/views/WorkspaceView.tsx
git commit -m "feat(neko-web): drop per-region re-OCR and re-translate affordances"
```

---

## Phase 2 — Server: thumbnails

### Task 2: Generate `thumbnail.jpg` at upload

**Files:**
- Modify: `neko-server/neko/pipeline/session.py`
- Modify: `neko-server/tests/test_pipeline/test_session.py`

- [ ] **Step 1: Write the failing test**

Append to `neko-server/tests/test_pipeline/test_session.py`:

```python
def test_create_writes_thumbnail(tmp_path):
    from PIL import Image
    from io import BytesIO
    # 800×1200 white PNG so the thumbnail actually downscales
    img = Image.new("RGB", (800, 1200), color="white")
    buf = BytesIO()
    img.save(buf, format="PNG")
    image_bytes = buf.getvalue()

    manager = SessionManager(tmp_path)
    session = manager.create(image_bytes)

    thumb_path = tmp_path / session.id / "thumbnail.jpg"
    assert thumb_path.exists(), "thumbnail.jpg must be written next to image.png"
    thumb = Image.open(thumb_path)
    assert thumb.format == "JPEG"
    assert thumb.width == 400, "target width is 400px"
    assert thumb.height < 1200, "must be downscaled"
```

- [ ] **Step 2: Run the failing test**

```bash
cd neko-server
pytest tests/test_pipeline/test_session.py::test_create_writes_thumbnail -x
```

Expected: FAIL with `AssertionError: thumbnail.jpg must be written…`

- [ ] **Step 3: Add the helper + call site in `session.py`**

Add at module scope (near the top of `neko/pipeline/session.py`, after the existing imports):

```python
from io import BytesIO
from PIL import Image

THUMBNAIL_WIDTH = 400
THUMBNAIL_QUALITY = 75


def _write_thumbnail(image_bytes: bytes, dest: Path) -> None:
    """Write a downscaled JPEG thumbnail next to the original.

    Failures are swallowed (logged but not raised) so an unreadable upload
    does not block the page from being created — the API serves the
    original at full-res in that case.
    """
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            img.thumbnail((THUMBNAIL_WIDTH, 10_000), Image.Resampling.LANCZOS)
            if img.mode in ("RGBA", "P", "LA"):
                img = img.convert("RGB")
            img.save(dest, format="JPEG", quality=THUMBNAIL_QUALITY, optimize=True)
    except Exception as exc:
        import logging
        logging.getLogger(__name__).warning("thumbnail generation failed: %s", exc)
```

Then in `SessionManager.create`, immediately after `atomic_write_bytes(session_dir / "image.png", image)`, add:

```python
_write_thumbnail(image, session_dir / "thumbnail.jpg")
```

- [ ] **Step 4: Run the test — expect PASS**

```bash
pytest tests/test_pipeline/test_session.py::test_create_writes_thumbnail -x
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/pipeline/session.py neko-server/tests/test_pipeline/test_session.py
git commit -m "feat(session): generate thumbnail.jpg at upload time"
```

### Task 3: Round-trip `thumbnail.jpg` through save/load

**Files:**
- Modify: `neko-server/neko/pipeline/session.py`
- Modify: `neko-server/tests/test_pipeline/test_session.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_pipeline/test_session.py`:

```python
def test_save_load_preserves_thumbnail(tmp_path):
    from PIL import Image
    from io import BytesIO
    img = Image.new("RGB", (800, 1200), color="white")
    buf = BytesIO()
    img.save(buf, format="PNG")
    image_bytes = buf.getvalue()

    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    archive_dir = tmp_path / "archive"

    manager = SessionManager(sessions_dir)
    page_id = manager.create(image_bytes).id
    manager.save(page_id, archive_dir)
    assert (archive_dir / "thumbnail.jpg").exists()

    fresh = SessionManager(tmp_path / "fresh")
    new_session = fresh.load(archive_dir)
    new_thumb = (tmp_path / "fresh" / new_session.id / "thumbnail.jpg")
    assert new_thumb.exists(), "thumbnail must be re-written under the new session id"
```

- [ ] **Step 2: Run the failing test**

```bash
pytest tests/test_pipeline/test_session.py::test_save_load_preserves_thumbnail -x
```

Expected: FAIL.

- [ ] **Step 3: Patch `save` to copy the thumbnail**

In `PageSessionStore.save` (search for `# Raw image` and the `(path / "image.png").write_bytes(...)` line), add immediately after the raw image write:

```python
src_thumb = self._session_dir(page_id) / "thumbnail.jpg"
if src_thumb.exists():
    (path / "thumbnail.jpg").write_bytes(src_thumb.read_bytes())
```

- [ ] **Step 4: Patch `load` to copy the thumbnail back**

In `PageSessionStore.load`, after the line `image = (path / "image.png").read_bytes()` and after `session = PageSession(image)` is registered, find where the new session directory is created (look for `self._session_dir(...)` calls or where the loaded session is committed). Add:

```python
src_thumb = path / "thumbnail.jpg"
if src_thumb.exists():
    dest = self._session_dir(session.id) / "thumbnail.jpg"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(src_thumb.read_bytes())
else:
    # legacy archive without a thumbnail — generate one
    _write_thumbnail(image, self._session_dir(session.id) / "thumbnail.jpg")
```

- [ ] **Step 5: Run the test — expect PASS**

```bash
pytest tests/test_pipeline/test_session.py::test_save_load_preserves_thumbnail -x
```

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/pipeline/session.py neko-server/tests/test_pipeline/test_session.py
git commit -m "feat(session): round-trip thumbnail.jpg through save/load"
```

### Task 4: `GET /pages/{id}/image` route

**Files:**
- Modify: `neko-server/neko/api/pages.py`
- Modify: `neko-server/tests/test_api/test_pages.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_api/test_pages.py`:

```python
async def test_get_image_returns_original_png(pages_client, sample_image_bytes):
    resp = await pages_client.post(
        "/pages",
        files={"file": ("page.png", sample_image_bytes, "image/png")},
    )
    page_id = resp.json()["page_id"]

    resp = await pages_client.get(f"/pages/{page_id}/image")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/png")
    assert resp.content == sample_image_bytes


async def test_get_image_404_for_unknown_page(pages_client):
    resp = await pages_client.get("/pages/nonexistent/image")
    assert resp.status_code == 404
```

- [ ] **Step 2: Run the failing tests**

```bash
cd neko-server
pytest tests/test_api/test_pages.py::test_get_image_returns_original_png tests/test_api/test_pages.py::test_get_image_404_for_unknown_page -x
```

Expected: FAIL with 404 / route-not-found.

- [ ] **Step 3: Add the route**

In `neko-server/neko/api/pages.py`, add (near `get_artifact`, alongside the other GET routes):

```python
from fastapi import Response

@pages_router.get("/{page_id}/image")
async def get_image(page_id: str, sessions: SessionManager = Depends(get_sessions)):
    """Return the original uploaded image bytes for a page."""
    try:
        session = sessions.get(page_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Page not found")
    return Response(content=session.image, media_type="image/png")
```

If `Response` and `HTTPException` are not already imported, add them to the `fastapi` import line at the top of the file.

- [ ] **Step 4: Run the tests — expect PASS**

```bash
pytest tests/test_api/test_pages.py::test_get_image_returns_original_png tests/test_api/test_pages.py::test_get_image_404_for_unknown_page -x
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-server/neko/api/pages.py neko-server/tests/test_api/test_pages.py
git commit -m "feat(api): GET /pages/{id}/image returns original upload"
```

### Task 5: `GET /pages/{id}/thumbnail` route

**Files:**
- Modify: `neko-server/neko/api/pages.py`
- Modify: `neko-server/neko/pipeline/session.py`
- Modify: `neko-server/tests/test_api/test_pages.py`

- [ ] **Step 1: Expose session dir path on `SessionManager`**

Read the current `SessionManager` class in `neko-server/neko/pipeline/session.py`. If `_session_dir(page_id)` is private, add a public method:

```python
def session_path(self, page_id: str) -> Path:
    """Return the on-disk directory for a session (raises KeyError if unknown)."""
    self.get(page_id)
    return self._session_dir(page_id)
```

- [ ] **Step 2: Write the failing tests**

Append to `tests/test_api/test_pages.py`:

```python
async def test_get_thumbnail_returns_jpeg(pages_client, sample_image_bytes):
    resp = await pages_client.post(
        "/pages",
        files={"file": ("page.png", sample_image_bytes, "image/png")},
    )
    page_id = resp.json()["page_id"]

    resp = await pages_client.get(f"/pages/{page_id}/thumbnail")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/jpeg")
    # JPEGs start with FFD8FF
    assert resp.content[:3] == b"\xff\xd8\xff"


async def test_get_thumbnail_regenerates_for_legacy_session(pages_client_with_state, sample_image_bytes, tmp_path):
    """A session whose thumbnail.jpg is missing should still serve one on demand."""
    sessions, _scheduler, _registry, _bus, client = pages_client_with_state
    page_id = sessions.create(sample_image_bytes).id
    # Delete the freshly written thumbnail to simulate a legacy session.
    (sessions.session_path(page_id) / "thumbnail.jpg").unlink()

    resp = await client.get(f"/pages/{page_id}/thumbnail")
    assert resp.status_code == 200
    assert resp.content[:3] == b"\xff\xd8\xff"
    # And it should now be re-cached on disk.
    assert (sessions.session_path(page_id) / "thumbnail.jpg").exists()
```

If `pages_client_with_state` does not yet return the `(sessions, scheduler, registry, bus, client)` tuple, check its current shape in `tests/test_api/conftest.py` and adjust the destructuring accordingly. If only `client` is returned, use the simpler form that uploads via the route first and then unlinks via `Path` directly — but `pages_client_with_state` is the existing fixture intended for state-aware tests, so prefer it.

- [ ] **Step 3: Run the failing tests**

```bash
pytest tests/test_api/test_pages.py::test_get_thumbnail_returns_jpeg tests/test_api/test_pages.py::test_get_thumbnail_regenerates_for_legacy_session -x
```

Expected: FAIL.

- [ ] **Step 4: Add the route**

In `neko/api/pages.py`, add:

```python
from fastapi.responses import FileResponse
from neko.pipeline.session import _write_thumbnail

@pages_router.get("/{page_id}/thumbnail")
async def get_thumbnail(page_id: str, sessions: SessionManager = Depends(get_sessions)):
    """Return the 400px JPEG thumbnail for a page, generating on demand if missing."""
    try:
        session_dir = sessions.session_path(page_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Page not found")
    thumb_path = session_dir / "thumbnail.jpg"
    if not thumb_path.exists():
        session = sessions.get(page_id)
        _write_thumbnail(session.image, thumb_path)
        if not thumb_path.exists():
            raise HTTPException(status_code=500, detail="Thumbnail generation failed")
    return FileResponse(thumb_path, media_type="image/jpeg")
```

- [ ] **Step 5: Run the tests — expect PASS**

```bash
pytest tests/test_api/test_pages.py::test_get_thumbnail_returns_jpeg tests/test_api/test_pages.py::test_get_thumbnail_regenerates_for_legacy_session -x
```

Expected: PASS.

- [ ] **Step 6: Run the full pipeline + api test suite to catch regressions**

```bash
pytest tests/test_pipeline tests/test_api -x
```

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add neko-server/neko/api/pages.py neko-server/neko/pipeline/session.py neko-server/tests/test_api/test_pages.py
git commit -m "feat(api): GET /pages/{id}/thumbnail with on-demand fallback"
```

---

## Phase 3 — Server: cancelRun

### Task 6: Scheduler tracks the current `run_all` task

**Files:**
- Modify: `neko-server/neko/pipeline/scheduler.py`
- Modify: `neko-server/tests/test_pipeline/test_scheduler.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_pipeline/test_scheduler.py`:

```python
async def test_cancel_current_run_returns_false_when_idle(scheduler):
    assert scheduler.cancel_current_run("any-page-id") is False


async def test_cancel_current_run_cancels_in_flight(
    scheduler, session_manager, registry, event_bus,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
    sample_image_bytes,
):
    await _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)
    page_id = session_manager.create(sample_image_bytes).id

    # Replace one provider's call with a slow one so we have time to cancel.
    original = mock_translator.translate
    async def slow_translate(*args, **kwargs):
        await asyncio.sleep(10)
        return await original(*args, **kwargs)
    mock_translator.translate = slow_translate

    task = asyncio.create_task(scheduler.run_all(page_id))
    # Yield so the scheduler reaches the slow stage.
    for _ in range(20):
        await asyncio.sleep(0.05)
        if scheduler._current_run_task is not None:
            break

    assert scheduler._current_run_task is not None, "scheduler did not start tracking the run"
    assert scheduler.cancel_current_run(page_id) is True

    with pytest.raises(asyncio.CancelledError):
        await task

    assert scheduler._current_run_task is None
```

- [ ] **Step 2: Run the failing tests**

```bash
cd neko-server
pytest tests/test_pipeline/test_scheduler.py::test_cancel_current_run_returns_false_when_idle tests/test_pipeline/test_scheduler.py::test_cancel_current_run_cancels_in_flight -x
```

Expected: FAIL (`_current_run_task` and `cancel_current_run` do not exist).

- [ ] **Step 3: Add the field, tracking, and cancel method**

In `neko-server/neko/pipeline/scheduler.py`, in `PipelineScheduler.__init__`, add at the end:

```python
self._current_run_task: asyncio.Task[None] | None = None
```

Replace the existing `run_all` body so the try/finally tracks `_current_run_task` AND emits a cancellation event:

```python
async def run_all(
    self,
    page_id: str,
    progress: StageProgressCallback | None = None,
) -> None:
    session = self._sessions.get(page_id)
    run_id = new_run_id()
    self._current_run_id = run_id
    self._current_run_task = asyncio.current_task()
    start_ts = time.time()
    start = time.perf_counter()
    executed: list[str] = []
    try:
        for stage in STAGE_ORDER:
            if stage in session.artifacts:
                continue
            await self.run_stage(page_id, stage, progress)
            executed.append(stage.value)
    except asyncio.CancelledError:
        await self._event_bus.publish({
            "type": "run_cancelled",
            "page_id": page_id,
            "run_id": run_id,
            "executed": executed,
        }, channel=page_id)
        raise
    finally:
        self._current_run_id = None
        self._current_run_task = None

    # … keep the rest of the existing body (log.info etc.) intact below this point.
```

Then add a public cancel method:

```python
def cancel_current_run(self, page_id: str) -> bool:
    """Cancel whatever `run_all` is currently in flight. Idempotent."""
    task = self._current_run_task
    if task is None or task.done():
        return False
    task.cancel()
    return True
```

Verify the existing `event_bus.publish` signature — if it uses a different name (e.g. `emit`, `dispatch`) or different channel kwarg, adjust accordingly. Check `neko/runtime/event_bus.py`.

- [ ] **Step 4: Run the tests — expect PASS**

```bash
pytest tests/test_pipeline/test_scheduler.py::test_cancel_current_run_returns_false_when_idle tests/test_pipeline/test_scheduler.py::test_cancel_current_run_cancels_in_flight -x
```

Expected: PASS.

- [ ] **Step 5: Run full scheduler tests**

```bash
pytest tests/test_pipeline/test_scheduler.py -x
```

Expected: PASS (no regressions).

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/pipeline/scheduler.py neko-server/tests/test_pipeline/test_scheduler.py
git commit -m "feat(scheduler): track run_all task and add cancel_current_run"
```

### Task 7: `POST /pages/{id}/cancel` route + run_cancelled SSE event

**Files:**
- Modify: `neko-server/neko/api/pages.py`
- Modify: `neko-server/tests/test_api/test_pages.py`

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_api/test_pages.py`:

```python
async def test_cancel_returns_false_when_idle(pages_client, sample_image_bytes):
    resp = await pages_client.post(
        "/pages",
        files={"file": ("p.png", sample_image_bytes, "image/png")},
    )
    page_id = resp.json()["page_id"]
    resp = await pages_client.post(f"/pages/{page_id}/cancel")
    assert resp.status_code == 200
    assert resp.json() == {"cancelled": False}


async def test_cancel_unknown_page_still_returns_idempotent(pages_client):
    resp = await pages_client.post("/pages/nonexistent/cancel")
    # We don't require the page to exist for cancel — it's a scheduler concern.
    assert resp.status_code == 200
    assert resp.json() == {"cancelled": False}
```

- [ ] **Step 2: Run the failing tests**

```bash
pytest tests/test_api/test_pages.py::test_cancel_returns_false_when_idle tests/test_api/test_pages.py::test_cancel_unknown_page_still_returns_idempotent -x
```

Expected: FAIL.

- [ ] **Step 3: Add the route**

In `neko/api/pages.py`, add:

```python
from neko.pipeline.scheduler import PipelineScheduler
from neko.api.dependencies import get_scheduler

@pages_router.post("/{page_id}/cancel")
async def cancel_run(
    page_id: str,
    scheduler: PipelineScheduler = Depends(get_scheduler),
):
    """Cancel any in-flight run_all. Idempotent — returns 200 either way."""
    cancelled = scheduler.cancel_current_run(page_id)
    return {"cancelled": cancelled}
```

If `get_scheduler` does not yet exist in `neko/api/dependencies.py`, add it there following the pattern of `get_sessions`:

```python
def get_scheduler(request: Request) -> PipelineScheduler:
    return request.app.state.scheduler
```

- [ ] **Step 4: Run the tests — expect PASS**

```bash
pytest tests/test_api/test_pages.py::test_cancel_returns_false_when_idle tests/test_api/test_pages.py::test_cancel_unknown_page_still_returns_idempotent -x
```

Expected: PASS.

- [ ] **Step 5: Run full server test suite**

```bash
pytest tests/test_api tests/test_pipeline -x
```

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/api/pages.py neko-server/neko/api/dependencies.py neko-server/tests/test_api/test_pages.py
git commit -m "feat(api): POST /pages/{id}/cancel + run_cancelled SSE"
```

---

## Phase 4 — Client: wire up new endpoints + SSE

### Task 8: Make `getOriginalImage` real and add `getThumbnail`

**Files:**
- Modify: `neko-web/src/api/client.ts`
- Modify: `neko-web/src/api/__tests__/client.test.ts`

- [ ] **Step 1: Add tests**

Open `neko-web/src/api/__tests__/client.test.ts`. After the existing tests, add:

```ts
it("getOriginalImage hits /pages/{id}/image and returns a blob", async () => {
  const expected = new Blob([new Uint8Array([1, 2, 3])], { type: "image/png" });
  global.fetch = vi.fn().mockResolvedValue({
    ok: true,
    status: 200,
    blob: async () => expected,
  });
  const blob = await api.getOriginalImage("abc");
  expect(blob).toBe(expected);
  expect(global.fetch).toHaveBeenCalledWith(
    expect.stringContaining("/api/pages/abc/image"),
    expect.any(Object),
  );
});

it("getThumbnail hits /pages/{id}/thumbnail and returns a blob", async () => {
  const expected = new Blob([new Uint8Array([0xff, 0xd8, 0xff])], { type: "image/jpeg" });
  global.fetch = vi.fn().mockResolvedValue({
    ok: true,
    status: 200,
    blob: async () => expected,
  });
  const blob = await api.getThumbnail("abc");
  expect(blob).toBe(expected);
  expect(global.fetch).toHaveBeenCalledWith(
    expect.stringContaining("/api/pages/abc/thumbnail"),
    expect.any(Object),
  );
});
```

Check the file's existing mocking idiom — the project uses `vi.stubGlobal("fetch", mockFetch)` in some tests. Match whichever pattern is already at the top of the file.

- [ ] **Step 2: Run the failing tests**

```bash
cd neko-web
npx vitest run src/api/__tests__/client.test.ts -t "getOriginalImage|getThumbnail"
```

Expected: FAIL (`getThumbnail` is not defined).

- [ ] **Step 3: Add `getThumbnail` to the client**

In `neko-web/src/api/client.ts`, alongside `getOriginalImage` (which already exists from the UI pass), add:

```ts
/** GET /pages/{id}/thumbnail — 400px JPEG. */
getThumbnail: async (pageId: string): Promise<Blob> => {
  const res = await apiFetchRaw(`/pages/${pageId}/thumbnail`);
  return res.blob();
},
```

The existing `getOriginalImage` implementation does not need to change — it was already correct, just stubbed against a missing server route. The new server route from Task 4 makes it real.

- [ ] **Step 4: Run the tests — expect PASS**

```bash
npx vitest run src/api/__tests__/client.test.ts -t "getOriginalImage|getThumbnail"
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/api/client.ts neko-web/src/api/__tests__/client.test.ts
git commit -m "feat(neko-web): add api.getThumbnail"
```

### Task 9: Extend `ServerEvent` with `run_cancelled` and handle it in WorkspaceView

**Files:**
- Modify: `neko-web/src/api/types.ts`
- Modify: `neko-web/src/views/WorkspaceView.tsx`

- [ ] **Step 1: Add the event variant**

In `neko-web/src/api/types.ts`, find the `ServerEvent` union (search for `| { type: "stage_completed"`). Append a new variant:

```ts
| { type: "run_cancelled"; pageId: string; runId: string; executed: string[] }
```

- [ ] **Step 2: Handle the event in WorkspaceView's SSE callback**

Open `neko-web/src/views/WorkspaceView.tsx`. Find the SSE handler (`es.onEvent = (event: ServerEvent) => { … }`). Add a branch:

```ts
if (event.type === "run_cancelled" && "pageId" in event && event.pageId === pageId) {
  usePipelineStore.getState().reset();
  toast("Run cancelled", "info");
}
```

`pipelineStore.reset()` clears `runningStage`, `loadingModel`, `stageProgress`, and `error` — exactly what the `PipelineRunningPanel` reads to decide whether to render. The right rail will fall back to `TranscriptPanel` automatically.

Note: `reset()` also clears `completedStages`. If you want completed stages preserved across cancel, use a finer-grained update instead:

```ts
usePipelineStore.setState((s) => ({
  ...s,
  runningStage: null,
  loadingModel: null,
  stageProgress: null,
  error: null,
}));
toast("Run cancelled", "info");
```

Use the finer-grained form — preserved completedStages is what the user expects (artifacts stay).

- [ ] **Step 3: Build to verify TypeScript happiness**

```bash
cd neko-web
npm run build
```

Expected: success.

- [ ] **Step 4: Commit**

```bash
git add neko-web/src/api/types.ts neko-web/src/views/WorkspaceView.tsx
git commit -m "feat(neko-web): handle run_cancelled SSE event"
```

### Task 10: Add `by-pageId` index in `libraryDb` (v3 migration)

**Files:**
- Modify: `neko-web/src/db/libraryDb.ts`
- Modify: `neko-web/src/db/__tests__/libraryDb.test.ts`

- [ ] **Step 1: Write the failing test**

Append to `src/db/__tests__/libraryDb.test.ts`:

```ts
it("queries pages by serverPageId via the by-pageId index", async () => {
  const db = await libraryDb();
  const page: LibraryPage = {
    id: "client-uuid-1",
    chapterId: "chap-1",
    serverPageId: "srv-99",
    sortOrder: 0,
  };
  await db.put("pages", page);

  const matches = await db.getAllFromIndex("pages", "by-pageId", "srv-99");
  expect(matches.length).toBe(1);
  expect(matches[0].id).toBe("client-uuid-1");
});
```

If `LibraryPage` is not already imported at the top, add it from `../libraryDb`.

- [ ] **Step 2: Run the failing test**

```bash
npx vitest run src/db/__tests__/libraryDb.test.ts -t "by-pageId"
```

Expected: FAIL (index does not exist).

- [ ] **Step 3: Bump schema to v3 + add the index**

In `neko-web/src/db/libraryDb.ts`:

- In the `NekoLibraryDB` interface, change the `pages` indexes block to:

```ts
pages: {
  key: string;
  value: LibraryPage;
  indexes: {
    "by-chapter": string;
    "by-pageId": string;
  };
};
```

- In the `openDB` call, bump the version to `3` and add a new migration branch:

```ts
dbPromise = openDB<NekoLibraryDB>("neko-library", 3, {
  upgrade(db, oldVersion, _newVersion, tx) {
    if (oldVersion < 1) {
      // …existing v1 setup…
    }
    if (oldVersion < 2) {
      // …existing v2 setup…
    }
    if (oldVersion < 3) {
      const pages = tx.objectStore("pages");
      if (!pages.indexNames.contains("by-pageId")) {
        pages.createIndex("by-pageId", "serverPageId");
      }
    }
  },
});
```

`tx` is exposed by `idb`'s `upgrade` callback — pre-existing migrations may not destructure it, so make sure the existing branches still work after you add it.

- [ ] **Step 4: Run the test — expect PASS**

```bash
npx vitest run src/db/__tests__/libraryDb.test.ts -t "by-pageId"
```

Expected: PASS.

- [ ] **Step 5: Run the full libraryDb test file**

```bash
npx vitest run src/db/__tests__/libraryDb.test.ts
```

Expected: PASS (no regressions).

- [ ] **Step 6: Commit**

```bash
git add neko-web/src/db/libraryDb.ts neko-web/src/db/__tests__/libraryDb.test.ts
git commit -m "feat(libraryDb): v3 migration adds by-pageId index"
```

### Task 11: Rewrite `PageThumb` to use thumbnails + IndexedDB cache

**Files:**
- Modify: `neko-web/src/components/shared/PageThumb.tsx`
- Modify: `neko-web/src/components/library/PageTile.tsx`
- Modify: `neko-web/src/components/library/ChapterCover.tsx` (if it consumes PageThumb)
- Modify: `neko-web/src/components/workspace/PageStrip.tsx`

- [ ] **Step 1: Audit current callers**

Run:

```bash
cd neko-web
grep -rn "PageThumb\b" src/ | grep -v __tests__
```

Note every caller; the `completedStages` prop is going away.

- [ ] **Step 2: Rewrite `PageThumb.tsx`**

Replace the file entirely with:

```tsx
/**
 * PageThumb — small preview of a page.
 *
 * Fetches the compressed 400px JPEG from /pages/{id}/thumbnail, caches the
 * blob in libraryDb.pages.thumbnailBlob, and renders an <img>. The thumbnail
 * always represents the *original* upload — translation progress is
 * conveyed by ProgressDots underneath the tile.
 */

import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { libraryDb } from "../../db/libraryDb";

interface Props {
  pageId: string;          // serverPageId
  alt?: string;
  className?: string;
}

async function readCached(pageId: string): Promise<Blob | null> {
  const db = await libraryDb();
  const rows = await db.getAllFromIndex("pages", "by-pageId", pageId);
  return rows[0]?.thumbnailBlob ?? null;
}

async function writeCached(pageId: string, blob: Blob): Promise<void> {
  const db = await libraryDb();
  const rows = await db.getAllFromIndex("pages", "by-pageId", pageId);
  const row = rows[0];
  if (!row) return; // not in library — skip caching, harmless
  await db.put("pages", { ...row, thumbnailBlob: blob });
}

export default function PageThumb({ pageId, alt = "page", className }: Props) {
  const [url, setUrl] = useState<string | null>(null);

  useEffect(() => {
    let revoked = false;
    let objectUrl: string | null = null;

    (async () => {
      const cached = await readCached(pageId);
      if (cached) {
        objectUrl = URL.createObjectURL(cached);
        if (!revoked) setUrl(objectUrl);
        return;
      }
      try {
        const blob = await api.getThumbnail(pageId);
        if (revoked) return;
        await writeCached(pageId, blob);
        objectUrl = URL.createObjectURL(blob);
        if (!revoked) setUrl(objectUrl);
      } catch {
        // ignore — placeholder stays visible
      }
    })();

    return () => {
      revoked = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [pageId]);

  if (!url) {
    return (
      <div
        className={`w-full h-full bg-paper-dk flex items-center justify-center font-serif italic text-ink-3 text-[10px] ${className ?? ""}`}
      >
        loading…
      </div>
    );
  }
  return <img src={url} alt={alt} className={`w-full h-full object-contain ${className ?? ""}`} />;
}
```

- [ ] **Step 3: Update callers to drop `completedStages`**

For every caller from Step 1 (`PageTile.tsx`, `PageStrip.tsx`, etc.), remove the `completedStages={...}` prop. The prop simply doesn't exist anymore. Leave any other `<ProgressDots>` siblings in place — those still drive per-page progress display.

- [ ] **Step 4: Build to catch any leftover usage**

```bash
npm run build
```

Expected: success. If TS complains about an unused `completedStages` variable or a leftover prop, clean those up.

- [ ] **Step 5: Smoke test the dev server**

```bash
npm run dev &
sleep 4
curl -sf -o /dev/null -w "HTTP %{http_code}\n" http://localhost:5173/
pkill -f vite
```

Expected: HTTP 200.

- [ ] **Step 6: Commit**

```bash
git add neko-web/src/components/shared/PageThumb.tsx \
        neko-web/src/components/library/PageTile.tsx \
        neko-web/src/components/library/ChapterCover.tsx \
        neko-web/src/components/workspace/PageStrip.tsx
git commit -m "feat(neko-web): PageThumb fetches compressed thumbnail and caches in IndexedDB"
```

---

## Phase 5 — Konva canvas projection

### Task 12: Canvas exposes loaded image size

**Files:**
- Modify: `neko-web/src/components/workspace/Canvas.tsx`

- [ ] **Step 1: Add `onImageLoad` callback prop**

Open `neko-web/src/components/workspace/Canvas.tsx`. In the `Props` interface, add:

```ts
onImageLoad?: (size: { width: number; height: number }) => void;
```

Find the `useEffect` (or load callback) that assigns the `HTMLImageElement` to local state (search for `setImage(img)`). Immediately after `setImage(img)` add:

```ts
props.onImageLoad?.({ width: img.width, height: img.height });
```

Or, if `image` flows through a `useState` and you'd prefer a single fire point, add a second effect:

```ts
useEffect(() => {
  if (image) onImageLoad?.({ width: image.width, height: image.height });
}, [image, onImageLoad]);
```

The second form is cleaner; use it.

- [ ] **Step 2: Build**

```bash
cd neko-web
npm run build
```

Expected: success.

- [ ] **Step 3: Commit**

```bash
git add neko-web/src/components/workspace/Canvas.tsx
git commit -m "feat(canvas): expose loaded image size via onImageLoad"
```

### Task 13: `projection.ts` util

**Files:**
- Create: `neko-web/src/components/workspace/projection.ts`
- Create: `neko-web/src/components/workspace/__tests__/projection.test.ts`

- [ ] **Step 1: Write the failing tests**

Create `neko-web/src/components/workspace/__tests__/projection.test.ts`:

```ts
import { describe, it, expect } from "vitest";
import { projectRegion } from "../projection";
import type { TextRegion } from "../../../api/types";

const baseRegion = (bbox: [number, number, number, number]): TextRegion => ({
  boundingBox: bbox,
  contourPoints: [],
  regionType: "bubble",
  blockType: "text",
  confidence: 0.9,
  fontHints: null,
});

describe("projectRegion", () => {
  it("projects normalized coords using image dimensions", () => {
    const region = baseRegion([0.1, 0.2, 0.5, 0.4]);
    const rect = projectRegion(region, 1000, 1500, 1, { x: 0, y: 0 });
    expect(rect.left).toBe(100);
    expect(rect.top).toBe(300);
    expect(rect.width).toBe(400);
    expect(rect.height).toBe(300);
  });

  it("projects absolute pixel coords without scaling them by image size", () => {
    const region = baseRegion([100, 200, 300, 400]);
    const rect = projectRegion(region, 800, 1200, 1, { x: 0, y: 0 });
    expect(rect.left).toBe(100);
    expect(rect.top).toBe(200);
    expect(rect.width).toBe(200);
    expect(rect.height).toBe(200);
  });

  it("applies stage scale and position", () => {
    const region = baseRegion([100, 200, 300, 400]);
    const rect = projectRegion(region, 800, 1200, 2, { x: 50, y: 75 });
    expect(rect.left).toBe(250);   // 100 * 2 + 50
    expect(rect.top).toBe(475);    // 200 * 2 + 75
    expect(rect.width).toBe(400);  // (300 - 100) * 2
    expect(rect.height).toBe(400); // (400 - 200) * 2
  });
});
```

- [ ] **Step 2: Run the failing tests**

```bash
cd neko-web
npx vitest run src/components/workspace/__tests__/projection.test.ts
```

Expected: FAIL (module does not exist).

- [ ] **Step 3: Create `projection.ts`**

Create `neko-web/src/components/workspace/projection.ts`:

```ts
/**
 * Project image-space region coordinates to screen-space pixels, accounting
 * for the current Konva stage transform. Lets DOM annotations (RegionMark,
 * StickyInspector) share one source of projection logic with Konva.
 */

import { useWorkspaceStore } from "../../stores/workspaceStore";
import type { TextRegion } from "../../api/types";

export interface ScreenRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

export function projectRegion(
  region: TextRegion,
  imageWidth: number,
  imageHeight: number,
  scale: number,
  position: { x: number; y: number },
): ScreenRect {
  const [x0, y0, x1, y1] = region.boundingBox;
  const normalized = x1 <= 1 && y1 <= 1;
  const sx = normalized ? imageWidth : 1;
  const sy = normalized ? imageHeight : 1;
  return {
    left: x0 * sx * scale + position.x,
    top: y0 * sy * scale + position.y,
    width: (x1 - x0) * sx * scale,
    height: (y1 - y0) * sy * scale,
  };
}

export function useRegionScreenRect(
  region: TextRegion | null | undefined,
  imageSize: { width: number; height: number } | null,
): ScreenRect | null {
  const scale = useWorkspaceStore((s) => s.scale);
  const position = useWorkspaceStore((s) => s.position);
  if (!region || !imageSize) return null;
  return projectRegion(region, imageSize.width, imageSize.height, scale, position);
}
```

- [ ] **Step 4: Run the tests — expect PASS**

```bash
npx vitest run src/components/workspace/__tests__/projection.test.ts
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/components/workspace/projection.ts \
        neko-web/src/components/workspace/__tests__/projection.test.ts
git commit -m "feat(workspace): add projection util for canvas-to-DOM coords"
```

### Task 14: `RegionMarkLayer` component

**Files:**
- Create: `neko-web/src/components/workspace/RegionMarkLayer.tsx`
- Modify: `neko-web/src/components/workspace/RegionMark.tsx` (the existing shipped-but-unused chip — repurpose as the per-region renderer)

- [ ] **Step 1: Read what's in RegionMark.tsx today**

```bash
cat neko-web/src/components/workspace/RegionMark.tsx
```

If it already renders a single numbered chip given props `{ n, selected, type, style }`, use it as the per-region renderer. If it does something else, simplify it to:

```tsx
interface Props {
  n: number;
  selected: boolean;
  type: "bubble" | "caption" | "sfx";
  style: React.CSSProperties;
}

export default function RegionMark({ n, selected, type, style }: Props) {
  const color =
    type === "bubble"  ? "var(--color-stage-detect)"
  : type === "caption" ? "var(--color-stage-translate)"
                       : "var(--color-hanko)";
  return (
    <div
      className={`absolute pointer-events-none flex items-center justify-center font-sans font-semibold text-page rounded-[2px] ${selected ? "ring-2 ring-hanko" : ""}`}
      style={{
        ...style,
        background: color,
        width: 18,
        height: 18,
        fontSize: 10,
        transform: "translate(-22px, -2px)",
      }}
    >
      {n}
    </div>
  );
}
```

- [ ] **Step 2: Create `RegionMarkLayer.tsx`**

Create `neko-web/src/components/workspace/RegionMarkLayer.tsx`:

```tsx
/**
 * RegionMarkLayer — DOM siblings to the Konva stage, one numbered chip
 * per region, positioned by projecting each region's bbox through the
 * current stage transform.
 */

import { useWorkspaceStore } from "../../stores/workspaceStore";
import type { TextRegion } from "../../api/types";
import { projectRegion } from "./projection";
import RegionMark from "./RegionMark";

interface Props {
  regions: TextRegion[];
  imageSize: { width: number; height: number } | null;
}

export default function RegionMarkLayer({ regions, imageSize }: Props) {
  const scale = useWorkspaceStore((s) => s.scale);
  const position = useWorkspaceStore((s) => s.position);
  const selectedIdx = useWorkspaceStore((s) => s.selectedRegionIndex);

  if (!imageSize || regions.length === 0) return null;

  return (
    <div className="absolute inset-0 pointer-events-none">
      {regions.map((r, i) => {
        const rect = projectRegion(r, imageSize.width, imageSize.height, scale, position);
        return (
          <RegionMark
            key={i}
            n={i + 1}
            type={r.regionType}
            selected={i === selectedIdx}
            style={{ left: rect.left, top: rect.top }}
          />
        );
      })}
    </div>
  );
}
```

- [ ] **Step 3: Build to verify type happiness**

```bash
cd neko-web
npm run build
```

Expected: success.

- [ ] **Step 4: Commit**

```bash
git add neko-web/src/components/workspace/RegionMark.tsx \
        neko-web/src/components/workspace/RegionMarkLayer.tsx
git commit -m "feat(workspace): RegionMarkLayer projects region chips over canvas"
```

### Task 15: Wire `RegionMarkLayer` and anchored `StickyInspector` into `WorkspaceView`

**Files:**
- Modify: `neko-web/src/views/WorkspaceView.tsx`
- Modify: `neko-web/src/components/workspace/StickyInspector.tsx`

- [ ] **Step 1: Add `anchorRect` prop to StickyInspector**

In `StickyInspector.tsx`:

```tsx
import type { ScreenRect } from "./projection";

interface Props {
  region: TextRegion;
  regionIndex: number;
  ocr?: RecognizedText;
  translation?: TranslatedText;
  anchorRect: ScreenRect | null;
  onPin: () => void;
  onDelete: () => void;
}

export default function StickyInspector({ anchorRect, ...rest }: Props) {
  const style: React.CSSProperties = anchorRect
    ? {
        left: clamp(anchorRect.left + anchorRect.width + 12, 12, 99999),
        top:  clamp(anchorRect.top, 12, 99999),
      }
    : { right: 24, bottom: 28 };
  return (
    <div
      className="absolute w-[232px] px-4 py-3.5 shadow-sticky font-sans text-[11px]"
      style={{
        ...style,
        background: "var(--color-stickynote)",
        color: "var(--color-stickynote-ink)",
        transform: "rotate(-1.5deg)",
      }}
    >
      {/* …existing body, unchanged… */}
    </div>
  );
}

function clamp(v: number, lo: number, hi: number) {
  return Math.max(lo, Math.min(hi, v));
}
```

The clamping is intentionally one-sided here — keeping the sticky from leaking off the left/top is enough; the existing canvas container clips the right/bottom via `overflow-hidden`.

- [ ] **Step 2: Track imageSize in WorkspaceView and mount RegionMarkLayer**

In `WorkspaceView.tsx`:

```tsx
import RegionMarkLayer from "../components/workspace/RegionMarkLayer";
import { useRegionScreenRect } from "../components/workspace/projection";

// …inside the component, alongside the other useState calls:
const [imageSize, setImageSize] = useState<{width: number; height: number} | null>(null);

const selectedRegion = selectedIdx != null ? regions[selectedIdx] : null;
const anchorRect = useRegionScreenRect(selectedRegion, imageSize);
```

Then in the JSX, wire `onImageLoad` to `setImageSize`, mount `RegionMarkLayer`, and pass `anchorRect` to `StickyInspector`:

```tsx
<main className="relative flex-1 overflow-hidden flex items-center justify-center">
  <Canvas
    pageId={pageId}
    regions={regions}
    onRegionSelect={(idx) => selectRegion(idx)}
    onRegionsChange={persistRegions}
    onImageLoad={setImageSize}
  />
  <RegionMarkLayer regions={regions} imageSize={imageSize} />
  <CanvasToolStrip />
  {selectedRegion && !regionPinned && (
    <StickyInspector
      region={selectedRegion}
      regionIndex={selectedIdx!}
      ocr={ocrData?.texts[selectedIdx!]}
      translation={translationData?.translations[selectedIdx!]}
      anchorRect={anchorRect}
      onPin={() => setRegionPinned(true)}
      onDelete={() => persistRegions(regions.filter((_, i) => i !== selectedIdx))}
    />
  )}
</main>
```

- [ ] **Step 3: Build**

```bash
npm run build
```

Expected: success.

- [ ] **Step 4: Test suite + dev-server smoke test**

```bash
npx vitest run
npm run dev > /tmp/vite.log 2>&1 &
sleep 4
curl -sf -o /dev/null -w "HTTP %{http_code}\n" http://localhost:5173/
pkill -f vite
```

Expected: vitest PASS; HTTP 200.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/views/WorkspaceView.tsx neko-web/src/components/workspace/StickyInspector.tsx
git commit -m "feat(workspace): mount RegionMarkLayer + anchor StickyInspector to selected region"
```

---

## Phase 6 — Chapter export

### Task 16: `useChapterExport` hook (CBZ + PNG zip)

**Files:**
- Create: `neko-web/src/hooks/useChapterExport.ts`
- Create: `neko-web/src/hooks/__tests__/useChapterExport.test.ts`

- [ ] **Step 1: Write the failing test**

Create `neko-web/src/hooks/__tests__/useChapterExport.test.ts`:

```ts
import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, act } from "@testing-library/react";
import "fake-indexeddb/auto";
import JSZip from "jszip";

import { useChapterExport } from "../useChapterExport";
import { libraryDb, _resetDbForTesting } from "../../db/libraryDb";

beforeEach(() => {
  _resetDbForTesting();
});

async function seedChapter(): Promise<string> {
  const db = await libraryDb();
  await db.put("series", {
    id: "s1", name: "Test", sourceLanguage: "ja", targetLanguage: "en",
    createdAt: new Date(), updatedAt: new Date(),
  });
  await db.put("chapters", {
    id: "c1", seriesId: "s1", number: 1, pageIds: ["p1", "p2"],
    createdAt: new Date(), updatedAt: new Date(),
  });
  await db.put("pages", { id: "p1", chapterId: "c1", serverPageId: "srv1", sortOrder: 0 });
  await db.put("pages", { id: "p2", chapterId: "c1", serverPageId: "srv2", sortOrder: 1 });
  return "c1";
}

describe("useChapterExport", () => {
  it("packs render artifacts into a CBZ with zero-padded names", async () => {
    vi.spyOn(await import("../../api/client"), "api", "get").mockReturnValue({
      getPage: vi.fn().mockResolvedValue({ completedStages: ["render"] }),
      getArtifactBlob: vi.fn().mockResolvedValue(new Blob([new Uint8Array([1, 2, 3])], { type: "image/png" })),
      getOriginalImage: vi.fn(),
    } as any);

    const chapterId = await seedChapter();
    const { result } = renderHook(() => useChapterExport());

    let blob: Blob | null = null;
    await act(async () => {
      blob = await result.current.start(chapterId, "cbz");
    });
    expect(blob).not.toBeNull();
    const zip = await JSZip.loadAsync(blob!);
    expect(Object.keys(zip.files).sort()).toEqual(["001.png", "002.png"]);
  });

  it("falls back to original image when render artifact is missing", async () => {
    const getArtifactBlob = vi.fn().mockResolvedValue(new Blob([new Uint8Array([1])], { type: "image/png" }));
    const getOriginalImage = vi.fn().mockResolvedValue(new Blob([new Uint8Array([9, 9, 9])], { type: "image/png" }));
    vi.spyOn(await import("../../api/client"), "api", "get").mockReturnValue({
      getPage: vi.fn()
        .mockResolvedValueOnce({ completedStages: ["render"] })
        .mockResolvedValueOnce({ completedStages: [] }),
      getArtifactBlob,
      getOriginalImage,
    } as any);

    const chapterId = await seedChapter();
    const { result } = renderHook(() => useChapterExport());

    await act(async () => {
      await result.current.start(chapterId, "cbz");
    });
    expect(getOriginalImage).toHaveBeenCalledWith("srv2");
  });
});
```

- [ ] **Step 2: Run the failing tests**

```bash
cd neko-web
npx vitest run src/hooks/__tests__/useChapterExport.test.ts
```

Expected: FAIL (hook does not exist).

- [ ] **Step 3: Create the hook (CBZ + PNG zip only — PDF + JPEG land in later tasks)**

Create `neko-web/src/hooks/useChapterExport.ts`:

```ts
import { useCallback, useRef, useState } from "react";
import JSZip from "jszip";
import { api } from "../api/client";
import { libraryDb } from "../db/libraryDb";
import type { LibraryPage } from "../db/libraryDb";

export type ExportFormat = "cbz" | "pdf" | "png" | "jpeg";

export interface ExportProgress {
  done: number;
  total: number;
  phase: "fetching" | "encoding" | "packaging" | "complete";
}

interface Result {
  start: (chapterId: string, format: ExportFormat) => Promise<Blob | null>;
  cancel: () => void;
  progress: ExportProgress | null;
}

async function loadPagesForChapter(chapterId: string): Promise<LibraryPage[]> {
  const db = await libraryDb();
  const pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
  pages.sort((a, b) => a.sortOrder - b.sortOrder);
  return pages;
}

async function fetchPageBlob(serverPageId: string): Promise<Blob> {
  const detail = await api.getPage(serverPageId);
  const completed = new Set(detail.completedStages);
  return completed.has("render")
    ? await api.getArtifactBlob(serverPageId, "render")
    : await api.getOriginalImage(serverPageId);
}

function pageName(sortOrder: number, ext: "png" | "jpg"): string {
  return `${String(sortOrder + 1).padStart(3, "0")}.${ext}`;
}

export function useChapterExport(): Result {
  const [progress, setProgress] = useState<ExportProgress | null>(null);
  const cancelledRef = useRef(false);

  const start = useCallback(async (chapterId: string, format: ExportFormat): Promise<Blob | null> => {
    cancelledRef.current = false;
    const pages = await loadPagesForChapter(chapterId);
    const total = pages.length;
    if (total === 0) {
      setProgress(null);
      return null;
    }

    setProgress({ done: 0, total, phase: "fetching" });
    const blobs: Blob[] = [];
    for (const [i, p] of pages.entries()) {
      if (cancelledRef.current) { setProgress(null); return null; }
      blobs.push(await fetchPageBlob(p.serverPageId));
      setProgress({ done: i + 1, total, phase: "fetching" });
    }

    if (format === "cbz" || format === "png") {
      setProgress({ done: 0, total, phase: "packaging" });
      const zip = new JSZip();
      pages.forEach((p, i) => zip.file(pageName(p.sortOrder, "png"), blobs[i]));
      const out = await zip.generateAsync({ type: "blob" });
      setProgress({ done: total, total, phase: "complete" });
      return out;
    }

    // Other formats land in later tasks.
    setProgress(null);
    throw new Error(`format not yet implemented: ${format}`);
  }, []);

  const cancel = useCallback(() => {
    cancelledRef.current = true;
  }, []);

  return { start, cancel, progress };
}
```

- [ ] **Step 4: Run the tests — expect PASS**

```bash
npx vitest run src/hooks/__tests__/useChapterExport.test.ts
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/hooks/useChapterExport.ts neko-web/src/hooks/__tests__/useChapterExport.test.ts
git commit -m "feat(neko-web): useChapterExport hook with CBZ + PNG zip support"
```

### Task 17: Add JPEG-zip support to the hook

**Files:**
- Modify: `neko-web/src/hooks/useChapterExport.ts`
- Modify: `neko-web/src/hooks/__tests__/useChapterExport.test.ts`

- [ ] **Step 1: Write the failing test**

Append to `useChapterExport.test.ts`:

```ts
it("re-encodes pages as JPEG when format=jpeg", async () => {
  vi.spyOn(await import("../../api/client"), "api", "get").mockReturnValue({
    getPage: vi.fn().mockResolvedValue({ completedStages: ["render"] }),
    getArtifactBlob: vi.fn().mockResolvedValue(
      new Blob([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], { type: "image/png" }),
    ),
    getOriginalImage: vi.fn(),
  } as any);
  const chapterId = await seedChapter();
  const { result } = renderHook(() => useChapterExport());

  let blob: Blob | null = null;
  await act(async () => {
    blob = await result.current.start(chapterId, "jpeg");
  });
  expect(blob).not.toBeNull();
  const zip = await JSZip.loadAsync(blob!);
  expect(Object.keys(zip.files).sort()).toEqual(["001.jpg", "002.jpg"]);
});
```

In a vitest jsdom environment `createImageBitmap` may not exist. The hook code below uses a feature check and falls back to passing the raw blob through when the JPEG re-encoder is unavailable, so the test asserts only on filenames, not on actual JPEG-ness.

- [ ] **Step 2: Run the failing test**

```bash
npx vitest run src/hooks/__tests__/useChapterExport.test.ts -t "format=jpeg"
```

Expected: FAIL.

- [ ] **Step 3: Add JPEG re-encoder + format branch**

In `useChapterExport.ts`, add at module scope (above the hook):

```ts
async function reencodeAsJpeg(blob: Blob, quality = 0.7): Promise<Blob> {
  // Fall back to the original blob in test environments that lack OffscreenCanvas/createImageBitmap.
  if (typeof createImageBitmap === "undefined" || typeof OffscreenCanvas === "undefined") {
    return blob;
  }
  const bitmap = await createImageBitmap(blob);
  const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
  const ctx = canvas.getContext("2d");
  if (!ctx) return blob;
  ctx.drawImage(bitmap, 0, 0);
  bitmap.close();
  return canvas.convertToBlob({ type: "image/jpeg", quality });
}
```

In `start`, after the fetching loop and before the existing `cbz | png` branch, add:

```ts
if (format === "jpeg") {
  setProgress({ done: 0, total, phase: "encoding" });
  const jpegs: Blob[] = [];
  for (const [i, b] of blobs.entries()) {
    if (cancelledRef.current) { setProgress(null); return null; }
    jpegs.push(await reencodeAsJpeg(b, 0.7));
    setProgress({ done: i + 1, total, phase: "encoding" });
  }
  setProgress({ done: 0, total, phase: "packaging" });
  const zip = new JSZip();
  pages.forEach((p, i) => zip.file(pageName(p.sortOrder, "jpg"), jpegs[i]));
  const out = await zip.generateAsync({ type: "blob" });
  setProgress({ done: total, total, phase: "complete" });
  return out;
}
```

- [ ] **Step 4: Run the tests — expect PASS**

```bash
npx vitest run src/hooks/__tests__/useChapterExport.test.ts
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/hooks/useChapterExport.ts neko-web/src/hooks/__tests__/useChapterExport.test.ts
git commit -m "feat(neko-web): useChapterExport supports JPEG re-encoding"
```

### Task 18: Add PDF support to the hook

**Files:**
- Modify: `neko-web/src/hooks/useChapterExport.ts`
- Modify: `neko-web/src/hooks/__tests__/useChapterExport.test.ts`

- [ ] **Step 1: Write the failing test**

Append to `useChapterExport.test.ts`:

```ts
it("returns a PDF blob when format=pdf", async () => {
  vi.spyOn(await import("../../api/client"), "api", "get").mockReturnValue({
    getPage: vi.fn().mockResolvedValue({ completedStages: ["render"] }),
    getArtifactBlob: vi.fn().mockResolvedValue(
      new Blob([new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])], { type: "image/png" }),
    ),
    getOriginalImage: vi.fn(),
  } as any);

  const chapterId = await seedChapter();
  const { result } = renderHook(() => useChapterExport());

  let blob: Blob | null = null;
  await act(async () => {
    blob = await result.current.start(chapterId, "pdf");
  });
  expect(blob).not.toBeNull();
  expect(blob!.type).toContain("pdf");
});
```

- [ ] **Step 2: Run the failing test**

```bash
npx vitest run src/hooks/__tests__/useChapterExport.test.ts -t "format=pdf"
```

Expected: FAIL.

- [ ] **Step 3: Add PDF branch**

In `useChapterExport.ts`, import jsPDF:

```ts
import jsPDF from "jspdf";
```

Add a helper at module scope:

```ts
async function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = reject;
    reader.readAsDataURL(blob);
  });
}

async function imageDims(blob: Blob): Promise<{ w: number; h: number }> {
  const url = URL.createObjectURL(blob);
  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = reject;
      el.src = url;
    });
    return { w: img.naturalWidth, h: img.naturalHeight };
  } finally {
    URL.revokeObjectURL(url);
  }
}

function fitInside(src: { w: number; h: number }, box: { w: number; h: number }) {
  const ratio = Math.min(box.w / src.w, box.h / src.h);
  return { w: src.w * ratio, h: src.h * ratio };
}
```

In `start`, before the existing `cbz | png` branch, add:

```ts
if (format === "pdf") {
  const PAGE_W = 210, PAGE_H = 297, MARGIN = 5;
  const pdf = new jsPDF({ unit: "mm", format: "a4" });
  setProgress({ done: 0, total, phase: "packaging" });
  for (const [i, b] of blobs.entries()) {
    if (cancelledRef.current) { setProgress(null); return null; }
    const dataUrl = await blobToDataUrl(b);
    const dims = await imageDims(b);
    const fit = fitInside({ w: dims.w, h: dims.h }, { w: PAGE_W - 2 * MARGIN, h: PAGE_H - 2 * MARGIN });
    if (i > 0) pdf.addPage();
    pdf.addImage(dataUrl, "PNG", (PAGE_W - fit.w) / 2, (PAGE_H - fit.h) / 2, fit.w, fit.h);
    setProgress({ done: i + 1, total, phase: "packaging" });
  }
  const out = pdf.output("blob");
  setProgress({ done: total, total, phase: "complete" });
  return out;
}
```

`new Image()` and `FileReader` are jsdom-supported, so the test runs in CI without browser shims. If jsdom doesn't paint `img.naturalWidth`, the dims fall back to 0 — handle that case by clamping `ratio` to a positive value:

```ts
function fitInside(src: { w: number; h: number }, box: { w: number; h: number }) {
  const w = src.w || 1, h = src.h || 1;
  const ratio = Math.min(box.w / w, box.h / h);
  return { w: w * ratio, h: h * ratio };
}
```

- [ ] **Step 4: Run the tests — expect PASS**

```bash
npx vitest run src/hooks/__tests__/useChapterExport.test.ts
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/hooks/useChapterExport.ts neko-web/src/hooks/__tests__/useChapterExport.test.ts
git commit -m "feat(neko-web): useChapterExport supports PDF output"
```

### Task 19: Wire `useChapterExport` into `ExportDialog`

**Files:**
- Modify: `neko-web/src/components/overlays/ExportDialog.tsx`

- [ ] **Step 1: Read the current ExportDialog to find the format-selector and Export button**

```bash
sed -n '1,60p' neko-web/src/components/overlays/ExportDialog.tsx
```

Note where the user picks a format and where the primary button lives.

- [ ] **Step 2: Wire the hook in**

In `ExportDialog.tsx`, add:

```tsx
import { useChapterExport, type ExportFormat } from "../../hooks/useChapterExport";
import { useState } from "react";
```

Inside the component, alongside any existing state:

```tsx
const [format, setFormat] = useState<ExportFormat>("cbz");
const { start, cancel, progress } = useChapterExport();
```

`chapterId` must be passed into `ExportDialog` as a prop. If it isn't already, add:

```tsx
interface Props {
  open: boolean;
  onClose: () => void;
  chapterId: string;       // NEW
  chapterName?: string;
}
```

Add the export handler:

```tsx
async function handleExport() {
  const blob = await start(chapterId, format);
  if (!blob) return;
  const url = URL.createObjectURL(blob);
  const ext = format === "cbz" ? "cbz" : format === "pdf" ? "pdf" : "zip";
  const a = document.createElement("a");
  a.href = url;
  a.download = `chapter.${ext}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  onClose();
}
```

Wire the existing format-chips to `setFormat` and the existing Export button's `onClick` to `handleExport`. If `progress` is non-null, show a progress strip with `progress.phase` as the label and `(progress.done / progress.total)` as the fill ratio. Show a "Cancel" button next to it that calls `cancel`. Disable the format chips and the main Export button while `progress` is non-null.

A minimal progress strip:

```tsx
{progress && (
  <div className="mt-4">
    <div className="font-serif italic text-[12px] text-ink-3 mb-1">
      {progress.phase} · {progress.done} / {progress.total}
    </div>
    <div className="h-1 bg-rule-soft rounded-full">
      <div
        className="h-full bg-ink-2 rounded-full transition-[width]"
        style={{ width: `${(progress.done / Math.max(1, progress.total)) * 100}%` }}
      />
    </div>
    <button onClick={cancel} className="mt-2 text-[12px] italic text-hanko-dk hover:text-hanko">
      cancel
    </button>
  </div>
)}
```

- [ ] **Step 3: Update every caller to pass `chapterId`**

```bash
cd neko-web
grep -rn "<ExportDialog" src/
```

For each caller, ensure they pass `chapterId`. The dialog used to be called only from the workspace, where the active page's chapterId is already known (see `WorkspaceView.tsx` which stores it as `chapterId`).

- [ ] **Step 4: Build + test**

```bash
npm run build
npx vitest run
```

Expected: build succeeds, tests pass.

- [ ] **Step 5: Smoke the dev server**

```bash
npm run dev > /tmp/vite.log 2>&1 &
sleep 4
curl -sf -o /dev/null -w "HTTP %{http_code}\n" http://localhost:5173/
pkill -f vite
```

Expected: HTTP 200.

- [ ] **Step 6: Commit**

```bash
git add neko-web/src/components/overlays/ExportDialog.tsx \
        neko-web/src/views/WorkspaceView.tsx
git commit -m "feat(neko-web): wire ExportDialog to useChapterExport with progress + cancel"
```

---

## Phase 7 — Whole-tree validation

### Task 20: Run everything, fix anything, commit

- [ ] **Step 1: Run the full server test suite**

```bash
cd neko-server
pytest
```

Expected: all green. If anything fails, fix it and re-run.

- [ ] **Step 2: Run the full client test suite**

```bash
cd neko-web
npx vitest run
```

Expected: all green.

- [ ] **Step 3: Lint check**

```bash
npm run lint
```

Expected: no new errors over the count we landed on `feat/readers-desk-ui` (the UI commit landed at 14 errors, all pre-existing patterns). New errors introduced by these tasks must be fixed.

- [ ] **Step 4: Build + dev-server smoke**

```bash
npm run build
npm run dev > /tmp/vite.log 2>&1 &
sleep 4
curl -sf -o /dev/null -w "HTTP %{http_code}\n" http://localhost:5173/
pkill -f vite
```

Expected: build succeeds; HTTP 200.

- [ ] **Step 5: Acceptance pass against the spec**

Walk through each acceptance criterion in `docs/superpowers/specs/2026-05-20-readers-desk-backend-design.md` and tick them off mentally:

- [ ] Uploading produces `thumbnail.jpg`.
- [ ] `GET /pages/{id}/image` works for current + legacy sessions.
- [ ] `GET /pages/{id}/thumbnail` works for current + legacy sessions.
- [ ] PageThumb fetches thumbs and caches in IndexedDB.
- [ ] `POST /pages/{id}/cancel` cancels in-flight runs idempotently.
- [ ] `WorkspaceView` reacts to `run_cancelled` SSE.
- [ ] `RegionMarkLayer` renders + repositions with pan/zoom.
- [ ] `StickyInspector` anchors to selected region.
- [ ] `ExportDialog` exports CBZ / PDF / PNG zip / JPEG zip with progress + cancel.
- [ ] Untranslated pages export as original.
- [ ] No build / lint / test regressions.

- [ ] **Step 6: Final commit (if any pending changes)**

```bash
git status
# if anything is pending, commit it
git add -A
git commit -m "chore: post-implementation fixes"
```

---

## Done state

Every checkbox above is ticked. The four open items from the Reader's Desk handoff are resolved. The branch `feat/readers-desk-ui` is ready to merge to `main`.
