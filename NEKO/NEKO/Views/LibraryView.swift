import SwiftUI

struct LibraryView: View {
    @Bindable var viewModel: LibraryViewModel
    let router: AppRouter

    @State private var showNewSeries = false
    @State private var showNewChapter = false
    @State private var editingSeries: Series?
    @State private var editingChapter: Chapter?
    @State private var pendingDelete: PendingDelete?

    enum PendingDelete: Identifiable {
        case series(Series)
        case chapter(Chapter, pageCount: Int)
        var id: String {
            switch self {
            case .series(let s): return "s-\(s.id)"
            case .chapter(let c, _): return "c-\(c.id)"
            }
        }
    }

    var body: some View {
        NavigationSplitView {
            sidebar
        } detail: {
            detail
        }
        .frame(minWidth: 960, minHeight: 620)
        .onAppear { viewModel.load() }
        .sheet(isPresented: $showNewSeries) {
            NewSeriesSheet(viewModel: viewModel) { _ in showNewSeries = false } onCancel: { showNewSeries = false }
        }
        .sheet(isPresented: $showNewChapter) {
            NewChapterSheet(viewModel: viewModel) { handle in
                showNewChapter = false
                router.rememberOpenedChapter(handle)
            } onCancel: { showNewChapter = false }
        }
        .sheet(item: $editingSeries) { s in
            EditSeriesSheet(viewModel: viewModel, draft: s) { editingSeries = nil }
        }
        .sheet(item: $editingChapter) { c in
            EditChapterSheet(viewModel: viewModel, draft: c) { editingChapter = nil }
        }
        .confirmationDialog(deleteTitle(pendingDelete), isPresented: deleteIsPresented, presenting: pendingDelete) { item in
            Button("Delete", role: .destructive) {
                Task { await performDelete(item) }
            }
            Button("Cancel", role: .cancel) { pendingDelete = nil }
        } message: { item in
            Text(deleteMessage(item))
        }
    }

    // MARK: - Sidebar

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("Series").font(.headline)
                Spacer()
                Button { showNewSeries = true } label: { Image(systemName: "plus") }
                    .buttonStyle(.borderless)
            }
            .padding(12)
            Divider()
            List(selection: Binding(
                get: { viewModel.selectedSeriesId },
                set: { id in
                    viewModel.selectedSeriesId = id
                    if let id { viewModel.loadChapters(for: id) }
                }
            )) {
                ForEach(viewModel.series) { s in
                    HStack {
                        Text(s.name)
                        Spacer()
                        Text("(\(viewModel.chaptersBySeriesId[s.id]?.count ?? 0))")
                            .foregroundStyle(.secondary)
                            .font(.caption)
                    }
                    .tag(Optional(s.id))
                    .contextMenu {
                        Button("Edit Metadata…") { editingSeries = s }
                        Button("Delete Series…", role: .destructive) {
                            pendingDelete = .series(s)
                        }
                    }
                }
            }
        }
        .frame(minWidth: 220)
    }

    // MARK: - Detail

    @ViewBuilder
    private var detail: some View {
        if let sid = viewModel.selectedSeriesId,
           let series = viewModel.series.first(where: { $0.id == sid }) {
            seriesDetail(series)
        } else {
            VStack {
                Spacer()
                Text("Select a series").foregroundStyle(.secondary)
                Spacer()
            }
        }
    }

    @ViewBuilder
    private func seriesDetail(_ series: Series) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Text(series.name).font(.title2).bold()
                Button { editingSeries = series } label: { Image(systemName: "pencil") }
                    .buttonStyle(.borderless)
                Spacer()
            }
            if let author = series.author {
                Text(author).foregroundStyle(.secondary)
            }
            Text("\(series.sourceLanguage) → \(series.targetLanguage)")
                .font(.caption).foregroundStyle(.secondary)
            Divider()
            HStack {
                Text("Chapters").font(.headline)
                Spacer()
                Button { showNewChapter = true } label: { Label("New", systemImage: "plus") }
            }
            chapterGrid(series)
        }
        .padding(20)
    }

    @ViewBuilder
    private func chapterGrid(_ series: Series) -> some View {
        let chapters = viewModel.chaptersBySeriesId[series.id] ?? []
        ScrollView {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 140), spacing: 16)], spacing: 16) {
                ForEach(chapters) { ch in
                    chapterCard(ch, in: series)
                }
            }
            .padding(.top, 8)
        }
    }

    @ViewBuilder
    private func chapterCard(_ chapter: Chapter, in series: Series) -> some View {
        VStack(spacing: 6) {
            ZStack {
                RoundedRectangle(cornerRadius: 6).fill(Color.gray.opacity(0.15))
                if let cg = viewModel.cover(forChapter: chapter.id, in: series.id) {
                    Image(decorative: cg, scale: 1.0)
                        .resizable().aspectRatio(contentMode: .fit)
                } else {
                    Image(systemName: "book.closed").font(.title)
                        .foregroundStyle(.secondary)
                }
            }
            .frame(width: 130, height: 180)
            Text("Ch \(numberLabel(chapter.number))")
                .font(.caption).bold()
            if let title = chapter.title {
                Text(title).font(.caption2).lineLimit(1)
            }
            Text("\(chapter.pageCount) pages")
                .font(.caption2).foregroundStyle(.secondary)
        }
        .padding(6)
        .background(RoundedRectangle(cornerRadius: 8).stroke(Color.gray.opacity(0.2)))
        .onTapGesture(count: 2) {
            router.rememberOpenedChapter(ChapterHandle(seriesId: series.id, chapterId: chapter.id))
        }
        .contextMenu {
            Button("Open") {
                router.rememberOpenedChapter(ChapterHandle(seriesId: series.id, chapterId: chapter.id))
            }
            Button("Edit Metadata…") { editingChapter = chapter }
            Button("Delete Chapter…", role: .destructive) {
                pendingDelete = .chapter(chapter, pageCount: chapter.pageCount)
            }
        }
    }

    // MARK: - Delete plumbing

    private var deleteIsPresented: Binding<Bool> {
        Binding(
            get: { pendingDelete != nil },
            set: { if !$0 { pendingDelete = nil } }
        )
    }

    private func deleteTitle(_ item: PendingDelete?) -> String {
        switch item {
        case .series(let s): return "Delete series '\(s.name)'?"
        case .chapter(let c, _):
            let label = c.title.map { "Ch \(numberLabel(c.number)) — \($0)" } ?? "Ch \(numberLabel(c.number))"
            return "Delete chapter '\(label)'?"
        case .none: return ""
        }
    }

    private func deleteMessage(_ item: PendingDelete) -> String {
        switch item {
        case .series(let s):
            let chapters = viewModel.chaptersBySeriesId[s.id] ?? []
            let pages = chapters.reduce(0) { $0 + $1.pageCount }
            return "This will permanently remove \(chapters.count) chapter(s) and \(pages) page(s). This cannot be undone."
        case .chapter(_, let pageCount):
            return "This will permanently remove \(pageCount) page(s) and their translations. This cannot be undone."
        }
    }

    private func performDelete(_ item: PendingDelete) async {
        switch item {
        case .series(let s):
            await viewModel.deleteSeries(s.id)
        case .chapter(let c, _):
            await viewModel.deleteChapter(c.id, in: c.seriesId)
            if case .workspace(let h) = router.current, h.chapterId == c.id {
                router.closeWorkspace()
            }
        }
        pendingDelete = nil
    }

    private func numberLabel(_ n: Double) -> String {
        n.truncatingRemainder(dividingBy: 1) == 0
            ? String(Int(n))
            : String(format: "%.1f", n)
    }
}
