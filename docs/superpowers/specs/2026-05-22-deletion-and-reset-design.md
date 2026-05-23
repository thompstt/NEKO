# Deletion and Reset — Design

**Date:** 2026-05-22
**Scope:** Frontend only (`neko-web/`). The server already exposes
`DELETE /pages/{id}` and `DELETE /pages/{id}/artifacts`, both wired into
`api.deletePage` and `api.resetArtifacts`.

## Goals

Three user-facing capabilities, all built on existing server primitives:

1. **Delete an individual page** from a chapter, with entry points in both the
   ChapterView grid and the WorkspaceView page strip.
2. **Delete a chapter** from a series, mirroring the existing
   delete-series cascade pattern.
3. **Reset the current page** in the workspace — clear all pipeline
   artifacts but preserve the source image.

## Non-goals

- Undo. Matches the existing "no undo" stance on series delete.
- Multi-select / bulk delete in the chapter grid.
- Re-ordering pages beyond simple `sortOrder` compaction after a delete.
- Resetting a single stage (only whole-page reset).
- Server changes — all primitives exist already.

## Design

### 1. Delete a page

Two entry points share one confirm dialog and one delete cascade.

**Entry A — `PageTile` in `ChapterView` grid.**
Add a hover-revealed `✕` affordance in the top-right corner of the tile.
The `✕` is positioned absolutely over the cover image, fades in on tile
hover, and `stopPropagation`s so it does not trigger the underlying `Link`
to the workspace.

**Entry B — workspace `PageStrip`.**
Same hover-revealed `✕` treatment on each strip thumbnail.

**Shared confirm dialog — `DeletePageConfirmDialog`.**
Body: `"Page X will be permanently deleted from your library and the
server. This cannot be undone."` Footer: hanko-colored "delete" + ghost
"cancel" buttons, matching `DeleteSeriesConfirmDialog`.

**Cascade (shared helper `deletePageCascade(pageRow)`):**

1. `api.deletePage(serverPageId)` — tolerant of 404 (server session may
   already be gone).
2. `db.delete("pages", row.id)`
3. `db.delete("pageFlags", serverPageId)` — opportunistic cleanup.
4. Re-fetch the parent chapter, remove `serverPageId` from
   `chapter.pageIds`, bump `updatedAt`, persist.
5. Re-sequence remaining pages' `sortOrder` (0, 1, 2, …) so the "p. NNN"
   numbering has no gaps. Persist each updated row.

After the cascade:

- **ChapterView grid:** refresh the chapter; toast `"Deleted page X"`.
- **Workspace PageStrip:**
  - If the deleted page is currently open, navigate to the next sibling
    in `sortOrder` order; if it was the last, navigate to the previous;
    if it was the only page in the chapter, navigate to `/chapter/{id}`.
  - Otherwise, leave the current page open and refresh the strip.

### 2. Delete a chapter

Mirrors the existing `EditSeriesDialog` → `DeleteSeriesConfirmDialog`
flow.

**Trigger.** A new "Edit chapter" `InkButton` in the `ChapterView`
`DeskHeader` right slot, alongside "Upload pages" and "Export".

**New dialog — `EditChapterDialog`** (`LibraryDialogs.tsx`):

- Fields: chapter number (numeric, step `0.5`), optional title.
- Footer left: hanko-italic "Delete chapter…" link →
  `DeleteChapterConfirmDialog`.
- Footer right: ghost "cancel" + primary "save".
- Save path: update `chapters` row with new `number` / `title`, bump
  `updatedAt`, close.

**New dialog — `DeleteChapterConfirmDialog`** (`LibraryDialogs.tsx`):

Body: `"Chapter X — title and all N pages will be permanently deleted
from your library and the server. This cannot be undone."`

**Cascade.** For each page row in the chapter, run `deletePageCascade`
(without the chapter-`pageIds` re-write — the chapter is about to be
deleted). Then `db.delete("chapters", chapterId)`. Then navigate to `/`
and toast `"Deleted chapter X"`.

### 3. Reset workspace

A "Reset this page…" link in the `PipelineRunningPanel` footer, styled
like the "Delete series…" link in `EditSeriesDialog`
(hanko-italic, no border).

**Disabled when a stage is running.** Tooltip: `"Cancel the run first"`.
Resetting mid-run would race against in-flight `stage_completed` /
`stage_progress` SSE events.

**Confirm dialog — `ResetPageConfirmDialog`**:

Body: `"All detection, OCR, translation, inpaint, and render artifacts
will be cleared. The source image is preserved."`

**Cascade:**

1. `api.resetArtifacts(pageId)` — server clears artifacts on disk and in
   memory, preserves the source image.
2. `usePipelineStore.getState().reset()` — clears `completedStages`,
   `runningStage`, `loadingModel`, `stageProgress`, `error`,
   `stageVersions`.
3. `useEditorStore.getState().clear(pageId)` — clear text overrides /
   layer visibility for this page. (If the store does not expose a
   per-page clear, fall back to clearing the whole overrides map; the
   editor is keyed on a single open page at a time.)
4. `queryClient.invalidateQueries({ queryKey: ["page", pageId] })` —
   force `pageDetail` to refetch the empty `completedStages` from the
   server.
5. Local component state for `regions`, `ocrData`, `translationData`
   clears naturally via the existing effects keyed on `completed`.
6. Toast: `"Page reset"`.

## Files touched

```
neko-web/src/components/library/PageTile.tsx           # hover ✕, onDelete prop
neko-web/src/components/library/LibraryDialogs.tsx     # 4 new dialogs
neko-web/src/components/workspace/PageStrip.tsx        # hover ✕, delete wiring
neko-web/src/components/workspace/PipelineRunningPanel.tsx  # reset link
neko-web/src/views/ChapterView.tsx                     # Edit chapter button, page delete handler
neko-web/src/views/WorkspaceView.tsx                   # reset handler, post-delete nav
neko-web/src/util/deletePageCascade.ts (new)           # shared cascade helper
```

No server changes. No new API routes. No new IndexedDB schema.

## Data flow summary

```
Delete page (grid)       PageTile.onDelete → ChapterView → deletePageCascade → refresh
Delete page (workspace)  PageStrip ✕ → WorkspaceView → deletePageCascade → navigate
Delete chapter           ChapterView "Edit chapter" → EditChapterDialog
                         → DeleteChapterConfirmDialog → for-each deletePageCascade
                         → db.delete chapter → navigate("/")
Reset page               PipelineRunningPanel "Reset this page…"
                         → ResetPageConfirmDialog → api.resetArtifacts
                         → pipelineStore.reset() → editorStore.clear()
                         → queryClient.invalidate(["page", pageId])
```

## Error handling

- `api.deletePage` 404 → ignored (server-side session already gone; the
  IDB row is still removed).
- `api.deletePage` network/5xx → toast the error, but still remove the
  IDB row so the UI doesn't get stuck showing a phantom page. (Matches
  the existing series-delete tolerance.)
- `api.resetArtifacts` 404 → ignored (page may have already been
  deleted server-side — proceed with local clears).
- `api.resetArtifacts` 5xx → toast, do not clear local state. The user
  retries.

## Out of scope (revisit if needed)

- Bulk select + delete in the chapter grid.
- Soft delete / trash / recover.
- Resetting a single pipeline stage instead of the whole page.
- Re-ordering pages by drag in the chapter grid.
