# Reader's Desk — backend deltas & remaining UI wiring

**Status:** approved · 2026-05-20
**Branch context:** `feat/readers-desk-ui` (UI shipped; this spec covers the four open items)

The Reader's Desk paper-theme UI landed on `feat/readers-desk-ui` with four
stub endpoints and two unwired UI subsystems. This spec resolves all of them
in one pass:

1. Drop the re-OCR / re-translate per-region affordances.
2. Replace `api.getOriginalImage` stub with a real endpoint plus a thumbnail pipeline.
3. Make `api.cancelRun` real by tracking the in-flight scheduler task.
4. Define how the Konva canvas and the new DOM annotations share coordinates.
5. Wire `exportChapter` as a client-only feature using existing JSZip / jspdf deps.

---

## 1. Drop re-OCR and re-translate

The shipped UI exposes "↻ re-ocr" and "↻ re-translate" buttons inside
`RegionInspector` and `StickyInspector`, backed by client stubs that hit
unimplemented server routes. Per-region re-runs add scheduler complexity
(stage subsetting, partial artifact updates) for a workflow we don't need.

**Remove:**

- `api.ocrRegion` and `api.translateRegion` from `neko-web/src/api/client.ts`.
- The "↻ re-ocr" / "↻ re-translate" buttons + their click handlers from
  `RegionInspector.tsx` and `StickyInspector.tsx`.
- Any prop types tied to these buttons (`onReOcr`, `onReTranslate`).

The editor still gets per-region overrides via direct text edits on the
existing `editorStore.setOcrOverride` / `setTranslationOverride` paths.
Those stay.

---

## 2. Original image + thumbnail pipeline

The library grid, chapter grid, and workspace `PageStrip` need cheap
thumbnails. The workspace canvas + chapter export's missing-render fallback
need the full-res original.

### Server changes

**At upload (`POST /pages`):**

`PageSession.create` already writes `image.png` to the session dir. Add a
sibling write:

```python
# neko-server/neko/pipeline/session.py (PageSession.create)
from PIL import Image
from io import BytesIO

THUMBNAIL_WIDTH = 400
THUMBNAIL_QUALITY = 75

def _write_thumbnail(image_bytes: bytes, dest: Path) -> None:
    img = Image.open(BytesIO(image_bytes))
    img.thumbnail((THUMBNAIL_WIDTH, 10_000), Image.Resampling.LANCZOS)
    if img.mode in ("RGBA", "P"):
        img = img.convert("RGB")
    img.save(dest, format="JPEG", quality=THUMBNAIL_QUALITY, optimize=True)

# in create():
atomic_write_bytes(session_dir / "image.png", image)
_write_thumbnail(image, session_dir / "thumbnail.jpg")
```

Constants live alongside the existing session code. Failure to generate the
thumbnail is logged but does not fail the upload — the UI falls back to the
original on `404` from `/thumbnail`.

**At save/load:** `PageSessionStore.save` and `.load` need to round-trip
`thumbnail.jpg`. Both currently iterate fixed filenames; add `thumbnail.jpg`
to the lists.

**New routes (`neko-server/neko/api/pages.py`):**

```python
@pages_router.get("/{page_id}/image")
async def get_image(page_id: str, sessions: SessionManager = Depends(get_sessions)):
    session = sessions.get(page_id)  # 404 if missing
    return Response(content=session.image, media_type="image/png")

@pages_router.get("/{page_id}/thumbnail")
async def get_thumbnail(page_id: str, sessions: SessionManager = Depends(get_sessions)):
    session = sessions.get(page_id)
    thumb_path = sessions.session_path(page_id) / "thumbnail.jpg"
    if not thumb_path.exists():
        # legacy session uploaded before thumbnails existed — generate on demand.
        _write_thumbnail(session.image, thumb_path)
    return FileResponse(thumb_path, media_type="image/jpeg")
```

The on-demand fallback ensures pre-existing sessions get a thumbnail the
first time the UI asks for one.

### Client changes

**`neko-web/src/api/client.ts`:**

```ts
getOriginalImage: async (pageId: string): Promise<Blob> => {
  const res = await apiFetchRaw(`/pages/${pageId}/image`);
  return res.blob();
},
getThumbnail: async (pageId: string): Promise<Blob> => {
  const res = await apiFetchRaw(`/pages/${pageId}/thumbnail`);
  return res.blob();
},
```

The existing `getOriginalImage` stub becomes the real implementation; no
signature change.

**`neko-web/src/components/shared/PageThumb.tsx`:**

Replace the current "render → inpaint → original (full-res)" cascade with a
thumbnail-first path. The component is used by `SeriesShelf` (library),
`PageTile` (chapter grid), and `PageStrip` (workspace). All three want the
small JPEG.

```ts
export default function PageThumb({ pageId, className }: Props) {
  const [url, setUrl] = useState<string | null>(null);

  useEffect(() => {
    let revoked = false;
    let blobUrl: string | null = null;

    (async () => {
      const cached = await readCachedThumb(pageId);
      if (cached) {
        blobUrl = URL.createObjectURL(cached);
        if (!revoked) setUrl(blobUrl);
        return;
      }
      const blob = await api.getThumbnail(pageId).catch(() => null);
      if (!blob || revoked) return;
      await writeCachedThumb(pageId, blob);
      blobUrl = URL.createObjectURL(blob);
      if (!revoked) setUrl(blobUrl);
    })();

    return () => {
      revoked = true;
      if (blobUrl) URL.revokeObjectURL(blobUrl);
    };
  }, [pageId]);
  // … render <img src={url} /> or a paper-colored placeholder
}
```

`readCachedThumb` / `writeCachedThumb` are thin wrappers over the existing
`libraryDb.pages.thumbnailBlob` field (which has been in the schema since
day one but unused). The schema doesn't change. Note: `pages` is keyed by
client-side `id`, not `pageId` (server id), so the helpers read by the
`by-pageId` index — add the index in a v3 migration of `libraryDb`.

The `completedStages` prop is dropped from `PageThumb`'s signature since
thumbnails no longer vary by stage. Callers that used it for the old
cascade simply omit it.

**Canvas full-res:** unchanged. The Konva `Canvas.tsx` uses
`api.getOriginalImage(pageId)` (was a stub, now real) when the "original"
layer is visible.

### Migration

Pages uploaded before this change have no `thumbnail.jpg`. The on-demand
fallback in `get_thumbnail` covers them. No bulk migration script.

---

## 3. cancelRun

### Server

`PipelineScheduler.run_all` is a sequential for-loop over stages. To cancel
it, hold a reference to the asyncio task it runs in.

```python
# neko-server/neko/pipeline/scheduler.py
class PipelineScheduler:
    def __init__(...):
        ...
        self._current_run_task: asyncio.Task[None] | None = None

    async def run_all(self, page_id: str, progress=None) -> None:
        self._current_run_task = asyncio.current_task()
        run_id = new_run_id()
        self._current_run_id = run_id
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

    def cancel_current_run(self, page_id: str) -> bool:
        task = self._current_run_task
        if task is None or task.done():
            return False
        task.cancel()
        return True
```

### New route

```python
# neko-server/neko/api/pages.py
@pages_router.post("/{page_id}/cancel")
async def cancel_run(page_id: str, scheduler: ... = Depends(get_scheduler)):
    cancelled = scheduler.cancel_current_run(page_id)
    return {"cancelled": cancelled}
```

The route is idempotent. If no run is in flight (or it's for a different
page), the response is `{cancelled: false}` with a 200.

### Semantics

- **Mid-stage cancel:** stages run provider calls inside `asyncio.to_thread`
  for blocking ML work. The thread keeps running until the underlying op
  returns, but its result is discarded because the awaiting coroutine has
  already raised `CancelledError`. Network calls (DeepL, GPT) cancel
  cleanly via aiohttp/httpx connection close.
- **Artifact state:** completed stages keep their artifacts. The page sits
  at the last-completed stage. No rollback.
- **Single page at a time:** the scheduler doesn't pin `_current_run_task`
  to a `page_id`. We rely on the existing "one run-all at a time" invariant
  (resource semaphore caps GPU=1, etc.). The cancel endpoint just cancels
  whatever is current — the `page_id` in the URL is informational, used for
  the SSE event channel, not for matching.

### SSE event

New event type:

```ts
// neko-web/src/api/types.ts (extend ServerEvent union)
| { type: "run_cancelled"; pageId: string; runId: string; executed: string[] }
```

`WorkspaceView`'s SSE handler treats `run_cancelled` like a `stage_error` —
clear `runningStage`, clear `stageProgress`, surface a toast
("Run cancelled", info), pop the right rail back to `TranscriptPanel`.

### Client wiring

`api.cancelRun(pageId)` stays as it is — the URL is correct; only the
backend was missing. `PipelineRunningPanel`'s cancel button is the only
entry point; no command-palette duplicate yet.

---

## 4. Konva canvas + DOM annotations

**Authority split:**

- Konva owns: the manga page image, region polygons (`RegionOverlay`),
  draw mode, the Transformer (drag-to-resize), the translated `TextLayer`.
- DOM owns: the right-rail panels, the `StickyInspector`, the per-region
  numbered `RegionMark` chips, all input fields and buttons.

DOM annotations project from canvas coordinates to screen coordinates on
every pan, zoom, or stage resize.

### Shared projection utility

New file `neko-web/src/components/workspace/projection.ts`:

```ts
import { useEffect, useState } from "react";
import type Konva from "konva";
import { useWorkspaceStore } from "../../stores/workspaceStore";
import type { TextRegion } from "../../api/types";

export interface ScreenRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

/**
 * Project a region's image-space bbox to screen pixels, accounting for the
 * current Konva stage transform. Re-runs whenever scale, position, or the
 * region itself changes — but is a sub-millisecond geometry calculation.
 */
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
  region: TextRegion | undefined,
  imageSize: { width: number; height: number } | null,
): ScreenRect | null {
  const scale = useWorkspaceStore((s) => s.scale);
  const position = useWorkspaceStore((s) => s.position);
  if (!region || !imageSize) return null;
  return projectRegion(region, imageSize.width, imageSize.height, scale, position);
}
```

Because Konva pan/zoom already writes back to `workspaceStore.scale` and
`.position`, subscribing to those store fields is sufficient — no
separate Konva event listener needed.

### RegionMark wiring

`Canvas.tsx` exposes the loaded image's `{width, height}` via a new
`onImageLoad` callback. `WorkspaceView` stores the value and passes it to
the annotation overlay.

A new component `RegionMarkLayer` sits as a sibling to the Konva `<Stage>`
inside the canvas container:

```tsx
<div className="relative flex-1 overflow-hidden">
  <Canvas ... onImageLoad={setImageSize} />
  <RegionMarkLayer regions={regions} imageSize={imageSize} selectedIdx={selectedIdx} />
  {selectedRegion && !regionPinned && (
    <StickyInspector
      region={selectedRegion}
      regionIndex={selectedIdx!}
      anchorRect={useRegionScreenRect(selectedRegion, imageSize)}
      ...
    />
  )}
</div>
```

`RegionMarkLayer` maps each region through `projectRegion` and renders an
absolutely-positioned `<div>` chip at the top-left corner of each region's
screen rect. Chips use `pointer-events: none` except when explicitly
interactive (the selected region's chip can be clicked to scroll the
transcript to that row).

### StickyInspector anchoring

Today `StickyInspector` is absolutely-positioned at `bottom-right` of the
canvas wrapper — a fixed corner. With the projection util it can move to
the top-right of the selected region's screen rect instead, with a small
offset and a clamp so it never escapes the visible canvas.

```tsx
function StickyInspector({ anchorRect, ... }: Props) {
  const style = anchorRect
    ? clampToCanvas({
        left: anchorRect.left + anchorRect.width + 12,
        top:  anchorRect.top,
      })
    : { right: 24, bottom: 28 };  // fallback
  return <div className="absolute ..." style={style}>...</div>;
}
```

`clampToCanvas` keeps the sticky inside the canvas container's bounds.
Falls back to the bottom-right anchor when the region is off-screen.

### What does NOT change

- `RegionOverlay.tsx` and `TextLayer.tsx` keep their Konva implementations
  (with the existing color palette change already shipped).
- `workspaceStore` still owns selection, draw mode, pan/zoom — Konva
  reads from it and writes back.
- Region geometry persistence still flows through `api.updateRegions`.

---

## 5. Chapter export

### Scope

`api.exportChapter(chapterId, opts)` is a client-only feature using
`JSZip` and `jspdf` (both already in `package.json`). No server route.

Supported formats:

| Format | Output filename | Content |
|---|---|---|
| `cbz` | `{series}-ch{N}.cbz` | ZIP of PNGs |
| `pdf` | `{series}-ch{N}.pdf` | Single multi-page PDF, A4-fit per page |
| `png` | `{series}-ch{N}.zip` | ZIP of raw PNGs (no `.cbz` extension) |
| `jpeg` | `{series}-ch{N}.zip` | ZIP of JPEGs re-encoded at quality 0.7 |

Page filenames inside the archive: zero-padded `001.png`, `002.png`, …
matching `LibraryPage.sortOrder + 1`.

No metadata. No ComicInfo.xml. No PDF title/author.

### Per-page source selection

For each `LibraryPage` in the chapter (sorted by `sortOrder`):

```ts
const detail = await api.getPage(p.serverPageId);
const completed = new Set(detail.completedStages);
const blob = completed.has("render")
  ? await api.getArtifactBlob(p.serverPageId, "render")
  : await api.getOriginalImage(p.serverPageId);
```

Untranslated pages ship as the raw Japanese upload at full-res.

### Hook + dialog wiring

New hook `neko-web/src/hooks/useChapterExport.ts`:

```ts
type ExportFormat = "cbz" | "pdf" | "png" | "jpeg";

interface ExportProgress {
  done: number;
  total: number;
  phase: "fetching" | "encoding" | "packaging" | "complete";
}

export function useChapterExport() {
  const [progress, setProgress] = useState<ExportProgress | null>(null);
  const cancelledRef = useRef(false);

  const start = useCallback(async (
    chapterId: string,
    format: ExportFormat,
  ): Promise<Blob | null> => {
    cancelledRef.current = false;
    // 1. Load chapter + pages from libraryDb
    // 2. For each page, fetch blob (render | original)
    //    setProgress({phase: "fetching", done: i, total})
    // 3. If jpeg: decode → canvas → toBlob(quality=0.7)
    //    setProgress({phase: "encoding", done: i, total})
    // 4. Package into zip / pdf
    //    setProgress({phase: "packaging", done: total, total})
    // 5. Return final Blob; trigger download in caller
  }, []);

  const cancel = useCallback(() => {
    cancelledRef.current = true;
  }, []);

  return { start, cancel, progress };
}
```

The cancel flag is checked between pages (and between encoding ops) — same
"soft cancel between work units" pattern we rejected for `run_all` but
correct here because JPEG re-encoding is CPU-bound on the main thread and
each page is a discrete 50–200ms unit.

`ExportDialog.tsx` (already in `components/overlays/`) consumes the hook,
shows a progress bar driven by `progress.done / progress.total` with the
current `phase` as a label, and offers a cancel button while in progress.
On completion, calls `URL.createObjectURL` + a synthesized `<a download>`
click to save the file.

### JPEG re-encoding details

```ts
async function reencodeAsJpeg(blob: Blob, quality = 0.7): Promise<Blob> {
  const bitmap = await createImageBitmap(blob);
  const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
  const ctx = canvas.getContext("2d")!;
  ctx.drawImage(bitmap, 0, 0);
  bitmap.close();
  return canvas.convertToBlob({ type: "image/jpeg", quality });
}
```

`OffscreenCanvas` keeps the main thread responsive. Falls back to a
regular `<canvas>` + `toBlob` on Safari < 16.4 if the global isn't
available.

### PDF layout

jsPDF, A4 portrait (210 × 297 mm), one page per image. Each image is
fit-scaled to maintain aspect ratio inside the A4 page with a 5mm margin:

```ts
const pdf = new jsPDF({ unit: "mm", format: "a4" });
const PAGE_W = 210, PAGE_H = 297, MARGIN = 5;
for (const [i, png] of pages.entries()) {
  if (i > 0) pdf.addPage();
  const dataUrl = await blobToDataUrl(png);
  const dims = await imageDims(png);  // intrinsic px
  const fit = fitInside(dims, { w: PAGE_W - 2*MARGIN, h: PAGE_H - 2*MARGIN });
  pdf.addImage(dataUrl, "PNG", (PAGE_W - fit.w)/2, (PAGE_H - fit.h)/2, fit.w, fit.h);
}
return pdf.output("blob");
```

### Filename composition

```ts
function exportFilename(series: Series, chapter: Chapter, format: ExportFormat): string {
  const slug = series.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  const n = String(chapter.number).padStart(2, "0");
  const ext = format === "cbz" ? "cbz" : format === "pdf" ? "pdf" : "zip";
  return `${slug || "chapter"}-ch${n}.${ext}`;
}
```

---

## File-level summary

### Server (`neko-server`)

- `neko/pipeline/session.py` — add `_write_thumbnail` helper; call from `PageSession.create`; round-trip `thumbnail.jpg` in `PageSessionStore.save/load`.
- `neko/pipeline/scheduler.py` — add `_current_run_task` field, wrap `run_all` body to track it, emit `run_cancelled` SSE event on `CancelledError`, add `cancel_current_run(page_id)` method.
- `neko/api/pages.py` — add `GET /pages/{id}/image`, `GET /pages/{id}/thumbnail`, `POST /pages/{id}/cancel`.

### Client (`neko-web`)

- `src/api/types.ts` — add `run_cancelled` event variant to `ServerEvent` union; remove `TranslationAlternate` type (no longer surfaced).
- `src/api/client.ts` — replace `getOriginalImage` stub with real call; add `getThumbnail`; remove `ocrRegion` and `translateRegion`.
- `src/db/libraryDb.ts` — add v3 migration: `by-pageId` index on `pages` store.
- `src/components/shared/PageThumb.tsx` — switch to `getThumbnail`, drop `completedStages` prop, cache via `libraryDb`.
- `src/components/workspace/Canvas.tsx` — add `onImageLoad` callback prop.
- `src/components/workspace/projection.ts` — **new file**: `projectRegion`, `useRegionScreenRect`.
- `src/components/workspace/RegionMarkLayer.tsx` — **new file**: numbered DOM chips over canvas.
- `src/components/workspace/StickyInspector.tsx` — accept `anchorRect` prop; remove "↻ re-ocr" button.
- `src/components/workspace/RegionInspector.tsx` — remove "↻ re-ocr" and "↻ re-translate" buttons and their callbacks.
- `src/views/WorkspaceView.tsx` — track `imageSize`, mount `RegionMarkLayer`, pass `anchorRect` to `StickyInspector`, remove `onReOcr` / `onReTranslate` wiring, handle `run_cancelled` SSE event.
- `src/hooks/useChapterExport.ts` — **new file**: orchestration hook.
- `src/components/overlays/ExportDialog.tsx` — wire to `useChapterExport`, add progress + cancel UI.

### Deleted / not built

- Per-region re-run server routes (not built).
- Translation alternates type + UI (already unwired, removed from spec scope).

---

## Acceptance criteria

- [ ] Uploading a new page produces `thumbnail.jpg` alongside `image.png`.
- [ ] `GET /pages/{id}/image` returns the original PNG; legacy sessions still work.
- [ ] `GET /pages/{id}/thumbnail` returns a JPEG ≤ 400px wide, generated on demand for legacy sessions.
- [ ] Library shelf, chapter grid, and `PageStrip` all show thumbnails sourced from `getThumbnail`, cached after first fetch.
- [ ] `POST /pages/{id}/cancel` cancels an in-flight `run_all` and emits a `run_cancelled` SSE event. Idempotent when nothing is in flight.
- [ ] `WorkspaceView` flips out of `PipelineRunningPanel` on `run_cancelled` with a "Run cancelled" toast.
- [ ] `RegionMarkLayer` renders numbered chips over the canvas, positioned correctly when panning and zooming.
- [ ] `StickyInspector` anchors to the selected region's top-right corner and clamps to the canvas bounds.
- [ ] `ExportDialog` exports a chapter in all four formats with a working progress bar and cancel button.
- [ ] Pages with no `render` artifact appear in the export as their original upload.
- [ ] No build, lint, or test regressions in `neko-web`.

---

## Out of scope

- Provider swap UI in `StageDetailPopover` (already a separate workflow).
- Backend cancel for individual stages (only `run_all` is cancellable).
- Glossary CRUD migration to a server store (stays in IndexedDB for now).
- ComicInfo.xml or any other export metadata (explicitly dropped).
- Cross-device library sync (out of scope for this product surface).
