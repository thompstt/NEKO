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

    await deletePageCascade(pages[1]);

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
    expect(chapter?.pageIds).toEqual(["srv-a", "srv-b", "srv-c"]);
    expect(await db.get("pages", "row-b")).toBeUndefined();
  });
});
