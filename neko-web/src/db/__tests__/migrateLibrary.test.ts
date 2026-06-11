import { describe, it, expect, vi, beforeEach } from "vitest";
import "fake-indexeddb/auto";
import { libraryDb, _resetDbForTesting } from "../libraryDb";
import { maybeMigrateLibrary } from "../migrateLibrary";
import { libraryApi } from "../../api/libraryClient";

vi.mock("../../api/libraryClient", () => ({
  libraryApi: {
    getLibrary: vi.fn(),
    importLibrary: vi.fn().mockResolvedValue({ series: [], chapters: [] }),
  },
}));

beforeEach(async () => {
  vi.clearAllMocks();
  // Clear all stores (rather than deleting the DB, which blocks on open connections).
  _resetDbForTesting();
  const db = await libraryDb();
  const tx = db.transaction(["series", "chapters", "pages"], "readwrite");
  await tx.objectStore("series").clear();
  await tx.objectStore("chapters").clear();
  await tx.objectStore("pages").clear();
  await tx.done;
  _resetDbForTesting();
});

describe("maybeMigrateLibrary", () => {
  it("does nothing when the server already has a library", async () => {
    vi.mocked(libraryApi.getLibrary).mockResolvedValue({
      series: [{ id: "s", name: "x", sourceLanguage: "ja", targetLanguage: "en", createdAt: "", updatedAt: "" }],
      chapters: [],
    });
    expect(await maybeMigrateLibrary()).toBe(false);
    expect(libraryApi.importLibrary).not.toHaveBeenCalled();
  });

  it("does nothing when IndexedDB is empty", async () => {
    vi.mocked(libraryApi.getLibrary).mockResolvedValue({ series: [], chapters: [] });
    expect(await maybeMigrateLibrary()).toBe(false);
    expect(libraryApi.importLibrary).not.toHaveBeenCalled();
  });

  it("pushes the IndexedDB tree, pages ordered by sortOrder", async () => {
    vi.mocked(libraryApi.getLibrary).mockResolvedValue({ series: [], chapters: [] });
    const db = await libraryDb();
    await db.put("series", {
      id: "s1", name: "Yotsuba", author: "Azuma", sourceLanguage: "ja", targetLanguage: "en",
      createdAt: new Date("2026-01-01"), updatedAt: new Date("2026-01-02"),
    });
    await db.put("chapters", {
      id: "c1", seriesId: "s1", number: 1, title: "Intro", pageIds: [],
      createdAt: new Date("2026-01-01"), updatedAt: new Date("2026-01-02"),
    });
    await db.put("pages", { id: "r2", chapterId: "c1", serverPageId: "p2", sortOrder: 1 });
    await db.put("pages", { id: "r1", chapterId: "c1", serverPageId: "p1", sortOrder: 0, galleryIndex: 0 });

    expect(await maybeMigrateLibrary()).toBe(true);
    const payload = vi.mocked(libraryApi.importLibrary).mock.calls[0][0];
    expect(payload.series[0]).toMatchObject({ id: "s1", name: "Yotsuba", author: "Azuma" });
    expect(payload.chapters[0].pages).toEqual([
      { pageId: "p1", galleryIndex: 0 },
      { pageId: "p2", galleryIndex: undefined },
    ]);
  });
});
