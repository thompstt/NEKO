import { create } from "zustand";
import { api } from "../api/client";
import { libraryApi } from "../api/libraryClient";
import { invalidateLibrary } from "../queryClient";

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

/** Download one gallery image and register it in the chapter. Throws on failure.
 *  The server inserts by galleryIndex, so a retried page lands back in its slot. */
async function downloadOne(
  chapterId: string,
  galleryId: number,
  index: number,
): Promise<string> {
  const result = await api.createPageFromGallery(galleryId, index);
  try {
    await libraryApi.addChapterPage(chapterId, { pageId: result.pageId, galleryIndex: index });
  } catch (e) {
    // membership failed — drop the orphan session so retry doesn't leak/dup it
    await api.deletePage(result.pageId).catch(() => {});
    throw e;
  }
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

    invalidateLibrary();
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
    invalidateLibrary();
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
