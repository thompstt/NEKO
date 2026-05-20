import type { TextRegion, RegionType } from "../../api/types";
import { useWorkspaceStore } from "../../stores/workspaceStore";

interface Props {
  regions: TextRegion[];
}

export default function DetectionTuningPanel({ regions }: Props) {
  const filter = useWorkspaceStore((s) => s.regionFilter);
  const setFilter = useWorkspaceStore((s) => s.setRegionFilter);

  const toggle = (type: RegionType) => setFilter({ [type]: !filter[type] });

  return (
    <div className="space-y-4">
      <h3 className="text-xs font-semibold uppercase text-neutral-400">Region Filters</h3>
      <div className="space-y-2">
        {([
          { type: "bubble" as const, label: "Bubbles", color: "bg-blue-500" },
          { type: "caption" as const, label: "Captions", color: "bg-orange-500" },
          { type: "sfx" as const, label: "SFX", color: "bg-green-500" },
        ]).map(({ type, label, color }) => (
          <label key={type} className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={filter[type]} onChange={() => toggle(type)} className="accent-blue-500" />
            <span className={`h-2 w-2 rounded-full ${color}`} />
            {label}
            <span className="ml-auto text-xs text-neutral-500">
              {regions.filter((r) => r.regionType === type).length}
            </span>
          </label>
        ))}
      </div>
      <div>
        <label className="mb-1 block text-xs text-neutral-400">
          Min Confidence: {(filter.minConfidence * 100).toFixed(0)}%
        </label>
        <input type="range" min={0} max={1} step={0.05} value={filter.minConfidence}
          onChange={(e) => setFilter({ minConfidence: parseFloat(e.target.value) })}
          className="w-full accent-blue-500" />
      </div>
      <div className="text-xs text-neutral-500">{regions.length} total regions</div>
    </div>
  );
}
