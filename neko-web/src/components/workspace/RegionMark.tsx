/**
 * RegionMark — the small numbered hanko-style stamp drawn at the
 * top-left of each detected region on the canvas. Conveys region order
 * and selection state without obscuring the artwork.
 *
 * This is a DOM-overlay variant (positioned with percent coords) used
 * by the "region overlays" debugging layer of the canvas. The Konva
 * canvas itself draws region rectangles; these stamps live on top of
 * the Konva stage in a sibling layer for easier per-region click /
 * tooltip interaction (per the existing RegionOverlay.tsx pattern).
 */

import { cn } from "../../util/cn";

interface Props {
  /** percent x/y inside the canvas page. */
  x: number;
  y: number;
  n: number;
  selected?: boolean;
  sfx?: boolean;
  onClick?: () => void;
}

export default function RegionMark({ x, y, n, selected, sfx, onClick }: Props) {
  const color = selected || sfx ? "var(--color-hanko)" : "var(--color-ink)";
  return (
    <button
      onClick={onClick}
      className={cn(
        "absolute outline-none cursor-pointer",
        "rounded-full text-page font-serif italic font-bold flex items-center justify-center transition-shadow",
        selected ? "shadow-[0_0_0_3px_var(--color-hanko-soft)]" : "shadow-stamp",
      )}
      style={{
        left: `${x}%`,
        top: `${y}%`,
        transform: "translate(-130%, -10%)",
        width: 22,
        height: 22,
        background: color,
        fontSize: 12,
      }}
      aria-label={`region ${n}`}
    >
      {n}
    </button>
  );
}
