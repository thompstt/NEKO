import { describe, it, expect, vi, beforeEach } from "vitest";
import "fake-indexeddb/auto";
import { libraryDb, _resetDbForTesting } from "../../db/libraryDb";

// Mock the api client and thumbnails so the loop runs deterministically.
const createPageFromGallery = vi.fn();
const getOriginalImage = vi.fn(async () => new Blob(["img"], { type: "image/webp" }));
vi.mock("../../api/client", () => ({
  api: {
    createPageFromGallery: (...a: unknown[]) => createPageFromGallery(...a),
    getOriginalImage: (...a: unknown[]) => (getOriginalImage as (...args: unknown[]) => unknown)(...a),
  },
}));
vi.mock("../../util/thumbnails", () => ({
  makeThumbnail: vi.fn(async () => new Blob(["t"], { type: "image/jpeg" })),
}));

import { useDownloadStore } from "../downloadStore";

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
});
