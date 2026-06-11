# Chapter from URL (hitomi.la download) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the user create a chapter from a hitomi.la gallery link (or bare ID): the new-chapter dialog previews the gallery, then downloads every page image into the chapter with a live progress grid.

**Architecture:** Client-orchestrated. neko-server gains a self-contained `sources/hitomi.py` (a Python port of node-hitomi's resolve flow) plus a thin `api/gallery.py` router with two endpoints: resolve a URL to metadata, and "download image N of gallery G → create a page session." neko-web's create dialog resolves+previews; a module-level zustand download runner loops over indices with bounded concurrency and reuses the existing page-import path (IndexedDB record + `chapter.pageIds`).

**Tech Stack:** Python 3.10 / FastAPI / httpx / pytest · React 19 / TypeScript / Vite / zustand / idb / vitest + Testing Library + fake-indexeddb.

**Reference:** Design spec at `docs/superpowers/specs/2026-06-11-chapter-from-url-design.md`. Algorithm ported from `C:\Users\Thompson\Desktop\network\node_modules\node-hitomi\distribution\cjs\{media,hitomi,gallery}.cjs`.

---

## Parallel Batch Structure

Tasks are grouped into **batches**. All tasks **within a batch** touch disjoint files and may be dispatched to parallel subagents simultaneously. Batches run **in order** (a batch starts only after the previous batch's tasks are all reviewed and committed).

- **Batch A — Server (independent of all web work):** Tasks 1, 2, 3 are independent of each other → run in parallel. Task 4 (router) depends on 1-3 → runs after.
  - Parallel: **T1** `hitomi` URL parsing · **T2** `hitomi` gg.js + image URL · **T3** `hitomi` gallery-info + download
  - Then: **T4** `api/gallery.py` router + wiring
- **Batch B — Web foundation (independent of Batch A):** Tasks 5, 6 are independent → run in parallel. **Can run concurrently with all of Batch A.**
  - Parallel: **T5** `util/thumbnails.ts` extraction · **T6** `api/client.ts` two methods + types
- **Batch C — Web download engine:** **T7** `stores/downloadStore.ts` — depends on T5 + T6.
- **Batch D — Web UI:** Tasks 8, 9 are independent → run in parallel. Depend on T6 (+ T7 for ChapterView).
  - Parallel: **T8** `CreateChapterDialog` + `LibraryView` wiring · **T9** `ChapterView` banner + shared thumbnail
- **Batch E — Final review:** whole-feature review.

> **Note for the orchestrator:** "the venv python" below means `C:/Users/Thompson/Desktop/NEKO/venv/Scripts/python.exe`. Run pytest from the `neko-server/` directory and vitest from the `neko-web/` directory. There is no `npm test` script — use `npx vitest run <path>`.

---

## Batch A — Server

### Task 1: Hitomi URL parsing

**Files:**
- Create: `neko-server/neko/sources/__init__.py`
- Create: `neko-server/neko/sources/hitomi.py`
- Test: `neko-server/tests/test_sources/__init__.py`
- Test: `neko-server/tests/test_sources/test_hitomi_parse.py`

- [ ] **Step 1: Create the test package init**

Create `neko-server/tests/test_sources/__init__.py` (empty file).

- [ ] **Step 2: Write the failing test**

Create `neko-server/tests/test_sources/test_hitomi_parse.py`:

```python
"""Tests for hitomi gallery-URL parsing."""
from __future__ import annotations

import pytest

from neko.sources.hitomi import parse_gallery_url


@pytest.mark.parametrize("raw, expected", [
    ("https://hitomi.la/doujinshi/some-title-japanese-1234567.html", 1234567),
    ("https://hitomi.la/manga/another-title-987654.html", 987654),
    ("https://hitomi.la/cg/title-with-numbers-2023-555.html", 555),
    ("https://hitomi.la/reader/1234567.html", 1234567),
    ("https://hitomi.la/reader/1234567.html#3", 1234567),
    ("hitomi.la/doujinshi/x-42.html", 42),
    ("1234567", 1234567),
    ("  1234567  ", 1234567),
])
def test_parse_valid(raw, expected):
    assert parse_gallery_url(raw) == expected


@pytest.mark.parametrize("raw", [
    "",
    "   ",
    "https://example.com/gallery/123.html",
    "https://hitomi.la/doujinshi/no-id-here.html",
    "not a url",
    "https://hitomi.la/",
    "abc123",
])
def test_parse_invalid_raises(raw):
    with pytest.raises(ValueError):
        parse_gallery_url(raw)
```

- [ ] **Step 3: Run test to verify it fails**

Run (from `neko-server/`): `../venv/Scripts/python.exe -m pytest tests/test_sources/test_hitomi_parse.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'neko.sources'`.

- [ ] **Step 4: Create the package init**

Create `neko-server/neko/sources/__init__.py`:

```python
"""External content sources (e.g. hitomi.la gallery download)."""
```

- [ ] **Step 5: Write the minimal implementation**

Create `neko-server/neko/sources/hitomi.py`:

```python
"""hitomi.la gallery resolution and image download.

A Python port of the resolve flow used by the node-hitomi package
(media.cjs / hitomi.cjs / gallery.cjs). All upstream URLs are built from a
numeric gallery id only; the user-supplied URL is never fetched, so there is
no SSRF surface.
"""
from __future__ import annotations

import re

# A hitomi gallery URL ends in "<slug>-<id>.html"; reader URLs are
# "/reader/<id>.html". The id is the final run of digits before ".html".
_HTML_ID_RE = re.compile(r"-(\d+)\.html?(?:[#?].*)?$", re.IGNORECASE)
_READER_ID_RE = re.compile(r"/reader/(\d+)\.html?(?:[#?].*)?$", re.IGNORECASE)
_BARE_ID_RE = re.compile(r"^\d+$")


def parse_gallery_url(raw: str) -> int:
    """Extract the numeric gallery id from a hitomi URL or a bare id.

    Accepts full gallery URLs (``hitomi.la/<type>/<slug>-<id>.html``), reader
    URLs (``hitomi.la/reader/<id>.html``), and bare numeric id strings. Raises
    ``ValueError`` for anything else.
    """
    s = (raw or "").strip()
    if not s:
        raise ValueError("empty gallery URL")

    if _BARE_ID_RE.match(s):
        return int(s)

    is_hitomi = "hitomi.la" in s
    if is_hitomi:
        m = _READER_ID_RE.search(s)
        if m:
            return int(m.group(1))
        m = _HTML_ID_RE.search(s)
        if m:
            return int(m.group(1))

    raise ValueError(f"could not parse a hitomi gallery id from {raw!r}")
```

- [ ] **Step 6: Run test to verify it passes**

Run (from `neko-server/`): `../venv/Scripts/python.exe -m pytest tests/test_sources/test_hitomi_parse.py -v`
Expected: PASS (15 passed).

- [ ] **Step 7: Commit**

```bash
git add neko-server/neko/sources/__init__.py neko-server/neko/sources/hitomi.py neko-server/tests/test_sources/__init__.py neko-server/tests/test_sources/test_hitomi_parse.py
git commit -m "feat(sources): hitomi gallery-URL parsing"
```

---

### Task 2: gg.js parsing + image URL construction

**Files:**
- Modify: `neko-server/neko/sources/hitomi.py`
- Test: `neko-server/tests/test_sources/test_hitomi_image_url.py`
- Test fixture: `neko-server/tests/test_sources/fixtures/gg.js`

> **Concurrency note:** This task only *adds* new functions to `hitomi.py` (it does not touch `parse_gallery_url`). When run in the same batch as Task 1, the orchestrator must serialize the two edits to `hitomi.py` OR give Task 1 + Task 2 + Task 3 to a single subagent. **Recommended: assign Tasks 1, 2, and 3 to ONE server-foundation subagent** (they share `hitomi.py`), and only parallelize Batch A's `hitomi.py` work against Batch B. Task 4 then runs after. (The batch-parallelism that pays off here is A-vs-B, not within-A.)

- [ ] **Step 1: Create the gg.js fixture**

Create `neko-server/tests/test_sources/fixtures/gg.js` with this exact content. It captures the three parse-relevant pieces of the real (much larger) gg.js: the `case N:` lines (subdomain codes), the `var o = N;` flag, and the single `b: '...'` path prefix.

```javascript
b: '1730000000/'
case 0:
case 1:
case 4259:
case 9999:
o = 0; break;
default:
o = 1;
var o = 0;
```

The parser (Step 4) extracts: every `case N:` integer into a set (`{0, 1, 4259, 9999}`), the `var o = N;` value as the suffix flag (stored as `not N`, so `True` here), and the `b: '...'` literal as the path prefix (`"1730000000/"`).

- [ ] **Step 2: Write the failing test**

Create `neko-server/tests/test_sources/test_hitomi_image_url.py`:

```python
"""Tests for gg.js parsing and image-URL construction."""
from __future__ import annotations

from pathlib import Path

from neko.sources.hitomi import GGContext, GalleryFile, parse_gg, image_url

FIXTURE = Path(__file__).parent / "fixtures" / "gg.js"


def test_parse_gg_extracts_codes_flag_prefix():
    gg = parse_gg(FIXTURE.read_text())
    assert gg.codes == {0, 1, 4259, 9999}
    # `var o = 0` -> flag is the boolean NOT of the raw int (node: context[1] = !rawIsSuffix1)
    assert gg.flag is True
    assert gg.prefix == "1730000000/"


def test_image_url_subdomain_and_path():
    # hash chosen so hash_code is deterministic:
    # hash_code = int(hash[-1] + hash[-3:-1], 16)
    # For hash ending in "...c4d": hash[-1]='d', hash[-3:-1]='4d'? No.
    # Use a concrete hash and compute expected from the same formula.
    gg = GGContext(codes={111}, flag=False, prefix="a/")
    f = GalleryFile(hash="abc111", name="01.jpg", width=800, height=1200, haswebp=True)
    # hash_code = int('1' + '11', 16) = int('111', 16) = 273
    # 273 in codes? no. flag False. (False == False) -> '2'? node: has(code)===flag ? '2':'1'
    # has==False, flag==False -> True -> '2'. subdomain 'w'+'2'='w2'
    url = image_url(f, gg)
    assert url == "https://w2.gold-usergeneratedcontent.net/a/273/abc111.webp"


def test_image_url_subdomain_one_when_xnor_false():
    gg = GGContext(codes={273}, flag=False, prefix="a/")
    f = GalleryFile(hash="abc111", name="01.jpg", width=1, height=1, haswebp=True)
    # has(273)==True, flag==False -> (True==False)->False -> '1'
    url = image_url(f, gg)
    assert url == "https://w1.gold-usergeneratedcontent.net/a/273/abc111.webp"
```

- [ ] **Step 3: Run test to verify it fails**

Run (from `neko-server/`): `../venv/Scripts/python.exe -m pytest tests/test_sources/test_hitomi_image_url.py -v`
Expected: FAIL — `ImportError: cannot import name 'GGContext'`.

- [ ] **Step 4: Write the implementation**

Append to `neko-server/neko/sources/hitomi.py` (after the imports add `from dataclasses import dataclass, field`):

```python
from dataclasses import dataclass

BASE_DOMAIN = "gold-usergeneratedcontent.net"
RESOURCE_DOMAIN = "ltn." + BASE_DOMAIN
FRONT_DOMAIN = "hitomi.la"


@dataclass(frozen=True)
class GGContext:
    """Parsed gg.js routing table: subdomain codes, suffix flag, path prefix."""
    codes: set[int]
    flag: bool
    prefix: str


@dataclass(frozen=True)
class GalleryFile:
    """One image entry from a gallery's file list."""
    hash: str
    name: str
    width: int
    height: int
    haswebp: bool


_CASE_RE = re.compile(r"case\s+(\d+):")
_O_RE = re.compile(r"var\s+o\s*=\s*(\d+)\s*;")
_B_RE = re.compile(r"b:\s*'([^']*)'")


def parse_gg(text: str) -> GGContext:
    """Parse gg.js text into a GGContext.

    Mirrors node-hitomi/hitomi.cjs: `case N:` lines become the code set,
    `var o = N;` becomes the suffix flag (stored as ``not N``), and the
    ``b: '...'`` literal is the path prefix. Raises ``ValueError`` if any
    piece is missing.
    """
    codes = {int(m.group(1)) for m in _CASE_RE.finditer(text)}
    if not codes:
        raise ValueError("gg.js: no subdomain codes found")

    o_match = _O_RE.search(text)
    if o_match is None:
        raise ValueError("gg.js: no 'var o =' flag found")
    flag = not int(o_match.group(1))

    b_match = _B_RE.search(text)
    if b_match is None or not b_match.group(1):
        raise ValueError("gg.js: no path prefix found")
    prefix = b_match.group(1)

    return GGContext(codes=codes, flag=flag, prefix=prefix)


def image_url(file: GalleryFile, gg: GGContext) -> str:
    """Build the full-size webp image URL for a gallery file.

    Mirrors node-hitomi/media.cjs ``resolveUrl`` for the no-thumbnail webp
    case: hash_code from the last 1+next-2 hex chars, subdomain chosen by the
    XNOR of (hash_code in codes) and the suffix flag.
    """
    h = file.hash
    hash_code = int(h[-1] + h[-3:-1], 16)
    suffix = "2" if (hash_code in gg.codes) == gg.flag else "1"
    subdomain = "w" + suffix  # webp -> extension[0] == 'w'
    return f"https://{subdomain}.{BASE_DOMAIN}/{gg.prefix}{hash_code}/{h}.webp"
```

- [ ] **Step 5: Run test to verify it passes**

Run (from `neko-server/`): `../venv/Scripts/python.exe -m pytest tests/test_sources/test_hitomi_image_url.py -v`
Expected: PASS (3 passed).

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/sources/hitomi.py neko-server/tests/test_sources/test_hitomi_image_url.py neko-server/tests/test_sources/fixtures/gg.js
git commit -m "feat(sources): gg.js parsing and image-URL construction"
```

---

### Task 3: Gallery-info fetch (cached) + image download (retries)

**Files:**
- Modify: `neko-server/neko/sources/hitomi.py`
- Test: `neko-server/tests/test_sources/test_hitomi_fetch.py`

- [ ] **Step 1: Write the failing test**

Create `neko-server/tests/test_sources/test_hitomi_fetch.py`:

```python
"""Tests for gallery-info fetch (+cache), gg fetch (+cache), and image download."""
from __future__ import annotations

import httpx
import pytest

from neko.sources import hitomi


@pytest.fixture(autouse=True)
def _clear_caches():
    hitomi.reset_caches()
    yield
    hitomi.reset_caches()


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


GALLERY_JS = (
    "var galleryinfo = "
    '{"id":"1234567","title":"Test Title","japanese_title":"\\u30c6\\u30b9\\u30c8",'
    '"language":"japanese",'
    '"files":[{"hash":"aaa111","name":"01.jpg","width":800,"height":1200,"haswebp":1},'
    '{"hash":"bbb222","name":"02.jpg","width":800,"height":1200,"haswebp":1}]}'
)


async def test_fetch_gallery_info_parses_fields():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/galleries/1234567.js"
        return httpx.Response(200, text=GALLERY_JS)

    async with _client(handler) as client:
        info = await hitomi.fetch_gallery_info(1234567, client=client)

    assert info.id == 1234567
    assert info.title == "Test Title"
    assert info.title_japanese == "テスト"
    assert info.language == "japanese"
    assert len(info.files) == 2
    assert info.files[0].hash == "aaa111"
    assert info.files[0].haswebp is True


async def test_fetch_gallery_info_is_cached():
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, text=GALLERY_JS)

    async with _client(handler) as client:
        await hitomi.fetch_gallery_info(1234567, client=client)
        await hitomi.fetch_gallery_info(1234567, client=client)

    assert calls == 1


async def test_download_image_sends_referer_and_returns_bytes():
    seen_headers = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.update(request.headers)
        return httpx.Response(200, content=b"\\x89PNGdata")

    gg = hitomi.GGContext(codes={1}, flag=False, prefix="a/")
    f = hitomi.GalleryFile(hash="aaa111", name="01.jpg", width=1, height=1, haswebp=True)
    async with _client(handler) as client:
        data = await hitomi.download_image(f, gg, client=client)

    assert data == b"\\x89PNGdata"
    assert seen_headers.get("referer") == "https://hitomi.la/"


async def test_download_image_retries_on_500_then_succeeds():
    attempts = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(500)
        return httpx.Response(200, content=b"ok")

    gg = hitomi.GGContext(codes={1}, flag=False, prefix="a/")
    f = hitomi.GalleryFile(hash="aaa111", name="01.jpg", width=1, height=1, haswebp=True)
    async with _client(handler) as client:
        data = await hitomi.download_image(f, gg, client=client, base_backoff=0.0)

    assert data == b"ok"
    assert attempts == 2


async def test_download_image_does_not_retry_on_404():
    attempts = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(404)

    gg = hitomi.GGContext(codes={1}, flag=False, prefix="a/")
    f = hitomi.GalleryFile(hash="aaa111", name="01.jpg", width=1, height=1, haswebp=True)
    async with _client(handler) as client:
        with pytest.raises(hitomi.HitomiError):
            await hitomi.download_image(f, gg, client=client, base_backoff=0.0)

    assert attempts == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run (from `neko-server/`): `../venv/Scripts/python.exe -m pytest tests/test_sources/test_hitomi_fetch.py -v`
Expected: FAIL — `AttributeError: module 'neko.sources.hitomi' has no attribute 'reset_caches'`.

- [ ] **Step 3: Write the implementation**

Append to `neko-server/neko/sources/hitomi.py`. Add `import asyncio`, `import json`, `import time`, and `from dataclasses import field` to the imports at the top, then:

```python
import asyncio
import json
import time
import logging

import httpx

log = logging.getLogger(__name__)

GALLERY_INFO_TTL = 600.0  # 10 minutes
GG_TTL = 3600.0  # 1 hour
_IMAGE_HEADERS = {"Referer": "https://" + FRONT_DOMAIN + "/"}


class HitomiError(Exception):
    """Raised when a hitomi upstream fetch or parse fails."""


@dataclass(frozen=True)
class GalleryInfo:
    """Resolved gallery metadata."""
    id: int
    title: str
    title_japanese: str | None
    language: str | None
    files: list[GalleryFile]


# Module-level caches keyed by id (gallery info) and the singleton gg context.
# Values are (expires_at_monotonic, payload). Tests reset via reset_caches().
_gallery_cache: dict[int, tuple[float, GalleryInfo]] = {}
_gg_cache: tuple[float, GGContext] | None = None


def reset_caches() -> None:
    """Clear module-level caches (used by tests)."""
    global _gg_cache
    _gallery_cache.clear()
    _gg_cache = None


def _parse_gallery_info(raw_text: str) -> GalleryInfo:
    # The payload is `var galleryinfo = {...}` — strip the assignment prefix.
    brace = raw_text.find("{")
    if brace == -1:
        raise HitomiError("gallery info: no JSON object found")
    data = json.loads(raw_text[brace:])
    files = [
        GalleryFile(
            hash=f["hash"],
            name=f.get("name", ""),
            width=int(f.get("width", 0)),
            height=int(f.get("height", 0)),
            haswebp=bool(f.get("haswebp", 1)),
        )
        for f in data.get("files", [])
    ]
    return GalleryInfo(
        id=int(data["id"]),
        title=data.get("title", ""),
        title_japanese=data.get("japanese_title"),
        language=data.get("language"),
        files=files,
    )


async def fetch_gallery_info(gallery_id: int, *, client: httpx.AsyncClient) -> GalleryInfo:
    """Fetch and parse a gallery's metadata. Cached per id for 10 minutes."""
    now = time.monotonic()
    hit = _gallery_cache.get(gallery_id)
    if hit is not None and hit[0] > now:
        return hit[1]

    url = f"https://{RESOURCE_DOMAIN}/galleries/{gallery_id}.js"
    try:
        resp = await client.get(url, timeout=20.0)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise HitomiError(f"failed to fetch gallery {gallery_id}: {exc}") from exc

    info = _parse_gallery_info(resp.text)
    _gallery_cache[gallery_id] = (now + GALLERY_INFO_TTL, info)
    return info


async def fetch_gg_context(*, client: httpx.AsyncClient) -> GGContext:
    """Fetch and parse gg.js. Cached for 1 hour."""
    global _gg_cache
    now = time.monotonic()
    if _gg_cache is not None and _gg_cache[0] > now:
        return _gg_cache[1]

    url = f"https://{RESOURCE_DOMAIN}/gg.js"
    try:
        resp = await client.get(url, timeout=20.0)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise HitomiError(f"failed to fetch gg.js: {exc}") from exc

    gg = parse_gg(resp.text)
    _gg_cache = (now + GG_TTL, gg)
    return gg


async def download_image(
    file: GalleryFile,
    gg: GGContext,
    *,
    client: httpx.AsyncClient,
    max_attempts: int = 3,
    base_backoff: float = 0.5,
) -> bytes:
    """Download one image's bytes with retries on 429/5xx/transport errors.

    4xx other than 429 fail immediately. Raises HitomiError after exhausting
    attempts.
    """
    url = image_url(file, gg)
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = await client.get(url, headers=_IMAGE_HEADERS, timeout=20.0)
            if resp.status_code == 200:
                return resp.content
            if resp.status_code != 429 and resp.status_code < 500:
                raise HitomiError(f"image fetch {url} failed: {resp.status_code}")
            last_exc = HitomiError(f"image fetch {url} status {resp.status_code}")
        except httpx.HTTPError as exc:
            last_exc = exc
        if attempt < max_attempts and base_backoff > 0:
            # Exponential backoff; deterministic (no jitter) to keep tests simple.
            await asyncio.sleep(base_backoff * (2 ** (attempt - 1)))
    raise HitomiError(f"image fetch {url} failed after {max_attempts} attempts: {last_exc}")
```

- [ ] **Step 4: Run test to verify it passes**

Run (from `neko-server/`): `../venv/Scripts/python.exe -m pytest tests/test_sources/test_hitomi_fetch.py -v`
Expected: PASS (5 passed).

- [ ] **Step 5: Run the whole sources test module**

Run (from `neko-server/`): `../venv/Scripts/python.exe -m pytest tests/test_sources/ -v`
Expected: PASS (all sources tests green).

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/sources/hitomi.py neko-server/tests/test_sources/test_hitomi_fetch.py
git commit -m "feat(sources): cached gallery-info + gg fetch and image download with retries"
```

---

### Task 4: Gallery API router + app wiring

**Files:**
- Create: `neko-server/neko/api/gallery.py`
- Modify: `neko-server/neko/main.py` (register router in both the `/api` group and legacy group)
- Modify: `neko-server/tests/test_api/conftest.py` (add `gallery_router` to the test app)
- Test: `neko-server/tests/test_api/test_gallery.py`

- [ ] **Step 1: Write the failing test**

Create `neko-server/tests/test_api/test_gallery.py`:

```python
"""Tests for the gallery API router."""
from __future__ import annotations

import httpx
import pytest

from neko.sources import hitomi


@pytest.fixture(autouse=True)
def _clear_caches():
    hitomi.reset_caches()
    yield
    hitomi.reset_caches()


GALLERY_JS = (
    "var galleryinfo = "
    '{"id":"1234567","title":"Test Title","japanese_title":"x",'
    '"language":"japanese",'
    '"files":[{"hash":"aaa111","name":"01.jpg","width":8,"height":12,"haswebp":1}]}'
)
GG_JS = "b: 'p/'\ncase 1:\nvar o = 0;"


def _install_mock_client(app, handler):
    """Attach a mock-transport AsyncClient factory to app.state."""
    def factory() -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app.state.http_client_factory = factory


async def test_resolve_returns_metadata(gallery_client):
    client, app = gallery_client

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=GALLERY_JS)

    _install_mock_client(app, handler)
    resp = await client.get("/gallery/resolve", params={"url": "1234567"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["gallery_id"] == 1234567
    assert data["title"] == "Test Title"
    assert data["page_count"] == 1


async def test_resolve_bad_url_returns_400(gallery_client):
    client, app = gallery_client
    resp = await client.get("/gallery/resolve", params={"url": "not-a-gallery"})
    assert resp.status_code == 400


async def test_resolve_upstream_failure_returns_502(gallery_client):
    client, app = gallery_client

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    _install_mock_client(app, handler)
    resp = await client.get("/gallery/resolve", params={"url": "1234567"})
    assert resp.status_code == 502


async def test_create_page_downloads_and_creates_session(gallery_client):
    client, app = gallery_client

    async def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/gg.js"):
            return httpx.Response(200, text=GG_JS)
        if path.endswith("1234567.js"):
            return httpx.Response(200, text=GALLERY_JS)
        # image request
        return httpx.Response(200, content=b"\\x89PNGdata")

    _install_mock_client(app, handler)
    resp = await client.post("/gallery/pages", json={"gallery_id": 1234567, "index": 0})
    assert resp.status_code == 201
    data = resp.json()
    assert "page_id" in data
    assert "created_at" in data


async def test_create_page_bad_index_returns_404(gallery_client):
    client, app = gallery_client

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("1234567.js"):
            return httpx.Response(200, text=GALLERY_JS)
        return httpx.Response(200, text=GG_JS)

    _install_mock_client(app, handler)
    resp = await client.post("/gallery/pages", json={"gallery_id": 1234567, "index": 99})
    assert resp.status_code == 404
```

- [ ] **Step 2: Add the `gallery_client` fixture**

Append to `neko-server/tests/test_api/conftest.py`:

```python
@pytest.fixture
async def gallery_client(tmp_path, sample_image_bytes):
    """Client + app for gallery-router tests (exposes app to install a mock http client)."""
    from neko.api.gallery import gallery_router

    event_bus = EventBus()
    registry = ProviderRegistry(event_bus)
    sessions = SessionManager(tmp_path)
    scheduler = PipelineScheduler(registry, sessions, event_bus=event_bus)

    app = _build_test_app(sessions, scheduler, registry, event_bus)
    app.include_router(gallery_router)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c, app
```

- [ ] **Step 3: Run test to verify it fails**

Run (from `neko-server/`): `../venv/Scripts/python.exe -m pytest tests/test_api/test_gallery.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'neko.api.gallery'`.

- [ ] **Step 4: Write the router**

Create `neko-server/neko/api/gallery.py`:

```python
"""Gallery API router — resolve a hitomi link and download its pages.

The browser cannot fetch hitomi images directly (CORS + a required Referer
header), so these endpoints proxy the work server-side. Chapters themselves
live only in the client; this router is stateless beyond the session it
creates per downloaded image.
"""
from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from neko.api.dependencies import get_sessions
from neko.pipeline.session import SessionManager
from neko.sources import hitomi

gallery_router = APIRouter(prefix="/gallery", tags=["gallery"])


def _get_http_client(request: Request) -> httpx.AsyncClient:
    """Return an AsyncClient. Tests install a factory on app.state."""
    factory = getattr(request.app.state, "http_client_factory", None)
    if factory is not None:
        return factory()
    return httpx.AsyncClient()


class CreatePageRequest(BaseModel):
    gallery_id: int
    index: int


@gallery_router.get("/resolve")
async def resolve(url: str, request: Request):
    """Resolve a hitomi gallery URL/ID to metadata for the create dialog."""
    try:
        gallery_id = hitomi.parse_gallery_url(url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    client = _get_http_client(request)
    try:
        info = await hitomi.fetch_gallery_info(gallery_id, client=client)
    except hitomi.HitomiError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    finally:
        await client.aclose()

    return {
        "gallery_id": info.id,
        "title": info.title,
        "title_japanese": info.title_japanese,
        "language": info.language,
        "page_count": len(info.files),
    }


@gallery_router.post("/pages", status_code=status.HTTP_201_CREATED)
async def create_page_from_gallery(
    body: CreatePageRequest,
    request: Request,
    sessions: SessionManager = Depends(get_sessions),
):
    """Download one gallery image and create a page session from it."""
    client = _get_http_client(request)
    try:
        info = await hitomi.fetch_gallery_info(body.gallery_id, client=client)
        if body.index < 0 or body.index >= len(info.files):
            raise HTTPException(
                status_code=404,
                detail=f"index {body.index} out of range (0..{len(info.files) - 1})",
            )
        gg = await hitomi.fetch_gg_context(client=client)
        try:
            image = await hitomi.download_image(info.files[body.index], gg, client=client)
        except hitomi.HitomiError as exc:
            raise HTTPException(status_code=502, detail=str(exc))
    except hitomi.HitomiError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    finally:
        await client.aclose()

    session = sessions.create(image)
    return {"page_id": session.id, "created_at": session.created_at.isoformat()}
```

- [ ] **Step 5: Run test to verify it passes**

Run (from `neko-server/`): `../venv/Scripts/python.exe -m pytest tests/test_api/test_gallery.py -v`
Expected: PASS (5 passed).

- [ ] **Step 6: Wire the router into the app**

In `neko-server/neko/main.py`, add the import near the other router imports (after line 23, `from neko.api.fonts import fonts_router`):

```python
from neko.api.gallery import gallery_router
```

Then register it in the `/api` group (after `api.include_router(fonts_router)`):

```python
    api.include_router(gallery_router)
```

And in the legacy group (after `app.include_router(fonts_router)`):

```python
    app.include_router(gallery_router)
```

- [ ] **Step 7: Run the full server API + sources suites**

Run (from `neko-server/`): `../venv/Scripts/python.exe -m pytest tests/test_api/ tests/test_sources/ -q`
Expected: PASS (all green, including the pre-existing pages/config/events tests).

- [ ] **Step 8: Commit**

```bash
git add neko-server/neko/api/gallery.py neko-server/neko/main.py neko-server/tests/test_api/conftest.py neko-server/tests/test_api/test_gallery.py
git commit -m "feat(api): gallery resolve + download-page router"
```

---

## Batch B — Web foundation (parallel with Batch A)

### Task 5: Extract `makeThumbnail` to a shared util

**Files:**
- Create: `neko-web/src/util/thumbnails.ts`
- Modify: `neko-web/src/views/ChapterView.tsx` (remove local `makeThumbnail`, import the shared one)
- Test: `neko-web/src/util/__tests__/thumbnails.test.ts`

- [ ] **Step 1: Write the failing test**

Create `neko-web/src/util/__tests__/thumbnails.test.ts`:

```typescript
import { describe, it, expect, vi, beforeEach } from "vitest";
import { makeThumbnail } from "../thumbnails";

describe("makeThumbnail", () => {
  beforeEach(() => {
    // jsdom lacks canvas + Image decode; stub the bits makeThumbnail touches.
    vi.stubGlobal("URL", {
      createObjectURL: vi.fn(() => "blob:fake"),
      revokeObjectURL: vi.fn(),
    });
  });

  it("resolves to a Blob using a 200px-wide canvas", async () => {
    const fakeBlob = new Blob(["x"], { type: "image/jpeg" });
    const ctx = { drawImage: vi.fn() };
    const canvas = {
      width: 0,
      height: 0,
      getContext: vi.fn(() => ctx),
      toBlob: (cb: (b: Blob | null) => void) => cb(fakeBlob),
    };
    vi.spyOn(document, "createElement").mockReturnValue(canvas as unknown as HTMLCanvasElement);

    // Drive the Image onload synchronously.
    class FakeImage {
      width = 400;
      height = 600;
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      set src(_v: string) { this.onload?.(); }
    }
    vi.stubGlobal("Image", FakeImage);

    const blob = await makeThumbnail(new File(["data"], "p.jpg", { type: "image/jpeg" }));
    expect(blob).toBe(fakeBlob);
    expect(canvas.width).toBe(200);
    expect(canvas.height).toBe(300); // 600 * (200/400)
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run (from `neko-web/`): `npx vitest run src/util/__tests__/thumbnails.test.ts`
Expected: FAIL — cannot resolve `../thumbnails`.

- [ ] **Step 3: Create the shared util (verbatim move from ChapterView)**

Create `neko-web/src/util/thumbnails.ts`:

```typescript
/** Generate a 200px-wide JPEG thumbnail Blob from an image File. */
export function makeThumbnail(file: File): Promise<Blob> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const canvas = document.createElement("canvas");
      const scale = 200 / img.width;
      canvas.width = 200;
      canvas.height = img.height * scale;
      canvas.getContext("2d")!.drawImage(img, 0, 0, canvas.width, canvas.height);
      canvas.toBlob(
        (b) => (b ? resolve(b) : reject(new Error("canvas.toBlob returned null"))),
        "image/jpeg",
        0.7,
      );
    };
    img.onerror = () => reject(new Error("image decode failed"));
    img.src = URL.createObjectURL(file);
  });
}
```

- [ ] **Step 4: Run test to verify it passes**

Run (from `neko-web/`): `npx vitest run src/util/__tests__/thumbnails.test.ts`
Expected: PASS.

- [ ] **Step 5: Update ChapterView to use the shared util**

In `neko-web/src/views/ChapterView.tsx`, delete the local `makeThumbnail` function (lines 33-47) and add this import near the other util import (after line 27, `import { deletePageCascade } from "../util/deletePageCascade";`):

```typescript
import { makeThumbnail } from "../util/thumbnails";
```

- [ ] **Step 6: Verify ChapterView still typechecks and its tests pass**

Run (from `neko-web/`): `npx tsc -b --noEmit`
Expected: no new errors.

(There is no dedicated ChapterView test; the typecheck plus the thumbnails test cover this move.)

- [ ] **Step 7: Commit**

```bash
git add neko-web/src/util/thumbnails.ts neko-web/src/util/__tests__/thumbnails.test.ts neko-web/src/views/ChapterView.tsx
git commit -m "refactor(web): extract makeThumbnail to util/thumbnails"
```

---

### Task 6: API client methods + types

**Files:**
- Modify: `neko-web/src/api/types.ts` (add `GalleryInfo`)
- Modify: `neko-web/src/api/client.ts` (add `resolveGallery`, `createPageFromGallery`)
- Test: `neko-web/src/api/__tests__/galleryClient.test.ts`

- [ ] **Step 1: Write the failing test**

Create `neko-web/src/api/__tests__/galleryClient.test.ts`:

```typescript
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { api } from "../client";

describe("gallery api client", () => {
  beforeEach(() => {
    localStorage.clear();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("resolveGallery maps snake_case response to camelCase", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          gallery_id: 1234567,
          title: "T",
          title_japanese: "テスト",
          language: "japanese",
          page_count: 42,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    const info = await api.resolveGallery("https://hitomi.la/reader/1234567.html");
    expect(info).toEqual({
      galleryId: 1234567,
      title: "T",
      titleJapanese: "テスト",
      language: "japanese",
      pageCount: 42,
    });
    const calledUrl = fetchMock.mock.calls[0][0] as string;
    expect(calledUrl).toContain("/api/gallery/resolve?url=");
    expect(calledUrl).toContain(encodeURIComponent("https://hitomi.la/reader/1234567.html"));
  });

  it("createPageFromGallery posts snake_case body and maps response", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({ page_id: "abc", created_at: "2026-06-11T00:00:00Z" }),
        { status: 201, headers: { "Content-Type": "application/json" } },
      ),
    );

    const res = await api.createPageFromGallery(1234567, 3);
    expect(res).toEqual({ pageId: "abc", createdAt: "2026-06-11T00:00:00Z" });
    const [, init] = fetchMock.mock.calls[0];
    expect(JSON.parse((init as RequestInit).body as string)).toEqual({
      gallery_id: 1234567,
      index: 3,
    });
  });

  it("resolveGallery throws ApiError on 400", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "bad url" }), { status: 400 }),
    );
    await expect(api.resolveGallery("garbage")).rejects.toMatchObject({ status: 400 });
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run (from `neko-web/`): `npx vitest run src/api/__tests__/galleryClient.test.ts`
Expected: FAIL — `api.resolveGallery is not a function`.

- [ ] **Step 3: Add the `GalleryInfo` type**

In `neko-web/src/api/types.ts`, add after the `PageUploadResponse` interface (line 67):

```typescript
export interface GalleryInfo {
  galleryId: number;
  title: string;
  titleJapanese: string | null;
  language: string | null;
  pageCount: number;
}
```

- [ ] **Step 4: Add the client methods**

In `neko-web/src/api/client.ts`, add `GalleryInfo` to the type import block (line 10-16), then add these two methods inside the `api` object (place them right after the `uploadPage` method, before `listPages`):

```typescript
  /** GET /gallery/resolve — resolve a hitomi gallery URL/ID to metadata. */
  resolveGallery: (url: string) =>
    apiFetch<GalleryInfo>(`/gallery/resolve?url=${encodeURIComponent(url)}`, { method: "GET" }),

  /** POST /gallery/pages — download image `index` of `galleryId`, create a page session. */
  createPageFromGallery: (galleryId: number, index: number) =>
    apiJson<PageUploadResponse>("/gallery/pages", "POST", { galleryId, index }),
```

- [ ] **Step 5: Run test to verify it passes**

Run (from `neko-web/`): `npx vitest run src/api/__tests__/galleryClient.test.ts`
Expected: PASS (3 passed).

- [ ] **Step 6: Typecheck**

Run (from `neko-web/`): `npx tsc -b --noEmit`
Expected: no new errors.

- [ ] **Step 7: Commit**

```bash
git add neko-web/src/api/types.ts neko-web/src/api/client.ts neko-web/src/api/__tests__/galleryClient.test.ts
git commit -m "feat(web): gallery api client methods + GalleryInfo type"
```

---

## Batch C — Web download engine

### Task 7: `downloadStore` — the orchestration runner

**Files:**
- Create: `neko-web/src/stores/downloadStore.ts`
- Test: `neko-web/src/stores/__tests__/downloadStore.test.ts`

**Depends on:** Task 5 (`util/thumbnails`) and Task 6 (`api.createPageFromGallery`).

- [ ] **Step 1: Write the failing test**

Create `neko-web/src/stores/__tests__/downloadStore.test.ts`:

```typescript
import { describe, it, expect, vi, beforeEach } from "vitest";
import "fake-indexeddb/auto";
import { libraryDb, _resetDbForTesting } from "../../db/libraryDb";

// Mock the api client and thumbnails so the loop runs deterministically.
const createPageFromGallery = vi.fn();
const getOriginalImage = vi.fn(async () => new Blob(["img"], { type: "image/webp" }));
vi.mock("../../api/client", () => ({
  api: {
    createPageFromGallery: (...a: unknown[]) => createPageFromGallery(...a),
    getOriginalImage: (...a: unknown[]) => getOriginalImage(...a),
  },
}));
vi.mock("../../util/thumbnails", () => ({
  makeThumbnail: vi.fn(async () => new Blob(["t"], { type: "image/jpeg" })),
}));

import { useDownloadStore } from "../downloadStore";

async function seedChapter(): Promise<string> {
  const db = await libraryDb();
  const id = "ch1";
  await db.put("chapters", {
    id, seriesId: "s1", number: 1, pageIds: [],
    createdAt: new Date(), updatedAt: new Date(),
  });
  return id;
}

describe("downloadStore", () => {
  beforeEach(async () => {
    _resetDbForTesting();
    indexedDB = new IDBFactory();
    createPageFromGallery.mockReset();
    getOriginalImage.mockClear();
    useDownloadStore.getState().reset();
  });

  it("downloads all pages and preserves gallery order despite out-of-order completion", async () => {
    const chapterId = await seedChapter();
    // index 0 resolves slowly, index 1 fast — completion order is 1 then 0.
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => {
      if (index === 0) await new Promise((r) => setTimeout(r, 20));
      return { pageId: `srv-${index}`, createdAt: "t" };
    });

    await useDownloadStore.getState().startDownload(chapterId, 999, 2);

    const db = await libraryDb();
    const pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
    pages.sort((a, b) => a.sortOrder - b.sortOrder);
    expect(pages.map((p) => p.serverPageId)).toEqual(["srv-0", "srv-1"]);
    expect(pages.map((p) => p.sortOrder)).toEqual([0, 1]);

    const ch = await db.get("chapters", chapterId);
    expect(ch!.pageIds).toEqual(["srv-0", "srv-1"]);
    expect(useDownloadStore.getState().status).toBe("settled");
  });

  it("records failed indices and keeps successful pages", async () => {
    const chapterId = await seedChapter();
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => {
      if (index === 1) throw new Error("boom");
      return { pageId: `srv-${index}`, createdAt: "t" };
    });

    await useDownloadStore.getState().startDownload(chapterId, 999, 3);

    const db = await libraryDb();
    const pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
    expect(pages.map((p) => p.serverPageId).sort()).toEqual(["srv-0", "srv-2"]);
    expect(useDownloadStore.getState().failedIndices).toEqual([1]);
  });

  it("retryFailed re-runs only failed indices then renumbers contiguously", async () => {
    const chapterId = await seedChapter();
    let failFirstTime = true;
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => {
      if (index === 1 && failFirstTime) { throw new Error("boom"); }
      return { pageId: `srv-${index}`, createdAt: "t" };
    });

    await useDownloadStore.getState().startDownload(chapterId, 999, 3);
    expect(useDownloadStore.getState().failedIndices).toEqual([1]);

    failFirstTime = false;
    await useDownloadStore.getState().retryFailed();

    const db = await libraryDb();
    const pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
    pages.sort((a, b) => a.sortOrder - b.sortOrder);
    expect(pages.map((p) => p.serverPageId)).toEqual(["srv-0", "srv-1", "srv-2"]);
    expect(pages.map((p) => p.sortOrder)).toEqual([0, 1, 2]);
    expect(useDownloadStore.getState().failedIndices).toEqual([]);
  });

  it("rejects a second startDownload while one is running", async () => {
    const chapterId = await seedChapter();
    createPageFromGallery.mockImplementation(async (_g: number, index: number) => {
      await new Promise((r) => setTimeout(r, 10));
      return { pageId: `srv-${index}`, createdAt: "t" };
    });
    const first = useDownloadStore.getState().startDownload(chapterId, 999, 2);
    await expect(useDownloadStore.getState().startDownload(chapterId, 999, 2)).rejects.toThrow(
      /already in progress/i,
    );
    await first;
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run (from `neko-web/`): `npx vitest run src/stores/__tests__/downloadStore.test.ts`
Expected: FAIL — cannot resolve `../downloadStore`.

- [ ] **Step 3: Write the store**

Create `neko-web/src/stores/downloadStore.ts`:

```typescript
import { create } from "zustand";
import { libraryDb, type LibraryPage } from "../db/libraryDb";
import { api } from "../api/client";
import { makeThumbnail } from "../util/thumbnails";

const CONCURRENCY = 4;

type Status = "idle" | "running" | "settled";

interface DownloadState {
  status: Status;
  chapterId: string | null;
  galleryId: number | null;
  total: number;
  done: number;
  failedIndices: number[];
  startDownload: (chapterId: string, galleryId: number, pageCount: number) => Promise<void>;
  retryFailed: () => Promise<void>;
  cancel: () => void;
  reset: () => void;
}

// Cancellation flag lives outside the store so the running loop can read the
// latest value without re-subscribing.
let cancelled = false;

/** Download one gallery image into a page record. Throws on failure. */
async function downloadOne(
  chapterId: string,
  galleryId: number,
  index: number,
): Promise<string> {
  const result = await api.createPageFromGallery(galleryId, index);
  let thumb: Blob | undefined;
  let original: Blob | undefined;
  try {
    original = await api.getOriginalImage(result.pageId);
    if (original) thumb = await makeThumbnail(new File([original], "page.webp", { type: original.type }));
  } catch {
    /* thumbnail / original fetch best-effort */
  }
  const db = await libraryDb();
  const row: LibraryPage = {
    id: crypto.randomUUID(),
    chapterId,
    serverPageId: result.pageId,
    originalBlob: original,
    thumbnailBlob: thumb,
    sortOrder: index, // gallery index; renumbered contiguously on clean settle
  };
  await db.put("pages", row);
  return result.pageId;
}

/** Run `indices` through downloadOne with bounded concurrency. Returns the failed indices. */
async function runIndices(
  chapterId: string,
  galleryId: number,
  indices: number[],
  onProgress: () => void,
): Promise<number[]> {
  const failed: number[] = [];
  let cursor = 0;
  async function worker() {
    while (cursor < indices.length) {
      if (cancelled) return;
      const index = indices[cursor++];
      try {
        await downloadOne(chapterId, galleryId, index);
      } catch {
        failed.push(index);
      }
      onProgress();
    }
  }
  const workers = Array.from({ length: Math.min(CONCURRENCY, indices.length) }, worker);
  await Promise.all(workers);
  return failed;
}

/** Rewrite chapter.pageIds from current page records, ordered by sortOrder. */
async function syncChapterPageIds(chapterId: string, renumber: boolean): Promise<void> {
  const db = await libraryDb();
  const pages = await db.getAllFromIndex("pages", "by-chapter", chapterId);
  pages.sort((a, b) => a.sortOrder - b.sortOrder);
  if (renumber) {
    for (let i = 0; i < pages.length; i++) {
      if (pages[i].sortOrder !== i) {
        pages[i].sortOrder = i;
        await db.put("pages", pages[i]);
      }
    }
  }
  const ch = await db.get("chapters", chapterId);
  if (ch) {
    ch.pageIds = pages.map((p) => p.serverPageId);
    ch.updatedAt = new Date();
    await db.put("chapters", ch);
  }
}

export const useDownloadStore = create<DownloadState>((set, get) => ({
  status: "idle",
  chapterId: null,
  galleryId: null,
  total: 0,
  done: 0,
  failedIndices: [],

  startDownload: async (chapterId, galleryId, pageCount) => {
    if (get().status === "running") {
      throw new Error("A download is already in progress");
    }
    cancelled = false;
    set({
      status: "running",
      chapterId,
      galleryId,
      total: pageCount,
      done: 0,
      failedIndices: [],
    });

    const indices = Array.from({ length: pageCount }, (_, i) => i);
    const failed = await runIndices(chapterId, galleryId, indices, () =>
      set((s) => ({ done: s.done + 1 })),
    );

    await syncChapterPageIds(chapterId, failed.length === 0);
    set({ status: "settled", failedIndices: failed.sort((a, b) => a - b) });
  },

  retryFailed: async () => {
    const { chapterId, galleryId, failedIndices } = get();
    if (!chapterId || galleryId == null || failedIndices.length === 0) return;
    cancelled = false;
    set({ status: "running" });
    const stillFailed = await runIndices(chapterId, galleryId, failedIndices, () =>
      set((s) => ({ done: s.done + 1 })),
    );
    await syncChapterPageIds(chapterId, stillFailed.length === 0);
    set({ status: "settled", failedIndices: stillFailed.sort((a, b) => a - b) });
  },

  cancel: () => {
    cancelled = true;
  },

  reset: () => {
    cancelled = false;
    set({
      status: "idle",
      chapterId: null,
      galleryId: null,
      total: 0,
      done: 0,
      failedIndices: [],
    });
  },
}));
```

- [ ] **Step 4: Run test to verify it passes**

Run (from `neko-web/`): `npx vitest run src/stores/__tests__/downloadStore.test.ts`
Expected: PASS (4 passed).

- [ ] **Step 5: Typecheck**

Run (from `neko-web/`): `npx tsc -b --noEmit`
Expected: no new errors.

- [ ] **Step 6: Commit**

```bash
git add neko-web/src/stores/downloadStore.ts neko-web/src/stores/__tests__/downloadStore.test.ts
git commit -m "feat(web): downloadStore orchestration runner"
```

---

## Batch D — Web UI

### Task 8: CreateChapterDialog source-URL field + LibraryView wiring

**Files:**
- Modify: `neko-web/src/components/library/LibraryDialogs.tsx` (`CreateChapterDialog`)
- Modify: `neko-web/src/views/LibraryView.tsx` (handle the gallery on create + start download + navigate)
- Test: `neko-web/src/components/library/__tests__/CreateChapterDialog.test.tsx`

**Depends on:** Task 6 (`api.resolveGallery`). The LibraryView wiring also references Task 7's `useDownloadStore`.

- [ ] **Step 1: Create the test dir + write the failing test**

Create `neko-web/src/components/library/__tests__/CreateChapterDialog.test.tsx`:

```typescript
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import "@testing-library/jest-dom";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { CreateChapterDialog } from "../LibraryDialogs";

const resolveGallery = vi.fn();
vi.mock("../../../api/client", () => ({
  api: { resolveGallery: (...a: unknown[]) => resolveGallery(...a) },
}));

describe("CreateChapterDialog source URL", () => {
  beforeEach(() => { vi.useFakeTimers(); resolveGallery.mockReset(); });
  afterEach(() => { vi.useRealTimers(); });

  function setup() {
    const onSubmit = vi.fn();
    const onClose = vi.fn();
    render(<CreateChapterDialog open onClose={onClose} onSubmit={onSubmit} />);
    return { onSubmit, onClose };
  }

  it("shows a gallery preview after a valid URL is entered", async () => {
    resolveGallery.mockResolvedValue({
      galleryId: 1234567, title: "My Gallery", titleJapanese: null,
      language: "japanese", pageCount: 42,
    });
    setup();
    fireEvent.change(screen.getByPlaceholderText(/source url/i), {
      target: { value: "https://hitomi.la/reader/1234567.html" },
    });
    await vi.advanceTimersByTimeAsync(600);
    await waitFor(() => expect(screen.getByText(/My Gallery/)).toBeInTheDocument());
    expect(screen.getByText(/42 pages/)).toBeInTheDocument();
  });

  it("pre-fills the title from the gallery when title is empty", async () => {
    resolveGallery.mockResolvedValue({
      galleryId: 1, title: "Auto Title", titleJapanese: null, language: null, pageCount: 3,
    });
    setup();
    fireEvent.change(screen.getByPlaceholderText(/source url/i), {
      target: { value: "1" },
    });
    await vi.advanceTimersByTimeAsync(600);
    await waitFor(() =>
      expect(screen.getByPlaceholderText(/title/i)).toHaveValue("Auto Title"),
    );
  });

  it("shows an inline error when resolve fails", async () => {
    resolveGallery.mockRejectedValue(Object.assign(new Error("bad"), { status: 400 }));
    setup();
    fireEvent.change(screen.getByPlaceholderText(/source url/i), {
      target: { value: "garbage" },
    });
    await vi.advanceTimersByTimeAsync(600);
    await waitFor(() =>
      expect(screen.getByText(/couldn't read that link/i)).toBeInTheDocument(),
    );
  });

  it("submits gallery info alongside number/title when resolved", async () => {
    resolveGallery.mockResolvedValue({
      galleryId: 1234567, title: "G", titleJapanese: null, language: null, pageCount: 5,
    });
    const { onSubmit } = setup();
    fireEvent.change(screen.getByPlaceholderText(/source url/i), {
      target: { value: "1234567" },
    });
    await vi.advanceTimersByTimeAsync(600);
    await waitFor(() => expect(screen.getByText(/5 pages/)).toBeInTheDocument());
    fireEvent.click(screen.getByText("create"));
    expect(onSubmit).toHaveBeenCalledWith(
      1, "G",
      { galleryId: 1234567, pageCount: 5 },
    );
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run (from `neko-web/`): `npx vitest run src/components/library/__tests__/CreateChapterDialog.test.tsx`
Expected: FAIL — no "source url" input exists.

- [ ] **Step 3: Update `CreateChapterDialog`**

In `neko-web/src/components/library/LibraryDialogs.tsx`, replace the entire `CreateChapterDialog` (lines 211-259) with:

```typescript
export interface GallerySubmitInfo {
  galleryId: number;
  pageCount: number;
}

export function CreateChapterDialog({
  open,
  onClose,
  onSubmit,
}: DialogProps & {
  onSubmit: (number: number, title?: string, gallery?: GallerySubmitInfo) => void;
}) {
  const [number, setNumber] = useState("1");
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const [resolving, setResolving] = useState(false);
  const [gallery, setGallery] = useState<{ galleryId: number; title: string; pageCount: number } | null>(null);
  const [urlError, setUrlError] = useState<string | null>(null);
  // Track whether the user typed their own title so we don't clobber it.
  const titleTouched = useRef(false);

  // Reset everything when the dialog opens fresh.
  useEffect(() => {
    if (open) {
      setNumber("1"); setTitle(""); setUrl("");
      setGallery(null); setUrlError(null); setResolving(false);
      titleTouched.current = false;
    }
  }, [open]);

  // Debounced resolve when the URL changes.
  useEffect(() => {
    const trimmed = url.trim();
    if (!trimmed) { setGallery(null); setUrlError(null); setResolving(false); return; }
    setResolving(true);
    setUrlError(null);
    const handle = setTimeout(async () => {
      try {
        const info = await api.resolveGallery(trimmed);
        setGallery({ galleryId: info.galleryId, title: info.title, pageCount: info.pageCount });
        setUrlError(null);
        if (!titleTouched.current && info.title) setTitle(info.title);
      } catch (err) {
        setGallery(null);
        const status = (err as { status?: number }).status;
        setUrlError(status === 400 ? "Couldn't read that link" : "hitomi.la unreachable");
      } finally {
        setResolving(false);
      }
    }, 500);
    return () => clearTimeout(handle);
  }, [url]);

  const handleSubmit = () => {
    const num = parseFloat(number);
    if (isNaN(num)) return;
    onSubmit(
      num,
      title.trim() || undefined,
      gallery ? { galleryId: gallery.galleryId, pageCount: gallery.pageCount } : undefined,
    );
    onClose();
  };

  return (
    <DialogShell open={open} onClose={onClose}>
      <h2 className="mb-1 font-serif text-[20px] font-semibold text-ink">New chapter</h2>
      <p className="mb-5 font-serif italic text-[12px] text-ink-3">A new folder of pages to translate.</p>
      <input
        className={inputClass}
        placeholder="Chapter number"
        type="number"
        step="0.5"
        value={number}
        onChange={(e) => setNumber(e.target.value)}
        autoFocus
        onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
      />
      <input
        className={inputClass}
        placeholder="Title (optional)"
        value={title}
        onChange={(e) => { titleTouched.current = true; setTitle(e.target.value); }}
        onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
      />
      <input
        className={inputClass}
        placeholder="Source URL (optional — hitomi.la gallery)"
        value={url}
        onChange={(e) => setUrl(e.target.value)}
      />
      {resolving && (
        <p className="mb-3 -mt-1 font-serif italic text-[12px] text-ink-3">Reading link…</p>
      )}
      {gallery && !resolving && (
        <p className="mb-3 -mt-1 font-serif italic text-[12px] text-ink-2">
          “{gallery.title}” · {gallery.pageCount} pages
        </p>
      )}
      {urlError && !resolving && (
        <p className="mb-3 -mt-1 font-serif italic text-[12px] text-hanko-dk">{urlError}</p>
      )}
      <div className="flex justify-end gap-2 mt-4">
        <InkButton variant="ghost" small onClick={onClose}>
          cancel
        </InkButton>
        <InkButton variant="primary" small onClick={handleSubmit}>
          create
        </InkButton>
      </div>
    </DialogShell>
  );
}
```

Add the needed imports at the top of `LibraryDialogs.tsx` — change line 1 to include `useRef`, and add the api import after the existing imports (after line 3):

```typescript
import { useEffect, useRef, useState } from "react";
import InkButton from "../shared/InkButton";
import type { Series } from "../../db/libraryDb";
import { api } from "../../api/client";
```

- [ ] **Step 4: Run test to verify it passes**

Run (from `neko-web/`): `npx vitest run src/components/library/__tests__/CreateChapterDialog.test.tsx`
Expected: PASS (4 passed).

- [ ] **Step 5: Wire LibraryView to start the download and navigate**

In `neko-web/src/views/LibraryView.tsx`:

Add imports — `useNavigate` from react-router and the download store (after line 27, `import { useToastStore } from "../stores/toastStore";`):

```typescript
import { useNavigate } from "react-router";
import { useDownloadStore } from "../stores/downloadStore";
import type { GallerySubmitInfo } from "../components/library/LibraryDialogs";
```

Add `const navigate = useNavigate();` next to the other hooks (after line 36, `const toast = useToastStore((s) => s.show);`).

Replace `handleCreateChapter` (lines 111-125) with:

```typescript
  const handleCreateChapter = async (number: number, title?: string, gallery?: GallerySubmitInfo) => {
    if (!pendingChapterSeriesId) return;
    const db = await libraryDb();
    const chapterId = crypto.randomUUID();
    await db.put("chapters", {
      id: chapterId,
      seriesId: pendingChapterSeriesId,
      number,
      title,
      pageIds: [],
      createdAt: new Date(),
      updatedAt: new Date(),
    });
    setPendingChapterSeriesId(null);
    if (gallery) {
      // Kick off the download in the background and jump into the chapter so
      // the user watches tiles fill in. Errors surface as a toast.
      useDownloadStore
        .getState()
        .startDownload(chapterId, gallery.galleryId, gallery.pageCount)
        .catch((err) => toast(`Download failed: ${(err as Error).message}`, "error"));
      navigate(`/chapter/${chapterId}`);
    } else {
      refresh();
    }
  };
```

- [ ] **Step 6: Typecheck + run the dialog test again**

Run (from `neko-web/`): `npx tsc -b --noEmit`
Expected: no new errors.

Run (from `neko-web/`): `npx vitest run src/components/library/__tests__/CreateChapterDialog.test.tsx`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add neko-web/src/components/library/LibraryDialogs.tsx neko-web/src/views/LibraryView.tsx neko-web/src/components/library/__tests__/CreateChapterDialog.test.tsx
git commit -m "feat(web): chapter-from-URL dialog field + library wiring"
```

---

### Task 9: ChapterView download banner + live fill-in

**Files:**
- Modify: `neko-web/src/views/ChapterView.tsx`
- Test: `neko-web/src/views/__tests__/ChapterViewDownload.test.tsx`

**Depends on:** Task 7 (`useDownloadStore`). Independent of Task 8 (different files), so may run in parallel with Task 8.

- [ ] **Step 1: Write the failing test**

Create `neko-web/src/views/__tests__/ChapterViewDownload.test.tsx`:

```typescript
import { describe, it, expect, vi, beforeEach } from "vitest";
import "@testing-library/jest-dom";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router";
import "fake-indexeddb/auto";
import { libraryDb, _resetDbForTesting } from "../../db/libraryDb";
import { useDownloadStore } from "../../stores/downloadStore";

vi.mock("../../api/client", () => ({
  api: { getPage: vi.fn(async () => ({ completedStages: [] })) },
}));

import ChapterView from "../ChapterView";

async function seed() {
  const db = await libraryDb();
  await db.put("series", {
    id: "s1", name: "S", sourceLanguage: "ja", targetLanguage: "en",
    createdAt: new Date(), updatedAt: new Date(),
  });
  await db.put("chapters", {
    id: "ch1", seriesId: "s1", number: 1, pageIds: [],
    createdAt: new Date(), updatedAt: new Date(),
  });
}

function renderAt() {
  return render(
    <MemoryRouter initialEntries={["/chapter/ch1"]}>
      <Routes>
        <Route path="/chapter/:chapterId" element={<ChapterView />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("ChapterView download banner", () => {
  beforeEach(async () => {
    _resetDbForTesting();
    indexedDB = new IDBFactory();
    useDownloadStore.getState().reset();
    await seed();
  });

  it("shows a progress banner while a download targets this chapter", async () => {
    useDownloadStore.setState({
      status: "running", chapterId: "ch1", galleryId: 1, total: 42, done: 12, failedIndices: [],
    });
    renderAt();
    expect(await screen.findByText(/Downloading 12\/42/)).toBeInTheDocument();
  });

  it("shows a retry banner when settled with failures", async () => {
    useDownloadStore.setState({
      status: "settled", chapterId: "ch1", galleryId: 1, total: 42, done: 42, failedIndices: [3, 7],
    });
    renderAt();
    expect(await screen.findByText(/2 pages failed/)).toBeInTheDocument();
    expect(screen.getByText(/Retry/)).toBeInTheDocument();
  });

  it("shows no banner for a different chapter's download", async () => {
    useDownloadStore.setState({
      status: "running", chapterId: "other", galleryId: 1, total: 10, done: 1, failedIndices: [],
    });
    renderAt();
    // Banner text must not appear for this chapter.
    await screen.findByText(/0 pages/); // the normal chapter stats line renders
    expect(screen.queryByText(/Downloading/)).not.toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run (from `neko-web/`): `npx vitest run src/views/__tests__/ChapterViewDownload.test.tsx`
Expected: FAIL — no banner text rendered.

- [ ] **Step 3: Subscribe to the download store and render the banner**

In `neko-web/src/views/ChapterView.tsx`:

Add the import (after line 27, the `makeThumbnail` import added in Task 5):

```typescript
import { useDownloadStore } from "../stores/downloadStore";
```

Inside the component, after the `fileInputRef` declaration (line 66), add subscriptions:

```typescript
  const dl = useDownloadStore();
  const dlActive = dl.chapterId === chapterId && dl.status !== "idle";
```

Re-query pages as the download progresses — add a `useEffect` after the existing `useEffect(() => { refresh(); }, [refresh]);` (line 92):

```typescript
  // While a download targets this chapter, re-query as pages land.
  useEffect(() => {
    if (dl.chapterId === chapterId && dl.status !== "idle") {
      refresh();
    }
  }, [dl.done, dl.status, dl.chapterId, chapterId, refresh]);
```

Render the banner — insert just inside `<main>` (before the grid `<div>` at line 321), or directly above `<main>`. Place it right after the closing `</div>` of the stats/actions bar (after line 318) and before `<main`:

```typescript
      {dlActive && (
        <div className="px-10 py-2 bg-cream border-b border-ink-3/20 flex items-center justify-between">
          {dl.status === "running" ? (
            <>
              <span className="font-serif italic text-[13px] text-ink-2">
                Downloading {dl.done}/{dl.total} pages…
              </span>
              <InkButton variant="ghost" small onClick={() => dl.cancel()}>
                Cancel
              </InkButton>
            </>
          ) : dl.failedIndices.length > 0 ? (
            <>
              <span className="font-serif italic text-[13px] text-hanko-dk">
                {dl.failedIndices.length} page{dl.failedIndices.length === 1 ? "" : "s"} failed
              </span>
              <InkButton
                variant="ghost"
                small
                onClick={() => dl.retryFailed().then(() => refresh())}
              >
                Retry
              </InkButton>
            </>
          ) : (
            <span className="font-serif italic text-[13px] text-ink-2">
              Download complete · {dl.total} pages
            </span>
          )}
        </div>
      )}
```

- [ ] **Step 4: Run test to verify it passes**

Run (from `neko-web/`): `npx vitest run src/views/__tests__/ChapterViewDownload.test.tsx`
Expected: PASS (3 passed).

- [ ] **Step 5: Typecheck**

Run (from `neko-web/`): `npx tsc -b --noEmit`
Expected: no new errors.

- [ ] **Step 6: Commit**

```bash
git add neko-web/src/views/ChapterView.tsx neko-web/src/views/__tests__/ChapterViewDownload.test.tsx
git commit -m "feat(web): ChapterView download banner + live fill-in"
```

---

## Batch E — Final verification & review

### Task 10: Full-suite verification

- [ ] **Step 1: Run the entire server suite**

Run (from `neko-server/`): `../venv/Scripts/python.exe -m pytest -q`
Expected: PASS (all pre-existing + new tests green).

- [ ] **Step 2: Run the entire web suite**

Run (from `neko-web/`): `npx vitest run`
Expected: PASS (all pre-existing + new tests green).

- [ ] **Step 3: Web typecheck + lint delta**

Run (from `neko-web/`): `npx tsc -b --noEmit`
Expected: no new errors.

Run (from `neko-web/`): `npx eslint src`
Expected: no NEW errors beyond the known pre-existing baseline (~20 errors, incl. `react-hooks/set-state-in-effect` in WorkspaceView). The debounced-resolve `useEffect` in `CreateChapterDialog` calls `setState` inside an effect — if eslint flags it under `set-state-in-effect`, that matches the existing codebase pattern; leave consistent and note it in the review.

- [ ] **Step 4: Dispatch the final whole-feature code review**

Use superpowers:subagent-driven-development's final review step (or superpowers:requesting-code-review) over the full diff from this plan. Confirm against the spec at `docs/superpowers/specs/2026-06-11-chapter-from-url-design.md`:
- URL never used as a fetch target (only numeric-id-derived URLs hit the network).
- Gallery order preserved; contiguous renumber only on failure-free settle.
- `POST /gallery/pages` response is byte-identical to `POST /pages`.
- One active download at a time; second start rejected.

- [ ] **Step 5: Finish the branch**

Use superpowers:finishing-a-development-branch.

---

## Notes on parallel dispatch (for the orchestrator)

- **Highest-value parallelism:** run **Batch A (server)** and **Batch B (web foundation)** concurrently — they share no files and no language. That is the main win; the feature's two halves build at once.
- **Within Batch A:** Tasks 1-3 all edit `neko-server/neko/sources/hitomi.py`. Do **not** dispatch them to three parallel subagents (write conflict). Assign all three to a **single server-sources subagent** in sequence (T1→T2→T3), then T4 as its own task. Reviews still happen per-task.
- **Within Batch B:** Tasks 5 and 6 touch disjoint files (`util/` + `ChapterView` vs `api/`) → safe to parallelize.
- **Batch D:** Tasks 8 and 9 touch disjoint files (`LibraryDialogs`/`LibraryView` vs `ChapterView`) → safe to parallelize. Both depend on Batches B+C being merged first.
- Each task remains independently committable and test-gated, so a conflict or failure in one never corrupts another.
