/**
 * One-time migration: push the legacy IndexedDB library to an empty server.
 * Idempotent (server upserts by id) and non-destructive — the IndexedDB rows
 * are left in place as a backup; they simply stop being written.
 */
import { libraryDb } from "./libraryDb";
import { libraryApi } from "../api/libraryClient";
import type { LibraryTree } from "../api/types";

export async function maybeMigrateLibrary(): Promise<boolean> {
  const tree = await libraryApi.getLibrary();
  if (tree.series.length > 0 || tree.chapters.length > 0) return false;

  const db = await libraryDb();
  const series = await db.getAll("series");
  if (series.length === 0) return false;
  const chapters = await db.getAll("chapters");
  const pages = await db.getAll("pages");

  const byChapter = new Map<string, typeof pages>();
  for (const p of pages) {
    const list = byChapter.get(p.chapterId) ?? [];
    list.push(p);
    byChapter.set(p.chapterId, list);
  }

  const payload: LibraryTree = {
    series: series.map((s) => ({
      id: s.id,
      name: s.name,
      author: s.author,
      notes: s.notes,
      sourceLanguage: s.sourceLanguage,
      targetLanguage: s.targetLanguage,
      createdAt: new Date(s.createdAt).toISOString(),
      updatedAt: new Date(s.updatedAt).toISOString(),
    })),
    chapters: chapters.map((c) => ({
      id: c.id,
      seriesId: c.seriesId,
      number: c.number,
      title: c.title,
      pages: (byChapter.get(c.id) ?? [])
        .sort((a, b) => a.sortOrder - b.sortOrder)
        .map((p) => ({ pageId: p.serverPageId, galleryIndex: p.galleryIndex })),
      createdAt: new Date(c.createdAt).toISOString(),
      updatedAt: new Date(c.updatedAt).toISOString(),
    })),
  };

  await libraryApi.importLibrary(payload);
  return true;
}
