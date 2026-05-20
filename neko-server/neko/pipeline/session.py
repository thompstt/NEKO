"""Session management: per-page pipeline state with save/load support."""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import uuid
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from neko.core.enums import PipelineStage
from neko.core.models import (
    DetectionResult,
    PageSummary,
    RecognizedText,
    TranslatedText,
)
from neko.pipeline._atomic import atomic_write_bytes, atomic_write_json, atomic_save_npy, cleanup_tmp

log = logging.getLogger(__name__)


THUMBNAIL_WIDTH = 400
THUMBNAIL_QUALITY = 75


def _write_thumbnail(image_bytes: bytes, dest: Path) -> None:
    """Write a downscaled JPEG thumbnail next to the original.

    Failures are swallowed (logged but not raised) so an unreadable upload
    does not block the page from being created — the API serves the
    original at full-res in that case.
    """
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            img.thumbnail((THUMBNAIL_WIDTH, 10_000), Image.Resampling.LANCZOS)
            if img.mode in ("RGBA", "P", "LA"):
                img = img.convert("RGB")
            img.save(dest, format="JPEG", quality=THUMBNAIL_QUALITY, optimize=True)
    except Exception as exc:
        log.warning("thumbnail generation failed: %s", exc)


class PageSession:
    """Holds all pipeline artifacts for a single manga page."""

    def __init__(self, image: bytes) -> None:
        self.id: str = str(uuid.uuid4())
        self.created_at: datetime = datetime.now(timezone.utc)
        self.image: bytes = image
        self.artifacts: dict[PipelineStage, Any] = {}

    # ------------------------------------------------------------------
    # Convenience properties
    # ------------------------------------------------------------------

    @property
    def completed_stages(self) -> list[PipelineStage]:
        return list(self.artifacts.keys())

    @property
    def regions(self):
        result = self.artifacts.get(PipelineStage.DETECT)
        if isinstance(result, DetectionResult):
            return result.regions
        return None

    @property
    def recognized_texts(self) -> list[RecognizedText] | None:
        return self.artifacts.get(PipelineStage.OCR)

    @property
    def translated_texts(self) -> list[TranslatedText] | None:
        return self.artifacts.get(PipelineStage.TRANSLATE)

    @property
    def bubble_mask(self) -> "np.ndarray | None":
        result = self.artifacts.get(PipelineStage.DETECT)
        if isinstance(result, DetectionResult):
            return result.mask
        return None

    @property
    def cleaned_image(self) -> bytes | None:
        return self.artifacts.get(PipelineStage.INPAINT)

    @property
    def final_image(self) -> bytes | None:
        return self.artifacts.get(PipelineStage.RENDER)


# ---------------------------------------------------------------------------
# Save / load helpers
# ---------------------------------------------------------------------------

_MANIFEST_VERSION = 1

_STAGE_FILE: dict[PipelineStage, str] = {
    PipelineStage.DETECT: "detect.json",
    PipelineStage.OCR: "ocr.json",
    PipelineStage.TRANSLATE: "translate.json",
    PipelineStage.INPAINT: "inpaint.png",
    PipelineStage.RENDER: "render.png",
}


def _serialize_stage(stage: PipelineStage, artifact: Any) -> tuple[str, bytes]:
    """Return (filename, raw_bytes) for the given artifact."""
    filename = _STAGE_FILE[stage]

    if stage == PipelineStage.DETECT:
        # DetectionResult — handle numpy mask specially
        data: dict[str, Any] = {
            "regions": [r.model_dump() for r in artifact.regions],
            "metadata": artifact.metadata,
            "has_mask": artifact.mask is not None,
        }
        return filename, json.dumps(data).encode()

    if stage in (PipelineStage.OCR, PipelineStage.TRANSLATE):
        items = [item.model_dump() for item in artifact]
        return filename, json.dumps(items).encode()

    # INPAINT / RENDER — raw bytes
    return filename, artifact


def _deserialize_stage(stage: PipelineStage, raw: bytes) -> Any:
    from neko.core.models import TextRegion, RecognizedText, TranslatedText

    if stage == PipelineStage.DETECT:
        data = json.loads(raw)
        regions = [TextRegion(**r) for r in data["regions"]]
        return DetectionResult(regions=regions, metadata=data.get("metadata", {}))

    if stage == PipelineStage.OCR:
        items = json.loads(raw)
        return [RecognizedText(**i) for i in items]

    if stage == PipelineStage.TRANSLATE:
        items = json.loads(raw)
        return [TranslatedText(**i) for i in items]

    # INPAINT / RENDER
    return raw


def _save_mask(directory: Path, mask: "np.ndarray") -> None:
    np.save(str(directory / "detect_mask.npy"), mask)


def _load_mask(directory: Path) -> "np.ndarray | None":
    mask_path = directory / "detect_mask.npy"
    if mask_path.exists():
        return np.load(str(mask_path))
    return None


# ---------------------------------------------------------------------------
# SessionManager
# ---------------------------------------------------------------------------


class SessionManager:
    """Disk-backed store of PageSessions.

    The directory at ``sessions_dir`` is the source of truth; ``_sessions``
    is a write-through cache populated by ``hydrate()`` on startup and by
    ``create()`` / ``persist_stage()`` at runtime.
    """

    def __init__(self, sessions_dir: Path) -> None:
        self._sessions: dict[str, PageSession] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._sessions_dir = Path(sessions_dir).expanduser()
        self._sessions_dir.mkdir(parents=True, exist_ok=True)

    def _lock_for(self, page_id: str) -> asyncio.Lock:
        lock = self._locks.get(page_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[page_id] = lock
        return lock

    def _session_dir(self, page_id: str) -> Path:
        return self._sessions_dir / page_id

    def session_path(self, page_id: str) -> Path:
        """Return the on-disk directory for a session (raises KeyError if unknown)."""
        self.get(page_id)
        return self._session_dir(page_id)

    def _write_manifest(self, session: PageSession, directory: Path) -> None:
        manifest = {
            "version": _MANIFEST_VERSION,
            "id": session.id,
            "created_at": session.created_at.isoformat(),
            "stages": [s.value for s in session.artifacts],
        }
        atomic_write_json(directory / "manifest.json", manifest)

    async def persist_stage(
        self,
        page_id: str,
        stage: PipelineStage,
        artifact: Any,
    ) -> None:
        """Atomically write *stage*'s artifact to disk and update in-memory state."""
        session = self.get(page_id)  # raises KeyError on miss
        async with self._lock_for(page_id):
            session_dir = self._session_dir(page_id)
            session_dir.mkdir(parents=True, exist_ok=True)
            filename, raw = _serialize_stage(stage, artifact)
            atomic_write_bytes(session_dir / filename, raw)

            # Mask side-car for DETECT
            if stage == PipelineStage.DETECT and isinstance(artifact, DetectionResult):
                if artifact.mask is not None:
                    atomic_save_npy(session_dir / "detect_mask.npy", artifact.mask)

            session.artifacts[stage] = artifact
            result = self._write_manifest(session, session_dir)
            if asyncio.iscoroutine(result):
                await result

    def create(self, image: bytes) -> PageSession:
        session = PageSession(image)
        session_dir = self._session_dir(session.id)
        session_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(session_dir / "image.png", image)
        _write_thumbnail(image, session_dir / "thumbnail.jpg")
        self._write_manifest(session, session_dir)
        self._sessions[session.id] = session
        return session

    def get(self, page_id: str) -> PageSession:
        """Return session by ID.

        Raises:
            KeyError: if session does not exist.
        """
        try:
            return self._sessions[page_id]
        except KeyError:
            raise KeyError(f"Session '{page_id}' not found")

    def delete(self, page_id: str) -> None:
        """Delete a session, its lock, and its on-disk directory.

        Raises:
            KeyError: if session does not exist.
        """
        if page_id not in self._sessions:
            raise KeyError(f"Session '{page_id}' not found")
        del self._sessions[page_id]
        self._locks.pop(page_id, None)
        session_dir = self._session_dir(page_id)
        if session_dir.exists():
            shutil.rmtree(session_dir)

    async def clear_artifacts(self, page_id: str) -> None:
        """Drop all stage artifacts and persisted edits for a page.

        The source image and session itself are preserved so the user can
        re-run the pipeline from scratch without re-uploading.

        Raises:
            KeyError: if session does not exist.
        """
        session = self.get(page_id)
        async with self._lock_for(page_id):
            session.artifacts.clear()
            session_dir = self._session_dir(page_id)
            for name in (
                "detect.json", "detect_mask.npy",
                "ocr.json", "translate.json",
                "inpaint.png", "render.png",
                "edits.json",
            ):
                target = session_dir / name
                if target.exists():
                    target.unlink()
            self._write_manifest(session, session_dir)

    def list(self) -> list[PageSummary]:
        return [
            PageSummary(
                id=s.id,
                created_at=s.created_at,
                completed_stages=s.completed_stages,
            )
            for s in self._sessions.values()
        ]

    def save(self, page_id: str, path: Path) -> None:
        """Serialize session to a directory on disk.

        Directory layout::

            path/
              image.png
              manifest.json        — id, created_at, stages list
              detect.json
              detect_mask.npy      — optional, only when mask is present
              ocr.json
              translate.json
              inpaint.png
              render.png
        """
        session = self.get(page_id)
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)

        # Raw image
        (path / "image.png").write_bytes(session.image)

        # Thumbnail (best-effort — generate if missing)
        src_thumb = self._session_dir(page_id) / "thumbnail.jpg"
        if src_thumb.exists():
            (path / "thumbnail.jpg").write_bytes(src_thumb.read_bytes())

        # Per-stage artifacts
        for stage, artifact in session.artifacts.items():
            filename, raw = _serialize_stage(stage, artifact)
            (path / filename).write_bytes(raw)
            # Separately save the mask numpy array for DETECT
            if stage == PipelineStage.DETECT and isinstance(artifact, DetectionResult):
                if artifact.mask is not None:
                    _save_mask(path, artifact.mask)

        # Manifest
        self._write_manifest(session, path)

    def save_edits(self, page_id: str, edits: "PageEdits") -> None:
        """Persist text overrides and layer visibility for a page."""
        from neko.core.models import PageEdits
        self.get(page_id)  # raises KeyError if missing
        session_dir = self._session_dir(page_id)
        session_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_json(session_dir / "edits.json", edits.model_dump())

    def load_edits(self, page_id: str) -> "PageEdits | None":
        """Load persisted edits, or None if no edits have been saved."""
        from neko.core.models import PageEdits
        edits_path = self._session_dir(page_id) / "edits.json"
        if not edits_path.exists():
            return None
        import json
        data = json.loads(edits_path.read_bytes())
        return PageEdits(**data)

    def load(self, path: Path) -> PageSession:
        """Deserialize a session from disk, assigning a **new** session ID.

        Returns:
            The newly created PageSession (registered in this manager).
        """
        path = Path(path)
        image = (path / "image.png").read_bytes()
        manifest = json.loads((path / "manifest.json").read_bytes())

        session = PageSession(image)
        # created_at restored from disk
        session.created_at = datetime.fromisoformat(manifest["created_at"])

        for stage_value in manifest["stages"]:
            stage = PipelineStage(stage_value)
            filename = _STAGE_FILE[stage]
            raw = (path / filename).read_bytes()
            artifact = _deserialize_stage(stage, raw)
            # Reattach mask for DETECT
            if stage == PipelineStage.DETECT:
                mask = _load_mask(path)
                artifact = DetectionResult(
                    regions=artifact.regions,
                    mask=mask,
                    metadata=artifact.metadata,
                )
            session.artifacts[stage] = artifact

        self._sessions[session.id] = session

        # Restore (or regenerate) the thumbnail under the new session id.
        dest_dir = self._session_dir(session.id)
        dest_dir.mkdir(parents=True, exist_ok=True)
        src_thumb = path / "thumbnail.jpg"
        dest_thumb = dest_dir / "thumbnail.jpg"
        if src_thumb.exists():
            dest_thumb.write_bytes(src_thumb.read_bytes())
        else:
            # Legacy archive without a thumbnail — generate one on demand.
            _write_thumbnail(image, dest_thumb)
        return session

    def hydrate(self) -> None:
        """Scan the sessions directory and rebuild ``self._sessions``.

        Best-effort per directory: a corrupt manifest logs a warning and is
        skipped. Orphan ``*.tmp`` files left over from a crash mid-write
        are removed.
        """
        cleanup_tmp(self._sessions_dir)

        if not self._sessions_dir.exists():
            return

        for entry in sorted(self._sessions_dir.iterdir()):
            if not entry.is_dir():
                continue
            try:
                session = self._load_one(entry)
            except Exception as exc:
                log.warning("Skipping corrupt session at %s: %s", entry, exc)
                continue
            self._sessions[session.id] = session

    def _load_one(self, session_dir: Path) -> PageSession:
        """Load a single session from *session_dir* using its manifest."""
        manifest = json.loads((session_dir / "manifest.json").read_text())
        if manifest.get("version") != _MANIFEST_VERSION:
            raise ValueError(
                f"Unsupported manifest version: {manifest.get('version')}"
            )

        image = (session_dir / "image.png").read_bytes()
        session = PageSession(image)
        # Restore identity and timestamp.
        session.id = manifest["id"]
        session.created_at = datetime.fromisoformat(manifest["created_at"])

        for stage_value in manifest.get("stages", []):
            stage = PipelineStage(stage_value)
            filename = _STAGE_FILE[stage]
            raw = (session_dir / filename).read_bytes()
            artifact = _deserialize_stage(stage, raw)
            if stage == PipelineStage.DETECT:
                mask = _load_mask(session_dir)
                artifact = DetectionResult(
                    regions=artifact.regions,
                    mask=mask,
                    metadata=artifact.metadata,
                )
            session.artifacts[stage] = artifact
        return session
