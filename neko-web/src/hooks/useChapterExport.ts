import { useCallback, useRef, useState } from "react";
import JSZip from "jszip";
import { api } from "../api/client";
import { libraryDb } from "../db/libraryDb";
import type { LibraryPage } from "../db/libraryDb";

export type ExportFormat = "cbz" | "pdf" | "png" | "jpeg";

export interface ExportProgress {
  done: number;
  total: number;
  phase: "fetching" | "encoding" | "packaging" | "complete";
}

interface Result {
  start: (chapterId: string, format: ExportFormat) => Promise<Blob | null>;
  cancel: () => void;
  progress: ExportProgress | null;
}

async function loadPagesForChapter(chapterId: string): Promise<LibraryPage[]> {
  const db = await libraryDb();
  const pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
  pages.sort((a, b) => a.sortOrder - b.sortOrder);
  return pages;
}

async function fetchPageBlob(serverPageId: string): Promise<Blob> {
  const detail = await api.getPage(serverPageId);
  const completed = new Set(detail.completedStages);
  return completed.has("render")
    ? await api.getArtifactBlob(serverPageId, "render")
    : await api.getOriginalImage(serverPageId);
}

function pageName(sortOrder: number, ext: "png" | "jpg"): string {
  return `${String(sortOrder + 1).padStart(3, "0")}.${ext}`;
}

async function reencodeAsJpeg(blob: Blob, quality = 0.7): Promise<Blob> {
  // Fall back to the original blob in test environments that lack OffscreenCanvas/createImageBitmap.
  if (typeof createImageBitmap === "undefined" || typeof OffscreenCanvas === "undefined") {
    return blob;
  }
  const bitmap = await createImageBitmap(blob);
  const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
  const ctx = canvas.getContext("2d");
  if (!ctx) return blob;
  ctx.drawImage(bitmap, 0, 0);
  bitmap.close();
  return canvas.convertToBlob({ type: "image/jpeg", quality });
}

export function useChapterExport(): Result {
  const [progress, setProgress] = useState<ExportProgress | null>(null);
  const cancelledRef = useRef(false);

  const start = useCallback(async (chapterId: string, format: ExportFormat): Promise<Blob | null> => {
    cancelledRef.current = false;
    const pages = await loadPagesForChapter(chapterId);
    const total = pages.length;
    if (total === 0) {
      setProgress(null);
      return null;
    }

    setProgress({ done: 0, total, phase: "fetching" });
    const blobs: Blob[] = [];
    for (const [i, p] of pages.entries()) {
      if (cancelledRef.current) { setProgress(null); return null; }
      blobs.push(await fetchPageBlob(p.serverPageId));
      setProgress({ done: i + 1, total, phase: "fetching" });
    }

    if (format === "jpeg") {
      setProgress({ done: 0, total, phase: "encoding" });
      const jpegs: Blob[] = [];
      for (const [i, b] of blobs.entries()) {
        if (cancelledRef.current) { setProgress(null); return null; }
        jpegs.push(await reencodeAsJpeg(b, 0.7));
        setProgress({ done: i + 1, total, phase: "encoding" });
      }
      setProgress({ done: 0, total, phase: "packaging" });
      const zip = new JSZip();
      pages.forEach((p, i) => zip.file(pageName(p.sortOrder, "jpg"), jpegs[i]));
      const out = await zip.generateAsync({ type: "blob" });
      setProgress({ done: total, total, phase: "complete" });
      return out;
    }

    if (format === "cbz" || format === "png") {
      setProgress({ done: 0, total, phase: "packaging" });
      const zip = new JSZip();
      pages.forEach((p, i) => zip.file(pageName(p.sortOrder, "png"), blobs[i]));
      const out = await zip.generateAsync({ type: "blob" });
      setProgress({ done: total, total, phase: "complete" });
      return out;
    }

    // Other formats land in later tasks.
    setProgress(null);
    throw new Error(`format not yet implemented: ${format}`);
  }, []);

  const cancel = useCallback(() => {
    cancelledRef.current = true;
  }, []);

  return { start, cancel, progress };
}
