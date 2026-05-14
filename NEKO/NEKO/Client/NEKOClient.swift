import Foundation
import CoreGraphics
import ImageIO

enum NEKOClientError: Error, LocalizedError {
    case httpError(statusCode: Int, detail: String)
    case decodingError(String)
    case imageDecodingFailed

    var errorDescription: String? {
        switch self {
        case .httpError(let code, let detail): return "Server error \(code): \(detail)"
        case .decodingError(let msg): return "Decoding error: \(msg)"
        case .imageDecodingFailed: return "Failed to decode image from server"
        }
    }
}

final class NEKOClient: Sendable {
    private let connection: ServerConnection
    private let decoder: JSONDecoder

    init(connection: ServerConnection) {
        self.connection = connection
        self.decoder = JSONDecoder()
    }

    // MARK: - Health

    func health() async throws -> Bool {
        let request = connection.makeRequest(path: "/health")
        let (data, response) = try await connection.session.data(for: request)
        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
            return false
        }
        let body = try decoder.decode(HealthResponse.self, from: data)
        return body.status == "ok"
    }

    // MARK: - Pages

    func uploadPage(imageData: Data, filename: String = "page.png") async throws -> PageUploadResponse {
        let boundary = UUID().uuidString
        var request = connection.makeRequest(path: "/pages", method: "POST")
        request.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")

        var body = Data()
        body.append("--\(boundary)\r\n".data(using: .utf8)!)
        body.append("Content-Disposition: form-data; name=\"file\"; filename=\"\(filename)\"\r\n".data(using: .utf8)!)
        body.append("Content-Type: image/png\r\n\r\n".data(using: .utf8)!)
        body.append(imageData)
        body.append("\r\n--\(boundary)--\r\n".data(using: .utf8)!)
        request.httpBody = body

        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data, expected: 201)
        return try decoder.decode(PageUploadResponse.self, from: data)
    }

    func listPages() async throws -> [PageDetailResponse] {
        let request = connection.makeRequest(path: "/pages")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        return try decoder.decode([PageDetailResponse].self, from: data)
    }

    func getPage(_ pageId: String) async throws -> PageDetailResponse {
        let request = connection.makeRequest(path: "/pages/\(pageId)")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        return try decoder.decode(PageDetailResponse.self, from: data)
    }

    func deletePage(_ pageId: String) async throws {
        let request = connection.makeRequest(path: "/pages/\(pageId)", method: "DELETE")
        let (_, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: Data(), expected: 204)
    }

    func savePage(_ pageId: String) async throws -> String {
        let request = connection.makeRequest(path: "/pages/\(pageId)/save", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        let body = try decoder.decode(PageSaveResponse.self, from: data)
        return body.path
    }

    func updateRegions(_ pageId: String, regions: [ServerTextRegion]) async throws {
        let payload = ["regions": regions]
        let request = try connection.makeJSONRequest(
            path: "/pages/\(pageId)/regions",
            method: "PUT",
            body: payload
        )
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
    }

    // MARK: - Pipeline Stages

    func runDetection(_ pageId: String) async throws -> StageResponse<[ServerTextRegion]> {
        let request = connection.makeRequest(path: "/pages/\(pageId)/detect", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        return try parseStageResponse(response, data: data) { (body: DetectionResponseBody) in
            body.regions
        }
    }

    func runOCR(_ pageId: String) async throws -> StageResponse<[ServerRecognizedText]> {
        let request = connection.makeRequest(path: "/pages/\(pageId)/ocr", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        return try parseStageResponse(response, data: data) { (body: OCRResponseBody) in
            body.texts
        }
    }

    func runTranslation(_ pageId: String) async throws -> StageResponse<[ServerTranslatedText]> {
        let request = connection.makeRequest(path: "/pages/\(pageId)/translate", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        return try parseStageResponse(response, data: data) { (body: TranslationResponseBody) in
            body.translations
        }
    }

    func runInpaint(_ pageId: String) async throws -> StageResponse<String> {
        let request = connection.makeRequest(path: "/pages/\(pageId)/inpaint", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        return try parseStageResponse(response, data: data) { (body: ArtifactResponseBody) in
            body.artifactUrl
        }
    }

    func runRender(_ pageId: String) async throws -> StageResponse<String> {
        let request = connection.makeRequest(path: "/pages/\(pageId)/render", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        return try parseStageResponse(response, data: data) { (body: ArtifactResponseBody) in
            body.artifactUrl
        }
    }

    func runAll(_ pageId: String) async throws -> [String] {
        let request = connection.makeRequest(path: "/pages/\(pageId)/run-all", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        let body = try decoder.decode(RunAllResponseBody.self, from: data)
        return body.completedStages
    }

    func fetchArtifact(_ pageId: String, stage: String) async throws -> Data {
        let request = connection.makeRequest(path: "/pages/\(pageId)/artifacts/\(stage)")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        return data
    }

    /// Returns the detection mask as a CGImage, or nil if the server has no mask (404).
    func fetchMaskImage(_ pageId: String) async throws -> CGImage? {
        let request = connection.makeRequest(path: "/pages/\(pageId)/mask")
        let (data, response) = try await connection.session.data(for: request)
        if let http = response as? HTTPURLResponse, http.statusCode == 404 {
            return nil
        }
        try checkHTTPResponse(response, data: data)
        guard let provider = CGDataProvider(data: data as CFData),
              let image = CGImage(
                  pngDataProviderSource: provider,
                  decode: nil,
                  shouldInterpolate: true,
                  intent: .defaultIntent
              ) else {
            throw NEKOClientError.imageDecodingFailed
        }
        return image
    }

    // MARK: - Config

    func getProviders() async throws -> [ServerProviderInfo] {
        let request = connection.makeRequest(path: "/config/providers")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        return try decoder.decode([ServerProviderInfo].self, from: data)
    }

    func getConfig() async throws -> ServerConfigResponse {
        let request = connection.makeRequest(path: "/config")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        return try decoder.decode(ServerConfigResponse.self, from: data)
    }

    func updateConfig(activeProviders: [String: String]) async throws {
        let payload = ["active_providers": activeProviders]
        let request = try connection.makeJSONRequest(path: "/config", method: "PUT", body: payload)
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
    }

    // MARK: - Models

    func getModels() async throws -> [ServerModelInfo] {
        let request = connection.makeRequest(path: "/config/models")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        return try decoder.decode([ServerModelInfo].self, from: data)
    }

    func addModel(repoId: String, filename: String, stage: String) async throws -> ServerModelInfo {
        let payload = AddModelRequest(repoId: repoId, filename: filename, stage: stage)
        let request = try connection.makeJSONRequest(path: "/config/models", method: "POST", body: payload)
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data, expected: 201)
        return try decoder.decode(ServerModelInfo.self, from: data)
    }

    func deleteModel(_ modelId: String) async throws {
        let request = connection.makeRequest(path: "/config/models/\(modelId)", method: "DELETE")
        let (_, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: Data(), expected: 204)
    }

    func downloadModel(_ modelId: String) async throws {
        let request = connection.makeRequest(path: "/config/models/\(modelId)/download", method: "POST")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data, expected: 202)
    }

    func cancelDownload(_ modelId: String) async throws {
        let request = connection.makeRequest(
            path: "/config/models/\(modelId)/download/cancel",
            method: "POST"
        )
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
    }

    /// Delete the cached files on disk for this model. The registry entry
    /// is preserved (built-in models remain available for re-download).
    func deleteModelCache(_ modelId: String) async throws {
        let request = connection.makeRequest(
            path: "/config/models/\(modelId)/cache",
            method: "DELETE"
        )
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
    }

    // MARK: - Translation API keys

    /// Presence-only status (server never returns the secret values).
    func getSecretsStatus() async throws -> SecretsStatus {
        let request = connection.makeRequest(path: "/config/secrets")
        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        return try decoder.decode(SecretsStatus.self, from: data)
    }

    /// Update one or more translation API keys. Pass ``nil`` to leave a
    /// field unchanged; pass an empty string to clear it server-side.
    ///
    /// Encodes manually via ``JSONSerialization`` because the server
    /// distinguishes three states per field (absent / null / string) and
    /// Swift's ``JSONEncoder`` cannot emit ``null`` for optional values —
    /// it omits them, which would collapse "clear" into "unchanged".
    func updateSecrets(deepl: String? = nil, google: String? = nil) async throws -> SecretsStatus {
        var body: [String: Any] = [:]
        if let deepl { body["deepl_api_key"] = deepl.isEmpty ? NSNull() : deepl }
        if let google { body["google_api_key"] = google.isEmpty ? NSNull() : google }

        var request = connection.makeRequest(path: "/config/secrets", method: "PUT")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: body)

        let (data, response) = try await connection.session.data(for: request)
        try checkHTTPResponse(response, data: data)
        return try decoder.decode(SecretsStatus.self, from: data)
    }

    // MARK: - Image artifact helper

    func fetchArtifactImage(_ pageId: String, stage: String) async throws -> CGImage {
        let data = try await fetchArtifact(pageId, stage: stage)
        guard let provider = CGDataProvider(data: data as CFData),
              let image = CGImage(
                  pngDataProviderSource: provider,
                  decode: nil,
                  shouldInterpolate: true,
                  intent: .defaultIntent
              ) else {
            throw NEKOClientError.imageDecodingFailed
        }
        return image
    }

    // MARK: - Helpers

    private func checkHTTPResponse(_ response: URLResponse, data: Data, expected: Int = 200) throws {
        guard let http = response as? HTTPURLResponse else { return }
        guard http.statusCode == expected else {
            let detail: String
            if let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let d = json["detail"] as? String {
                detail = d
            } else {
                detail = String(data: data, encoding: .utf8) ?? "Unknown error"
            }
            throw NEKOClientError.httpError(statusCode: http.statusCode, detail: detail)
        }
    }

    private func parseStageResponse<Body: Decodable, Result>(
        _ response: URLResponse,
        data: Data,
        transform: (Body) -> Result
    ) throws -> StageResponse<Result> {
        guard let http = response as? HTTPURLResponse else {
            throw NEKOClientError.httpError(statusCode: 0, detail: "Not an HTTP response")
        }

        if http.statusCode == 202 {
            let loading = try decoder.decode(LoadingResponseBody.self, from: data)
            return StageResponse(isLoading: true, modelName: loading.model, result: nil)
        }

        try checkHTTPResponse(response, data: data)
        let body = try decoder.decode(Body.self, from: data)
        return StageResponse(isLoading: false, modelName: nil, result: transform(body))
    }
}
