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
