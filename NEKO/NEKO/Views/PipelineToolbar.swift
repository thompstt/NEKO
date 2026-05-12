import SwiftUI
import AppKit
import UniformTypeIdentifiers

struct PipelineToolbar: View {
    @Bindable var viewModel: WorkspaceViewModel

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 6) {
                ForEach(PipelineStep.allCases, id: \.self) { step in
                    stepButton(step)
                }

                Spacer()

                if let error = viewModel.errorMessage {
                    Text(error)
                        .font(.caption)
                        .foregroundStyle(.red)
                        .lineLimit(2)
                        .truncationMode(.tail)
                        .frame(maxWidth: 400)
                        .help(error)
                }

                Toggle(isOn: $viewModel.showOriginal) {
                    Label("Original", systemImage: "eye")
                }
                .toggleStyle(.button)
                .disabled(viewModel.selectedPage == nil)

                Button("Run All") {
                    Task { await viewModel.runAll() }
                }
                .buttonStyle(.borderedProminent)
                .tint(.green)
                .disabled(viewModel.isProcessing || viewModel.selectedPage == nil || !viewModel.isServerConnected)

                Button("Export") {
                    guard let image = viewModel.selectedPage?.finalImage else { return }
                    let panel = NSSavePanel()
                    panel.allowedContentTypes = [.png]
                    panel.nameFieldStringValue = "translated_page.png"
                    if panel.runModal() == .OK, let url = panel.url {
                        try? ExportService().exportPNG(image: image, to: url)
                    }
                }
                .disabled(viewModel.selectedPage?.finalImage == nil)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)

            Divider()
        }
        .background(Color(nsColor: .windowBackgroundColor))
    }

    private func stepButton(_ step: PipelineStep) -> some View {
        let isActive = step == viewModel.currentStep
        let isCompleted = step.rawValue < viewModel.currentStep.rawValue
        let isLoading = viewModel.loadingStages.contains(step.serverStage)

        return Button(step.label) {
            Task { await viewModel.runStep(step) }
        }
        .buttonStyle(.bordered)
        .tint(isActive ? .accentColor : (isCompleted ? .accentColor.opacity(0.5) : nil))
        .disabled(viewModel.isProcessing || viewModel.selectedPage == nil || isLoading || !viewModel.isServerConnected)
        .overlay {
            if isLoading || (viewModel.isProcessing && step == viewModel.currentStep) {
                ProgressView()
                    .scaleEffect(0.6)
            }
        }
    }
}
