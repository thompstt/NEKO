/**
 * RegionMarkLayer — DOM siblings to the Konva stage, one numbered chip
 * per region, positioned by projecting each region's bbox through the
 * current stage transform.
 */

import { useWorkspaceStore } from "../../stores/workspaceStore";
import type { TextRegion } from "../../api/types";
import { projectRegion } from "./projection";
import RegionMark from "./RegionMark";

interface Props {
  regions: TextRegion[];
  imageSize: { width: number; height: number } | null;
}

export default function RegionMarkLayer({ regions, imageSize }: Props) {
  const scale = useWorkspaceStore((s) => s.scale);
  const position = useWorkspaceStore((s) => s.position);
  const selectedIdx = useWorkspaceStore((s) => s.selectedRegionIndex);

  if (!imageSize || regions.length === 0) return null;

  return (
    <div className="absolute inset-0 pointer-events-none">
      {regions.map((r, i) => {
        const rect = projectRegion(r, imageSize.width, imageSize.height, scale, position);
        return (
          <RegionMark
            key={i}
            n={i + 1}
            type={r.regionType}
            selected={i === selectedIdx}
            style={{ left: rect.left, top: rect.top }}
          />
        );
      })}
    </div>
  );
}
