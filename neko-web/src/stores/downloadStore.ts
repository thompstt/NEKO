import { create } from "zustand";
import { libraryDb, type LibraryPage } from "../db/libraryDb";
import { api } from "../api/client";
import { makeThumbnail } from "../util/thumbnails";

const CONCURRENCY = 4;

type Status = "idle" | "running" | "settled";

interface DownloadState {
  status: Status;
  chapterId: string | null;
  galleryId: number | null;
  total: number;
  done: number;
  failedIndices: number[];
  startDownload: (chapterId: string, galleryId: number, pageCount: number) => Promise<void>;
  retryFailed: () => Promise<void>;
  cancel: () => void;
  reset: () => void;
}

// Cancellation flag lives outside the store so the running loop can read the
// latest value without re-subscribing.
let cancelled = false;

/** Download one gallery image into a page record. Throws on failure. */
async function downloadOne(
  chapterId: string,
  galleryId: number,
  index: number,
): Promise<string> {
  const result = await api.createPageFromGallery(galleryId, index);
  let thumb: Blob | undefined;
  let original: Blob | undefined;
  try {
    original = await api.getOriginalImage(result.pageId);
    if (original) thumb = await makeThumbnail(new File([original], "page.webp", { type: original.type }));
  } catch {
    /* thumbnail / original fetch best-effort */
  }
  const db = await libraryDb();
  const row: LibraryPage = {
    id: crypto.randomUUID(),
    chapterId,
    serverPageId: result.pageId,
    originalBlob: original,
    thumbnailBlob: thumb,
    sortOrder: index, // initial placement; normalized by syncChapterPageIds
    galleryIndex: index, // stable gallery position, survives renumbering
  };
  await db.put("pages", row);
  return result.pageId;
}

/** Run `indices` through downloadOne with bounded concurrency. Returns the failed indices. */
async function runIndices(
  chapterId: string,
  galleryId: number,
  indices: number[],
  onProgress: () => void,
): Promise<number[]> {
  const failed: number[] = [];
  let cursor = 0;
  async function worker() {
    while (cursor < indices.length) {
      if (cancelled) return;
      const index = indices[cursor++];
      try {
        await downloadOne(chapterId, galleryId, index);
      } catch {
        failed.push(index);
      }
      onProgress();
    }
  }
  const workers = Array.from({ length: Math.min(CONCURRENCY, indices.length) }, worker);
  await Promise.all(workers);
  return failed;
}

/** Rewrite chapter.pageIds from current page records, ordered by sortOrder. */
async function syncChapterPageIds(chapterId: string, renumber: boolean): Promise<void> {
  const db = await libraryDb();
  const pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
  // Order by gallery position when known (stable across deletes/renumbering),
  // falling back to sortOrder for hand-uploaded pages. This is what keeps a
  // retried page in its correct slot even if the chapter was compacted while
  // the failure was outstanding.
  pages.sort((a, b) => (a.galleryIndex ?? a.sortOrder) - (b.galleryIndex ?? b.sortOrder));
  if (renumber) {
    for (let i = 0; i < pages.length; i++) {
      if (pages[i].sortOrder !== i) {
        pages[i].sortOrder = i;
        await db.put("pages", pages[i]);
      }
    }
  }
  const ch = await db.get("chapters", chapterId);
  if (ch) {
    ch.pageIds = pages.map((p) => p.serverPageId);
    ch.updatedAt = new Date();
    await db.put("chapters", ch);
  }
}

export const useDownloadStore = create<DownloadState>((set, get) => ({
  status: "idle",
  chapterId: null,
  galleryId: null,
  total: 0,
  done: 0,
  failedIndices: [],

  startDownload: async (chapterId, galleryId, pageCount) => {
    if (get().status === "running") {
      throw new Error("A download is already in progress");
    }
    cancelled = false;
    set({
      status: "running",
      chapterId,
      galleryId,
      total: pageCount,
      done: 0,
      failedIndices: [],
    });

    const indices = Array.from({ length: pageCount }, (_, i) => i);
    const failed = await runIndices(chapterId, galleryId, indices, () =>
      set((s) => ({ done: s.done + 1 })),
    );

    await syncChapterPageIds(chapterId, failed.length === 0);
    set({ status: "settled", failedIndices: failed.sort((a, b) => a - b) });
  },

  retryFailed: async () => {
    if (get().status === "running") {
      throw new Error("A download is already in progress");
    }
    const { chapterId, galleryId, failedIndices } = get();
    if (!chapterId || galleryId == null || failedIndices.length === 0) return;
    cancelled = false;
    set({ status: "running", done: 0, total: failedIndices.length });
    const stillFailed = await runIndices(chapterId, galleryId, failedIndices, () =>
      set((s) => ({ done: s.done + 1 })),
    );
    await syncChapterPageIds(chapterId, stillFailed.length === 0);
    set({ status: "settled", failedIndices: stillFailed.sort((a, b) => a - b) });
  },

  cancel: () => {
    cancelled = true;
  },

  reset: () => {
    cancelled = false;
    set({
      status: "idle",
      chapterId: null,
      galleryId: null,
      total: 0,
      done: 0,
      failedIndices: [],
    });
  },
}));
