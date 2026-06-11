/**
 * useLibrary — react-query layer over the server-side library.
 *
 * One ["library"] query holds the whole tree (it's small). Mutations live in
 * libraryApi; callers invalidate via invalidateLibrary() from ../queryClient.
 * Selectors below are pure functions over the tree.
 */
import { useQuery } from "@tanstack/react-query";
import { libraryApi } from "../api/libraryClient";
import { LIBRARY_KEY } from "../queryClient";
import type { ChapterRecord, LibraryTree, SeriesRecord } from "../api/types";

export const EMPTY_TREE: LibraryTree = { series: [], chapters: [] };

export function useLibrary() {
  return useQuery({ queryKey: LIBRARY_KEY, queryFn: libraryApi.getLibrary });
}

/** Series newest-first (same ordering the IndexedDB library used). */
export function seriesSorted(tree: LibraryTree): SeriesRecord[] {
  return [...tree.series].sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
}

/** Chapters of one series, by chapter number. */
export function chaptersOf(tree: LibraryTree, seriesId: string): ChapterRecord[] {
  return tree.chapters
    .filter((c) => c.seriesId === seriesId)
    .sort((a, b) => a.number - b.number);
}

/** Chapters grouped by series id, each list sorted by chapter number. */
export function chaptersBySeries(tree: LibraryTree): Record<string, ChapterRecord[]> {
  const out: Record<string, ChapterRecord[]> = {};
  for (const c of tree.chapters) (out[c.seriesId] ??= []).push(c);
  for (const list of Object.values(out)) list.sort((a, b) => a.number - b.number);
  return out;
}

export function chapterById(tree: LibraryTree, chapterId: string): ChapterRecord | undefined {
  return tree.chapters.find((c) => c.id === chapterId);
}

export function chapterOfPage(tree: LibraryTree, pageId: string): ChapterRecord | undefined {
  return tree.chapters.find((c) => c.pages.some((p) => p.pageId === pageId));
}

export interface PageRef {
  pageId: string;
  /** 0-based position in the chapter (list order IS page order). */
  sortOrder: number;
  galleryIndex?: number | null;
}

export function pagesOf(chapter: ChapterRecord): PageRef[] {
  return chapter.pages.map((e, i) => ({
    pageId: e.pageId,
    sortOrder: i,
    galleryIndex: e.galleryIndex,
  }));
}
