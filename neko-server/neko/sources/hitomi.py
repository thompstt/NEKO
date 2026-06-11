"""hitomi.la gallery resolution and image download.

A Python port of the resolve flow used by the node-hitomi package
(media.cjs / hitomi.cjs / gallery.cjs). All upstream URLs are built from a
numeric gallery id only; the user-supplied URL is never fetched, so there is
no SSRF surface.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass

import httpx

log = logging.getLogger(__name__)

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


BASE_DOMAIN = "gold-usergeneratedcontent.net"
RESOURCE_DOMAIN = "ltn." + BASE_DOMAIN
FRONT_DOMAIN = "hitomi.la"


@dataclass(frozen=True)
class GGContext:
    """Parsed gg.js routing table: subdomain codes, suffix flag, path prefix."""
    codes: frozenset[int]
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


_CASE_RE = re.compile(r"\bcase\s+(\d+):")
_O_RE = re.compile(r"var\s+o\s*=\s*(\d+)\s*;")
_B_RE = re.compile(r"b:\s*'([^']*)'")


def parse_gg(text: str) -> GGContext:
    """Parse gg.js text into a GGContext.

    Mirrors node-hitomi/hitomi.cjs: `case N:` lines become the code set,
    `var o = N;` becomes the suffix flag (stored as ``not N``), and the
    ``b: '...'`` literal is the path prefix. Raises ``ValueError`` if any
    piece is missing.
    """
    codes = frozenset(int(m.group(1)) for m in _CASE_RE.finditer(text))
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
    # The payload is `var galleryinfo = {...}` - strip the assignment prefix.
    brace = raw_text.find("{")
    if brace == -1:
        raise HitomiError("gallery info: no JSON object found")
    try:
        data = json.loads(raw_text[brace:])
        files = []
        for f in data.get("files", []):
            h = f.get("hash", "")
            if not h:
                raise HitomiError("gallery info: file entry missing hash")
            files.append(GalleryFile(
                hash=h,
                name=f.get("name", ""),
                width=int(f.get("width", 0)),
                height=int(f.get("height", 0)),
                haswebp=bool(f.get("haswebp", 1)),
            ))
        return GalleryInfo(
            id=int(data["id"]),
            title=data.get("title", ""),
            title_japanese=data.get("japanese_title"),
            language=data.get("language"),
            files=files,
        )
    except HitomiError:
        raise
    except (KeyError, ValueError, json.JSONDecodeError) as exc:
        raise HitomiError(f"failed to parse gallery info: {exc}") from exc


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
            if 400 <= resp.status_code < 500 and resp.status_code != 429:
                raise HitomiError(f"image fetch {url} failed: {resp.status_code}")
            last_exc = HitomiError(f"image fetch {url} status {resp.status_code}")
        except httpx.HTTPError as exc:
            last_exc = exc
        if attempt < max_attempts and base_backoff > 0:
            # Exponential backoff; deterministic (no jitter) to keep tests simple.
            await asyncio.sleep(base_backoff * (2 ** (attempt - 1)))
    raise HitomiError(f"image fetch {url} failed after {max_attempts} attempts: {last_exc}")
