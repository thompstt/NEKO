import { create } from "zustand";
import { persist } from "zustand/middleware";

export type ScrollMode = "continuous" | "paged";
export type ReaderViewMode = "translated" | "original";
export type FitMode = "fit-height" | "fit-width" | "actual";

export interface ReaderPageInfo {
  pageId: string;
  sortOrder: number;
  renderDone: boolean;
}

export const MIN_ZOOM = 10;
export const MAX_ZOOM = 800;

/** Clamp a zoom percentage to [MIN_ZOOM, MAX_ZOOM] and round to an integer. */
export function clampZoom(pct: number): number {
  return Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, Math.round(pct)));
}

/**
 * Effective zoom % for a fit mode, relative to the image's natural pixel size.
 * `actual` returns the current zoom unchanged; fit modes compute from the
 * reference image vs. container. Returns currentZoomPct if the image is unsized.
 */
export function fitZoomPct(
  fitMode: FitMode,
  container: { width: number; height: number },
  image: { width: number; height: number },
  currentZoomPct: number,
): number {
  if (fitMode === "actual") return currentZoomPct;
  if (image.width <= 0 || image.height <= 0) return currentZoomPct;
  const scale =
    fitMode === "fit-height" ? container.height / image.height : container.width / image.width;
  return clampZoom(scale * 100);
}

/** Indices within `radius` of `current`, clamped to [0, total). */
export function activeWindow(current: number, total: number, radius: number): Set<number> {
  const out = new Set<number>();
  for (let i = current - radius; i <= current + radius; i++) {
    if (i >= 0 && i < total) out.add(i);
  }
  return out;
}

interface ReaderState {
  scrollMode: ScrollMode;
  view: ReaderViewMode;
  fitMode: FitMode;
  zoomPct: number;
  setScrollMode: (m: ScrollMode) => void;
  setView: (v: ReaderViewMode) => void;
  setFitMode: (f: FitMode) => void;
  setZoomPct: (pct: number) => void;
}

export const useReaderStore = create<ReaderState>()(
  persist(
    (set) => ({
      scrollMode: "continuous",
      view: "translated",
      fitMode: "fit-height",
      zoomPct: 100,
      setScrollMode: (scrollMode) => set({ scrollMode }),
      setView: (view) => set({ view }),
      setFitMode: (fitMode) => set({ fitMode }),
      setZoomPct: (pct) => set({ zoomPct: clampZoom(pct) }),
    }),
    { name: "neko:reader" },
  ),
);
