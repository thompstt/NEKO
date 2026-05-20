/**
 * Project image-space region coordinates to screen-space pixels, accounting
 * for the current Konva stage transform. Lets DOM annotations (RegionMark,
 * StickyInspector) share one source of projection logic with Konva.
 */

import { useWorkspaceStore } from "../../stores/workspaceStore";
import type { TextRegion } from "../../api/types";

export interface ScreenRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

export function projectRegion(
  region: TextRegion,
  imageWidth: number,
  imageHeight: number,
  scale: number,
  position: { x: number; y: number },
): ScreenRect {
  const [x0, y0, x1, y1] = region.boundingBox;
  const normalized = x1 <= 1 && y1 <= 1;
  const sx = normalized ? imageWidth : 1;
  const sy = normalized ? imageHeight : 1;
  return {
    left: x0 * sx * scale + position.x,
    top: y0 * sy * scale + position.y,
    width: (x1 - x0) * sx * scale,
    height: (y1 - y0) * sy * scale,
  };
}

export function useRegionScreenRect(
  region: TextRegion | null | undefined,
  imageSize: { width: number; height: number } | null,
): ScreenRect | null {
  const scale = useWorkspaceStore((s) => s.scale);
  const position = useWorkspaceStore((s) => s.position);
  if (!region || !imageSize) return null;
  return projectRegion(region, imageSize.width, imageSize.height, scale, position);
}
