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
        return httpx.Response(200, content=b"\x89PNGdata")

    gg = hitomi.GGContext(codes={1}, flag=False, prefix="a/")
    f = hitomi.GalleryFile(hash="aaa111", name="01.jpg", width=1, height=1, haswebp=True)
    async with _client(handler) as client:
        data = await hitomi.download_image(f, gg, client=client)

    assert data == b"\x89PNGdata"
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


GG_JS_MINIMAL = "b: 'p/'\ncase 1:\ncase 2:\nvar o = 0;"


async def test_fetch_gg_context_parses_fields():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/gg.js"
        return httpx.Response(200, text=GG_JS_MINIMAL)

    async with _client(handler) as client:
        gg = await hitomi.fetch_gg_context(client=client)

    assert gg.codes == {1, 2}
    assert gg.flag is True
    assert gg.prefix == "p/"


async def test_fetch_gg_context_is_cached():
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, text=GG_JS_MINIMAL)

    async with _client(handler) as client:
        await hitomi.fetch_gg_context(client=client)
        await hitomi.fetch_gg_context(client=client)

    assert calls == 1
