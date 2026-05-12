# Manual Region Editing Design

Add the ability to manually draw new text regions and delete existing ones on the canvas. The primary use case is adding SFX (sound effect) regions that automated bubble detection cannot catch, and removing false positive detections.

## Motivation

Bubble-only detection mode catches 100% of speech bubble text, but SFX text drawn into the artwork is not detectable by the automated pipeline. Users need a way to manually mark these regions so they flow through OCR → translate → typeset like any other region. Users also need to delete false positives without re-running detection.

## Component 1: Canvas Mode Toggle

### Mode Switcher

A floating segmented control on the canvas, positioned next to the existing PageSummaryBadge at the bottom-left. Two modes:

| Mode | Icon | Drag Behavior | Space + Drag |
|------|------|---------------|-------------|
| View | 👆 | Pan canvas | Draw region |
| Draw | ✏️ | Draw region | Pan canvas |

The toggle is a small pill-shaped segmented picker matching the PageSummaryBadge's style (`.ultraThinMaterial` background, rounded corners, compact size).

### Cursor Feedback

- **View mode:** default arrow cursor
- **Draw mode:** crosshair cursor
- **Space held (override):** open hand cursor while panning

### Keyboard

- **Space (hold):** temporarily activates the opposite mode while held
- **Delete / Backspace:** deletes the currently selected region
- **Escape:** deselects the current region (dismisses popover)

### Interactions Unchanged in Both Modes

- Click on a region: select it, show popover
- Click on empty canvas: deselect, dismiss popover
- Pinch/scroll: zoom

## Component 2: Drawing Regions

### Draw Interaction

1. In Draw mode (or Space+drag in View mode), click-drag on the canvas to draw a rectangle
2. While dragging: show a red dashed rectangle preview with an "SFX" label above the top-left corner
3. On mouse-up: commit the region — create a `TextRegion` with type `.sfx`, `blockType: nil`, `confidence: nil`
4. The drawn rectangle coordinates must be mapped from display coordinates back to image coordinates (inverse of the existing display scaling)
5. Minimum size threshold: ignore draws smaller than 10×10 display points (prevents accidental micro-clicks)

### Coordinate Mapping (Display → Image)

The canvas already maps image coordinates to display coordinates for rendering overlays:

```
displayX = imageX * scaleX + offsetX
displayY = imageY * scaleY + offsetY
```

Drawing needs the inverse:

```
imageX = (displayX - offsetX) / scaleX
imageY = (displayY - offsetY) / scaleY
imageWidth = displayWidth / scaleX
imageHeight = displayHeight / scaleY
```

Where `scaleX`, `scaleY`, `offsetX`, `offsetY` are the same values computed in the existing `GeometryReader` inside `CanvasView`.

## Component 3: Deleting Regions

### Two Delete Paths

**Keyboard:** When a region is selected (`selectedRegionIndex != nil`), pressing Delete or Backspace removes it.

**Popover button:** A red "Delete Region" button at the bottom of `RegionPopoverView`.

### Delete Logic

The view model determines which backing array the region at `selectedRegionIndex` belongs to:

1. Count how many regions come from `applyFilters()` (the filtered `rawDetectedRegions`). Call this `filteredCount`.
2. If `selectedRegionIndex < filteredCount`: the region is a detected region. Remove the matching entry from `rawDetectedRegions` and re-run `applyFilters()`.
3. If `selectedRegionIndex >= filteredCount`: the region is manual. Remove from `manualRegions` at index `selectedRegionIndex - filteredCount`.

After deletion: set `selectedRegionIndex = nil` (dismisses popover), rebuild `regions`.

## Component 4: Data Model Changes

### MangaPage

Add one field:

```swift
var manualRegions: [TextRegion] = []
```

### WorkspaceViewModel

**New state:**
- `canvasMode: CanvasMode` — enum with `.view` and `.draw` cases, default `.view`
- `isSpaceHeld: Bool` — tracks Space key state for temporary mode override
- `drawingRect: CGRect?` — the in-progress rectangle while dragging (nil when not drawing)

**Computed property — effective mode:**
```
effectiveMode = isSpaceHeld ? (canvasMode == .view ? .draw : .view) : canvasMode
```

**Modified `applyFilters()`:** After filtering `rawDetectedRegions`, append `manualRegions` to `regions`:
```
pages[pageIndex].regions = filtered + pages[pageIndex].manualRegions
```

**New `addManualRegion(boundingBox:)`:** Creates a `TextRegion` with type `.sfx` and appends to `manualRegions`, then rebuilds `regions` via `applyFilters()`.

**New `deleteSelectedRegion()`:** Implements the delete logic from Component 3.

**Re-detection behavior:** The existing `runStep(.detect)` sets `rawDetectedRegions` directly. Add clearing of `manualRegions` in the same place. This means re-detection wipes all manual edits.

## Component 5: Popover Zoom Fix

The `RegionPopoverView` currently scales with the canvas zoom because it's inside the `ZStack` that has `.scaleEffect(zoomScale)`. Fix by applying `.scaleEffect(1 / zoomScale)` to the popover so it stays at a fixed screen size regardless of zoom level.

## Files Changed

**Modified files:**
- `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift` — add `CanvasMode` enum, `canvasMode`/`isSpaceHeld`/`drawingRect` state, `addManualRegion()`, `deleteSelectedRegion()`, update `applyFilters()` to append manual regions, clear manual regions on re-detect
- `NEKO/NEKO/Views/CanvasView.swift` — add mode toggle overlay, Space key monitoring, draw gesture handling, coordinate inverse mapping, drawing preview rectangle, cursor changes, Delete/Backspace key handling, popover zoom fix
- `NEKO/NEKO/Views/RegionPopoverView.swift` — add delete button
- `NEKO/NEKO/Models/MangaPage.swift` (struct inside WorkspaceViewModel) — add `manualRegions` field

**No changes to:**
- `TranslationPipeline` package (TextRegion stays immutable)
- `DetectionTuningPanel.swift`
- `MainWorkspaceView.swift`
- `PipelineToolbar.swift`

## Out of Scope

- Resize/move existing regions
- Merge regions
- Changing region type after creation (the popover shows the type but doesn't let you edit it)
- Persisting manual regions through re-detection
- Undo/redo
