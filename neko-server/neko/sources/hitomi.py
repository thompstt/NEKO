"""hitomi.la gallery resolution and image download.

A Python port of the resolve flow used by the node-hitomi package
(media.cjs / hitomi.cjs / gallery.cjs). All upstream URLs are built from a
numeric gallery id only; the user-supplied URL is never fetched, so there is
no SSRF surface.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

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
