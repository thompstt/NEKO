# Text Layer Editing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a client-side text overlay layer with per-region font/style controls, an action-based undo system, debounced server sync, and server-side finalize rendering -- enabling non-destructive text editing before final export.

**Architecture:** The canvas gains a dedicated text layer rendered via Konva `Text` nodes, positioned inside detection bounding boxes and styled with user-chosen fonts. Edits live in a new Zustand store (`editorStore`) with an action stack for undo/redo. A debounced PATCH endpoint syncs overrides to the server session. Finalize re-renders server-side using the same bundled fonts for pixel-perfect export. Layer visibility is managed via toggles in the workspace toolbar.

**Tech Stack:** React 19, TypeScript, Zustand, Konva.js, Tailwind CSS (web); FastAPI, Pydantic, Pillow (server); 10 OFL-licensed manga fonts bundled in both.

---

## File Structure

### Server (neko-server/)

| File | Action | Responsibility |
|------|--------|---------------|
| `neko/assets/fonts/*.ttf` | Create (10 new fonts) | Bundled OFL manga fonts |
| `neko/assets/fonts/LICENSES.md` | Create | Per-font license attribution |
| `neko/core/models.py` | Modify | Add `TextOverride` and `PageEdits` models |
| `neko/pipeline/session.py` | Modify | Persist/load `edits.json` alongside artifacts |
| `neko/api/pages.py` | Modify | Add `GET/PATCH /pages/{id}/edits` and `POST /pages/{id}/finalize` |
| `neko/api/fonts.py` | Create | `GET /fonts` endpoint listing available font families |
| `neko/providers/rendering/neko_renderer.py` | Modify | Accept `TextOverride` list, resolve font by family name |
| `neko/providers/rendering/_layout.py` | Modify | Accept alignment parameter |

### Web (neko-web/)

| File | Action | Responsibility |
|------|--------|---------------|
| `public/fonts/*.ttf` | Create (10 fonts) | Client-side font files served by Vite |
| `src/fonts.ts` | Create | Font registry: family names, file paths, CSS loading |
| `src/stores/editorStore.ts` | Create | Text overrides, action stack (undo/redo), layer visibility, dirty flag |
| `src/api/types.ts` | Modify | Add `TextOverride`, `PageEdits`, `FontInfo` types |
| `src/api/client.ts` | Modify | Add `getEdits`, `patchEdits`, `finalize`, `listFonts` methods |
| `src/components/workspace/TextLayer.tsx` | Create | Konva Text nodes rendered from translations + overrides |
| `src/components/workspace/TextStylePanel.tsx` | Create | Font/size/weight/color/alignment controls for selected region |
| `src/components/workspace/LayerPanel.tsx` | Create | Layer visibility toggles (eye icons) |
| `src/components/workspace/Canvas.tsx` | Modify | Add TextLayer, integrate layer visibility |
| `src/components/workspace/RegionEditor.tsx` | Modify | Wire text edits through editorStore instead of local state |
| `src/views/WorkspaceView.tsx` | Modify | Add LayerPanel, TextStylePanel, sync effect, keyboard shortcuts |

---

## Task 1: Bundle 10 OFL manga fonts

**Files:**
- Create: `neko-server/neko/assets/fonts/` (10 `.ttf` files)
- Create: `neko-server/neko/assets/fonts/LICENSES.md`
- Create: `neko-web/public/fonts/` (same 10 `.ttf` files)
- Create: `neko-web/src/fonts.ts`

The 10 fonts (all OFL / Apache 2.0 / open license, verified downloadable from Google Fonts or fontsource):

| # | Family Name | Style | Use Case | Source |
|---|------------|-------|----------|--------|
| 1 | Bangers | Display | SFX, titles | Google Fonts (already bundled) |
| 2 | Comic Neue | Regular comic | General dialogue | Google Fonts |
| 3 | Patrick Hand | Handwritten | Natural dialogue | Google Fonts |
| 4 | Permanent Marker | Bold marker | Emphasis, shouts | Google Fonts |
| 5 | Architects Daughter | Casual hand | Narration, captions | Google Fonts |
| 6 | Caveat | Cursive hand | Thoughts, whispers | Google Fonts |
| 7 | Indie Flower | Playful hand | Light dialogue | Google Fonts |
| 8 | Shadows Into Light | Stylized hand | Atmospheric text | Google Fonts |
| 9 | Special Elite | Typewriter | Narration boxes | Google Fonts |
| 10 | Russo One | Geometric bold | Titles, SFX | Google Fonts |

- [ ] **Step 1: Download all font files**

Download each font's Regular TTF from Google Fonts. Use the direct download URLs:

```bash
cd neko-server/neko/assets/fonts

# Comic Neue
curl -L -o "ComicNeue-Regular.ttf" "https://github.com/google/fonts/raw/main/ofl/comicneue/ComicNeue-Regular.ttf"

# Patrick Hand
curl -L -o "PatrickHand-Regular.ttf" "https://github.com/google/fonts/raw/main/ofl/patrickhand/PatrickHand-Regular.ttf"

# Permanent Marker
curl -L -o "PermanentMarker-Regular.ttf" "https://github.com/google/fonts/raw/main/apache/permanentmarker/PermanentMarker-Regular.ttf"

# Architects Daughter
curl -L -o "ArchitectsDaughter-Regular.ttf" "https://github.com/google/fonts/raw/main/ofl/architectsdaughter/ArchitectsDaughter-Regular.ttf"

# Caveat
curl -L -o "Caveat-Regular.ttf" "https://github.com/google/fonts/raw/main/ofl/caveat/Caveat-Regular.ttf"

# Indie Flower
curl -L -o "IndieFlower-Regular.ttf" "https://github.com/google/fonts/raw/main/ofl/indieflower/IndieFlower-Regular.ttf"

# Shadows Into Light
curl -L -o "ShadowsIntoLight-Regular.ttf" "https://github.com/google/fonts/raw/main/ofl/shadowsintolight/ShadowsIntoLight.ttf"

# Special Elite
curl -L -o "SpecialElite-Regular.ttf" "https://github.com/google/fonts/raw/main/ofl/specialelite/SpecialElite-Regular.ttf"

# Russo One
curl -L -o "RussoOne-Regular.ttf" "https://github.com/google/fonts/raw/main/ofl/russoone/RussoOne-Regular.ttf"
```

Bangers-Regular.ttf is already present.

- [ ] **Step 2: Copy fonts to web public directory**

```bash
mkdir -p neko-web/public/fonts
cp neko-server/neko/assets/fonts/*.ttf neko-web/public/fonts/
```

- [ ] **Step 3: Create LICENSES.md**

Create `neko-server/neko/assets/fonts/LICENSES.md`:

```markdown
# Font Licenses

All fonts in this directory are licensed under the SIL Open Font License 1.1
or Apache License 2.0, as noted below.

| Font | License |
|------|---------|
| Bangers | SIL OFL 1.1 |
| Comic Neue | SIL OFL 1.1 |
| Patrick Hand | SIL OFL 1.1 |
| Permanent Marker | Apache 2.0 |
| Architects Daughter | SIL OFL 1.1 |
| Caveat | SIL OFL 1.1 |
| Indie Flower | SIL OFL 1.1 |
| Shadows Into Light | SIL OFL 1.1 |
| Special Elite | Apache 2.0 |
| Russo One | SIL OFL 1.1 |

Full license texts: https://scripts.sil.org/OFL and https://www.apache.org/licenses/LICENSE-2.0
```

- [ ] **Step 4: Create font registry module**

Create `neko-web/src/fonts.ts`:

```typescript
export interface FontEntry {
  family: string;
  file: string;
  label: string;
}

export const FONTS: FontEntry[] = [
  { family: "Bangers", file: "/fonts/Bangers-Regular.ttf", label: "Bangers" },
  { family: "Comic Neue", file: "/fonts/ComicNeue-Regular.ttf", label: "Comic Neue" },
  { family: "Patrick Hand", file: "/fonts/PatrickHand-Regular.ttf", label: "Patrick Hand" },
  { family: "Permanent Marker", file: "/fonts/PermanentMarker-Regular.ttf", label: "Permanent Marker" },
  { family: "Architects Daughter", file: "/fonts/ArchitectsDaughter-Regular.ttf", label: "Architects Daughter" },
  { family: "Caveat", file: "/fonts/Caveat-Regular.ttf", label: "Caveat" },
  { family: "Indie Flower", file: "/fonts/IndieFlower-Regular.ttf", label: "Indie Flower" },
  { family: "Shadows Into Light", file: "/fonts/ShadowsIntoLight-Regular.ttf", label: "Shadows Into Light" },
  { family: "Special Elite", file: "/fonts/SpecialElite-Regular.ttf", label: "Special Elite" },
  { family: "Russo One", file: "/fonts/RussoOne-Regular.ttf", label: "Russo One" },
];

const loaded = new Set<string>();

export async function loadFont(entry: FontEntry): Promise<void> {
  if (loaded.has(entry.family)) return;
  const face = new FontFace(entry.family, `url(${entry.file})`);
  await face.load();
  document.fonts.add(face);
  loaded.add(entry.family);
}

export async function loadAllFonts(): Promise<void> {
  await Promise.all(FONTS.map(loadFont));
}

export const DEFAULT_FONT = "Comic Neue";
```

- [ ] **Step 5: Verify fonts load in browser**

Start dev server, open browser console, run:
```javascript
// In browser console after page load:
document.fonts.check("16px 'Comic Neue'") // should be true after loadAllFonts
```

- [ ] **Step 6: Commit**

```bash
git add neko-server/neko/assets/fonts/ neko-web/public/fonts/ neko-web/src/fonts.ts
git commit -m "feat: bundle 10 OFL manga fonts for text layer editing"
```

---

## Task 2: Server-side models and edits persistence

**Files:**
- Modify: `neko-server/neko/core/models.py`
- Modify: `neko-server/neko/pipeline/session.py`
- Test: `neko-server/tests/test_pipeline/test_session_edits.py`

- [ ] **Step 1: Write the failing test**

Create `neko-server/tests/test_pipeline/test_session_edits.py`:

```python
"""Tests for PageEdits persistence in sessions."""
from __future__ import annotations

import json
import pytest
from pathlib import Path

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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_pipeline/test_session_edits.py -v`
Expected: ImportError -- `TextOverride` and `PageEdits` don't exist yet.

- [ ] **Step 3: Add models to core/models.py**

Add to the end of `neko-server/neko/core/models.py`:

```python
class TextOverride(BaseModel):
    region_index: int
    text: str | None = None
    font_family: str | None = None
    font_size: int | None = None
    font_weight: str | None = None
    font_color: str | None = None
    alignment: str | None = None
    line_spacing: float | None = None
    offset_x: float | None = None
    offset_y: float | None = None


class PageEdits(BaseModel):
    text_overrides: list[TextOverride] = []
    layer_visibility: dict[str, bool] = {}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_pipeline/test_session_edits.py -v`
Expected: All 6 tests PASS.

- [ ] **Step 5: Write session persistence test**

Add to the same test file:

```python
from neko.pipeline.session import SessionManager, PageSession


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
```

- [ ] **Step 6: Run test to verify it fails**

Run: `python -m pytest tests/test_pipeline/test_session_edits.py::TestSessionEdits -v`
Expected: AttributeError -- `save_edits` and `load_edits` don't exist yet.

- [ ] **Step 7: Add save_edits and load_edits to SessionManager**

Add to `neko-server/neko/pipeline/session.py` in the `SessionManager` class, after the `load` method:

```python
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
```

Also add the `atomic_write_json` import if not already imported (it is already imported at the top of `session.py`).

- [ ] **Step 8: Run test to verify it passes**

Run: `python -m pytest tests/test_pipeline/test_session_edits.py -v`
Expected: All 9 tests PASS.

- [ ] **Step 9: Commit**

```bash
git add neko-server/neko/core/models.py neko-server/neko/pipeline/session.py neko-server/tests/test_pipeline/test_session_edits.py
git commit -m "feat: add TextOverride/PageEdits models and session persistence"
```

---

## Task 3: Server API endpoints (edits, finalize, fonts)

**Files:**
- Create: `neko-server/neko/api/fonts.py`
- Modify: `neko-server/neko/api/pages.py`
- Modify: `neko-server/neko/main.py`
- Modify: `neko-server/neko/providers/rendering/neko_renderer.py`
- Modify: `neko-server/neko/providers/rendering/_layout.py`
- Test: `neko-server/tests/test_api/test_edits_api.py`

- [ ] **Step 1: Create fonts API router**

Create `neko-server/neko/api/fonts.py`:

```python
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
        # Convert camelCase to spaced: "ComicNeue" -> "Comic Neue"
        spaced = ""
        for i, ch in enumerate(family):
            if ch.isupper() and i > 0 and family[i - 1].islower():
                spaced += " "
            spaced += ch
        _FONT_FAMILIES[spaced] = p.name
    return _FONT_FAMILIES


def resolve_font_path(family: str | None) -> Path:
    """Return the Path for a font family name, falling back to Bangers."""
    families = _scan_fonts()
    if family and family in families:
        return _FONT_DIR / families[family]
    return _FONT_DIR / "Bangers-Regular.ttf"


@fonts_router.get("/fonts")
async def list_fonts():
    """Return list of available font families."""
    families = _scan_fonts()
    return [
        {"family": fam, "filename": fname}
        for fam, fname in families.items()
    ]
```

- [ ] **Step 2: Add edits endpoints to pages.py**

Add to the end of `neko-server/neko/api/pages.py`:

```python
@pages_router.get("/{page_id}/edits")
async def get_edits(
    page_id: str,
    sessions: SessionManager = Depends(get_sessions),
):
    """Return current text overrides and layer visibility for a page."""
    try:
        sessions.get(page_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Page '{page_id}' not found")
    edits = sessions.load_edits(page_id)
    if edits is None:
        return {"text_overrides": [], "layer_visibility": {}}
    return edits.model_dump()


@pages_router.patch("/{page_id}/edits")
async def patch_edits(
    page_id: str,
    request: Request,
    sessions: SessionManager = Depends(get_sessions),
):
    """Merge text overrides. Overwrites by region_index."""
    from neko.core.models import TextOverride, PageEdits
    try:
        sessions.get(page_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Page '{page_id}' not found")

    body = await request.json()
    existing = sessions.load_edits(page_id) or PageEdits()

    if "text_overrides" in body:
        incoming = [TextOverride(**o) for o in body["text_overrides"]]
        by_idx = {o.region_index: o for o in existing.text_overrides}
        for o in incoming:
            by_idx[o.region_index] = o
        existing.text_overrides = list(by_idx.values())

    if "layer_visibility" in body:
        existing.layer_visibility.update(body["layer_visibility"])

    sessions.save_edits(page_id, existing)
    return existing.model_dump()


@pages_router.post("/{page_id}/finalize")
async def finalize_page(
    page_id: str,
    request: Request,
    sessions: SessionManager = Depends(get_sessions),
):
    """Re-render using text overrides and return the composite PNG."""
    try:
        session = sessions.get(page_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Page '{page_id}' not found")

    if PipelineStage.TRANSLATE not in session.artifacts:
        raise HTTPException(status_code=409, detail="Translate stage not completed")

    edits = sessions.load_edits(page_id)
    overrides = edits.text_overrides if edits else []

    from neko.api.dependencies import get_registry
    registry = request.app.state.registry
    renderer = registry.get(PipelineStage.RENDER)
    if renderer is None or not renderer.is_loaded:
        raise HTTPException(status_code=503, detail="Renderer not loaded")

    image = session.cleaned_image or session.image
    translations = session.translated_texts or []

    result = await renderer.render(image, translations, overrides=overrides)

    await sessions.persist_stage(page_id, PipelineStage.RENDER, result)
    return Response(content=result, media_type="image/png")
```

- [ ] **Step 3: Register fonts_router in main.py**

In `neko-server/neko/main.py`, add:

```python
from neko.api.fonts import fonts_router
```

And in the router registration section, add:

```python
api.include_router(fonts_router)
```

Also add to the legacy routes:

```python
app.include_router(fonts_router)
```

- [ ] **Step 4: Update NekoRenderer.render() to accept overrides**

Modify `neko-server/neko/providers/rendering/neko_renderer.py`. Update the `render` method signature and apply overrides:

```python
    async def render(
        self,
        image: bytes,
        translations: list[TranslatedText],
        overrides: list | None = None,
    ) -> bytes:
        from neko.api.fonts import resolve_font_path
        from neko.core.models import TextOverride

        override_map: dict[int, TextOverride] = {}
        if overrides:
            for o in overrides:
                if isinstance(o, TextOverride):
                    override_map[o.region_index] = o
                elif isinstance(o, dict):
                    override_map[o["region_index"]] = TextOverride(**o)

        img = Image.open(io.BytesIO(image)).convert("RGB")
        draw = ImageDraw.Draw(img)

        for i, t in enumerate(translations):
            override = override_map.get(i)
            text = (override.text if override and override.text is not None
                    else (t.translated_text or "")).strip()
            if not text:
                continue
            region = t.original.region
            hints = region.font_hints
            bbox = region.bounding_box

            # Resolve font path: override family > default
            font_path = resolve_font_path(
                override.font_family if override else None
            )

            # Apply offset if present
            x0, y0, x1, y1 = bbox
            if override and override.offset_x:
                x0 += override.offset_x
                x1 += override.offset_x
            if override and override.offset_y:
                y0 += override.offset_y
                y1 += override.offset_y

            alignment = "center"
            if override and override.alignment:
                alignment = override.alignment

            line_spacing_val = hints.line_spacing if hints else 1.1
            if override and override.line_spacing is not None:
                line_spacing_val = override.line_spacing

            fit = fit_text_to_box(
                text, (x0, y0, x1, y1), hints, font_path,
                font_size_override=override.font_size if override else None,
                line_spacing_override=line_spacing_val,
                alignment=alignment,
            )
            font = ImageFont.truetype(str(font_path), fit.font_size)

            cx = (x0 + x1) / 2
            cy = (y0 + y1) / 2

            total_h = len(fit.lines) * fit.line_height
            y = cy - total_h / 2

            # Color: override > hints > default
            if override and override.font_color:
                text_color = _hex_to_rgb(override.font_color)
            elif hints:
                text_color = tuple(hints.text_color)
            else:
                text_color = (0, 0, 0)

            if hints and hints.stroke_width > 0:
                stroke_width = int(hints.stroke_width)
            else:
                stroke_width = self.DEFAULT_STROKE_WIDTH
            stroke_fill = tuple(hints.stroke_color) if hints else (255, 255, 255)

            for line in fit.lines:
                left, _, right, _ = font.getbbox(line)
                line_w = right - left

                if alignment == "left":
                    lx = x0 + max(2.0, min(x1 - x0, y1 - y0) * 0.05)
                elif alignment == "right":
                    lx = x1 - line_w - max(2.0, min(x1 - x0, y1 - y0) * 0.05)
                else:
                    lx = cx - line_w / 2

                draw.text(
                    (lx, y),
                    line,
                    font=font,
                    fill=text_color,
                    stroke_width=stroke_width,
                    stroke_fill=stroke_fill,
                )
                y += fit.line_height

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    """Convert '#rrggbb' or 'rrggbb' to (r, g, b) tuple."""
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
```

- [ ] **Step 5: Update fit_text_to_box to accept overrides**

Modify `neko-server/neko/providers/rendering/_layout.py`. Update the function signature:

```python
def fit_text_to_box(
    text: str,
    bbox: tuple[float, float, float, float],
    hints: FontHints | None,
    font_path: Path,
    font_size_override: int | None = None,
    line_spacing_override: float | None = None,
    alignment: str = "center",
) -> FitResult:
    """Binary-search the largest font size whose wrapped lines fit inside bbox."""
    x0, y0, x1, y1 = bbox
    box_w = max(1.0, x1 - x0)
    box_h = max(1.0, y1 - y0)

    pad = max(2.0, min(box_w, box_h) * PADDING_RATIO)
    inner_w = max(1.0, box_w - 2 * pad)
    inner_h = max(1.0, box_h - 2 * pad)

    line_spacing = line_spacing_override if line_spacing_override is not None else (hints.line_spacing if hints else 1.1)

    # If font_size_override is set, use it directly (no binary search)
    if font_size_override is not None and font_size_override >= MIN_FONT_SIZE:
        size = font_size_override
        font = ImageFont.truetype(str(font_path), size)
        lines = word_wrap(text, font, inner_w)
        ascent, descent = font.getmetrics()
        line_h = (ascent + descent) * line_spacing
        return FitResult(font_size=size, lines=lines, line_height=line_h, ascent=ascent)

    start_size = int(hints.font_size * 0.7) if (hints and hints.font_size > 0) else int(box_h * 0.35)
    start_size = max(MIN_FONT_SIZE, min(start_size, int(inner_h)))
    if start_size < MIN_FONT_SIZE:
        start_size = MIN_FONT_SIZE

    lo, hi = MIN_FONT_SIZE, max(MIN_FONT_SIZE, start_size)
    best = MIN_FONT_SIZE
    best_lines: list[str] = []
    best_metrics: tuple[int, int] = (0, 0)

    while lo <= hi:
        size = (lo + hi) // 2
        font = ImageFont.truetype(str(font_path), size)
        lines = word_wrap(text, font, inner_w)
        ascent, descent = font.getmetrics()
        line_h = (ascent + descent) * line_spacing
        total_h = len(lines) * line_h
        max_line_w = max((_text_width(line, font) for line in lines), default=0)

        if max_line_w <= inner_w and total_h <= inner_h:
            best = size
            best_lines = lines
            best_metrics = (ascent, descent)
            lo = size + 1
        else:
            hi = size - 1

    if not best_lines:
        font = ImageFont.truetype(str(font_path), MIN_FONT_SIZE)
        best_lines = word_wrap(text, font, inner_w)
        best_metrics = font.getmetrics()

    ascent, descent = best_metrics
    line_h = (ascent + descent) * line_spacing
    return FitResult(font_size=best, lines=best_lines, line_height=line_h, ascent=ascent)
```

- [ ] **Step 6: Write API integration test**

Create `neko-server/tests/test_api/test_edits_api.py`:

```python
"""Tests for edits and fonts API endpoints."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from neko.main import create_app


@pytest.fixture
def client():
    app = create_app()
    with TestClient(app) as c:
        yield c


class TestFontsEndpoint:
    def test_list_fonts_returns_families(self, client):
        resp = client.get("/api/fonts")
        assert resp.status_code == 200
        fonts = resp.json()
        assert isinstance(fonts, list)
        assert len(fonts) >= 1
        families = [f["family"] for f in fonts]
        assert "Bangers" in families


class TestEditsEndpoints:
    def _create_page(self, client) -> str:
        import io
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (100, 100), "white").save(buf, format="PNG")
        buf.seek(0)
        resp = client.post("/api/pages", files={"file": ("test.png", buf, "image/png")})
        return resp.json()["page_id"]

    def test_get_edits_empty(self, client):
        page_id = self._create_page(client)
        resp = client.get(f"/api/pages/{page_id}/edits")
        assert resp.status_code == 200
        data = resp.json()
        assert data["text_overrides"] == []
        assert data["layer_visibility"] == {}

    def test_patch_and_get_edits(self, client):
        page_id = self._create_page(client)
        resp = client.patch(
            f"/api/pages/{page_id}/edits",
            json={
                "text_overrides": [
                    {"region_index": 0, "text": "Hello", "font_family": "Bangers"},
                ],
                "layer_visibility": {"detection": False},
            },
        )
        assert resp.status_code == 200

        resp = client.get(f"/api/pages/{page_id}/edits")
        data = resp.json()
        assert len(data["text_overrides"]) == 1
        assert data["text_overrides"][0]["text"] == "Hello"
        assert data["layer_visibility"]["detection"] is False

    def test_patch_merges_by_region_index(self, client):
        page_id = self._create_page(client)
        client.patch(
            f"/api/pages/{page_id}/edits",
            json={"text_overrides": [{"region_index": 0, "text": "First"}]},
        )
        client.patch(
            f"/api/pages/{page_id}/edits",
            json={"text_overrides": [{"region_index": 0, "text": "Updated"}]},
        )
        resp = client.get(f"/api/pages/{page_id}/edits")
        overrides = resp.json()["text_overrides"]
        assert len(overrides) == 1
        assert overrides[0]["text"] == "Updated"

    def test_get_edits_404(self, client):
        resp = client.get("/api/pages/nonexistent/edits")
        assert resp.status_code == 404
```

- [ ] **Step 7: Run tests**

Run: `python -m pytest tests/test_api/test_edits_api.py -v`
Expected: All tests PASS.

- [ ] **Step 8: Commit**

```bash
git add neko-server/neko/api/fonts.py neko-server/neko/api/pages.py neko-server/neko/main.py neko-server/neko/providers/rendering/neko_renderer.py neko-server/neko/providers/rendering/_layout.py neko-server/tests/test_api/test_edits_api.py
git commit -m "feat: add edits/finalize/fonts API endpoints and override rendering"
```

---

## Task 4: Editor store with undo/redo

**Files:**
- Create: `neko-web/src/stores/editorStore.ts`
- Modify: `neko-web/src/api/types.ts`
- Modify: `neko-web/src/api/client.ts`

- [ ] **Step 1: Add TypeScript types**

Add to `neko-web/src/api/types.ts`:

```typescript
export interface TextOverride {
  regionIndex: number;
  text?: string;
  fontFamily?: string;
  fontSize?: number;
  fontWeight?: string;
  fontColor?: string;
  alignment?: "left" | "center" | "right";
  lineSpacing?: number;
  offsetX?: number;
  offsetY?: number;
}

export interface PageEdits {
  textOverrides: TextOverride[];
  layerVisibility: Record<string, boolean>;
}

export interface FontInfo {
  family: string;
  filename: string;
}
```

- [ ] **Step 2: Add API client methods**

Add to the `api` object in `neko-web/src/api/client.ts`:

```typescript
  getEdits: (pageId: string) => apiFetch<PageEdits>(`/pages/${pageId}/edits`, { method: "GET" }),
  patchEdits: (pageId: string, edits: Partial<PageEdits>) => apiJson<PageEdits>(`/pages/${pageId}/edits`, "PATCH", edits),
  finalize: async (pageId: string): Promise<Blob> => {
    const res = await apiFetchRaw(`/pages/${pageId}/finalize`, { method: "POST" });
    return res.blob();
  },
  listFonts: () => apiFetch<FontInfo[]>("/fonts", { method: "GET" }),
```

- [ ] **Step 3: Create editorStore.ts**

Create `neko-web/src/stores/editorStore.ts`:

```typescript
import { create } from "zustand";
import type { TextOverride } from "../api/types";

// ---- Action types for undo/redo ----

interface TextEditAction {
  type: "text_edit";
  regionIndex: number;
  prev: TextOverride | undefined;
  next: TextOverride;
}

interface StageRunAction {
  type: "stage_run";
  stage: string;
  prevStages: string[];
  nextStages: string[];
}

interface LayerToggleAction {
  type: "layer_toggle";
  layer: string;
  prev: boolean;
  next: boolean;
}

type Action = TextEditAction | StageRunAction | LayerToggleAction;

// ---- Layer definitions ----

export const LAYER_NAMES = ["original", "inpaint", "detection", "mask", "text"] as const;
export type LayerName = (typeof LAYER_NAMES)[number];

// ---- Store ----

interface EditorState {
  // Text overrides keyed by regionIndex
  overrides: Record<number, TextOverride>;

  // Layer visibility
  layers: Record<LayerName, boolean>;

  // Undo/redo
  undoStack: Action[];
  redoStack: Action[];

  // Dirty flag for debounced sync
  dirty: boolean;

  // Active font for new edits
  activeFont: string;
  activeFontSize: number | null;

  // Actions
  setOverride: (override: TextOverride) => void;
  removeOverride: (regionIndex: number) => void;
  loadOverrides: (overrides: TextOverride[]) => void;
  toggleLayer: (layer: LayerName) => void;
  setLayerVisible: (layer: LayerName, visible: boolean) => void;
  pushStageAction: (stage: string, prevStages: string[], nextStages: string[]) => void;
  undo: () => void;
  redo: () => void;
  clearDirty: () => void;
  setActiveFont: (font: string) => void;
  setActiveFontSize: (size: number | null) => void;
  reset: () => void;
}

const defaultLayers: Record<LayerName, boolean> = {
  original: true,
  inpaint: true,
  detection: true,
  mask: false,
  text: true,
};

export const useEditorStore = create<EditorState>()((set, get) => ({
  overrides: {},
  layers: { ...defaultLayers },
  undoStack: [],
  redoStack: [],
  dirty: false,
  activeFont: "Comic Neue",
  activeFontSize: null,

  setOverride: (override) => {
    const prev = get().overrides[override.regionIndex];
    set((s) => ({
      overrides: { ...s.overrides, [override.regionIndex]: override },
      undoStack: [...s.undoStack, { type: "text_edit", regionIndex: override.regionIndex, prev, next: override }],
      redoStack: [],
      dirty: true,
    }));
  },

  removeOverride: (regionIndex) => {
    const prev = get().overrides[regionIndex];
    if (!prev) return;
    set((s) => {
      const next = { ...s.overrides };
      delete next[regionIndex];
      return {
        overrides: next,
        undoStack: [...s.undoStack, {
          type: "text_edit",
          regionIndex,
          prev,
          next: { regionIndex } as TextOverride,
        }],
        redoStack: [],
        dirty: true,
      };
    });
  },

  loadOverrides: (overrides) => {
    const map: Record<number, TextOverride> = {};
    for (const o of overrides) map[o.regionIndex] = o;
    set({ overrides: map, dirty: false });
  },

  toggleLayer: (layer) => {
    const prev = get().layers[layer];
    set((s) => ({
      layers: { ...s.layers, [layer]: !prev },
      undoStack: [...s.undoStack, { type: "layer_toggle", layer, prev, next: !prev }],
      redoStack: [],
    }));
  },

  setLayerVisible: (layer, visible) => {
    set((s) => ({
      layers: { ...s.layers, [layer]: visible },
    }));
  },

  pushStageAction: (stage, prevStages, nextStages) => {
    set((s) => ({
      undoStack: [...s.undoStack, { type: "stage_run", stage, prevStages, nextStages }],
      redoStack: [],
    }));
  },

  undo: () => {
    const { undoStack } = get();
    if (undoStack.length === 0) return;
    const action = undoStack[undoStack.length - 1];

    set((s) => {
      const newUndo = s.undoStack.slice(0, -1);
      const newRedo = [...s.redoStack, action];

      if (action.type === "text_edit") {
        const next = { ...s.overrides };
        if (action.prev) {
          next[action.regionIndex] = action.prev;
        } else {
          delete next[action.regionIndex];
        }
        return { overrides: next, undoStack: newUndo, redoStack: newRedo, dirty: true };
      }

      if (action.type === "layer_toggle") {
        return {
          layers: { ...s.layers, [action.layer]: action.prev },
          undoStack: newUndo,
          redoStack: newRedo,
        };
      }

      // stage_run: undo is not auto-applied (would need server revert)
      return { undoStack: newUndo, redoStack: newRedo };
    });
  },

  redo: () => {
    const { redoStack } = get();
    if (redoStack.length === 0) return;
    const action = redoStack[redoStack.length - 1];

    set((s) => {
      const newRedo = s.redoStack.slice(0, -1);
      const newUndo = [...s.undoStack, action];

      if (action.type === "text_edit") {
        return {
          overrides: { ...s.overrides, [action.regionIndex]: action.next },
          undoStack: newUndo,
          redoStack: newRedo,
          dirty: true,
        };
      }

      if (action.type === "layer_toggle") {
        return {
          layers: { ...s.layers, [action.layer]: action.next },
          undoStack: newUndo,
          redoStack: newRedo,
        };
      }

      return { undoStack: newUndo, redoStack: newRedo };
    });
  },

  clearDirty: () => set({ dirty: false }),

  setActiveFont: (font) => set({ activeFont: font }),
  setActiveFontSize: (size) => set({ activeFontSize: size }),

  reset: () => set({
    overrides: {},
    layers: { ...defaultLayers },
    undoStack: [],
    redoStack: [],
    dirty: false,
    activeFont: "Comic Neue",
    activeFontSize: null,
  }),
}));
```

- [ ] **Step 4: Commit**

```bash
git add neko-web/src/stores/editorStore.ts neko-web/src/api/types.ts neko-web/src/api/client.ts
git commit -m "feat: add editor store with undo/redo and text override types"
```

---

## Task 5: Text overlay layer component

**Files:**
- Create: `neko-web/src/components/workspace/TextLayer.tsx`
- Modify: `neko-web/src/components/workspace/Canvas.tsx`

- [ ] **Step 1: Create TextLayer.tsx**

Create `neko-web/src/components/workspace/TextLayer.tsx`:

```typescript
import { Text } from "react-konva";
import type { TranslatedText, TextOverride } from "../../api/types";
import { useEditorStore } from "../../stores/editorStore";

interface Props {
  translations: TranslatedText[];
  imageWidth: number;
  imageHeight: number;
  onSelect: (index: number) => void;
}

export default function TextLayer({ translations, imageWidth, imageHeight, onSelect }: Props) {
  const overrides = useEditorStore((s) => s.overrides);

  return (
    <>
      {translations.map((t, i) => {
        const override = overrides[i];
        const text = override?.text ?? t.translatedText ?? "";
        if (!text.trim()) return null;

        const region = t.original.region;
        const [x0, y0, x1, y1] = region.boundingBox;

        const isNormalized = x1 <= 1.0 && y1 <= 1.0;
        const sx = isNormalized ? imageWidth : 1;
        const sy = isNormalized ? imageHeight : 1;

        const px = (x0 + (override?.offsetX ?? 0)) * sx;
        const py = (y0 + (override?.offsetY ?? 0)) * sy;
        const pw = (x1 - x0) * sx;
        const ph = (y1 - y0) * sy;

        const fontFamily = override?.fontFamily ?? "Comic Neue";
        const fontSize = override?.fontSize ?? region.fontHints?.fontSize
          ? Math.round((region.fontHints?.fontSize ?? 16) * 0.7)
          : 14;
        const fontStyle = override?.fontWeight ?? "normal";
        const fill = override?.fontColor ?? (region.fontHints
          ? `rgb(${region.fontHints.textColor.join(",")})`
          : "#000000");
        const align = override?.alignment ?? "center";
        const lineHeight = override?.lineSpacing ?? region.fontHints?.lineSpacing ?? 1.1;

        const pad = Math.max(2, Math.min(pw, ph) * 0.05);

        return (
          <Text
            key={i}
            x={px + pad}
            y={py + pad}
            width={pw - pad * 2}
            height={ph - pad * 2}
            text={text}
            fontFamily={fontFamily}
            fontSize={fontSize}
            fontStyle={fontStyle}
            fill={fill}
            align={align}
            verticalAlign="middle"
            lineHeight={lineHeight}
            wrap="word"
            ellipsis={false}
            onClick={() => onSelect(i)}
            onTap={() => onSelect(i)}
          />
        );
      })}
    </>
  );
}
```

- [ ] **Step 2: Integrate TextLayer into Canvas.tsx**

Modify `neko-web/src/components/workspace/Canvas.tsx`:

1. Add imports at the top:

```typescript
import TextLayer from "./TextLayer";
import { useEditorStore } from "../../stores/editorStore";
import type { TranslatedText, TranslationResponse } from "../../api/types";
```

2. Add state for translations:

```typescript
const [translations, setTranslations] = useState<TranslatedText[]>([]);
```

3. Add layer visibility selectors:

```typescript
const layerVisible = useEditorStore((s) => s.layers);
```

4. In the `completed` artifact-loading effect, add translation fetching:

```typescript
if (completed.has("translate")) {
  api.getArtifactJson<TranslationResponse>(pageId, "translate").then((d) => {
    setTranslations(d.translations);
  }).catch(() => {});
}
```

5. Reset translations in the page-change effect:

```typescript
setTranslations([]);
```

6. Update the display logic to use layer visibility. Replace the hardcoded `showOriginal` / `showMask` logic with editorStore layers:

```typescript
const baseImage = layerVisible.inpaint && renderImage ? renderImage : image;
```

Wait -- `renderImage` currently holds either inpaint or render result. Separate them:

```typescript
const [inpaintImage, setInpaintImage] = useState<HTMLImageElement | null>(null);
```

Then in the artifact loading effect, load inpaint separately:

```typescript
if (completed.has("inpaint")) {
  api.getArtifactBlob(pageId, "inpaint").then((blob) => {
    const img = new window.Image();
    img.onload = () => setInpaintImage(img);
    img.src = URL.createObjectURL(blob);
  }).catch(() => {});
}
```

7. Update the render with layer-based composition:

```typescript
<Layer>
  {/* Original layer - always at bottom */}
  {layerVisible.original && image && <KImage image={image} />}
  {/* Inpaint layer */}
  {layerVisible.inpaint && inpaintImage && image && (
    <KImage image={inpaintImage} width={image.width} height={image.height} />
  )}
  {/* Mask layer */}
  {layerVisible.mask && maskImage && image && (
    <KImage image={maskImage} width={image.width} height={image.height} opacity={0.3} />
  )}
</Layer>
<Layer>
  {/* Detection layer */}
  {layerVisible.detection && image && regions.map((r, i) => (
    <RegionOverlay
      key={i}
      region={r}
      index={i}
      selected={selectedIdx === i}
      onSelect={(idx) => { selectRegion(idx); onRegionSelect(idx, regions); }}
      imageWidth={image.width}
      imageHeight={image.height}
    />
  ))}
</Layer>
<Layer>
  {/* Text layer */}
  {layerVisible.text && image && translations.length > 0 && (
    <TextLayer
      translations={translations}
      imageWidth={image.width}
      imageHeight={image.height}
      onSelect={(idx) => { selectRegion(idx); onRegionSelect(idx, regions); }}
    />
  )}
</Layer>
```

Also add the draw rect to the detection layer.

- [ ] **Step 3: Remove old showOriginal/showMask from Canvas**

The old `showOriginal` and `showMask` booleans in `workspaceStore` are superseded by `editorStore.layers`. Remove references to `showOriginal` and `showMask` from Canvas.tsx. The toolbar buttons that toggle these will be updated in Task 7 to use the LayerPanel instead.

- [ ] **Step 4: Commit**

```bash
git add neko-web/src/components/workspace/TextLayer.tsx neko-web/src/components/workspace/Canvas.tsx
git commit -m "feat: add client-side text overlay layer with Konva Text nodes"
```

---

## Task 6: Text style panel

**Files:**
- Create: `neko-web/src/components/workspace/TextStylePanel.tsx`
- Modify: `neko-web/src/components/workspace/RegionEditor.tsx`

- [ ] **Step 1: Create TextStylePanel.tsx**

Create `neko-web/src/components/workspace/TextStylePanel.tsx`:

```typescript
import { useEffect, useState } from "react";
import { useEditorStore } from "../../stores/editorStore";
import { usePipelineStore } from "../../stores/pipelineStore";
import { api } from "../../api/client";
import { FONTS, DEFAULT_FONT } from "../../fonts";
import type { TextOverride, TranslationResponse } from "../../api/types";

interface Props {
  pageId: string;
  regionIndex: number;
}

export default function TextStylePanel({ pageId, regionIndex }: Props) {
  const override = useEditorStore((s) => s.overrides[regionIndex]);
  const setOverride = useEditorStore((s) => s.setOverride);
  const completed = usePipelineStore((s) => s.completedStages);

  const [baseText, setBaseText] = useState("");

  useEffect(() => {
    if (completed.has("translate")) {
      api.getArtifactJson<TranslationResponse>(pageId, "translate").then((d) => {
        if (d.translations[regionIndex]) {
          setBaseText(d.translations[regionIndex].translatedText);
        }
      }).catch(() => {});
    }
  }, [pageId, regionIndex, completed]);

  const text = override?.text ?? baseText;
  const fontFamily = override?.fontFamily ?? DEFAULT_FONT;
  const fontSize = override?.fontSize ?? 0; // 0 means auto
  const fontWeight = override?.fontWeight ?? "normal";
  const fontColor = override?.fontColor ?? "#000000";
  const alignment = override?.alignment ?? "center";
  const lineSpacing = override?.lineSpacing ?? 1.1;

  const update = (patch: Partial<TextOverride>) => {
    setOverride({
      regionIndex,
      text: override?.text,
      fontFamily: override?.fontFamily,
      fontSize: override?.fontSize,
      fontWeight: override?.fontWeight,
      fontColor: override?.fontColor,
      alignment: override?.alignment,
      lineSpacing: override?.lineSpacing,
      offsetX: override?.offsetX,
      offsetY: override?.offsetY,
      ...patch,
    });
  };

  return (
    <div className="space-y-3">
      <h3 className="text-xs font-semibold uppercase text-neutral-400">Text Style</h3>

      {/* Translation text */}
      <div>
        <label className="mb-1 block text-xs text-neutral-400">Text</label>
        <textarea
          value={text}
          onChange={(e) => update({ text: e.target.value })}
          rows={3}
          className="w-full rounded bg-neutral-700 px-2 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
        />
      </div>

      {/* Font family */}
      <div>
        <label className="mb-1 block text-xs text-neutral-400">Font</label>
        <select
          value={fontFamily}
          onChange={(e) => update({ fontFamily: e.target.value })}
          className="w-full rounded bg-neutral-700 px-2 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
        >
          {FONTS.map((f) => (
            <option key={f.family} value={f.family} style={{ fontFamily: f.family }}>
              {f.label}
            </option>
          ))}
        </select>
      </div>

      {/* Font size */}
      <div>
        <label className="mb-1 block text-xs text-neutral-400">
          Size {fontSize === 0 ? "(auto)" : `${fontSize}px`}
        </label>
        <input
          type="range"
          min={0}
          max={72}
          value={fontSize}
          onChange={(e) => {
            const v = parseInt(e.target.value);
            update({ fontSize: v === 0 ? undefined : v });
          }}
          className="w-full"
        />
      </div>

      {/* Font weight */}
      <div>
        <label className="mb-1 block text-xs text-neutral-400">Weight</label>
        <select
          value={fontWeight}
          onChange={(e) => update({ fontWeight: e.target.value })}
          className="w-full rounded bg-neutral-700 px-2 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-blue-500"
        >
          <option value="normal">Normal</option>
          <option value="bold">Bold</option>
          <option value="italic">Italic</option>
          <option value="bold italic">Bold Italic</option>
        </select>
      </div>

      {/* Color */}
      <div>
        <label className="mb-1 block text-xs text-neutral-400">Color</label>
        <div className="flex items-center gap-2">
          <input
            type="color"
            value={fontColor}
            onChange={(e) => update({ fontColor: e.target.value })}
            className="h-8 w-8 cursor-pointer rounded border border-neutral-600"
          />
          <span className="text-xs text-neutral-400">{fontColor}</span>
        </div>
      </div>

      {/* Alignment */}
      <div>
        <label className="mb-1 block text-xs text-neutral-400">Alignment</label>
        <div className="flex gap-1">
          {(["left", "center", "right"] as const).map((a) => (
            <button
              key={a}
              onClick={() => update({ alignment: a })}
              className={`flex-1 rounded px-2 py-1 text-xs ${
                alignment === a ? "bg-blue-600" : "bg-neutral-700 hover:bg-neutral-600"
              }`}
            >
              {a.charAt(0).toUpperCase() + a.slice(1)}
            </button>
          ))}
        </div>
      </div>

      {/* Line spacing */}
      <div>
        <label className="mb-1 block text-xs text-neutral-400">
          Line Spacing: {lineSpacing.toFixed(1)}
        </label>
        <input
          type="range"
          min={0.8}
          max={2.0}
          step={0.1}
          value={lineSpacing}
          onChange={(e) => update({ lineSpacing: parseFloat(e.target.value) })}
          className="w-full"
        />
      </div>
    </div>
  );
}
```

- [ ] **Step 2: Wire TextStylePanel into RegionEditor**

Modify `neko-web/src/components/workspace/RegionEditor.tsx` to include the `TextStylePanel` below the existing region controls when translate is completed:

Add import:
```typescript
import TextStylePanel from "./TextStylePanel";
```

Add after the font hints display section (before the button row):

```typescript
{completed.has("translate") && (
  <TextStylePanel pageId={pageId} regionIndex={regionIndex} />
)}
```

Remove the old translation textarea from RegionEditor since TextStylePanel handles it now.

- [ ] **Step 3: Commit**

```bash
git add neko-web/src/components/workspace/TextStylePanel.tsx neko-web/src/components/workspace/RegionEditor.tsx
git commit -m "feat: add text style panel with font/size/color/alignment controls"
```

---

## Task 7: Layer visibility panel and sync

**Files:**
- Create: `neko-web/src/components/workspace/LayerPanel.tsx`
- Modify: `neko-web/src/views/WorkspaceView.tsx`

- [ ] **Step 1: Create LayerPanel.tsx**

Create `neko-web/src/components/workspace/LayerPanel.tsx`:

```typescript
import { useEditorStore, LAYER_NAMES, type LayerName } from "../../stores/editorStore";

const LAYER_LABELS: Record<LayerName, string> = {
  original: "Original",
  inpaint: "Inpaint",
  detection: "Detection",
  mask: "Mask",
  text: "Text",
};

const LAYER_COLORS: Record<LayerName, string> = {
  original: "bg-neutral-500",
  inpaint: "bg-amber-500",
  detection: "bg-purple-500",
  mask: "bg-red-500",
  text: "bg-emerald-500",
};

export default function LayerPanel() {
  const layers = useEditorStore((s) => s.layers);
  const toggleLayer = useEditorStore((s) => s.toggleLayer);

  return (
    <div className="space-y-1">
      <h3 className="mb-2 text-xs font-semibold uppercase text-neutral-400">Layers</h3>
      {[...LAYER_NAMES].reverse().map((name) => (
        <button
          key={name}
          onClick={() => toggleLayer(name)}
          className={`flex w-full items-center gap-2 rounded px-2 py-1.5 text-xs transition-colors ${
            layers[name] ? "bg-neutral-700 text-white" : "bg-neutral-800 text-neutral-500"
          } hover:bg-neutral-600`}
        >
          <span className={`inline-block h-2 w-2 rounded-full ${layers[name] ? LAYER_COLORS[name] : "bg-neutral-600"}`} />
          {LAYER_LABELS[name]}
          <span className="ml-auto text-neutral-500">{layers[name] ? "ON" : "OFF"}</span>
        </button>
      ))}
    </div>
  );
}
```

- [ ] **Step 2: Wire into WorkspaceView with sync and keyboard shortcuts**

Modify `neko-web/src/views/WorkspaceView.tsx`:

1. Add imports:

```typescript
import { useEditorStore } from "../stores/editorStore";
import { loadAllFonts } from "../fonts";
import LayerPanel from "../components/workspace/LayerPanel";
import TextStylePanel from "../components/workspace/TextStylePanel";
```

2. Add font loading on mount (inside WorkspaceView, early):

```typescript
useEffect(() => { loadAllFonts(); }, []);
```

3. Add editorStore selectors:

```typescript
const editorDirty = useEditorStore((s) => s.dirty);
const editorClearDirty = useEditorStore((s) => s.clearDirty);
const editorReset = useEditorStore((s) => s.reset);
const editorLoadOverrides = useEditorStore((s) => s.loadOverrides);
const undo = useEditorStore((s) => s.undo);
const redo = useEditorStore((s) => s.redo);
```

4. Load edits when page loads:

```typescript
useEffect(() => {
  if (!pageId) return;
  api.getEdits(pageId).then((edits) => {
    editorLoadOverrides(edits.textOverrides);
  }).catch(() => {});
  return () => { editorReset(); };
}, [pageId]);
```

5. Debounced sync effect:

```typescript
useEffect(() => {
  if (!pageId || !editorDirty) return;
  const timer = setTimeout(() => {
    const overrides = Object.values(useEditorStore.getState().overrides);
    const layers = useEditorStore.getState().layers;
    api.patchEdits(pageId, {
      textOverrides: overrides,
      layerVisibility: layers as Record<string, boolean>,
    }).then(() => editorClearDirty()).catch(() => {});
  }, 3000);
  return () => clearTimeout(timer);
}, [pageId, editorDirty]);
```

6. Keyboard shortcuts:

```typescript
useEffect(() => {
  const handler = (e: KeyboardEvent) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "z") {
      e.preventDefault();
      if (e.shiftKey) {
        redo();
      } else {
        undo();
      }
    }
  };
  window.addEventListener("keydown", handler);
  return () => window.removeEventListener("keydown", handler);
}, [undo, redo]);
```

7. Replace the old toolbar toggle buttons (Draw/Mask/Original/Processed/Reset Zoom) and update the right sidebar to include the LayerPanel. Replace the existing toolbar section:

```typescript
<div className="flex items-center gap-2 border-b border-neutral-800 bg-neutral-900 px-3 py-1">
  <button className={`rounded px-2 py-1 text-xs ${drawMode ? "bg-blue-600" : "bg-neutral-700 hover:bg-neutral-600"}`}
    onClick={toggleDrawMode}>Draw</button>
  <button className="rounded bg-neutral-700 px-2 py-1 text-xs hover:bg-neutral-600"
    onClick={resetView}>Reset Zoom</button>
  <div className="ml-auto flex items-center gap-1 text-xs text-neutral-500">
    <span>Ctrl+Z</span> Undo
    <span className="ml-2">Ctrl+Shift+Z</span> Redo
  </div>
</div>
```

8. Update the right sidebar to show LayerPanel above the region editor:

```typescript
<div className="w-64 shrink-0 overflow-y-auto border-l border-neutral-700 p-3 space-y-4">
  <LayerPanel />
  <div className="border-t border-neutral-700 pt-3">
    {selectedIdx != null && regions.length > 0 ? (
      <RegionEditor
        pageId={pageId}
        regionIndex={selectedIdx}
        regions={regions}
        onRegionsChange={setRegions}
        onClose={() => selectRegion(null)}
      />
    ) : (
      <DetectionTuningPanel
        regions={regions}
        onFilter={() => {}}
      />
    )}
  </div>
</div>
```

- [ ] **Step 3: Add Finalize button to PipelineToolbar**

Modify `neko-web/src/components/workspace/PipelineToolbar.tsx`:

Add after the Export PNG button:

```typescript
<button
  disabled={!completed.has("translate")}
  onClick={async () => {
    try {
      const blob = await api.finalize(pageId);
      const img = new window.Image();
      img.src = URL.createObjectURL(blob);
      img.onload = () => {
        usePipelineStore.getState().completeStage("render");
      };
      toast("Finalized with text overrides", "success");
    } catch (err) {
      toast((err as Error).message, "error");
    }
  }}
  className="rounded bg-green-700 px-3 py-1.5 text-xs font-medium hover:bg-green-800 disabled:cursor-not-allowed disabled:opacity-40"
>
  Finalize
</button>
```

Add `api` import if not present (it is already imported).

- [ ] **Step 4: Commit**

```bash
git add neko-web/src/components/workspace/LayerPanel.tsx neko-web/src/views/WorkspaceView.tsx neko-web/src/components/workspace/PipelineToolbar.tsx
git commit -m "feat: add layer panel, undo/redo, debounced sync, and finalize button"
```

---

## Task 8: Clean up and integration verification

**Files:**
- Modify: `neko-web/src/components/workspace/Canvas.tsx` (remove debug console.logs)
- Modify: `neko-web/src/stores/workspaceStore.ts` (remove superseded toggles)

- [ ] **Step 1: Remove debug console.log statements from Canvas.tsx**

Remove all lines containing `console.log("[Canvas]` and `console.error("[Canvas]` from Canvas.tsx. These were debug statements from the inpainting troubleshooting phase.

- [ ] **Step 2: Clean up workspaceStore**

Remove `showMask`, `showOriginal`, `toggleMask`, `toggleOriginal` from `workspaceStore.ts` since layer visibility is now managed by `editorStore`. Keep `drawMode` and `toggleDrawMode` since those control interaction mode, not visibility.

Update the interface and implementation to remove those 4 fields/methods.

- [ ] **Step 3: Remove old toggle references from WorkspaceView**

Remove any remaining references to `showMask`, `showOriginal`, `toggleMask`, `toggleOriginal` from WorkspaceView.tsx. These are now handled by the LayerPanel.

- [ ] **Step 4: Run full test suite**

```bash
cd neko-server && python -m pytest tests/ -v --tb=short
```

Expected: All tests pass, including new ones.

- [ ] **Step 5: Manual verification checklist**

1. Start server (`neko serve`) and web (`npm run dev`)
2. Open a page in the workspace
3. Run detect + ocr + translate pipeline stages
4. Verify text overlay appears on regions with translated text
5. Click a region -- TextStylePanel appears in sidebar
6. Change font family -- text updates immediately on canvas
7. Adjust font size slider -- text resizes live
8. Change color -- text color updates
9. Toggle alignment buttons -- text repositions
10. Edit text content -- canvas updates
11. Press Ctrl+Z -- reverts last change
12. Press Ctrl+Shift+Z -- redoes the change
13. Toggle layers in LayerPanel -- visibility toggles correctly
14. Click Finalize -- server renders with overrides, render artifact updates
15. Export PNG -- exported image includes text with chosen styles
16. Refresh page -- edits are preserved (loaded from server)

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "chore: clean up debug logs and migrate to layer-based visibility"
```

---
