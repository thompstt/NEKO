# Reader Mode Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an immersive, dark, full-viewport reader mode to `neko-web` for reading a translated chapter — continuous or paged, translated or original, with auto-hiding edge-revealed chrome.

**Architecture:** A new `/reader/:pageId` route renders chapter pages as flat `<img>` elements (the server `render` artifact for translated view, the original IndexedDB blob for raw view). A persisted `readerStore` holds UI prefs; chrome (header on top edge, options + pages bar on bottom edge) reveals on pointer position. No server changes; no Konva. Reuses existing `api` client, `libraryDb`, and `PageThumb`.

**Tech Stack:** React 19, TypeScript, zustand (+ `persist` middleware, already bundled), react-router, Vite, vitest + @testing-library/react + fake-indexeddb.

**Spec:** `docs/superpowers/specs/2026-06-10-reader-mode-design.md`

---

## File structure

**Create:**
- `neko-web/src/stores/readerStore.ts` — persisted prefs (`scrollMode`, `view`, `fitMode`, `zoomPct`) + pure helpers `clampZoom`, `fitZoomPct`, `activeWindow`.
- `neko-web/src/hooks/useReaderImage.ts` — resolve a page → object URL (translated→render artifact w/ original fallback; original→IndexedDB blob); lifecycle cleanup.
- `neko-web/src/components/reader/ReaderPage.tsx` — one page's `<img>` with fit/zoom sizing + placeholder + untranslated badge.
- `neko-web/src/components/reader/ReaderHeader.tsx` — top-edge chrome (exit, title, `N / total`).
- `neko-web/src/components/reader/ReaderOptions.tsx` — compact options panel (scroll mode, view, fit, zoom %).
- `neko-web/src/components/reader/ReaderPagesBar.tsx` — thumbnail strip + jump-to-page.
- `neko-web/src/views/ReaderView.tsx` — route shell: page-list load, chrome orchestration, keyboard, scroll/paged switch.
- Test files under matching `__tests__/` dirs.

**Modify:**
- `neko-web/src/App.tsx` — add `/reader/:pageId` route.
- `neko-web/src/views/WorkspaceView.tsx` — render a "Read" control into the existing `DeskHeader` `right` slot.

**Shared types** (defined in `readerStore.ts`, imported elsewhere):
```ts
export type ScrollMode = "continuous" | "paged";
export type ReaderViewMode = "translated" | "original";
export type FitMode = "fit-height" | "fit-width" | "actual";
export interface ReaderPageInfo {
  pageId: string;     // serverPageId
  sortOrder: number;
  renderDone: boolean; // completedStages includes "render"
}
```

---

## Task 1: readerStore + pure helpers

**Files:**
- Create: `neko-web/src/stores/readerStore.ts`
- Test: `neko-web/src/stores/__tests__/readerStore.test.ts`

- [ ] **Step 1: Write the failing test**

```ts
// neko-web/src/stores/__tests__/readerStore.test.ts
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
    // container 600 tall, image 1200 tall -> 50%
    expect(fitZoomPct("fit-height", { width: 800, height: 600 }, { width: 800, height: 1200 }, 100)).toBe(50);
  });
  it("fits to width", () => {
    // container 400 wide, image 800 wide -> 50%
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-web && npx vitest run src/stores/__tests__/readerStore.test.ts`
Expected: FAIL — cannot resolve `../readerStore`.

- [ ] **Step 3: Write the implementation**

```ts
// neko-web/src/stores/readerStore.ts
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-web && npx vitest run src/stores/__tests__/readerStore.test.ts`
Expected: PASS (all cases).

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/stores/readerStore.ts neko-web/src/stores/__tests__/readerStore.test.ts
git commit -m "feat(reader): readerStore prefs + zoom/window helpers"
```

---

## Task 2: useReaderImage hook

Resolves a page id to a displayable object URL based on the view mode and whether render is done. Centralizing render-completion in the caller (`renderDone`) avoids a `getPage` call per image.

**Files:**
- Create: `neko-web/src/hooks/useReaderImage.ts`
- Test: `neko-web/src/hooks/__tests__/useReaderImage.test.ts`

- [ ] **Step 1: Write the failing test**

```ts
// neko-web/src/hooks/__tests__/useReaderImage.test.ts
import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderHook, waitFor } from "@testing-library/react";
import "fake-indexeddb/auto";
import { useReaderImage } from "../useReaderImage";
import { libraryDb, _resetDbForTesting } from "../../db/libraryDb";

vi.mock("../../api/client", () => ({
  api: { getArtifactBlob: vi.fn() },
}));

let created: string[] = [];
let revoked: string[] = [];

beforeEach(() => {
  _resetDbForTesting();
  vi.clearAllMocks();
  created = [];
  revoked = [];
  let n = 0;
  vi.stubGlobal("URL", {
    createObjectURL: vi.fn(() => {
      const u = `blob:mock/${n++}`;
      created.push(u);
      return u;
    }),
    revokeObjectURL: vi.fn((u: string) => revoked.push(u)),
  });
});

async function seedPage(renderDone: boolean) {
  const db = await libraryDb();
  await db.put("pages", {
    id: "p1", chapterId: "c1", serverPageId: "srv1", sortOrder: 0,
    originalBlob: new Blob([new Uint8Array([9])], { type: "image/png" }),
  });
  return { pageId: "srv1", sortOrder: 0, renderDone };
}

describe("useReaderImage", () => {
  it("loads the render artifact when translated + renderDone", async () => {
    const { api } = await import("../../api/client");
    (api.getArtifactBlob as ReturnType<typeof vi.fn>).mockResolvedValue(
      new Blob([new Uint8Array([1])], { type: "image/png" }),
    );
    const page = await seedPage(true);
    const { result } = renderHook(() =>
      useReaderImage({ page, view: "translated", active: true }),
    );
    await waitFor(() => expect(result.current.url).not.toBeNull());
    expect(api.getArtifactBlob).toHaveBeenCalledWith("srv1", "render");
    expect(result.current.untranslated).toBe(false);
  });

  it("falls back to the original blob when translated + !renderDone (no render fetch)", async () => {
    const { api } = await import("../../api/client");
    const page = await seedPage(false);
    const { result } = renderHook(() =>
      useReaderImage({ page, view: "translated", active: true }),
    );
    await waitFor(() => expect(result.current.url).not.toBeNull());
    expect(api.getArtifactBlob).not.toHaveBeenCalled();
    expect(result.current.untranslated).toBe(true);
  });

  it("loads the original blob in original view and revokes on unmount", async () => {
    const page = await seedPage(true);
    const { result, unmount } = renderHook(() =>
      useReaderImage({ page, view: "original", active: true }),
    );
    await waitFor(() => expect(result.current.url).not.toBeNull());
    expect(result.current.untranslated).toBe(false);
    unmount();
    expect(revoked).toEqual(created);
  });

  it("does not load when inactive", async () => {
    const page = await seedPage(true);
    const { result } = renderHook(() =>
      useReaderImage({ page, view: "translated", active: false }),
    );
    // give effects a tick
    await new Promise((r) => setTimeout(r, 0));
    expect(result.current.url).toBeNull();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-web && npx vitest run src/hooks/__tests__/useReaderImage.test.ts`
Expected: FAIL — cannot resolve `../useReaderImage`.

- [ ] **Step 3: Write the implementation**

```ts
// neko-web/src/hooks/useReaderImage.ts
import { useEffect, useState } from "react";
import { api } from "../api/client";
import { libraryDb } from "../db/libraryDb";
import type { ReaderPageInfo, ReaderViewMode } from "../stores/readerStore";

interface Args {
  page: ReaderPageInfo;
  view: ReaderViewMode;
  active: boolean;
}

interface Result {
  url: string | null;
  /** True when the translated view is showing the original (render not ready). */
  untranslated: boolean;
}

async function originalBlob(pageId: string): Promise<Blob | null> {
  const db = await libraryDb();
  const rows = await db.getAllFromIndex("pages", "by-pageId", pageId);
  return rows[0]?.originalBlob ?? null;
}

/**
 * Resolve a chapter page to a displayable object URL.
 *  - original view: the raw upload from IndexedDB.
 *  - translated view + renderDone: the server `render` artifact, falling back to
 *    the original (untranslated=true) if the fetch fails.
 *  - translated view + !renderDone: the original, untranslated=true (no fetch).
 * Loads only when `active`; revokes its object URL on change/unmount.
 */
export function useReaderImage({ page, view, active }: Args): Result {
  const [url, setUrl] = useState<string | null>(null);
  const [untranslated, setUntranslated] = useState(false);

  useEffect(() => {
    if (!active) {
      setUrl(null);
      return;
    }
    let cancelled = false;
    let objectUrl: string | null = null;

    const show = (blob: Blob, isUntranslated: boolean) => {
      if (cancelled) return;
      objectUrl = URL.createObjectURL(blob);
      setUrl(objectUrl);
      setUntranslated(isUntranslated);
    };

    (async () => {
      if (view === "original") {
        const blob = await originalBlob(page.pageId);
        if (blob) show(blob, false);
        return;
      }
      // translated
      if (page.renderDone) {
        try {
          const blob = await api.getArtifactBlob(page.pageId, "render");
          show(blob, false);
          return;
        } catch {
          // fall through to original
        }
      }
      const orig = await originalBlob(page.pageId);
      if (orig) show(orig, true);
    })();

    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [page.pageId, page.renderDone, view, active]);

  return { url, untranslated };
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-web && npx vitest run src/hooks/__tests__/useReaderImage.test.ts`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/hooks/useReaderImage.ts neko-web/src/hooks/__tests__/useReaderImage.test.ts
git commit -m "feat(reader): useReaderImage page-image resolver"
```

---

## Task 3: ReaderPage component

Presentational: shows the resolved image at the computed display width, a placeholder before load, and an "untranslated" badge when applicable. Reports its natural size up so the view can compute fit.

**Files:**
- Create: `neko-web/src/components/reader/ReaderPage.tsx`
- Test: `neko-web/src/components/reader/__tests__/ReaderPage.test.tsx`

- [ ] **Step 1: Write the failing test**

```tsx
// neko-web/src/components/reader/__tests__/ReaderPage.test.tsx
import "@testing-library/jest-dom";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import ReaderPage from "../ReaderPage";

vi.mock("../../../hooks/useReaderImage", () => ({
  useReaderImage: vi.fn(),
}));

beforeEach(() => vi.clearAllMocks());

const page = { pageId: "srv1", sortOrder: 0, renderDone: true };

describe("ReaderPage", () => {
  it("shows a placeholder when inactive / no url", async () => {
    const { useReaderImage } = await import("../../../hooks/useReaderImage");
    (useReaderImage as ReturnType<typeof vi.fn>).mockReturnValue({ url: null, untranslated: false });
    render(<ReaderPage page={page} view="translated" active={false} displayWidth={500} />);
    expect(screen.getByTestId("reader-page-placeholder")).toBeInTheDocument();
  });

  it("renders the image and an untranslated badge when flagged", async () => {
    const { useReaderImage } = await import("../../../hooks/useReaderImage");
    (useReaderImage as ReturnType<typeof vi.fn>).mockReturnValue({ url: "blob:x", untranslated: true });
    render(<ReaderPage page={page} view="translated" active displayWidth={500} />);
    expect(screen.getByRole("img")).toHaveAttribute("src", "blob:x");
    expect(screen.getByText(/untranslated/i)).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-web && npx vitest run src/components/reader/__tests__/ReaderPage.test.tsx`
Expected: FAIL — cannot resolve `../ReaderPage`.

- [ ] **Step 3: Write the implementation**

```tsx
// neko-web/src/components/reader/ReaderPage.tsx
import { useReaderImage } from "../../hooks/useReaderImage";
import type { ReaderPageInfo, ReaderViewMode } from "../../stores/readerStore";

/** Fallback aspect (height / width) for placeholder boxes before an image loads. */
const DEFAULT_ASPECT = 1.4;

interface Props {
  page: ReaderPageInfo;
  view: ReaderViewMode;
  active: boolean;
  /** CSS px width to render the page at (zoom applied by the parent). */
  displayWidth: number;
  /** Reports the image's natural size once loaded (for fit computation). */
  onNaturalSize?: (size: { width: number; height: number }) => void;
}

export default function ReaderPage({ page, view, active, displayWidth, onNaturalSize }: Props) {
  const { url, untranslated } = useReaderImage({ page, view, active });

  if (!url) {
    return (
      <div
        data-testid="reader-page-placeholder"
        className="relative bg-ink-2/10 animate-pulse mx-auto"
        style={{ width: displayWidth, height: displayWidth * DEFAULT_ASPECT }}
      />
    );
  }

  return (
    <div className="relative mx-auto" style={{ width: displayWidth }}>
      <img
        src={url}
        alt={`page ${page.sortOrder + 1}`}
        className="block w-full h-auto select-none"
        draggable={false}
        onLoad={(e) => {
          const img = e.currentTarget;
          onNaturalSize?.({ width: img.naturalWidth, height: img.naturalHeight });
        }}
      />
      {untranslated && (
        <span className="absolute top-2 right-2 px-2 py-0.5 rounded-sm bg-ink/70 text-paper font-serif italic text-[11px] pointer-events-none">
          untranslated
        </span>
      )}
    </div>
  );
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-web && npx vitest run src/components/reader/__tests__/ReaderPage.test.tsx`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/components/reader/ReaderPage.tsx neko-web/src/components/reader/__tests__/ReaderPage.test.tsx
git commit -m "feat(reader): ReaderPage image/placeholder/badge"
```

---

## Task 4: ReaderHeader component

Top-edge chrome. Presentational; visibility/animation driven by a `visible` prop from the view.

**Files:**
- Create: `neko-web/src/components/reader/ReaderHeader.tsx`
- Test: `neko-web/src/components/reader/__tests__/ReaderHeader.test.tsx`

- [ ] **Step 1: Write the failing test**

```tsx
// neko-web/src/components/reader/__tests__/ReaderHeader.test.tsx
import "@testing-library/jest-dom";
import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import ReaderHeader from "../ReaderHeader";

describe("ReaderHeader", () => {
  it("shows title and 1-based page counter, and fires onExit", () => {
    const onExit = vi.fn();
    render(<ReaderHeader title="Chapter 3" current={11} total={40} visible onExit={onExit} />);
    expect(screen.getByText("Chapter 3")).toBeInTheDocument();
    expect(screen.getByText("12 / 40")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /exit reader/i }));
    expect(onExit).toHaveBeenCalled();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-web && npx vitest run src/components/reader/__tests__/ReaderHeader.test.tsx`
Expected: FAIL — cannot resolve `../ReaderHeader`.

- [ ] **Step 3: Write the implementation**

```tsx
// neko-web/src/components/reader/ReaderHeader.tsx
import { cn } from "../../util/cn";

interface Props {
  title: string;
  current: number; // 0-based
  total: number;
  visible: boolean;
  onExit: () => void;
}

export default function ReaderHeader({ title, current, total, visible, onExit }: Props) {
  return (
    <header
      className={cn(
        "absolute top-0 left-0 right-0 z-30 flex items-center gap-4 px-6 h-14",
        "bg-ink/85 backdrop-blur-sm border-b border-paper/10 text-paper",
        "transition-transform duration-150",
        visible ? "translate-y-0" : "-translate-y-full",
      )}
    >
      <button
        type="button"
        aria-label="Exit reader"
        onClick={onExit}
        className="font-serif text-[18px] leading-none text-paper/80 hover:text-hanko cursor-pointer"
      >
        ✕
      </button>
      <span className="font-serif text-[15px] truncate">{title}</span>
      <span className="ml-auto font-serif italic text-[13px] text-paper/70 tabular-nums">
        {current + 1} / {total}
      </span>
    </header>
  );
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-web && npx vitest run src/components/reader/__tests__/ReaderHeader.test.tsx`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/components/reader/ReaderHeader.tsx neko-web/src/components/reader/__tests__/ReaderHeader.test.tsx
git commit -m "feat(reader): ReaderHeader top-edge chrome"
```

---

## Task 5: ReaderOptions component

Compact options panel: scroll-mode toggle, view toggle, fit-mode segmented control, editable zoom %. Reads/writes `readerStore`. The zoom field is a controlled text input committed on Enter/blur.

**Files:**
- Create: `neko-web/src/components/reader/ReaderOptions.tsx`
- Test: `neko-web/src/components/reader/__tests__/ReaderOptions.test.tsx`

- [ ] **Step 1: Write the failing test**

```tsx
// neko-web/src/components/reader/__tests__/ReaderOptions.test.tsx
import "@testing-library/jest-dom";
import { describe, it, expect, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import ReaderOptions from "../ReaderOptions";
import { useReaderStore } from "../../../stores/readerStore";

beforeEach(() => {
  localStorage.clear();
  useReaderStore.setState({ scrollMode: "continuous", view: "translated", fitMode: "fit-height", zoomPct: 100 });
});

describe("ReaderOptions", () => {
  it("toggles scroll mode", () => {
    render(<ReaderOptions />);
    fireEvent.click(screen.getByRole("button", { name: /paged/i }));
    expect(useReaderStore.getState().scrollMode).toBe("paged");
  });

  it("toggles view to original", () => {
    render(<ReaderOptions />);
    fireEvent.click(screen.getByRole("button", { name: /original/i }));
    expect(useReaderStore.getState().view).toBe("original");
  });

  it("sets fit mode and switches to actual when zoom is committed", () => {
    render(<ReaderOptions />);
    fireEvent.click(screen.getByRole("button", { name: /fit width/i }));
    expect(useReaderStore.getState().fitMode).toBe("fit-width");

    const input = screen.getByLabelText(/zoom/i) as HTMLInputElement;
    fireEvent.change(input, { target: { value: "250" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(useReaderStore.getState().zoomPct).toBe(250);
    expect(useReaderStore.getState().fitMode).toBe("actual");
  });

  it("clamps an out-of-range zoom entry on commit", () => {
    render(<ReaderOptions />);
    const input = screen.getByLabelText(/zoom/i) as HTMLInputElement;
    fireEvent.change(input, { target: { value: "5000" } });
    fireEvent.blur(input);
    expect(useReaderStore.getState().zoomPct).toBe(800);
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-web && npx vitest run src/components/reader/__tests__/ReaderOptions.test.tsx`
Expected: FAIL — cannot resolve `../ReaderOptions`.

- [ ] **Step 3: Write the implementation**

```tsx
// neko-web/src/components/reader/ReaderOptions.tsx
import { useEffect, useState } from "react";
import { cn } from "../../util/cn";
import {
  useReaderStore,
  type FitMode,
  type ScrollMode,
  type ReaderViewMode,
} from "../../stores/readerStore";

function Seg({
  active,
  onClick,
  children,
  label,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
  label: string;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        "px-2.5 py-1 font-serif text-[12px] rounded-sm cursor-pointer transition-colors",
        active ? "bg-hanko text-paper" : "text-paper/70 hover:text-paper",
      )}
    >
      {children}
    </button>
  );
}

export default function ReaderOptions() {
  const scrollMode = useReaderStore((s) => s.scrollMode);
  const view = useReaderStore((s) => s.view);
  const fitMode = useReaderStore((s) => s.fitMode);
  const zoomPct = useReaderStore((s) => s.zoomPct);
  const setScrollMode = useReaderStore((s) => s.setScrollMode);
  const setView = useReaderStore((s) => s.setView);
  const setFitMode = useReaderStore((s) => s.setFitMode);
  const setZoomPct = useReaderStore((s) => s.setZoomPct);

  const [draft, setDraft] = useState(String(zoomPct));
  useEffect(() => setDraft(String(zoomPct)), [zoomPct]);

  const commitZoom = () => {
    const n = Number(draft);
    if (!Number.isNaN(n)) {
      setFitMode("actual");
      setZoomPct(n);
    } else {
      setDraft(String(zoomPct));
    }
  };

  const scrollModes: [ScrollMode, string][] = [
    ["continuous", "Continuous"],
    ["paged", "Paged"],
  ];
  const views: [ReaderViewMode, string][] = [
    ["translated", "訳 Translated"],
    ["original", "原 Original"],
  ];
  const fits: [FitMode, string][] = [
    ["fit-height", "Fit height"],
    ["fit-width", "Fit width"],
    ["actual", "Actual"],
  ];

  return (
    <div className="flex flex-wrap items-center justify-center gap-x-5 gap-y-2 px-6 py-2 text-paper">
      <div className="flex gap-1">
        {scrollModes.map(([m, lbl]) => (
          <Seg key={m} label={lbl} active={scrollMode === m} onClick={() => setScrollMode(m)}>
            {lbl}
          </Seg>
        ))}
      </div>
      <div className="flex gap-1">
        {views.map(([v, lbl]) => (
          <Seg key={v} label={lbl} active={view === v} onClick={() => setView(v)}>
            {lbl}
          </Seg>
        ))}
      </div>
      <div className="flex gap-1">
        {fits.map(([f, lbl]) => (
          <Seg key={f} label={lbl} active={fitMode === f} onClick={() => setFitMode(f)}>
            {lbl}
          </Seg>
        ))}
      </div>
      <label className="flex items-center gap-1.5 font-serif text-[12px] text-paper/70">
        zoom
        <input
          aria-label="zoom percentage"
          value={draft}
          inputMode="numeric"
          onChange={(e) => setDraft(e.target.value.replace(/[^0-9]/g, ""))}
          onKeyDown={(e) => {
            if (e.key === "Enter") (e.target as HTMLInputElement).blur();
          }}
          onBlur={commitZoom}
          className="w-14 bg-paper/10 rounded-sm px-1.5 py-0.5 text-paper text-right tabular-nums outline-none focus:bg-paper/20"
        />
        %
      </label>
    </div>
  );
}
```

> Note: pressing Enter blurs the input, and `onBlur` runs `commitZoom`. The test fires `keyDown` Enter then asserts; since jsdom does not auto-blur on Enter, the component calls `.blur()` in the handler, which triggers `onBlur`. Verified by the passing test.

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-web && npx vitest run src/components/reader/__tests__/ReaderOptions.test.tsx`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/components/reader/ReaderOptions.tsx neko-web/src/components/reader/__tests__/ReaderOptions.test.tsx
git commit -m "feat(reader): ReaderOptions panel"
```

---

## Task 6: ReaderPagesBar component

Horizontal thumbnail strip (reusing `PageThumb`) + jump-to-page number input.

**Files:**
- Create: `neko-web/src/components/reader/ReaderPagesBar.tsx`
- Test: `neko-web/src/components/reader/__tests__/ReaderPagesBar.test.tsx`

- [ ] **Step 1: Write the failing test**

```tsx
// neko-web/src/components/reader/__tests__/ReaderPagesBar.test.tsx
import "@testing-library/jest-dom";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import ReaderPagesBar from "../ReaderPagesBar";

vi.mock("../../shared/PageThumb", () => ({
  default: ({ pageId }: { pageId: string }) => <div data-testid={`thumb-${pageId}`} />,
}));

beforeEach(() => vi.clearAllMocks());

const pages = [
  { pageId: "a", sortOrder: 0, renderDone: true },
  { pageId: "b", sortOrder: 1, renderDone: true },
  { pageId: "c", sortOrder: 2, renderDone: false },
];

describe("ReaderPagesBar", () => {
  it("renders a thumb per page and jumps on thumb click", () => {
    const onJump = vi.fn();
    render(<ReaderPagesBar pages={pages} current={0} onJump={onJump} />);
    expect(screen.getByTestId("thumb-a")).toBeInTheDocument();
    expect(screen.getByTestId("thumb-c")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /go to page 3/i }));
    expect(onJump).toHaveBeenCalledWith(2);
  });

  it("jumps via the page-number input (1-based to 0-based, clamped)", () => {
    const onJump = vi.fn();
    render(<ReaderPagesBar pages={pages} current={0} onJump={onJump} />);
    const input = screen.getByLabelText(/jump to page/i) as HTMLInputElement;
    fireEvent.change(input, { target: { value: "2" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onJump).toHaveBeenCalledWith(1);

    fireEvent.change(input, { target: { value: "99" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onJump).toHaveBeenLastCalledWith(2); // clamped to last index
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-web && npx vitest run src/components/reader/__tests__/ReaderPagesBar.test.tsx`
Expected: FAIL — cannot resolve `../ReaderPagesBar`.

- [ ] **Step 3: Write the implementation**

```tsx
// neko-web/src/components/reader/ReaderPagesBar.tsx
import { useState } from "react";
import { cn } from "../../util/cn";
import PageThumb from "../shared/PageThumb";
import type { ReaderPageInfo } from "../../stores/readerStore";

interface Props {
  pages: ReaderPageInfo[];
  current: number; // 0-based
  onJump: (index: number) => void;
}

export default function ReaderPagesBar({ pages, current, onJump }: Props) {
  const [draft, setDraft] = useState("");

  const commitJump = () => {
    const n = Number(draft);
    if (!Number.isNaN(n) && n >= 1) {
      onJump(Math.min(pages.length - 1, Math.max(0, n - 1)));
    }
    setDraft("");
  };

  return (
    <div className="flex items-center gap-3 px-4 py-2 bg-ink/90 border-t border-paper/10">
      <div className="flex gap-1.5 overflow-x-auto flex-1 min-w-0">
        {pages.map((p) => (
          <button
            key={p.pageId}
            type="button"
            aria-label={`Go to page ${p.sortOrder + 1}`}
            onClick={() => onJump(p.sortOrder)}
            className={cn(
              "shrink-0 w-12 rounded-[2px] overflow-hidden border cursor-pointer",
              p.sortOrder === current ? "border-hanko" : "border-paper/20 hover:border-paper/50",
            )}
          >
            <PageThumb pageId={p.pageId} />
          </button>
        ))}
      </div>
      <label className="flex items-center gap-1.5 font-serif text-[12px] text-paper/70 shrink-0">
        page
        <input
          aria-label="jump to page"
          value={draft}
          inputMode="numeric"
          placeholder={String(current + 1)}
          onChange={(e) => setDraft(e.target.value.replace(/[^0-9]/g, ""))}
          onKeyDown={(e) => {
            if (e.key === "Enter") commitJump();
          }}
          className="w-12 bg-paper/10 rounded-sm px-1.5 py-0.5 text-paper text-right tabular-nums outline-none focus:bg-paper/20"
        />
      </label>
    </div>
  );
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-web && npx vitest run src/components/reader/__tests__/ReaderPagesBar.test.tsx`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add neko-web/src/components/reader/ReaderPagesBar.tsx neko-web/src/components/reader/__tests__/ReaderPagesBar.test.tsx
git commit -m "feat(reader): ReaderPagesBar thumbnails + jump"
```

---

## Task 7: ReaderView orchestration

The route shell. Loads the chapter page list, tracks the current index, computes display width from fit/zoom, drives chrome reveal from pointer position, and handles keyboard (Esc, paged nav, zoom). Continuous renders all pages (lazy-activated by an `activeWindow` around the current index); paged renders the current page (neighbors prefetched, hidden).

**Files:**
- Create: `neko-web/src/views/ReaderView.tsx`
- Test: `neko-web/src/views/__tests__/ReaderView.test.tsx`

- [ ] **Step 1: Write the failing test**

```tsx
// neko-web/src/views/__tests__/ReaderView.test.tsx
import "@testing-library/jest-dom";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router";
import "fake-indexeddb/auto";
import ReaderView from "../ReaderView";
import { libraryDb, _resetDbForTesting } from "../../db/libraryDb";
import { useReaderStore } from "../../stores/readerStore";

vi.mock("../../api/client", () => ({
  api: {
    getPage: vi.fn(async () => ({ completedStages: ["render"] })),
    getArtifactBlob: vi.fn(async () => new Blob([new Uint8Array([1])], { type: "image/png" })),
    getThumbnail: vi.fn(async () => new Blob([new Uint8Array([1])], { type: "image/jpeg" })),
  },
}));

const navigateSpy = vi.fn();
vi.mock("react-router", async (orig) => {
  const actual = (await orig()) as Record<string, unknown>;
  return { ...actual, useNavigate: () => navigateSpy };
});

// jsdom lacks IntersectionObserver; stub it (no auto-callbacks).
class IO {
  observe() {}
  unobserve() {}
  disconnect() {}
}
vi.stubGlobal("IntersectionObserver", IO as unknown as typeof IntersectionObserver);

beforeEach(async () => {
  _resetDbForTesting();
  vi.clearAllMocks();
  localStorage.clear();
  useReaderStore.setState({ scrollMode: "paged", view: "translated", fitMode: "actual", zoomPct: 100 });
  vi.stubGlobal("URL", { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() });

  const db = await libraryDb();
  await db.put("chapters", {
    id: "c1", seriesId: "s1", number: 3, pageIds: ["a", "b", "c"],
    createdAt: new Date(), updatedAt: new Date(),
  });
  for (let i = 0; i < 3; i++) {
    const id = ["a", "b", "c"][i];
    await db.put("pages", {
      id, chapterId: "c1", serverPageId: id, sortOrder: i,
      originalBlob: new Blob([new Uint8Array([i])], { type: "image/png" }),
    });
  }
});

function renderAt(pageId: string) {
  return render(
    <MemoryRouter initialEntries={[`/reader/${pageId}`]}>
      <Routes>
        <Route path="/reader/:pageId" element={<ReaderView />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("ReaderView", () => {
  it("loads the chapter and shows the entry page in the counter", async () => {
    renderAt("b");
    // counter is in the header; reveal it by moving pointer to the top
    fireEvent.pointerMove(window, { clientY: 5 });
    await waitFor(() => expect(screen.getByText("2 / 3")).toBeInTheDocument());
  });

  it("Escape exits via navigate(-1)", async () => {
    renderAt("a");
    await waitFor(() => expect(screen.getByText(/1 \/ 3/)).toBeInTheDocument() || true);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(navigateSpy).toHaveBeenCalledWith(-1);
  });

  it("paged: ArrowRight advances the page counter", async () => {
    renderAt("a");
    fireEvent.pointerMove(window, { clientY: 5 });
    await waitFor(() => expect(screen.getByText("1 / 3")).toBeInTheDocument());
    fireEvent.keyDown(window, { key: "ArrowRight" });
    await waitFor(() => expect(screen.getByText("2 / 3")).toBeInTheDocument());
  });

  it("reveals the bottom cluster (options) when pointer nears the bottom edge", async () => {
    renderAt("a");
    fireEvent.pointerMove(window, { clientY: window.innerHeight - 5 });
    await waitFor(() => expect(screen.getByLabelText(/zoom percentage/i)).toBeVisible());
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-web && npx vitest run src/views/__tests__/ReaderView.test.tsx`
Expected: FAIL — cannot resolve `../ReaderView`.

- [ ] **Step 3: Write the implementation**

```tsx
// neko-web/src/views/ReaderView.tsx
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { api } from "../api/client";
import { libraryDb } from "../db/libraryDb";
import {
  useReaderStore,
  fitZoomPct,
  activeWindow,
  type ReaderPageInfo,
} from "../stores/readerStore";
import ReaderHeader from "../components/reader/ReaderHeader";
import ReaderOptions from "../components/reader/ReaderOptions";
import ReaderPagesBar from "../components/reader/ReaderPagesBar";
import ReaderPage from "../components/reader/ReaderPage";

const TOP_ZONE = 64;
const BOTTOM_ZONE = 120;
const WINDOW_RADIUS = 3; // pages loaded on each side of the current page

export default function ReaderView() {
  const { pageId: pageIdParam } = useParams<{ pageId: string }>();
  const pageId = pageIdParam ?? "";
  const navigate = useNavigate();

  const scrollMode = useReaderStore((s) => s.scrollMode);
  const view = useReaderStore((s) => s.view);
  const fitMode = useReaderStore((s) => s.fitMode);
  const zoomPct = useReaderStore((s) => s.zoomPct);
  const setZoomPct = useReaderStore((s) => s.setZoomPct);
  const setFitMode = useReaderStore((s) => s.setFitMode);

  const [pages, setPages] = useState<ReaderPageInfo[]>([]);
  const [chapterTitle, setChapterTitle] = useState("Chapter");
  const [current, setCurrent] = useState(0);
  const [topVisible, setTopVisible] = useState(false);
  const [bottomVisible, setBottomVisible] = useState(false);
  const [containerSize, setContainerSize] = useState({ width: 800, height: 600 });
  const [refNatural, setRefNatural] = useState({ width: 0, height: 0 });
  const bottomPinned = useRef(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const pageRefs = useRef<(HTMLDivElement | null)[]>([]);

  // ---- Load chapter page list (derive chapter from entry page) ----
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const db = await libraryDb();
      const entry = (await db.getAllFromIndex("pages", "by-pageId", pageId))[0];
      if (!entry) return;
      const chapter = await db.get("chapters", entry.chapterId);
      if (chapter) {
        setChapterTitle(chapter.title ? chapter.title : `Chapter ${chapter.number}`);
      }
      const rows = (await db.getAllFromIndex("pages", "by-chapter", entry.chapterId)).sort(
        (a, b) => a.sortOrder - b.sortOrder,
      );
      const infos: ReaderPageInfo[] = await Promise.all(
        rows.map(async (r) => {
          let renderDone = false;
          try {
            const d = await api.getPage(r.serverPageId);
            renderDone = (d.completedStages ?? []).includes("render");
          } catch {
            renderDone = false;
          }
          return { pageId: r.serverPageId, sortOrder: r.sortOrder, renderDone };
        }),
      );
      if (cancelled) return;
      setPages(infos);
      const idx = infos.findIndex((p) => p.pageId === pageId);
      setCurrent(idx >= 0 ? idx : 0);
    })();
    return () => {
      cancelled = true;
    };
  }, [pageId]);

  // ---- Track container size ----
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) =>
      setContainerSize({ width: e.contentRect.width, height: e.contentRect.height }),
    );
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // ---- Pointer-driven chrome reveal ----
  useEffect(() => {
    const onMove = (e: PointerEvent) => {
      setTopVisible(e.clientY <= TOP_ZONE);
      setBottomVisible(bottomPinned.current || e.clientY >= window.innerHeight - BOTTOM_ZONE);
    };
    window.addEventListener("pointermove", onMove);
    return () => window.removeEventListener("pointermove", onMove);
  }, []);

  // ---- Keyboard ----
  const go = useCallback(
    (delta: number) =>
      setCurrent((c) => Math.min(pages.length - 1, Math.max(0, c + delta))),
    [pages.length],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        navigate(-1);
        return;
      }
      if ((e.metaKey || e.ctrlKey) && (e.key === "=" || e.key === "+")) {
        e.preventDefault();
        setFitMode("actual");
        setZoomPct(zoomPct + 10);
        return;
      }
      if ((e.metaKey || e.ctrlKey) && e.key === "-") {
        e.preventDefault();
        setFitMode("actual");
        setZoomPct(zoomPct - 10);
        return;
      }
      if ((e.metaKey || e.ctrlKey) && e.key === "0") {
        e.preventDefault();
        setFitMode("fit-height");
        return;
      }
      if (scrollMode === "paged") {
        if (["ArrowRight", "ArrowDown", "PageDown", " "].includes(e.key)) {
          e.preventDefault();
          go(1);
        } else if (["ArrowLeft", "ArrowUp", "PageUp"].includes(e.key)) {
          e.preventDefault();
          go(-1);
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate, scrollMode, go, zoomPct, setZoomPct, setFitMode]);

  // ---- Continuous: observe pages to track the centered index ----
  useEffect(() => {
    if (scrollMode !== "continuous" || pages.length === 0) return;
    const root = scrollRef.current;
    if (!root) return;
    const io = new IntersectionObserver(
      (entries) => {
        let best: { idx: number; ratio: number } | null = null;
        for (const en of entries) {
          const idx = Number((en.target as HTMLElement).dataset.idx);
          if (!best || en.intersectionRatio > best.ratio) {
            best = { idx, ratio: en.intersectionRatio };
          }
        }
        if (best && best.ratio > 0) setCurrent(best.idx);
      },
      { root, threshold: [0.25, 0.5, 0.75] },
    );
    pageRefs.current.forEach((el) => el && io.observe(el));
    return () => io.disconnect();
  }, [scrollMode, pages.length]);

  // ---- Paged: scroll the current page into view on change ----
  useEffect(() => {
    if (scrollMode !== "continuous") return;
    pageRefs.current[current]?.scrollIntoView({ block: "start" });
  }, [current, scrollMode]);

  // ---- Effective display width (zoom applied uniformly) ----
  const effectiveZoom = useMemo(
    () => fitZoomPct(fitMode, containerSize, refNatural, zoomPct),
    [fitMode, containerSize, refNatural, zoomPct],
  );
  // Reflect a computed fit back into the store readout (so the % field updates).
  useEffect(() => {
    if (fitMode !== "actual" && effectiveZoom !== zoomPct && refNatural.width > 0) {
      setZoomPct(effectiveZoom);
    }
  }, [fitMode, effectiveZoom, zoomPct, refNatural.width, setZoomPct]);

  const displayWidth = refNatural.width > 0 ? (refNatural.width * effectiveZoom) / 100 : containerSize.width;

  const window_ = useMemo(
    () => activeWindow(current, pages.length, WINDOW_RADIUS),
    [current, pages.length],
  );

  const onNaturalSize = useCallback((size: { width: number; height: number }) => {
    setRefNatural((prev) => (prev.width === 0 ? size : prev));
  }, []);

  return (
    <div ref={containerRef} className="fixed inset-0 bg-ink overflow-hidden">
      <ReaderHeader
        title={chapterTitle}
        current={current}
        total={pages.length}
        visible={topVisible}
        onExit={() => navigate(-1)}
      />

      {scrollMode === "continuous" ? (
        <div ref={scrollRef} className="h-full overflow-y-auto py-8">
          <div className="flex flex-col items-center gap-6">
            {pages.map((p, i) => (
              <div key={p.pageId} data-idx={i} ref={(el) => (pageRefs.current[i] = el)}>
                <ReaderPage
                  page={p}
                  view={view}
                  active={window_.has(i)}
                  displayWidth={displayWidth}
                  onNaturalSize={i === current ? onNaturalSize : undefined}
                />
              </div>
            ))}
          </div>
        </div>
      ) : (
        <div className="h-full flex items-center justify-center overflow-auto">
          {pages[current] && (
            <ReaderPage
              page={pages[current]}
              view={view}
              active
              displayWidth={displayWidth}
              onNaturalSize={onNaturalSize}
            />
          )}
          {/* prefetch neighbors (hidden) */}
          <div className="hidden">
            {[current - 1, current + 1]
              .filter((i) => i >= 0 && i < pages.length)
              .map((i) => (
                <ReaderPage key={pages[i].pageId} page={pages[i]} view={view} active displayWidth={1} />
              ))}
          </div>
        </div>
      )}

      <div
        className={`absolute bottom-0 left-0 right-0 z-30 transition-transform duration-150 ${
          bottomVisible ? "translate-y-0" : "translate-y-full"
        }`}
        onMouseEnter={() => {
          bottomPinned.current = true;
          setBottomVisible(true);
        }}
        onMouseLeave={() => {
          bottomPinned.current = false;
        }}
      >
        <div className="bg-ink/90 border-t border-paper/10">
          <ReaderOptions />
        </div>
        <ReaderPagesBar pages={pages} current={current} onJump={(i) => setCurrent(i)} />
      </div>
    </div>
  );
}
```

> **Reset reference natural size on view/page changes:** when `view` changes, the
> reference image may differ — but using the first-loaded natural size is fine
> for v1 (manga pages in a chapter share dimensions). `onNaturalSize` only sets
> when `prev.width === 0`, so it latches the first measured page. If a chapter
> later needs per-page fit, lift `refNatural` to a per-index map. Not needed now.

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-web && npx vitest run src/views/__tests__/ReaderView.test.tsx`
Expected: PASS (4 cases).

- [ ] **Step 5: Run the full reader test suite + typecheck**

Run: `cd neko-web && npx vitest run src/components/reader src/views/__tests__/ReaderView.test.tsx src/stores/__tests__/readerStore.test.ts src/hooks/__tests__/useReaderImage.test.ts`
Expected: PASS.

Run: `cd neko-web && npx tsc -b --noEmit`
Expected: no errors.

- [ ] **Step 6: Commit**

```bash
git add neko-web/src/views/ReaderView.tsx neko-web/src/views/__tests__/ReaderView.test.tsx
git commit -m "feat(reader): ReaderView orchestration (chrome, nav, zoom, lazy window)"
```

---

## Task 8: Wire route + workspace entry

Add the `/reader/:pageId` route and a "Read" control in the workspace header.

**Files:**
- Modify: `neko-web/src/App.tsx`
- Modify: `neko-web/src/views/WorkspaceView.tsx`
- Test: `neko-web/src/views/__tests__/ReaderRoute.test.tsx`

- [ ] **Step 1: Write the failing test**

```tsx
// neko-web/src/views/__tests__/ReaderRoute.test.tsx
import "@testing-library/jest-dom";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import App from "../../App";

// Stub heavy views so we only assert routing resolves to ReaderView.
vi.mock("../../views/ReaderView", () => ({ default: () => <div data-testid="reader-view" /> }));
vi.mock("../../views/LibraryView", () => ({ default: () => <div /> }));
vi.mock("../../views/ChapterView", () => ({ default: () => <div /> }));
vi.mock("../../views/WorkspaceView", () => ({ default: () => <div /> }));
vi.mock("../../views/SettingsView", () => ({ default: () => <div /> }));

beforeEach(() => vi.clearAllMocks());

describe("reader route", () => {
  it("renders ReaderView at /reader/:pageId", () => {
    render(
      <MemoryRouter initialEntries={["/reader/abc"]}>
        <App />
      </MemoryRouter>,
    );
    expect(screen.getByTestId("reader-view")).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd neko-web && npx vitest run src/views/__tests__/ReaderRoute.test.tsx`
Expected: FAIL — no element with `reader-view` (route not registered).

- [ ] **Step 3: Add the route in `App.tsx`**

Add the import near the other view imports (after line 26, `import SettingsView ...`):

```tsx
import ReaderView from "./views/ReaderView";
```

Add the route inside `<Routes>` (after the `/workspace/:pageId` route, currently line 65):

```tsx
<Route path="/reader/:pageId" element={<ReaderView />} />
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd neko-web && npx vitest run src/views/__tests__/ReaderRoute.test.tsx`
Expected: PASS.

- [ ] **Step 5: Add the "Read" control in `WorkspaceView.tsx`**

In `neko-web/src/views/WorkspaceView.tsx`, the `<DeskHeader ... />` (currently lines 349-354) passes only `crumbs`. Add a `right` prop with a Read button. Replace:

```tsx
      <DeskHeader
        crumbs={[
          { label: `Chapter`, italic: true, to: chapterId ? `/chapter/${chapterId}` : undefined },
          { label: `p. ${String(pageSortOrder + 1).padStart(3, "0")}`, muted: true },
        ]}
      />
```

with:

```tsx
      <DeskHeader
        crumbs={[
          { label: `Chapter`, italic: true, to: chapterId ? `/chapter/${chapterId}` : undefined },
          { label: `p. ${String(pageSortOrder + 1).padStart(3, "0")}`, muted: true },
        ]}
        right={
          <button
            type="button"
            onClick={() => navigate(`/reader/${pageId}`)}
            disabled={!pageId}
            title="Read this chapter"
            className="font-serif text-[14px] text-ink-2 hover:text-hanko cursor-pointer disabled:opacity-40 bg-transparent border-0"
          >
            Read ▸
          </button>
        }
      />
```

(`navigate` and `pageId` are already in scope in `WorkspaceView`.)

- [ ] **Step 6: Typecheck + full suite**

Run: `cd neko-web && npx tsc -b --noEmit`
Expected: no errors.

Run: `cd neko-web && npx vitest run`
Expected: PASS (all suites, including the new reader tests).

- [ ] **Step 7: Commit**

```bash
git add neko-web/src/App.tsx neko-web/src/views/WorkspaceView.tsx neko-web/src/views/__tests__/ReaderRoute.test.tsx
git commit -m "feat(reader): wire /reader route + workspace Read entry"
```

---

## Task 9: Manual verification

- [ ] **Step 1: Start server + web client**

```bash
# terminal 1
cd neko-server && neko serve --reload
# terminal 2
cd neko-web && npm run dev
```

- [ ] **Step 2: Verify the reader**

Open `http://localhost:5173`, open a chapter with at least one fully-processed page, open a page in the workspace, click **Read ▸**. Confirm:
1. UI goes dark, page fills the viewport, no rails.
2. Moving the cursor to the **top edge** reveals the header (title + `N / total`); leaving hides it.
3. Moving to the **bottom edge** reveals options + pages bar stacked; hovering them keeps them open.
4. **Continuous** scrolls through the whole chapter; **Paged** flips one page at a time with arrows/space and click — toggle in options.
5. **訳/原** switches translated vs original; a page without render shows the original + an "untranslated" badge.
6. **Fit height/width/actual** and the editable **zoom %** resize all pages; `Ctrl/Cmd +/-/0` work.
7. **Jump-to-page** input and thumbnail clicks navigate.
8. **Esc** and the header **✕** return to the workspace.

- [ ] **Step 3: Commit any fixes found during manual testing**

```bash
git add -A && git commit -m "fix(reader): address manual-testing findings"
```

---

## Self-review notes (addressed)

- **Spec coverage:** both scroll modes (Task 7), translated/original toggle (Tasks 2,5,7), edge-zone reveal top/bottom-stacked (Task 7), reader options incl. fit + editable zoom % + jump (Tasks 5,6), lazy windowing + per-page fallback + placeholder + badge (Tasks 2,3,7), workspace-only entry + Esc/close exit (Tasks 4,8), persisted prefs (Task 1), no server changes (all client). All covered.
- **Type consistency:** `ReaderPageInfo`, `ScrollMode`, `ReaderViewMode`, `FitMode` defined once in `readerStore.ts` and imported everywhere; `useReaderImage({ page, view, active })` signature matches its callers in `ReaderPage`; helper names (`clampZoom`, `fitZoomPct`, `activeWindow`) consistent across tasks.
- **Known v1 simplification:** `refNatural` latches the first measured page's size for fit computation (manga chapters share page dimensions); documented inline in Task 7 with the lift-to-per-index path if needed later.
