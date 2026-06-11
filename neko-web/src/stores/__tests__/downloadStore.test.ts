import { describe, it, expect, vi, beforeEach } from "vitest";
import "fake-indexeddb/auto";
import { libraryDb, _resetDbForTesting } from "../../db/libraryDb";

// Mock the api client and thumbnails so the loop runs deterministically.
const createPageFromGallery = vi.fn();
const getOriginalImage = vi.fn(async () => new Blob(["img"], { type: "image/webp" }));
const deletePage = vi.fn(async (..._a: unknown[]) => undefined);
vi.mock("../../api/client", () => ({
  api: {
    createPageFromGallery: (...a: unknown[]) => createPageFromGallery(...a),
    getOriginalImage: (...a: unknown[]) => (getOriginalImage as (...args: unknown[]) => unknown)(...a),
    deletePage: (...a: unknown[]) => deletePage(...a),
  },
}));
vi.mock("../../util/thumbnails", () => ({
  makeThumbnail: vi.fn(async () => new Blob(["t"], { type: "image/jpeg" })),
}));

import { useDownloadStore } from "../downloadStore";
import { deletePageCascade } from "../../util/deletePageCascade";

async function seedChapter(): Promise<string> {
  const db = await libraryDb();
  const id = "ch1";
  await db.put("chapters", {
    id, seriesId: "s1", number: 1, pageIds: [],
    createdAt: new Date(), updatedAt: new Date(),
  });
  return id;
}

describe("downloadStore", () => {
  beforeEach(async () => {
    _resetDbForTesting();
    indexedDB = new IDBFactory();
    createPageFromGallery.mockReset();
    getOriginalImage.mockClear();
    useDownloadStore.getState().reset();
  });

  it("downloads all pages and preserves gallery order despite out-of-order completion", async () => {
    const chapterId = await seedChapter();
    // index 0 resolves slowly, index 1 fast — completion order is 1 then 0.
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => {
      if (index === 0) await new Promise((r) => setTimeout(r, 20));
      return { pageId: `srv-${index}`, createdAt: "t" };
    });

    await useDownloadStore.getState().startDownload(chapterId, 999, 2);

    const db = await libraryDb();
    const pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
    pages.sort((a, b) => a.sortOrder - b.sortOrder);
    expect(pages.map((p) => p.serverPageId)).toEqual(["srv-0", "srv-1"]);
    expect(pages.map((p) => p.sortOrder)).toEqual([0, 1]);

    const ch = await db.get("chapters", chapterId);
    expect(ch!.pageIds).toEqual(["srv-0", "srv-1"]);
    expect(useDownloadStore.getState().status).toBe("settled");
  });

  it("records failed indices and keeps successful pages", async () => {
    const chapterId = await seedChapter();
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => {
      if (index === 1) throw new Error("boom");
      return { pageId: `srv-${index}`, createdAt: "t" };
    });

    await useDownloadStore.getState().startDownload(chapterId, 999, 3);

    const db = await libraryDb();
    const pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
    expect(pages.map((p) => p.serverPageId).sort()).toEqual(["srv-0", "srv-2"]);
    expect(useDownloadStore.getState().failedIndices).toEqual([1]);
  });

  it("retryFailed re-runs only failed indices then renumbers contiguously", async () => {
    const chapterId = await seedChapter();
    let failFirstTime = true;
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => {
      if (index === 1 && failFirstTime) { throw new Error("boom"); }
      return { pageId: `srv-${index}`, createdAt: "t" };
    });

    await useDownloadStore.getState().startDownload(chapterId, 999, 3);
    expect(useDownloadStore.getState().failedIndices).toEqual([1]);

    failFirstTime = false;
    await useDownloadStore.getState().retryFailed();

    const db = await libraryDb();
    const pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
    pages.sort((a, b) => a.sortOrder - b.sortOrder);
    expect(pages.map((p) => p.serverPageId)).toEqual(["srv-0", "srv-1", "srv-2"]);
    expect(pages.map((p) => p.sortOrder)).toEqual([0, 1, 2]);
    expect(useDownloadStore.getState().failedIndices).toEqual([]);
  });

  it("retried page slots into gallery order even after the chapter was renumbered", async () => {
    const chapterId = await seedChapter();
    let failFirst = true;
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => {
      if (index === 3 && failFirst) throw new Error("boom");
      return { pageId: `srv-${index}`, createdAt: "t" };
    });

    // 5-page download; gallery index 3 fails.
    await useDownloadStore.getState().startDownload(chapterId, 999, 5);
    expect(useDownloadStore.getState().failedIndices).toEqual([3]);

    // User deletes the first page (gallery index 0) before retrying — this
    // compacts every remaining page's sortOrder to 0..n-1.
    const db = await libraryDb();
    let pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
    await deletePageCascade(pages.find((p) => p.serverPageId === "srv-0")!);

    // Retry the failed gallery index.
    failFirst = false;
    await useDownloadStore.getState().retryFailed();

    pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
    pages.sort((a, b) => a.sortOrder - b.sortOrder);
    // srv-3 must land between srv-2 and srv-4, not at the end.
    expect(pages.map((p) => p.serverPageId)).toEqual(["srv-1", "srv-2", "srv-3", "srv-4"]);
    expect(pages.map((p) => p.sortOrder)).toEqual([0, 1, 2, 3]);
  });

  it("rejects a second startDownload while one is running", async () => {
    const chapterId = await seedChapter();
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => {
      await new Promise((r) => setTimeout(r, 10));
      return { pageId: `srv-${index}`, createdAt: "t" };
    });
    const first = useDownloadStore.getState().startDownload(chapterId, 999, 2);
    await expect(useDownloadStore.getState().startDownload(chapterId, 999, 2)).rejects.toThrow(
      /already in progress/i,
    );
    await first;
  });

  it("cancel stops further downloads and keeps completed pages", async () => {
    const chapterId = await seedChapter();
    let calls = 0;
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => {
      calls++;
      // Cancel after the first page begins, before the rest run.
      if (calls === 1) useDownloadStore.getState().cancel();
      return { pageId: `srv-${index}`, createdAt: "t" };
    });
    await useDownloadStore.getState().startDownload(chapterId, 999, 8);
    const db = await libraryDb();
    const pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
    // Far fewer than 8 pages should have been written (cancellation took effect).
    expect(pages.length).toBeLessThan(8);
    expect(useDownloadStore.getState().status).toBe("settled");
  });
});
