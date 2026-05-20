import "fake-indexeddb/auto";
import { describe, it, expect, beforeEach } from "vitest";
import { libraryDb, _resetDbForTesting, type Series, type Chapter, type LibraryPage } from "../libraryDb";

beforeEach(async () => {
  _resetDbForTesting();
  const db = await libraryDb();
  const tx = db.transaction(["series", "chapters", "pages"], "readwrite");
  await tx.objectStore("series").clear();
  await tx.objectStore("chapters").clear();
  await tx.objectStore("pages").clear();
  await tx.done;
});

describe("series CRUD", () => {
  it("creates and retrieves a series", async () => {
    const db = await libraryDb();
    const series: Series = {
      id: crypto.randomUUID(),
      name: "Test Manga",
      sourceLanguage: "ja",
      targetLanguage: "en",
      createdAt: new Date(),
      updatedAt: new Date(),
    };
    await db.put("series", series);
    const fetched = await db.get("series", series.id);
    expect(fetched?.name).toBe("Test Manga");
  });

  it("lists all series", async () => {
    const db = await libraryDb();
    const s1: Series = {
      id: crypto.randomUUID(),
      name: "A",
      sourceLanguage: "ja",
      targetLanguage: "en",
      createdAt: new Date(),
      updatedAt: new Date(),
    };
    const s2: Series = { ...s1, id: crypto.randomUUID(), name: "B" };
    await db.put("series", s1);
    await db.put("series", s2);
    const all = await db.getAll("series");
    expect(all).toHaveLength(2);
  });

  it("deletes a series", async () => {
    const db = await libraryDb();
    const id = crypto.randomUUID();
    await db.put("series", {
      id,
      name: "X",
      sourceLanguage: "ja",
      targetLanguage: "en",
      createdAt: new Date(),
      updatedAt: new Date(),
    });
    await db.delete("series", id);
    expect(await db.get("series", id)).toBeUndefined();
  });
});

describe("chapters", () => {
  it("retrieves chapters by series ID", async () => {
    const db = await libraryDb();
    const seriesId = crypto.randomUUID();
    const ch: Chapter = {
      id: crypto.randomUUID(),
      seriesId,
      number: 1,
      pageIds: [],
      createdAt: new Date(),
      updatedAt: new Date(),
    };
    await db.put("chapters", ch);
    const results = await db.getAllFromIndex("chapters", "by-series", seriesId);
    expect(results).toHaveLength(1);
    expect(results[0].number).toBe(1);
  });
});

describe("pages", () => {
  it("retrieves pages by chapter ID", async () => {
    const db = await libraryDb();
    const chapterId = crypto.randomUUID();
    await db.put("pages", {
      id: crypto.randomUUID(),
      chapterId,
      serverPageId: "srv-1",
      sortOrder: 0,
    });
    const results = await db.getAllFromIndex("pages", "by-chapter", chapterId);
    expect(results).toHaveLength(1);
    expect(results[0].serverPageId).toBe("srv-1");
  });

  it("queries pages by serverPageId via the by-pageId index", async () => {
    const db = await libraryDb();
    const page: LibraryPage = {
      id: "client-uuid-1",
      chapterId: "chap-1",
      serverPageId: "srv-99",
      sortOrder: 0,
    };
    await db.put("pages", page);

    const matches = await db.getAllFromIndex("pages", "by-pageId", "srv-99");
    expect(matches.length).toBe(1);
    expect(matches[0].id).toBe("client-uuid-1");
  });
});
