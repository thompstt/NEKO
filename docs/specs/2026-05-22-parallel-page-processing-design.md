# Parallel Page Processing

Run multiple pages through the translation pipeline concurrently, with staggered launches and semaphore-based resource gating for consistent utilization.

## Context

The pipeline has five sequential stages per page: detect, ocr, translate, inpaint, render. Each stage uses one resource type: GPU, CPU, or NETWORK. Currently `run_all` processes one page at a time, leaving resources idle (e.g. GPU idles during translate, CPU idles during inpaint).

With concurrent pages and staggered launches, different stages for different pages overlap naturally, keeping all resources warm.

## Resource Map

| Provider         | Stage     | Resource | Backend          |
|------------------|-----------|----------|------------------|
| rtdetr-comic     | detect    | CPU      | ORT (CPU)        |
| ctd-segmenter    | detect    | CPU      | ORT (CPU)        |
| font-detector    | detect    | CPU      | ORT (CPU)        |
| manga-ocr        | ocr       | CPU      | ORT (CPU)        |
| google-translate | translate | NETWORK  | HTTP API         |
| deepl            | translate | NETWORK  | HTTP API         |
| aot              | inpaint   | GPU      | PyTorch CUDA     |
| lama             | inpaint   | GPU      | PyTorch CUDA     |
| neko-renderer    | render    | CPU      | Pillow           |

## Semaphore Configuration

| Resource | Concurrency | Reasoning |
|----------|-------------|-----------|
| GPU      | 1           | Single RTX 4090, inpainting is fast, no benefit to overlap |
| CPU      | 2           | Allows pipeline overlap without thrashing during parallel OCR |
| NETWORK  | 8           | API latency-bound, let them fly |

## Server Design

### Scheduler Refactor

Replace the single-slot run tracking with per-page tracking:

```
Before:
  _current_run_id: str | None
  _current_run_task: asyncio.Task | None

After:
  _active_runs: dict[str, asyncio.Task]   # page_id -> task
```

`run_all(page_id)` registers itself in `_active_runs[page_id]` on entry and removes itself in `finally`. `run_stage` uses `_active_runs.get(page_id)` for the "owns current task" check. `cancel_current_run(page_id)` looks up the correct task by page ID.

### `run_batch(page_ids: list[str])`

New method on `PipelineScheduler`:

1. Creates an `asyncio.TaskGroup`
2. Launches pages one at a time: spawn `run_all(page_ids[0])`, then wait for its first `stage_completed` event before spawning `run_all(page_ids[1])`, and so on
3. The stagger signal is a per-page `asyncio.Event` passed into `run_all` via an optional `started_event` parameter. `run_all` sets it after the first `run_stage` call returns (i.e., after the first stage completes). `run_batch` awaits this event before spawning the next page
4. After all pages are launched, the `TaskGroup` awaits all of them
5. Stores the batch `asyncio.Task` in `_batch_task` for cancellation
6. Errors in one page do not cancel others (individual `run_all` catches its own errors)

Staggered launching produces smooth resource utilization:

```
Page 1: [detect-CPU] [ocr-CPU] [translate-NET] [inpaint-GPU] [render-CPU]
Page 2:              [detect-CPU] [ocr-CPU] [translate-NET] [inpaint-GPU] [render-CPU]
Page 3:                          [detect-CPU] [ocr-CPU] [translate-NET] [inpaint-GPU]
```

### API Endpoints

**`POST /pages/run-batch`**

Request body:
```json
{ "page_ids": ["abc", "def", "ghi"] }
```

Response (when all pages finish):
```json
{
  "results": {
    "abc": { "completed_stages": ["detect", "ocr", "translate", "inpaint", "render"] },
    "def": { "completed_stages": ["detect", "ocr", "translate", "inpaint", "render"] },
    "ghi": { "error": "inpaint failed: ..." }
  }
}
```

**`POST /pages/cancel-batch`**

Cancels the entire batch. Kills the `TaskGroup`, which cancels all active `run_all` tasks. Publishes `run_cancelled` SSE for each in-flight page.

### SSE Events

No new event types needed. Existing events already carry `page_id`:

- `stage_started` -- client can track which page is on which stage
- `stage_progress` -- per-stage progress within each page
- `stage_completed` -- marks a stage done for a specific page
- `stage_error` -- error for a specific page
- `run_cancelled` -- emitted per page when batch is cancelled

## Client Design

### API Client

New methods in `api/client.ts`:

```typescript
runBatch: (pageIds: string[]) => apiJson<RunBatchResponse>("/pages/run-batch", "POST", { pageIds })
cancelBatch: () => apiJson<{ cancelled: boolean }>("/pages/cancel-batch", "POST")
```

### ChapterView: Selection Mode

A "Run pages" button in the chapter header enters selection mode:

- Page tiles show checkbox overlays (new `selectable` and `selected` props on `PageTile`)
- Clicking a tile toggles selection instead of navigating to workspace
- Bottom action bar appears with: select all / deselect all toggle, selected count, "Run selected" and "Cancel" buttons
- "Run selected" fires `api.runBatch(selectedPageIds)` and transitions to progress mode

### ChapterView: Progress Mode

After launching a batch:

- Header shows `Running 3/10 pages...` with a cancel button
- SSE events drive page-level progress: a page is "done" when its `stage_completed` event fires with `stage === "render"`
- Page tiles update their completion stamps in real time
- When all pages finish, exit progress mode and refresh the grid

### PageTile Changes

New optional props:

- `selectable?: boolean` -- show checkbox overlay when true
- `selected?: boolean` -- checkbox checked state
- `onToggle?: (pageId: string) => void` -- toggle callback (replaces navigation click)

### WorkspaceView: No Changes

The existing single-page `run_all`, the `PipelineRunningPanel` dropdown ("This page" / "Entire chapter"), and the command palette shortcut all continue to work unchanged. The `onRunChapter` callback in WorkspaceView still calls pages sequentially since it can only show live progress for the current page.

## Error Handling

- If one page fails during a batch, the error is captured in the response for that page; other pages continue
- The client shows a toast per failed page after the batch completes
- Cancel-batch is all-or-nothing: all in-flight pages stop

## Testing

- Unit test: `run_batch` with mock providers, verify staggered launches (page N+1 starts after page N's first stage completes)
- Unit test: cancellation propagates to all active tasks
- Unit test: one page's error doesn't cancel others
- Integration test: semaphore contention with GPU=1 -- two pages' inpaint stages serialize correctly
