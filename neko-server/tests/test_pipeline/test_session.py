"""Tests for neko.pipeline.session."""
from __future__ import annotations

import asyncio
import json
import pytest
import numpy as np
from pathlib import Path

from neko.core.enums import PipelineStage, RegionType, BlockType
from neko.core.models import (
    DetectionResult,
    FontHints,
    RecognizedText,
    TextRegion,
    TranslatedText,
)
from neko.pipeline.session import PageSession, SessionManager


def make_image():
    import struct, zlib
    raw = b'\x00\xff\xff\xff'
    compressed = zlib.compress(raw)
    def chunk(ctype, data):
        c = ctype + data
        return struct.pack('>I', len(data)) + c + struct.pack('>I', zlib.crc32(c) & 0xffffffff)
    return (
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
        + chunk(b'IDAT', compressed)
        + chunk(b'IEND', b'')
    )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def manager(tmp_path):
    return SessionManager(tmp_path)


@pytest.fixture
def sample_image():
    """Minimal valid PNG bytes (from conftest pattern)."""
    import struct, zlib
    raw = b'\x00\xff\xff\xff'
    compressed = zlib.compress(raw)
    def chunk(ctype, data):
        c = ctype + data
        return struct.pack('>I', len(data)) + c + struct.pack('>I', zlib.crc32(c) & 0xffffffff)
    return (
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
        + chunk(b'IDAT', compressed)
        + chunk(b'IEND', b'')
    )


@pytest.fixture
def sample_region():
    return TextRegion(
        bounding_box=(10.0, 20.0, 100.0, 50.0),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=0.95,
    )


@pytest.fixture
def sample_detection(sample_region):
    mask = np.zeros((100, 100), dtype=np.uint8)
    mask[20:50, 10:100] = 255
    return DetectionResult(regions=[sample_region], mask=mask)


# ---------------------------------------------------------------------------
# PageSession properties
# ---------------------------------------------------------------------------

def test_new_session_has_unique_id(sample_image):
    s1 = PageSession(sample_image)
    s2 = PageSession(sample_image)
    assert s1.id != s2.id


def test_new_session_has_no_artifacts(sample_image):
    s = PageSession(sample_image)
    assert s.completed_stages == []
    assert s.regions is None
    assert s.recognized_texts is None
    assert s.translated_texts is None
    assert s.bubble_mask is None
    assert s.cleaned_image is None
    assert s.final_image is None


def test_regions_property(sample_image, sample_detection):
    s = PageSession(sample_image)
    s.artifacts[PipelineStage.DETECT] = sample_detection
    assert s.regions == sample_detection.regions


def test_bubble_mask_property(sample_image, sample_detection):
    s = PageSession(sample_image)
    s.artifacts[PipelineStage.DETECT] = sample_detection
    assert np.array_equal(s.bubble_mask, sample_detection.mask)


def test_recognized_texts_property(sample_image, sample_region):
    s = PageSession(sample_image)
    texts = [RecognizedText(region=sample_region, text="hello", confidence=0.9)]
    s.artifacts[PipelineStage.OCR] = texts
    assert s.recognized_texts == texts


def test_translated_texts_property(sample_image, sample_region):
    s = PageSession(sample_image)
    ocr = RecognizedText(region=sample_region, text="hello", confidence=0.9)
    translated = [TranslatedText(original=ocr, translated_text="こんにちは")]
    s.artifacts[PipelineStage.TRANSLATE] = translated
    assert s.translated_texts == translated


def test_cleaned_image_property(sample_image):
    s = PageSession(sample_image)
    s.artifacts[PipelineStage.INPAINT] = b"cleaned"
    assert s.cleaned_image == b"cleaned"


def test_final_image_property(sample_image):
    s = PageSession(sample_image)
    s.artifacts[PipelineStage.RENDER] = b"rendered"
    assert s.final_image == b"rendered"


def test_completed_stages(sample_image, sample_detection):
    s = PageSession(sample_image)
    s.artifacts[PipelineStage.DETECT] = sample_detection
    s.artifacts[PipelineStage.INPAINT] = b"x"
    stages = s.completed_stages
    assert PipelineStage.DETECT in stages
    assert PipelineStage.INPAINT in stages
    assert len(stages) == 2


# ---------------------------------------------------------------------------
# SessionManager — CRUD
# ---------------------------------------------------------------------------

def test_create_registers_session(manager, sample_image):
    s = manager.create(sample_image)
    assert manager.get(s.id) is s


def test_get_missing_raises(manager):
    with pytest.raises(KeyError):
        manager.get("nonexistent-id")


def test_delete_removes_session(manager, sample_image):
    s = manager.create(sample_image)
    manager.delete(s.id)
    with pytest.raises(KeyError):
        manager.get(s.id)


def test_delete_missing_raises(manager):
    with pytest.raises(KeyError):
        manager.delete("nonexistent-id")


def test_list_returns_summaries(manager, sample_image):
    s1 = manager.create(sample_image)
    s2 = manager.create(sample_image)
    summaries = manager.list()
    ids = {s.id for s in summaries}
    assert s1.id in ids
    assert s2.id in ids


def test_list_empty(manager):
    assert manager.list() == []


# ---------------------------------------------------------------------------
# Save / load round-trip
# ---------------------------------------------------------------------------

def test_save_and_load_basic(manager, sample_image, tmp_path):
    session = manager.create(sample_image)
    manager.save(session.id, tmp_path / "page")
    loaded = manager.load(tmp_path / "page")

    # New ID, same image
    assert loaded.id != session.id
    assert loaded.image == sample_image
    # created_at preserved
    assert loaded.created_at == session.created_at


def test_save_and_load_with_detect(manager, sample_image, sample_detection, tmp_path):
    session = manager.create(sample_image)
    session.artifacts[PipelineStage.DETECT] = sample_detection

    manager.save(session.id, tmp_path / "page")
    loaded = manager.load(tmp_path / "page")

    assert PipelineStage.DETECT in loaded.artifacts
    assert len(loaded.regions) == len(sample_detection.regions)
    assert np.array_equal(loaded.bubble_mask, sample_detection.mask)


def test_save_and_load_with_ocr(manager, sample_image, sample_region, tmp_path):
    session = manager.create(sample_image)
    texts = [RecognizedText(region=sample_region, text="テスト", confidence=0.88)]
    session.artifacts[PipelineStage.OCR] = texts

    manager.save(session.id, tmp_path / "page")
    loaded = manager.load(tmp_path / "page")

    assert PipelineStage.OCR in loaded.artifacts
    assert loaded.recognized_texts[0].text == "テスト"


def test_save_and_load_with_translate(manager, sample_image, sample_region, tmp_path):
    session = manager.create(sample_image)
    ocr = RecognizedText(region=sample_region, text="テスト", confidence=0.9)
    translated = [TranslatedText(original=ocr, translated_text="Test")]
    session.artifacts[PipelineStage.TRANSLATE] = translated

    manager.save(session.id, tmp_path / "page")
    loaded = manager.load(tmp_path / "page")

    assert loaded.translated_texts[0].translated_text == "Test"


def test_save_and_load_with_inpaint_and_render(manager, sample_image, tmp_path):
    session = manager.create(sample_image)
    session.artifacts[PipelineStage.INPAINT] = b"\x89PNG_inpainted"
    session.artifacts[PipelineStage.RENDER] = b"\x89PNG_rendered"

    manager.save(session.id, tmp_path / "page")
    loaded = manager.load(tmp_path / "page")

    assert loaded.cleaned_image == b"\x89PNG_inpainted"
    assert loaded.final_image == b"\x89PNG_rendered"


def test_load_creates_new_session_id(manager, sample_image, tmp_path):
    session = manager.create(sample_image)
    manager.save(session.id, tmp_path / "page")
    loaded = manager.load(tmp_path / "page")
    assert loaded.id != session.id
    # Both exist in the manager
    assert manager.get(session.id) is session
    assert manager.get(loaded.id) is loaded


def test_save_and_load_detect_no_mask(manager, sample_image, sample_region, tmp_path):
    session = manager.create(sample_image)
    detection = DetectionResult(regions=[sample_region], mask=None)
    session.artifacts[PipelineStage.DETECT] = detection

    manager.save(session.id, tmp_path / "page")
    loaded = manager.load(tmp_path / "page")

    assert loaded.bubble_mask is None
    assert len(loaded.regions) == 1


# ---------------------------------------------------------------------------
# Disk-backed create()
# ---------------------------------------------------------------------------

def test_create_writes_manifest_and_image(tmp_path, sample_image):
    mgr = SessionManager(tmp_path)
    session = mgr.create(sample_image)

    session_dir = tmp_path / session.id
    assert session_dir.is_dir()
    assert (session_dir / "image.png").read_bytes() == sample_image

    manifest = json.loads((session_dir / "manifest.json").read_text())
    assert manifest["version"] == 1
    assert manifest["id"] == session.id
    assert manifest["created_at"] == session.created_at.isoformat()
    assert manifest["stages"] == []


# ---------------------------------------------------------------------------
# persist_stage
# ---------------------------------------------------------------------------


def test_persist_stage_ocr_writes_json(tmp_path, sample_image, sample_region):
    mgr = SessionManager(tmp_path)
    session = mgr.create(sample_image)
    texts = [RecognizedText(region=sample_region, text="hi", confidence=0.9)]

    asyncio.run(mgr.persist_stage(session.id, PipelineStage.OCR, texts))

    # In-memory updated
    assert session.artifacts[PipelineStage.OCR] == texts
    # File written
    assert (tmp_path / session.id / "ocr.json").exists()
    # Manifest reflects new stage
    manifest = json.loads((tmp_path / session.id / "manifest.json").read_text())
    assert "ocr" in manifest["stages"]


def test_persist_stage_detect_writes_mask(tmp_path, sample_image, sample_detection):
    mgr = SessionManager(tmp_path)
    session = mgr.create(sample_image)

    asyncio.run(mgr.persist_stage(session.id, PipelineStage.DETECT, sample_detection))

    assert (tmp_path / session.id / "detect.json").exists()
    assert (tmp_path / session.id / "detect_mask.npy").exists()


def test_persist_stage_inpaint_writes_png(tmp_path, sample_image):
    mgr = SessionManager(tmp_path)
    session = mgr.create(sample_image)

    asyncio.run(mgr.persist_stage(session.id, PipelineStage.INPAINT, b"\x89PNG_fake"))
    assert (tmp_path / session.id / "inpaint.png").read_bytes() == b"\x89PNG_fake"


def test_persist_stage_unknown_page_raises(tmp_path):
    mgr = SessionManager(tmp_path)
    with pytest.raises(KeyError):
        asyncio.run(mgr.persist_stage("nope", PipelineStage.DETECT, None))


@pytest.mark.asyncio
async def test_persist_stage_concurrent_calls_complete_consistently(tmp_path, sample_image, sample_region):
    """Two concurrent persist_stage calls for the same page complete cleanly
    and both stages end up in the manifest. This does not prove lock
    behavior — today's sync write body has no internal await — but it
    catches regressions where concurrent persists corrupt the manifest.
    """
    mgr = SessionManager(tmp_path)
    session = mgr.create(sample_image)

    detection = DetectionResult(
        regions=[sample_region], mask=None, metadata={}
    )
    texts = [RecognizedText(region=sample_region, text="x", confidence=0.5)]

    await asyncio.gather(
        mgr.persist_stage(session.id, PipelineStage.DETECT, detection),
        # OCR depends on DETECT in real flow but the persist_stage API does
        # not enforce dependencies — that's the scheduler's job.
        mgr.persist_stage(session.id, PipelineStage.OCR, texts),
    )

    manifest = json.loads((tmp_path / session.id / "manifest.json").read_text())
    stages = set(manifest["stages"])
    assert stages == {"detect", "ocr"}


@pytest.mark.asyncio
async def test_persist_stage_lock_serializes_critical_section(tmp_path, sample_image, sample_region):
    """Lock prevents two persist_stage critical sections from overlapping.

    We force a yield inside the critical section by monkeypatching
    _write_manifest to await asyncio.sleep(0). Without the lock, both
    coroutines could enter the critical section concurrently; with the
    lock, each fully completes before the other starts.
    """
    mgr = SessionManager(tmp_path)
    session = mgr.create(sample_image)
    detection = DetectionResult(regions=[sample_region], mask=None, metadata={})
    texts = [RecognizedText(region=sample_region, text="x", confidence=0.5)]

    in_critical: list[str] = []
    max_concurrent = 0
    original = mgr._write_manifest

    async def yielding_write(sess, directory):
        in_critical.append("enter")
        nonlocal max_concurrent
        max_concurrent = max(max_concurrent, in_critical.count("enter") - in_critical.count("exit"))
        await asyncio.sleep(0)  # surrender control
        original(sess, directory)
        in_critical.append("exit")

    # Monkeypatch _write_manifest with an async version
    mgr._write_manifest = yielding_write  # type: ignore[assignment]

    # persist_stage will `await` the manifest writer; with the lock,
    # only one task is inside at a time.
    await asyncio.gather(
        mgr.persist_stage(session.id, PipelineStage.DETECT, detection),
        mgr.persist_stage(session.id, PipelineStage.OCR, texts),
    )

    assert max_concurrent == 1, "Lock did not serialize critical sections"


# ---------------------------------------------------------------------------
# SessionManager.delete — on-disk cleanup
# ---------------------------------------------------------------------------

def test_delete_removes_directory(tmp_path, sample_image):
    mgr = SessionManager(tmp_path)
    session = mgr.create(sample_image)
    session_dir = tmp_path / session.id
    assert session_dir.exists()

    mgr.delete(session.id)
    assert not session_dir.exists()


# ---------------------------------------------------------------------------
# hydrate
# ---------------------------------------------------------------------------

def test_hydrate_empty_directory(tmp_path):
    mgr = SessionManager(tmp_path)
    mgr.hydrate()
    assert mgr.list() == []


def test_hydrate_restores_session_with_image_only(tmp_path, sample_image):
    # Manager A creates + persists
    mgr_a = SessionManager(tmp_path)
    session = mgr_a.create(sample_image)

    # Manager B starts cold and hydrates
    mgr_b = SessionManager(tmp_path)
    mgr_b.hydrate()

    restored = mgr_b.get(session.id)
    assert restored.id == session.id
    assert restored.image == sample_image
    assert restored.completed_stages == []


def test_hydrate_restores_session_with_artifacts(tmp_path, sample_image, sample_detection, sample_region):
    mgr_a = SessionManager(tmp_path)
    session = mgr_a.create(sample_image)
    asyncio.run(mgr_a.persist_stage(session.id, PipelineStage.DETECT, sample_detection))
    asyncio.run(mgr_a.persist_stage(
        session.id,
        PipelineStage.OCR,
        [RecognizedText(region=sample_region, text="hi", confidence=0.9)],
    ))

    mgr_b = SessionManager(tmp_path)
    mgr_b.hydrate()

    restored = mgr_b.get(session.id)
    assert PipelineStage.DETECT in restored.artifacts
    assert PipelineStage.OCR in restored.artifacts
    assert np.array_equal(restored.bubble_mask, sample_detection.mask)


def test_hydrate_skips_bad_session(tmp_path, sample_image):
    # Good session
    mgr_a = SessionManager(tmp_path)
    good = mgr_a.create(sample_image)

    # Bad session — manifest is corrupt
    bad_dir = tmp_path / "corrupt-id"
    bad_dir.mkdir()
    (bad_dir / "manifest.json").write_text("{not valid json")

    mgr_b = SessionManager(tmp_path)
    mgr_b.hydrate()

    assert mgr_b.get(good.id).id == good.id
    with pytest.raises(KeyError):
        mgr_b.get("corrupt-id")


def test_hydrate_removes_orphan_tmp_files(tmp_path, sample_image):
    mgr_a = SessionManager(tmp_path)
    session = mgr_a.create(sample_image)
    orphan = tmp_path / session.id / "ocr.json.tmp"
    orphan.write_bytes(b"junk")

    mgr_b = SessionManager(tmp_path)
    mgr_b.hydrate()

    assert not orphan.exists()


# ---------------------------------------------------------------------------
# FontHints serialization round-trip
# ---------------------------------------------------------------------------

class TestSessionFontHintsSerialization:
    @pytest.mark.asyncio
    async def test_persist_and_reload_font_hints(self, tmp_path):
        sm = SessionManager(tmp_path)
        session = sm.create(make_image())

        fh = FontHints(
            text_color=(0, 0, 0),
            stroke_color=(255, 255, 255),
            stroke_width=2.0,
            font_size=24.0,
            line_spacing=1.2,
            direction="vertical",
            angle=5.0,
        )
        region = TextRegion(
            bounding_box=(10.0, 20.0, 100.0, 50.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.95,
            font_hints=fh,
        )
        result = DetectionResult(regions=[region], mask=None)
        await sm.persist_stage(session.id, PipelineStage.DETECT, result)

        # Reload from disk
        sm2 = SessionManager(tmp_path)
        sm2.hydrate()
        reloaded = sm2.get(session.id)
        reloaded_result = reloaded.artifacts[PipelineStage.DETECT]

        assert reloaded_result.regions[0].font_hints is not None
        assert reloaded_result.regions[0].font_hints.text_color == (0, 0, 0)
        assert reloaded_result.regions[0].font_hints.font_size == 24.0
        assert reloaded_result.regions[0].font_hints.direction == "vertical"

    @pytest.mark.asyncio
    async def test_persist_region_without_font_hints(self, tmp_path):
        sm = SessionManager(tmp_path)
        session = sm.create(make_image())

        region = TextRegion(
            bounding_box=(10.0, 20.0, 100.0, 50.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.95,
        )
        result = DetectionResult(regions=[region], mask=None)
        await sm.persist_stage(session.id, PipelineStage.DETECT, result)

        sm2 = SessionManager(tmp_path)
        sm2.hydrate()
        reloaded = sm2.get(session.id)
        reloaded_result = reloaded.artifacts[PipelineStage.DETECT]
        assert reloaded_result.regions[0].font_hints is None

    @pytest.mark.asyncio
    async def test_persist_with_mask_and_font_hints(self, tmp_path):
        sm = SessionManager(tmp_path)
        session = sm.create(make_image())

        fh = FontHints(
            text_color=(128, 64, 32),
            stroke_color=(0, 0, 0),
            stroke_width=0.0,
            font_size=16.0,
            line_spacing=1.0,
            direction="horizontal",
            angle=0.0,
        )
        region = TextRegion(
            bounding_box=(10.0, 20.0, 100.0, 50.0),
            region_type=RegionType.BUBBLE,
            block_type=BlockType.TEXT,
            confidence=0.95,
            font_hints=fh,
        )
        mask = np.ones((100, 200), dtype=np.uint8) * 255
        result = DetectionResult(regions=[region], mask=mask)
        await sm.persist_stage(session.id, PipelineStage.DETECT, result)

        sm2 = SessionManager(tmp_path)
        sm2.hydrate()
        reloaded = sm2.get(session.id)
        reloaded_result = reloaded.artifacts[PipelineStage.DETECT]

        assert reloaded_result.mask is not None
        assert reloaded_result.mask.shape == (100, 200)
        assert reloaded_result.regions[0].font_hints.text_color == (128, 64, 32)


def test_create_writes_thumbnail(tmp_path):
    from PIL import Image
    from io import BytesIO
    # 800x1200 white PNG so the thumbnail actually downscales
    img = Image.new("RGB", (800, 1200), color="white")
    buf = BytesIO()
    img.save(buf, format="PNG")
    image_bytes = buf.getvalue()

    manager = SessionManager(tmp_path)
    session = manager.create(image_bytes)

    thumb_path = tmp_path / session.id / "thumbnail.jpg"
    assert thumb_path.exists(), "thumbnail.jpg must be written next to image.png"
    thumb = Image.open(thumb_path)
    assert thumb.format == "JPEG"
    assert thumb.width == 400, "target width is 400px"
    assert thumb.height < 1200, "must be downscaled"


def test_save_load_preserves_thumbnail(tmp_path):
    from PIL import Image
    from io import BytesIO
    img = Image.new("RGB", (800, 1200), color="white")
    buf = BytesIO()
    img.save(buf, format="PNG")
    image_bytes = buf.getvalue()

    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    archive_dir = tmp_path / "archive"

    manager = SessionManager(sessions_dir)
    page_id = manager.create(image_bytes).id
    manager.save(page_id, archive_dir)
    assert (archive_dir / "thumbnail.jpg").exists()

    fresh = SessionManager(tmp_path / "fresh")
    new_session = fresh.load(archive_dir)
    new_thumb = (tmp_path / "fresh" / new_session.id / "thumbnail.jpg")
    assert new_thumb.exists(), "thumbnail must be re-written under the new session id"
