import Foundation

enum ServerEvent: Sendable {
    case connected
    case modelLoading(stage: String, provider: String)
    case modelLoaded(stage: String, provider: String)
    case modelLoadError(stage: String, provider: String, error: String)
    case stageProgress(stage: String, progress: Float, message: String)
    case stageCompleted(pageId: String, stage: String)
    case downloadQueued(modelId: String, position: Int)
    case downloadStarted(modelId: String)
    case downloadProgress(modelId: String, progress: Float, downloaded: Int, total: Int, speedBps: Double)
    case downloadComplete(modelId: String)
    case downloadCancelled(modelId: String)
    case downloadError(modelId: String, error: String)
    case keepalive
}

/// Single SSE connection fanned out to N consumers. Each ``subscribe()`` call
/// returns an independent ``AsyncStream`` that receives every event. The
/// underlying HTTP connection is opened on first subscribe and torn down when
/// the last subscriber's stream terminates.
@MainActor
@Observable
final class EventStream {
    var isConnected = false

    private let connection: ServerConnection
    private var streamTask: Task<Void, Never>?
    private var subscribers: [UUID: AsyncStream<ServerEvent>.Continuation] = [:]

    init(connection: ServerConnection) {
        self.connection = connection
    }

    /// Returns a stream that yields every server event (including a synthetic
    /// ``.connected`` on each successful (re)connect). Cancel the iterating
    /// task or let the stream go out of scope to unsubscribe.
    func subscribe() -> AsyncStream<ServerEvent> {
        let id = UUID()
        let (stream, continuation) = AsyncStream.makeStream(of: ServerEvent.self)
        subscribers[id] = continuation
        continuation.onTermination = { [weak self] _ in
            Task { @MainActor [weak self] in
                self?.subscribers.removeValue(forKey: id)
                if self?.subscribers.isEmpty == true {
                    self?.stop()
                }
            }
        }
        start()
        return stream
    }

    private func start() {
        guard streamTask == nil else { return }
        streamTask = Task { [weak self] in
            guard let self else { return }
            var backoff: UInt64 = 1_000_000_000
            while !Task.isCancelled {
                do {
                    try await self.openStream()
                    backoff = 1_000_000_000
                } catch {
                    if Task.isCancelled { break }
                    await MainActor.run { self.isConnected = false }
                    try? await Task.sleep(nanoseconds: backoff)
                    backoff = min(backoff * 2, 30_000_000_000)
                }
            }
        }
    }

    private func stop() {
        streamTask?.cancel()
        streamTask = nil
        isConnected = false
    }

    private func broadcast(_ event: ServerEvent) {
        for continuation in subscribers.values {
            continuation.yield(event)
        }
    }

    private func openStream() async throws {
        let request = connection.makeRequest(path: "/events")
        let (bytes, response) = try await connection.session.bytes(for: request)

        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
            throw URLError(.badServerResponse)
        }

        await MainActor.run {
            self.isConnected = true
            self.broadcast(.connected)
        }

        for try await line in bytes.lines {
            if Task.isCancelled { break }

            if line.hasPrefix("data:") {
                let jsonString = String(line.dropFirst(5)).trimmingCharacters(in: .whitespaces)
                if let event = parseEvent(jsonString) {
                    await MainActor.run { self.broadcast(event) }
                }
            } else if line.hasPrefix(":") {
                await MainActor.run { self.broadcast(.keepalive) }
            }
        }
    }

    private nonisolated func parseEvent(_ json: String) -> ServerEvent? {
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

        case "download_queued":
            guard let modelId = dict["model_id"] as? String,
                  let position = dict["position"] as? Int else { return nil }
            return .downloadQueued(modelId: modelId, position: position)

        case "download_started":
            guard let modelId = dict["model_id"] as? String else { return nil }
            return .downloadStarted(modelId: modelId)

        case "download_progress":
            guard let modelId = dict["model_id"] as? String,
                  let progress = dict["progress"] as? Double else { return nil }
            let downloaded = dict["downloaded"] as? Int ?? 0
            let total = dict["total"] as? Int ?? 0
            let speed = dict["speed_bps"] as? Double ?? 0
            return .downloadProgress(modelId: modelId, progress: Float(progress),
                                      downloaded: downloaded, total: total, speedBps: speed)

        case "download_complete":
            guard let modelId = dict["model_id"] as? String else { return nil }
            return .downloadComplete(modelId: modelId)

        case "download_cancelled":
            guard let modelId = dict["model_id"] as? String else { return nil }
            return .downloadCancelled(modelId: modelId)

        case "download_error":
            guard let modelId = dict["model_id"] as? String,
                  let error = dict["error"] as? String else { return nil }
            return .downloadError(modelId: modelId, error: error)

        default:
            return nil
        }
    }
}
