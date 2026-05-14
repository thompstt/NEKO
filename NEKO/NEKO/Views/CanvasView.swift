import SwiftUI
import AppKit

struct CanvasView: View {
    @Bindable var viewModel: WorkspaceViewModel
    @State private var zoomScale: CGFloat = 1.0
    @State private var lastZoomScale: CGFloat = 1.0
    @State private var offset: CGSize = .zero
    @State private var lastOffset: CGSize = .zero
    @State private var keyDownMonitor: Any?
    @State private var keyUpMonitor: Any?
    @State private var dragStart: CGPoint?
    @State private var imageGeometrySize: CGSize = .zero
    @State private var containerSize: CGSize = .zero

    var body: some View {
        GeometryReader { geometry in
            ZStack {
                Color(nsColor: .controlBackgroundColor)
                    .onTapGesture {
                        viewModel.selectedRegionIndex = nil
                    }

                if let page = viewModel.selectedPage {
                    let displayImage = viewModel.showOriginal ? page.image : (page.finalImage ?? page.cleanedImage ?? page.image)

                    ZStack {
                        Image(decorative: displayImage, scale: 1.0)
                            .resizable()
                            .aspectRatio(contentMode: .fit)

                        if viewModel.showMaskOverlay, let mask = page.maskImage {
                            Color.red
                                .mask {
                                    Image(decorative: mask, scale: 1.0)
                                        .resizable()
                                        .aspectRatio(contentMode: .fit)
                                        .luminanceToAlpha()
                                }
                                .opacity(0.45)
                                .allowsHitTesting(false)
                        }

                        GeometryReader { imageGeometry in
                            Color.clear.onAppear { imageGeometrySize = imageGeometry.size }
                                .onChange(of: imageGeometry.size) { _, newSize in imageGeometrySize = newSize }
                            let imageSize = CGSize(
                                width: CGFloat(page.image.width),
                                height: CGFloat(page.image.height)
                            )
                            let displaySize = aspectFitSize(imageSize, in: imageGeometry.size)
                            let scaleX = displaySize.width / imageSize.width
                            let scaleY = displaySize.height / imageSize.height
                            let offsetX = (imageGeometry.size.width - displaySize.width) / 2
                            let offsetY = (imageGeometry.size.height - displaySize.height) / 2

                            let regions = viewModel.filteredRegions
                            ForEach(Array(regions.enumerated()), id: \.offset) { index, region in
                                let rect = regionDisplayRect(region, scaleX: scaleX, scaleY: scaleY, offsetX: offsetX, offsetY: offsetY)

                                Rectangle()
                                    .stroke(
                                        regionColor(region.regionType, isSelected: viewModel.selectedRegionIndex == index),
                                        style: region.regionType == .bubble
                                            ? StrokeStyle(lineWidth: 2)
                                            : StrokeStyle(lineWidth: 2, dash: [5, 3])
                                    )
                                    .fill(regionColor(region.regionType, isSelected: viewModel.selectedRegionIndex == index).opacity(0.1))
                                    .frame(width: rect.width, height: rect.height)
                                    .position(x: rect.midX, y: rect.midY)
                                    .onTapGesture {
                                        viewModel.selectedRegionIndex = index
                                    }
                            }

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

                            if let selectedIndex = viewModel.selectedRegionIndex,
                               regions.indices.contains(selectedIndex) {
                                let region = regions[selectedIndex]
                                let rect = regionDisplayRect(region, scaleX: scaleX, scaleY: scaleY, offsetX: offsetX, offsetY: offsetY)

                                RegionPopoverView(viewModel: viewModel, regionIndex: selectedIndex)
                                    .scaleEffect(1 / zoomScale)
                                    .position(
                                        x: min(rect.maxX + 130, imageGeometry.size.width - 130),
                                        y: max(rect.midY, 160)
                                    )
                            }
                        }
                    }
                    .scaleEffect(zoomScale)
                    .offset(offset)

                    VStack {
                        Spacer()
                        HStack {
                            PageSummaryBadge(
                                regionCount: viewModel.filteredRegions.count,
                                ocrCount: page.recognizedTexts.filter { !$0.text.isEmpty }.count,
                                translatedCount: page.translatedTexts.count
                            )

                            Picker("Mode", selection: $viewModel.canvasMode) {
                                ForEach(CanvasMode.allCases, id: \.self) { mode in
                                    Text(mode.rawValue).tag(mode)
                                }
                            }
                            .pickerStyle(.segmented)
                            .labelsHidden()
                            .frame(width: 120)
                            .padding(.horizontal, 6)
                            .padding(.vertical, 4)
                            .background(.ultraThinMaterial)
                            .clipShape(RoundedRectangle(cornerRadius: 8))

                            if page.maskImage != nil {
                                Toggle(isOn: $viewModel.showMaskOverlay) {
                                    Label("Mask", systemImage: "square.on.square.dashed")
                                        .labelStyle(.titleAndIcon)
                                        .font(.caption)
                                }
                                .toggleStyle(.button)
                                .controlSize(.small)
                                .padding(.horizontal, 4)
                                .background(.ultraThinMaterial)
                                .clipShape(RoundedRectangle(cornerRadius: 8))
                            }

                            Spacer()
                        }
                        .padding(12)
                    }
                } else {
                    Text("Select a page to begin")
                        .foregroundStyle(.secondary)
                }
            }
            .onAppear { containerSize = geometry.size }
            .onChange(of: geometry.size) { _, newSize in containerSize = newSize }
            .gesture(
                MagnifyGesture()
                    .onChanged { value in
                        zoomScale = max(0.5, min(5.0, lastZoomScale * value.magnification))
                    }
                    .onEnded { value in
                        zoomScale = max(0.5, min(5.0, lastZoomScale * value.magnification))
                        lastZoomScale = zoomScale
                    }
            )
            .simultaneousGesture(
                DragGesture(minimumDistance: 5)
                    .onChanged { value in
                        if viewModel.effectiveMode == .draw {
                            let localStart = screenToLocal(value.startLocation)
                            let localPoint = screenToLocal(value.location)
                            if dragStart == nil {
                                dragStart = localStart
                            }
                            if let start = dragStart {
                                let origin = CGPoint(
                                    x: min(start.x, localPoint.x),
                                    y: min(start.y, localPoint.y)
                                )
                                let size = CGSize(
                                    width: abs(localPoint.x - start.x),
                                    height: abs(localPoint.y - start.y)
                                )
                                viewModel.drawingRect = CGRect(origin: origin, size: size)
                            }
                        } else {
                            offset = CGSize(
                                width: lastOffset.width + value.translation.width,
                                height: lastOffset.height + value.translation.height
                            )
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
                                let displaySize = aspectFitSize(imageSize, in: imageGeometrySize)
                                let scaleX = displaySize.width / imageSize.width
                                let scaleY = displaySize.height / imageSize.height
                                let displayOffsetX = (imageGeometrySize.width - displaySize.width) / 2
                                let displayOffsetY = (imageGeometrySize.height - displaySize.height) / 2

                                let imageRect = CGRect(
                                    x: (drawRect.origin.x - displayOffsetX) / scaleX,
                                    y: (drawRect.origin.y - displayOffsetY) / scaleY,
                                    width: drawRect.width / scaleX,
                                    height: drawRect.height / scaleY
                                )
                                viewModel.addManualRegion(boundingBox: imageRect)
                            }
                            viewModel.drawingRect = nil
                            dragStart = nil
                        } else {
                            lastOffset = offset
                        }
                    }
            )
            .onAppear {
                keyDownMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
                    if isEditingText() { return event }
                    if event.keyCode == 49 {
                        if !event.isARepeat {
                            viewModel.isSpaceHeld = true
                        }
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
                    if isEditingText() { return event }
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
        }
    }

    private func regionDisplayRect(_ region: ServerTextRegion, scaleX: CGFloat, scaleY: CGFloat, offsetX: CGFloat, offsetY: CGFloat) -> CGRect {
        let box = region.cgRect
        return CGRect(
            x: box.origin.x * scaleX + offsetX,
            y: box.origin.y * scaleY + offsetY,
            width: box.width * scaleX,
            height: box.height * scaleY
        )
    }

    private func regionColor(_ type: ServerRegionType, isSelected: Bool) -> Color {
        if isSelected { return .yellow }
        switch type {
        case .bubble: return .blue
        case .caption: return .green
        case .sfx: return .orange
        }
    }

    private func screenToLocal(_ point: CGPoint) -> CGPoint {
        let centerX = containerSize.width / 2
        let centerY = containerSize.height / 2
        return CGPoint(
            x: (point.x - centerX - offset.width) / zoomScale + centerX,
            y: (point.y - centerY - offset.height) / zoomScale + centerY
        )
    }

    private func aspectFitSize(_ imageSize: CGSize, in containerSize: CGSize) -> CGSize {
        let widthRatio = containerSize.width / imageSize.width
        let heightRatio = containerSize.height / imageSize.height
        let scale = min(widthRatio, heightRatio)
        return CGSize(width: imageSize.width * scale, height: imageSize.height * scale)
    }
}

/// True when the key window's first responder is an editable text view —
/// in which case the canvas's NSEvent monitor must pass the key through
/// so the user can type, backspace, paste, etc. in TextFields anywhere
/// in the app (notably Settings).
private func isEditingText() -> Bool {
    guard let responder = NSApp.keyWindow?.firstResponder else { return false }
    if let textView = responder as? NSTextView, textView.isEditable { return true }
    return responder.isKind(of: NSTextView.self)
        || responder is NSText
}
