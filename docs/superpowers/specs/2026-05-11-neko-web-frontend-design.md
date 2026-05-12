# Neko Web Frontend Design

Browser-based frontend for neko-server, achieving feature parity with the existing Swift macOS app.

## Architecture

- **React 19 + TypeScript** SPA, built with **Vite**
- Served as static files by the neko-server (FastAPI `StaticFiles` mount)
- Lives in `neko-web/` at the repo root
- During development, Vite dev server proxies `/api/*` to FastAPI

### Tech Stack

| Concern             | Choice           | Rationale                                                    |
|----------------------|------------------|--------------------------------------------------------------|
| UI framework         | React 19         | Component model, ecosystem, familiarity                      |
| Language             | TypeScript       | Type safety across API boundary                              |
| Build tool           | Vite             | Fast HMR, simple config                                      |
| Canvas/image editor  | react-konva      | Zoom, pan, shapes, images without raw Canvas API             |
| Server state         | TanStack Query   | Caching, refetch, retry (handles 202 backoff)                |
| Client state         | Zustand          | Lightweight, no boilerplate                                  |
| Routing              | React Router 7   | Client-side routing for Library / Workspace / Settings views |
| Styling              | Tailwind CSS     | Utility-first, fast iteration                                |
| Local persistence    | IndexedDB (idb)  | Library structure stored client-side                         |

### Directory Structure

```
neko-web/
├── src/
│   ├── api/
│   │   ├── client.ts          # Typed REST client (all endpoints)
│   │   ├── types.ts           # Request/response types matching server models
│   │   └── eventStream.ts     # SSE client with auto-reconnect
│   ├── stores/
│   │   ├── workspaceStore.ts  # Canvas state, selections, zoom/pan
│   │   ├── pipelineStore.ts   # Pipeline stage states, SSE-driven updates
│   │   └── eventStore.ts      # SSE event dispatch hub
│   ├── db/
│   │   └── libraryDb.ts       # IndexedDB wrapper for series/chapters/pages
│   ├── views/
│   │   ├── LibraryView.tsx
│   │   ├── WorkspaceView.tsx
│   │   └── SettingsView.tsx
│   ├── components/
│   │   ├── library/
│   │   │   ├── SeriesList.tsx
│   │   │   ├── ChapterList.tsx
│   │   │   ├── PageGrid.tsx
│   │   │   └── LibraryDialogs.tsx
│   │   ├── workspace/
│   │   │   ├── Canvas.tsx
│   │   │   ├── RegionOverlay.tsx
│   │   │   ├── RegionEditor.tsx
│   │   │   ├── PipelineToolbar.tsx
│   │   │   ├── PageListSidebar.tsx
│   │   │   └── DetectionTuningPanel.tsx
│   │   ├── settings/
│   │   │   ├── ServerTab.tsx
│   │   │   └── ModelsTab.tsx
│   │   └── shared/
│   │       ├── NavBar.tsx
│   │       ├── Toast.tsx
│   │       └── ConnectionStatus.tsx
│   ├── App.tsx
│   └── main.tsx
├── public/
├── index.html
├── package.json
├── tsconfig.json
├── vite.config.ts
└── tailwind.config.ts
```

## Server-Side Change: API Prefix

Current server endpoints live at the root (`/pages`, `/config`, `/events`, `/health`). To avoid collisions with static file serving, all API routes move under an `/api` prefix:

- `/pages/*` → `/api/pages/*`
- `/config/*` → `/api/config/*`
- `/events` → `/api/events`
- `/health` → `/api/health`

The Swift macOS client's `ServerConnection` base URL must be updated to append `/api`. During the transition, the server mounts API routers at both the old root paths and the new `/api` prefix so the Swift client continues to work until updated.

FastAPI mounts:
- `app.mount("/", StaticFiles(directory="neko-web/dist", html=True))` — serves the SPA
- API routers registered under `/api` prefix

## Views

### Library View (`/`)

Default landing page. Two-panel layout:

- **Left sidebar**: list of Series, each expandable to show Chapters
- **Main area**: grid of Page thumbnails for the selected chapter

Actions:
- Create, edit, delete series and chapters (modal dialogs)
- Upload pages via drag-and-drop or file picker (POST `/api/pages` with `multipart/form-data`)
- Click a page thumbnail to navigate to `/workspace/:pageId`
- Cover image thumbnails displayed in the grid

All library data (series/chapter/page hierarchy) stored in IndexedDB. Server pages are referenced by `pageId`.

### Workspace View (`/workspace/:pageId`)

Three-panel layout:

- **Left**: page list sidebar — thumbnails of pages in the current chapter, click to switch
- **Center**: canvas (image + overlays) with pipeline toolbar above it
- **Right**: detection tuning panel — region type filters, confidence threshold sliders

### Settings View (`/settings`)

Two tabs:

- **Server**: server URL, auth token (stored in `localStorage`)
- **Models**: list models grouped by pipeline stage, with status indicators. Download, delete cache, cancel download buttons. Download progress bars driven by SSE events.

## Canvas & Region Editing

Built with react-konva. Two layers on a `Stage` component:

### Image Layer
- Displays the page image (original or processed result)
- Zoom via scroll wheel, pan via click-drag on empty space
- Fit-to-viewport on load, reset-zoom button available

### Overlay Layer
- Regions drawn as polygons (`contour_points`) or rectangle fallback (`bounding_box`)
- Color-coded by region type:
  - Blue solid: bubble
  - Orange dashed: caption
  - Green solid: SFX
- Selected region: highlighted border + resize handles
- Hover tooltip: shows OCR text and translation

### Region Editing
- Click a region to select → opens edit panel (right side or popover) with:
  - Region type dropdown (bubble / caption / SFX)
  - OCR text field (editable)
  - Translated text field (editable)
  - Font hints: color pickers, font size, line spacing, direction (horizontal/vertical)
  - Delete button
- Edits saved via `PUT /api/pages/{pageId}/regions`

### Draw Mode
- Toggle "Draw" button in toolbar
- Click-drag on canvas creates a new rectangular region (default type: bubble)
- New region appears in edit panel for configuration

### Mask Overlay
- Fetched from `/api/pages/{pageId}/mask` as PNG
- Rendered as semi-transparent red layer
- Visibility togglable via toolbar button

### Image Toggle
- Button to swap between original upload and rendered result

## Pipeline Toolbar

Horizontal bar above the canvas. Five stage buttons in order:

**Detect → OCR → Translate → Inpaint → Render**

Plus: **Run All** and **Export** buttons.

### Button States
- **Completed**: muted/grayed with checkmark
- **Running**: colored with spinner
- **Pending**: normal styling, clickable only if prerequisites are complete (OCR requires Detect, etc.)

### Behavior
- Click a button → POST to `/api/pages/{pageId}/{stage}`
- On 202 response: button shows "Loading model..." state, TanStack Query retries with backoff
- SSE events (`stage_progress`, `stage_completed`) update button states in real time
- Run All → POST `/api/pages/{pageId}/run-all`, buttons update progressively via SSE
- Export → downloads render artifact as PNG via browser `<a download>`
- Errors shown as toast/banner below toolbar

## Server Communication

### REST Client
- Typed API client module (`src/api/client.ts`) with functions for every endpoint
- All types in `src/api/types.ts` matching server Pydantic models
- TanStack Query wraps all calls: caching, background refetch, loading/error states
- 202 responses trigger automatic retry with exponential backoff

### SSE (Server-Sent Events)
- `EventStream` class connecting to `/api/events` (global) or `/api/events/{pageId}` (scoped)
- Uses browser-native `EventSource` API
- Auto-reconnect with exponential backoff (1s → 30s max)
- Events dispatched into Zustand stores:
  - `stage_progress` / `stage_completed` → pipeline button states
  - `model_download_progress` → download progress bars in Settings
  - `model_loaded` / `model_load_error` → trigger query retry or show error

### Image Uploads
- `FormData` with file, POST to `/api/pages`
- Drag-and-drop in Library view builds FormData automatically

### Artifact Fetching
- Image artifacts (inpaint, render, mask): fetched as blobs → object URLs for canvas
- JSON artifacts (detection, OCR, translation): fetched as typed objects

## Library Persistence

Client-side only, using IndexedDB via the `idb` library:

- **Series**: `{ id, title, coverImageBlob, createdAt }`
- **Chapters**: `{ id, seriesId, title, sortOrder, createdAt }`
- **Pages**: `{ id, chapterId, pageId (server), thumbnailBlob, sortOrder }`

The server handles session persistence (`/api/pages/{pageId}/save` and `/api/pages/load`). The library is a client-side organizational layer that maps local hierarchy to server page IDs.

Import/export of the library as a JSON file for backup.
