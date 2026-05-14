# Web Feature Parity — Five Gap-Close Features

**Status:** Design
**Date:** 2026-05-13

## Goals

Close five feature gaps between the macOS Swift client and neko-web so the web UI reaches parity for the core translation workflow.

1. **Add custom HF model** -- UI to register user-supplied HuggingFace models.
2. **Translation API keys** -- UI to view, set, and clear DeepL / Google Translate secrets.
3. **On-connect reconciliation** -- Re-sync pipeline state from server after SSE reconnects.
4. **Missing artifact recovery** -- Detect and re-fetch artifacts the server has but the client lost.
5. **CBZ / PDF export** -- Batch-export a chapter's rendered pages as a comic archive or PDF.

## Non-goals

- Offline artifact caching in IndexedDB (the web app fetches artifacts on demand today; that model stays).
- Page reordering, keyboard shortcuts, or other macOS-parity items outside these five.
- Local-only export (all render blobs are fetched fresh from the server).

## Existing state

- **API client** (`api/client.ts`): `api.addModel()`, `api.listModels()`, `api.deleteModel()` already exist. No secrets endpoints yet.
- **ModelsTab** (`components/settings/ModelsTab.tsx`): lists models grouped by stage, handles download/cancel/delete-cache. No "add model" UI.
- **SettingsView**: two tabs (Server, Models). No Translation tab.
- **EventStream** (`api/eventStream.ts`): SSE with auto-reconnect and `onConnected` / `onDisconnected` callbacks. `onConnected` is not used for state sync today.
- **PipelineStore** (`stores/pipelineStore.ts`): tracks `completedStages` as a `Set<PipelineStage>`. Has `setCompletedStages(stages: string[])`.
- **Export**: single-page PNG download via blob + anchor click in PipelineToolbar.
- **Server endpoints**: `POST /config/models`, `DELETE /config/models/{id}`, `GET /config/secrets`, `PUT /config/secrets` all exist and are tested.

## File layout

```
neko-web/src/
  api/
    client.ts                    MODIFIED: add getSecrets, updateSecrets
    types.ts                     MODIFIED: add SecretsResponse type
  components/
    settings/
      ModelsTab.tsx              MODIFIED: add "Add Model" button + dialog
      TranslationTab.tsx         NEW: API key management UI
    workspace/
      PipelineToolbar.tsx        MODIFIED: add "Export Chapter" button
      ExportDialog.tsx           NEW: chapter export with page selection + format
  views/
    SettingsView.tsx             MODIFIED: add "Translation" tab
    WorkspaceView.tsx            MODIFIED: reconciliation on SSE reconnect
  hooks/
    useReconciliation.ts         NEW: on-connect sync + artifact recovery logic
package.json                     MODIFIED: + jszip, jspdf
```

---

## Feature 1: Add Custom HF Model

### UI

Add an "Add Model" button in the ModelsTab header (right-aligned, `bg-blue-600` style). Clicking it opens a `DialogShell` modal with:

- **Repo ID** -- text input, placeholder `org/model-name`
- **Filename** -- text input, placeholder `model.onnx`
- **Stage** -- `<select>` dropdown with options: detect, ocr, translate, inpaint, render

Submit calls `api.addModel({ repoId, filename, stage })`. On success: close dialog, invalidate `"models"` query key, show success toast. On error: show error toast, keep dialog open.

Validation: repo ID and filename must be non-empty after trim. Disable the submit button until both are filled.

### API

`api.addModel()` already exists in `client.ts`:

```typescript
addModel: (req: AddModelRequest) => apiJson<ModelInfo>("/config/models", "POST", req)
```

`AddModelRequest` already exists in `types.ts`. No server or API client changes needed.

---

## Feature 2: Translation API Keys

### API additions

Add to `client.ts`:

```typescript
getSecrets: () => apiFetch<SecretsResponse>("/config/secrets"),
updateSecrets: (body: SecretsUpdate) => apiJson<SecretsResponse>("/config/secrets", "PUT", body),
```

Add to `types.ts`:

```typescript
export interface SecretsResponse {
  deeplApiKey: boolean;
  googleApiKey: boolean;
}

export interface SecretsUpdate {
  deeplApiKey?: string;
  googleApiKey?: string;
}
```

The server returns booleans indicating whether each key is set (never the actual value). To clear a key, send an empty string.

### UI

New `TranslationTab.tsx` component, added as a third tab in `SettingsView.tsx`.

Layout (mirrors ServerTab pattern, `max-w-md`):

**DeepL section:**
- Status badge: green "Set" or neutral "Not set" based on `secretsQuery.data.deeplApiKey`
- Password input for the API key (never pre-filled -- server doesn't return the value)
- Two buttons: "Save" (calls `updateSecrets({ deeplApiKey: value })`), "Clear" (calls `updateSecrets({ deeplApiKey: "" })`)

**Google Translate section:**
- Same pattern as DeepL, using `googleApiKey` field.

Uses `useQuery({ queryKey: ["secrets"], queryFn: api.getSecrets })` to fetch status on mount. Invalidates the `"secrets"` query key after save/clear. Shows toast on success/error.

### Tab addition

`SettingsView.tsx` changes:

```typescript
const TABS = ["Server", "Models", "Translation"] as const;
```

Render `<TranslationTab />` when `tab === "Translation"`.

---

## Feature 3: On-Connect Reconciliation

### Hook: `useReconciliation.ts`

A custom hook that accepts a `pageId` and an `EventStream` reference. Listens for the `onConnected` callback.

When SSE reconnects:

1. Call `api.getPage(pageId)` to get `{ completedStages: string[] }` from the server.
2. Compare with `pipelineStore.completedStages`.
3. If the server has stages the client doesn't, call `pipelineStore.setCompletedStages(serverStages)`.
4. If any stages were recovered, show an info toast: "Synced N stage(s) from server".

### Integration

In `WorkspaceView.tsx`, the existing `useEffect` that creates an `EventStream` already sets `es.onEvent`. Add:

```typescript
es.onConnected = () => reconcile(pageId);
```

Where `reconcile` is provided by `useReconciliation`.

### Edge cases

- If `pageId` is null (no page open), skip reconciliation.
- If the fetch fails (server down after brief reconnect), swallow the error silently -- the SSE will disconnect again and retry.

---

## Feature 4: Missing Artifact Recovery

This is bundled into the same `useReconciliation` hook since it logically follows stage sync.

### Behavior

After step 3 of reconciliation (stages synced), for each newly-recovered stage that produces a viewable artifact (`detect` mask, `inpaint`, `render`):

- The web app already fetches these on-demand when the user views them (Canvas fetches render blob, RegionEditor fetches detect/ocr/translate JSON).
- No additional fetch is needed. The reconciliation ensures `completedStages` is correct, which unlocks the UI to fetch artifacts when the user interacts.

In practice, "artifact recovery" on the web means "stage state recovery" -- once the pipeline store knows a stage is done, the existing on-demand fetching handles the rest. This is different from the macOS client which caches artifacts to disk and needs to backfill missing files.

If a user toggles to the rendered image view and the render artifact can't be fetched (404 / server error), show an error toast: "Could not load render artifact". This error path already exists in the Canvas component.

### Why not proactively fetch artifacts

- The web app doesn't persist artifacts in IndexedDB (images are fetched each session).
- Pre-fetching large PNG blobs on reconnect wastes bandwidth if the user doesn't view them.
- The on-demand model is simpler and already works.

---

## Feature 5: CBZ / PDF Export

### Dependencies

```
npm install jszip jspdf
```

- **jszip** (~45KB): create ZIP archives in-browser for CBZ format.
- **jspdf** (~280KB): generate PDF documents with embedded images.

### Entry point

Add an "Export Chapter" button in `PipelineToolbar.tsx` next to the existing Export (single PNG) button. This button opens `ExportDialog.tsx`. It's enabled when at least one page in the chapter has a completed render stage.

The toolbar needs access to the current chapter's page list. Pass `chapterId` as a prop from `WorkspaceView` (which already loads it from the route/library context).

### ExportDialog component

A `DialogShell`-based modal with:

**Header:** "Export Chapter"

**Format selector:** Two radio buttons or a toggle -- CBZ / PDF.

**Page list:** Scrollable checklist of all pages in the chapter. Each row shows:
- Checkbox (checked by default)
- Thumbnail (from IndexedDB)
- Page number
- Disabled + unchecked if render stage is not complete (greyed out, tooltip: "Not yet rendered")

Render-completeness is determined by calling `api.getPage(serverPageId)` for each page and checking if `completedStages` includes `"render"`. Fetch these in parallel on dialog open.

**Select all / Deselect all** toggle link.

**Export button:** Disabled if no pages selected. Shows progress during export.

### Export flow

1. User clicks Export. Button changes to "Exporting... (3/12)" with a progress bar.
2. For each selected page (in sort order), fetch `api.getArtifactBlob(serverPageId, "render")`.
3. Build the archive:

**CBZ path:**
```typescript
const zip = new JSZip();
for (const [i, blob] of blobs.entries()) {
  zip.file(`${String(i + 1).padStart(3, "0")}.png`, blob);
}
const cbzBlob = await zip.generateAsync({ type: "blob" });
// trigger download as {seriesName}-Ch{chapterNumber}.cbz
```

**PDF path:**
```typescript
const pdf = new jsPDF();
for (const [i, blob] of blobs.entries()) {
  const url = URL.createObjectURL(blob);
  const img = new Image();
  // load image to get dimensions
  // pdf.addImage(url, "PNG", 0, 0, width, height);
  // if not last page: pdf.addPage([width, height]);
  URL.revokeObjectURL(url);
}
const pdfBlob = pdf.output("blob");
// trigger download as {seriesName}-Ch{chapterNumber}.pdf
```

4. On completion, show success toast with filename. Close dialog.

### Error handling

- If a single page's artifact fetch fails, skip it, show a warning toast ("Skipped page N: artifact not available"), continue with remaining pages.
- If all fetches fail, show error toast, re-enable the Export button.

### Page metadata

The dialog needs series name and chapter number for the filename. These come from IndexedDB:
- Load chapter by `chapterId` to get `seriesId` and `number`
- Load series by `seriesId` to get `name`

---

## Testing approach

- **Add Model dialog:** unit test that submit calls `api.addModel` with correct payload; disabled state when fields empty.
- **TranslationTab:** unit test that status badges reflect query data; save/clear call correct API.
- **useReconciliation:** unit test that `setCompletedStages` is called with server data when stages differ; toast shown when stages recovered; no-op when stages match.
- **ExportDialog:** unit test that page selection toggling works; disabled state for unrendered pages; correct filenames generated.
- **Integration:** manual testing of full export flow with a multi-page chapter.
