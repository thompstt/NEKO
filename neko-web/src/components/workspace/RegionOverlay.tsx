import { Line, Rect } from "react-konva";
import type { TextRegion, RegionType } from "../../api/types";

const REGION_COLORS: Record<RegionType, string> = {
  bubble: "#3b82f6",
  caption: "#f97316",
  sfx: "#22c55e",
};

interface Props {
  region: TextRegion;
  index: number;
  selected: boolean;
  onSelect: (index: number) => void;
  imageWidth: number;
  imageHeight: number;
}

export default function RegionOverlay({
  region, index, selected, onSelect, imageWidth, imageHeight,
}: Props) {
  const color = REGION_COLORS[region.regionType] ?? "#888";
  const [x0, y0, x1, y1] = region.boundingBox;

  if (region.contourPoints.length > 2) {
    const points = region.contourPoints.flatMap(([px, py]) => [
      px * imageWidth,
      py * imageHeight,
    ]);
    return (
      <Line
        points={points}
        closed
        stroke={color}
        strokeWidth={selected ? 3 : 1.5}
        dash={region.regionType === "caption" ? [6, 3] : undefined}
        opacity={0.8}
        onClick={() => onSelect(index)}
        onTap={() => onSelect(index)}
        hitStrokeWidth={10}
      />
    );
  }

  return (
    <Rect
      x={x0 * imageWidth}
      y={y0 * imageHeight}
      width={(x1 - x0) * imageWidth}
      height={(y1 - y0) * imageHeight}
      stroke={color}
      strokeWidth={selected ? 3 : 1.5}
      dash={region.regionType === "caption" ? [6, 3] : undefined}
      opacity={0.8}
      onClick={() => onSelect(index)}
      onTap={() => onSelect(index)}
      hitStrokeWidth={10}
    />
  );
}
