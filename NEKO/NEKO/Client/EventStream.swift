import Foundation

enum ServerEvent: Sendable {
    case modelLoading(stage: String, provider: String)
    case modelLoaded(stage: String, provider: String)
    case modelLoadError(stage: String, provider: String, error: String)
    case stageProgress(stage: String, progress: Float, message: String)
    case stageCompleted(pageId: String, stage: String)
    case modelDownloadProgress(modelId: String, progress: Float)
    case modelDownloadComplete(modelId: String)
    case modelDownloadCancelled(modelId: String)
    case modelDownloadError(modelId: String, error: String)
    case keepalive
}

@Observable
final class EventStream {
    var isConnected = false
    var onConnect: (() -> Void)?

    private let connection: ServerConnection
    private var streamTask: Task<Void, Never>?
    private var continuation: AsyncStream<ServerEvent>.Continuation?

    init(connection: ServerConnection) {
        self.connection = connection
    }

    func connect() -> AsyncStream<ServerEvent> {
        disconnect()

        let (stream, continuation) = AsyncStream.makeStream(of: ServerEvent.self)
        self.continuation = continuation

        streamTask = Task { [weak self] in
            guard let self else { return }
            var backoff: UInt64 = 1_000_000_000

            while !Task.isCancelled {
                do {
                    try await self.openStream(continuation: continuation)
                    backoff = 1_000_000_000
                } catch {
                    if Task.isCancelled { break }
                    await MainActor.run { self.isConnected = false }
                    try? await Task.sleep(nanoseconds: backoff)
                    backoff = min(backoff * 2, 30_000_000_000)
                }
            }

            continuation.finish()
        }

        return stream
    }

    func disconnect() {
        streamTask?.cancel()
        streamTask = nil
        continuation?.finish()
        continuation = nil
        isConnected = false
    }

    private func openStream(continuation: AsyncStream<ServerEvent>.Continuation) async throws {
        let request = connection.makeRequest(path: "/events")
        let (bytes, response) = try await connection.session.bytes(for: request)

        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
            throw URLError(.badServerResponse)
        }

        await MainActor.run {
            self.isConnected = true
            self.onConnect?()
        }

        for try await line in bytes.lines {
            if Task.isCancelled { break }

            if line.hasPrefix("data:") {
                let jsonString = String(line.dropFirst(5)).trimmingCharacters(in: .whitespaces)
                if let event = parseEvent(jsonString) {
                    continuation.yield(event)
                }
            } else if line.hasPrefix(":") {
                continuation.yield(.keepalive)
            }
        }
    }

    private func parseEvent(_ json: String) -> ServerEvent? {
        guard let data = json.data(using: .utf8),
              let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return nil
        }

        guard let type = dict["type"] as? String else { return nil }

        switch type {
        case "model_loading":
            guard let stage = dict["stage"] as? String,
                  let provider = dict["provider"] as? String else { return nil }
            return .modelLoading(stage: stage, provider: provider)

        case "model_loaded":
            guard let stage = dict["stage"] as? String,
                  let provider = dict["provider"] as? String else { return nil }
            return .modelLoaded(stage: stage, provider: provider)

        case "model_load_error":
            guard let stage = dict["stage"] as? String,
                  let provider = dict["provider"] as? String,
                  let error = dict["error"] as? String else { return nil }
            return .modelLoadError(stage: stage, provider: provider, error: error)

        case "stage_progress":
            guard let stage = dict["stage"] as? String,
                  let progress = dict["progress"] as? Double,
                  let message = dict["message"] as? String else { return nil }
            return .stageProgress(stage: stage, progress: Float(progress), message: message)

        case "stage_completed":
            guard let pageId = dict["page_id"] as? String,
                  let stage = dict["stage"] as? String else { return nil }
            return .stageCompleted(pageId: pageId, stage: stage)

        case "model_download_progress":
            guard let modelId = dict["model_id"] as? String,
                  let progress = dict["progress"] as? Double else { return nil }
            return .modelDownloadProgress(modelId: modelId, progress: Float(progress))

        case "model_download_complete":
            guard let modelId = dict["model_id"] as? String else { return nil }
            return .modelDownloadComplete(modelId: modelId)

        case "model_download_cancelled":
            guard let modelId = dict["model_id"] as? String else { return nil }
            return .modelDownloadCancelled(modelId: modelId)

        case "model_download_error":
            guard let modelId = dict["model_id"] as? String,
                  let error = dict["error"] as? String else { return nil }
            return .modelDownloadError(modelId: modelId, error: error)

        default:
            return nil
        }
    }
}
