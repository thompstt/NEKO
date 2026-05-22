# Reading-order labeling for detected regions

**Status:** design  
**Date:** 2026-05-20  
**Scope:** Phase 1 — geometric reading-order sort applied server-side after detection.

## Goal

Number detected regions in the order a reader would actually read them, not in the order the model happens to emit them. Today `regions[i]` is RT-DETR's raw decoder output (effectively score-descending) and the UI renders `i + 1` as the label on each bubble, so the visible numbers are spatially arbitrary. We want `regions[i]` to follow the page's reading order, so the same number means the same thing to the user, the OCR loop, the transcript panel, and the canvas overlay.

## Non-goals

- Panel-aware reading order. We do not detect panels in this slice. A future spec can add panel-first ordering on top of the same hook (see *Future hooks*).
- Manual reordering from the UI. Designed-for, not built.
- Configurable reading direction. Manga is RTL; if/when we want Western LTR or Korean webtoons, this becomes a flag on the same function.
- New detection signals from `comic-text-detector` (`blk` / `det` outputs). Investigated and not adopted in Phase 1 — see *Investigation: CTD outputs*.

## Background

`TextRegion` (`neko-server/neko/core/models.py:21`) has no identity field. Identity is purely positional in the `DetectionResult.regions: list[TextRegion]`. `RTDETRDetector._postprocess` (`neko-server/neko/providers/detection/rtdetr_detector.py:105-146`) iterates the model's raw outputs and appends; the scheduler's auxiliary fan-out (`neko-server/neko/pipeline/scheduler.py:294-351`) preserves that order. On the client, `Canvas.tsx:268` does `regions.map((r, i) => …)` and `TranscriptPanel.tsx:35` renders `n={i + 1}`. So the label users see is the model's emission order plus one.

## Design

### Architecture

A new pure-function module `neko-server/neko/pipeline/reading_order.py` exposes:

```python
def sort_for_reading(regions: list[TextRegion]) -> list[TextRegion]:
    ...
```

The scheduler calls it in `run_stage`, between the auxiliary fan-out and the session-artifact persist, gated on the DETECT stage:

```python
# scheduler.py, in run_stage, just before persist_stage (around line 415)
if stage == PipelineStage.DETECT:
    result = DetectionResult(
        regions=sort_for_reading(result.regions),
        mask=result.mask,
        metadata=result.metadata,
    )
await self._sessions.persist_stage(page_id, stage, result)
```

This call site sits *after* the auxiliary fan-out (`_run_detect_auxiliaries`) has merged segmenter masks and font hints, and *outside* the helper so the helper's early-return path (no auxiliaries registered) doesn't bypass the sort. One insertion point, one conditional, both detect paths covered.

Placement at the scheduler, not inside the detector or inside the auxiliary helper, means:
- Every detection provider (current RT-DETR, future swaps) gets reading order for free.
- Font hints and routing attached upstream travel with the region object, so the sort is a pure permutation of attribute-rich items.
- A future panel-aware implementation swaps the body of `sort_for_reading` without touching providers, helpers, or the API.

`TextRegion` is unchanged. `TextOverride.region_index` continues to mean "index into `DetectionResult.regions`" — which now means "reading-order index."

### Algorithm

Two-tier sort, banded right-to-left within each tier.

**Tier split.** Partition by `RegionType`:
- Tier 1: `CAPTION`
- Tier 2: `BUBBLE`, `SFX`

Each tier is sorted independently with the same band algorithm. The returned list is `tier1_sorted + tier2_sorted`. Captions come first because they typically establish narrative context (settings, narration) and reading them ahead of dialogue matches how an editor reviews a page.

**Band algorithm (per tier).**

1. If the tier has ≤ 1 region, return it as-is.
2. Compute `median_h = median(y1 - y0)` over the tier.
3. Set `band_tolerance = 0.5 * median_h`.
4. Sort regions ascending by Y-centroid `(y0 + y1) / 2`.
5. Walk the sorted list. For each region, assign to the current open band if its Y-centroid is within `band_tolerance` of the band's running-mean Y-centroid; otherwise close the band and open a new one.
6. Within each band, sort by X-centroid `(x0 + x1) / 2` **descending** (right-to-left for manga).
7. Concatenate bands top-to-bottom.

The function is pure and returns a new list. No in-place mutation, no dependencies beyond `core.models` / `core.enums`.

**Why centroid + tolerance and not strict Y-overlap.** Centroid-with-tolerance handles bubbles of different heights in the same visual row (a tall narration box next to two short dialogue bubbles). `0.5 * median_h` is the standard heuristic — same row if Y-centers are within half a bubble-height of each other.

### Edge cases

| Input | Behavior |
|---|---|
| Empty list | Returns `[]`. |
| Single region | Returns as-is. |
| Tier of one | Single-element band, no banding work. |
| All regions same Y-centroid | One band, pure RTL sort. |
| Near-degenerate Y-centroids | Deterministic via stable sort on Y, then X. |
| Tier with zero captions | Output is just tier 2 sorted. |
| Tier with only captions | Output is just tier 1 sorted. |

### Contract impact

- `TextRegion` model: **unchanged**.
- `DetectionResult.regions`: ordering semantics change. The array index now reflects reading order rather than model-emission order.
- `TextOverride.region_index`: meaning shifts from "model-emission index" to "reading-order index." This is an observable break for any persisted edits.
- Client code (`Canvas.tsx`, `RegionOverlay`, `TranscriptPanel`, `RegionMark`): **no code changes required**. The existing `regions.map((r, i) => …)` pattern now produces reading-order numbers automatically.

### Migration

Existing on-disk sessions under `~/.neko/sessions/` contain `PageEdits` whose `text_overrides[*].region_index` were assigned against the old (model-emission) ordering. We do not write migration code:

1. Clear `~/.neko/sessions/` as part of rolling out the change.
2. No version bump, no remap logic. Sessions are local user state, not durable artifacts.
3. The session-load path does no validation against the new region count; if a stale override survives somehow, it points at whatever region happens to live at that index. Acceptable for local-only state.

### Tests

`neko-server/tests/test_reading_order.py` — pure-function tests against `sort_for_reading`:

1. `test_empty_list` — `[]` → `[]`.
2. `test_single_region` — round-trips unchanged.
3. `test_horizontal_row_rtl` — three bubbles same Y, different X → right-to-left.
4. `test_vertical_column` — three bubbles same X, different Y → top-to-bottom.
5. `test_two_by_two_grid` — four bubbles in a 2×2 grid → TR → TL → BR → BL.
6. `test_staggered_band_tolerance` — Y-centroids within `0.5 * median_h` band together; beyond it, separate bands.
7. `test_mixed_heights` — tall caption alongside short bubbles in the same visual row.
8. `test_captions_before_bubbles` — caption at page bottom sorts before bubble at page top.
9. `test_sfx_grouped_with_bubbles` — SFX and bubbles share tier 2 and interleave by position.
10. `test_deterministic` — same input twice yields the same output.
11. `test_preserves_attributes` — `confidence`, `font_hints`, `routing` survive the sort.

Integration smoke check: assert that after a detect run on a known fixture page, `regions` is non-empty and the first region is closer to top-right than to bottom-left (loose, not strict).

### Future hooks

- **Manual reordering.** Add an optional `region_order: list[int]` to `PageEdits`. On detect load, apply it as a permutation of `sort_for_reading`'s output. No today-side work; the pure-function shape already supports it.
- **Panel-aware ordering.** Replace the body of `sort_for_reading` with a panel-first pass (detect panels → order panels RTL/TTB → order regions inside each panel with today's band algorithm). The CTD investigation in this session showed that `comic-text-detector` does not produce panel bounding boxes — a separate panel detector or a gutter-detection heuristic over the page background mask would be needed.
- **Reading-direction config.** Add a `direction: Literal["rtl", "ltr"] = "rtl"` kwarg to `sort_for_reading` when we need it. Flips the X-sort within bands.

## Investigation: CTD outputs

The `ctd-segmenter` provider runs `comic-text-detector` and currently consumes only the `seg` output. The model has three outputs:

| Output | Shape | What it is | Reading-order value |
|---|---|---|---|
| `seg` | 1×1×1024×1024 | Per-pixel text/glyph mask. | None directly; could feed future gutter detection. |
| `det` | 1×2×1024×1024 | Channel 0: vertical text spines / column centerlines. Channel 1: low-contrast text-block context map. | Marginal. |
| `blk` | 1×64512×7 | YOLOv5-style detections — `[cx, cy, w, h, obj, cls_horizontal, cls_vertical]`. After NMS, yields ~10 text-content boxes per page with a horizontal/vertical orientation class. | The orientation class is the one genuinely new signal. |

CTD does not produce panel bounding boxes, which would have been the most useful Phase 2 input. The `blk` text-block boxes overlap heavily with RT-DETR's bubble/caption detections. Per-region orientation is redundant with `FontHints.direction` we already populate. Conclusion: Phase 1 does not extract `blk`. If Phase 2 panel-aware ordering happens, the better lever is gutter detection over the page background or a dedicated panel detector — not pulling more from CTD.

## Files touched

- **New:** `neko-server/neko/pipeline/reading_order.py`
- **Edit:** `neko-server/neko/pipeline/scheduler.py` (one call site in `run_stage`, just before `persist_stage`, gated on `stage == PipelineStage.DETECT`)
- **New:** `neko-server/tests/test_reading_order.py`
- **Operational:** clear `~/.neko/sessions/` on rollout

No client-side code changes.
