# Download Manager — Design

## Goal

Replace `huggingface_hub.hf_hub_download` with an in-house download manager designed for translation LLMs in the 1–100+ GB range. The current single-threaded, jumpy-progress path is acceptable for the OCR model (~1.8 GB total) but not for downloads that take hours. The new manager provides parallel ranged transfers, smooth byte-level progress, chunk-level resume across restarts, a serial queue when multiple downloads are requested, and clear failure modes with per-chunk retries.

## Non-goals

- Pause/resume as distinct UI states (cancel preserves bytes, re-enqueue resumes — same disk behavior, simpler mental model).
- Bandwidth throttling.
- Concurrent downloads. Queue is strictly serial. Internal parallelism stays within a single download via ranged chunks.
- Non-HuggingFace download sources. URL-based downloads are not in scope; if ever needed, `ranged_transfer.py` is reusable but no API exposes them.
- A separate Downloads tab. Status lives in Settings → Models alongside each model row.

## Constraints

- HuggingFace cache layout must stay compatible. `huggingface_hub.try_to_load_from_cache(repo_id, filename, cache_dir)` must still find files the manager has committed, so existing `provider.load()` codepaths and the `ModelRegistry.add` cache-detection check keep working unchanged.
- Existing API URLs stay: `POST /config/models/{id}/download`, `POST /config/models/{id}/download/cancel`, `DELETE /config/models/{id}/cache`. Response shapes may change.
- HF auth via `HF_TOKEN` env var continues to work for gated repos.
- The single `app.state.event_bus` keeps publishing all events on `/events` SSE.

## Architecture

```
ModelRegistry (existing)
    │
    │ .enqueue_download(model_id) ──┐
    │ .uncache(model_id)            ▼
    │ .cancel_download(model_id) ─► DownloadManager  (queue + SSE)
    │                               │
    │                               │ for each file in entry:
    │                               ▼
    │                          HFResolver  (URL + etag + blob_path)
    │                               │
    │                               ▼
    │                        RangedTransfer  (parallel HTTP → .part file)
    │                               │
    │                               ▼
    │                       HFResolver.commit  (rename + symlink + ref)
```

Three new modules under `neko/runtime/`. Each has a single responsibility and is independently testable.

### `download_manager.py` (~60 LOC + tests)

Owns the serial queue and SSE coordination. Exposes:

```python
class DownloadManager:
    async def enqueue(self, entry: ModelEntry) -> int  # returns queue position
    async def cancel(self, model_id: str) -> bool      # works in QUEUED or DOWNLOADING
    async def ensure(self, repo_id: str, filename: str) -> Path  # synchronously block until file in cache (enqueue if needed)
    async def shutdown(self) -> None                   # used by lifespan
```

Internals: one `asyncio.Queue`, one worker task started at lifespan boot. The worker calls `_run_one(entry)` which orchestrates resolve → transfer → commit for each file in the entry's `all_files` list. Holds the per-model `threading.Event` map for cooperative cancel. Publishes the six SSE events catalogued below.

### `hf_resolver.py` (~50 LOC + tests)

Pure HF cache concerns. Exposes:

```python
@dataclass
class ResolvedFile:
    url: str
    etag: str
    sha256: str | None
    size: int
    blob_path: Path
    snapshot_path: Path
    commit_hash: str

async def resolve(repo_id: str, filename: str, cache_dir: Path) -> ResolvedFile
async def commit(resolved: ResolvedFile, part_path: Path) -> None
def is_cached(resolved: ResolvedFile) -> bool
```

Uses `huggingface_hub.hf_hub_url` + `huggingface_hub.get_hf_file_metadata`. `commit` does `os.rename(.part → blob_path)`, creates the snapshot symlink (`snapshots/{commit}/{filename}` → `../../blobs/{etag}`), writes `refs/main` containing the commit hash. Idempotent: re-running commit on already-committed state is a no-op.

### `ranged_transfer.py` (~80 LOC + tests)

Pure HTTP. Exposes:

```python
async def fetch(
    url: str,
    dest_part: Path,
    total: int,
    progress: Callable[[int], None],  # called with bytes_added since last call
    cancel_event: threading.Event,
    chunk_size: int = 10 * 1024 * 1024,
    max_in_flight: int = 8,
    headers: dict | None = None,
) -> None
```

Algorithm:

1. **Preflight:** `shutil.disk_usage(dest_part.parent).free` must exceed `total * 1.05`. Otherwise raise `InsufficientDiskSpace`.
2. **Load progress sidecar** if `dest_part + ".progress"` exists. Parse `{total, chunk_size, completed: [int]}`. If malformed or total/chunk_size mismatch, treat as no progress.
3. **Preallocate** `dest_part` to `total` bytes (via `file.truncate(total)`).
4. **Plan chunks:** divide `[0, total)` into `ceil(total / chunk_size)` ranges. Skip those already in `completed`.
5. **Fetch loop:** `asyncio.Semaphore(max_in_flight)` over the missing-chunks list. Each task:
   - Check `cancel_event.is_set()` before issuing the GET → if set, raise `DownloadCancelled`.
   - GET with `Range: bytes={start}-{end}`, retry up to 5 times on transient errors with exponential backoff (1, 2, 4, 8, 16 seconds).
   - `seek(start); write(bytes); fsync()` on the destination file.
   - Atomically update `.progress` sidecar (write to temp, rename).
   - Call `progress(len(bytes))` so caller can throttle / publish SSE.
6. **No verification here.** The manager handles size and sha256 checks after `fetch` returns.

Retryable errors: `httpx.ConnectError`, `httpx.ReadTimeout`, `httpx.RemoteProtocolError`, 408, 429, 500, 502, 503, 504. Non-retryable: 401, 403, 404 — surface immediately. Sidecar updates use a single writer (the chunk task holds a lock); concurrent chunk writes don't race because they target disjoint byte ranges.

## State model

```
NOT_DOWNLOADED ──enqueue──► QUEUED ──worker picks up──► DOWNLOADING ──success──► READY
       ▲                       │                              │
       │                       │ cancel                       │ cancel / error
       │                       ▼                              ▼
       └──────────────── NOT_DOWNLOADED ◄────────────────────┘
              (bytes preserved if partial transfer wrote any)
```

`ModelStatus` enum gains `QUEUED`. `ModelEntry` gains:

- `queue_position: int | None` — non-null only while `QUEUED`. 0 = next up.
- (`download_progress` keeps its existing meaning — non-null only while `DOWNLOADING`.)

## SSE event catalog

All events use the `download_*` prefix (no more `model_download_*`). All carry `model_id` as discriminator.

| event | when | payload |
|---|---|---|
| `download_queued` | enqueue accepted, or queue position changed | `{ model_id, position }` |
| `download_started` | worker pulled from queue, transfer begins | `{ model_id }` |
| `download_progress` | per integer-percent change | `{ model_id, progress, downloaded, total, speed_bps }` |
| `download_complete` | all files in entry committed | `{ model_id }` |
| `download_cancelled` | user-cancelled (bytes preserved) | `{ model_id }` |
| `download_error` | unrecoverable after retries | `{ model_id, error }` |

**Throttle:** the manager throttles `progress` events to one per integer-percent change for an entry (covering all its files). One initial event at 0% on `download_started`; one terminal event at 100% before `download_complete`.

**Speed calculation:** the transfer module maintains an exponential moving average with a 5-second time constant: on each progress callback, `speed_ema = α * instant_rate + (1 - α) * speed_ema`, where `α = dt / (5 + dt)`. Manager reads `speed_bps` on each SSE publish. Client computes ETA = `(total - downloaded) / speed_bps`.

**Queue position updates:** when an entry transitions from `QUEUED` to `DOWNLOADING`, every still-queued entry receives one `download_queued` event with its new position. Fires only on queue transitions, not on a timer.

## Resume across restarts

Each `.part` file is paired with a `.part.progress` JSON sidecar:

```json
{"total": 53687091200, "chunk_size": 10485760, "completed": [0, 1, 2, 4, 7, 8, 9]}
```

Written atomically (temp file + rename) after each chunk completes. On restart with a `.part` + `.part.progress` pair:

- Manager skips downloading the listed chunks.
- Only missing chunks are re-requested.
- Worst case after hard kill (SIGKILL, OOM): one chunk in flight at kill time is not in the sidecar — gets re-downloaded. ~10 MiB wasted.

If `.part` exists but `.part.progress` doesn't (or is malformed): treat as empty progress, refetch all chunks. Bytes already written are overwritten in place; no corruption risk since chunks are content-addressed by byte offset.

On a successful download, both files are deleted (the bytes live at `blob_path`).

## Error handling

### Per-chunk transient errors
Retry up to 5 times with exponential backoff. After exhaustion the whole download fails (Tier 2 below).

### Full-download errors
Manager catches the exception, publishes `download_error { model_id, error }`, leaves the entry at `NOT_DOWNLOADED` (bytes preserved via sidecar), removes the per-model entry from the `_cancel_events` dict, and loops to the next queue entry. **One bad download does not poison the queue.**

### Process shutdown
The manager's `shutdown()` method sets an `asyncio.Event`. The worker stops pulling new items. The current chunk batch is given a 30-second grace period; after that, in-flight chunks are abandoned (their bytes never land in `.part`, no sidecar update, so they'll be re-fetched on next enqueue).

### Verification
After the last chunk lands, before commit:

1. `temp.stat().st_size == resolved.size` — catches truncation. If mismatch, delete `.part` and `.part.progress`, raise.
2. If `resolved.sha256` is non-null (HF returns it for LFS files), sha256sum the `.part` and compare. On mismatch, delete `.part` and `.part.progress`, publish `download_error { error: "sha256 mismatch" }`. Do not auto-retry — a 100GB redownload on a likely-real corruption isn't free, and the failure mode suggests a real problem (upstream content change, MITM, disk issue).
3. Otherwise (no sha256, size matches): commit. The etag is the sha256 for LFS, so we'd already verify; for non-LFS small files (configs, tokenizers) the size check is sufficient.

### Cancel semantics
`cancel_event.is_set()` is checked **before each chunk's GET request**, not mid-stream. An in-flight chunk finishes (10 MiB takes a few seconds at most). Worst-case cancel response time is one chunk duration (~5 seconds on slow links). Avoids corrupted partial writes from interrupting mid-stream.

## API contract

### Server

| Method | Path | Status | Body |
|---|---|---|---|
| POST | `/config/models/{id}/download` | 202 | `{ status: "queued", position: int }` |
| POST | `/config/models/{id}/download/cancel` | 200 | `{ status: "cancelling" }` |
| DELETE | `/config/models/{id}/cache` | 200 | `{ status: "uncached" \| "not_cached", model_id }` |

The download endpoint's response now reports queue position. Cancel endpoint works regardless of whether status is `QUEUED` or `DOWNLOADING` — returns 409 only if status is `READY` or `NOT_DOWNLOADED`.

### Client (`ServerModelInfo`)

Adds one optional field:

```swift
let queuePosition: Int?  // decodes from "queue_position", defaults to nil
```

## Provider integration

`provider.load(progress_callback)` calls the manager once per required file:

```python
async def load(self, progress_callback=None):
    model_path = await self._downloads.ensure(self.HF_REPO, self.HF_FILE_MODEL)
    mmproj_path = await self._downloads.ensure(self.HF_REPO, self.HF_FILE_MMPROJ)
    # ...
```

`ensure(repo_id, filename)` returns a `Path` to the cached file:
- If `try_to_load_from_cache` finds the file, returns immediately.
- Otherwise blocks until the file is downloaded (auto-enqueues if not already queued/downloading).

This is the same surface `model_manager.ensure_model` exposed, so provider code changes are mechanical.

## SettingsView UI

`statusBadge` adds a `"queued"` case showing "Queued (#N)" where N comes from `queuePosition`. `actionButton` for `"queued"` reuses the red cancel button — same mental model as downloading. SSE consumer adds two new cases: `downloadQueued` updates the row's `queuePosition`; `downloadStarted` flips status to `downloading`. No new views.

## Testing

### `test_ranged_transfer.py`
- Happy path: 10 chunks, file bytes match.
- Out-of-order completion: chunks complete reverse-ordered, final file is correct.
- Retry on transient: server returns 503×2 then 200; one chunk succeeds with 2 retries.
- Non-retryable: 403 raises without retry.
- Cancel between chunks: raises `DownloadCancelled`, partial bytes preserved.
- Resume with sidecar: preexisting `.part.progress` listing 3/10 chunks → only 7 ranges requested.
- Sidecar corruption: malformed JSON treated as empty, redownload.
- Disk space preflight: 1 GB free for 10 GB download → raises `InsufficientDiskSpace` before opening file.
- Speed EMA: deterministic timestamps, smoothed speed converges.

### `test_hf_resolver.py`
- `resolve` returns expected `blob_path`.
- `commit` writes correct symlink target and `refs/main`.
- Idempotent commit.
- `is_cached` returns true when blob and symlink exist.
- No sha256 → verification skipped.

### `test_download_manager.py`
Uses fake `RangedTransfer` and `HFResolver` injected via constructor.
- Serial queue: A, B, C enqueued; B doesn't start until A completes.
- Cancel queued: B cancelled while A downloads; B → NOT_DOWNLOADED, A continues.
- Cancel in-flight: A cancelled; `download_cancelled` fires, queue advances.
- One bad download doesn't poison queue: A fails → `download_error` for A, B starts.
- Queue position updates: B and C each receive `download_queued` with new position when A finishes.
- Progress throttle: 100 callbacks → ~50 SSE events.
- Shutdown: worker stops on shutdown event; bytes preserved.

### Integration test (`@pytest.mark.slow`)
One real test downloading a small public file (~100 KB tokenizer config) from HuggingFace. Verifies the committed cache layout matches what `try_to_load_from_cache` expects. Skipped by default; run nightly to catch HF API changes.

### Not tested
Real 100 GB downloads (bandwidth and time prohibitive). Real network errors (covered by mocked transient-error tests). Concurrent UI interactions (manual before merge).

## Rollout

### Delete
- `neko/runtime/model_manager.py` — the whole module.
- `ModelRegistry.download(model_id, model_manager, event_bus)` method.
- The `_per_file_progress` closure + `last_published_pct` throttle inside the old `download` method (math moves into the manager).
- The `_cancel_events` dict on `ModelRegistry` (moves to the manager).

### Keep with edits
- `ModelRegistry` keeps `add`, `get`, `remove`, `list_all`, `uncache`. Loses byte-transfer concerns. Gains `enqueue_download(id)`, `cancel_download(id)`, and `queue_position` field on `ModelEntry`.
- `ModelStatus` enum gains `QUEUED`.
- `api/config.py` endpoints keep their URLs but call the manager.
- `app.state.model_manager` is replaced by `app.state.download_manager`.
- `PaddleOCRVLProvider.__init__` takes `DownloadManager` instead of `ModelManager`.

### Add
- `neko/runtime/download_manager.py`, `hf_resolver.py`, `ranged_transfer.py`.
- Lifespan wiring: construct manager, start worker task at boot, await `manager.shutdown()` on stop.
- Three new test files.

### Migration concerns
- Existing `.incomplete` files under HF cache (created by the old `hf_hub_download`) follow a different naming convention than the new `.part` files. They stay on disk untouched but are invisible to the new manager. One cold redownload per in-progress model at upgrade time. Acceptable for a single-user upgrade.
- Tests that currently inject a real `ModelManager` (`test_models_api.py`, `test_model_registry.py`) get reworked to inject a fake `DownloadManager` with the same surface.

### Migration order (no big bang)

Each step is one commit, independently shippable, server stays green throughout.

1. Land new modules + tests with the registry still using the old `ModelManager`. Nothing wired yet.
2. Switch `provider.load()` calls to go through `DownloadManager.ensure()`. Old `ensure_model` still works alongside.
3. Switch `api/config.py` endpoints to enqueue via manager. Old `registry.download()` deleted.
4. Switch client (`EventStream` parser, `SettingsView` SSE handlers, `ServerModels` decoder) to new event names and queued state.
5. Delete `model_manager.py` and old `model_download_*` SSE event types.
