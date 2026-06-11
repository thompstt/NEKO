# Reader Mode — Design

**Date:** 2026-06-10
**Status:** Approved (pre-implementation)
**Component:** `neko-web` (web client only; no server changes)

## 1. Summary

An immersive, distraction-free **reader mode** for reading a translated chapter
end to end. It is a stripped-down variant of `WorkspaceView`: the editing rails
disappear, the UI goes dark, and the page takes the full viewport. All chrome
(header, options, pages bar) is hidden by default and reveals on edge hover.
Reader mode reads the chapter's finished pages as flat images — it does no
editing and triggers no pipeline work.

```
detect → ocr → translate → inpaint → render → [Reader Mode reads the render artifact]
```

## 2. Goals / Non-goals

**Goals**
- Full-viewport, dark, immersive reading of a chapter's pages.
- Two reading flows: continuous vertical scroll and one-page-at-a-time (paged).
- View the finished translated page or the original raw scan.
- Auto-hiding chrome that reveals on edge hover and stays out of the way.
- Compact reader options: scroll mode, view, fit mode, jump-to-page, editable
  zoom percentage.
- Smooth scrolling even for long chapters (lazy image loading).

**Non-goals**
- No editing (regions, OCR, translation, styling) — that stays in the workspace.
- No pipeline triggering from reader mode.
- No server changes — reader mode consumes existing artifacts/endpoints.
- No Konva/canvas compositing — flat images only.

## 3. Approach

**Chosen: standalone `ReaderView` with flat images.** Render each chapter page
as a plain `<img>` — the server `render` artifact for the translated view, the
original IndexedDB blob for the raw view. Lightweight, decoupled from the editing
machinery, and scrolls smoothly with lazy loading.

**Rejected:**
- *Reuse the workspace `Canvas` read-only* — a Konva stage per visible page is
  heavy and needs virtualization; unnecessary because the `render` artifact
  already bakes in saved edits (`scheduler.py` feeds render `cleaned_image or
  image` plus translated text + `text_overrides`).
- *New server composite endpoint* — the `render` artifact is already a complete,
  flat, display-ready PNG.

### Why the `render` artifact is display-ready
`NekoRenderer.render()` opens its base image (the inpainted page when available),
draws the translated text + overrides directly onto it, and returns a single PNG.
The scheduler passes `session.cleaned_image or session.image`. So
`GET /pages/:id/artifacts/render` is the canonical "finished page."

## 4. Architecture & routing

- **Route:** `/reader/:pageId` (mirrors `/workspace/:pageId`), added to the
  `<Routes>` in `App.tsx`.
- **Entry point:** a **"Read"** control rendered by `WorkspaceView` into the
  `DeskHeader` `right` slot (the existing `right?: React.ReactNode` prop),
  navigating to `/reader/<current pageId>`. (Workspace-only entry for v1.)
- **Chapter derivation:** `ReaderView` looks up the chapter from `pageId` via the
  same IndexedDB query `WorkspaceView` uses
  (`db.getAllFromIndex("pages", "by-pageId", pageId)`), then loads all pages in
  that chapter (`by-chapter` index) sorted by `sortOrder`, and starts at the
  entry page.
- **Exit:** `Esc` key or the header close button → `navigate(-1)` (returns to the
  workspace the user came from).

### New files
| File | Responsibility |
|---|---|
| `views/ReaderView.tsx` | Route shell: page-list load, chrome orchestration (edge detection), keyboard handling, scroll/paged switch. |
| `stores/readerStore.ts` | Persisted UI prefs: `scrollMode`, `view`, `fitMode`, `zoomPct`. |
| `components/reader/ReaderHeader.tsx` | Top-edge chrome: `✕ exit`, chapter title, `N / total`. |
| `components/reader/ReaderOptions.tsx` | Compact options panel (bottom cluster, above the pages bar). |
| `components/reader/ReaderPagesBar.tsx` | Bottom-edge chrome: horizontal thumbnail strip + jump-to-page input. |
| `components/reader/ReaderPage.tsx` | One page's `<img>` with fit/zoom transform + lazy image resolution + placeholder. |
| `hooks/useReaderImage.ts` | Resolve a page → object URL (translated→render artifact w/ original fallback; original→IndexedDB blob); lifecycle cleanup. |

### Modified files
| File | Change |
|---|---|
| `App.tsx` | Add `/reader/:pageId` route. |
| `views/WorkspaceView.tsx` | Render the "Read" entry control into the existing `DeskHeader` `right` slot. (`DeskHeader` itself unchanged.) |

## 5. Reading surface

### 5.1 Scroll modes (persisted; toggle in options)
- **Continuous:** a vertical scrollable column of all chapter pages, centered,
  with a gap between pages. Native scroll. The header page-counter (`N / total`)
  tracks the page nearest viewport center via an `IntersectionObserver`.
- **Paged:** one page centered and fit to the viewport. Advance via `↑/↓`,
  `←/→`, `PageUp`/`PageDown`, `Space`, click-zones (left/right thirds of the
  page), or a scroll-tick. Page counter is the current index.

### 5.2 View toggle (persisted)
- **Translated** (default): the `render` artifact; falls back per-page to the
  original when render is incomplete (see §6).
- **Original**: the raw scan from IndexedDB (`originalBlob`).

### 5.3 Zoom & fit
- `fitMode` ∈ {`fit-height`, `fit-width`, `actual`} sets the **baseline** display
  width for a page; the editable **zoom %** multiplies it.
- `100%` = the page's natural pixel size (i.e. `actual`). Choosing a fit preset
  recomputes `zoomPct` so the field always shows the *effective* zoom relative to
  natural size.
- Zoom applies **uniformly to all pages** (column width in continuous; page size
  in paged).
- Controls: `Ctrl/Cmd` + `+` / `-` / `0` (`0` = fit), `Ctrl`+wheel, and the
  editable % field (type + Enter sets it explicitly). Clamp **10%–800%**.
- Toggling view or fit **anchors scroll position** on the current page (re-center
  after the change).

## 6. Image loading, performance & fallback

- **Lazy resolution:** `useReaderImage` resolves object URLs only for pages near
  the viewport:
  - *continuous*: a windowing margin of ±2–3 pages (via `IntersectionObserver`).
  - *paged*: current page ±1 (prefetch neighbor).
  - Object URLs are **revoked** when a page leaves the window, so a 200-page
    chapter never holds 200 blobs at once.
- **Per-page fallback:** translated view requests
  `api.getArtifactBlob(pageId, "render")`; if that page's render isn't complete
  (or fetch 404s), it silently falls back to the original blob and shows a subtle
  "untranslated" badge on that page. Original view always uses the IndexedDB
  blob.
- **Placeholders:** a dim shimmer box at the page's known aspect ratio while its
  image loads (aspect from page metadata so layout doesn't jump). `EmptyState`
  when the chapter has no pages.
- **Render-completion knowledge:** per-page `completedStages` is fetched the same
  way `PageStrip` does (`api.getPage(pageId)`), to decide translated-vs-fallback
  up front and drive the badge.

## 7. Auto-hiding chrome

- **Default:** all chrome hidden over a dark backdrop (`bg-ink`/near-black);
  page uses the full viewport.
- **Edge-zone reveal** via a global `pointermove` listener tracking cursor
  position:
  - within ~64px of the **top** → `ReaderHeader` slides down (translate-y +
    fade, ~150ms).
  - within ~120px of the **bottom** → the bottom cluster slides up:
    `ReaderOptions` stacked **above** `ReaderPagesBar`.
  - a revealed bar stays open while the cursor is over it (hovering counts as
    in-zone), so controls/thumbnails are clickable without retracting.

```
cursor near TOP edge:          cursor near BOTTOM edge:
▁▁ ✕  Chapter · 12/40 ▁▁       │        page         │
│                     │       ┌─────────────────────┐
│        page         │       │ ⇅scroll 訳/原 fit 120%│ ← options (compact)
│                     │       ├─────────────────────┤
│                     │       │ ▢▢▢▢▣▢▢▢  [jump: __] │ ← pages bar
                              └─────────────────────┘
```

- **Header** (top): `✕ exit` · chapter title · `N / total`.
- **Options panel** (bottom, above pages bar): scroll-mode toggle, view toggle
  (訳/原), fit-mode segmented control, editable zoom-% field.
- **Pages bar** (bottom): horizontal thumbnail strip (reuse `PageThumb`, current
  page highlighted, click to jump) + jump-to-page number input.

## 8. State

`readerStore` (zustand, persisted to `localStorage` so prefs stick across
sessions):
```ts
interface ReaderState {
  scrollMode: "continuous" | "paged";
  view: "translated" | "original";
  fitMode: "fit-height" | "fit-width" | "actual";
  zoomPct: number; // 10–800
  // setters…
}
```
Chrome visibility (which edges are revealed) is **local component state** in
`ReaderView`, driven by pointer position — not persisted, not in the store.

## 9. Testing

- **`readerStore`** unit tests: toggles, zoom clamp (10–800), fit↔zoom%
  recompute.
- **`useReaderImage`**: render-complete → render artifact; render-incomplete →
  original fallback; URL revoke on unmount (mock `api`, `libraryDb`,
  `URL.createObjectURL`).
- **`ReaderView`** interaction tests: edge-zone reveal/hide, `Esc` exits, paged
  keyboard nav advances, jump-to-page scrolls to target. (vitest + Testing
  Library, matching existing `__tests__` patterns.)

## 10. Invariants honored

- **Index alignment** is untouched — reader mode reads whole-page artifacts, not
  per-region data.
- **No server changes**; consumes existing `/pages/:id/artifacts/render`,
  `/pages/:id` (completedStages), and IndexedDB blobs.
- **camelCase client / snake_case server** boundary unaffected (all reads go
  through the existing `api` client).
