import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, act } from "@testing-library/react";
import "fake-indexeddb/auto";
import JSZip from "jszip";

import { useChapterExport } from "../useChapterExport";
import { libraryDb, _resetDbForTesting } from "../../db/libraryDb";

vi.mock("../../api/client", () => ({
  api: {
    getPage: vi.fn(),
    getArtifactBlob: vi.fn(),
    getOriginalImage: vi.fn(),
  },
}));

beforeEach(() => {
  _resetDbForTesting();
  vi.clearAllMocks();
});

async function seedChapter(): Promise<string> {
  const db = await libraryDb();
  await db.put("series", {
    id: "s1", name: "Test", sourceLanguage: "ja", targetLanguage: "en",
    createdAt: new Date(), updatedAt: new Date(),
  });
  await db.put("chapters", {
    id: "c1", seriesId: "s1", number: 1, pageIds: ["p1", "p2"],
    createdAt: new Date(), updatedAt: new Date(),
  });
  await db.put("pages", { id: "p1", chapterId: "c1", serverPageId: "srv1", sortOrder: 0 });
  await db.put("pages", { id: "p2", chapterId: "c1", serverPageId: "srv2", sortOrder: 1 });
  return "c1";
}

describe("useChapterExport", () => {
  it("packs render artifacts into a CBZ with zero-padded names", async () => {
    const { api } = await import("../../api/client");
    (api.getPage as ReturnType<typeof vi.fn>).mockResolvedValue({ completedStages: ["render"] });
    (api.getArtifactBlob as ReturnType<typeof vi.fn>).mockResolvedValue(
      new Blob([new Uint8Array([1, 2, 3])], { type: "image/png" }),
    );

    const chapterId = await seedChapter();
    const { result } = renderHook(() => useChapterExport());

    let blob: Blob | null = null;
    await act(async () => {
      blob = await result.current.start(chapterId, "cbz");
    });
    expect(blob).not.toBeNull();
    const zip = await JSZip.loadAsync(blob!);
    expect(Object.keys(zip.files).sort()).toEqual(["001.png", "002.png"]);
  });

  it("re-encodes pages as JPEG when format=jpeg", async () => {
    const { api } = await import("../../api/client");
    (api.getPage as ReturnType<typeof vi.fn>).mockResolvedValue({ completedStages: ["render"] });
    (api.getArtifactBlob as ReturnType<typeof vi.fn>).mockResolvedValue(
      new Blob([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], { type: "image/png" }),
    );

    const chapterId = await seedChapter();
    const { result } = renderHook(() => useChapterExport());

    let blob: Blob | null = null;
    await act(async () => {
      blob = await result.current.start(chapterId, "jpeg");
    });
    expect(blob).not.toBeNull();
    const zip = await JSZip.loadAsync(blob!);
    expect(Object.keys(zip.files).sort()).toEqual(["001.jpg", "002.jpg"]);
  });

  it("returns a PDF blob when format=pdf", async () => {
    const { api } = await import("../../api/client");
    (api.getPage as ReturnType<typeof vi.fn>).mockResolvedValue({ completedStages: ["render"] });
    (api.getArtifactBlob as ReturnType<typeof vi.fn>).mockResolvedValue(
      new Blob([new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])], { type: "image/png" }),
    );

    const chapterId = await seedChapter();
    const { result } = renderHook(() => useChapterExport());

    let blob: Blob | null = null;
    await act(async () => {
      blob = await result.current.start(chapterId, "pdf");
    });
    expect(blob).not.toBeNull();
    expect(blob!.type).toContain("pdf");
  });

  it("falls back to original image when render artifact is missing", async () => {
    const { api } = await import("../../api/client");
    (api.getPage as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce({ completedStages: ["render"] })
      .mockResolvedValueOnce({ completedStages: [] });
    (api.getArtifactBlob as ReturnType<typeof vi.fn>).mockResolvedValue(
      new Blob([new Uint8Array([1])], { type: "image/png" }),
    );
    (api.getOriginalImage as ReturnType<typeof vi.fn>).mockResolvedValue(
      new Blob([new Uint8Array([9, 9, 9])], { type: "image/png" }),
    );

    const chapterId = await seedChapter();
    const { result } = renderHook(() => useChapterExport());

    await act(async () => {
      await result.current.start(chapterId, "cbz");
    });
    expect(api.getOriginalImage).toHaveBeenCalledWith("srv2");
  });
});
