# Chapter from URL (hitomi.la download) — Design

**Date:** 2026-06-11
**Status:** Approved (pre-implementation)
**Components:** `neko-server` (new gallery source + router), `neko-web` (create dialog, download store, chapter view)

## 1. Summary

When creating a chapter, the user can paste a hitomi.la gallery link (or a bare
numeric gallery ID). The dialog previews the gallery (title, page count), the
chapter title pre-fills from the gallery title, and on Create the app downloads
every page image into the new chapter — tiles appearing live in `ChapterView`
as they land. Downloaded pages are indistinguishable from hand-uploaded ones;
the translation pipeline is not auto-run.

The browser cannot fetch these images itself (CORS + the required
`Referer: https://hitomi.la/` header are unavailable to browser JS), so all
upstream traffic goes through neko-server.

## 2. Goals / Non-goals

**Goals**
- Optional "Source URL" field in the existing `CreateChapterDialog`.
- Resolve-before-create preview: gallery title + page count, inline errors.
- Client-orchestrated download with live grid fill-in, progress banner,
  cancel, and retry of failed pages.
- Gallery page order preserved exactly.
- Small, well-bounded server surface: resolve metadata + fetch one image.

**Non-goals**
- No sites other than hitomi.la in v1 (the `sources/` package leaves room).
- No scraping of arbitrary webpages or direct-image URL lists.
- No server-side job state; closing the tab mid-download stops the download
  (already-downloaded pages are kept).
- No pipeline auto-run on downloaded pages.
- No concurrent chapter downloads (one active download at a time).

## 3. Approach

**Chosen: client-orchestrated, server does resolve + per-image fetch.**
The server gains two endpoints — resolve a gallery URL to metadata, and
"download image N of gallery G and create a page session from it." The client
loops over indices with bounded concurrency and reuses the existing
upload-page flow (IndexedDB record + `chapter.pageIds`). Chapters live only in
client IndexedDB, so the chapter-owning logic stays client-side; progress and
cancellation are plain client state (no SSE needed).

**Rejected:**
- *Server-orchestrated download job* — requires new server-side job state and
  client reconciliation, while the server has no chapter concept. More moving
  parts for little gain on a localhost app. (Trade-off accepted: no tab-close
  resilience.)
- *Pure proxy (server returns bytes, client re-uploads)* — each image makes
  three trips (upstream → server → client → server) for zero benefit over
  creating the session server-side in the same step.

### Reference implementation

The resolution flow is a Python port of how `node-hitomi` v9 (used by the
hitomi-reader app at `C:\Users\Thompson\Desktop\network`) does it:

1. Gallery metadata: `GET https://ltn.gold-usergeneratedcontent.net/galleries/{id}.js`
   → strip the `var galleryinfo = ` prefix → JSON with `title`, `japanese_title`,
   `language`, `files: [{hash, name, width, height, haswebp, hasavif}]`.
2. Subdomain routing: `GET https://ltn.gold-usergeneratedcontent.net/gg.js`
   → parse the `case N:` code set, the `o` flag, and the `b: '…'` path prefix.
3. Per-image URL: `hash_code = int(hash[-1] + hash[-3:-1], 16)`; subdomain is
   `w1`/`w2` chosen by the XNOR of `hash_code in code_set` and the `o` flag
   (logic copied verbatim from `node-hitomi/distribution/cjs/media.cjs:28-64`);
   URL = `https://{sub}.gold-usergeneratedcontent.net/{prefix}{hash_code}/{hash}.webp`.
4. Image fetch requires `Referer: https://hitomi.la/` (403 without it).

webp only — `haswebp` is always true upstream, and Pillow reads webp.

## 4. Server design

### New files
| File | Responsibility |
|---|---|
| `neko/sources/__init__.py` | New package for external content sources. |
| `neko/sources/hitomi.py` | URL parsing, gallery-info fetch (+cache), gg.js fetch/parse (+cache), image-URL construction, image download with retries. |
| `neko/api/gallery.py` | FastAPI router: `GET /gallery/resolve`, `POST /gallery/pages`. |

### Modified files
| File | Change |
|---|---|
| `neko/api/__init__.py` / app wiring | Register `gallery_router` alongside the existing routers. |

### `neko/sources/hitomi.py`
- `parse_gallery_url(url: str) -> int` — accepts full gallery URLs
  (`hitomi.la/<type>/<slug>-<id>.html`), reader URLs
  (`hitomi.la/reader/<id>.html`), or a bare numeric ID string. Raises
  `ValueError` on anything else. All upstream URLs are constructed from the
  numeric ID only — the user-supplied URL is never fetched (no SSRF surface).
- `fetch_gallery_info(id: int) -> GalleryInfo` — dataclass with `id`, `title`,
  `title_japanese`, `language`, `files: list[GalleryFile]`. **Cached per id,
  TTL 10 minutes**, so per-image downloads don't refetch metadata.
- `fetch_gg_context() -> GGContext` — `(codes: set[int], flag: bool,
  prefix: str)`. **Cached, TTL 1 hour** (matches node-hitomi).
- `image_url(file: GalleryFile, gg: GGContext) -> str` — as in §3.
- `download_image(file: GalleryFile, gg: GGContext) -> bytes` —
  `Referer: https://hitomi.la/`, 20 s timeout per attempt, 3 attempts with
  exponential backoff (0.5 s · 2^(n−1) + jitter), retrying only on 429 / 5xx /
  transport errors; 404 and other 4xx fail immediately.
- All HTTP goes through an injectable `httpx.AsyncClient` so tests mock the
  transport, not the code. Caches are module-level with monotonic-clock TTLs
  and a reset hook for tests.

### `neko/api/gallery.py`
- `GET /api/gallery/resolve?url=…` →
  `200 {gallery_id, title, title_japanese, language, page_count}`;
  `400` unparseable URL; `502` upstream fetch/parse failure.
- `POST /api/gallery/pages` body `{gallery_id: int, index: int}` →
  downloads that image and creates a page session in the same step via the
  existing `sessions.create(image_bytes)` →
  `201 {page_id, created_at}` — byte-identical contract to `POST /api/pages`.
  `404` index out of range; `502` download failure after retries.
- snake_case on the wire, as everywhere on the server.

## 5. Client design

### New files
| File | Responsibility |
|---|---|
| `src/stores/downloadStore.ts` | zustand store + module-level download runner (survives navigation). |
| `src/util/thumbnails.ts` | `makeThumbnail` extracted from `ChapterView` (no behavior change), shared by view and store. |

### Modified files
| File | Change |
|---|---|
| `src/api/client.ts` | `resolveGallery(url)`, `createPageFromGallery(galleryId, index)` (+ types, snake→camel mapping). |
| `src/components/library/LibraryDialogs.tsx` | `CreateChapterDialog`: Source URL input, debounced resolve, preview/error line, title pre-fill. |
| `src/views/LibraryView.tsx` | On create-with-gallery: create chapter → `startDownload` → navigate to ChapterView. |
| `src/views/ChapterView.tsx` | Download banner (progress / cancel / retry); re-query pages as `done` ticks up; use shared `makeThumbnail`. |

### `downloadStore`
- State: `{ status: "idle" } | { status: "running" | "settled", chapterId,
  galleryId, total, done, failedIndices: number[] }`. One active download at a
  time; `startDownload` while running is rejected and the dialog shows
  "a download is already in progress."
- `startDownload(chapterId, galleryId, pageCount)` — module-level async loop,
  indices `0..n-1`, **4-way concurrency**. Per index:
  `createPageFromGallery` → `GET /pages/{id}/image` once for the
  `originalBlob` → `makeThumbnail` → `db.put` page record → update
  `chapter.pageIds`.
- **Order:** page records get `sortOrder = gallery index`; `chapter.pageIds`
  is kept sorted by sortOrder, so gallery order holds regardless of completion
  order.
- `cancel()` — flag checked between images; downloaded pages are kept; then
  renumber (below).
- `retryFailed()` — re-runs only `failedIndices`; retried records get their
  original gallery index as `sortOrder`.
- **Renumbering rule:** during a download (and while failures are
  outstanding), `sortOrder` is always the gallery index — gaps from failed
  pages are harmless because every consumer orders by sorting on `sortOrder`,
  not by assuming contiguity. Renumbering to contiguous `0..n-1` (the steady
  state `deletePageCascade` maintains) happens only when the download reaches
  a terminal state with no failures outstanding: full success, successful
  retry, or cancel. If the user never retries, gaps simply persist until the
  next renumbering operation (e.g. a page delete) compacts them.

### `CreateChapterDialog`
- Optional "Source URL" input below number/title. Debounced (~500 ms)
  `resolveGallery` on input; shows `"<title>" · N pages` on success, inline
  error otherwise ("Couldn't read that link" for 400, "hitomi.la unreachable"
  for 502). Pre-fills the title field from the gallery title only if the user
  hasn't typed one. Empty URL → dialog behaves exactly as today.

### `ChapterView`
- While `downloadStore` targets this chapter: header banner
  `Downloading 12/42 · Cancel`; after settling with failures:
  `3 pages failed · Retry` (+ error toast). Subscribes to `done` and re-queries
  IndexedDB so tiles appear live. Failure state is in-memory only (lost on
  reload) — acceptable for v1.

## 6. Error handling summary

| Failure | Behavior |
|---|---|
| Bad / non-hitomi URL | 400 → inline dialog error; Create still works without URL. |
| hitomi.la unreachable at resolve | 502 → inline dialog error. |
| Single image fails (after server's 3 retries) | Index recorded in `failedIndices`; loop continues. |
| Download settles with failures | Toast + Retry banner; sortOrders keep gallery indices (gaps harmless) until a failure-free settle renumbers. |
| Cancel | Loop stops between images; pages kept; renumber. |
| Tab close mid-download | Loop dies; downloaded pages remain in chapter (v1 trade-off). |
| Second download attempt while one runs | Rejected with inline dialog message. |

## 7. Testing

**Server (pytest, mocked `AsyncClient`):**
- `parse_gallery_url` table test (gallery URL, reader URL, bare ID, garbage).
- gg.js parsing against a saved fixture file.
- `image_url` golden tests with values mirrored from node-hitomi's algorithm.
- Endpoints: resolve happy / 400 / 502; page-create happy / 404 index / 502;
  gallery-info cache hit (second call performs no metadata fetch).
- Retry behavior: 429 then 200 succeeds; 404 fails immediately.

**Web (vitest + Testing Library + fake-indexeddb):**
- api client mapping for both new calls.
- `downloadStore`: order preserved under out-of-order completion; cancel keeps
  downloaded pages; failed → retry → renumber contiguous; second start
  rejected.
- `CreateChapterDialog`: preview render, title pre-fill (only when empty),
  inline error states, plain no-URL create unchanged.
- `ChapterView`: banner progress / cancel / retry rendering.

## 8. Invariants honored

- `sortOrder` contiguous `0..n-1` within a chapter after any failure-free
  settle — matches `deletePageCascade`. All consumers order by sorting on
  `sortOrder`, so transient gaps (outstanding failures) never break display
  order.
- `POST /gallery/pages` response contract identical to `POST /pages`, so
  everything downstream of page creation is unchanged.
- camelCase client / snake_case server boundary preserved via the `api`
  client mapping.
- Server fetches only hosts derived from the numeric gallery ID
  (`ltn.gold-usergeneratedcontent.net`, `{w1,w2}.gold-usergeneratedcontent.net`);
  user input is never used as a fetch target.
