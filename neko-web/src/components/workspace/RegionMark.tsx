/**
 * RegionMark — the small numbered chip drawn at the top-left of each
 * detected region on the canvas. Conveys region order, type, and
 * selection state without obscuring the artwork.
 *
 * Positioned in screen-space pixels via the `style` prop — the parent
 * (RegionMarkLayer) projects image-space bboxes through the current
 * stage transform to compute `{ left, top }`.
 */

interface Props {
  n: number;
  selected: boolean;
  type: "bubble" | "caption" | "sfx";
  style: React.CSSProperties;
}

export default function RegionMark({ n, selected, type, style }: Props) {
  const color =
    type === "bubble"  ? "var(--color-stage-detect)"
  : type === "caption" ? "var(--color-stage-translate)"
                       : "var(--color-hanko)";
  return (
    <div
      className={`absolute pointer-events-none flex items-center justify-center font-sans font-semibold text-page rounded-[2px] ${selected ? "ring-2 ring-hanko" : ""}`}
      style={{
        ...style,
        background: color,
        width: 18,
        height: 18,
        fontSize: 10,
        transform: "translate(-22px, -2px)",
      }}
    >
      {n}
    </div>
  );
}
