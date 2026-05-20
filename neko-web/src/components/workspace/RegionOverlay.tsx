import { memo } from "react";
import { Line, Rect } from "react-konva";
import type { TextRegion, RegionType } from "../../api/types";

const REGION_COLORS: Record<RegionType, string> = {
  bubble: "#7d4cc6",  // stage-detect purple
  caption: "#1f8a5a", // stage-translate emerald
  sfx: "#c8332b",     // hanko vermillion
};

interface Props {
  region: TextRegion;
  index: number;
  selected: boolean;
  onSelect: (index: number) => void;
  imageWidth: number;
  imageHeight: number;
}

function RegionOverlay({
  region, index, selected, onSelect, imageWidth, imageHeight,
}: Props) {
  const color = REGION_COLORS[region.regionType] ?? "#888";
  const [x0, y0, x1, y1] = region.boundingBox;

  // Detect whether coords are normalized (0-1) or absolute pixels
  const isNormalized = x1 <= 1.0 && y1 <= 1.0;
  const sx = isNormalized ? imageWidth : 1;
  const sy = isNormalized ? imageHeight : 1;

  const dash = region.regionType === "sfx" ? [6, 4] : undefined;
  const cornerRadius = region.regionType === "bubble" ? 24 : 2;

  if (region.contourPoints.length > 2) {
    const points = region.contourPoints.flatMap(([px, py]) => [
      px * sx,
      py * sy,
    ]);
    return (
      <Line
        points={points}
        closed
        fill={color}
        fillEnabled
        opacity={selected ? 0.18 : 0.08}
        stroke={color}
        strokeWidth={selected ? 3 : 1.5}
        dash={dash}
        onClick={() => onSelect(index)}
        onTap={() => onSelect(index)}
      />
    );
  }

  return (
    <Rect
      x={x0 * sx}
      y={y0 * sy}
      width={(x1 - x0) * sx}
      height={(y1 - y0) * sy}
      fill={color}
      opacity={selected ? 0.18 : 0.08}
      stroke={color}
      strokeWidth={selected ? 3 : 1.5}
      cornerRadius={cornerRadius}
      dash={dash}
      onClick={() => onSelect(index)}
      onTap={() => onSelect(index)}
    />
  );
}

export default memo(RegionOverlay);
