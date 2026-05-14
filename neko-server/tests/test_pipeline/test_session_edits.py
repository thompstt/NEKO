"""Tests for PageEdits persistence in sessions."""
from __future__ import annotations

import json
import pytest

from neko.core.models import TextOverride, PageEdits


class TestTextOverride:
    def test_defaults(self):
        o = TextOverride(region_index=0)
        assert o.region_index == 0
        assert o.text is None
        assert o.font_family is None
        assert o.font_size is None
        assert o.font_weight is None
        assert o.font_color is None
        assert o.alignment is None
        assert o.line_spacing is None
        assert o.offset_x is None
        assert o.offset_y is None

    def test_full_override(self):
        o = TextOverride(
            region_index=3,
            text="Hello",
            font_family="Bangers",
            font_size=24,
            font_weight="bold",
            font_color="#ff0000",
            alignment="center",
            line_spacing=1.2,
            offset_x=5.0,
            offset_y=-3.0,
        )
        assert o.text == "Hello"
        assert o.font_family == "Bangers"
        assert o.font_size == 24
        assert o.alignment == "center"

    def test_serialization_roundtrip(self):
        o = TextOverride(region_index=1, text="Test", font_size=16)
        data = o.model_dump()
        o2 = TextOverride(**data)
        assert o == o2


class TestPageEdits:
    def test_empty(self):
        e = PageEdits()
        assert e.text_overrides == []
        assert e.layer_visibility == {}

    def test_with_overrides(self):
        e = PageEdits(
            text_overrides=[TextOverride(region_index=0, text="Hi")],
            layer_visibility={"detection": False},
        )
        assert len(e.text_overrides) == 1
        assert e.layer_visibility["detection"] is False

    def test_json_roundtrip(self):
        e = PageEdits(
            text_overrides=[
                TextOverride(region_index=0, text="A", font_family="Bangers"),
                TextOverride(region_index=2, font_size=20),
            ],
            layer_visibility={"text": True, "inpaint": False},
        )
        raw = json.dumps(e.model_dump())
        e2 = PageEdits(**json.loads(raw))
        assert e == e2


from neko.pipeline.session import SessionManager


class TestSessionEdits:
    def test_persist_and_load_edits(self, tmp_path):
        mgr = SessionManager(tmp_path / "sessions")
        session = mgr.create(b"fake-png-data")
        edits = PageEdits(
            text_overrides=[TextOverride(region_index=0, text="Edited")],
            layer_visibility={"detection": False},
        )
        mgr.save_edits(session.id, edits)

        loaded = mgr.load_edits(session.id)
        assert loaded is not None
        assert loaded.text_overrides[0].text == "Edited"
        assert loaded.layer_visibility["detection"] is False

    def test_load_edits_returns_none_when_missing(self, tmp_path):
        mgr = SessionManager(tmp_path / "sessions")
        session = mgr.create(b"fake-png-data")
        assert mgr.load_edits(session.id) is None

    def test_edits_survive_hydrate(self, tmp_path):
        sessions_dir = tmp_path / "sessions"
        mgr = SessionManager(sessions_dir)
        session = mgr.create(b"fake-png-data")
        page_id = session.id
        edits = PageEdits(
            text_overrides=[TextOverride(region_index=1, font_size=32)],
        )
        mgr.save_edits(page_id, edits)

        mgr2 = SessionManager(sessions_dir)
        mgr2.hydrate()
        loaded = mgr2.load_edits(page_id)
        assert loaded is not None
        assert loaded.text_overrides[0].font_size == 32
