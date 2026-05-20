/**
 * CoverPlate — generative manga-cover thumbnail. Deterministic palette by
 * series name; renders as a flat color rectangle with the series title set
 * in italic serif caps, a center ink-mark, and a footer marker.
 *
 * Used in the library shelf and chapter detail. When a real cover-image
 * URL becomes available, prefer `<CoverImage src={...} />` (write that
 * component once we have image storage); fall back to this generator.
 */

import { useMemo } from "react";

interface Props {
  seriesName: string;
  chapterNum?: number;
  pageNum?: number;
  /** Override the deterministic background. */
  accent?: string;
  width?: number;
  height?: number;
}

const PALETTE: Array<[string, string]> = [
  ["#3a2a18", "#c8332b"],
  ["#1a2a3a", "#a8c8e4"],
  ["#2a3a1a", "#c8b432"],
  ["#3a1a2a", "#e8b4ae"],
  ["#1f1f1f", "#7a5a3a"],
  ["#3a2a3a", "#a892c4"],
];

export default function CoverPlate({
  seriesName,
  chapterNum,
  pageNum,
  accent,
  width = 168,
  height = 252,
}: Props) {
  const [bg, fg] = useMemo(() => {
    const hash = (seriesName || "").split("").reduce((a, c) => a + c.charCodeAt(0), 0);
    return PALETTE[hash % PALETTE.length];
  }, [seriesName]);

  const finalBg = accent ?? bg;

  return (
    <div
      className="relative shrink-0 overflow-hidden shadow-cover"
      style={{
        width,
        height,
        background: finalBg,
        borderRadius: 2,
      }}
    >
      {/* spine highlights */}
      <span className="absolute inset-y-0 left-0 w-px bg-black/40" />
      <span className="absolute inset-y-0 left-1.5 w-px bg-white/[0.06]" />

      {/* title */}
      <div
        className="absolute left-[14px] right-[14px] top-[18px] font-serif italic uppercase tracking-[0.08em] leading-tight"
        style={{ color: fg, fontSize: 12, fontWeight: 500, textShadow: "0 1px 0 rgba(0,0,0,0.3)" }}
      >
        {seriesName}
      </div>

      {/* center ink mark */}
      <svg
        viewBox="0 0 100 100"
        className="absolute left-1/2 top-[55%] -translate-x-1/2 -translate-y-1/2 opacity-60"
        style={{ width: "55%" }}
      >
        <circle cx="50" cy="50" r="32" fill="none" stroke={fg} strokeWidth="1.5" />
        <path d="M28 50 Q 50 28 72 50 T 28 50" fill="none" stroke={fg} strokeWidth="1" opacity="0.6" />
        <circle cx="50" cy="50" r="4" fill={fg} opacity="0.7" />
      </svg>

      {/* footer marker */}
      {(chapterNum != null || pageNum != null) && (
        <div
          className="absolute left-[14px] right-[14px] bottom-[12px] font-serif italic flex justify-between"
          style={{ color: fg, fontSize: 10, opacity: 0.85 }}
        >
          {chapterNum != null && <span>Ch. {chapterNum}</span>}
          {pageNum != null && <span>p. {String(pageNum).padStart(3, "0")}</span>}
        </div>
      )}
    </div>
  );
}
