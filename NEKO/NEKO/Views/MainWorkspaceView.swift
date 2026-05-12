import SwiftUI

struct MainWorkspaceView: View {
    let handle: ChapterHandle
    let libraryStore: LibraryStore
    let libraryViewModel: LibraryViewModel
    let router: AppRouter

    @State private var viewModel: WorkspaceViewModel

    init(
        handle: ChapterHandle,
        libraryStore: LibraryStore,
        libraryViewModel: LibraryViewModel,
        router: AppRouter
    ) {
        self.handle = handle
        self.libraryStore = libraryStore
        self.libraryViewModel = libraryViewModel
        self.router = router

        let connection = ServerConnection()
        let client = NEKOClient(connection: connection)
        let eventStream = EventStream(connection: connection)

        let chapterDir = libraryStore.chapterURL(seriesId: handle.seriesId, chapterId: handle.chapterId)
        let workspaceStore = try? WorkspaceStore(rootURL: chapterDir)
        let chapter = try? libraryStore.getChapter(handle.chapterId, in: handle.seriesId)

        _viewModel = State(initialValue: WorkspaceViewModel(
            client: client,
            eventStream: eventStream,
            store: workspaceStore,
            libraryStore: libraryStore,
            chapter: chapter
        ))
    }

    var body: some View {
        NavigationSplitView {
            PageListSidebar(viewModel: viewModel)
                .frame(minWidth: 150)
        } detail: {
            VStack(spacing: 0) {
                workspaceToolbar
                Divider()
                PipelineToolbar(viewModel: viewModel)
                HSplitView {
                    CanvasView(viewModel: viewModel)
                        .frame(minWidth: 300)
                    DetectionTuningPanel(viewModel: viewModel)
                        .frame(minWidth: 240, idealWidth: 300, maxWidth: 450)
                }
            }
        }
        .frame(minWidth: 800, minHeight: 600)
        .onAppear { viewModel.start() }
        .onDisappear { viewModel.stop() }
    }

    private var workspaceToolbar: some View {
        HStack {
            Button {
                router.closeWorkspace()
            } label: {
                Label("Library", systemImage: "chevron.backward")
            }
            .buttonStyle(.borderless)
            Spacer().frame(width: 12)
            if let chapter = viewModel.chapter {
                Text(chapterTitle(chapter)).font(.headline)
            }
            Spacer()
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
    }

    private func chapterTitle(_ ch: Chapter) -> String {
        let n = ch.number.truncatingRemainder(dividingBy: 1) == 0
            ? String(Int(ch.number))
            : String(format: "%.1f", ch.number)
        if let t = ch.title { return "Ch \(n) — \(t)" }
        return "Ch \(n)"
    }
}
