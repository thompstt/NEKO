import SwiftUI

struct PageSummaryBadge: View {
    let regionCount: Int
    let ocrCount: Int
    let translatedCount: Int

    var body: some View {
        HStack(spacing: 12) {
            statItem(value: regionCount, label: "regions", color: .blue)
            statItem(value: ocrCount, label: "OCR", color: .green)
            statItem(value: translatedCount, label: "translated", color: .purple)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
        .background(.ultraThinMaterial)
        .clipShape(RoundedRectangle(cornerRadius: 8))
    }

    private func statItem(value: Int, label: String, color: Color) -> some View {
        HStack(spacing: 4) {
            Text("\(value)")
                .font(.caption.bold().monospaced())
                .foregroundStyle(color)
            Text(label)
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }
}
