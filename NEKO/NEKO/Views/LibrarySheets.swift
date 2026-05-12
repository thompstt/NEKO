import SwiftUI

// MARK: - NewSeriesSheet

struct NewSeriesSheet: View {
    let viewModel: LibraryViewModel
    var onCreated: (Series) -> Void
    var onCancel: () -> Void

    @State private var name = ""
    @State private var author = ""
    @State private var sourceLanguage = "ja"
    @State private var targetLanguage = "en"

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("New Series").font(.headline)
            Form {
                TextField("Name", text: $name)
                TextField("Author (optional)", text: $author)
                HStack {
                    TextField("Source", text: $sourceLanguage).frame(maxWidth: 80)
                    Text("→")
                    TextField("Target", text: $targetLanguage).frame(maxWidth: 80)
                }
            }
            HStack {
                Spacer()
                Button("Cancel", action: onCancel).keyboardShortcut(.cancelAction)
                Button("Create") {
                    let cleanName = name.trimmingCharacters(in: .whitespaces)
                    guard !cleanName.isEmpty,
                          let created = viewModel.createSeries(
                              name: cleanName,
                              author: author.isEmpty ? nil : author,
                              notes: nil,
                              sourceLanguage: sourceLanguage,
                              targetLanguage: targetLanguage
                          )
                    else { return }
                    onCreated(created)
                }
                .keyboardShortcut(.defaultAction)
                .disabled(name.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .padding(20)
        .frame(width: 380)
    }
}

// MARK: - NewChapterSheet

struct NewChapterSheet: View {
    let viewModel: LibraryViewModel
    var onCreated: (ChapterHandle) -> Void
    var onCancel: () -> Void

    @State private var selectedSeriesId: UUID?
    @State private var number: Double = 1
    @State private var title = ""
    @State private var showNewSeries = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("New Chapter").font(.headline)
            Form {
                Picker("Series", selection: $selectedSeriesId) {
                    ForEach(viewModel.series) { s in
                        Text(s.name).tag(Optional(s.id))
                    }
                    Divider()
                    Text("New Series…").tag(Optional<UUID>.none)
                }
                .onChange(of: selectedSeriesId) { _, new in
                    if new == nil { showNewSeries = true }
                }

                HStack {
                    Text("Chapter #")
                    TextField("", value: $number, format: .number)
                        .frame(maxWidth: 80)
                }
                TextField("Title (optional)", text: $title)
            }
            HStack {
                Spacer()
                Button("Cancel", action: onCancel).keyboardShortcut(.cancelAction)
                Button("Create") {
                    guard let sid = selectedSeriesId,
                          let chapter = viewModel.createChapter(
                            in: sid, number: number,
                            title: title.isEmpty ? nil : title
                          )
                    else { return }
                    onCreated(ChapterHandle(seriesId: sid, chapterId: chapter.id))
                }
                .keyboardShortcut(.defaultAction)
                .disabled(selectedSeriesId == nil)
            }
        }
        .padding(20)
        .frame(width: 380)
        .onAppear {
            viewModel.load()
            if viewModel.series.isEmpty {
                showNewSeries = true
            } else if selectedSeriesId == nil {
                selectedSeriesId = viewModel.series.first?.id
                number = nextChapterNumber()
            }
        }
        .sheet(isPresented: $showNewSeries) {
            NewSeriesSheet(viewModel: viewModel) { created in
                showNewSeries = false
                selectedSeriesId = created.id
                number = 1
            } onCancel: {
                showNewSeries = false
                if viewModel.series.isEmpty {
                    // No series exist and user backed out — there's nothing to attach the
                    // chapter to, so close the chapter sheet entirely.
                    onCancel()
                } else {
                    selectedSeriesId = viewModel.series.first?.id
                }
            }
        }
    }

    private func nextChapterNumber() -> Double {
        guard let sid = selectedSeriesId,
              let chapters = viewModel.chaptersBySeriesId[sid],
              let last = chapters.map({ $0.number }).max()
        else { return 1 }
        return last + 1
    }
}

// MARK: - EditSeriesSheet

struct EditSeriesSheet: View {
    let viewModel: LibraryViewModel
    @State var draft: Series
    var onDone: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Edit Series").font(.headline)
            Form {
                TextField("Name", text: $draft.name)
                TextField("Author", text: Binding(
                    get: { draft.author ?? "" },
                    set: { draft.author = $0.isEmpty ? nil : $0 }
                ))
                TextField("Notes", text: Binding(
                    get: { draft.notes ?? "" },
                    set: { draft.notes = $0.isEmpty ? nil : $0 }
                ), axis: .vertical)
                HStack {
                    TextField("Source", text: $draft.sourceLanguage).frame(maxWidth: 80)
                    Text("→")
                    TextField("Target", text: $draft.targetLanguage).frame(maxWidth: 80)
                }
            }
            HStack {
                Spacer()
                Button("Cancel", action: onDone).keyboardShortcut(.cancelAction)
                Button("Save") {
                    viewModel.updateSeries(draft)
                    onDone()
                }
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding(20)
        .frame(width: 420)
    }
}

// MARK: - EditChapterSheet

struct EditChapterSheet: View {
    let viewModel: LibraryViewModel
    @State var draft: Chapter
    var onDone: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Edit Chapter").font(.headline)
            Form {
                HStack {
                    Text("Chapter #")
                    TextField("", value: $draft.number, format: .number).frame(maxWidth: 80)
                }
                TextField("Title", text: Binding(
                    get: { draft.title ?? "" },
                    set: { draft.title = $0.isEmpty ? nil : $0 }
                ))
            }
            HStack {
                Spacer()
                Button("Cancel", action: onDone).keyboardShortcut(.cancelAction)
                Button("Save") {
                    viewModel.updateChapter(draft)
                    onDone()
                }
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding(20)
        .frame(width: 380)
    }
}
