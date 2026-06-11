import { describe, it, expect, vi, beforeEach } from "vitest";

vi.mock("../../api/client", () => ({
  api: { createPageFromGallery: vi.fn(), deletePage: vi.fn().mockResolvedValue(undefined) },
}));
vi.mock("../../api/libraryClient", () => ({
  libraryApi: { addChapterPage: vi.fn().mockResolvedValue({}) },
}));
vi.mock("../../queryClient", () => ({
  invalidateLibrary: vi.fn(),
}));

import { api } from "../../api/client";
import { libraryApi } from "../../api/libraryClient";
import { invalidateLibrary } from "../../queryClient";
import { useDownloadStore } from "../downloadStore";

const createPageFromGallery = api.createPageFromGallery as ReturnType<typeof vi.fn>;
const deletePage = api.deletePage as ReturnType<typeof vi.fn>;
const addChapterPage = libraryApi.addChapterPage as ReturnType<typeof vi.fn>;
const mockInvalidateLibrary = invalidateLibrary as ReturnType<typeof vi.fn>;

describe("downloadStore", () => {
  beforeEach(() => {
    createPageFromGallery.mockReset();
    deletePage.mockReset();
    deletePage.mockResolvedValue(undefined);
    addChapterPage.mockReset();
    addChapterPage.mockResolvedValue({});
    mockInvalidateLibrary.mockReset();
    useDownloadStore.getState().reset();
  });

  it("downloads all pages and registers each with its galleryIndex", async () => {
    // index 0 resolves slowly, index 1 fast — completion order is 1 then 0.
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => {
      if (index === 0) await new Promise((r) => setTimeout(r, 20));
      return { pageId: `srv-${index}`, createdAt: "t" };
    });

    await useDownloadStore.getState().startDownload("ch1", 999, 2);

    expect(addChapterPage).toHaveBeenCalledTimes(2);
    expect(addChapterPage).toHaveBeenCalledWith("ch1", { pageId: "srv-0", galleryIndex: 0 });
    expect(addChapterPage).toHaveBeenCalledWith("ch1", { pageId: "srv-1", galleryIndex: 1 });
    expect(useDownloadStore.getState().status).toBe("settled");
    expect(useDownloadStore.getState().failedIndices).toEqual([]);
  });

  it("records failed indices and only registers successful pages", async () => {
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => {
      if (index === 1) throw new Error("boom");
      return { pageId: `srv-${index}`, createdAt: "t" };
    });

    await useDownloadStore.getState().startDownload("ch1", 999, 3);

    // Only pages 0 and 2 should have been registered.
    expect(addChapterPage).toHaveBeenCalledTimes(2);
    expect(addChapterPage).toHaveBeenCalledWith("ch1", { pageId: "srv-0", galleryIndex: 0 });
    expect(addChapterPage).toHaveBeenCalledWith("ch1", { pageId: "srv-2", galleryIndex: 2 });
    expect(useDownloadStore.getState().failedIndices).toEqual([1]);
    expect(useDownloadStore.getState().status).toBe("settled");
  });

  it("retryFailed re-runs only failed indices and registers them with the correct galleryIndex", async () => {
    let failFirstTime = true;
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => {
      if (index === 1 && failFirstTime) throw new Error("boom");
      return { pageId: `srv-${index}`, createdAt: "t" };
    });

    await useDownloadStore.getState().startDownload("ch1", 999, 3);
    expect(useDownloadStore.getState().failedIndices).toEqual([1]);

    addChapterPage.mockClear();
    mockInvalidateLibrary.mockClear();

    failFirstTime = false;
    await useDownloadStore.getState().retryFailed();

    // Only the formerly-failed index 1 should be retried.
    expect(addChapterPage).toHaveBeenCalledTimes(1);
    expect(addChapterPage).toHaveBeenCalledWith("ch1", { pageId: "srv-1", galleryIndex: 1 });
    expect(useDownloadStore.getState().failedIndices).toEqual([]);
    expect(useDownloadStore.getState().status).toBe("settled");
    // invalidateLibrary should be called after the retry batch settles.
    expect(mockInvalidateLibrary).toHaveBeenCalledTimes(1);
  });

  it("invalidateLibrary is called after each batch settles", async () => {
    createPageFromGallery.mockResolvedValue({ pageId: "srv-0", createdAt: "t" });

    await useDownloadStore.getState().startDownload("ch1", 999, 1);

    expect(mockInvalidateLibrary).toHaveBeenCalledTimes(1);
  });

  it("rejects a second startDownload while one is running", async () => {
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => {
      await new Promise((r) => setTimeout(r, 10));
      return { pageId: `srv-${index}`, createdAt: "t" };
    });
    const first = useDownloadStore.getState().startDownload("ch1", 999, 2);
    await expect(useDownloadStore.getState().startDownload("ch1", 999, 2)).rejects.toThrow(
      /already in progress/i,
    );
    await first;
  });

  it("cancel stops further downloads and keeps already-registered pages", async () => {
    let calls = 0;
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => {
      calls++;
      // Cancel after the first page begins, before the rest run.
      if (calls === 1) useDownloadStore.getState().cancel();
      return { pageId: `srv-${index}`, createdAt: "t" };
    });
    await useDownloadStore.getState().startDownload("ch1", 999, 8);
    // Far fewer than 8 pages should have been registered (cancellation took effect).
    expect(addChapterPage.mock.calls.length).toBeLessThan(8);
    expect(useDownloadStore.getState().status).toBe("settled");
  });

  it("deletes the orphaned page session when addChapterPage fails", async () => {
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => ({
      pageId: `srv-${index}`,
      createdAt: "t",
    }));
    // Only index 1 fails chapter registration.
    addChapterPage.mockImplementation(
      async (_chapterId: string, { galleryIndex }: { pageId: string; galleryIndex: number }) => {
        if (galleryIndex === 1) throw new Error("registration failed");
      },
    );

    await useDownloadStore.getState().startDownload("ch1", 999, 3);

    expect(useDownloadStore.getState().failedIndices).toEqual([1]);
    expect(deletePage).toHaveBeenCalledTimes(1);
    expect(deletePage).toHaveBeenCalledWith("srv-1");
  });
});
