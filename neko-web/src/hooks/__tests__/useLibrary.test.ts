import { describe, it, expect } from "vitest";
import {
  seriesSorted, chaptersOf, chaptersBySeries, chapterById, chapterOfPage, pagesOf, EMPTY_TREE,
} from "../useLibrary";
import type { LibraryTree } from "../../api/types";

const tree: LibraryTree = {
  series: [
    { id: "s1", name: "A", sourceLanguage: "ja", targetLanguage: "en",
      createdAt: "2026-01-01T00:00:00Z", updatedAt: "2026-01-01T00:00:00Z" },
    { id: "s2", name: "B", sourceLanguage: "ja", targetLanguage: "en",
      createdAt: "2026-01-01T00:00:00Z", updatedAt: "2026-02-01T00:00:00Z" },
  ],
  chapters: [
    { id: "c2", seriesId: "s1", number: 2, pages: [],
      createdAt: "x", updatedAt: "x" },
    { id: "c1", seriesId: "s1", number: 1,
      pages: [{ pageId: "p1", galleryIndex: 0 }, { pageId: "p2" }],
      createdAt: "x", updatedAt: "x" },
  ],
};

describe("library selectors", () => {
  it("seriesSorted orders by updatedAt desc", () => {
    expect(seriesSorted(tree).map((s) => s.id)).toEqual(["s2", "s1"]);
  });

  it("chaptersOf filters and sorts by number", () => {
    expect(chaptersOf(tree, "s1").map((c) => c.id)).toEqual(["c1", "c2"]);
    expect(chaptersOf(tree, "s2")).toEqual([]);
  });

  it("chapterById finds a chapter", () => {
    expect(chapterById(tree, "c1")?.number).toBe(1);
    expect(chapterById(tree, "nope")).toBeUndefined();
  });

  it("chapterOfPage finds the containing chapter", () => {
    expect(chapterOfPage(tree, "p2")?.id).toBe("c1");
    expect(chapterOfPage(tree, "nope")).toBeUndefined();
  });

  it("pagesOf derives sortOrder from list position", () => {
    const pages = pagesOf(chapterById(tree, "c1")!);
    expect(pages).toEqual([
      { pageId: "p1", sortOrder: 0, galleryIndex: 0 },
      { pageId: "p2", sortOrder: 1, galleryIndex: undefined },
    ]);
  });

  it("EMPTY_TREE is empty", () => {
    expect(EMPTY_TREE).toEqual({ series: [], chapters: [] });
  });
});

describe("chaptersBySeries", () => {
  it("groups chapters by seriesId and sorts each list by number", () => {
    const result = chaptersBySeries(tree);
    expect(Object.keys(result)).toEqual(["s1"]);
    expect(result["s1"].map((c) => c.id)).toEqual(["c1", "c2"]);
  });

  it("series with no chapters are absent from the record", () => {
    const result = chaptersBySeries(tree);
    expect("s2" in result).toBe(false);
  });

  it("returns empty record for EMPTY_TREE", () => {
    expect(chaptersBySeries(EMPTY_TREE)).toEqual({});
  });
});
