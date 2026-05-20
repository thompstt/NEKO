"""Tests for the pages API router."""
from __future__ import annotations

import io
import json

import numpy as np
import pytest
from PIL import Image

from neko.core.enums import PipelineStage, RegionType, BlockType
from neko.core.models import DetectionResult, TextRegion, FontHints


# All tests use the pages_client fixture from test_api/conftest.py


async def test_upload_returns_201(pages_client, sample_image_bytes):
    resp = await pages_client.post(
        "/pages",
        files={"file": ("page.png", sample_image_bytes, "image/png")},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert "page_id" in data
    assert "created_at" in data


async def test_upload_no_file_returns_422(pages_client):
    resp = await pages_client.post("/pages")
    assert resp.status_code == 422


async def test_list_empty_returns_empty_list(pages_client):
    resp = await pages_client.get("/pages")
    assert resp.status_code == 200
    assert resp.json() == []


async def test_list_after_upload_returns_one_item(pages_client, sample_image_bytes):
    await pages_client.post(
        "/pages",
        files={"file": ("page.png", sample_image_bytes, "image/png")},
    )
    resp = await pages_client.get("/pages")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert "id" in data[0]


async def test_get_existing_page_returns_metadata(pages_client, sample_image_bytes):
    upload = await pages_client.post(
        "/pages",
        files={"file": ("page.png", sample_image_bytes, "image/png")},
    )
    page_id = upload.json()["page_id"]

    resp = await pages_client.get(f"/pages/{page_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["page_id"] == page_id
    assert "created_at" in data
    assert "completed_stages" in data


async def test_get_missing_page_returns_404(pages_client):
    resp = await pages_client.get("/pages/nonexistent-id")
    assert resp.status_code == 404


async def test_delete_returns_204(pages_client, sample_image_bytes):
    upload = await pages_client.post(
        "/pages",
        files={"file": ("page.png", sample_image_bytes, "image/png")},
    )
    page_id = upload.json()["page_id"]

    resp = await pages_client.delete(f"/pages/{page_id}")
    assert resp.status_code == 204


async def test_delete_then_get_returns_404(pages_client, sample_image_bytes):
    upload = await pages_client.post(
        "/pages",
        files={"file": ("page.png", sample_image_bytes, "image/png")},
    )
    page_id = upload.json()["page_id"]

    await pages_client.delete(f"/pages/{page_id}")
    resp = await pages_client.get(f"/pages/{page_id}")
    assert resp.status_code == 404


async def test_update_regions(pages_client, sample_image_bytes):
    """PUT /pages/{id}/regions merges manual regions into session."""
    resp = await pages_client.post(
        "/pages",
        files={"file": ("test.png", sample_image_bytes, "image/png")},
    )
    page_id = resp.json()["page_id"]

    regions = [
        {
            "bounding_box": [10, 20, 100, 200],
            "contour_points": [],
            "region_type": "sfx",
            "block_type": "text",
            "confidence": 1.0,
        }
    ]
    resp = await pages_client.put(f"/pages/{page_id}/regions", json={"regions": regions})
    assert resp.status_code == 200
    assert resp.json()["count"] == 1

    resp = await pages_client.get(f"/pages/{page_id}")
    assert "detect" in resp.json()["completed_stages"]


async def test_update_regions_404(pages_client):
    """PUT /pages/{id}/regions returns 404 for unknown page."""
    resp = await pages_client.put("/pages/nonexistent/regions", json={"regions": []})
    assert resp.status_code == 404


async def test_update_regions_persists_to_disk(pages_client_and_dir, sample_image_bytes):
    """Manual region edits survive a session-manager restart."""
    client, sessions_dir = pages_client_and_dir

    resp = await client.post(
        "/pages",
        files={"file": ("p.png", sample_image_bytes, "image/png")},
    )
    assert resp.status_code == 201
    page_id = resp.json()["page_id"]

    payload = {
        "regions": [
            {
                "bounding_box": [1.0, 2.0, 3.0, 4.0],
                "contour_points": [],
                "region_type": "sfx",
                "block_type": "text",
                "confidence": 1.0,
            }
        ]
    }
    resp = await client.put(f"/pages/{page_id}/regions", json=payload)
    assert resp.status_code == 200
    assert resp.json()["count"] == 1

    # File must exist on disk — not just in-memory.
    detect_path = sessions_dir / page_id / "detect.json"
    assert detect_path.exists()

    # Persisted contents must reflect the submitted region.
    data = json.loads(detect_path.read_text())
    assert len(data["regions"]) == 1
    assert data["regions"][0]["region_type"] == "sfx"
    assert data["regions"][0]["confidence"] == 1.0
    assert data["metadata"]["manual_count"] == 1


def _make_region(font_hints: FontHints | None = None) -> TextRegion:
    return TextRegion(
        bounding_box=(10.0, 20.0, 100.0, 50.0),
        region_type=RegionType.BUBBLE,
        block_type=BlockType.TEXT,
        confidence=0.95,
        font_hints=font_hints,
    )


async def _seed_detection(
    client, sessions, sample_image_bytes, *, mask: np.ndarray | None, font_hints: FontHints | None = None,
) -> str:
    upload = await client.post(
        "/pages", files={"file": ("p.png", sample_image_bytes, "image/png")},
    )
    page_id = upload.json()["page_id"]
    result = DetectionResult(regions=[_make_region(font_hints=font_hints)], mask=mask)
    await sessions.persist_stage(page_id, PipelineStage.DETECT, result)
    return page_id


async def test_get_mask_returns_png(pages_client_with_state, sample_image_bytes):
    client, sessions = pages_client_with_state
    mask = np.zeros((40, 60), dtype=np.uint8)
    mask[10:30, 15:45] = 255
    page_id = await _seed_detection(client, sessions, sample_image_bytes, mask=mask)

    resp = await client.get(f"/pages/{page_id}/mask")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"

    decoded = np.array(Image.open(io.BytesIO(resp.content)).convert("L"))
    assert decoded.shape == (40, 60)
    assert decoded[20, 30] == 255
    assert decoded[0, 0] == 0


async def test_get_mask_404_when_no_mask(pages_client_with_state, sample_image_bytes):
    client, sessions = pages_client_with_state
    page_id = await _seed_detection(client, sessions, sample_image_bytes, mask=None)

    resp = await client.get(f"/pages/{page_id}/mask")
    assert resp.status_code == 404


async def test_get_mask_404_when_no_detection(pages_client, sample_image_bytes):
    upload = await pages_client.post(
        "/pages", files={"file": ("p.png", sample_image_bytes, "image/png")},
    )
    page_id = upload.json()["page_id"]

    resp = await pages_client.get(f"/pages/{page_id}/mask")
    assert resp.status_code == 404


async def test_get_mask_404_when_unknown_page(pages_client):
    resp = await pages_client.get("/pages/nonexistent/mask")
    assert resp.status_code == 404


async def test_detect_artifact_excludes_mask_field(pages_client_with_state, sample_image_bytes):
    """DETECT artifact JSON must serialize without trying to JSON-encode the ndarray."""
    client, sessions = pages_client_with_state
    mask = np.ones((20, 20), dtype=np.uint8) * 255
    page_id = await _seed_detection(client, sessions, sample_image_bytes, mask=mask)

    resp = await client.get(f"/pages/{page_id}/artifacts/detect")
    assert resp.status_code == 200
    data = resp.json()
    assert "regions" in data
    assert len(data["regions"]) == 1
    # mask must NOT be in the JSON payload (it's served via /mask)
    assert "mask" not in data or data["mask"] is None


async def test_detect_artifact_includes_font_hints(pages_client_with_state, sample_image_bytes):
    client, sessions = pages_client_with_state
    fh = FontHints(
        text_color=(0, 0, 0),
        stroke_color=(255, 255, 255),
        stroke_width=1.5,
        font_size=18.0,
        line_spacing=1.1,
        direction="vertical",
        angle=-2.5,
    )
    page_id = await _seed_detection(client, sessions, sample_image_bytes, mask=None, font_hints=fh)

    resp = await client.get(f"/pages/{page_id}/artifacts/detect")
    assert resp.status_code == 200
    region = resp.json()["regions"][0]
    assert region["font_hints"] is not None
    assert region["font_hints"]["direction"] == "vertical"
    assert region["font_hints"]["font_size"] == 18.0
    assert region["font_hints"]["text_color"] == [0, 0, 0]


async def test_get_image_returns_original_png(pages_client, sample_image_bytes):
    resp = await pages_client.post(
        "/pages",
        files={"file": ("page.png", sample_image_bytes, "image/png")},
    )
    page_id = resp.json()["page_id"]

    resp = await pages_client.get(f"/pages/{page_id}/image")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/png")
    assert resp.content == sample_image_bytes


async def test_get_image_404_for_unknown_page(pages_client):
    resp = await pages_client.get("/pages/nonexistent/image")
    assert resp.status_code == 404


async def test_get_thumbnail_returns_jpeg(pages_client, sample_image_bytes):
    resp = await pages_client.post(
        "/pages",
        files={"file": ("page.png", sample_image_bytes, "image/png")},
    )
    page_id = resp.json()["page_id"]

    resp = await pages_client.get(f"/pages/{page_id}/thumbnail")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/jpeg")
    # JPEGs start with FFD8FF
    assert resp.content[:3] == b"\xff\xd8\xff"


async def test_get_thumbnail_regenerates_for_legacy_session(
    pages_client_with_state, sample_image_bytes
):
    """A session whose thumbnail.jpg is missing should still serve one on demand."""
    client, sessions = pages_client_with_state
    page_id = sessions.create(sample_image_bytes).id
    # Delete the freshly written thumbnail (if any) to simulate a legacy session.
    thumb = sessions.session_path(page_id) / "thumbnail.jpg"
    if thumb.exists():
        thumb.unlink()

    resp = await client.get(f"/pages/{page_id}/thumbnail")
    assert resp.status_code == 200
    assert resp.content[:3] == b"\xff\xd8\xff"
    # And it should now be re-cached on disk.
    assert (sessions.session_path(page_id) / "thumbnail.jpg").exists()


async def test_cancel_returns_false_when_idle(pages_client, sample_image_bytes):
    resp = await pages_client.post(
        "/pages",
        files={"file": ("p.png", sample_image_bytes, "image/png")},
    )
    page_id = resp.json()["page_id"]
    resp = await pages_client.post(f"/pages/{page_id}/cancel")
    assert resp.status_code == 200
    assert resp.json() == {"cancelled": False}


async def test_cancel_unknown_page_still_returns_idempotent(pages_client):
    resp = await pages_client.post("/pages/nonexistent/cancel")
    # We don't require the page to exist for cancel — it's a scheduler concern.
    assert resp.status_code == 200
    assert resp.json() == {"cancelled": False}
