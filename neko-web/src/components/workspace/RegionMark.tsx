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
        transform: "scale(calc(1 / var(--canvas-scale, 1))) translate(-22px, -2px)",
        transformOrigin: "0 0",
      }}
    >
      {n}
    </div>
  );
}
