import { useState, useCallback } from "react";
import JSZip from "jszip";
import { jsPDF } from "jspdf";
import { api } from "../../api/client";
import { useToastStore } from "../../stores/toastStore";

export interface ExportPage {
  serverPageId: string;
  sortOrder: number;
  completedStages: string[];
}

interface Props {
  open: boolean;
  onClose: () => void;
  pages: ExportPage[];
  seriesName: string;
  chapterNumber: number;
}

type Format = "cbz" | "pdf";

function triggerDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = reject;
    img.src = src;
  });
}

export default function ExportDialog({ open, onClose, pages, seriesName, chapterNumber }: Props) {
  const toast = useToastStore((s) => s.show);

  const [format, setFormat] = useState<Format>("cbz");
  const [selected, setSelected] = useState<Set<string>>(() => {
    const s = new Set<string>();
    for (const p of pages) {
      if (p.completedStages.includes("render")) s.add(p.serverPageId);
    }
    return s;
  });
  const [exporting, setExporting] = useState(false);
  const [progress, setProgress] = useState<{ current: number; total: number } | null>(null);

  if (!open) return null;

  const renderedPages = pages.filter((p) => p.completedStages.includes("render"));
  const allSelected = renderedPages.length > 0 && renderedPages.every((p) => selected.has(p.serverPageId));

  const togglePage = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleAll = () => {
    if (allSelected) {
      setSelected(new Set());
    } else {
      setSelected(new Set(renderedPages.map((p) => p.serverPageId)));
    }
  };

  const handleExport = useCallback(async () => {
    const sortedSelected = pages
      .filter((p) => selected.has(p.serverPageId))
      .sort((a, b) => a.sortOrder - b.sortOrder);

    if (sortedSelected.length === 0) return;

    setExporting(true);
    setProgress({ current: 0, total: sortedSelected.length });

    const blobs: Blob[] = [];
    for (let i = 0; i < sortedSelected.length; i++) {
      setProgress({ current: i + 1, total: sortedSelected.length });
      try {
        const blob = await api.getArtifactBlob(sortedSelected[i].serverPageId, "render");
        blobs.push(blob);
      } catch {
        blobs.push(new Blob());
        toast(`Failed to fetch page ${i + 1}, skipping`, "error");
      }
    }

    try {
      const filename = `${seriesName}-Ch${chapterNumber}.${format}`;

      if (format === "cbz") {
        const zip = new JSZip();
        for (let i = 0; i < blobs.length; i++) {
          if (blobs[i].size > 0) zip.file(`${String(i + 1).padStart(3, "0")}.png`, blobs[i]);
        }
        const cbzBlob = await zip.generateAsync({ type: "blob" });
        triggerDownload(cbzBlob, filename);
      } else {
        const pdf = new jsPDF({ unit: "px", orientation: "portrait" });
        let first = true;
        for (const blob of blobs) {
          if (blob.size === 0) continue;
          const url = URL.createObjectURL(blob);
          const img = await loadImage(url);
          URL.revokeObjectURL(url);
          if (!first) pdf.addPage([img.width, img.height]);
          else {
            pdf.internal.pageSize.width = img.width;
            pdf.internal.pageSize.height = img.height;
          }
          first = false;
          pdf.addImage(img, "PNG", 0, 0, img.width, img.height);
        }
        const pdfBlob = pdf.output("blob");
        triggerDownload(pdfBlob, filename);
      }

      toast("Export complete", "success");
      onClose();
    } catch (err) {
      toast((err as Error).message, "error");
    } finally {
      setExporting(false);
      setProgress(null);
    }
  }, [pages, selected, format, seriesName, chapterNumber, toast, onClose]);

  return (
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-black/60"
      onClick={onClose}
    >
      <div
        className="w-[28rem] rounded-lg bg-neutral-800 p-6 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 className="mb-4 text-sm font-semibold">Export Chapter</h2>

        {/* Format selector */}
        <div className="mb-4 flex gap-4">
          <label className="flex items-center gap-1 text-sm">
            <input
              type="radio"
              name="export-format"
              value="cbz"
              checked={format === "cbz"}
              onChange={() => setFormat("cbz")}
            />
            CBZ
          </label>
          <label className="flex items-center gap-1 text-sm">
            <input
              type="radio"
              name="export-format"
              value="pdf"
              checked={format === "pdf"}
              onChange={() => setFormat("pdf")}
            />
            PDF
          </label>
        </div>

        {/* Select all / Deselect all */}
        <div className="mb-1 flex items-center justify-between">
          <span className="text-xs text-neutral-400">
            {selected.size} of {pages.length} pages selected
          </span>
          <button
            onClick={toggleAll}
            className="text-xs text-blue-400 hover:text-blue-300"
          >
            {allSelected ? "Deselect all" : "Select all"}
          </button>
        </div>

        {/* Page list */}
        <div className="mb-4 max-h-48 overflow-y-auto rounded bg-neutral-900 p-2">
          {pages.map((page, idx) => {
            const hasRender = page.completedStages.includes("render");
            return (
              <label
                key={page.serverPageId}
                className={`flex items-center gap-2 rounded px-2 py-1 text-sm ${!hasRender ? "opacity-40" : "hover:bg-neutral-700 cursor-pointer"}`}
              >
                <input
                  type="checkbox"
                  checked={selected.has(page.serverPageId)}
                  disabled={!hasRender}
                  onChange={() => togglePage(page.serverPageId)}
                />
                Page {idx + 1}
              </label>
            );
          })}
          {pages.length === 0 && (
            <p className="px-2 py-1 text-xs text-neutral-500">No pages in chapter</p>
          )}
        </div>

        {/* Progress bar */}
        {exporting && progress && (
          <div className="mb-4">
            <p className="mb-1 text-xs text-neutral-400">
              Fetching page {progress.current} of {progress.total}...
            </p>
            <div className="h-1.5 overflow-hidden rounded bg-neutral-700">
              <div
                className="h-full bg-blue-500 transition-all"
                style={{ width: `${((progress.current / progress.total) * 100).toFixed(0)}%` }}
              />
            </div>
          </div>
        )}

        {/* Actions */}
        <div className="flex justify-end gap-2">
          <button
            onClick={onClose}
            disabled={exporting}
            className="rounded px-3 py-1.5 text-sm text-neutral-400 hover:text-white disabled:cursor-not-allowed disabled:opacity-40"
          >
            Cancel
          </button>
          <button
            onClick={handleExport}
            disabled={selected.size === 0 || exporting}
            className="rounded bg-blue-600 px-3 py-1.5 text-xs font-medium hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Export
          </button>
        </div>
      </div>
    </div>
  );
}
