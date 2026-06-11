/**
 * libraryClient — typed calls for the server-side library (/api/library).
 * The shared helpers handle auth, base URL, and case conversion.
 */
import { apiFetch, apiJson, apiFetchRaw } from "./client";
import type { ChapterPageEntry, ChapterRecord, LibraryTree, SeriesRecord } from "./types";

export interface SeriesUpsert {
  name: string;
  author?: string;
  notes?: string;
  sourceLanguage?: string;
  targetLanguage?: string;
}

export const libraryApi = {
  getLibrary: () => apiFetch<LibraryTree>("/library", { method: "GET" }),

  createSeries: (body: SeriesUpsert) =>
    apiJson<SeriesRecord>("/library/series", "POST", body),
  updateSeries: (seriesId: string, body: SeriesUpsert) =>
    apiJson<SeriesRecord>(`/library/series/${seriesId}`, "PATCH", body),
  deleteSeries: async (seriesId: string): Promise<void> => {
    await apiFetchRaw(`/library/series/${seriesId}`, { method: "DELETE" });
  },

  createChapter: (body: { seriesId: string; number: number; title?: string }) =>
    apiJson<ChapterRecord>("/library/chapters", "POST", body),
  updateChapter: (chapterId: string, body: { number: number; title?: string }) =>
    apiJson<ChapterRecord>(`/library/chapters/${chapterId}`, "PATCH", body),
  deleteChapter: async (chapterId: string): Promise<void> => {
    await apiFetchRaw(`/library/chapters/${chapterId}`, { method: "DELETE" });
  },

  addChapterPage: (chapterId: string, body: { pageId: string; galleryIndex?: number; index?: number }) =>
    apiJson<ChapterRecord>(`/library/chapters/${chapterId}/pages`, "POST", body),
  setChapterPages: (chapterId: string, pages: ChapterPageEntry[]) =>
    apiJson<ChapterRecord>(`/library/chapters/${chapterId}/pages`, "PUT", { pages }),
  /** Removes membership AND deletes the page session server-side. */
  removeChapterPage: (chapterId: string, pageId: string) =>
    apiJson<ChapterRecord>(`/library/chapters/${chapterId}/pages/${pageId}`, "DELETE"),

  importLibrary: (tree: LibraryTree) =>
    apiJson<LibraryTree>("/library/import", "POST", tree),
};
