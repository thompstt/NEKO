import SwiftUI
import UniformTypeIdentifiers

struct PageListSidebar: View {
    @Bindable var viewModel: WorkspaceViewModel
    @State private var isTargeted = false
    @State private var pendingDeleteIndex: Int?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("Pages")
                    .font(.headline)
                Spacer()
                Button(action: openFileDialog) {
                    Image(systemName: "plus")
                }
                .buttonStyle(.borderless)
            }
            .padding(12)

            Divider()

            if viewModel.pages.isEmpty {
                VStack {
                    Spacer()
                    Text("Drop manga pages here")
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                    Spacer()
                }
                .frame(maxWidth: .infinity)
            } else {
                List {
                    ForEach(Array(viewModel.pages.enumerated()), id: \.element.id) { index, page in
                        PageThumbnail(
                            page: page,
                            index: index,
                            isSelected: viewModel.selectedPageIndex == index
                        )
                        .onTapGesture {
                            viewModel.selectedPageIndex = index
                            viewModel.selectedRegionIndex = nil
                        }
                        .contextMenu {
                            Button("Delete Page…", role: .destructive) {
                                pendingDeleteIndex = index
                            }
                        }
                    }
                    .onMove { source, destination in
                        viewModel.reorderPages(from: source, to: destination)
                        if let sel = viewModel.selectedPageIndex, source.contains(sel) {
                            viewModel.selectedPageIndex = destination > sel ? destination - 1 : destination
                        }
                    }
                }
                .listStyle(.plain)
            }
        }
        .onDrop(of: [.fileURL], isTargeted: $isTargeted) { providers in
            handleDrop(providers)
            return true
        }
        .overlay {
            if isTargeted {
                RoundedRectangle(cornerRadius: 8)
                    .stroke(Color.accentColor, lineWidth: 2)
            }
        }
        .confirmationDialog(
            "Delete this page?",
            isPresented: Binding(
                get: { pendingDeleteIndex != nil },
                set: { if !$0 { pendingDeleteIndex = nil } }
            ),
            presenting: pendingDeleteIndex
        ) { index in
            Button("Delete", role: .destructive) {
                Task { await viewModel.deletePage(at: index) }
            }
            Button("Cancel", role: .cancel) { pendingDeleteIndex = nil }
        } message: { _ in
            Text("This will permanently remove the page and its translations. This cannot be undone.")
        }
    }

    private func openFileDialog() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = true
        panel.allowedContentTypes = [.png, .jpeg, .webP]
        if panel.runModal() == .OK {
            viewModel.importImages(from: panel.urls)
        }
    }

    private func handleDrop(_ providers: [NSItemProvider]) {
        for provider in providers {
            provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { data, _ in
                guard let data = data as? Data,
                      let url = URL(dataRepresentation: data, relativeTo: nil) else { return }
                Task { @MainActor in
                    viewModel.importImages(from: [url])
                }
            }
        }
    }
}

private struct PageThumbnail: View {
    let page: MangaPage
    let index: Int
    let isSelected: Bool

    var body: some View {
        VStack(spacing: 4) {
            Image(decorative: page.image, scale: 1.0)
                .resizable()
                .aspectRatio(contentMode: .fit)
                .frame(height: 100)
                .clipShape(RoundedRectangle(cornerRadius: 4))

            Text("Page \(index + 1)")
                .font(.caption2)

            Text(statusLabel)
                .font(.caption2)
                .foregroundStyle(statusColor)
        }
        .padding(6)
        .background(isSelected ? Color.accentColor.opacity(0.15) : Color.clear)
        .clipShape(RoundedRectangle(cornerRadius: 6))
        .overlay(
            RoundedRectangle(cornerRadius: 6)
                .stroke(isSelected ? Color.accentColor : Color.clear, lineWidth: 1)
        )
    }

    private var statusLabel: String {
        switch page.status {
        case .pending: return "Pending"
        case .uploading: return "Uploading"
        case .inProgress: return "In Progress"
        case .translated: return "Translated"
        }
    }

    private var statusColor: Color {
        switch page.status {
        case .pending: return .secondary
        case .uploading: return .blue
        case .inProgress: return .orange
        case .translated: return .green
        }
    }
}
