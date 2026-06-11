import { useWorkspaceStore } from "../../stores/workspaceStore";
import type { TextRegion } from "../../api/types";
import RegionMark from "./RegionMark";

interface Props {
  regions: TextRegion[];
  imageSize: { width: number; height: number } | null;
}

export default function RegionMarkLayer({ regions, imageSize }: Props) {
  const selectedIdx = useWorkspaceStore((s) => s.selectedRegionIndex);

  if (!imageSize || regions.length === 0) return null;

  return (
    <>
      {regions.map((r, i) => {
        const [x0, y0, x1, y1] = r.boundingBox;
        const normalized = x1 <= 1 && y1 <= 1;
        const imgX = x0 * (normalized ? imageSize.width : 1);
        const imgY = y0 * (normalized ? imageSize.height : 1);
        return (
          <RegionMark
            key={i}
            n={i + 1}
            type={r.regionType}
            selected={i === selectedIdx}
            style={{ left: imgX, top: imgY }}
          />
        );
      })}
    </>
  );
}
