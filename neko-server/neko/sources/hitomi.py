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
