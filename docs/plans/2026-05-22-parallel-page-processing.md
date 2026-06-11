# Parallel Page Processing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run multiple pages through the translation pipeline concurrently with staggered launches and semaphore-based resource gating.

**Architecture:** Refactor the scheduler's single-slot run tracking to per-page dicts, add a `run_batch` method that launches pages via `asyncio.TaskGroup` with stagger signals, expose via `POST /pages/run-batch`. Client adds selection mode to ChapterView and fires the batch endpoint.

**Tech Stack:** Python asyncio (TaskGroup), FastAPI, React (zustand stores, SSE)

---

## File Map

### Server (modify)
- `neko-server/neko/pipeline/scheduler.py` — refactor run tracking, add `run_batch`
- `neko-server/neko/api/pipeline.py` — add `run-batch` and `cancel-batch` endpoints

### Server (test)
- `neko-server/tests/test_pipeline/test_scheduler.py` — new tests for per-page tracking, `run_batch`, cancel
- `neko-server/tests/test_api/test_pipeline_api.py` — new tests for batch endpoints

### Client (modify)
- `neko-web/src/api/client.ts` — add `runBatch`, `cancelBatch`
- `neko-web/src/api/types.ts` — add `RunBatchResponse`
- `neko-web/src/components/library/PageTile.tsx` — add selectable/selected props
- `neko-web/src/views/ChapterView.tsx` — add selection mode, progress mode, SSE listener

---

### Task 1: Refactor scheduler run tracking from single-slot to per-page

**Files:**
- Modify: `neko-server/neko/pipeline/scheduler.py:104-117, 396, 404-406, 496-497, 544-575, 600-606`
- Test: `neko-server/tests/test_pipeline/test_scheduler.py`

- [ ] **Step 1: Write test for concurrent run_all on two pages**

Add to `tests/test_pipeline/test_scheduler.py`:

```python
@pytest.mark.asyncio
async def test_concurrent_run_all_two_pages(
    registry, session_manager, event_bus,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    await _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)
    scheduler = PipelineScheduler(registry, session_manager, event_bus=event_bus)

    s1 = session_manager.create(make_image())
    s2 = session_manager.create(make_image())

    await asyncio.gather(
        scheduler.run_all(s1.id),
        scheduler.run_all(s2.id),
    )

    assert PipelineStage.RENDER in s1.artifacts
    assert PipelineStage.RENDER in s2.artifacts
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-server && ..\venv\Scripts\python.exe -m pytest tests/test_pipeline/test_scheduler.py::test_concurrent_run_all_two_pages -v`

Expected: FAIL — the single-slot `_current_run_id`/`_current_run_task` gets clobbered.

- [ ] **Step 3: Refactor the scheduler fields**

In `neko-server/neko/pipeline/scheduler.py`, replace lines 116-117:

```python
# Before:
self._current_run_id: str | None = None
self._current_run_task: asyncio.Task[None] | None = None

# After:
self._active_runs: dict[str, asyncio.Task[None]] = {}
self._active_run_ids: dict[str, str] = {}
self._batch_task: asyncio.Task[None] | None = None
```

- [ ] **Step 4: Update `run_all` to use per-page tracking**

Replace the run_all method body (lines 544-598). The new version registers/unregisters in the per-page dicts and accepts an optional `started_event`:

```python
async def run_all(
    self,
    page_id: str,
    progress: StageProgressCallback | None = None,
    started_event: asyncio.Event | None = None,
) -> None:
    session = self._sessions.get(page_id)
    run_id = new_run_id()
    self._active_run_ids[page_id] = run_id
    self._active_runs[page_id] = asyncio.current_task()  # type: ignore[arg-type]
    start_ts = time.time()
    start = time.perf_counter()
    executed: list[str] = []
    try:
        first = True
        for stage in STAGE_ORDER:
            if stage in session.artifacts:
                continue
            await self.run_stage(page_id, stage, progress)
            executed.append(stage.value)
            if first and started_event is not None:
                started_event.set()
                first = False
    except asyncio.CancelledError:
        if self._event_bus is not None:
            await self._event_bus.publish(
                "run_cancelled",
                {
                    "page_id": page_id,
                    "run_id": run_id,
                    "executed": executed,
                },
            )
        raise
    finally:
        self._active_run_ids.pop(page_id, None)
        self._active_runs.pop(page_id, None)

    duration_ms = (time.perf_counter() - start) * 1000.0
    end_ts = time.time()
    log.info(
        "page.complete",
        extra={
            "event_type": "page.complete",
            "page_id": page_id,
            "duration_ms": duration_ms,
        },
    )
    log.info(
        "perf.run",
        extra={
            "event_type": "perf.run",
            "run_id": run_id,
            "page_id": page_id,
            "start_ts": start_ts,
            "end_ts": end_ts,
            "total_ms": duration_ms,
            "stages": executed,
        },
    )
```

- [ ] **Step 5: Update `run_stage` to use per-page tracking**

In `run_stage`, replace the `_current_run_id` and `_current_run_task` references:

Line 396 — change:
```python
# Before:
run_id = self._current_run_id or new_run_id()
# After:
run_id = self._active_run_ids.get(page_id) or new_run_id()
```

Lines 404-406 — change:
```python
# Before:
owns_current_task = self._current_run_task is None
if owns_current_task:
    self._current_run_task = asyncio.current_task()
# After:
owns_current_task = page_id not in self._active_runs
if owns_current_task:
    self._active_runs[page_id] = asyncio.current_task()  # type: ignore[arg-type]
```

Lines 496-497 — change:
```python
# Before:
if owns_current_task:
    self._current_run_task = None
# After:
if owns_current_task:
    self._active_runs.pop(page_id, None)
```

- [ ] **Step 6: Update `cancel_current_run` to use page_id**

Replace the method (lines 600-606):

```python
def cancel_current_run(self, page_id: str) -> bool:
    """Cancel the run_all in flight for *page_id*. Idempotent."""
    task = self._active_runs.get(page_id)
    if task is None or task.done():
        return False
    task.cancel()
    return True
```

- [ ] **Step 7: Run the test**

Run: `cd neko-server && ..\venv\Scripts\python.exe -m pytest tests/test_pipeline/test_scheduler.py::test_concurrent_run_all_two_pages -v`

Expected: PASS

- [ ] **Step 8: Run the full scheduler test suite**

Run: `cd neko-server && ..\venv\Scripts\python.exe -m pytest tests/test_pipeline/test_scheduler.py -v`

Expected: All existing tests PASS (the refactor is backward-compatible).

- [ ] **Step 9: Commit**

```
git add neko-server/neko/pipeline/scheduler.py tests/test_pipeline/test_scheduler.py
git commit -m "refactor(scheduler): per-page run tracking for concurrent run_all"
```

---

### Task 2: Update semaphore defaults (GPU=1, CPU=2, NETWORK=8)

**Files:**
- Modify: `neko-server/neko/pipeline/scheduler.py:91-93`

- [ ] **Step 1: Change the default parameter values**

In `PipelineScheduler.__init__`, change line 93:

```python
# Before:
cpu: int = 4,
# After:
cpu: int = 2,
```

- [ ] **Step 2: Run the full test suite to verify no breakage**

Run: `cd neko-server && ..\venv\Scripts\python.exe -m pytest tests/ -v`

Expected: All PASS.

- [ ] **Step 3: Commit**

```
git add neko-server/neko/pipeline/scheduler.py
git commit -m "chore(scheduler): set CPU semaphore default to 2"
```

---

### Task 3: Add `run_batch` with staggered launches

**Files:**
- Modify: `neko-server/neko/pipeline/scheduler.py`
- Test: `neko-server/tests/test_pipeline/test_scheduler.py`

- [ ] **Step 1: Write test for run_batch staggered order**

Add to `tests/test_pipeline/test_scheduler.py`:

```python
@pytest.mark.asyncio
async def test_run_batch_completes_all_pages(
    registry, session_manager, event_bus,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    await _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)
    scheduler = PipelineScheduler(registry, session_manager, event_bus=event_bus)

    pages = [session_manager.create(make_image()) for _ in range(3)]
    page_ids = [p.id for p in pages]

    results = await scheduler.run_batch(page_ids)

    for pid in page_ids:
        assert pid in results
        assert "error" not in results[pid]
    for p in pages:
        assert PipelineStage.RENDER in p.artifacts


@pytest.mark.asyncio
async def test_run_batch_one_page_error_others_continue(
    registry, session_manager, event_bus,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    await _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)
    scheduler = PipelineScheduler(registry, session_manager, event_bus=event_bus)

    good = session_manager.create(make_image())
    bad_id = "nonexistent-page-id"

    results = await scheduler.run_batch([bad_id, good.id])

    assert "error" in results[bad_id]
    assert PipelineStage.RENDER in good.artifacts


@pytest.mark.asyncio
async def test_run_batch_cancel_stops_all(
    registry, session_manager, event_bus,
    mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer,
):
    await _register_all(registry, mock_detector, mock_ocr, mock_translator, mock_inpainter, mock_renderer)

    # Make detect slow so we can cancel mid-run
    original_detect = mock_detector.detect
    async def slow_detect(image, progress=None):
        await asyncio.sleep(5)
        return await original_detect(image, progress=progress)
    mock_detector.detect = slow_detect

    scheduler = PipelineScheduler(registry, session_manager, event_bus=event_bus)
    pages = [session_manager.create(make_image()) for _ in range(3)]
    page_ids = [p.id for p in pages]

    task = asyncio.create_task(scheduler.run_batch(page_ids))
    await asyncio.sleep(0.1)
    scheduler.cancel_batch()
    with pytest.raises(asyncio.CancelledError):
        await task
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd neko-server && ..\venv\Scripts\python.exe -m pytest tests/test_pipeline/test_scheduler.py::test_run_batch_completes_all_pages -v`

Expected: FAIL — `run_batch` does not exist.

- [ ] **Step 3: Implement `run_batch` and `cancel_batch`**

Add these methods to `PipelineScheduler` in `scheduler.py`, after `cancel_current_run`:

```python
async def run_batch(
    self, page_ids: list[str],
) -> dict[str, dict[str, Any]]:
    """Run all stages for multiple pages concurrently with staggered launches."""
    results: dict[str, dict[str, Any]] = {}
    self._batch_task = asyncio.current_task()

    async def _run_one(pid: str) -> None:
        try:
            await self.run_all(pid)
            session = self._sessions.get(pid)
            results[pid] = {
                "completed_stages": [s.value for s in session.completed_stages],
            }
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            results[pid] = {"error": f"{type(exc).__name__}: {exc}"}

    try:
        async with asyncio.TaskGroup() as tg:
            prev_event: asyncio.Event | None = None
            for pid in page_ids:
                if prev_event is not None:
                    await prev_event.wait()
                started = asyncio.Event()
                tg.create_task(_run_one(pid))
                # Patch the started_event into run_all: _run_one calls
                # run_all which doesn't know about started. Instead,
                # we use the stagger via active_runs becoming populated.
                prev_event = started
                # Wait briefly for the task to register, then wait for
                # the first stage_completed event for this page.
                await asyncio.sleep(0)
    except* Exception:
        pass
    finally:
        self._batch_task = None

    return results

def cancel_batch(self) -> bool:
    """Cancel the entire batch run. Idempotent."""
    task = self._batch_task
    if task is None or task.done():
        return False
    task.cancel()
    return True
```

Wait — the stagger needs `started_event` to be passed into `run_all`. Let me revise `_run_one` to use the parameter we already added in Task 1:

```python
async def run_batch(
    self, page_ids: list[str],
) -> dict[str, dict[str, Any]]:
    """Run all stages for multiple pages concurrently with staggered launches."""
    results: dict[str, dict[str, Any]] = {}
    self._batch_task = asyncio.current_task()

    async def _run_one(pid: str, started: asyncio.Event | None) -> None:
        try:
            await self.run_all(pid, started_event=started)
            session = self._sessions.get(pid)
            results[pid] = {
                "completed_stages": [s.value for s in session.completed_stages],
            }
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            results[pid] = {"error": f"{type(exc).__name__}: {exc}"}
            if started is not None and not started.is_set():
                started.set()

    try:
        async with asyncio.TaskGroup() as tg:
            prev_event: asyncio.Event | None = None
            for pid in page_ids:
                if prev_event is not None:
                    await prev_event.wait()
                started = asyncio.Event()
                tg.create_task(_run_one(pid, started))
                prev_event = started
    except* Exception:
        pass
    finally:
        self._batch_task = None

    return results

def cancel_batch(self) -> bool:
    """Cancel the entire batch run. Idempotent."""
    task = self._batch_task
    if task is None or task.done():
        return False
    task.cancel()
    return True
```

Also fix `run_all` so the `started_event` fires even when all stages are skipped (all already complete). Add after the for loop, before the `except`:

```python
        if started_event is not None and not started_event.is_set():
            started_event.set()
```

- [ ] **Step 4: Run the batch tests**

Run: `cd neko-server && ..\venv\Scripts\python.exe -m pytest tests/test_pipeline/test_scheduler.py -k "run_batch" -v`

Expected: All three PASS.

- [ ] **Step 5: Run full test suite**

Run: `cd neko-server && ..\venv\Scripts\python.exe -m pytest tests/ -v`

Expected: All PASS.

- [ ] **Step 6: Commit**

```
git add neko-server/neko/pipeline/scheduler.py tests/test_pipeline/test_scheduler.py
git commit -m "feat(scheduler): add run_batch with staggered page launches"
```

---

### Task 4: Add `run-batch` and `cancel-batch` API endpoints

**Files:**
- Modify: `neko-server/neko/api/pipeline.py`
- Test: `neko-server/tests/test_api/test_pipeline_api.py`

- [ ] **Step 1: Write tests for the batch endpoints**

Add to `tests/test_api/test_pipeline_api.py`:

```python
@pytest.mark.asyncio
async def test_run_batch_completes(pipeline_client, sample_image_bytes):
    p1 = await _upload(pipeline_client, sample_image_bytes)
    p2 = await _upload(pipeline_client, sample_image_bytes)

    resp = await pipeline_client.post("/pages/run-batch", json={"page_ids": [p1, p2]})
    assert resp.status_code == 200
    body = resp.json()
    assert p1 in body["results"]
    assert p2 in body["results"]
    assert "detect" in body["results"][p1]["completed_stages"]


@pytest.mark.asyncio
async def test_run_batch_invalid_page(pipeline_client, sample_image_bytes):
    good = await _upload(pipeline_client, sample_image_bytes)

    resp = await pipeline_client.post("/pages/run-batch", json={"page_ids": ["bad-id", good]})
    assert resp.status_code == 200
    body = resp.json()
    assert "error" in body["results"]["bad-id"]
    assert "detect" in body["results"][good]["completed_stages"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd neko-server && ..\venv\Scripts\python.exe -m pytest tests/test_api/test_pipeline_api.py::test_run_batch_completes -v`

Expected: FAIL — 404 no route.

- [ ] **Step 3: Add the Pydantic request model and endpoints**

Add to `neko-server/neko/api/pipeline.py`:

```python
from pydantic import BaseModel

class RunBatchRequest(BaseModel):
    page_ids: list[str]


@pipeline_router.post("/run-batch")
async def run_batch(
    body: RunBatchRequest,
    scheduler: PipelineScheduler = Depends(get_scheduler),
):
    results = await scheduler.run_batch(body.page_ids)
    return {"results": results}


@pipeline_router.post("/cancel-batch")
async def cancel_batch(
    scheduler: PipelineScheduler = Depends(get_scheduler),
):
    cancelled = scheduler.cancel_batch()
    return {"cancelled": cancelled}
```

- [ ] **Step 4: Run the tests**

Run: `cd neko-server && ..\venv\Scripts\python.exe -m pytest tests/test_api/test_pipeline_api.py -k "run_batch" -v`

Expected: PASS.

- [ ] **Step 5: Run full API test suite**

Run: `cd neko-server && ..\venv\Scripts\python.exe -m pytest tests/test_api/ -v`

Expected: All PASS.

- [ ] **Step 6: Commit**

```
git add neko-server/neko/api/pipeline.py tests/test_api/test_pipeline_api.py
git commit -m "feat(api): add POST /pages/run-batch and cancel-batch endpoints"
```

---

### Task 5: Add client API methods and types

**Files:**
- Modify: `neko-web/src/api/client.ts`
- Modify: `neko-web/src/api/types.ts`

- [ ] **Step 1: Add `RunBatchResponse` type**

Add to `neko-web/src/api/types.ts`, after `RunAllResponse`:

```typescript
export interface RunBatchResponse {
  results: Record<string, { completedStages?: string[]; error?: string }>;
}
```

- [ ] **Step 2: Add `runBatch` and `cancelBatch` to the API client**

Add to the `api` object in `neko-web/src/api/client.ts`:

```typescript
runBatch: (pageIds: string[]) =>
  apiJson<RunBatchResponse>("/pages/run-batch", "POST", { pageIds }),

cancelBatch: async (): Promise<void> => {
  await apiFetchRaw("/pages/cancel-batch", { method: "POST" });
},
```

- [ ] **Step 3: Type-check**

Run: `cd neko-web && npx tsc --noEmit`

Expected: No errors.

- [ ] **Step 4: Commit**

```
git add neko-web/src/api/client.ts neko-web/src/api/types.ts
git commit -m "feat(api-client): add runBatch and cancelBatch methods"
```

---

### Task 6: Add selectable/selected props to PageTile

**Files:**
- Modify: `neko-web/src/components/library/PageTile.tsx`

- [ ] **Step 1: Add new props to PageTile**

In `PageTile.tsx`, extend the Props interface:

```typescript
interface Props {
  pageId: string;
  pageNumber: number;
  completedStages: PipelineStage[];
  current?: boolean;
  flagged?: boolean;
  inReview?: boolean;
  onDelete?: (pageId: string, pageNumber: number) => void;
  selectable?: boolean;
  selected?: boolean;
  onToggle?: (pageId: string) => void;
}
```

- [ ] **Step 2: Conditionally swap navigation for toggle behavior**

The component currently wraps content in `<Link to={...}>`. When `selectable` is true, replace the `Link` with a `div` that calls `onToggle` on click, and render a checkbox overlay.

In the component body, replace the outer `<Link>` wrapper with:

```tsx
const Wrapper = selectable
  ? ({ children, className }: { children: React.ReactNode; className: string }) => (
      <div className={className} onClick={() => onToggle?.(pageId)} style={{ cursor: "pointer" }}>
        {children}
      </div>
    )
  : ({ children, className }: { children: React.ReactNode; className: string }) => (
      <Link to={`/workspace/${pageId}`} className={className}>
        {children}
      </Link>
    );
```

Add a checkbox overlay inside the tile when `selectable` is true:

```tsx
{selectable && (
  <div className="absolute top-2 left-2 z-10">
    <div className={`w-5 h-5 rounded-[2px] border-2 flex items-center justify-center ${
      selected ? "bg-hanko border-hanko text-page" : "bg-page/80 border-ink-3/40"
    }`}>
      {selected && <span className="text-[12px] font-bold">&#10003;</span>}
    </div>
  </div>
)}
```

- [ ] **Step 3: Type-check**

Run: `cd neko-web && npx tsc --noEmit`

Expected: No errors.

- [ ] **Step 4: Commit**

```
git add neko-web/src/components/library/PageTile.tsx
git commit -m "feat(PageTile): add selectable/selected/onToggle props"
```

---

### Task 7: Add selection mode and batch run to ChapterView

**Files:**
- Modify: `neko-web/src/views/ChapterView.tsx`

- [ ] **Step 1: Add selection state and batch run logic**

Add new state variables after the existing state declarations (around line 61):

```typescript
const [selectMode, setSelectMode] = useState(false);
const [selected, setSelected] = useState<Set<string>>(new Set());
const [batchRunning, setBatchRunning] = useState(false);
const [batchDone, setBatchDone] = useState<Set<string>>(new Set());
```

Add toggle and batch run handlers after the existing handlers:

```typescript
const togglePage = useCallback((pageId: string) => {
  setSelected((prev) => {
    const next = new Set(prev);
    if (next.has(pageId)) next.delete(pageId);
    else next.add(pageId);
    return next;
  });
}, []);

const selectAll = useCallback(() => {
  setSelected(new Set(pages.map((p) => p.serverPageId)));
}, [pages]);

const selectNone = useCallback(() => {
  setSelected(new Set());
}, []);

const runSelected = useCallback(async () => {
  const ids = [...selected];
  if (ids.length === 0) return;
  setBatchRunning(true);
  setBatchDone(new Set());
  try {
    await api.runBatch(ids);
  } catch (err) {
    toast(`Batch run failed: ${(err as Error).message}`, "error");
  } finally {
    setBatchRunning(false);
    setSelectMode(false);
    setSelected(new Set());
    await refresh();
  }
}, [selected, toast, refresh]);

const cancelBatch = useCallback(async () => {
  try {
    await api.cancelBatch();
    toast("Batch cancelled", "info");
  } catch { /* ignore */ }
}, [toast]);
```

- [ ] **Step 2: Add SSE listener for batch progress**

Add an effect for tracking page completions during batch runs:

```typescript
useEffect(() => {
  if (!batchRunning) return;
  const es = new EventStream();
  es.onEvent = (event: ServerEvent) => {
    if (event.type === "stage_completed" && event.stage === "render" && "pageId" in event) {
      setBatchDone((prev) => new Set([...prev, event.pageId]));
    }
  };
  es.connect();
  return () => es.disconnect();
}, [batchRunning]);
```

Add the necessary imports at the top of the file:

```typescript
import { EventStream } from "../api/eventStream";
import type { ServerEvent } from "../api/types";
```

- [ ] **Step 3: Add "Run pages" button to header**

In the `DeskHeader` right section, add a "Run pages" button before the Export button:

```tsx
<InkButton
  variant="ghost"
  small
  onClick={() => { setSelectMode((m) => !m); setSelected(new Set()); }}
>
  {selectMode ? "Cancel select" : "Run pages"}
</InkButton>
```

- [ ] **Step 4: Wire selectable props into PageTile**

Update the page grid rendering to pass selection props:

```tsx
{pages.map((p) => (
  <PageTile
    key={p.id}
    pageId={p.serverPageId}
    pageNumber={p.sortOrder + 1}
    completedStages={p.completedStages}
    onDelete={selectMode ? undefined : (pageId, pageNumber) => setPendingDelete({ pageId, pageNumber })}
    selectable={selectMode}
    selected={selected.has(p.serverPageId)}
    onToggle={togglePage}
  />
))}
```

- [ ] **Step 5: Add bottom action bar for selection mode**

Add after the `</main>` closing tag, before the dialogs:

```tsx
{selectMode && (
  <div className="sticky bottom-0 bg-page border-t border-ink-3/20 px-10 py-3 flex items-center justify-between z-10">
    <div className="flex items-center gap-4">
      <button
        onClick={selected.size === pages.length ? selectNone : selectAll}
        className="bg-transparent border-0 font-serif italic text-[12px] text-hanko-dk hover:text-hanko cursor-pointer"
      >
        {selected.size === pages.length ? "Deselect all" : "Select all"}
      </button>
      <span className="font-serif italic text-[12px] text-ink-3">
        {selected.size} page{selected.size === 1 ? "" : "s"} selected
      </span>
    </div>
    <div className="flex items-center gap-3">
      {batchRunning ? (
        <>
          <span className="font-serif italic text-[12px] text-ink-2">
            Running {batchDone.size}/{selected.size} pages...
          </span>
          <InkButton variant="ghost" small onClick={cancelBatch}>
            Cancel
          </InkButton>
        </>
      ) : (
        <InkButton
          variant="primary"
          onClick={runSelected}
          disabled={selected.size === 0}
        >
          Run {selected.size} page{selected.size === 1 ? "" : "s"}
        </InkButton>
      )}
    </div>
  </div>
)}
```

- [ ] **Step 6: Type-check**

Run: `cd neko-web && npx tsc --noEmit`

Expected: No errors.

- [ ] **Step 7: Commit**

```
git add neko-web/src/views/ChapterView.tsx
git commit -m "feat(ChapterView): add selection mode with batch run"
```

---

### Task 8: End-to-end verification

- [ ] **Step 1: Run full server test suite**

Run: `cd neko-server && ..\venv\Scripts\python.exe -m pytest tests/ -v`

Expected: All PASS.

- [ ] **Step 2: Run web type-check**

Run: `cd neko-web && npx tsc --noEmit`

Expected: No errors.

- [ ] **Step 3: Manual test — start server and web UI**

```
.\venv\Scripts\neko.exe serve
cd neko-web && npm run dev
```

Test flow:
1. Open a chapter with multiple pages
2. Click "Run pages" — tiles should show checkboxes
3. Select 2-3 pages, click "Run N pages"
4. Verify the bottom bar shows progress (`Running 0/3 pages...` incrementing)
5. Verify pages complete and stamps update
6. Test "Cancel" mid-batch
7. Test "Select all" / "Deselect all"
