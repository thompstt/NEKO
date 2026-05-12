import Foundation
import CoreGraphics
import ImageIO

struct ProjectManifest: Codable {
    var name: String
    var pageCount: Int
    var pages: [PageManifest]
}

struct PageManifest: Codable {
    var filename: String
    var status: String
    var regionsFile: String?
    var translationsFile: String?
}

final class ProjectManager {
    private let manifestFilename = "project.json"

    func saveProject(_ pages: [MangaPage], name: String, to directory: URL) throws {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)

        let imagesDir = directory.appendingPathComponent("images")
        try FileManager.default.createDirectory(at: imagesDir, withIntermediateDirectories: true)

        var pageManifests: [PageManifest] = []

        for (index, page) in pages.enumerated() {
            let filename = String(format: "page_%03d.png", index + 1)
            let imageURL = imagesDir.appendingPathComponent(filename)
            try savePNG(page.image, to: imageURL)

            if let finalImage = page.finalImage {
                let translatedFilename = String(format: "page_%03d_translated.png", index + 1)
                let translatedURL = imagesDir.appendingPathComponent(translatedFilename)
                try savePNG(finalImage, to: translatedURL)
            }

            let statusString: String
            switch page.status {
            case .pending: statusString = "pending"
            case .uploading: statusString = "uploading"
            case .inProgress: statusString = "in_progress"
            case .translated: statusString = "translated"
            }

            pageManifests.append(PageManifest(filename: filename, status: statusString))
        }

        let manifest = ProjectManifest(name: name, pageCount: pages.count, pages: pageManifests)
        try saveManifest(manifest, to: directory)
    }

    func saveManifest(_ manifest: ProjectManifest, to directory: URL) throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let data = try encoder.encode(manifest)
        try data.write(to: directory.appendingPathComponent(manifestFilename))
    }

    func loadManifest(from directory: URL) throws -> ProjectManifest {
        let data = try Data(contentsOf: directory.appendingPathComponent(manifestFilename))
        return try JSONDecoder().decode(ProjectManifest.self, from: data)
    }

    private func savePNG(_ image: CGImage, to url: URL) throws {
        guard let dest = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil) else {
            throw ProjectError.cannotCreateImage
        }
        CGImageDestinationAddImage(dest, image, nil)
        guard CGImageDestinationFinalize(dest) else {
            throw ProjectError.cannotWriteImage
        }
    }
}

enum ProjectError: Error {
    case cannotCreateImage
    case cannotWriteImage
}
