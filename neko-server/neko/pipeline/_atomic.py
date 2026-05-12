"""Atomic file write helpers used by SessionManager.

All writes go to ``<path>.tmp`` then ``os.replace`` into place so a crash
mid-write never leaves a half-written file at ``<path>``.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

import numpy as np

log = logging.getLogger(__name__)


def _tmp_path(path: Path) -> Path:
    return path.with_name(path.name + ".tmp")


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write *data* to *path* atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_path(path)
    tmp.write_bytes(data)
    os.replace(tmp, path)


def atomic_write_json(path: Path, obj: Any) -> None:
    """Write JSON-encoded *obj* to *path* atomically."""
    atomic_write_bytes(path, json.dumps(obj, indent=2).encode("utf-8"))


def atomic_save_npy(path: Path, array: "np.ndarray") -> None:
    """Save a numpy array to *path* atomically.

    The temp file uses a ``.tmp.npy`` suffix so ``np.save`` does not append
    a second ``.npy`` extension. ``cleanup_tmp`` also matches this pattern.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.npy")
    np.save(str(tmp), array, allow_pickle=False)
    os.replace(tmp, path)


def cleanup_tmp(root: Path) -> None:
    """Remove any orphan ``*.tmp`` or ``*.tmp.npy`` files under *root*."""
    if not root.exists():
        return
    for pattern in ("*.tmp", "*.tmp.npy"):
        for tmp in root.rglob(pattern):
            try:
                tmp.unlink()
            except OSError as exc:
                log.warning("cleanup_tmp: could not remove %s: %s", tmp, exc)
