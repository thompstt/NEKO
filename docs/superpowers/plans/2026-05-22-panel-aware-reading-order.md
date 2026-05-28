# Panel-aware reading order (Phase 2)

**Status:** plan
**Date:** 2026-05-22
**Builds on:** `docs/superpowers/specs/2026-05-20-reading-order-design.md` (Phase 1, shipped)

## Background

Phase 1 implemented `sort_for_reading(regions)` as a banded RTL sort over Y-centroids with a `0.5 * median_height` tolerance. It explicitly parked **panel-aware ordering** as a future hook because we had no panel detector and the simpler geometric algorithm covered most cases.

Real-world usage surfaced the parked failure mode: on pages with side-by-side panels in the same row but **different bubble heights**, the Y-centroid bands split bubbles that should read together. Concrete repro: a page with a short bubble in the bottom-left panel (Y-centroid ≈ 1330) and a tall bubble in the bottom-right panel (Y-centroid ≈ 1520) — 190 px apart, which exceeds the ~150 px band tolerance on that page, so they land in separate bands and emit top-down (left-first) instead of right-first.

This plan implements the parked panel-aware hook.

## The strategy

After brainstorming and validating against the JJK ch.267 chapter (21 pages, including the original bug page):

1. **Use kumiko (classical XY-cut + OpenCV) for panel detection.** Lightweight Python, no model weights, no GPU. Handles ~70% of standard manga pages perfectly. Vendor the algorithm (it's not on PyPI).
2. **On kumiko's failure modes — crashes, under-detection, full-bleed splash, diagonal cuts — accept its output anyway**, because the failure modes turn out to be **benign for reading order**:
   - Crashes → caught, fall back to today's no-panel sort (which is correct for the kinds of pages that crash kumiko).
   - Under-detection (merging true panels into one big panel) → the within-panel band-RTL recovers correct ordering.
   - 1-panel-output → equivalent to no-panel sort.
3. **Assign bubbles to panels by max-overlap-area**, not centroid-containment. Validation showed bubbles straddling panel borders get mis-assigned by centroid-containment (specifically the bottom-row case on page 007 where bubble J fell into the 14-px gap between two adjacent kumiko panels).
4. **No client-side changes.** The Phase 1 design already established that `DetectionResult.regions[i]` index means "reading-order index" — that contract is preserved.

Validated outcomes:
- Bug case (1_003 page): ✅ Fixed — bubble 13 (right) emits before bubble 12 (left).
- Page 007 (top-3-panel mixup fear): ✅ Fixed — tall right column reads as one panel before the left panels.
- Pages 008, 011, 015 (kumiko under-detection failures): ✅ Same output as no-panel sort, which matches expected reading order.
- Page 016 (kumiko crash): ✅ Try/except falls back to today's algorithm, which produces correct order.

## File map

### Server (backend teammate scope)

**New files:**
- `neko-server/neko/providers/panel/__init__.py`
- `neko-server/neko/providers/panel/kumiko_panel.py` — provider wrapping vendored kumiko algorithm
- `neko-server/neko/providers/panel/_kumiko_vendored/` — vendored kumikolib source (kumikolib.py, lib/page.py, lib/panel.py, lib/segment.py — strip network/CLI parts; commit a `_VERSION` file with upstream SHA)
- `neko-server/tests/test_providers/test_kumiko_panel.py`
- `neko-server/tests/test_pipeline/test_panel_aware_reading_order.py`

**Modified files:**
- `neko-server/neko/core/models.py` — extend `DetectionResult` with optional `panels: list[Panel] | None`; define `Panel` model
- `neko-server/neko/providers/base.py` — add `PanelDetectorProvider` abstract base
- `neko-server/neko/pipeline/reading_order.py` — extend `sort_for_reading(regions, panels=None)` with panel-aware path
- `neko-server/neko/pipeline/scheduler.py` — call panel detector in `_run_detect_auxiliaries`; pass panels into `sort_for_reading`
- `neko-server/neko/runtime/registry.py` — register `kumiko` panel provider
- `neko-server/neko/runtime/config.py` — add panel provider config section
- `neko-server/neko-config.toml` — add `[panel]` section with `provider = "kumiko"`

**No changes to:** any client (NEKO/) files.

### Client

None.

## Tasks

### Task 1 — Contract (lead does this; commit before teammate starts)

**File:** `neko-server/neko/core/models.py`

Add `Panel` model and extend `DetectionResult`:

```python
class Panel(BaseModel):
    """A page panel detected by a PanelDetectorProvider."""
    model_config = ConfigDict(frozen=True)
    bounding_box: tuple[int, int, int, int]  # (x0, y0, x1, y1)
    confidence: float = 1.0   # classical detectors set to 1.0


class DetectionResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    regions: list[TextRegion]
    mask: bytes | None = None
    panels: list[Panel] | None = None   # NEW; None = not run/failed
    metadata: dict[str, Any] = Field(default_factory=dict)
```

Critically: `panels: None` is distinct from `panels: []`. `None` means "not attempted," `[]` means "attempted and got zero." Both trigger the no-panel fallback in `sort_for_reading`.

### Task 2 — Provider base class

**File:** `neko-server/neko/providers/base.py`

```python
class PanelDetectorProvider(ABC):
    """Detects panels on a page image."""
    name: str
    stage = PipelineStage.DETECT  # runs alongside text-region detect
    resource_type = ResourceType.CPU

    @abstractmethod
    async def detect_panels(self, image: bytes) -> list[Panel]:
        """Return panels in raw order; the scheduler handles sorting."""
        ...

    async def load(self, progress_callback=None) -> None:
        pass

    async def unload(self) -> None:
        pass

    @property
    def is_loaded(self) -> bool:
        return True
```

### Task 3 — Vendor kumikolib

**Files:** `neko-server/neko/providers/panel/_kumiko_vendored/`

Vendor a stripped copy of kumiko from `https://github.com/njean42/kumiko` HEAD. Treat this directory as **someone else's code** — minimal patching, no stylistic edits, an upstream-link file for traceability. A future task will reimplement so we can drop the vendored copy entirely.

- Copy: `kumikolib.py`, `lib/page.py`, `lib/panel.py`, `lib/segment.py`, `lib/debug.py`.
- Strip pieces we don't need: `requests` import + URL parsing in `kumikolib.py`; the CLI script `kumiko/`; `server.py`; `tester.py`.
- Patch the `merge_panels` crash (page.py:288-302). The bug is `self.panels.remove(p1)` called against the iterating list. Fix: collect indices into a set during iteration, then rebuild `self.panels` excluding them outside the loop. Comment the patch clearly so it's portable when we re-sync upstream changes.
- Add `_VERSION` file with upstream commit SHA and a short `_README.md` noting "vendored third-party code, slated for replacement — see plan 2026-05-22-panel-aware-reading-order.md."

### Task 4 — KumikoPanelDetector provider

**File:** `neko-server/neko/providers/panel/kumiko_panel.py`

```python
from neko.core.models import Panel
from neko.providers.base import PanelDetectorProvider
from neko.providers.panel._kumiko_vendored.kumikolib import Kumiko

class KumikoPanelDetector(PanelDetectorProvider):
    name = "kumiko"

    def __init__(self):
        self._kumiko = Kumiko(options={"rtl": True, "min_panel_size_ratio": None})

    async def detect_panels(self, image: bytes) -> list[Panel]:
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".png", delete=True) as tmp:
            tmp.write(image)
            tmp.flush()
            try:
                self._kumiko.parse_image(tmp.name)
                info = self._kumiko.page_list[-1].get_infos()
                self._kumiko.page_list.clear()  # don't accumulate state across calls
            except Exception:
                # Kumiko's internal failures → no panels; scheduler falls back.
                return []
        return [
            Panel(bounding_box=(p[0], p[1], p[0]+p[2], p[1]+p[3]), confidence=1.0)
            for p in info.get("panels", [])
        ]
```

### Task 5 — Extend `sort_for_reading`

**File:** `neko-server/neko/pipeline/reading_order.py`

```python
def sort_for_reading(
    regions: list[TextRegion],
    panels: list[Panel] | None = None,
) -> list[TextRegion]:
    if len(regions) <= 1:
        return list(regions)
    if not panels:
        return _sort_no_panels(regions)
    return _sort_with_panels(regions, panels)


def _sort_no_panels(regions: list[TextRegion]) -> list[TextRegion]:
    # Existing two-tier (caption-then-others) band-RTL logic.
    # Move current sort_for_reading body into this helper unchanged.
    ...


def _sort_with_panels(
    regions: list[TextRegion],
    panels: list[Panel],
) -> list[TextRegion]:
    # 1. Order panels using band-RTL on panel bboxes.
    ordered_panels = _sort_tier_rtl_panels(panels)

    # 2. Assign each region to the panel with max overlap area.
    #    Regions with zero overlap go to "unassigned" appended last.
    buckets: list[list[TextRegion]] = [[] for _ in ordered_panels]
    unassigned: list[TextRegion] = []
    for r in regions:
        best_i, best_area = -1, 0
        for i, p in enumerate(ordered_panels):
            a = _overlap_area(r.bounding_box, p.bounding_box)
            if a > best_area:
                best_area, best_i = a, i
        (buckets[best_i] if best_i >= 0 else unassigned).append(r)

    # 3. Within each panel, apply the existing two-tier band-RTL sort.
    out: list[TextRegion] = []
    for bucket in buckets:
        out.extend(_sort_no_panels(bucket))
    out.extend(_sort_no_panels(unassigned))
    return out


def _overlap_area(b: tuple, p: tuple) -> int:
    bx0, by0, bx1, by1 = b
    px0, py0, px1, py1 = p
    return max(0, min(bx1, px1) - max(bx0, px0)) * max(0, min(by1, py1) - max(by0, py0))
```

### Task 6 — Wire kumiko into the scheduler

**File:** `neko-server/neko/pipeline/scheduler.py`

In `_run_detect_auxiliaries` (the existing aux fan-out method), after the segmenter/font-hints work:

```python
# Run panel detector if registered. Failure → panels stays None.
panel_provider = self._registry.get_optional("panel")
panels = None
if panel_provider is not None:
    try:
        panels = await panel_provider.detect_panels(image)
    except Exception:
        log.warning("panel detector failed; falling back to no-panel sort",
                    exc_info=True)
        panels = None

result = DetectionResult(
    regions=result.regions,
    mask=result.mask,
    panels=panels,
    metadata=result.metadata,
)
```

In `run_stage`, at the existing `sort_for_reading` call site:

```python
if stage == PipelineStage.DETECT:
    result = result.model_copy(update={
        "regions": sort_for_reading(result.regions, result.panels),
    })
await self._sessions.persist_stage(page_id, stage, result)
```

### Task 7 — Registry + config

**File:** `neko-server/neko/runtime/registry.py`

Add a `panel` stage that registers `KumikoPanelDetector` by name. Mirror the eager-preload-with-lazy-safety-net pattern of existing detector/ocr stages.

**File:** `neko-server/neko/runtime/config.py`

```python
class PanelProviderConfig(BaseModel):
    provider: str = "kumiko"
    enabled: bool = True
```

**File:** `neko-server/neko-config.toml`

```toml
[panel]
provider = "kumiko"
enabled = true
```

### Task 8 — Tests

**File:** `neko-server/tests/test_pipeline/test_panel_aware_reading_order.py`

1. `test_no_panels_arg_uses_existing_behavior` — calling without `panels` matches Phase 1 output exactly (regression guard).
2. `test_empty_panels_list_falls_back_to_no_panels` — `panels=[]` matches `panels=None`.
3. `test_bug_case_side_by_side_panels` — original repro: short bubble in left panel + tall bubble in right panel with very different Y-centroids → right-panel bubble emits first.
4. `test_tall_right_column_reads_first` — page-007 layout: 2 bubbles in a tall right-column panel (different Y-centroids) + bubbles in 2 small left panels at the same Y-range → right column emits both bubbles before any left-panel bubble.
5. `test_bubble_straddling_panel_border_assigned_by_overlap` — bubble whose centroid falls outside any panel but overlaps two of them goes to the one with greater overlap, not unassigned.
6. `test_unassigned_bubble_appended_last` — bubble with zero overlap to any panel appears at the end of the output.
7. `test_panel_aware_preserves_caption_tier` — captions still emit before bubbles+sfx within each panel.
8. `test_deterministic_with_ties` — same input twice → same output.

**File:** `neko-server/tests/test_providers/test_kumiko_panel.py`

1. `test_returns_panels_for_known_page` — commit a small synthetic 2x2 grid PNG fixture; expect 4 panels.
2. `test_returns_empty_list_on_kumiko_crash` — commit a fixture known to crash kumiko (or stub it); expect `[]` not an exception.
3. `test_state_not_shared_across_calls` — two calls with different images; second result reflects only second image.

**Update:** `neko-server/tests/test_pipeline/test_reading_order.py`

Add 1 regression test that passes `panels=None` explicitly and asserts Phase 1 behavior unchanged. Existing tests stay; they exercise the no-panels path.

## Test plan

```bash
cd neko-server
pytest tests/test_pipeline/test_reading_order.py \
       tests/test_pipeline/test_panel_aware_reading_order.py \
       tests/test_providers/test_kumiko_panel.py -v
pytest tests/test_integration.py   # full pipeline smoke
```

Integration sanity check after wiring: run detect on `raws/1_003.webp` (original bug page) and `raws/jujutsu-kaisen-chapter-267/007.jpg` (top-3-panel mixup-fear page). Verify the emitted `regions` order matches what we validated in the brainstorm:
- 1_003: bubble 13 (right-panel) before bubble 12 (left-panel)
- 007: A, B (right column) before D, C, E, F (upper-left panel) before G, H (middle-left) before bottom-panel bubbles

## Rollback

- Toggle `[panel] enabled = false` in `neko-config.toml` → scheduler skips panel provider → `panels=None` everywhere → behavior reverts to Phase 1.
- The `sort_for_reading(regions, panels=None)` signature with default means existing call sites that don't pass `panels` continue to work — no breaking change.
- `DetectionResult.panels` is `Optional`, so persisted sessions from before this change still deserialize.

## Migration

None. `DetectionResult.panels` is optional. Existing on-disk sessions parse cleanly with `panels=None`. The reading-order semantic is unchanged from Phase 1 — `regions[i]` still means "i-th in reading order" — it just gets *more* accurate on pages with side-by-side panels.

## Out of scope (deferred)

- **Reimplement kumiko in pure Python.** Reasons to do this later:
  - Drop the `_kumiko_vendored/` directory entirely (no third-party code in the tree).
  - Tinker with the algorithm — e.g. swap hardcoded threshold (page.py:126) for Otsu to handle dark JJK-style pages; add post-filter on aspect ratio + page-edge proximity to drop cover-page title strips; switch `RETR_EXTERNAL` to `RETR_TREE` to catch embedded sub-panels.
  - Easier to maintain — our own code style, our own typing, our own test surface.
  - Cleaner integration with the existing OpenCV/numpy stack already in NEKO.
  - Scope when picked up: roughly 300–500 lines of pure Python, ~1 week of focused work. Spec-driven reimplementation from kumiko's source is the safest path; the algorithm itself (recursive XY-cut + contour/segment fusion) is well-described in the literature and not under copyright.
- ML-based panel detectors (MangaSeg / DeepPanel / fine-tuned YOLO). All evaluated in the brainstorm; net loss vs kumiko-with-fallback for current needs. Revisit if real usage shows kumiko's failure rate is materially worse than chapter-evaluation projection.
- Bubble-graph clustering (alternative reformulation from brainstorm). Interesting alternative to panel detection; not adopted because panel detection is sufficient and aligns with Phase 1 spec's future-hook architecture.
- Manual reordering UI. Phase 1 spec already noted a future hook (`PageEdits.region_order`); still out of scope for this slice.
- Fine-tuning a manga-specific panel model. Worthwhile long-term; not for this slice.

## Files touched (summary)

| File | Action |
|------|--------|
| `neko-server/neko/core/models.py` | Add `Panel`, extend `DetectionResult.panels` (lead) |
| `neko-server/neko/providers/base.py` | Add `PanelDetectorProvider` ABC |
| `neko-server/neko/providers/panel/__init__.py` | New |
| `neko-server/neko/providers/panel/kumiko_panel.py` | New |
| `neko-server/neko/providers/panel/_kumiko_vendored/*` | New (vendored, with crash patch) |
| `neko-server/neko/pipeline/reading_order.py` | Extend with `panels` arg + panel-aware path |
| `neko-server/neko/pipeline/scheduler.py` | Call panel detector in aux fan-out; pass to `sort_for_reading` |
| `neko-server/neko/runtime/registry.py` | Register `panel` stage |
| `neko-server/neko/runtime/config.py` | Add `PanelProviderConfig` |
| `neko-server/neko-config.toml` | `[panel]` section |
| `neko-server/tests/test_pipeline/test_panel_aware_reading_order.py` | New tests |
| `neko-server/tests/test_providers/test_kumiko_panel.py` | New tests |
| `neko-server/tests/test_pipeline/test_reading_order.py` | One regression guard test |

No client-side changes.
