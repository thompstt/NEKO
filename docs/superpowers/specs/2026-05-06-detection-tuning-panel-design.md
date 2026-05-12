# Detection Tuning Panel Design

Reorganize the main workspace to replace the RegionInspector right panel with a Detection Tuning Panel. Move region detail to a floating popover and page summary to a compact floating badge.

## Motivation

The current right panel (RegionInspectorView) shows region details and page summary — reference info you glance at occasionally. Detection tuning is the active workflow need: adjusting filters and seeing boxes update live on the canvas. The tuning panel belongs in a permanent, always-visible position.

## Layout Changes

### Before

```
┌──────────┬─────────────────┬──────────────┐
│ Page     │   Canvas        │   Region     │
│ List     │  + Toolbar      │  Inspector   │
│ Sidebar  │                 │  (260px)     │
└──────────┴─────────────────┴──────────────┘
```

### After

```
┌──────────┬─────────────────┬──────────────┐
│ Page     │   Canvas        │  Detection   │
│ List     │  + Toolbar      │  Tuning      │
│ Sidebar  │                 │  Panel       │
│          │  ┌──────────┐   │  (260px)     │
│          │  │ Region   │   │              │
│          │  │ Popover  │   │              │
│          │  └──────────┘   │              │
│          │                 │              │
│          │  [12 regions │ 10 OCR │ 10 tr] │
└──────────┴─────────────────┴──────────────┘
```

## Component 1: Region Inspector Popover

The region detail view becomes a floating popover that appears when clicking a detection box on the canvas.

**Content:** Same as current RegionInspectorView's selected-region mode:
- Region header (index, type, dimensions)
- Japanese text section with confidence
- English translation text field (editable)
- Typeset options

**Behavior:**
- Appears near the clicked region on the canvas (anchored to the region's position, offset so it doesn't cover the region)
- Close button (X) dismisses it
- Clicking a different region moves/updates the popover
- Clicking empty canvas dismisses it
- Does not appear until a region is clicked (no region selected by default)

**Implementation:** Extract the selected-region content from `RegionInspectorView` into a new `RegionPopoverView`. Display it as a `.popover` or positioned overlay in `CanvasView`.

## Component 2: Page Summary Badge

The page summary becomes a compact floating badge at the bottom-left of the canvas.

**Content:** Single-line stats: region count, OCR count, translated count.

**Format:** `12 regions │ 10 OCR │ 10 translated`

**Behavior:**
- Always visible when a page is loaded
- Non-interactive (display only)
- Semi-transparent background, doesn't block canvas interaction

**Implementation:** A small overlay `View` positioned at `.bottom.leading` of the canvas area.

## Component 3: Detection Tuning Panel

Takes the right-side 260px panel position. Split into two sections: API Settings (require re-detection) and Live Filters (update canvas overlay instantly).

### API Settings Section

These change the API request. Adjusting them requires clicking "Re-detect" to take effect.

| Control | Type | Options | Default |
|---------|------|---------|---------|
| Model | Segmented picker | `stable` / `latest` | `stable` |
| Layout Mode | Segmented picker | `ML` / `Legacy` | `ML` |
| Re-detect button | Button | — | — |

**Model** maps to `Feature.model`: `"builtin/stable"` or `"builtin/latest"`.

**Layout Mode** maps to `imageContext.textDetectionParams.advancedOcrOptions`. ML mode sends no options (default). Legacy mode sends `["legacyLayout"]`.

**Re-detect button** reconfigures the detector with the new API settings and re-runs detection only (not OCR/translation/inpainting) on the current page. The existing toolbar buttons handle the other pipeline steps.

### Live Filters Section

These filter existing detection results client-side. Adjusting them updates the canvas overlay boxes instantly — no API call needed.

| Control | Type | Range | Default |
|---------|------|-------|---------|
| Block Types | Checkboxes | TEXT, PICTURE, RULER, BARCODE | TEXT only |
| Confidence | Slider | 0.0 – 1.0 | 0.0 (show all) |
| Min Region Size | Slider | 0% – 10% | 2% |
| Merge Distance | Slider | 0 – 50px | 15px |

**Block Types:** Checkboxes for each `blockType` value. Only checked types are shown. Default: only TEXT checked.

**Confidence:** Minimum confidence threshold. Blocks below this value are hidden. Default 0.0 (no filtering) so the user can see everything and raise the threshold as needed.

**Min Region Size:** Minimum dimension as percentage of image height. Regions smaller than this in both width AND height are filtered (furigana filter). Uses OR logic — large in either dimension passes.

**Merge Distance:** How close regions must be (in pixels) to merge into one. Applied after other filters.

### Detection Stats

Below the filters, show a stats summary:

- Raw blocks: total blocks from API
- After filters: blocks visible on canvas
- Filtered out: difference

### Data Flow

```
API Response
  └─ fullTextAnnotation.pages[0].blocks (with blockType, confidence)
       └─ Store as "raw" unfiltered results
            └─ Apply live filters (blockType → confidence → minSize → merge)
                 └─ Display on canvas as overlay boxes
```

The key change: `CloudTextDetector` must parse and store `blockType` and `confidence` per block. Filtering happens in the view layer (or view model), not in the detector. The detector returns all blocks; the view model applies the current filter settings to decide what to display.

## Changes to CloudTextDetector

Parse additional fields from the `fullTextAnnotation` response:

- `block.blockType` (String enum: `TEXT`, `PICTURE`, `RULER`, `BARCODE`, `UNKNOWN`)
- `block.confidence` (Float, 0-1)

Add these to the API request based on tuning panel settings:

- `Feature.model` field: `"builtin/stable"` or `"builtin/latest"`
- `imageContext.textDetectionParams.advancedOcrOptions`: `["legacyLayout"]` or omitted

Remove the hardcoded furigana filter from the detector — filtering moves to the view model.

## Changes to TextRegion Model

Add optional fields to `TextRegion` to carry block metadata through the pipeline:

- `blockType: BlockType?` (new enum: `.text`, `.picture`, `.ruler`, `.barcode`, `.unknown`)
- `confidence: Float?`

These are optional so `LocalTextDetector` and other code that creates `TextRegion` values doesn't need to change.

## Settings Migration

Move the existing detection-related settings from `SettingsView` Processing tab to the new Detection Tuning Panel:

- Remove: "Use cloud text detection" toggle, min text height slider, merge distance slider from SettingsView
- Keep in SettingsView: "Use cloud OCR" toggle, "Use cloud inpainting" toggle
- The cloud/local detection choice becomes implicit: if the tuning panel is visible and active, cloud detection is being used. Add a local/cloud toggle at the top of the tuning panel.

## Files Changed

**New files:**
- `NEKO/NEKO/Views/RegionPopoverView.swift` — floating region inspector
- `NEKO/NEKO/Views/PageSummaryBadge.swift` — compact stats overlay
- `NEKO/NEKO/Views/DetectionTuningPanel.swift` — right-side tuning panel

**Modified files:**
- `NEKO/NEKO/Views/MainWorkspaceView.swift` — replace RegionInspector with DetectionTuningPanel, add popover and badge overlays
- `NEKO/NEKO/Views/SettingsView.swift` — remove detection-specific controls
- `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift` — add filter state, raw/filtered region logic
- `Packages/TranslationPipeline/Sources/TranslationPipeline/Models/TextRegion.swift` — add optional blockType and confidence
- `Packages/TranslationPipeline/Sources/TranslationPipeline/Detection/CloudTextDetector.swift` — parse blockType/confidence, accept model/layout params, remove hardcoded filters

**Deleted files:**
- `NEKO/NEKO/Views/RegionInspectorView.swift` — functionality split into RegionPopoverView and PageSummaryBadge

## Out of Scope

- Manual region editing (add/delete/merge) — separate future feature
- Local detection tuning (Apple Vision) — keep existing slider approach in settings for now
- Changes to OCR, translation, inpainting, or typesetting pipeline steps
