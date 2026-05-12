# Resume-On-Restart — Design Spec

## Overview

Make the NEKO client and server resilient to crash, restart, and connection
interruption. After any combination of (a) server restart, (b) client app
quit/crash, or (c) network blip, the user's workspace and any in-flight
pipeline work picks up exactly where it left off — no re-uploads, no lost
artifacts, no duplicated compute beyond a single in-flight stage.

### Goals

- Server filesystem (`~/.neko/sessions/`) is the durable system of record.
- Client autosaves a local mirror so the UI populates instantly on launch,
  before the server is reachable.
- `run-all` is idempotent: calling it on a partially-completed page
  fast-forwards to the first incomplete stage.
- Reconnect/restart recovery is a *side effect of idempotent endpoints* and
  reconcile-on-connect, not a new protocol.
- No new API routes. No durable job table. No SSE replay buffer.

### Non-Goals

- Background work while the client is disconnected — if the client quits
  mid-stage and reconnects after, that stage runs to completion server-side
  (it's an asyncio task), but the client is responsible for re-issuing
  `run-all` if it disconnects *before* triggering work.
- Cross-machine resume. Both processes are assumed to run on the same
  machine; "server is canonical" is a single-host claim.
- Multi-client coordination — out of scope for this refactor.
- Live progress display improvements (existing SSE progress UI stays as-is;
  resume design does not depend on it being accurate).

## Design Principles

1. **Persist atomically, then advertise.** Every artifact write is
   write-temp-then-rename. The manifest is updated last and atomically.
   Hydration on next startup never sees a half-written file.
2. **Idempotent endpoints, not protocols.** `POST /pages/{id}/run-all`
   skips stages whose artifact is already in the session. The "resume"
   path on the client is just "call run-all again."
3. **Reconcile on connect, not replay.** Live SSE events remain pure UX
   cues. On every SSE connect/reconnect, the client queries page state via
   HTTP and pulls any artifacts it's missing. This costs one extra HTTP
   round-trip per tracked page per reconnect — acceptable for tens of
   pages.
4. **Best-effort hydration.** A corrupt session directory logs a warning
   and is skipped. A bad cached artifact on the client is dropped (page
   still loads, next reconcile refetches).

## Server Changes

### 1. `SessionManager` becomes disk-backed by default

File: `neko-server/neko/pipeline/session.py`

Today the manager holds `_sessions: dict[str, PageSession]` as the truth,
with explicit `save()` / `load()` ops. After: the sessions directory is the
truth, `_sessions` is a write-through cache.

Directory layout (already used by the existing `save()`):

```
~/.neko/sessions/
  <page_id>/
    manifest.json
    image.png
    detect.json
    detect_mask.npy        # optional
    ocr.json
    translate.json
    inpaint.png
    render.png
```

`manifest.json` schema:

```json
{
  "version": 1,
  "id": "<uuid>",
  "created_at": "<iso8601>",
  "stages": ["detect", "ocr", ...]
}
```

The server does not track the client's `status` field — pipeline run-status
is a client concern. The server only knows which stage artifacts exist.

API changes:

- `__init__(sessions_dir: Path)` — accepts the root path; default
  `~/.neko/sessions`, configurable via `ServerConfig`.
- `hydrate() -> None` — scans `sessions_dir`, instantiates `PageSession`
  objects from each manifest + its artifacts, populates `_sessions`.
  Catches per-directory exceptions, logs, continues. Removes any orphan
  `*.tmp` files left over from a crash mid-write.
- `create(image)` — writes `image.png` + `manifest.json` atomically
  *before* returning the session.
- `persist_stage(page_id, stage, artifact) -> None` — new. Serializes one
  stage's artifact via the existing `_serialize_stage` helper, writes
  `<filename>.tmp` then `os.replace`s into the final path, rewrites
  `manifest.json` atomically with the updated stages list. Updates
  `_sessions[page_id].artifacts[stage]` in memory only after the disk
  write succeeds.
- `delete(page_id)` — removes the directory in addition to clearing the
  in-memory entry.
- The existing `save()` / `load()` methods stay (used by
  `POST /pages/{id}/save` and `POST /pages/load`), repositioned as
  "export to / import from a different folder" rather than the primary
  persistence path. The endpoints remain.

A per-page-id `asyncio.Lock` (held by `persist_stage`) prevents
interleaved writes if two `run_all` callers race on the same page.

### 2. Atomic write helper

A small `neko/pipeline/_atomic.py` (or inline in `session.py`):

```python
def atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
```

Used for every artifact, mask `.npy`, and `manifest.json` write. The mask
case uses `np.save` to a tempfile then `os.replace`.

### 3. Scheduler is resume-aware

File: `neko-server/neko/pipeline/scheduler.py`

`run_stage` (≈1-line change): replace `session.artifacts[stage] = result`
with `await self._sessions.persist_stage(page_id, stage, result)`. The
manager updates the in-memory map after the disk write succeeds.

`run_all` (≈3-line change): skip stages whose artifact is already present.

```python
async def run_all(self, page_id, progress=None):
    session = self._sessions.get(page_id)
    for stage in STAGE_ORDER:
        if stage in session.artifacts:
            continue
        await self.run_stage(page_id, stage, progress)
```

### 4. `update_regions` becomes durable

File: `neko-server/neko/api/pages.py` (`update_regions`, lines ~125-159)

Today it mutates `session.artifacts[DETECT]` in memory only. Change the
final assignment to `await sessions.persist_stage(page_id, PipelineStage.DETECT, merged)`
so manual region edits survive a crash.

### 5. App startup runs hydration

File: `neko-server/neko/main.py`

Inside `lifespan`, after `sessions = SessionManager(config.sessions_dir)`,
call `sessions.hydrate()` before yielding. The first request is only
served once disk state is loaded.

### 6. `ServerConfig` gains `sessions_dir`

File: `neko-server/neko/runtime/config.py` and `neko-config.toml`.

```toml
sessions_dir = "~/.neko/sessions"
```

Default `~/.neko/sessions`. Resolved via `Path.expanduser()`.

## Client Changes

### 1. New `WorkspaceStore` service

File: `NEKO/NEKO/Services/WorkspaceStore.swift` (~150 LoC).

Owns the on-disk mirror under
`~/Library/Application Support/NEKO/workspace/`:

```
workspace/
  workspace.json
  pages/
    <serverPageId>/
      original.png         # always present after import
      detect.json          # cached opportunistically
      ocr.json
      translate.json
      inpaint.png
      render.png
```

`workspace.json` schema:

```json
{
  "version": 1,
  "pages": [
    {
      "serverPageId": "<uuid>",
      "order": 0,
      "status": "pending" | "uploading" | "in_progress" | "translated",
      "completedStages": ["detect", "ocr"]
    }
  ]
}
```

API:

- `load() throws -> WorkspaceSnapshot` — reads `workspace.json`, returns
  the page list. Each `MangaPage` is reconstructed by loading
  `original.png` + any cached artifact PNGs as `CGImage`s. Decode failures
  on a single artifact drop that artifact (page still loads).
- `upsertPage(_ page: MangaPage) throws` — atomic write of one page's
  entry plus a rewrite of `workspace.json` (use
  `FileManager.replaceItemAt` for atomicity).
- `cacheArtifact(serverPageId: String, stage: String, data: Data) throws`
  — atomic write of one artifact file.
- `removePage(_ serverPageId: String) throws` — delete the page
  subdirectory and rewrite `workspace.json`.

### 2. `WorkspaceViewModel` reconcile-and-resume

File: `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift` (~80 LoC delta).

- `init` takes a `WorkspaceStore` (or constructs one).
- `start()` — runs `loadFromDisk()` *synchronously* before
  `listenForEvents()` so the UI is populated before SSE comes up.
- `loadFromDisk()` — reads from `WorkspaceStore.load()`, sets `pages`.
- `runStep` / `importImages` / `addManualRegion` / `deleteSelectedRegion`
  call `store.upsertPage(...)` on every mutation, including status
  transitions. `runStep` sets `.inProgress` before calling the server,
  persists, then sets back to `.pending` on error or `.translated` on
  success. (Existing code already does the status transitions; we just
  add the `upsertPage` call.)
- `reconcileWithServer()` — new. Runs when SSE connects (initial or
  reconnect). For each page in `self.pages`:
  - `GET /pages/{serverPageId}`
  - On 200, compute the delta between local `completedStages` and
    server's. For each stage server has and local doesn't, call
    `fetchArtifact(...)`, `store.cacheArtifact(...)`, update
    `MangaPage.completedStages` and the relevant `CGImage` field.
  - On 404 (server lost it): re-upload from
    `pages/<id>/original.png`. Replace `serverPageId` with the new one,
    drop the old artifacts directory, `store.upsertPage(...)`.
- `resumeInFlight()` — runs after reconcile finishes. For each page
  whose persisted status is `.inProgress` and whose `completedStages` is
  not the full set, call `client.runAll(page.serverPageId)`. If
  `completedStages` is already complete, mark `.translated` and persist.

The reconcile + resume pass runs serially per page (avoid double-launch),
but pages can reconcile in parallel.

Adopting orphan pages found via `GET /pages` (pages on the server that
aren't in `workspace.json`) is *not* in scope here — the design supports
it but the implementation can skip the UI surface for now and just log.

### 3. `EventStream` triggers reconcile on connect

File: `NEKO/NEKO/Client/EventStream.swift`

Add an `onConnect: (() -> Void)?` callback fired from the moment the SSE
stream successfully opens (after the existing `isConnected = true`
assignment, line ~70). `WorkspaceViewModel.listenForEvents` sets this to
trigger `reconcileWithServer()` then `resumeInFlight()`. Reconnect after
a drop also fires it.

### 4. `ProjectManager` is unchanged in behavior

It remains the user-facing "Export project to folder" tool. Where it
previously read from in-memory `pages`, it now reads from
`WorkspaceStore` so an export reflects the same state the autosave sees.

## Data Flow

### Happy path

```
import      → POST /pages → server atomic-writes image.png + manifest.json
            → client.upsertPage writes workspace.json + original.png

run-all     → POST /pages/{id}/run-all
            → scheduler.run_all loops stages
            → each stage: dispatch → sessions.persist_stage atomically writes
              <stage>.{json|png} + manifest.json
            → SSE: stage_started → stage_progress → stage_completed
            → client on stage_completed: fetchArtifact → store.cacheArtifact
              → upsertPage with updated completedStages

complete    → MangaPage.status = .translated → upsertPage
```

### Server crash mid-stage

DETECT/OCR/TRANSLATE persisted; INPAINT mid-write was a `.tmp` file.
Server restarts → `lifespan` → `sessions.hydrate()` scans, deletes
orphan `.tmp` files, rebuilds in-memory map. Page is restored with
`completed_stages = [detect, ocr, translate]`. Client SSE reconnects →
`reconcileWithServer` finds no delta → `resumeInFlight` sees
`.inProgress` and incomplete → `POST /run-all` → scheduler fast-forwards
to INPAINT.

### Client crash mid-run-all

Server keeps running and finishes the pipeline. App relaunches →
`loadFromDisk` shows pages immediately → SSE connects →
`reconcileWithServer` finds INPAINT + RENDER completed server-side that
aren't cached → fetches both → status moves to `.translated`.

### Both die at once

Server hydrates from `~/.neko/sessions/`. Client loads cache. Reconcile
merges. Same as the server-crash path from the client's perspective.

### Network blip mid-stage

SSE drops; server keeps running, persists, fires `stage_completed` (no
subscriber). `EventStream` reconnects via existing exponential backoff →
fires `onConnect` → reconcile pulls missed artifacts → live events resume
from "now."

### Manual region edit then crash

`update_regions` now goes through `persist_stage`. Reconcile refetches
`detect.json` if local is behind; manual regions are part of the merged
DetectionResult so they survive transparently.

## Error Handling

- **Atomic writes everywhere.** Mid-write crash leaves the old file
  intact and a leftover `.tmp` which hydration removes.
- **Best-effort hydration.** Bad manifest → log + skip that session.
  Good sessions still load. Hydration never throws.
- **Best-effort client cache load.** Unreadable artifact → drop just
  that artifact; page still loads; next reconcile refetches.
- **Manifest schema versioning.** `version: 1` on both server and
  client. Mismatch logs and bails to empty state (server: blank
  `_sessions`; client: blank `pages`).
- **Concurrent run-all on same page.** `SessionManager` holds a
  per-page `asyncio.Lock` acquired by `persist_stage`. Each stage's
  artifact is written exactly once even under racing callers.
- **Reconcile ordering.** Reconcile completes for a given page before
  `resumeInFlight` triggers `run-all` for that page. Avoids
  double-launch.
- **Server-side orphan (client has id, server returns 404).** Re-upload
  from cached `original.png`. The new server-side page starts blank;
  previously cached artifacts under the old id are dropped. Re-running
  stages produces fresh, consistent artifacts (deterministic enough that
  re-running beats trying to donate stale client-side artifacts back to
  the server — which would reintroduce implicit coupling around the
  bubble mask).

## Testing

### Server (pytest)

- `test_sessions_hydrate` — pre-write fake session directories to
  `tmp_path`, instantiate `SessionManager(tmp_path)`, call `hydrate()`,
  assert in-memory state matches.
- `test_persist_stage_atomic` — monkeypatch `os.replace` to raise;
  assert the original file is unchanged and the `.tmp` is cleaned up on
  next hydrate.
- `test_run_all_resume` — pre-populate `session.artifacts` with
  `[DETECT, OCR]`, run `scheduler.run_all`, assert provider dispatch is
  called only for `TRANSLATE`, `INPAINT`, `RENDER`.
- `test_hydrate_skips_bad_session` — write a session dir with corrupt
  manifest; assert `hydrate` logs and continues; sibling good sessions
  still load.
- `test_concurrent_run_all_idempotent` — fire two `run_all` for the
  same page concurrently; assert each stage's artifact is written
  exactly once and the in-memory map is consistent.
- `test_update_regions_persists` — call `update_regions`, drop and
  re-hydrate `SessionManager`, assert manual regions survive.

### Client (XCTest)

- `test_workspace_store_roundtrip` — upsert pages, recreate store,
  assert `load()` returns identical state.
- `test_atomic_write_survives_crash_simulation` — write twice with a
  leftover `.tmp` in between, assert the second read returns the latest
  committed state.
- `test_reconcile_pulls_new_artifacts` — mock client returning server
  `completed_stages` ahead of local; assert `fetchArtifact` +
  `cacheArtifact` called for the delta.
- `test_reconcile_reuploads_on_404` — mock 404 from `GET /pages/{id}`;
  assert `uploadPage` called with cached PNG and the new id replaces the
  old in workspace state.
- `test_resume_in_flight_calls_run_all` — set persisted status to
  `.inProgress` with incomplete `completedStages`, run reconcile, assert
  `POST /run-all` triggered exactly once.

### Manual smoke tests

- Import → kill server (SIGKILL) mid run-all → restart server → page
  resumes from the next incomplete stage.
- Import → quit client mid run-all → relaunch → pipeline completes on
  reconnect.
- Pull network cable mid stage → reconnect → progress catches up via
  reconcile.
- Corrupt one session's `manifest.json` → server starts fine, that
  page disappears, others remain.

## Migration / Compatibility

- No breaking API changes. All routes keep their current shape; only
  semantics change (`POST /run-all` is now idempotent).
- Existing on-disk sessions from `POST /pages/{id}/save` are forward-
  compatible — they already match the target layout. Hydration picks
  them up on first startup after the change ships.
- Clients without `WorkspaceStore` (older builds) keep working —
  server-side resume is independent of the client mirror.

## Deliverables

1. `SessionManager` rewrite with `hydrate`, `persist_stage`, atomic
   writes, per-page lock.
2. `scheduler.run_all` resume-aware loop; `scheduler.run_stage` routes
   persistence through `persist_stage`.
3. `update_regions` durable via `persist_stage`.
4. `lifespan` calls `hydrate` at startup; `ServerConfig` exposes
   `sessions_dir`.
5. Server unit tests as enumerated above.
6. `WorkspaceStore` Swift service with autosave + cache.
7. `WorkspaceViewModel.start()` loads from disk; `reconcileWithServer`
   + `resumeInFlight` run on SSE connect.
8. `EventStream` exposes `onConnect` callback.
9. Client unit tests as enumerated above.
10. Manual smoke-test checklist verified.
