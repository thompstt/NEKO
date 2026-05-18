"""Font listing API."""
from __future__ import annotations

from importlib.resources import files
from pathlib import Path

from fastapi import APIRouter

fonts_router = APIRouter(tags=["fonts"])

_FONT_DIR = Path(str(files("neko") / "assets" / "fonts"))

_FONT_FAMILIES: dict[str, str] = {}


def _scan_fonts() -> dict[str, str]:
    """Return {family_name: filename} for all .ttf files in the assets dir."""
    if _FONT_FAMILIES:
        return _FONT_FAMILIES
    for p in sorted(_FONT_DIR.glob("*.ttf")):
        stem = p.stem
        family = stem.replace("-Regular", "").replace("-", " ")
        spaced = ""
        for i, ch in enumerate(family):
            if ch.isupper() and i > 0 and family[i - 1].islower():
                spaced += " "
            spaced += ch
        _FONT_FAMILIES[spaced] = p.name
    return _FONT_FAMILIES


def resolve_font_path(family: str | None) -> Path:
    """Return the Path for a font family name, falling back to Comic Neue
    (matches the client preview default in TextLayer.tsx)."""
    families = _scan_fonts()
    if family and family in families:
        return _FONT_DIR / families[family]
    return _FONT_DIR / "ComicNeue-Regular.ttf"


@fonts_router.get("/fonts")
async def list_fonts():
    """Return list of available font families."""
    families = _scan_fonts()
    return [
        {"family": fam, "filename": fname}
        for fam, fname in families.items()
    ]
