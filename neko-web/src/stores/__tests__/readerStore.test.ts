import { describe, it, expect, beforeEach } from "vitest";
import {
  useReaderStore,
  clampZoom,
  fitZoomPct,
  activeWindow,
  MIN_ZOOM,
  MAX_ZOOM,
} from "../readerStore";

beforeEach(() => {
  localStorage.clear();
  useReaderStore.setState({
    scrollMode: "continuous",
    view: "translated",
    fitMode: "fit-height",
    zoomPct: 100,
  });
});

describe("clampZoom", () => {
  it("clamps below min and above max and rounds", () => {
    expect(clampZoom(5)).toBe(MIN_ZOOM);
    expect(clampZoom(9999)).toBe(MAX_ZOOM);
    expect(clampZoom(123.6)).toBe(124);
  });
});

describe("fitZoomPct", () => {
  it("returns current zoom unchanged for 'actual'", () => {
    expect(fitZoomPct("actual", { width: 800, height: 600 }, { width: 400, height: 300 }, 150)).toBe(150);
  });
  it("fits to height", () => {
    expect(fitZoomPct("fit-height", { width: 800, height: 600 }, { width: 800, height: 1200 }, 100)).toBe(50);
  });
  it("fits to width", () => {
    expect(fitZoomPct("fit-width", { width: 400, height: 600 }, { width: 800, height: 1200 }, 100)).toBe(50);
  });
  it("returns current zoom when image has zero dimension", () => {
    expect(fitZoomPct("fit-height", { width: 800, height: 600 }, { width: 0, height: 0 }, 77)).toBe(77);
  });
});

describe("activeWindow", () => {
  it("includes indices within radius, clamped to [0,total)", () => {
    expect([...activeWindow(0, 5, 2)]).toEqual([0, 1, 2]);
    expect([...activeWindow(4, 5, 2)]).toEqual([2, 3, 4]);
    expect([...activeWindow(2, 5, 1)]).toEqual([1, 2, 3]);
  });
});

describe("useReaderStore", () => {
  it("setZoomPct clamps", () => {
    useReaderStore.getState().setZoomPct(5);
    expect(useReaderStore.getState().zoomPct).toBe(MIN_ZOOM);
  });
  it("setView and setScrollMode update state", () => {
    useReaderStore.getState().setView("original");
    useReaderStore.getState().setScrollMode("paged");
    expect(useReaderStore.getState().view).toBe("original");
    expect(useReaderStore.getState().scrollMode).toBe("paged");
  });
  it("persists prefs to localStorage under 'neko:reader'", () => {
    useReaderStore.getState().setFitMode("fit-width");
    expect(localStorage.getItem("neko:reader")).toContain("fit-width");
  });
});
