# Deletion and Reset Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add three frontend capabilities — delete a page, delete a chapter, and reset the current page — built on existing server primitives.

**Architecture:** Pure frontend change in `neko-web/`. A single shared cascade helper (`deletePageCascade`) is consumed by both page-delete entry points and by the chapter-delete loop. Four new dialogs in `LibraryDialogs.tsx` provide consistent hanko-styled confirmation UI. The workspace reset reuses `api.resetArtifacts` and clears the pipeline store + react-query cache + editor state.

**Tech Stack:** React 18, TypeScript, Zustand, react-router, @tanstack/react-query, IndexedDB via `idb`, Vitest + fake-indexeddb for tests, Tailwind for styling.

**Spec:** [`docs/superpowers/specs/2026-05-22-deletion-and-reset-design.md`](../specs/2026-05-22-deletion-and-reset-design.md)

---

## File Map

**Create:**
- `neko-web/src/util/deletePageCascade.ts` — shared helper that deletes the server page session and the IDB rows
- `neko-web/src/util/__tests__/deletePageCascade.test.ts` — unit tests against `fake-indexeddb`

**Modify:**
- `neko-web/src/components/library/LibraryDialogs.tsx` — add `DeletePageConfirmDialog`, `EditChapterDialog`, `DeleteChapterConfirmDialog`, `ResetPageConfirmDialog`
- `neko-web/src/components/library/PageTile.tsx` — hover ✕ + `onDelete` prop
- `neko-web/src/views/ChapterView.tsx` — wire page-delete; add "Edit chapter" header button + dialog orchestration
- `neko-web/src/components/workspace/PageStrip.tsx` — hover ✕ + `onDelete` callback
- `neko-web/src/components/workspace/PipelineRunningPanel.tsx` — "Reset this page…" footer link
- `neko-web/src/views/WorkspaceView.tsx` — page-delete handler with post-delete navigation; reset handler

No server changes. No IndexedDB schema changes.

---

## Task 1: Shared `deletePageCascade` helper

**Why this is first:** Both page-delete entry points and the chapter-delete loop call this. Writing and unit-testing it first means the later UI tasks only need to wire callbacks.

**Files:**
- Create: `neko-web/src/util/deletePageCascade.ts`
- Test: `neko-web/src/util/__tests__/deletePageCascade.test.ts`

- [ ] **Step 1: Write the failing test**

Create `neko-web/src/util/__tests__/deletePageCascade.test.ts`:

```ts
import "fake-indexeddb/auto";
import { describe, it, expect, beforeEach, vi } from "vitest";
import { libraryDb, _resetDbForTesting, type Chapter, type LibraryPage } from "../../db/libraryDb";
import { deletePageCascade } from "../deletePageCascade";

vi.mock("../../api/client", () => ({
  api: {
    deletePage: vi.fn().mockResolvedValue(undefined),
  },
}));

import { api } from "../../api/client";

beforeEach(async () => {
  _resetDbForTesting();
  const db = await libraryDb();
  const tx = db.transaction(["series", "chapters", "pages", "pageFlags"], "readwrite");
  await tx.objectStore("series").clear();
  await tx.objectStore("chapters").clear();
  await tx.objectStore("pages").clear();
  await tx.objectStore("pageFlags").clear();
  await tx.done;
  vi.mocked(api.deletePage).mockClear();
  vi.mocked(api.deletePage).mockResolvedValue(undefined);
});

async function seedChapter(): Promise<{ chapter: Chapter; pages: LibraryPage[] }> {
  const db = await libraryDb();
  const chapter: Chapter = {
    id: "chap-1",
    seriesId: "ser-1",
    number: 1,
    pageIds: ["srv-a", "srv-b", "srv-c"],
    createdAt: new Date(),
    updatedAt: new Date(),
  };
  const pages: LibraryPage[] = [
    { id: "row-a", chapterId: "chap-1", serverPageId: "srv-a", sortOrder: 0 },
    { id: "row-b", chapterId: "chap-1", serverPageId: "srv-b", sortOrder: 1 },
    { id: "row-c", chapterId: "chap-1", serverPageId: "srv-c", sortOrder: 2 },
  ];
  await db.put("chapters", chapter);
  for (const p of pages) await db.put("pages", p);
  return { chapter, pages };
}

describe("deletePageCascade", () => {
  it("deletes server session, IDB row, pageFlags, updates chapter, and compacts sort order", async () => {
    const db = await libraryDb();
    const { pages } = await seedChapter();
    await db.put("pageFlags", { pageId: "srv-b", markedDone: true });

    await deletePageCascade(pages[1]); // delete middle page

    expect(api.deletePage).toHaveBeenCalledWith("srv-b");
    expect(await db.get("pages", "row-b")).toBeUndefined();
    expect(await db.get("pageFlags", "srv-b")).toBeUndefined();

    const chapter = await db.get("chapters", "chap-1");
    expect(chapter?.pageIds).toEqual(["srv-a", "srv-c"]);

    const remaining = await db.getAllFromIndex("pages", "by-chapter", "chap-1");
    remaining.sort((a, b) => a.sortOrder - b.sortOrder);
    expect(remaining.map((r) => r.serverPageId)).toEqual(["srv-a", "srv-c"]);
    expect(remaining.map((r) => r.sortOrder)).toEqual([0, 1]);
  });

  it("ignores 404 from api.deletePage and still removes the IDB row", async () => {
    const { pages } = await seedChapter();
    vi.mocked(api.deletePage).mockRejectedValueOnce({ status: 404, message: "not found" });

    await deletePageCascade(pages[0]);

    const db = await libraryDb();
    expect(await db.get("pages", "row-a")).toBeUndefined();
  });

  it("re-throws non-404 errors after still removing the IDB row", async () => {
    const { pages } = await seedChapter();
    vi.mocked(api.deletePage).mockRejectedValueOnce({ status: 500, message: "boom" });

    await expect(deletePageCascade(pages[0])).rejects.toMatchObject({ status: 500 });

    const db = await libraryDb();
    expect(await db.get("pages", "row-a")).toBeUndefined();
  });

  it("skips chapter rewrite when `skipChapterRewrite` is true (chapter is about to be deleted)", async () => {
    const { pages } = await seedChapter();
    await deletePageCascade(pages[1], { skipChapterRewrite: true });

    const db = await libraryDb();
    const chapter = await db.get("chapters", "chap-1");
    expect(chapter?.pageIds).toEqual(["srv-a", "srv-b", "srv-c"]); // unchanged
    expect(await db.get("pages", "row-b")).toBeUndefined();
  });
});
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd neko-web && npx vitest run src/util/__tests__/deletePageCascade.test.ts`
Expected: FAIL with "Cannot find module '../deletePageCascade'".

- [ ] **Step 3: Implement the helper**

Create `neko-web/src/util/deletePageCascade.ts`:

```ts
/**
 * deletePageCascade — single source of truth for removing a page from
 * both the server (via `api.deletePage`) and the local IndexedDB.
 *
 * Cascade:
 *   1. DELETE the server page session (404 is tolerated; the session may
 *      already be gone). Other errors are re-thrown after the IDB row is
 *      removed, so the UI does not get stuck showing a phantom page.
 *   2. Remove the `pages` row.
 *   3. Remove the `pageFlags` row, if any.
 *   4. Rewrite the parent chapter: drop the serverPageId from `pageIds`,
 *      bump `updatedAt`. Pass `skipChapterRewrite: true` when the parent
 *      chapter is about to be deleted (saves a write + transaction).
 *   5. Re-sequence the remaining pages' sortOrder so it stays contiguous.
 */

import { libraryDb, type LibraryPage } from "../db/libraryDb";
import { api } from "../api/client";

export interface DeletePageCascadeOptions {
  skipChapterRewrite?: boolean;
}

function isNotFoundError(err: unknown): boolean {
  if (err && typeof err === "object" && "status" in err) {
    return (err as { status: number }).status === 404;
  }
  return false;
}

export async function deletePageCascade(
  page: LibraryPage,
  opts: DeletePageCascadeOptions = {},
): Promise<void> {
  let serverErr: unknown = null;
  try {
    await api.deletePage(page.serverPageId);
  } catch (err) {
    if (!isNotFoundError(err)) serverErr = err;
  }

  const db = await libraryDb();
  await db.delete("pages", page.id);
  try {
    await db.delete("pageFlags", page.serverPageId);
  } catch {
    /* pageFlags row may not exist — ignore */
  }

  if (!opts.skipChapterRewrite) {
    const chapter = await db.get("chapters", page.chapterId);
    if (chapter) {
      chapter.pageIds = chapter.pageIds.filter((id) => id !== page.serverPageId);
      chapter.updatedAt = new Date();
      await db.put("chapters", chapter);
    }

    const remaining = await db.getAllFromIndex("pages", "by-chapter", page.chapterId);
    remaining.sort((a, b) => a.sortOrder - b.sortOrder);
    for (let i = 0; i < remaining.length; i++) {
      if (remaining[i].sortOrder !== i) {
        remaining[i].sortOrder = i;
        await db.put("pages", remaining[i]);
      }
    }
  }

  if (serverErr) throw serverErr;
}
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd neko-web && npx vitest run src/util/__tests__/deletePageCascade.test.ts`
Expected: 4 tests pass.

- [ ] **Step 5: Type-check**

Run: `cd neko-web && npx tsc -b --noEmit`
Expected: no errors.

- [ ] **Step 6: Commit**

```bash
git add neko-web/src/util/deletePageCascade.ts neko-web/src/util/__tests__/deletePageCascade.test.ts
git commit -m "feat(library): shared deletePageCascade helper

Removes the server page session, IDB page row, opportunistic pageFlags
row, updates the parent chapter's pageIds, and re-compacts the
sortOrder of the remaining pages. 404 from the server is tolerated.

Used by the chapter grid, the workspace page strip, and the
chapter-delete cascade."
```

---

## Task 2: Add the four new dialogs to `LibraryDialogs.tsx`

**Files:**
- Modify: `neko-web/src/components/library/LibraryDialogs.tsx`

- [ ] **Step 1: Append the four new dialogs**

Append these four exports to `neko-web/src/components/library/LibraryDialogs.tsx` (after the existing `CreateChapterDialog`):

```tsx
export function DeletePageConfirmDialog({
  open,
  pageNumber,
  onClose,
  onConfirm,
}: DialogProps & {
  pageNumber: number | null;
  onConfirm: () => void;
}) {
  if (pageNumber == null) return null;
  return (
    <DialogShell open={open} onClose={onClose}>
      <h2 className="mb-1 font-serif text-[20px] font-semibold text-ink">Delete page?</h2>
      <p className="mb-5 font-serif italic text-[13px] text-ink-2 leading-relaxed">
        Page {pageNumber} will be permanently deleted from your library and the
        server. This cannot be undone.
      </p>
      <div className="flex justify-end gap-2">
        <InkButton variant="ghost" small onClick={onClose}>
          cancel
        </InkButton>
        <InkButton variant="hanko" small onClick={onConfirm}>
          delete
        </InkButton>
      </div>
    </DialogShell>
  );
}

export interface ChapterEditPatch {
  number: number;
  title?: string;
}

export function EditChapterDialog({
  open,
  chapter,
  onClose,
  onSubmit,
  onRequestDelete,
}: DialogProps & {
  chapter: { id: string; number: number; title?: string } | null;
  onSubmit: (patch: ChapterEditPatch) => void;
  onRequestDelete: () => void;
}) {
  const [number, setNumber] = useState("1");
  const [title, setTitle] = useState("");

  useEffect(() => {
    if (!open || !chapter) return;
    setNumber(String(chapter.number));
    setTitle(chapter.title ?? "");
  }, [open, chapter]);

  if (!chapter) return null;

  const handleSubmit = () => {
    const num = parseFloat(number);
    if (isNaN(num)) return;
    onSubmit({ number: num, title: title.trim() || undefined });
    onClose();
  };

  return (
    <DialogShell open={open} onClose={onClose}>
      <h2 className="mb-1 font-serif text-[20px] font-semibold text-ink">Edit chapter</h2>
      <p className="mb-5 font-serif italic text-[12px] text-ink-3">Rename or renumber this chapter.</p>
      <input
        className={inputClass}
        placeholder="Chapter number"
        type="number"
        step="0.5"
        value={number}
        onChange={(e) => setNumber(e.target.value)}
        autoFocus
      />
      <input
        className={inputClass}
        placeholder="Title (optional)"
        value={title}
        onChange={(e) => setTitle(e.target.value)}
      />
      <div className="flex justify-between items-center mt-4">
        <button
          type="button"
          onClick={onRequestDelete}
          className="bg-transparent border-0 font-serif italic text-[12px] text-hanko-dk hover:text-hanko cursor-pointer"
        >
          Delete chapter…
        </button>
        <div className="flex gap-2">
          <InkButton variant="ghost" small onClick={onClose}>
            cancel
          </InkButton>
          <InkButton variant="primary" small onClick={handleSubmit}>
            save
          </InkButton>
        </div>
      </div>
    </DialogShell>
  );
}

export function DeleteChapterConfirmDialog({
  open,
  chapter,
  pageCount,
  onClose,
  onConfirm,
}: DialogProps & {
  chapter: { number: number; title?: string } | null;
  pageCount: number;
  onConfirm: () => void;
}) {
  if (!chapter) return null;
  const titleSuffix = chapter.title ? ` — ${chapter.title}` : "";
  return (
    <DialogShell open={open} onClose={onClose}>
      <h2 className="mb-1 font-serif text-[20px] font-semibold text-ink">Delete chapter?</h2>
      <p className="mb-5 font-serif italic text-[13px] text-ink-2 leading-relaxed">
        Chapter {chapter.number}{titleSuffix} and all {pageCount} page{pageCount === 1 ? "" : "s"} will be
        permanently deleted from your library and the server. This cannot be undone.
      </p>
      <div className="flex justify-end gap-2">
        <InkButton variant="ghost" small onClick={onClose}>
          cancel
        </InkButton>
        <InkButton variant="hanko" small onClick={onConfirm}>
          delete
        </InkButton>
      </div>
    </DialogShell>
  );
}

export function ResetPageConfirmDialog({
  open,
  pageNumber,
  onClose,
  onConfirm,
}: DialogProps & {
  pageNumber: number | null;
  onConfirm: () => void;
}) {
  return (
    <DialogShell open={open} onClose={onClose}>
      <h2 className="mb-1 font-serif text-[20px] font-semibold text-ink">Reset this page?</h2>
      <p className="mb-5 font-serif italic text-[13px] text-ink-2 leading-relaxed">
        All detection, OCR, translation, inpaint, and render artifacts for
        {pageNumber != null ? ` page ${pageNumber}` : " this page"} will be
        cleared. The source image is preserved.
      </p>
      <div className="flex justify-end gap-2">
        <InkButton variant="ghost" small onClick={onClose}>
          cancel
        </InkButton>
        <InkButton variant="hanko" small onClick={onConfirm}>
          reset
        </InkButton>
      </div>
    </DialogShell>
  );
}
```

- [ ] **Step 2: Type-check**

Run: `cd neko-web && npx tsc -b --noEmit`
Expected: no errors.

- [ ] **Step 3: Commit**

```bash
git add neko-web/src/components/library/LibraryDialogs.tsx
git commit -m "feat(library): add delete-page, edit/delete-chapter, reset-page dialogs

Four new dialogs mirroring the existing series-delete pattern (hanko-
styled confirm + ghost cancel). EditChapterDialog also exposes a
\"Delete chapter…\" footer link to chain into DeleteChapterConfirmDialog."
```

---

## Task 3: `PageTile` hover-✕ affordance

**Files:**
- Modify: `neko-web/src/components/library/PageTile.tsx`

- [ ] **Step 1: Replace `PageTile.tsx`**

Replace the file contents with:

```tsx
/**
 * PageTile — one tile inside a chapter's page grid. Shows the page preview
 * (rendered → inpainted → original fallback), progress dots, and any review
 * sticky notes.
 *
 * Click → navigate to the workspace for that page.
 * Hover → optional ✕ affordance when `onDelete` is provided.
 */

import { Link } from "react-router";
import type { PipelineStage } from "../../api/types";
import ProgressDots from "../shared/ProgressDots";
import HankoStamp from "../shared/HankoStamp";
import PageThumb from "../shared/PageThumb";
import { STAGE_DEFS } from "../../util/stageDef";

interface Props {
  pageId: string;
  pageNumber: number;
  completedStages: PipelineStage[];
  current?: boolean;
  flagged?: boolean;
  inReview?: boolean;
  /** When provided, a hover ✕ appears that fires this callback. */
  onDelete?: (pageId: string, pageNumber: number) => void;
}

export default function PageTile({
  pageId,
  pageNumber,
  completedStages,
  current,
  flagged,
  inReview,
  onDelete,
}: Props) {
  const isDone = completedStages.length === STAGE_DEFS.length;

  return (
    <Link
      to={`/workspace/${pageId}`}
      className="group flex flex-col gap-2 cursor-pointer relative text-ink no-underline"
    >
      <div
        className="relative"
        style={{
          padding: current ? 3 : 0,
          background: current ? "var(--color-hanko)" : "transparent",
          borderRadius: current ? 3 : 0,
        }}
      >
        <div className="aspect-[2/3] bg-page shadow-cover relative overflow-hidden rounded-[2px]">
          <PageThumb pageId={pageId} alt={`page ${pageNumber}`} />

          {isDone && (
            <div className="absolute bottom-2 right-2">
              <HankoStamp glyph="完" size={30} tilt={-5} />
            </div>
          )}
          {flagged && (
            <span
              className="absolute top-2 right-2 px-2 py-[3px] text-[10px] italic font-serif shadow-stamp"
              style={{ background: "var(--color-stickynote)", color: "var(--color-stickynote-ink)", transform: "rotate(6deg)" }}
            >
              review me
            </span>
          )}
          {inReview && (
            <span className="absolute bottom-2 left-2 bg-ink text-page font-serif italic text-[9px] px-1.5 py-[3px]">
              in review
            </span>
          )}

          {onDelete && (
            <button
              type="button"
              aria-label={`Delete page ${pageNumber}`}
              onClick={(e) => {
                e.preventDefault();
                e.stopPropagation();
                onDelete(pageId, pageNumber);
              }}
              className="absolute top-1.5 right-1.5 w-6 h-6 rounded-full bg-paper/90 border border-ink-3/30 flex items-center justify-center font-serif text-ink-2 text-[14px] leading-none cursor-pointer opacity-0 group-hover:opacity-100 hover:bg-hanko hover:text-page hover:border-hanko transition-opacity"
            >
              ×
            </button>
          )}
        </div>

        {current && (
          <span
            className="absolute -top-2 -right-2 bg-hanko text-page font-serif italic px-2 py-[3px] text-[9px] shadow-stamp"
            style={{ transform: "rotate(8deg)" }}
          >
            open
          </span>
        )}
      </div>

      <div className="flex items-center justify-between px-0.5">
        <span className={`font-serif italic text-[12px] ${current ? "text-hanko font-semibold" : "text-ink-2"}`}>
          p. {String(pageNumber).padStart(3, "0")}
        </span>
        <ProgressDots done={completedStages} size={5} />
      </div>
    </Link>
  );
}
```

- [ ] **Step 2: Type-check**

Run: `cd neko-web && npx tsc -b --noEmit`
Expected: no errors.

- [ ] **Step 3: Commit**

```bash
git add neko-web/src/components/library/PageTile.tsx
git commit -m "feat(library): hover ✕ on PageTile when onDelete is provided

The affordance fades in on tile hover, stops link navigation, and calls
the supplied callback. Tiles without an onDelete prop render exactly as
before (no visual change)."
```

---

## Task 4: Wire page delete + chapter edit/delete in `ChapterView`

**Files:**
- Modify: `neko-web/src/views/ChapterView.tsx`

- [ ] **Step 1: Add imports for the new dialogs and helper**

In `neko-web/src/views/ChapterView.tsx`, replace the existing import block for `LibraryDialogs` (there isn't one yet) and add the helper import. Update the top imports to include:

```tsx
import {
  DeletePageConfirmDialog,
  EditChapterDialog,
  DeleteChapterConfirmDialog,
  type ChapterEditPatch,
} from "../components/library/LibraryDialogs";
import { deletePageCascade } from "../util/deletePageCascade";
```

- [ ] **Step 2: Add state for the three new dialogs**

Inside `ChapterView`, just after the existing `useState` declarations (`uploading`, `exportOpen`), add:

```tsx
const [editChapterOpen, setEditChapterOpen] = useState(false);
const [confirmDeleteChapterOpen, setConfirmDeleteChapterOpen] = useState(false);
const [pendingDelete, setPendingDelete] = useState<{ pageId: string; pageNumber: number } | null>(null);
```

- [ ] **Step 3: Add handlers**

Inside `ChapterView`, before the `return`, add:

```tsx
const handleDeletePage = useCallback(async () => {
  if (!pendingDelete) return;
  const target = pages.find((p) => p.serverPageId === pendingDelete.pageId);
  if (!target) {
    setPendingDelete(null);
    return;
  }
  try {
    await deletePageCascade(target);
    toast(`Deleted page ${pendingDelete.pageNumber}`, "info");
  } catch (err) {
    toast(`Delete partially failed: ${(err as Error).message}`, "error");
  } finally {
    setPendingDelete(null);
    await refresh();
  }
}, [pendingDelete, pages, refresh, toast]);

const handleEditChapter = useCallback(async (patch: ChapterEditPatch) => {
  if (!chapter) return;
  const db = await libraryDb();
  await db.put("chapters", {
    ...chapter,
    number: patch.number,
    title: patch.title,
    updatedAt: new Date(),
  });
  await refresh();
}, [chapter, refresh]);

const handleDeleteChapter = useCallback(async () => {
  if (!chapter) return;
  const target = chapter;
  try {
    for (const p of pages) {
      try {
        await deletePageCascade(p, { skipChapterRewrite: true });
      } catch (err) {
        // Continue: a single page failure shouldn't strand the rest.
        toast(`Failed to delete page ${p.sortOrder + 1}: ${(err as Error).message}`, "error");
      }
    }
    const db = await libraryDb();
    await db.delete("chapters", target.id);
    toast(`Deleted chapter ${target.number}`, "info");
    navigate("/");
  } catch (err) {
    toast(`Failed to delete chapter: ${(err as Error).message}`, "error");
    setConfirmDeleteChapterOpen(false);
    setEditChapterOpen(false);
  }
}, [chapter, pages, navigate, toast]);
```

- [ ] **Step 4: Add the "Edit chapter" header button**

In the `DeskHeader`'s `right` prop, insert a new ghost button between "Upload pages" and "Export":

```tsx
right={
  <>
    <InkButton variant="ghost" small onClick={() => fileInputRef.current?.click()}>
      {uploading ? "Uploading…" : "Upload pages"}
    </InkButton>
    <InkButton variant="ghost" small onClick={() => setEditChapterOpen(true)}>
      Edit chapter
    </InkButton>
    <InkButton
      variant="ghost"
      small
      onClick={() => setExportOpen(true)}
    >
      Export
    </InkButton>
    <InkButton variant="primary" onClick={openFirstPage}>Open workspace</InkButton>
  </>
}
```

- [ ] **Step 5: Wire `onDelete` on each `PageTile`**

In the page grid `map`, pass `onDelete`:

```tsx
{pages.map((p) => (
  <PageTile
    key={p.id}
    pageId={p.serverPageId}
    pageNumber={p.sortOrder + 1}
    completedStages={p.completedStages}
    onDelete={(pageId, pageNumber) => setPendingDelete({ pageId, pageNumber })}
  />
))}
```

- [ ] **Step 6: Mount the three dialogs**

Just before the closing `</div>` of the root `ChapterView` component (after `ExportDialog`), add:

```tsx
<DeletePageConfirmDialog
  open={pendingDelete != null}
  pageNumber={pendingDelete?.pageNumber ?? null}
  onClose={() => setPendingDelete(null)}
  onConfirm={handleDeletePage}
/>
<EditChapterDialog
  open={editChapterOpen && !confirmDeleteChapterOpen}
  chapter={chapter}
  onClose={() => setEditChapterOpen(false)}
  onSubmit={handleEditChapter}
  onRequestDelete={() => setConfirmDeleteChapterOpen(true)}
/>
<DeleteChapterConfirmDialog
  open={confirmDeleteChapterOpen}
  chapter={chapter}
  pageCount={pages.length}
  onClose={() => setConfirmDeleteChapterOpen(false)}
  onConfirm={handleDeleteChapter}
/>
```

- [ ] **Step 7: Type-check**

Run: `cd neko-web && npx tsc -b --noEmit`
Expected: no errors.

- [ ] **Step 8: Manual smoke test**

1. Run `cd neko-web && npm run dev`, plus the server (`cd neko-server && uvicorn neko.main:create_app --factory --reload --port 8080`).
2. Create a series, create a chapter, upload 3+ pages.
3. Hover any tile → confirm ✕ fades in and clicking does NOT navigate.
4. Click ✕ → confirm dialog opens. Cancel → tile remains.
5. Click ✕ again → confirm → tile disappears, others renumber contiguously, toast shows.
6. Click "Edit chapter" → rename, save. Header reflects new number/title.
7. Click "Edit chapter" again → "Delete chapter…" → confirm. App navigates back to `/`, series row no longer shows that chapter.

- [ ] **Step 9: Commit**

```bash
git add neko-web/src/views/ChapterView.tsx
git commit -m "feat(library): wire page-delete + edit/delete-chapter in ChapterView

- PageTile ✕ opens DeletePageConfirmDialog → deletePageCascade → refresh
- New \"Edit chapter\" header button opens EditChapterDialog
- EditChapterDialog \"Delete chapter…\" → DeleteChapterConfirmDialog
  → for-each cascade (skipChapterRewrite) → delete chapter row → navigate(\"/\")"
```

---

## Task 5: Wire delete from workspace `PageStrip`

**Files:**
- Modify: `neko-web/src/components/workspace/PageStrip.tsx`
- Modify: `neko-web/src/views/WorkspaceView.tsx`

- [ ] **Step 1: Add hover ✕ + `onDelete` prop to `PageStrip`**

Replace the file:

```tsx
/**
 * PageStrip — the workspace's left rail listing every page in this chapter
 * as a small vertical-aspect card with stage progress dots underneath.
 *
 * Clicking a card navigates to that page's workspace. A hover ✕ on each
 * card fires `onDelete(serverPageId, pageNumber)` when provided.
 */

import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { libraryDb, type Page } from "../../db/libraryDb";
import { api } from "../../api/client";
import type { PipelineStage } from "../../api/types";
import SectionLabel from "../shared/SectionLabel";
import ProgressDots from "../shared/ProgressDots";
import PageThumb from "../shared/PageThumb";

interface Props {
  chapterId: string | null;
  currentPageId: string;
  /** Bump this to force a re-fetch (e.g. after deleting a page). */
  refreshTick?: number;
  onDelete?: (serverPageId: string, pageNumber: number) => void;
}

interface Row { pageId: string; sortOrder: number; completedStages: PipelineStage[]; }

export default function PageStrip({ chapterId, currentPageId, refreshTick = 0, onDelete }: Props) {
  const [rows, setRows] = useState<Row[]>([]);
  const navigate = useNavigate();

  useEffect(() => {
    if (!chapterId) return;
    let cancelled = false;
    (async () => {
      const db = await libraryDb();
      const list: Page[] = await db.getAllFromIndex("pages", "by-chapter", chapterId);
      list.sort((a, b) => a.sortOrder - b.sortOrder);
      const detailed = await Promise.all(
        list.map(async (p) => {
          try {
            const d = await api.getPage(p.serverPageId);
            return { pageId: p.serverPageId, sortOrder: p.sortOrder, completedStages: d.completedStages as PipelineStage[] };
          } catch {
            return { pageId: p.serverPageId, sortOrder: p.sortOrder, completedStages: [] as PipelineStage[] };
          }
        }),
      );
      if (!cancelled) setRows(detailed);
    })();
    return () => { cancelled = true; };
  }, [chapterId, refreshTick]);

  return (
    <aside className="border-r border-ink-3/20 px-3.5 py-4 flex flex-col min-h-0 w-[108px]">
      <div className="flex items-baseline justify-between mb-3">
        <SectionLabel>pages</SectionLabel>
        <span className="font-serif italic text-[10px] text-ink-3">{rows.length}</span>
      </div>
      <div className="flex flex-col gap-[7px] overflow-y-auto flex-1 min-h-0 pr-0.5">
        {rows.map((r) => {
          const sel = r.pageId === currentPageId;
          const pageNumber = r.sortOrder + 1;
          return (
            <div
              key={r.pageId}
              className={`group relative aspect-[2/3] overflow-hidden rounded-[2px] transition-colors ${
                sel
                  ? "bg-page border-[1.5px] border-hanko"
                  : "bg-paper-dk border border-ink-3/30 hover:border-ink-3"
              }`}
            >
              <button
                type="button"
                onClick={() => navigate(`/workspace/${r.pageId}`)}
                className="absolute inset-0 cursor-pointer bg-transparent border-0 p-0"
                aria-label={`Open page ${pageNumber}`}
              />
              <div className="absolute inset-0 pointer-events-none">
                <PageThumb pageId={r.pageId} />
              </div>
              <span
                className={`absolute top-1 left-1 px-1 rounded-sm font-serif italic text-[10px] bg-paper/85 pointer-events-none ${
                  sel ? "text-hanko font-semibold" : "text-ink-3"
                }`}
              >
                {String(pageNumber).padStart(3, "0")}
              </span>
              <div className="absolute bottom-1 left-1 right-1 flex bg-paper/85 rounded-sm px-1 py-0.5 pointer-events-none">
                <ProgressDots done={r.completedStages} size={4} gap={2} />
              </div>
              {onDelete && (
                <button
                  type="button"
                  aria-label={`Delete page ${pageNumber}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onDelete(r.pageId, pageNumber);
                  }}
                  className="absolute top-1 right-1 w-5 h-5 rounded-full bg-paper/90 border border-ink-3/30 flex items-center justify-center font-serif text-ink-2 text-[11px] leading-none cursor-pointer opacity-0 group-hover:opacity-100 hover:bg-hanko hover:text-page hover:border-hanko transition-opacity"
                >
                  ×
                </button>
              )}
            </div>
          );
        })}
      </div>
    </aside>
  );
}
```

Note: The previous `<button>` wrapper around the whole tile is replaced with a `<div>` plus an absolutely-positioned overlay button, so the ✕ button can live as a sibling and capture clicks without nesting `<button>` inside `<button>` (invalid HTML).

- [ ] **Step 2: Add `pendingDelete` state + handler in `WorkspaceView`**

In `neko-web/src/views/WorkspaceView.tsx`:

Add to the imports:

```tsx
import { useNavigate } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { DeletePageConfirmDialog } from "../components/library/LibraryDialogs";
import { deletePageCascade } from "../util/deletePageCascade";
```

After the existing `useState` block (where `regions`, `chapterId`, etc. are declared), add:

```tsx
const navigate = useNavigate();
const queryClient = useQueryClient();
const [stripRefreshTick, setStripRefreshTick] = useState(0);
const [pendingDelete, setPendingDelete] = useState<{ pageId: string; pageNumber: number } | null>(null);
```

Then add the handler before the `return`:

```tsx
const handleDeletePage = useCallback(async () => {
  if (!pendingDelete) return;
  const targetPageId = pendingDelete.pageId;
  const db = await libraryDb();
  const row = (await db.getAllFromIndex("pages", "by-pageId", targetPageId))[0];
  if (!row) {
    setPendingDelete(null);
    return;
  }
  const chapterRowsBefore = chapterId
    ? (await db.getAllFromIndex("pages", "by-chapter", chapterId)).sort((a, b) => a.sortOrder - b.sortOrder)
    : [];
  try {
    await deletePageCascade(row);
    toast(`Deleted page ${pendingDelete.pageNumber}`, "info");
  } catch (err) {
    toast(`Delete partially failed: ${(err as Error).message}`, "error");
  }
  setPendingDelete(null);

  // Navigation: if we just deleted the currently-open page, move to a sibling.
  if (targetPageId === pageId) {
    const idx = chapterRowsBefore.findIndex((p) => p.serverPageId === targetPageId);
    const next = chapterRowsBefore[idx + 1] ?? chapterRowsBefore[idx - 1];
    if (next) {
      navigate(`/workspace/${next.serverPageId}`);
    } else if (chapterId) {
      navigate(`/chapter/${chapterId}`);
    } else {
      navigate("/");
    }
    return;
  }

  // Otherwise just refresh the strip in place.
  setStripRefreshTick((t) => t + 1);
}, [pendingDelete, pageId, chapterId, navigate, toast]);
```

- [ ] **Step 3: Pass `onDelete` + `refreshTick` to `PageStrip`**

Replace the `<PageStrip … />` call in the JSX with:

```tsx
<PageStrip
  chapterId={chapterId}
  currentPageId={pageId}
  refreshTick={stripRefreshTick}
  onDelete={(serverPageId, pageNumber) => setPendingDelete({ pageId: serverPageId, pageNumber })}
/>
```

- [ ] **Step 4: Mount `DeletePageConfirmDialog`**

Just before the closing `</div>` of `WorkspaceView`'s root (after the `<aside>…</aside>` block), add:

```tsx
<DeletePageConfirmDialog
  open={pendingDelete != null}
  pageNumber={pendingDelete?.pageNumber ?? null}
  onClose={() => setPendingDelete(null)}
  onConfirm={handleDeletePage}
/>
```

- [ ] **Step 5: Type-check**

Run: `cd neko-web && npx tsc -b --noEmit`
Expected: no errors.

- [ ] **Step 6: Manual smoke test**

1. Open a chapter with 3+ pages, enter the workspace on page 2.
2. Hover a non-current strip thumb → ✕ appears. Click → confirm → tile disappears from the strip, page numbers compact, current page stays open.
3. Delete the currently-open page → navigates to the next sibling automatically.
4. Delete the last remaining page → navigates back to the chapter view.

- [ ] **Step 7: Commit**

```bash
git add neko-web/src/components/workspace/PageStrip.tsx neko-web/src/views/WorkspaceView.tsx
git commit -m "feat(workspace): delete pages from the workspace page strip

PageStrip exposes a hover ✕ on each thumb. WorkspaceView orchestrates
the confirm dialog, runs deletePageCascade, and navigates to a sibling
page (or back to the chapter) when the currently-open page is deleted."
```

---

## Task 6: Workspace page reset

**Files:**
- Modify: `neko-web/src/components/workspace/PipelineRunningPanel.tsx`
- Modify: `neko-web/src/views/WorkspaceView.tsx`

- [ ] **Step 1: Add reset link to `PipelineRunningPanel`**

In `neko-web/src/components/workspace/PipelineRunningPanel.tsx`:

Add two new props to the `Props` interface:

```tsx
  onReset: () => void;
  /** False while a stage is running — reset is disabled to avoid SSE races. */
  canReset: boolean;
```

Update the destructure in the function signature:

```tsx
export default function PipelineRunningPanel({
  completedStages, runningStage, loadingModel,
  stageProgress, regions, gpu, memory, onCancel, onReset, canReset,
}: Props) {
```

Replace the existing footer `<div className="px-[22px] py-2.5 …"> … </div>` block with:

```tsx
<div className="px-[22px] py-2.5 border-t border-ink-3/15 flex justify-between items-center shrink-0">
  <span className="font-serif italic text-[12px] text-ink-3">GPU {gpu} · {memory}</span>
  <div className="flex items-center gap-3">
    <button
      type="button"
      onClick={onReset}
      disabled={!canReset}
      title={canReset ? undefined : "Cancel the run first"}
      className="bg-transparent border-0 font-serif italic text-[12px] text-hanko-dk hover:text-hanko cursor-pointer disabled:text-ink-3/40 disabled:cursor-not-allowed"
    >
      Reset this page…
    </button>
    <InkButton variant="ghost" small onClick={onCancel}>cancel run</InkButton>
  </div>
</div>
```

- [ ] **Step 2: Add reset state + handler in `WorkspaceView`**

In `neko-web/src/views/WorkspaceView.tsx`:

Add to the imports (the `LibraryDialogs` import added in Task 5 should be expanded):

```tsx
import { DeletePageConfirmDialog, ResetPageConfirmDialog } from "../components/library/LibraryDialogs";
```

Near the other dialog state, add:

```tsx
const [resetOpen, setResetOpen] = useState(false);
```

Add the handler before the `return`:

```tsx
const handleResetPage = useCallback(async () => {
  if (!pageId) return;
  try {
    await api.resetArtifacts(pageId);
  } catch (err) {
    const status = (err as { status?: number }).status;
    if (status !== 404) {
      toast(`Reset failed: ${(err as Error).message}`, "error");
      setResetOpen(false);
      return;
    }
    // 404 — proceed with local clears.
  }
  usePipelineStore.getState().reset();
  useEditorStore.getState().reset();
  await queryClient.invalidateQueries({ queryKey: ["page", pageId] });
  setResetOpen(false);
  toast("Page reset", "info");
}, [pageId, queryClient, toast]);
```

- [ ] **Step 3: Pass `onReset` + `canReset` to `PipelineRunningPanel`**

Update the `<PipelineRunningPanel … />` call:

```tsx
<PipelineRunningPanel
  completedStages={[...completed]}
  runningStage={runningStage}
  loadingModel={loadingModel}
  stageProgress={stageProgress}
  regions={[/* fed from SSE region tick events; see HANDOFF */]}
  gpu="1/1"
  memory="2.1G"
  onStageClick={runStage}
  onRunAll={runAll}
  onCancel={cancelStage}
  onReset={() => setResetOpen(true)}
  canReset={runningStage == null}
/>
```

(`onStageClick` and `onRunAll` are passed today even though `PipelineRunningPanel`'s current type doesn't accept them — leave them in place to match the existing code.)

- [ ] **Step 4: Mount `ResetPageConfirmDialog`**

Next to the `DeletePageConfirmDialog` added in Task 5, add:

```tsx
<ResetPageConfirmDialog
  open={resetOpen}
  pageNumber={pageSortOrder + 1}
  onClose={() => setResetOpen(false)}
  onConfirm={handleResetPage}
/>
```

- [ ] **Step 5: Type-check**

Run: `cd neko-web && npx tsc -b --noEmit`
Expected: no errors.

- [ ] **Step 6: Manual smoke test**

1. Open a page, run `detect` (and any later stage) until at least one stage is complete.
2. Confirm the "Reset this page…" link is visible in the run panel footer, hanko-italic.
3. Start a run and observe the link goes disabled with the "Cancel the run first" tooltip.
4. Cancel, then click "Reset this page…" → confirm.
5. After confirm: pipeline stamps clear, transcript empties, regions disappear, the canvas reverts to the source image. Re-running `detect` still works (the source image is preserved).

- [ ] **Step 7: Commit**

```bash
git add neko-web/src/components/workspace/PipelineRunningPanel.tsx neko-web/src/views/WorkspaceView.tsx
git commit -m "feat(workspace): reset all artifacts for the current page

A new \"Reset this page…\" link in the run-progress footer calls
api.resetArtifacts (already exposed by the server), clears the
pipeline and editor stores, and invalidates the page query so
completedStages refetches as empty. Disabled mid-run to avoid racing
in-flight stage_completed events."
```

---

## Final verification

- [ ] **Run the full test suite**

```bash
cd neko-web && npx vitest run
```

Expected: all existing tests pass plus the 4 new `deletePageCascade` tests.

- [ ] **Type-check + build**

```bash
cd neko-web && npm run build
```

Expected: clean build, no TS errors.

- [ ] **End-to-end smoke**

1. From the library, create a series, then a chapter, upload 4 pages.
2. Hover a tile → delete one page → grid compacts to "p. 001 / 002 / 003".
3. Open chapter → enter workspace → hover a strip thumb → delete it → strip and breadcrumb stay consistent.
4. Open the deleted page's workspace URL directly → 404 surfaces gracefully (no crash).
5. Run `detect` on the current page, then "Reset this page…" → stamps clear, the run panel goes back to "Stage 1 of 5 · — · queued".
6. Open "Edit chapter" from the chapter view → rename → save → header updates.
7. Open "Edit chapter" → "Delete chapter…" → confirm → navigates to `/`, the series shelf no longer shows that chapter.
