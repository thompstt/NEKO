import Foundation
import CoreGraphics
import ImageIO

final class ExportService {

    func exportPNG(image: CGImage, to url: URL) throws {
        guard let dest = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil) else {
            throw ExportError.cannotCreateDestination
        }
        CGImageDestinationAddImage(dest, image, nil)
        guard CGImageDestinationFinalize(dest) else {
            throw ExportError.cannotFinalize
        }
    }

    func exportAllPNGs(images: [CGImage], to directory: URL) throws {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        for (index, image) in images.enumerated() {
            let filename = String(format: "page_%03d.png", index + 1)
            try exportPNG(image: image, to: directory.appendingPathComponent(filename))
        }
    }

    func exportCBZ(images: [CGImage], to url: URL) throws {
        let tempDir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: tempDir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tempDir) }

        for (index, image) in images.enumerated() {
            let filename = String(format: "page_%03d.png", index + 1)
            try exportPNG(image: image, to: tempDir.appendingPathComponent(filename))
        }

        let coordinator = NSFileCoordinator()
        var error: NSError?
        coordinator.coordinate(readingItemAt: tempDir, options: [.forUploading], error: &error) { zipURL in
            try? FileManager.default.moveItem(at: zipURL, to: url)
        }
        if let error { throw error }
    }

    func exportPDF(images: [CGImage], to url: URL) throws {
        guard let context = CGContext(url as CFURL, mediaBox: nil, nil) else {
            throw ExportError.cannotCreateDestination
        }

        for image in images {
            var mediaBox = CGRect(x: 0, y: 0, width: image.width, height: image.height)
            context.beginPage(mediaBox: &mediaBox)
            context.draw(image, in: mediaBox)
            context.endPage()
        }

        context.closePDF()
    }
}

enum ExportError: Error {
    case cannotCreateDestination
    case cannotFinalize
}
