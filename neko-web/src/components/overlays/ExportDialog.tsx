/**
 * ExportDialog — "manifest for delivery" modal. Confirms format, naming
 * pattern, destination, and contents before kicking off the chapter export.
 *
 * Backed by `api.exportChapter(chapterId, opts)`. The component is dumb
 * (controlled inputs); persisting export defaults lives in Settings →
 * Export tab (TODO).
 */

import { useEffect, useMemo, useState } from "react";
import HankoStamp from "../shared/HankoStamp";
import SectionLabel from "../shared/SectionLabel";
import InkButton from "../shared/InkButton";
import { cn } from "../../util/cn";
import { useChapterExport, type ExportFormat } from "../../hooks/useChapterExport";

interface PageSummary {
  pageId: string;
  number: number;
  done: boolean;
  flagged?: boolean;
}

interface Props {
  open: boolean;
  chapterId: string;
  seriesName: string;
  chapterNumber: number;
  chapterTitle?: string;
  pages: PageSummary[];
  defaultDestination: string;
  onClose: () => void;
  onExport?: (opts: { format: ExportFormat; destination: string }) => void;
}

export default function ExportDialog({ open, chapterId, seriesName, chapterNumber, chapterTitle, pages, defaultDestination, onClose, onExport }: Props) {
  const [format, setFormat] = useState<ExportFormat>("cbz");
  const [selected, setSelected] = useState<Set<string>>(() => new Set(pages.map((p) => p.pageId)));
  const { start, cancel, progress } = useChapterExport();
  const busy = progress !== null && progress.phase !== "complete";

  // Reset the selection to "all" whenever the dialog opens or the page list changes.
  useEffect(() => {
    if (open) setSelected(new Set(pages.map((p) => p.pageId)));
  }, [open, pages]);

  const allSelected = selected.size === pages.length && pages.length > 0;
  const selectedPages = useMemo(() => pages.filter((p) => selected.has(p.pageId)), [pages, selected]);

  function togglePage(pageId: string) {
    if (busy) return;
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(pageId)) next.delete(pageId); else next.add(pageId);
      return next;
    });
  }

  function toggleAll() {
    if (busy) return;
    setSelected(allSelected ? new Set() : new Set(pages.map((p) => p.pageId)));
  }

  async function handleExport() {
    if (selected.size === 0) return;
    onExport?.({ format, destination: defaultDestination });
    const blob = await start(chapterId, format, { pageIds: [...selected] });
    if (!blob) return;
    const url = URL.createObjectURL(blob);
    const ext = format === "cbz" ? "cbz" : format === "pdf" ? "pdf" : "zip";
    const a = document.createElement("a");
    a.href = url;
    a.download = `chapter.${ext}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    onClose();
  }

  if (!open) return null;

  const totalRegions = selectedPages.length * 13; // illustrative — replace with real count
  const flagged = selectedPages.filter((p) => p.flagged);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center" style={{ background: "rgba(28,22,18,0.32)" }} onClick={onClose}>
      <div
        onClick={(e) => e.stopPropagation()}
        className="w-[660px] max-h-[92vh] bg-page rounded-[2px] shadow-modal flex flex-col overflow-hidden"
        style={{ transform: "rotate(-0.3deg)" }}
      >
        <header className="px-7 pt-5 pb-3.5 border-b-2 border-ink flex justify-between items-start">
          <div>
            <SectionLabel>manifest · for delivery</SectionLabel>
            <h2 className="font-serif text-[26px] font-semibold m-0 mt-1.5">
              Export Chapter {chapterNumber} —{" "}
              <span className="italic">{chapterTitle ?? "—"}</span>
            </h2>
            <div className="font-serif italic text-[13px] text-ink-2 mt-1">
              {seriesName} · {pages.length} pages · {new Date().toISOString().slice(0, 10)}
            </div>
          </div>
          <HankoStamp glyph="承認" size={64} outlined tilt={-6} />
        </header>

        <div className="px-7 py-5 flex-1 overflow-y-auto">
          <ManifestRow label="format">
            <div className="flex gap-2">
              <FormatChip onClick={() => setFormat("png")}  active={format === "png"}  disabled={busy}>PNG · per page</FormatChip>
              <FormatChip onClick={() => setFormat("jpeg")} active={format === "jpeg"} disabled={busy}>JPEG · per page</FormatChip>
              <FormatChip onClick={() => setFormat("pdf")}  active={format === "pdf"}  disabled={busy}>PDF · single file</FormatChip>
              <FormatChip onClick={() => setFormat("cbz")}  active={format === "cbz"}  disabled={busy}>CBZ · archive</FormatChip>
            </div>
          </ManifestRow>

          <ManifestRow label="naming">
            <span className="font-mono text-[13px] text-ink bg-cream px-2.5 py-1 rounded-[2px]">
              {seriesName.toLowerCase().replace(/\s+/g, "-")}_ch{String(chapterNumber).padStart(2, "0")}_p{`{nnn}`}.{format}
            </span>
          </ManifestRow>

          <ManifestRow label="destination">
            <span className="font-mono text-[12px] text-ink-2">{defaultDestination}</span>
            <button className="bg-transparent border-0 text-ink-3 font-serif italic text-[12px] cursor-pointer ml-2.5 hover:text-ink">
              change ›
            </button>
          </ManifestRow>

          <ManifestRow label="contents">
            <div className="font-serif text-[13px] text-ink-2 leading-[1.7]">
              {selected.size} of {pages.length} pages selected · ≈ {totalRegions} regions
              {flagged.length > 0 && (
                <>
                  <br />
                  <span className="italic text-ink-3">
                    {flagged.length} page{flagged.length === 1 ? "" : "s"} flagged for review ({flagged.map((p) => `p. ${p.number}`).join(", ")})
                  </span>
                </>
              )}
            </div>
          </ManifestRow>

          {progress && (
            <div className="mt-4">
              <div className="font-serif italic text-[12px] text-ink-3 mb-1">
                {progress.phase} · {progress.done} / {progress.total}
              </div>
              <div className="h-1 bg-rule-soft rounded-full">
                <div
                  className="h-full bg-ink-2 rounded-full transition-[width]"
                  style={{ width: `${(progress.done / Math.max(1, progress.total)) * 100}%` }}
                />
              </div>
              <button onClick={cancel} className="mt-2 text-[12px] italic text-hanko-dk hover:text-hanko">
                cancel
              </button>
            </div>
          )}

          <div className="mt-5 pt-4.5" style={{ borderTop: "1px dashed rgba(138,122,102,0.33)" }}>
            <div className="flex items-baseline justify-between mb-2.5">
              <SectionLabel>pages included</SectionLabel>
              <button
                type="button"
                onClick={toggleAll}
                disabled={busy || pages.length === 0}
                className="bg-transparent border-0 text-ink-3 font-serif italic text-[12px] cursor-pointer hover:text-ink disabled:cursor-not-allowed disabled:opacity-50"
              >
                {allSelected ? "deselect all" : "select all"}
              </button>
            </div>
            <div className="flex gap-1 overflow-hidden">
              {pages.map((p) => {
                const isSelected = selected.has(p.pageId);
                return (
                  <button
                    key={p.pageId}
                    type="button"
                    onClick={() => togglePage(p.pageId)}
                    disabled={busy}
                    aria-pressed={isSelected}
                    className={cn(
                      "flex-1 aspect-[2/3] rounded-[1px] flex items-end justify-center pb-0.5 font-serif italic text-[8px] cursor-pointer transition-colors disabled:cursor-not-allowed",
                      isSelected
                        ? "bg-paper-dk text-ink-2"
                        : "bg-transparent text-ink-3/60",
                      p.flagged
                        ? "border-[1.5px] border-stickynote"
                        : isSelected
                          ? "border border-ink-3/40"
                          : "border border-dashed border-ink-3/30",
                    )}
                  >
                    {p.number}
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        <div className="px-7 py-4 bg-cream border-t border-ink-3/20 flex justify-between items-center">
          <span className="font-serif italic text-[12px] text-ink-3">
            Estimated size: 24.3 MB · ready in ~{selectedPages.length * 0.4}s
          </span>
          <div className="flex gap-2">
            <InkButton variant="ghost" onClick={onClose} disabled={busy}>cancel</InkButton>
            <InkButton variant="hanko" onClick={handleExport} disabled={busy || selected.size === 0}>
              {busy ? "Exporting…" : "Export & seal"}
            </InkButton>
          </div>
        </div>
      </div>
    </div>
  );
}

function ManifestRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid items-center gap-4.5 py-2.5 border-b border-dotted border-ink-3/30 last:border-b-0" style={{ gridTemplateColumns: "110px 1fr" }}>
      <span className="label-section">{label}</span>
      <div className="flex items-center flex-wrap">{children}</div>
    </div>
  );
}

function FormatChip({ active, children, onClick, disabled }: { active?: boolean; children: React.ReactNode; onClick: () => void; disabled?: boolean }) {
  return (
    <button
      onClick={onClick}
      disabled={disabled}
      className={cn(
        "px-2.5 py-1.5 rounded-[2px] font-serif text-[12px] cursor-pointer transition-colors border",
        active
          ? "bg-ink text-page border-ink not-italic"
          : "bg-transparent text-ink-2 border-ink-3/40 italic hover:border-ink",
        disabled && "opacity-50 cursor-not-allowed",
      )}
    >
      {children}
    </button>
  );
}
