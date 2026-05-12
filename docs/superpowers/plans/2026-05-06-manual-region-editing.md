# Manual Region Editing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add manual draw-to-create and delete region capabilities to the canvas so users can mark SFX text and remove false positives.

**Architecture:** Add `CanvasMode` enum and manual region state to `WorkspaceViewModel`. Extend `CanvasView` with a mode toggle overlay, Space key monitoring, drag-to-draw gesture, keyboard delete handling, and popover zoom fix. Add delete button to `RegionPopoverView`. Manual regions are appended after filter results and cleared on re-detection.

**Tech Stack:** SwiftUI (macOS 14+), @Observable, Apple Testing framework (`import Testing`, `@Suite`, `@Test`, `#expect`)

---

### Task 1: ViewModel — CanvasMode Enum, Manual Region State, and Core Methods

**Files:**
- Modify: `NEKO/NEKO/ViewModels/WorkspaceViewModel.swift`

- [ ] **Step 1: Add CanvasMode enum and new state properties**

Add the `CanvasMode` enum above `WorkspaceViewModel` (after the existing `DetectionMode` enum), and add new state properties to the class:

```swift
enum CanvasMode: String, CaseIterable {
    case view = "View"
    case draw = "Draw"
}
```

Add to `WorkspaceViewModel` after the existing `bubbleFilteredCount` property:

```swift
var canvasMode: CanvasMode = .view
var isSpaceHeld = false
var drawingRect: CGRect?

var effectiveMode: CanvasMode {
    isSpaceHeld ? (canvasMode == .view ? .draw : .view) : canvasMode
}
```

- [ ] **Step 2: Add manualRegions to MangaPage**

In the `MangaPage` struct (same file, top), add after `detectedBubbles`:

```swift
var manualRegions: [TextRegion] = []
```

- [ ] **Step 3: Update applyFilters() to append manual regions**

In `applyFilters()`, change the final assignment from:

```swift
pages[pageIndex].regions = filtered
```

to:

```swift
pages[pageIndex].regions = filtered + pages[pageIndex].manualRegions
```

- [ ] **Step 4: Clear manualRegions on re-detection**

In `runStep(.detect)`, inside the `case .detect:` block, add after `let image = pages[pageIndex].image`:

```swift
pages[pageIndex].manualRegions = []
```

- [ ] **Step 5: Add addManualRegion method**

Add to `WorkspaceViewModel`:

```swift
func addManualRegion(boundingBox: CGRect) {
    guard let pageIndex = selectedPageIndex,
          pages.indices.contains(pageIndex) else { return }

    let region = TextRegion(
        boundingBox: boundingBox,
        contour: [
            CGPoint(x: boundingBox.minX, y: boundingBox.minY),
            CGPoint(x: boundingBox.maxX, y: boundingBox.minY),
            CGPoint(x: boundingBox.maxX, y: boundingBox.maxY),
            CGPoint(x: boundingBox.minX, y: boundingBox.maxY)
        ],
        type: .sfx
    )
    pages[pageIndex].manualRegions.append(region)
    applyFilters()
}
```

- [ ] **Step 6: Add deleteSelectedRegion method**

Add to `WorkspaceViewModel`:

```swift
func deleteSelectedRegion() {
    guard let pageIndex = selectedPageIndex,
          pages.indices.contains(pageIndex),
          let regionIndex = selectedRegionIndex,
          pages[pageIndex].regions.indices.contains(regionIndex) else { return }

    let filteredCount = pages[pageIndex].regions.count - pages[pageIndex].manualRegions.count

    if regionIndex < filteredCount {
        let targetRegion = pages[pageIndex].regions[regionIndex]
        pages[pageIndex].rawDetectedRegions.removeAll { $0 == targetRegion }
    } else {
        let manualIndex = regionIndex - filteredCount
        if pages[pageIndex].manualRegions.indices.contains(manualIndex) {
            pages[pageIndex].manualRegions.remove(at: manualIndex)
        }
    }

    selectedRegionIndex = nil
    applyFilters()
}
```

- [ ] **Step 7: Build to verify**

Run:
```bash
xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO -configuration Debug build 2>&1 | tail -5
```
Expected: `BUILD SUCCEEDED`

- [ ] **Step 8: Commit**

```bash
git add NEKO/NEKO/ViewModels/WorkspaceViewModel.swift
git commit -m "feat: add CanvasMode, manual region state, add/delete methods"
```

---

### Task 2: RegionPopoverView — Delete Button and Zoom Fix Prep

**Files:**
- Modify: `NEKO/NEKO/Views/RegionPopoverView.swift`

- [ ] **Step 1: Add delete button to the popover body**

In `RegionPopoverView`, add a delete callback property and a delete button at the bottom of the `ScrollView` content. Replace the entire `body` computed property:

```swift
var body: some View {
    VStack(alignment: .leading, spacing: 0) {
        header
        Divider()
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if let region = region {
                    regionHeader(region)

                    if let recognized = page?.recognizedTexts.first(where: { $0.region == region }) {
                        japaneseSection(recognized)
                    }

                    if let pageIndex = viewModel.selectedPageIndex,
                       let textIndex = page?.translatedTexts.firstIndex(where: { $0.original.region == region }) {
                        translationSection(pageIndex: pageIndex, textIndex: textIndex)
                    }

                    Divider()

                    Button(role: .destructive) {
                        viewModel.deleteSelectedRegion()
                    } label: {
                        Label("Delete Region", systemImage: "trash")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.bordered)
                }
            }
            .padding(10)
        }
    }
    .frame(width: 240)
    .frame(maxHeight: 300)
    .background(.ultraThickMaterial)
    .clipShape(RoundedRectangle(cornerRadius: 8))
    .shadow(color: .black.opacity(0.3), radius: 12)
}
```

- [ ] **Step 2: Build to verify**

Run:
```bash
xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO -configuration Debug build 2>&1 | tail -5
```
Expected: `BUILD SUCCEEDED`

- [ ] **Step 3: Commit**

```bash
git add NEKO/NEKO/Views/RegionPopoverView.swift
git commit -m "feat: add delete button to RegionPopoverView"
```

---

### Task 3: CanvasView — Mode Toggle Overlay and Popover Zoom Fix

**Files:**
- Modify: `NEKO/NEKO/Views/CanvasView.swift`

- [ ] **Step 1: Add the mode toggle overlay next to PageSummaryBadge**

In `CanvasView`, find the `VStack` that contains the `PageSummaryBadge` (around line 107-118). Replace the entire bottom overlay section:

```swift
VStack {
    Spacer()
    HStack {
        PageSummaryBadge(
            regionCount: page.regions.count,
            ocrCount: page.recognizedTexts.filter { !$0.japaneseText.isEmpty }.count,
            translatedCount: page.translatedTexts.count
        )

        Picker("Mode", selection: $viewModel.canvasMode) {
            ForEach(CanvasMode.allCases, id: \.self) { mode in
                Text(mode.rawValue).tag(mode)
            }
        }
        .pickerStyle(.segmented)
        .frame(width: 120)
        .padding(.horizontal, 6)
        .padding(.vertical, 4)
        .background(.ultraThinMaterial)
        .clipShape(RoundedRectangle(cornerRadius: 8))

        Spacer()
    }
    .padding(12)
}
```

- [ ] **Step 2: Fix popover zoom scaling**

Find the `RegionPopoverView` usage inside the `GeometryReader` (around line 84-89). Add `.scaleEffect(1 / zoomScale)` to the popover:

Change:
```swift
RegionPopoverView(viewModel: viewModel, regionIndex: selectedIndex)
    .position(
        x: min(rect.maxX + 130, imageGeometry.size.width - 130),
        y: max(rect.midY, 160)
    )
```

To:
```swift
RegionPopoverView(viewModel: viewModel, regionIndex: selectedIndex)
    .scaleEffect(1 / zoomScale)
    .position(
        x: min(rect.maxX + 130, imageGeometry.size.width - 130),
        y: max(rect.midY, 160)
    )
```

- [ ] **Step 3: Build to verify**

Run:
```bash
xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO -configuration Debug build 2>&1 | tail -5
```
Expected: `BUILD SUCCEEDED`

- [ ] **Step 4: Commit**

```bash
git add NEKO/NEKO/Views/CanvasView.swift
git commit -m "feat: add mode toggle overlay, fix popover zoom scaling"
```

---

### Task 4: CanvasView — Keyboard Handling (Space, Delete, Escape)

**Files:**
- Modify: `NEKO/NEKO/Views/CanvasView.swift`

- [ ] **Step 1: Add keyboard event monitoring**

Add an `.onAppear` block that installs an NSEvent local monitor for key events on the outermost `GeometryReader` in the `body`. Also add an `@State` property for the event monitors. Add at the top of the struct after the existing `@State` properties:

```swift
@State private var keyDownMonitor: Any?
@State private var keyUpMonitor: Any?
```

At the end of the outermost `GeometryReader` (after the `.simultaneousGesture` for drag), add:

```swift
.onAppear {
    keyDownMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
        if event.keyCode == 49 && !event.isARepeat {
            viewModel.isSpaceHeld = true
            return nil
        }
        if event.keyCode == 51 || event.keyCode == 117 {
            viewModel.deleteSelectedRegion()
            return nil
        }
        if event.keyCode == 53 {
            viewModel.selectedRegionIndex = nil
            return nil
        }
        return event
    }
    keyUpMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyUp) { event in
        if event.keyCode == 49 {
            viewModel.isSpaceHeld = false
            return nil
        }
        return event
    }
}
.onDisappear {
    if let monitor = keyDownMonitor { NSEvent.removeMonitor(monitor) }
    if let monitor = keyUpMonitor { NSEvent.removeMonitor(monitor) }
}
```

Key codes: 49 = Space, 51 = Backspace, 117 = Delete (Forward Delete), 53 = Escape.

- [ ] **Step 2: Add cursor change based on effective mode**

Add after the `.onDisappear` block:

```swift
.onContinuousHover { phase in
    switch phase {
    case .active:
        if viewModel.effectiveMode == .draw {
            NSCursor.crosshair.push()
        } else {
            NSCursor.arrow.push()
        }
    case .ended:
        NSCursor.pop()
    }
}
.onChange(of: viewModel.effectiveMode) { _, newMode in
    if newMode == .draw {
        NSCursor.crosshair.push()
    } else {
        NSCursor.pop()
    }
}
```

- [ ] **Step 3: Build to verify**

Run:
```bash
xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO -configuration Debug build 2>&1 | tail -5
```
Expected: `BUILD SUCCEEDED`

- [ ] **Step 4: Commit**

```bash
git add NEKO/NEKO/Views/CanvasView.swift
git commit -m "feat: add keyboard handling — Space override, Delete, Escape"
```

---

### Task 5: CanvasView — Draw Gesture and Region Preview

**Files:**
- Modify: `NEKO/NEKO/Views/CanvasView.swift`

- [ ] **Step 1: Add drawing state and replace the DragGesture**

Add a new `@State` property at the top of the struct:

```swift
@State private var dragStart: CGPoint?
```

Replace the existing `.simultaneousGesture(DragGesture()...)` block on the inner `ZStack` (the one containing the image and overlays, around line 93-105) with a gesture that checks the effective mode:

```swift
.gesture(
    DragGesture(minimumDistance: 5)
        .onChanged { value in
            if viewModel.effectiveMode == .draw {
                if dragStart == nil {
                    dragStart = value.startLocation
                }
                if let start = dragStart {
                    let origin = CGPoint(
                        x: min(start.x, value.location.x),
                        y: min(start.y, value.location.y)
                    )
                    let size = CGSize(
                        width: abs(value.location.x - start.x),
                        height: abs(value.location.y - start.y)
                    )
                    viewModel.drawingRect = CGRect(origin: origin, size: size)
                }
            } else {
                offset = value.translation
            }
        }
        .onEnded { value in
            if viewModel.effectiveMode == .draw {
                if let drawRect = viewModel.drawingRect,
                   drawRect.width >= 10 && drawRect.height >= 10,
                   let page = viewModel.selectedPage {

                    let imageSize = CGSize(
                        width: CGFloat(page.image.width),
                        height: CGFloat(page.image.height)
                    )
                    let displaySize = aspectFitSize(imageSize, in: imageGeometry_size)
                    let scaleX = displaySize.width / imageSize.width
                    let scaleY = displaySize.height / imageSize.height
                    let offsetX = (imageGeometry_size.width - displaySize.width) / 2
                    let offsetY = (imageGeometry_size.height - displaySize.height) / 2

                    let imageRect = CGRect(
                        x: (drawRect.origin.x - offsetX) / scaleX,
                        y: (drawRect.origin.y - offsetY) / scaleY,
                        width: drawRect.width / scaleX,
                        height: drawRect.height / scaleY
                    )
                    viewModel.addManualRegion(boundingBox: imageRect)
                }
                viewModel.drawingRect = nil
                dragStart = nil
            }
        }
)
```

**Important:** The `imageGeometry_size` reference needs access to the inner `GeometryReader`'s size. To make this available to the gesture, store it in a `@State` property. Add at the top of the struct:

```swift
@State private var imageGeometrySize: CGSize = .zero
```

Inside the inner `GeometryReader` (the one that renders region overlays), add at the very top of its closure body:

```swift
Color.clear.onAppear { imageGeometrySize = imageGeometry.size }
    .onChange(of: imageGeometry.size) { _, newSize in imageGeometrySize = newSize }
```

Then in the gesture code above, use `imageGeometrySize` instead of `imageGeometry_size`.

- [ ] **Step 2: Add the drawing preview rectangle overlay**

Inside the inner `GeometryReader`, after the bubble overlay `ForEach` block (around line 71) and before the popover `if let` block, add the drawing preview:

```swift
if let drawRect = viewModel.drawingRect {
    ZStack(alignment: .topLeading) {
        Rectangle()
            .stroke(.red, style: StrokeStyle(lineWidth: 2, dash: [6, 4]))
            .frame(width: drawRect.width, height: drawRect.height)

        Text("SFX")
            .font(.caption2.bold())
            .foregroundStyle(.red)
            .offset(x: 2, y: -16)
    }
    .position(x: drawRect.midX, y: drawRect.midY)
    .allowsHitTesting(false)
}
```

- [ ] **Step 3: Build to verify**

Run:
```bash
xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO -configuration Debug build 2>&1 | tail -5
```
Expected: `BUILD SUCCEEDED`

- [ ] **Step 4: Commit**

```bash
git add NEKO/NEKO/Views/CanvasView.swift
git commit -m "feat: add draw gesture with region preview and coordinate mapping"
```

---

### Task 6: Integration Verification

**Files:**
- No new files — verify the full build and existing tests still pass.

- [ ] **Step 1: Run the full Xcode build**

```bash
xcodebuild -project NEKO/NEKO.xcodeproj -scheme NEKO -configuration Debug build 2>&1 | tail -5
```
Expected: `BUILD SUCCEEDED`

- [ ] **Step 2: Run the TranslationPipeline test suite**

```bash
cd Packages/TranslationPipeline && swift test 2>&1 | tail -5
```
Expected: `Test run with 36 tests in 9 suites passed`

- [ ] **Step 3: Verify no regressions in existing region display**

Open the app manually and verify:
1. Existing detected regions still render with blue boxes
2. Bubble overlays still render with green dashed boxes
3. PageSummaryBadge still appears at bottom-left
4. The new mode toggle (View/Draw) appears next to the badge
5. Clicking a region still shows the popover
6. The popover now has a Delete button at the bottom

- [ ] **Step 4: Verify new features**

Test in the app:
1. Switch to Draw mode — cursor becomes crosshair
2. Draw a rectangle on the canvas — red dashed preview appears while dragging
3. Release — orange SFX region appears at the drawn location
4. Click the new region — popover shows "SFX" type
5. Click Delete button in popover — region disappears
6. Draw another region, select it, press Delete key — region disappears
7. In View mode, hold Space and drag — draws a region (Space override)
8. In Draw mode, hold Space and drag — pans the canvas
9. Press Escape — deselects any selected region
10. Zoom in/out — popover stays at fixed screen size
11. Run Re-detect — manual regions are cleared

- [ ] **Step 5: Final commit if any fixes were needed**

```bash
git add -A && git commit -m "fix: integration fixes for manual region editing"
```

Only run this step if fixes were needed. Skip if everything worked.
