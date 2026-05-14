import SwiftUI
import CoreGraphics
import ImageIO

enum PageStatus: Equatable {
    case pending
    case uploading
    case inProgress
    case translated
}

struct MangaPage: Identifiable {
    let id = UUID()
    let serverPageId: String
    let image: CGImage
    var status: PageStatus = .pending
    var completedStages: Set<String> = []

    var regions: [ServerTextRegion] = []
    var manualRegions: [ServerTextRegion] = []
    var recognizedTexts: [ServerRecognizedText] = []
    var translatedTexts: [ServerTranslatedText] = []
    var cleanedImage: CGImage?
    var finalImage: CGImage?
    var maskImage: CGImage?
}

enum CanvasMode: String, CaseIterable {
    case view = "View"
    case draw = "Draw"
}

enum PipelineStep: Int, CaseIterable {
    case detect, ocr, translate, inpaint, render

    var label: String {
        switch self {
        case .detect: return "Detect"
        case .ocr: return "OCR"
        case .translate: return "Translate"
        case .inpaint: return "Inpaint"
        case .render: return "Render"
        }
    }

    var serverStage: String {
        switch self {
        case .detect: return "detect"
        case .ocr: return "ocr"
        case .translate: return "translate"
        case .inpaint: return "inpaint"
        case .render: return "render"
        }
    }

    init?(serverStage: String) {
        switch serverStage {
        case "detect": self = .detect
        case "ocr": self = .ocr
        case "translate": self = .translate
        case "inpaint": self = .inpaint
        case "render": self = .render
        default: return nil
        }
    }
}

@Observable
final class WorkspaceViewModel {
    var pages: [MangaPage] = []
    var selectedPageIndex: Int?
    var selectedRegionIndex: Int?
    var currentStep: PipelineStep = .detect
    var isProcessing = false
    var errorMessage: String?

    var filterBlockTypes: Set<ServerBlockType> = [.text]
    var filterMinConfidence: Float = 0.0
    var filterMinSize: Double = 0.02

    var bubbleConfidence: Double = 0.5

    var loadingStages: Set<String> = []
    var stageProgress: [String: Float] = [:]
    var isServerConnected: Bool { eventStream?.isConnected ?? false }

    var showOriginal: Bool = false
    var showMaskOverlay: Bool = false
    var canvasMode: CanvasMode = .view
    var isSpaceHeld = false
    var drawingRect: CGRect?

    let client: NEKOClient
    private var eventStream: EventStream?
    let store: WorkspaceStore?
    let libraryStore: LibraryStore?

    /// The chapter this workspace edits. Mutated by import/reorder/delete; persisted to LibraryStore.
    var chapter: Chapter?

    private var eventTask: Task<Void, Never>?

    var effectiveMode: CanvasMode {
        isSpaceHeld ? (canvasMode == .view ? .draw : .view) : canvasMode
    }

    var selectedPage: MangaPage? {
        guard let index = selectedPageIndex, pages.indices.contains(index) else { return nil }
        return pages[index]
    }

    var filteredRegions: [ServerTextRegion] {
        guard let page = selectedPage else { return [] }
        let all = page.regions + page.manualRegions
        return all.filter { region in
            filterBlockTypes.contains(region.blockType) &&
            Double(region.confidence) >= Double(filterMinConfidence) &&
            meetsMinSize(region)
        }
    }

    var filteredRegionCount: Int { filteredRegions.count }

    var selectedRegion: ServerTextRegion? {
        let regions = filteredRegions
        guard let regionIndex = selectedRegionIndex, regions.indices.contains(regionIndex) else { return nil }
        return regions[regionIndex]
    }

    init(
        client: NEKOClient,
        store: WorkspaceStore? = nil,
        libraryStore: LibraryStore? = nil,
        chapter: Chapter? = nil
    ) {
        self.client = client
        self.store = store ?? (try? WorkspaceStore())
        self.libraryStore = libraryStore
        self.chapter = chapter
    }

    // MARK: - Lifecycle

    func loadFromDisk() {
        guard let store else { return }
        do {
            let restored = try store.load()
            pages = restored
            if !pages.isEmpty, selectedPageIndex == nil {
                selectedPageIndex = 0
            }
        } catch {
            NSLog("[WorkspaceViewModel] load failed: \(error)")
        }
    }

    func start(eventStream: EventStream) {
        self.eventStream = eventStream
        loadFromDisk()
        listenForEvents()
    }

    func stop() {
        eventTask?.cancel()
        eventTask = nil
        eventStream = nil
    }

    private func persistPage(at index: Int) {
        guard let store, pages.indices.contains(index) else { return }
        try? store.upsertPage(pages[index], order: index)
    }

    // MARK: - Import

    func importImages(from urls: [URL]) {
        for url in urls {
            guard let provider = CGDataProvider(url: url as CFURL),
                  let image = CGImage(
                      pngDataProviderSource: provider,
                      decode: nil, shouldInterpolate: true,
                      intent: .defaultIntent
                  ) ?? CGImage(
                      jpegDataProviderSource: provider,
                      decode: nil, shouldInterpolate: true,
                      intent: .defaultIntent
                  ) else { continue }

            Task {
                await uploadAndAdd(image: image)
            }
        }
    }

    private func uploadAndAdd(image: CGImage) async {
        let pngData = encodePNG(image)
        guard !pngData.isEmpty else { return }

        do {
            let response = try await client.uploadPage(imageData: pngData)
            let page = MangaPage(serverPageId: response.pageId, image: image)
            await MainActor.run {
                pages.append(page)
                if selectedPageIndex == nil {
                    selectedPageIndex = 0
                }
                persistPage(at: pages.count - 1)
                appendPageIdToChapter(page.serverPageId)
            }
        } catch {
            await MainActor.run {
                errorMessage = "Upload failed: \(error.localizedDescription)"
            }
        }
    }

    // MARK: - Pipeline

    func runStep(_ step: PipelineStep) async {
        guard let pageIndex = selectedPageIndex,
              pages.indices.contains(pageIndex) else { return }

        isProcessing = true
        errorMessage = nil
        pages[pageIndex].status = .inProgress
        persistPage(at: pageIndex)
        let pageId = pages[pageIndex].serverPageId

        do {
            if (step == .ocr || step == .inpaint) && !pages[pageIndex].manualRegions.isEmpty {
                try await client.updateRegions(pageId, regions: pages[pageIndex].manualRegions)
            }

            switch step {
            case .detect:
                let response = try await client.runDetection(pageId)
                if response.isLoading {
                    loadingStages.insert(step.serverStage)
                    isProcessing = false
                    return
                }
                pages[pageIndex].regions = response.result ?? []
                pages[pageIndex].maskImage = try? await client.fetchMaskImage(pageId)
                pages[pageIndex].completedStages.insert("detect")
                persistPage(at: pageIndex)

            case .ocr:
                let response = try await client.runOCR(pageId)
                if response.isLoading {
                    loadingStages.insert(step.serverStage)
                    isProcessing = false
                    return
                }
                pages[pageIndex].recognizedTexts = response.result ?? []
                pages[pageIndex].completedStages.insert("ocr")
                persistPage(at: pageIndex)

            case .translate:
                let response = try await client.runTranslation(pageId)
                if response.isLoading {
                    loadingStages.insert(step.serverStage)
                    isProcessing = false
                    return
                }
                pages[pageIndex].translatedTexts = response.result ?? []
                pages[pageIndex].completedStages.insert("translate")
                persistPage(at: pageIndex)

            case .inpaint:
                let response = try await client.runInpaint(pageId)
                if response.isLoading {
                    loadingStages.insert(step.serverStage)
                    isProcessing = false
                    return
                }
                let image = try await client.fetchArtifactImage(pageId, stage: "inpaint")
                pages[pageIndex].cleanedImage = image
                pages[pageIndex].completedStages.insert("inpaint")
                persistPage(at: pageIndex)

            case .render:
                let response = try await client.runRender(pageId)
                if response.isLoading {
                    loadingStages.insert(step.serverStage)
                    isProcessing = false
                    return
                }
                let image = try await client.fetchArtifactImage(pageId, stage: "render")
                pages[pageIndex].finalImage = image
                pages[pageIndex].completedStages.insert("render")
                pages[pageIndex].status = .translated
                persistPage(at: pageIndex)
            }

            if step.rawValue < PipelineStep.allCases.count - 1 {
                currentStep = PipelineStep(rawValue: step.rawValue + 1)!
            }
        } catch {
            errorMessage = error.localizedDescription
            pages[pageIndex].status = .pending
            persistPage(at: pageIndex)
        }

        isProcessing = false
    }

    func runAll() async {
        for step in PipelineStep.allCases {
            await runStep(step)
            if errorMessage != nil { break }
        }
    }

    // MARK: - Manual Regions

    func addManualRegion(boundingBox: CGRect) {
        guard let pageIndex = selectedPageIndex,
              pages.indices.contains(pageIndex) else { return }

        let region = ServerTextRegion(
            boundingBox: [Double(boundingBox.minX), Double(boundingBox.minY), Double(boundingBox.maxX), Double(boundingBox.maxY)],
            contourPoints: [],
            regionType: .sfx,
            blockType: .text,
            confidence: 1.0
        )
        pages[pageIndex].manualRegions.append(region)
        persistPage(at: pageIndex)
    }

    func deleteSelectedRegion() {
        guard let pageIndex = selectedPageIndex,
              pages.indices.contains(pageIndex),
              let regionIndex = selectedRegionIndex else { return }

        let regions = filteredRegions
        guard regions.indices.contains(regionIndex) else { return }
        let target = regions[regionIndex]

        if pages[pageIndex].regions.contains(target) {
            pages[pageIndex].regions.removeAll { $0 == target }
        } else {
            pages[pageIndex].manualRegions.removeAll { $0 == target }
        }

        selectedRegionIndex = nil
        persistPage(at: pageIndex)
    }

    // MARK: - EventStream

    private func listenForEvents() {
        guard let eventStream else { return }
        let events = eventStream.subscribe()
        eventTask = Task { [weak self] in
            guard let self else { return }
            for await event in events {
                if Task.isCancelled { break }
                await MainActor.run {
                    self.handleEvent(event)
                }
            }
        }
    }

    // MARK: - Reconcile

    func reconcileWithServer() async {
        // Snapshot to avoid mutating while iterating.
        let snapshot = pages
        for page in snapshot {
            await reconcilePage(page)
        }
    }

    private func reconcilePage(_ page: MangaPage) async {
        do {
            let detail = try await client.getPage(page.serverPageId)
            await applyServerDelta(page: page, serverStages: Set(detail.completedStages))
        } catch let NEKOClientError.httpError(statusCode, _) where statusCode == 404 {
            await reuploadOrphan(page)
        } catch {
            NSLog("[Reconcile] page \(page.serverPageId): \(error.localizedDescription)")
        }
    }

    private func applyServerDelta(page: MangaPage, serverStages: Set<String>) async {
        let local = page.completedStages
        let missing = serverStages.subtracting(local)
        guard !missing.isEmpty else { return }

        // Fetch and cache missing image artifacts; refetch JSON ones to keep cache fresh.
        for stage in ["detect", "ocr", "translate"] where missing.contains(stage) {
            if let data = try? await client.fetchArtifact(page.serverPageId, stage: stage) {
                try? store?.cacheArtifact(serverPageId: page.serverPageId, stage: stage, data: data)
            }
        }

        var cleaned: CGImage? = nil
        if missing.contains("inpaint") {
            cleaned = try? await client.fetchArtifactImage(page.serverPageId, stage: "inpaint")
        }
        var final: CGImage? = nil
        if missing.contains("render") {
            final = try? await client.fetchArtifactImage(page.serverPageId, stage: "render")
        }
        var mask: CGImage? = nil
        if missing.contains("detect") {
            mask = try? await client.fetchMaskImage(page.serverPageId)
        }

        await MainActor.run {
            guard let idx = pages.firstIndex(where: { $0.serverPageId == page.serverPageId }) else { return }
            pages[idx].completedStages.formUnion(serverStages)
            if let cleaned { pages[idx].cleanedImage = cleaned }
            if let final { pages[idx].finalImage = final }
            if let mask { pages[idx].maskImage = mask }
            if serverStages.contains("render") {
                pages[idx].status = .translated
            }
            persistPage(at: idx)
        }
    }

    private func reuploadOrphan(_ page: MangaPage) async {
        let pngData = encodePNG(page.image)
        guard !pngData.isEmpty else { return }
        do {
            let resp = try await client.uploadPage(imageData: pngData)
            await MainActor.run {
                guard let idx = pages.firstIndex(where: { $0.serverPageId == page.serverPageId }) else { return }
                let oldId = page.serverPageId
                // Replace id, drop all derived state — server has a blank page now.
                pages[idx] = MangaPage(serverPageId: resp.pageId, image: page.image, status: .pending)
                try? store?.removePage(oldId)
                persistPage(at: idx)
            }
        } catch {
            NSLog("[Reconcile] re-upload failed: \(error.localizedDescription)")
        }
    }

    /// Refresh local status to reflect server-side progress reconciled in.
    /// Does NOT auto-issue run-all — the user clicks the pipeline buttons
    /// when they want to continue work. The only state transition done here
    /// is flipping `.inProgress` to `.translated` when the server confirms
    /// all five stages are already complete (so the UI doesn't show a stale
    /// "in progress" badge on a page the server already finished).
    func resumeInFlight() async {
        let snapshot = pages
        let complete: Set<String> = ["detect", "ocr", "translate", "inpaint", "render"]
        for page in snapshot {
            guard page.status == .inProgress else { continue }
            guard complete.isSubset(of: page.completedStages) else { continue }
            await MainActor.run {
                if let idx = pages.firstIndex(where: { $0.serverPageId == page.serverPageId }) {
                    pages[idx].status = .translated
                    persistPage(at: idx)
                }
            }
        }
    }

    private func handleEvent(_ event: ServerEvent) {
        switch event {
        case .connected:
            Task { [weak self] in
                await self?.reconcileWithServer()
                await self?.resumeInFlight()
            }

        case .modelLoading(let stage, _):
            loadingStages.insert(stage)

        case .modelLoaded(let stage, _):
            loadingStages.remove(stage)
            if let step = PipelineStep(serverStage: stage) {
                Task { await runStep(step) }
            }

        case .modelLoadError(let stage, let provider, let error):
            loadingStages.remove(stage)
            isProcessing = false
            errorMessage = "Failed to load \(provider) for \(stage): \(error)"

        case .stageProgress(let stage, let progress, _):
            stageProgress[stage] = progress

        case .stageCompleted(_, let stage):
            stageProgress.removeValue(forKey: stage)

        case .downloadQueued, .downloadStarted, .downloadProgress,
             .downloadComplete, .downloadCancelled, .downloadError:
            break

        case .keepalive:
            break
        }
    }

    // MARK: - Helpers

    private func meetsMinSize(_ region: ServerTextRegion) -> Bool {
        guard let page = selectedPage else { return true }
        let imageHeight = Double(page.image.height)
        let minDimension = imageHeight * filterMinSize
        let rect = region.cgRect
        return Double(rect.height) >= minDimension || Double(rect.width) >= minDimension
    }

    private func encodePNG(_ image: CGImage) -> Data {
        let mutableData = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(mutableData, "public.png" as CFString, 1, nil) else {
            return Data()
        }
        CGImageDestinationAddImage(dest, image, nil)
        CGImageDestinationFinalize(dest)
        return mutableData as Data
    }

    // MARK: - Chapter persistence

    private func appendPageIdToChapter(_ serverPageId: String) {
        guard var ch = chapter, let libraryStore else { return }
        if !ch.pageIds.contains(serverPageId) {
            ch.pageIds.append(serverPageId)
        }
        do {
            try libraryStore.updateChapter(ch)
            self.chapter = ch
        } catch {
            NSLog("[Workspace] updateChapter failed: \(error.localizedDescription)")
        }
    }

    private func removePageIdFromChapter(_ serverPageId: String) {
        guard var ch = chapter, let libraryStore else { return }
        ch.pageIds.removeAll { $0 == serverPageId }
        do {
            try libraryStore.updateChapter(ch)
            self.chapter = ch
        } catch {
            NSLog("[Workspace] updateChapter failed: \(error.localizedDescription)")
        }
    }

    private func setChapterPageIds(_ ids: [String]) {
        guard var ch = chapter, let libraryStore else { return }
        ch.pageIds = ids
        do {
            try libraryStore.updateChapter(ch)
            self.chapter = ch
        } catch {
            NSLog("[Workspace] updateChapter failed: \(error.localizedDescription)")
        }
    }

    // MARK: - Page lifecycle

    /// Delete a page: server first (must succeed), then local cache, then chapter manifest.
    /// On server failure, set `errorMessage` and abort — the user's only copy is local.
    func deletePage(at index: Int) async {
        guard pages.indices.contains(index) else { return }
        let target = pages[index]
        do {
            try await client.deletePage(target.serverPageId)
        } catch {
            await MainActor.run {
                self.errorMessage = "Couldn't delete on server. Page kept locally."
            }
            return
        }
        await MainActor.run {
            try? self.store?.removePage(target.serverPageId)
            self.pages.remove(at: index)
            self.removePageIdFromChapter(target.serverPageId)
            if let sel = self.selectedPageIndex {
                if self.pages.isEmpty {
                    self.selectedPageIndex = nil
                } else if sel >= self.pages.count {
                    self.selectedPageIndex = self.pages.count - 1
                }
            }
            self.selectedRegionIndex = nil
        }
    }

    /// Reorder pages in-memory and persist the new order to both stores.
    func reorderPages(from source: IndexSet, to destination: Int) {
        pages.move(fromOffsets: source, toOffset: destination)
        let ids = pages.map { $0.serverPageId }
        setChapterPageIds(ids)
        try? store?.applyPageOrder(ids)
    }
}
