"""Tests for atomic write helpers."""
from __future__ import annotations

from pathlib import Path
import json

import numpy as np
import pytest

from neko.pipeline._atomic import atomic_write_bytes, atomic_write_json, atomic_save_npy, cleanup_tmp


def test_atomic_write_bytes_creates_file(tmp_path: Path):
    target = tmp_path / "out.bin"
    atomic_write_bytes(target, b"hello")
    assert target.read_bytes() == b"hello"
    assert not (tmp_path / "out.bin.tmp").exists()


def test_atomic_write_bytes_replaces_existing(tmp_path: Path):
    target = tmp_path / "out.bin"
    target.write_bytes(b"old")
    atomic_write_bytes(target, b"new")
    assert target.read_bytes() == b"new"


def test_atomic_write_json_roundtrip(tmp_path: Path):
    target = tmp_path / "data.json"
    atomic_write_json(target, {"a": 1, "b": [2, 3]})
    assert json.loads(target.read_text()) == {"a": 1, "b": [2, 3]}


def test_atomic_save_npy_roundtrip(tmp_path: Path):
    target = tmp_path / "mask.npy"
    arr = np.array([[1, 2], [3, 4]], dtype=np.uint8)
    atomic_save_npy(target, arr)
    loaded = np.load(target)
    assert np.array_equal(loaded, arr)


def test_cleanup_tmp_removes_orphan_tmp_files(tmp_path: Path):
    (tmp_path / "keep.bin").write_bytes(b"x")
    (tmp_path / "orphan.bin.tmp").write_bytes(b"y")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "nested.json.tmp").write_bytes(b"z")

    cleanup_tmp(tmp_path)

    assert (tmp_path / "keep.bin").exists()
    assert not (tmp_path / "orphan.bin.tmp").exists()
    assert not (sub / "nested.json.tmp").exists()


def test_cleanup_tmp_nonexistent_root_is_noop(tmp_path: Path):
    cleanup_tmp(tmp_path / "does_not_exist")  # must not raise


def test_cleanup_tmp_removes_orphan_npy_tmp_files(tmp_path: Path):
    (tmp_path / "keep.npy").write_bytes(b"x")
    (tmp_path / "mask.tmp.npy").write_bytes(b"y")
    cleanup_tmp(tmp_path)
    assert (tmp_path / "keep.npy").exists()
    assert not (tmp_path / "mask.tmp.npy").exists()
