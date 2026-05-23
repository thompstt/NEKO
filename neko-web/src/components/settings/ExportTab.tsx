/**
 * ExportTab — settings reference for the chapter export flow.
 *
 * Export defaults (format, JPEG quality, per-page selection) live on the
 * ExportDialog itself today, since they typically vary per export. This
 * tab documents the formats so users browsing settings know what's
 * available.
 */

const FORMATS = [
  { id: "cbz",  label: "CBZ",  blurb: "Comic Book ZIP. Lossless PNGs, ordered, with a comicinfo.xml metadata sidecar." },
  { id: "pdf",  label: "PDF",  blurb: "Multi-page document. Good for sharing a translated chapter as a single file." },
  { id: "png",  label: "PNG",  blurb: "Plain ZIP of rendered PNGs. Drop-in for any image viewer." },
  { id: "jpeg", label: "JPEG", blurb: "Plain ZIP of rendered JPEGs. Smaller files; quality knob in the export dialog." },
];

export default function ExportTab() {
  return (
    <div className="max-w-[640px]">
      <p className="font-serif italic text-[13px] text-ink-2 leading-relaxed mb-6">
        Open a chapter and hit <em>Export</em> in the top-right to bundle and
        download. The dialog lets you pick the format, JPEG quality (where
        applicable), and which pages to include.
      </p>

      <h3 className="font-serif text-[14px] font-semibold mt-0 mb-3 pb-1.5 border-b border-ink-3/20">
        Formats
      </h3>
      <ul className="m-0 p-0 list-none">
        {FORMATS.map((f) => (
          <li key={f.id} className="py-3 border-b border-ink-3/[0.07] flex gap-4">
            <span className="font-mono text-[12px] text-ink px-2 py-0.5 border border-ink-3/40 rounded-[2px] bg-cream shrink-0 self-start">
              {f.label}
            </span>
            <span className="font-serif text-[13px] text-ink-2 leading-relaxed">
              {f.blurb}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
