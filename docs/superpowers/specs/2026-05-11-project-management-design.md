# Project Management — Design Spec

## Overview

Introduce a project-management layer to NEKO so users can organize their work
into Series and Chapters, switch between them, and delete pages, chapters, or
whole series cleanly. Today the app has a single global workspace — every page
imported lives in one flat list. After this change, the app gains a Library
window that lists all Series → Chapters, a Welcome window at launch, and a
Workspace window that operates on one Chapter at a time.

### Goals

- Users can create, rename, edit, and delete **Series** and **Chapters**.
- Users can **resume** any previously-opened chapter from the Library or the
  Welcome screen.
- Users can **delete** individual pages from a chapter (right-click → Delete).
- Users can **reorder** pages within a chapter via drag.
- Deletion cascades from the user's intent through to server state and the
  local cache — no orphaned files or sessions are left behind on intentional
  delete.
- The server stays flat (page-keyed sessions); all hierarchy lives in the
  client.
- Existing resume-on-restart behavior continues to work, scoped to whichever
  chapter the user has open.

### Non-Goals

- Server-side knowledge of series or chapters. The server keeps its current
  `~/.neko/sessions/<page_id>/` layout and API surface.
- Multi-window editing of two chapters at once.
- Cross-machine library sync. Library is a single-machine concept.
- Soft-delete / trash / archive features. Delete is permanent (with a
  confirmation dialog).
- Importing existing on-disk manga libraries from external tools.
- Series-level pipeline configuration enforcement — language fields are
  metadata only in v1; the pipeline does not yet read them.

## Design Principles

1. **Library is a thin layer above Workspace.** A Chapter is a Workspace.
   `WorkspaceStore` keeps its current shape and gets a chapter-scoped root URL
   injected. All existing pipeline, SSE, and reconcile logic continues to work
   unchanged.
2. **Server is intentionally unaware.** No new server endpoints, no new server
   data model. The client tracks which `page_id`s belong to which chapter.
3. **Atomic writes everywhere.** Same write-temp-then-rename pattern already
   used by `WorkspaceStore`. Crash mid-write leaves previous state intact.
4. **Cascade by default.** Deleting a chapter or series deletes its pages
   (locally and on the server). The user's intent is "make this go away."
5. **Best-effort cascade on errors.** A server DELETE failure during a
   chapter-level cascade is logged and the local delete proceeds. A
   server DELETE failure when deleting a *single page* from inside the
   Workspace is surfaced and the local file is kept (the user can retry).

## Data Model

### Swift types

```swift
struct Series: Codable, Identifiable {
    let id: UUID                    // also the directory name
    var name: String
    var author: String?
    var notes: String?
    var sourceLanguage: String      // ISO code, default "ja"
    var targetLanguage: String      // ISO code, default "en"
    var createdAt: Date
    var updatedAt: Date
}

struct Chapter: Codable, Identifiable {
    let id: UUID                    // also the directory name
    let seriesId: UUID
    var number: Double              // sortable (1.5 allowed for specials)
    var title: String?
    var sourceLanguage: String?     // nil = inherit from series
    var targetLanguage: String?
    var createdAt: Date
    var updatedAt: Date
    var pageIds: [String]           // canonical page order (server page ids).
                                    // Drag-reorder mutates this; WorkspaceStore
                                    // manifest order is rederived from it.
}
```

### Canonical sources

- **`Chapter.pageIds`** is canonical for page ordering. The existing
  `WorkspaceStore` manifest also records a per-page `order: Int` — after this
  change, that field is recomputed from `pageIds` whenever the chapter is
  persisted, so the two stay in sync without an extra source of truth.
- **`series.json` / `chapter.json`** are canonical for series/chapter
  metadata. `library.json` and `chapters.json` are derived summaries
  refreshed on every write.

Derived (not stored):
- `Chapter.pageCount = pageIds.count`
- `Chapter.coverPageId = pageIds.first`
- `Series.chapterIds`, `Series.coverChapterId` — read from `chapters.json`

### On-disk layout

```
~/Library/Application Support/NEKO/
  library/
    library.json                       # { version, series: [SeriesSummary] }
    <seriesId>/
      series.json                      # full Series struct
      chapters.json                    # [ChapterSummary] for fast list rendering
      <chapterId>/
        chapter.json                   # full Chapter struct (incl. pageIds order)
        workspace.json                 # existing WorkspaceStore manifest, scoped here
        pages/
          <serverPageId>/
            original.png
            detect.json
            ocr.json
            translate.json
            inpaint.png
            render.png
```

`library.json` schema:

```json
{
  "version": 1,
  "series": [
    { "id": "<uuid>", "name": "Berserk", "chapterCount": 12, "updatedAt": "<iso8601>" }
  ]
}
```

`chapters.json` schema (per-series):

```json
{
  "version": 1,
  "chapters": [
    { "id": "<uuid>", "number": 1.0, "title": "The Black Swordsman", "pageCount": 22 }
  ]
}
```

The summary files are denormalized for fast load — the source of truth for a
series is its `series.json`, and for a chapter is its `chapter.json`. Summary
files are rewritten whenever the underlying record changes.

### UserDefaults

- `lastOpenedChapter` — `{seriesId: UUID, chapterId: UUID}`. Read by the
  Welcome screen to populate the Resume button. Cleared if either directory
  no longer exists.

### Migration

On first launch after this ships:

1. If `…/NEKO/workspace/` exists, rename it to
   `…/NEKO/workspace.bak.<ISO8601-timestamp>/`. The user can recover manually
   from this directory if needed; the app does not surface it.
2. Create `…/NEKO/library/` if missing.
3. Library starts empty. The user creates their first Series / Chapter from
   the Welcome screen.

No automatic re-homing of old pages into a synthetic "Imported" chapter — the
old workspace is preserved in a backup folder but is not visible in the new
library.

## Server Changes

**None.**

The client uses these existing endpoints:

- `POST /pages` — upload (already used).
- `GET /pages/{id}` — page metadata (already used by reconcile).
- `DELETE /pages/{id}` — delete a session (already exists; not previously
  called from the client).
- `GET /pages/{id}/artifacts/{stage}` — artifact fetch (already used).
- `PUT /pages/{id}/regions` — manual region updates (already used).

`DELETE /pages/{id}` returns 204 on success, 404 if missing. The client
treats 404 as success in cascade paths (the goal state is "gone").

## Client Changes

### 1. New `LibraryStore` service

File: `NEKO/NEKO/Services/LibraryStore.swift` (~250 LoC).

Owns the `library/` directory tree. All writes are atomic via the existing
`writeAtomic` pattern.

```swift
final class LibraryStore {
    init(rootURL: URL? = nil) throws    // defaults to App Support/NEKO/library

    // Series
    func listSeries() throws -> [Series]
    func getSeries(_ id: UUID) throws -> Series
    func createSeries(name: String, author: String?, notes: String?,
                      sourceLanguage: String, targetLanguage: String) throws -> Series
    func updateSeries(_ series: Series) throws
    func deleteSeries(_ seriesId: UUID) throws  // removes directory; library.json rewrite

    // Chapters
    func listChapters(in seriesId: UUID) throws -> [Chapter]
    func getChapter(_ id: UUID, in seriesId: UUID) throws -> Chapter
    func createChapter(in seriesId: UUID, number: Double, title: String?) throws -> Chapter
    func updateChapter(_ chapter: Chapter) throws
    func deleteChapter(_ chapterId: UUID, in seriesId: UUID) throws

    // Page-bag access (used for cascade)
    func serverPageIds(chapterId: UUID, in seriesId: UUID) throws -> [String]

    // Directory URL — used to scope a WorkspaceStore
    func chapterURL(seriesId: UUID, chapterId: UUID) -> URL

    // Cover thumbnails (best-effort PNG read from first page)
    func coverImage(forChapter chapterId: UUID, in seriesId: UUID) -> CGImage?
    func coverImage(forSeries seriesId: UUID) -> CGImage?
}
```

`deleteSeries` and `deleteChapter` remove the directory subtree and rewrite
the summary files. They do *not* call the server — cascade-to-server is the
ViewModel's job (the store is purely on-disk).

### 2. `WorkspaceStore` additions

File: `NEKO/NEKO/Services/WorkspaceStore.swift` (~40 LoC delta).

The existing `init(rootURL:)` parameter already supports chapter scoping — no
signature changes. Add:

- `removeAllPages() throws` — clears the manifest and removes every page
  subdirectory. Used as a faster alternative to deleting per-page when the
  whole chapter is being removed.
- `serverPageIds() -> [String]` — returns the page ids in the manifest. Used
  for cascade-to-server.

`removePage(_:)` already exists.

### 3. New `LibraryViewModel`

File: `NEKO/NEKO/ViewModels/LibraryViewModel.swift` (~250 LoC).

```swift
@Observable final class LibraryViewModel {
    var series: [Series] = []
    var chaptersBySeriesId: [UUID: [Chapter]] = [:]
    var selectedSeriesId: UUID?
    var errorMessage: String?

    let store: LibraryStore
    let client: NEKOClient

    func load()
    func createSeries(name: String, ...) throws -> Series
    func renameSeries(_ id: UUID, to name: String) throws
    func updateSeriesMetadata(_ series: Series) throws
    func deleteSeries(_ id: UUID) async         // cascade

    func loadChapters(for seriesId: UUID)
    func createChapter(in seriesId: UUID, number: Double, title: String?) throws -> Chapter
    func updateChapter(_ chapter: Chapter) throws
    func deleteChapter(_ id: UUID, in seriesId: UUID) async   // cascade

    func openChapter(_ id: UUID, in seriesId: UUID) throws -> ChapterHandle
}

struct ChapterHandle {
    let chapter: Chapter
    let workspaceStore: WorkspaceStore   // scoped to chapterURL
}
```

`deleteSeries` and `deleteChapter` are `async` because they call
`client.deletePage(_:)` once per page (best-effort, errors logged) before
removing the on-disk subtree.

### 4. `WorkspaceViewModel` changes

File: `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift` (~80 LoC delta).

- Add `var chapter: Chapter` so the toolbar can show the chapter name and so
  reorders / imports can persist `pageIds`.
- `init` gains a `libraryStore: LibraryStore` parameter (alongside the existing
  `WorkspaceStore`) so it can persist chapter updates.
- `importImages(...)` appends each new `serverPageId` to `chapter.pageIds` and
  calls `libraryStore.updateChapter(chapter)` after each successful upload.
- New `deletePage(at index: Int) async` — removes from `pages`, calls
  `client.deletePage(serverPageId)`, calls `workspaceStore.removePage(...)`,
  removes from `chapter.pageIds`, persists chapter, adjusts selection.
- New `reorderPages(from: IndexSet, to: Int)` — mutates `pages` and
  `chapter.pageIds` together, persists chapter.

### 5. `NEKOClient` addition

File: `NEKO/NEKO/Client/NEKOClient.swift` (~10 LoC delta).

Add `func deletePage(_ pageId: String) async throws` that issues
`DELETE /pages/{id}`. Treat 404 as success (goal state is "gone").

### 6. App scenes and routing

File: `NEKO/NEKO/NEKOApp.swift` (rewrite, ~80 LoC).

Three scenes:

- `WindowGroup("Welcome", id: "welcome")` — default; small, fixed size,
  shows `WelcomeView`. Closes when the user proceeds.
- `WindowGroup("Library", id: "library")` — `LibraryView`. Single instance
  enforced via `.handlesExternalEvents` / window ID.
- `WindowGroup("Workspace", id: "workspace", for: ChapterHandle.self)` —
  `MainWorkspaceView`. Opened with a `ChapterHandle`. Single instance.

A small `AppRouter` (`@Observable`) holds the currently-open chapter and
exposes `openWelcome()`, `openLibrary()`, `openChapter(handle)`, `closeChapter()`.
SwiftUI `@Environment(\.openWindow)` and `dismissWindow` drive the actual
window lifecycle.

### 7. New views

- `WelcomeView` (`Views/WelcomeView.swift`, ~120 LoC) — fixed-size panel with
  three buttons (New Chapter, Open Library, Resume `<last>`). The Resume
  button is hidden when `lastOpenedChapter` is missing or the referenced
  chapter no longer exists.
- `LibraryView` (`Views/LibraryView.swift`, ~250 LoC) — split view: series
  sidebar with "+ New Series" and right-click rename/edit/delete; chapter
  grid for the selected series, with thumbnails generated from
  `LibraryStore.coverImage`. Double-click a chapter to open Workspace.
- `NewSeriesSheet`, `NewChapterSheet`, `EditMetadataSheet` (combined in
  `Views/LibrarySheets.swift`, ~200 LoC) — modal sheets for create/edit
  operations.
- `PageListSidebar` additions (`Views/PageListSidebar.swift`, ~40 LoC
  delta) — right-click context menu with **Delete Page** (with confirmation)
  and drag-to-reorder via `.onMove` on the LazyVStack.

### 8. First-launch migration

Run once on app startup (before any view appears):

1. If `…/NEKO/workspace/` exists and `…/NEKO/library/` does not exist (or is
   empty), rename `workspace/` to `workspace.bak.<ISO8601-timestamp>/`.
2. Ensure `…/NEKO/library/` exists.
3. Set a UserDefaults flag `migrationV1Completed = true` to avoid re-running.

The migration is implemented as a small free function called from
`NEKOApp.init` or an `@main` startup hook before scenes are constructed.

## UI Specification

### Welcome window (~360×260, fixed size, non-resizable)

```
┌───────────────────────────────────┐
│              NEKO                 │
│      Manga translation studio     │
│                                   │
│   [  + New Chapter…           ]   │
│   [  📚 Open Library          ]   │
│   [  ↻ Resume "Ch 23 — …"     ]   │  ← hidden if no last chapter
│                                   │
└───────────────────────────────────┘
```

- **+ New Chapter…** opens a sheet: Series dropdown (with "+ New Series…"
  inline), chapter number (numeric, default = max existing + 1), optional
  title. On Create → opens Workspace window with the new chapter and closes
  Welcome.
- **📚 Open Library** opens the Library window and closes Welcome.
- **↻ Resume "<title>"** reads `lastOpenedChapter` from UserDefaults and
  opens Workspace directly. Hidden if missing or stale.

### Library window (~960×620, resizable, single instance)

```
┌─ NEKO Library ───────────────────────────────────────────────────┐
│ ┌────────────────────┐  ┌─────────────────────────────────────┐  │
│ │ Series             │  │  Series: Berserk            ✎  ⓘ   │  │
│ │  + New Series      │  │  Author: Kentaro Miura              │  │
│ │ ────────────────── │  │  ja → en                            │  │
│ │ ▸ Berserk    (12)  │  │ ─────────────────────────────────── │  │
│ │ ▸ Vagabond    (3)  │  │  Chapters                  + New    │  │
│ │ ▸ Vinland Saga(7)  │  │ ┌─────┐ ┌─────┐ ┌─────┐ ┌─────┐    │  │
│ │                    │  │ │cover│ │cover│ │cover│ │cover│    │  │
│ │                    │  │ │ Ch1 │ │ Ch2 │ │ Ch3 │ │ Ch4 │    │  │
│ │                    │  │ │ 22p │ │ 19p │ │ 24p │ │ 18p │    │  │
│ │                    │  │ └─────┘ └─────┘ └─────┘ └─────┘    │  │
│ └────────────────────┘  └─────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────────────┘
```

- **Sidebar:** series list, each row shows name + chapter count. Right-click →
  Rename / Edit Metadata… / Delete Series (with confirm).
- **Detail header:** series metadata (name, author, language pair), inline
  edit via ✎; ⓘ opens the EditMetadataSheet.
- **Chapter grid:** thumbnails (cover = first page), chapter number, title,
  page count. Double-click → opens Workspace. Right-click → Rename / Edit
  Metadata… / Delete Chapter (with confirm).
- **+ New buttons** open the respective create sheets.

### Workspace window (existing, with additions)

- Toolbar shows the chapter title at the left edge and a **Back to Library**
  button (closes Workspace, opens Library).
- `PageListSidebar` gains:
  - Right-click context menu per thumbnail: **Delete Page** (confirm dialog).
  - Drag-to-reorder via `.onMove`.
  - Selection moves to the next page after deletion, or clears if last.
- The `+` import button continues to work; new pages are appended to the
  currently-open chapter.

### Confirmation dialogs

- **Delete page:** *"Delete this page? This will permanently remove the page
  and its translations. This cannot be undone."* — primary destructive
  button, Cancel.
- **Delete chapter:** *"Delete chapter 'Ch 3 — Title'? This will permanently
  remove 24 pages and their translations. This cannot be undone."*
- **Delete series:** *"Delete series 'Berserk'? This will permanently remove
  12 chapters and 248 pages. This cannot be undone."*

## Data Flows

### Create chapter

```
User clicks "+ New" in Library or "+ New Chapter…" from Welcome
  → LibraryViewModel.createChapter(in: seriesId, number, title)
  → LibraryStore writes:
      library/<seriesId>/<chapterId>/chapter.json    (atomic)
      library/<seriesId>/<chapterId>/pages/          (mkdir)
      library/<seriesId>/chapters.json               (atomic, appended)
  → returns ChapterHandle { chapter, workspaceStore }
  → caller opens Workspace window with the handle
```

### Import pages into open chapter

```
User drops 5 files → WorkspaceViewModel.importImages(urls)
  → for each: POST /pages
            → MangaPage built locally
            → pages.append(page)
            → workspaceStore.upsertPage(page, order: pages.count-1)
            → chapter.pageIds.append(page.serverPageId)
            → libraryStore.updateChapter(chapter)
```

Failure on a single upload logs + continues. Partial successes remain.

### Delete page

```
User right-clicks page → Delete → confirm
  → WorkspaceViewModel.deletePage(at: index)
  → client.deletePage(serverPageId)
      → on 200 / 204 / 404: proceed
      → on network error: surface banner, abort local delete
  → workspaceStore.removePage(serverPageId)
  → chapter.pageIds.removeAll { $0 == serverPageId }
  → libraryStore.updateChapter(chapter)
  → pages.remove(at: index); fix selection
```

### Delete chapter (cascade)

```
User confirms delete on Ch 3 (24 pages)
  → LibraryViewModel.deleteChapter(chapterId, seriesId)
  → Read serverPageIds from chapter directory's workspace.json
  → For each id: client.deletePage(id)   (best-effort, errors logged)
  → LibraryStore.deleteChapter:
      rm -rf library/<seriesId>/<chapterId>/
      rewrite library/<seriesId>/chapters.json (atomic)
  → If Workspace had this chapter open: AppRouter.closeChapter()
```

### Delete series (cascade)

Same as chapter delete, applied to every chapter, then
`rm -rf library/<seriesId>/` and rewrite `library.json`.

### Launch / resume

```
NEKOApp launches → Welcome scene opens
  → onAppear: read UserDefaults["lastOpenedChapter"]
  → if both directories exist:
      Welcome shows Resume button enabled
    else:
      hide button; clear stale UserDefaults
  → user clicks Resume → AppRouter.openChapter(handle) → Welcome closes
  → user clicks New Chapter / Open Library → respective sheet/window
```

Existing reconcile-on-SSE-connect + resume-in-flight logic runs once the
Workspace's `WorkspaceViewModel` starts, unchanged.

### Switch chapters from Workspace

```
User clicks "Back to Library"
  → WorkspaceViewModel.stop() (existing — cancels SSE, etc.)
  → Workspace window closes; Library window comes forward (opens if closed)
  → User double-clicks another chapter
  → AppRouter.openChapter(handle) → fresh Workspace with new chapter
```

Only one Workspace window at a time. Opening a different chapter while one
is open first closes the open one.

## Error Handling

| Scenario | Behavior |
|---|---|
| `library.json` corrupt at startup | Back up to `library.json.bak.<ts>`, start with empty library. |
| `series.json` corrupt | Skip just that series; surface a warning row in the Library sidebar. |
| `chapters.json` corrupt | Reconstruct from the on-disk chapter directories; rewrite. |
| `chapter.json` corrupt | Skip the chapter in lists; preserve directory on disk; warn in UI. |
| `DELETE /pages/{id}` returns 404 | Treated as success. |
| `DELETE /pages/{id}` network error during chapter/series cascade | Logged; cascade continues; local delete completes. |
| `DELETE /pages/{id}` network error during single-page delete | Banner; local file kept; user retries. |
| Stale `lastOpenedChapter` | Hide Resume; clear key. |
| Two Workspace windows on same chapter | Prevented at router level; second `openChapter` returns the existing handle. |
| Atomic-write crash mid-write | Previous state intact; orphan `.tmp` cleaned up on next launch (same as existing `WorkspaceStore` behavior). |

## Testing

### Client (XCTest)

- `test_library_store_roundtrip` — create series + chapter + pages, recreate
  store, assert state.
- `test_chapter_scoped_workspace_store` — chapter A and chapter B store pages
  independently; deleting A leaves B untouched.
- `test_delete_chapter_cascades_pages` — mock client; assert one DELETE call
  per page, directory removed, chapters.json rewritten.
- `test_delete_chapter_continues_on_server_404` — server returns 404 for one
  page; cascade still completes.
- `test_delete_chapter_continues_on_network_error` — client throws; chapter
  delete still completes locally.
- `test_delete_page_aborts_on_network_error` — client throws; page remains in
  the chapter; banner is set on the view model.
- `test_delete_series_cascades` — same at series scope.
- `test_reorder_pages_persists` — reorder, recreate store, assert order is
  preserved in `chapter.pageIds`.
- `test_resume_last_skips_missing_chapter` — write a `lastOpenedChapter`
  pointing at a deleted chapter; the Welcome view's resume probe returns
  nil and the button is hidden.
- `test_corrupt_library_json_backs_up` — write malformed JSON; init creates
  a `.bak.<ts>` and the library loads empty.
- `test_migration_archives_old_workspace` — pre-place an old
  `…/NEKO/workspace/`; first launch moves it to `workspace.bak.<ts>/` and
  the library is empty.

### Server

No changes required. Existing tests continue to apply.

### Manual smoke tests

- Create series → create chapter → import 5 pages → run pipeline → close app
  → relaunch → Resume button is present → click it → land in the same
  chapter mid-pipeline.
- Create two series with overlapping chapter numbers; both render in Library
  independently.
- Delete a single page mid-pipeline → server session is gone
  (`ls ~/.neko/sessions/<id>` returns nothing) → no orphan in either store.
- Delete a series with 3 chapters and 50 pages → confirm dialog → all
  `~/.neko/sessions/<id>/` directories for those pages are gone.
- Pull network cable → delete a page → see banner; local file remains;
  retry with cable plugged → succeeds.
- Drag pages 1, 3, 5 to a new order → close app → relaunch → order
  is preserved.
- Right-click in Library → Delete Chapter → workspace window closes if it
  was showing that chapter.

## Migration / Compatibility

- Existing `…/NEKO/workspace/` is renamed to
  `…/NEKO/workspace.bak.<ISO8601>/` on first launch. No automatic
  re-homing; the user creates fresh chapters.
- Server-side `~/.neko/sessions/` is left as-is. Any pre-existing sessions
  there from the old workspace become orphans (no client references them).
  They are reclaimed only if the user manually deletes them or if a future
  "Clean orphaned server sessions" feature is added (not in scope here).
- No breaking API changes; the server is untouched.

## Deliverables

1. `LibraryStore` service with series/chapter CRUD, atomic writes, cover
   helpers, page-id accessors.
2. `LibraryViewModel` with @Observable state, series/chapter ops, cascade
   deletion.
3. `WorkspaceStore.removeAllPages()` and `serverPageIds()` additions.
4. `WorkspaceViewModel` gains `chapter`, `deletePage`, `reorderPages`;
   persists `chapter.pageIds` on import/reorder.
5. `NEKOClient.deletePage(_:)` calling `DELETE /pages/{id}`.
6. Three scenes in `NEKOApp` (Welcome, Library, Workspace) with `AppRouter`.
7. New views: `WelcomeView`, `LibraryView`, `NewSeriesSheet`,
   `NewChapterSheet`, `EditMetadataSheet`.
8. `PageListSidebar` gains right-click delete + drag-to-reorder.
9. First-launch migration that archives the old workspace.
10. Client unit tests as enumerated.
11. Manual smoke-test checklist verified.
