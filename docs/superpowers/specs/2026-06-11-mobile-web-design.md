# Mobile Web Support — Design

**Date:** 2026-06-11
**Status:** Approved

## Goal

Make the neko-web frontend usable from a phone. Mobile scope is deliberately
narrow: full **library management** (add/edit/delete series, chapters, and
pages; select pages; run pipeline on selected/all pages) and a **touch Reader**
for viewing pages. The Workspace (region editor) and Settings remain
desktop-only.

## Problem

The library structure (series, chapters, page ordering) lives in browser
IndexedDB (`neko-library` DB via `src/db/libraryDb.ts`) — it is **per-device**.
The server persists page sessions and images on disk and already serves
`/api/pages/{id}/image` and `/api/pages/{id}/thumbnail`, but has no concept of
series/chapters. A phone opening the site today sees an empty library.

Additionally, the UI is desktop-only: fixed wide paddings, hover-driven
interactions, and a Reader whose chrome reveal depends on `pointermove`
hover zones that don't exist on touch devices.

## Decisions (made with user)

1. **Library moves server-side** — new `/api/library` endpoints; both devices
   read/write the same library. (Rejected: sync-blob, independent per-device
   libraries.)
2. **Responsive views, not a separate mobile app** — same routes/components
   adapt via Tailwind breakpoints + behavior switches. (Rejected: parallel
   `Mobile*View` components.)
3. **Reader touch controls**: tap zones + swipe page turns + pinch zoom.
4. **Reading direction: LTR** — right tap / left swipe = next page, matching
   the existing `ArrowRight = next` desktop mapping.
5. **Storage: JSON document store** on the server (`~/.neko/library.json`),
   not SQLite. **Client data layer: react-query** (already a dependency),
   not a zustand mirror.

## Section 1 — Server: library store + API

### Data model

New Pydantic models (server-side):

- `SeriesRecord`: `id`, `name`, `author?`, `notes?`, `source_language`,
  `target_language`, `created_at`, `updated_at`
- `ChapterRecord`: `id`, `series_id`, `number`, `title?`, `created_at`,
  `updated_at`, `pages: list[ChapterPageRecord]`
- `ChapterPageRecord`: `page_id` (server session id), `gallery_index?: int`

**List order is page order** — replaces the client's `sortOrder` field.
`gallery_index` is preserved so gallery-download retries can re-insert into
the correct slot after renumbering (same semantics as the IndexedDB field).

### Storage

`LibraryStore` in `neko/runtime/library_store.py`:

- In-memory dict of series/chapters, loaded from `~/.neko/library.json` at
  startup (missing file → empty library).
- Write-through persistence on every mutation, guarded by an `asyncio.Lock`.
- Mirrors the existing pattern of file-based persistence used by sessions
  and config. Scale is a single user's personal library; no DB needed.

### Endpoints (`neko/api/library.py`)

| Method & path | Behavior |
|---|---|
| `GET /api/library` | Full tree `{series: [...], chapters: [...]}` in one response |
| `POST /api/library/series` | Create series |
| `PATCH /api/library/series/{id}` | Update name/author/notes/languages |
| `DELETE /api/library/series/{id}` | Cascade: delete chapters, page memberships, **and server page sessions** |
| `POST /api/library/chapters` | Create chapter |
| `PATCH /api/library/chapters/{id}` | Update number/title |
| `DELETE /api/library/chapters/{id}` | Cascade: delete page sessions |
| `POST /api/library/chapters/{id}/pages` | Register a page `{page_id, gallery_index?, index?}` (append or insert at `index`) |
| `PUT /api/library/chapters/{id}/pages` | Atomic full-list replace (reorder / renumber / retry-reinsert) |
| `DELETE /api/library/chapters/{id}/pages/{page_id}` | Remove membership **and** delete the page session |
| `POST /api/library/import` | Bulk idempotent upsert of the `exportLibrary()` JSON shape, for one-time migration |

Cascade deletes happen server-side (replacing the client's
`deletePageCascade.ts`); individual session-delete failures are logged and
skipped, not fatal.

### Events

Library mutations emit a `library_changed` event on the existing event bus /
SSE stream. Connected clients refetch on receipt, keeping a phone and desktop
open simultaneously in sync. No payload diffing — the tree is small enough to
refetch whole.

### SPA fallback

`neko/main.py` currently mounts `neko-web/dist` with `StaticFiles(html=True)`;
deep links like `/chapter/x` 404 on refresh. Add a catch-all fallback that
serves `index.html` for non-`/api` GET paths. (Matters on a phone, where the
app is reached via the server's LAN address.)

## Section 2 — Client: data layer + migration

### New modules

- `src/api/libraryClient.ts` — typed functions for the endpoints above.
- `src/hooks/useLibrary.ts` — react-query layer:
  - one `["library"]` query fetching the full tree, with derived selectors
    (series list sorted by `updatedAt`, chapters by series, pages by chapter)
  - mutation helpers (`createSeries`, `updateSeries`, `deleteSeries`,
    `createChapter`, `updateChapter`, `deleteChapter`, `addPageToChapter`,
    `setChapterPages`, `deletePage`) that invalidate `["library"]`
  - `EventStream`'s `library_changed` event also invalidates `["library"]`

### Consumer migration

All `libraryDb` metadata consumers move to the hooks: `LibraryView`,
`SeriesShelf`, `ChapterCover`, `LibraryDialogs`, `ChapterView`, `ReaderView`,
`WorkspaceView`, `PageStrip`, `Canvas`, `PageThumb`, `useReaderImage`,
`useChapterExport`, `downloadStore`. `util/deletePageCascade.ts` is deleted —
the server cascades now.

Page imagery comes **only** from the server (`/image`, `/thumbnail`, artifact
endpoints — all exist already). The client stops storing `originalBlob` /
`thumbnailBlob`; `makeThumbnail` client-side generation is dropped (the server
already writes thumbnails via `_write_thumbnail`).

IndexedDB keeps only `glossary` and `pageFlags` stores (out of scope). The
`series`/`chapters`/`pages` stores stop being written but are not deleted —
they remain the migration source and a backup.

### One-time migration

On app mount: if `GET /api/library` returns an empty library **and** local
IndexedDB has series, automatically `POST /api/library/import` with the
existing `exportLibrary()` JSON, then refetch. Import is idempotent (upsert by
id), so a re-run is harmless.

### SeriesShelf data fan-out

SeriesShelf's per-page `api.getPage()` fan-out for stage aggregates stays
as-is in this project (it's a pre-existing pattern); only its metadata source
changes from IndexedDB to the library query.

## Section 3 — Mobile UI

Breakpoint: Tailwind `md` (768px). Layout adapts via responsive classes; the
few **behavior** switches (tile tap target, reader chrome mode) use a
`useMediaQuery("(max-width: 767px)")`-style hook plus pointer-type detection
for touch.

### Library view

- Paddings compress (`px-10` → `px-4` below `md`); title and stats stack
  vertically; the search input moves out of the header into a full-width row
  beneath it on small screens.
- `SeriesShelf` cover rows become horizontally scrollable strips
  (`overflow-x-auto`, snap) instead of `flex-wrap`.
- All dialogs (create/edit series & chapter, confirms) get
  width-constrained mobile sizing.

### Chapter view

- Toolbar condenses; on mobile the primary button is **"Read"** (opens the
  Reader at page 1) instead of "Open workspace". Upload / Run pages / Export
  become compact buttons that wrap.
- Page grid drops to `minmax(110px, 1fr)` below `md`.
- **Tapping a page tile on mobile opens the Reader at that page**; desktop
  keeps navigating to the Workspace.
- Select mode is unchanged: toggle via "Run pages", tap tiles to select,
  sticky bottom bar runs selected/all and shows batch progress (the existing
  bar is already a mobile-friendly pattern; it just gets compact spacing).
- Upload uses the existing `<input type="file">` — phones present the photo
  picker natively. Drag-and-drop remains desktop-only.

### Reader (touch)

- **Chrome**: on touch devices, a center tap toggles the header + bottom bar
  together (replacing the hover-zone reveal, which stays for mouse users).
- **Paged mode**:
  - Tap zones: right third = next, left third = previous, center = chrome
    toggle (LTR per decision 4).
  - Swipe: left swipe = next, right swipe = previous.
  - Pinch-to-zoom with two-finger scale and one-finger pan while zoomed;
    swipe page-turns are suppressed while zoomed past fit.
- **Continuous mode**: native vertical scroll at fit-width; no pinch in v1.
- Gesture math (tap-zone hit testing, swipe thresholds, pinch scale/pan
  clamping) lives in a pure `src/util/touchGestures.ts` module so it is
  unit-testable without DOM events.
- `ReaderOptions` / `ReaderPagesBar` get touch-sized hit targets (≥40px) and
  a horizontally scrollable thumbnail strip.

### Not adapted on mobile

Workspace and Settings routes still exist but are not entry points on small
screens (no buttons lead there). No redirect guards in v1.

## Error handling

- Library API errors surface through the existing toast store, same as today.
- `library_changed`-triggered refetches and mutation invalidations go through
  react-query's retry/stale machinery; the existing DisconnectBanner already
  covers server-unreachable.
- Import migration failure: non-fatal toast; the app continues with whatever
  the server returned (user can retry by reloading).
- Cascade deletes on the server skip-and-log individual session failures so a
  half-deleted chapter doesn't wedge the library.

## Testing

- **Server (pytest)**: `LibraryStore` unit tests (CRUD, ordering, insert-at,
  full-list replace, persistence round-trip); route tests including cascade
  deletes (sessions actually removed), import idempotency, and
  `library_changed` emission.
- **Client (vitest)**: `useLibrary` hooks against a mocked client; migration
  trigger logic (empty server + non-empty IndexedDB → import called once);
  `touchGestures` pure-function tests; updated view tests mocking the API
  instead of IndexedDB.

## Out of scope

- Mobile Workspace/Settings; offline support; glossary/pageFlags server
  migration; reading-direction toggle; pinch zoom in continuous mode;
  optimizing SeriesShelf's per-page detail fan-out.
