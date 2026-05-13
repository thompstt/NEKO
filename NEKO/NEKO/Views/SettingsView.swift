import SwiftUI

struct SettingsView: View {
    @State private var serverURL: String = ""
    @State private var authToken: String = ""
    @State private var saved = false
    @State private var models: [ServerModelInfo] = []
    @State private var showAddModel = false
    @State private var downloadError: String?
    @State private var eventTask: Task<Void, Never>?

    private let keychain = KeychainService()

    private var connection: ServerConnection {
        let url = URL(string: serverURL) ?? URL(string: "http://localhost:8080")!
        let token = authToken.isEmpty ? nil : authToken
        return ServerConnection(baseURL: url, authToken: token)
    }

    var body: some View {
        TabView {
            serverTab
                .tabItem { Label("Server", systemImage: "network") }
            modelsTab
                .tabItem { Label("Models", systemImage: "cpu") }
        }
        .frame(width: 500, height: 400)
        .onAppear {
            loadSettings()
            fetchModels()
            startEventStream()
        }
        .onDisappear {
            eventTask?.cancel()
            eventTask = nil
        }
    }

    // MARK: - Server Tab

    private var serverTab: some View {
        Form {
            TextField("Server URL", text: $serverURL)
                .textFieldStyle(.roundedBorder)
            Text("Default: http://localhost:8080")
                .font(.caption)
                .foregroundStyle(.secondary)

            SecureField("Auth Token (optional)", text: $authToken)

            HStack {
                Spacer()
                if saved {
                    Text("Saved!")
                        .foregroundStyle(.green)
                        .font(.caption)
                }
                Button("Save") { saveSettings() }
                    .buttonStyle(.borderedProminent)
            }
        }
        .padding()
    }

    // MARK: - Models Tab

    private var modelsTab: some View {
        VStack(alignment: .leading, spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    let stages = Set(models.map(\.stage)).sorted()
                    ForEach(stages, id: \.self) { stage in
                        stageSection(stage)
                    }

                    if models.isEmpty {
                        Text("No models registered. Connect to a server to see available models.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .padding()
                    }
                }
                .padding()
            }

            Divider()

            HStack {
                Button {
                    showAddModel = true
                } label: {
                    Label("Add Model", systemImage: "plus")
                }
                .buttonStyle(.bordered)

                Spacer()

                Button {
                    fetchModels()
                } label: {
                    Label("Refresh", systemImage: "arrow.clockwise")
                }
                .buttonStyle(.bordered)
            }
            .padding()
        }
        .sheet(isPresented: $showAddModel) {
            AddModelSheet(connection: connection) {
                fetchModels()
            }
        }
        .alert("Download Error", isPresented: .init(
            get: { downloadError != nil },
            set: { if !$0 { downloadError = nil } }
        )) {
            Button("OK") { downloadError = nil }
        } message: {
            Text(downloadError ?? "")
        }
    }

    private func stageSection(_ stage: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(stage.capitalized)
                .font(.caption.bold())
                .foregroundStyle(.secondary)

            ForEach(models.filter { $0.stage == stage }) { model in
                modelRow(model)
            }
        }
    }

    private func modelRow(_ model: ServerModelInfo) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(model.id)
                    .font(.subheadline.bold())
                Text(model.repoId)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }

            Spacer()

            statusBadge(model)
            actionButton(model)
        }
        .padding(8)
        .background(Color(nsColor: .controlBackgroundColor))
        .clipShape(RoundedRectangle(cornerRadius: 6))
    }

    private func statusBadge(_ model: ServerModelInfo) -> some View {
        Group {
            switch model.status {
            case "ready":
                Text("Ready")
                    .font(.caption2.bold())
                    .foregroundStyle(.green)
            case "downloading":
                HStack(spacing: 4) {
                    ProgressView(value: model.downloadProgress ?? 0)
                        .progressViewStyle(.linear)
                        .frame(width: 80)
                    if let progress = model.downloadProgress {
                        Text(String(format: "%.0f%%", progress * 100))
                            .font(.caption2.monospaced())
                    }
                }
                .foregroundStyle(.blue)
            case "queued":
                let pos = model.queuePosition.map { " (#\($0))" } ?? ""
                Text("Queued\(pos)")
                    .font(.caption2.bold())
                    .foregroundStyle(.orange)
            default:
                Text("Not Downloaded")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
        }
    }

    @ViewBuilder
    private func actionButton(_ model: ServerModelInfo) -> some View {
        switch model.status {
        case "ready":
            Button(role: .destructive) {
                triggerDeleteCache(model.id)
            } label: {
                Image(systemName: "trash")
            }
            .buttonStyle(.borderless)
            .controlSize(.small)
            .help("Delete cached files (frees disk space, keeps the entry)")
        case "downloading", "queued":
            Button(role: .destructive) {
                triggerCancel(model.id)
            } label: {
                Image(systemName: "xmark.circle.fill")
                    .foregroundStyle(.red)
            }
            .buttonStyle(.borderless)
            .controlSize(.small)
            .help("Cancel download (partial bytes are kept for resume)")
        default:
            Button("Download") {
                triggerDownload(model.id)
            }
            .buttonStyle(.bordered)
            .controlSize(.small)
        }
    }

    // MARK: - Network

    private func fetchModels(_ caller: String = #function) {
        print("[SettingsView] fetchModels called from \(caller)")
        let client = NEKOClient(connection: connection)
        Task {
            do {
                let fetched = try await client.getModels()
                await MainActor.run { models = fetched }
            } catch {
                print("[SettingsView] fetchModels failed: \(error)")
            }
        }
    }

    private func triggerDownload(_ modelId: String) {
        let client = NEKOClient(connection: connection)
        Task {
            do {
                try await client.downloadModel(modelId)
                // Progress arrives via the SSE event stream started in
                // startEventStream(); no polling needed here.
            } catch {
                await MainActor.run { downloadError = error.localizedDescription }
            }
        }
    }

    private func triggerCancel(_ modelId: String) {
        let client = NEKOClient(connection: connection)
        Task {
            do {
                try await client.cancelDownload(modelId)
                // The cancel takes effect within a chunk; a quick refresh
                // catches the status flip back to not_downloaded.
                try? await Task.sleep(nanoseconds: 500_000_000)
                fetchModels()
            } catch {
                await MainActor.run { downloadError = error.localizedDescription }
            }
        }
    }

    private func triggerDeleteCache(_ modelId: String) {
        let client = NEKOClient(connection: connection)
        Task {
            do {
                try await client.deleteModelCache(modelId)
                fetchModels()
            } catch {
                await MainActor.run { downloadError = error.localizedDescription }
            }
        }
    }

    /// Subscribe to the server's SSE stream. Apply progress events in-place
    /// to the matching row, and refetch the full list whenever a download
    /// terminates (so status flips between not_downloaded/ready settle on
    /// the source of truth).
    private func startEventStream() {
        eventTask?.cancel()
        let stream = EventStream(connection: connection)
        eventTask = Task {
            for await event in stream.connect() {
                if Task.isCancelled { break }
                switch event {
                case .downloadQueued(let modelId, let position):
                    await MainActor.run { applyQueued(modelId: modelId, position: position) }
                case .downloadStarted(let modelId):
                    await MainActor.run { applyStarted(modelId: modelId) }
                case .downloadProgress(let modelId, let progress, _, _, _):
                    await MainActor.run { applyProgress(modelId: modelId, progress: Double(progress)) }
                case .downloadComplete, .downloadCancelled, .downloadError:
                    fetchModels()
                default:
                    break
                }
            }
            stream.disconnect()
        }
    }

    private func applyProgress(modelId: String, progress: Double) {
        guard let idx = models.firstIndex(where: { $0.id == modelId }) else { return }
        let existing = models[idx]
        models[idx] = existing.with(status: "downloading", downloadProgress: progress, queuePosition: nil)
    }

    private func applyQueued(modelId: String, position: Int) {
        guard let idx = models.firstIndex(where: { $0.id == modelId }) else { return }
        let existing = models[idx]
        models[idx] = existing.with(status: "queued", downloadProgress: nil, queuePosition: position)
    }

    private func applyStarted(modelId: String) {
        guard let idx = models.firstIndex(where: { $0.id == modelId }) else { return }
        let existing = models[idx]
        models[idx] = existing.with(status: "downloading", downloadProgress: 0, queuePosition: nil)
    }

    // MARK: - Settings Persistence

    private func loadSettings() {
        serverURL = keychain.load(key: .serverURL) ?? "http://localhost:8080"
        authToken = keychain.load(key: .serverAuthToken) ?? ""
    }

    private func saveSettings() {
        try? keychain.save(key: .serverURL, value: serverURL)
        try? keychain.save(key: .serverAuthToken, value: authToken)
        saved = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { saved = false }
    }
}

// MARK: - Add Model Sheet

struct AddModelSheet: View {
    let connection: ServerConnection
    let onAdded: () -> Void
    @Environment(\.dismiss) private var dismiss

    @State private var repoId = ""
    @State private var filename = ""
    @State private var stage = "detect"
    @State private var error: String?
    @State private var isAdding = false

    private let stages = ["detect", "ocr", "translate", "inpaint", "render"]

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Add HuggingFace Model")
                .font(.headline)

            TextField("Repo ID (e.g. user/model-name)", text: $repoId)
                .textFieldStyle(.roundedBorder)

            TextField("Filename (e.g. model.onnx)", text: $filename)
                .textFieldStyle(.roundedBorder)

            Picker("Stage", selection: $stage) {
                ForEach(stages, id: \.self) { s in
                    Text(s.capitalized).tag(s)
                }
            }
            .pickerStyle(.segmented)

            if let error {
                Text(error)
                    .font(.caption)
                    .foregroundStyle(.red)
            }

            HStack {
                Spacer()
                Button("Cancel") { dismiss() }
                    .buttonStyle(.bordered)
                Button("Add") { addModel() }
                    .buttonStyle(.borderedProminent)
                    .disabled(repoId.isEmpty || filename.isEmpty || isAdding)
            }
        }
        .padding()
        .frame(width: 400)
    }

    private func addModel() {
        isAdding = true
        error = nil
        let client = NEKOClient(connection: connection)
        Task {
            do {
                _ = try await client.addModel(repoId: repoId, filename: filename, stage: stage)
                await MainActor.run {
                    onAdded()
                    dismiss()
                }
            } catch {
                await MainActor.run {
                    self.error = error.localizedDescription
                    isAdding = false
                }
            }
        }
    }
}
