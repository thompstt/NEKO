import SwiftUI

struct WelcomeView: View {
    let libraryStore: LibraryStore
    let libraryViewModel: LibraryViewModel
    let router: AppRouter

    @State private var resumeHandle: ChapterHandle?
    @State private var resumeTitle: String?
    @State private var showNewChapterSheet = false

    var body: some View {
        VStack(spacing: 16) {
            Text("NEKO")
                .font(.largeTitle).bold()
            Text("Manga translation studio")
                .foregroundStyle(.secondary)

            Spacer().frame(height: 8)

            Button {
                showNewChapterSheet = true
            } label: {
                Label("New Chapter…", systemImage: "plus.circle")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)

            Button {
                router.showLibrary()
            } label: {
                Label("Open Library", systemImage: "books.vertical")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.bordered)

            if let handle = resumeHandle, let title = resumeTitle {
                Button {
                    router.rememberOpenedChapter(handle)
                } label: {
                    Label("Resume \"\(title)\"", systemImage: "arrow.clockwise")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.bordered)
            }
        }
        .padding(24)
        .frame(width: 360, height: 260)
        .onAppear(perform: probeResume)
        .sheet(isPresented: $showNewChapterSheet) {
            NewChapterSheet(viewModel: libraryViewModel) { handle in
                showNewChapterSheet = false
                router.rememberOpenedChapter(handle)
            } onCancel: {
                showNewChapterSheet = false
            }
        }
    }

    private func probeResume() {
        guard let handle = router.resolveLastOpenedChapter(libraryStore: libraryStore) else {
            resumeHandle = nil; resumeTitle = nil; return
        }
        if let chapter = try? libraryStore.getChapter(handle.chapterId, in: handle.seriesId) {
            resumeHandle = handle
            let label = chapter.title.map { "Ch \(formatted(chapter.number)) — \($0)" }
                ?? "Ch \(formatted(chapter.number))"
            resumeTitle = label
        } else {
            resumeHandle = nil; resumeTitle = nil
        }
    }

    private func formatted(_ n: Double) -> String {
        n.truncatingRemainder(dividingBy: 1) == 0
            ? String(Int(n))
            : String(format: "%.1f", n)
    }
}
