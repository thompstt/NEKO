import SwiftUI

struct DetectionTuningPanel: View {
    @Bindable var viewModel: WorkspaceViewModel

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Detection Tuning")
                .font(.headline)
                .padding(12)

            Divider()

            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    serverSection
                    bubbleDetectionSection
                    liveFiltersSection
                    statsSection
                }
                .padding(12)
            }
        }
        .background(Color(nsColor: .controlBackgroundColor))
    }

    private var serverSection: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("Server", systemImage: "network")
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            HStack(spacing: 6) {
                Circle()
                    .fill(viewModel.isServerConnected ? .green : .red)
                    .frame(width: 8, height: 8)
                Text(viewModel.isServerConnected ? "Connected" : "Disconnected")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            if !viewModel.loadingStages.isEmpty {
                ForEach(Array(viewModel.loadingStages), id: \.self) { stage in
                    HStack {
                        ProgressView()
                            .scaleEffect(0.6)
                        Text("Loading \(stage)...")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        if let progress = viewModel.stageProgress[stage] {
                            Spacer()
                            Text(String(format: "%.0f%%", progress * 100))
                                .font(.caption.monospaced())
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }
        }
    }

    private var bubbleDetectionSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("Bubble Detection", systemImage: "bubble.left")
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            VStack(alignment: .leading, spacing: 2) {
                HStack {
                    Text("Confidence")
                        .font(.caption)
                    Spacer()
                    Text(String(format: "%.2f", viewModel.bubbleConfidence))
                        .font(.caption.monospaced())
                        .foregroundStyle(.secondary)
                }
                Slider(value: $viewModel.bubbleConfidence, in: 0.1...1.0, step: 0.05)
            }

            Button {
                Task { await viewModel.runStep(.detect) }
            } label: {
                Label("Re-detect", systemImage: "arrow.clockwise")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)
            .disabled(viewModel.isProcessing || viewModel.selectedPage == nil)
        }
    }

    private var liveFiltersSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            Label("Live Filters", systemImage: "line.3.horizontal.decrease")
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            VStack(alignment: .leading, spacing: 4) {
                Text("Block Types")
                    .font(.caption)
                blockTypeToggle("Text", type: .text)
                blockTypeToggle("Picture", type: .picture)
                blockTypeToggle("Ruler", type: .ruler)
                blockTypeToggle("Barcode", type: .barcode)
            }

            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    Text("Confidence")
                        .font(.caption)
                    Spacer()
                    Text(String(format: "%.2f", viewModel.filterMinConfidence))
                        .font(.caption.monospaced())
                        .foregroundStyle(.secondary)
                }
                Slider(value: Binding(
                    get: { Double(viewModel.filterMinConfidence) },
                    set: { viewModel.filterMinConfidence = Float($0) }
                ), in: 0...1, step: 0.05)
            }

            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    Text("Min Region Size")
                        .font(.caption)
                    Spacer()
                    Text(String(format: "%.1f%%", viewModel.filterMinSize * 100))
                        .font(.caption.monospaced())
                        .foregroundStyle(.secondary)
                }
                Slider(value: $viewModel.filterMinSize, in: 0...0.1, step: 0.005)
            }
        }
    }

    private var statsSection: some View {
        VStack(alignment: .leading, spacing: 4) {
            Label("Detection Stats", systemImage: "chart.bar")
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            LabeledContent("Server regions") {
                Text("\(viewModel.selectedPage?.regions.count ?? 0)")
                    .font(.caption.monospaced())
            }
            .font(.caption)

            LabeledContent("Manual regions") {
                Text("\(viewModel.selectedPage?.manualRegions.count ?? 0)")
                    .font(.caption.monospaced())
            }
            .font(.caption)

            LabeledContent("After filters") {
                Text("\(viewModel.filteredRegionCount)")
                    .font(.caption.monospaced())
                    .foregroundStyle(.green)
            }
            .font(.caption)
        }
    }

    private func blockTypeToggle(_ label: String, type: ServerBlockType) -> some View {
        Toggle(label, isOn: Binding(
            get: { viewModel.filterBlockTypes.contains(type) },
            set: { enabled in
                if enabled {
                    viewModel.filterBlockTypes.insert(type)
                } else {
                    viewModel.filterBlockTypes.remove(type)
                }
            }
        ))
        .font(.caption)
        .toggleStyle(.checkbox)
    }
}
