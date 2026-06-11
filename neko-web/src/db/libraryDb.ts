import { openDB, type IDBPDatabase, type DBSchema } from "idb";

export interface Series {
  id: string;
  name: string;
  author?: string;
  notes?: string;
  sourceLanguage: string;
  targetLanguage: string;
  createdAt: Date;
  updatedAt: Date;
}

export interface Chapter {
  id: string;
  seriesId: string;
  number: number;
  title?: string;
  sourceLanguage?: string;
  targetLanguage?: string;
  createdAt: Date;
  updatedAt: Date;
  pageIds: string[];
}

export interface LibraryPage {
  id: string;
  chapterId: string;
  serverPageId: string;
  originalBlob?: Blob;
  thumbnailBlob?: Blob;
  sortOrder: number;
  /**
   * For pages downloaded from a gallery, the original 0-based gallery position.
   * Stable across renumbering (deletes, clean settles), so a page retried after
   * the chapter was compacted still slots back into the correct place. Undefined
   * for hand-uploaded pages.
   */
  galleryIndex?: number;
}

export type Page = LibraryPage;

export interface GlossaryRow {
  id: string;
  term: string;
  gloss: string;
  note?: string;
  sourceLang: string;
  targetLang: string;
}

interface NekoLibraryDB extends DBSchema {
  series: {
    key: string;
    value: Series;
    indexes: { "by-updated": Date };
  };
  chapters: {
    key: string;
    value: Chapter;
    indexes: { "by-series": string };
  };
  pages: {
    key: string;
    value: LibraryPage;
    indexes: {
      "by-chapter": string;
      "by-pageId": string;
    };
  };
  glossary: {
    key: string;
    value: GlossaryRow;
  };
  pageFlags: {
    key: string;
    value: { pageId: string; markedDone: boolean };
  };
}

let dbPromise: Promise<IDBPDatabase<NekoLibraryDB>> | null = null;

export function _resetDbForTesting(): void {
  dbPromise = null;
}

export function libraryDb(): Promise<IDBPDatabase<NekoLibraryDB>> {
  if (!dbPromise) {
    dbPromise = openDB<NekoLibraryDB>("neko-library", 3, {
      upgrade(db, oldVersion, _newVersion, tx) {
        if (oldVersion < 1) {
          const seriesStore = db.createObjectStore("series", { keyPath: "id" });
          seriesStore.createIndex("by-updated", "updatedAt");

          const chaptersStore = db.createObjectStore("chapters", { keyPath: "id" });
          chaptersStore.createIndex("by-series", "seriesId");

          const pagesStore = db.createObjectStore("pages", { keyPath: "id" });
          pagesStore.createIndex("by-chapter", "chapterId");
        }
        if (oldVersion < 2) {
          db.createObjectStore("glossary", { keyPath: "id" });
          db.createObjectStore("pageFlags", { keyPath: "pageId" });
        }
        if (oldVersion < 3) {
          const pages = tx.objectStore("pages");
          if (!pages.indexNames.contains("by-pageId")) {
            pages.createIndex("by-pageId", "serverPageId");
          }
        }
      },
    });
  }
  return dbPromise;
}

export async function exportLibrary(): Promise<string> {
  const db = await libraryDb();
  const series = await db.getAll("series");
  const chapters = await db.getAll("chapters");
  const pages = (await db.getAll("pages")).map(
    ({ thumbnailBlob: _, originalBlob: _2, ...p }) => p,
  );
  return JSON.stringify({ series, chapters, pages }, null, 2);
}

export async function importLibrary(json: string): Promise<void> {
  const data = JSON.parse(json);
  const db = await libraryDb();
  const tx = db.transaction(["series", "chapters", "pages"], "readwrite");
  for (const s of data.series) await tx.objectStore("series").put(s);
  for (const c of data.chapters) await tx.objectStore("chapters").put(c);
  for (const p of data.pages) await tx.objectStore("pages").put(p);
  await tx.done;
}
