import SwiftUI

@Observable
final class LibraryViewModel {
    var series: [Series] = []
    var chaptersBySeriesId: [UUID: [Chapter]] = [:]
    var selectedSeriesId: UUID?
    var errorMessage: String?
    var isWorking = false

    let store: LibraryStore
    let client: NEKOClient

    init(store: LibraryStore, client: NEKOClient) {
        self.store = store
        self.client = client
    }

    // MARK: - Loading

    func load() {
        do {
            series = try store.listSeries()
            if selectedSeriesId == nil {
                selectedSeriesId = series.first?.id
            }
            if let sid = selectedSeriesId {
                loadChapters(for: sid)
            }
        } catch {
            errorMessage = "Couldn't load library: \(error.localizedDescription)"
        }
    }

    func loadChapters(for seriesId: UUID) {
        do {
            chaptersBySeriesId[seriesId] = try store.listChapters(in: seriesId)
        } catch {
            errorMessage = "Couldn't load chapters: \(error.localizedDescription)"
        }
    }

    // MARK: - Series

    @discardableResult
    func createSeries(
        name: String,
        author: String? = nil,
        notes: String? = nil,
        sourceLanguage: String = "ja",
        targetLanguage: String = "en"
    ) -> Series? {
        do {
            let created = try store.createSeries(
                name: name, author: author, notes: notes,
                sourceLanguage: sourceLanguage, targetLanguage: targetLanguage
            )
            series.insert(created, at: 0)
            selectedSeriesId = created.id
            chaptersBySeriesId[created.id] = []
            return created
        } catch {
            errorMessage = "Couldn't create series: \(error.localizedDescription)"
            return nil
        }
    }

    func updateSeries(_ updated: Series) {
        do {
            try store.updateSeries(updated)
            if let i = series.firstIndex(where: { $0.id == updated.id }) {
                series[i] = updated
            }
        } catch {
            errorMessage = "Couldn't update series: \(error.localizedDescription)"
        }
    }

    func deleteSeries(_ id: UUID) async {
        isWorking = true
        defer { isWorking = false }
        let chapters = chaptersBySeriesId[id] ?? (try? store.listChapters(in: id)) ?? []
        for ch in chapters {
            for pageId in ch.pageIds {
                do { try await client.deletePage(pageId) }
                catch { NSLog("[Library] DELETE /pages/\(pageId) failed: \(error.localizedDescription)") }
            }
        }
        do {
            try store.deleteSeries(id)
            series.removeAll { $0.id == id }
            chaptersBySeriesId.removeValue(forKey: id)
            if selectedSeriesId == id {
                selectedSeriesId = series.first?.id
            }
        } catch {
            errorMessage = "Couldn't delete series: \(error.localizedDescription)"
        }
    }

    // MARK: - Chapters

    @discardableResult
    func createChapter(in seriesId: UUID, number: Double, title: String?) -> Chapter? {
        do {
            let created = try store.createChapter(in: seriesId, number: number, title: title)
            chaptersBySeriesId[seriesId, default: []].append(created)
            chaptersBySeriesId[seriesId] = chaptersBySeriesId[seriesId]?.sorted { $0.number < $1.number }
            return created
        } catch {
            errorMessage = "Couldn't create chapter: \(error.localizedDescription)"
            return nil
        }
    }

    func updateChapter(_ updated: Chapter) {
        do {
            try store.updateChapter(updated)
            if var list = chaptersBySeriesId[updated.seriesId],
               let i = list.firstIndex(where: { $0.id == updated.id }) {
                list[i] = updated
                chaptersBySeriesId[updated.seriesId] = list.sorted { $0.number < $1.number }
            }
        } catch {
            errorMessage = "Couldn't update chapter: \(error.localizedDescription)"
        }
    }

    func deleteChapter(_ chapterId: UUID, in seriesId: UUID) async {
        isWorking = true
        defer { isWorking = false }
        let pageIds = (try? store.serverPageIds(chapterId: chapterId, in: seriesId)) ?? []
        for pageId in pageIds {
            do { try await client.deletePage(pageId) }
            catch { NSLog("[Library] DELETE /pages/\(pageId) failed: \(error.localizedDescription)") }
        }
        do {
            try store.deleteChapter(chapterId, in: seriesId)
            chaptersBySeriesId[seriesId]?.removeAll { $0.id == chapterId }
        } catch {
            errorMessage = "Couldn't delete chapter: \(error.localizedDescription)"
        }
    }

    // MARK: - Open

    func openChapter(_ id: UUID, in seriesId: UUID) -> ChapterHandle {
        ChapterHandle(seriesId: seriesId, chapterId: id)
    }

    func cover(forChapter id: UUID, in seriesId: UUID) -> CGImage? {
        store.coverImage(forChapter: id, in: seriesId)
    }
    func cover(forSeries id: UUID) -> CGImage? {
        store.coverImage(forSeries: id)
    }
}
