import SwiftUI

struct RegionPopoverView: View {
    @Bindable var viewModel: WorkspaceViewModel
    let regionIndex: Int

    private var page: MangaPage? { viewModel.selectedPage }
    private var region: ServerTextRegion? {
        let regions = viewModel.filteredRegions
        guard regions.indices.contains(regionIndex) else { return nil }
        return regions[regionIndex]
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    if let region = region {
                        regionHeader(region)

                        if let hints = region.fontHints {
                            fontHintsSection(hints)
                        }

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

    private var header: some View {
        HStack {
            Text("Region \(regionIndex + 1)")
                .font(.subheadline.bold())
            Spacer()
            Button {
                viewModel.selectedRegionIndex = nil
            } label: {
                Image(systemName: "xmark")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            .buttonStyle(.plain)
        }
        .padding(10)
    }

    private func regionHeader(_ region: ServerTextRegion) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(region.regionType.rawValue.capitalized)
                .font(.caption.bold())
                .foregroundStyle(.secondary)
            HStack {
                let rect = region.cgRect
                Text("\(Int(rect.width))x\(Int(rect.height))")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Spacer()
                Text(String(format: "%.0f%%", region.confidence * 100))
                    .font(.caption.bold())
                    .foregroundStyle(region.confidence > 0.8 ? .green : .orange)
            }
        }
    }

    private func fontHintsSection(_ hints: ServerFontHints) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("Font Hints", systemImage: "textformat")
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 8) {
                    colorSwatch(hints.textColor, label: "Text")
                    colorSwatch(hints.strokeColor, label: "Stroke")
                }

                HStack {
                    metric("Size", String(format: "%.0fpx", hints.fontSize))
                    Spacer()
                    metric("Stroke", String(format: "%.1fpx", hints.strokeWidth))
                }
                HStack {
                    metric("Line", String(format: "%.2f", hints.lineSpacing))
                    Spacer()
                    metric("Angle", String(format: "%.1f°", hints.angle))
                }
                HStack {
                    metric("Direction", hints.direction.capitalized)
                    Spacer()
                }
            }
            .padding(6)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color(nsColor: .textBackgroundColor))
            .clipShape(RoundedRectangle(cornerRadius: 4))
        }
    }

    private func colorSwatch(_ rgb: [Int], label: String) -> some View {
        let color: Color = {
            guard rgb.count == 3 else { return .gray }
            return Color(
                red: Double(rgb[0]) / 255.0,
                green: Double(rgb[1]) / 255.0,
                blue: Double(rgb[2]) / 255.0
            )
        }()
        let hex: String = {
            guard rgb.count == 3 else { return "—" }
            return String(format: "#%02X%02X%02X", rgb[0], rgb[1], rgb[2])
        }()
        return HStack(spacing: 4) {
            RoundedRectangle(cornerRadius: 3)
                .fill(color)
                .overlay(RoundedRectangle(cornerRadius: 3).stroke(.secondary.opacity(0.4), lineWidth: 0.5))
                .frame(width: 14, height: 14)
            VStack(alignment: .leading, spacing: 0) {
                Text(label).font(.caption2).foregroundStyle(.secondary)
                Text(hex).font(.caption2.monospaced())
            }
        }
    }

    private func metric(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(label).font(.caption2).foregroundStyle(.secondary)
            Text(value).font(.caption.monospaced())
        }
    }

    private func japaneseSection(_ recognized: ServerRecognizedText) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("Japanese", systemImage: "character.ja")
                .font(.caption.bold())
                .foregroundStyle(.secondary)
            Text(recognized.text)
                .font(.callout)
                .padding(6)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color(nsColor: .textBackgroundColor))
                .clipShape(RoundedRectangle(cornerRadius: 4))
        }
    }

    private func translationSection(pageIndex: Int, textIndex: Int) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("English", systemImage: "character.en")
                .font(.caption.bold())
                .foregroundStyle(.secondary)
            TextField(
                "Translation",
                text: Binding(
                    get: { viewModel.pages[pageIndex].translatedTexts[textIndex].translatedText },
                    set: { newValue in
                        viewModel.pages[pageIndex].translatedTexts[textIndex].translatedText = newValue
                    }
                ),
                axis: .vertical
            )
            .textFieldStyle(.roundedBorder)
            .font(.callout)
            .lineLimit(2...4)
        }
    }
}
