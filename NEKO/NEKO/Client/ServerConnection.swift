import Foundation

final class ServerConnection: Sendable {
    let baseURL: URL
    let authToken: String?
    let session: URLSession

    init(
        baseURL: URL = URL(string: "http://localhost:8080")!,
        authToken: String? = nil,
        session: URLSession = ServerConnection.makeDefaultSession()
    ) {
        self.baseURL = baseURL
        self.authToken = authToken
        self.session = session
    }

    // URLSession.shared defaults to 60s request / 7d resource. OCR on slow
    // CPU hosts (Intel Mac, no GPU) takes ~45s per region; a 20-region page
    // is ~15 min, far past 60s. Use a generous request timeout so the client
    // doesn't bail before the server finishes. Production GPU hosts complete
    // in well under a minute, so the larger ceiling is harmless there.
    static func makeDefaultSession() -> URLSession {
        let config = URLSessionConfiguration.default
        config.timeoutIntervalForRequest = 1800  // 30 min
        config.timeoutIntervalForResource = 3600 // 60 min
        return URLSession(configuration: config)
    }

    func makeRequest(path: String, method: String = "GET") -> URLRequest {
        let url = baseURL.appendingPathComponent(path)
        var request = URLRequest(url: url)
        request.httpMethod = method
        if let token = authToken {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        return request
    }

    func makeJSONRequest(path: String, method: String = "POST", body: Encodable? = nil) throws -> URLRequest {
        var request = makeRequest(path: path, method: method)
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let body {
            request.httpBody = try JSONEncoder().encode(body)
        }
        return request
    }
}
