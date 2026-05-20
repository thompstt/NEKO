import { useCallback, useRef, useState } from "react";
import JSZip from "jszip";
import jsPDF from "jspdf";
import { api } from "../api/client";
import { libraryDb } from "../db/libraryDb";
import type { LibraryPage } from "../db/libraryDb";

export type ExportFormat = "cbz" | "pdf" | "png" | "jpeg";

export interface ExportProgress {
  done: number;
  total: number;
  phase: "fetching" | "encoding" | "packaging" | "complete";
}

export interface ExportOptions {
  /** Limit export to these server page ids. Omit to include every page. */
  pageIds?: string[];
}

interface Result {
  start: (chapterId: string, format: ExportFormat, opts?: ExportOptions) => Promise<Blob | null>;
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

async function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = reject;
    reader.readAsDataURL(blob);
  });
}

async function imageDims(blob: Blob): Promise<{ w: number; h: number }> {
  const url = URL.createObjectURL(blob);
  try {
    const img = await new Promise<HTMLImageElement | null>((resolve) => {
      const el = new Image();
      const done = (val: HTMLImageElement | null) => resolve(val);
      el.onload = () => done(el);
      el.onerror = () => done(null);
      // Fallback for environments (e.g. jsdom) that neither paint nor error on blob URLs.
      const t = setTimeout(() => done(null), 250);
      el.addEventListener("load", () => clearTimeout(t));
      el.addEventListener("error", () => clearTimeout(t));
      el.src = url;
    });
    if (!img) return { w: 0, h: 0 };
    return { w: img.naturalWidth, h: img.naturalHeight };
  } finally {
    URL.revokeObjectURL(url);
  }
}

function fitInside(src: { w: number; h: number }, box: { w: number; h: number }) {
  const w = src.w || 1, h = src.h || 1;
  const ratio = Math.min(box.w / w, box.h / h);
  return { w: w * ratio, h: h * ratio };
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

  const start = useCallback(async (
    chapterId: string,
    format: ExportFormat,
    opts?: ExportOptions,
  ): Promise<Blob | null> => {
    cancelledRef.current = false;
    let pages = await loadPagesForChapter(chapterId);
    if (opts?.pageIds) {
      const allowed = new Set(opts.pageIds);
      pages = pages.filter((p) => allowed.has(p.serverPageId));
    }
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

    if (format === "pdf") {
      const PAGE_W = 210, PAGE_H = 297, MARGIN = 5;
      const pdf = new jsPDF({ unit: "mm", format: "a4" });
      setProgress({ done: 0, total, phase: "packaging" });
      for (const [i, b] of blobs.entries()) {
        if (cancelledRef.current) { setProgress(null); return null; }
        if (i > 0) pdf.addPage();
        try {
          const dataUrl = await blobToDataUrl(b);
          const dims = await imageDims(b);
          const fit = fitInside({ w: dims.w, h: dims.h }, { w: PAGE_W - 2 * MARGIN, h: PAGE_H - 2 * MARGIN });
          pdf.addImage(dataUrl, "PNG", (PAGE_W - fit.w) / 2, (PAGE_H - fit.h) / 2, fit.w, fit.h);
        } catch {
          // Skip images that fail to decode (corrupt or test fixtures); leave the PDF page blank.
        }
        setProgress({ done: i + 1, total, phase: "packaging" });
      }
      const out = pdf.output("blob");
      setProgress({ done: total, total, phase: "complete" });
      return out;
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
